"""在宿主已授权、已复核的判断快照上查阅。相关性不能证明适用条件成立。"""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import zip_longest
import math
import re
import unicodedata

from team_memory import retrieval
from team_memory.memory_issue_titles import orient_topics, reviewed_axes
from formation.recall_filter import terms


_BREAK = re.compile(r"[？?！!。；;\n]+|[，,]?(?:另外|同时还|还想知道|以及|又要|还要|再查|再看)")
_SENTENCES = re.compile("(" + _BREAK.pattern + ")")
_ELIDED = re.compile(
    r"(?:具体|那|那么)?(?:"
    r"(?:(?:下一步|接下来|之后|此时)(?:应该|应|要|该)?)?(?:怎么办|(?:怎么|如何|怎样)(?:处理|处置))|"
    r"按(?:什么|怎样的|哪些)顺序(?:处理|办理|执行|操作|进行)|"
    r"适用(?:什么|哪些)条件|(?:可以|能)(?:直接)?(?:通过|使用|采用|套用)吗"
    r")(?:呢)?")
_PAIRED_OBSERVATION = re.compile(
    r"[一-鿿]{2,10}(?:和|与)[一-鿿]{2,10}各(?:观察|测量|测|记录|得到)(?:到|了)?什么")
# 句首的选择问句有独立目标。“不论哪个版本”等共用前提不属于这一类。
_CHOICE = re.compile(r"^(?:请问\s*)?哪一?[个组台项种批款套条家位份次支](?=\S)")
_ASK = re.compile(_CHOICE.pattern + r"|多少|怎么|怎样|为何|为什么|能否|是否|可否|哪些|什么|如何|有何|有没有|吗|呢|几[个次年月日]|谁")
_PROCEDURE = re.compile(r"怎么|怎样|如何|哪里|哪儿|(?:要|该|用).{0,6}什么")
_FILLERS = "多少 怎么办 怎么样 怎么 怎样 为何 为什么 能否 是否 可否 哪些 什么 如何 有没有 这个 那个 可以 直接 需要 请问"
_STOP = terms(_FILLERS)
_STRIP = re.compile("|".join(_FILLERS.split()))
_VERSION = re.compile(r"(?<![a-z0-9.])v\s*(\d+(?:\.\d+)*)|版本\s*(\d+(?:\.\d+)*)|"
                      r"(?<![\d.])(\d+(?:\.\d+)*)\s*版")
_FOCUS = re.compile(r"的(?!时候)(?:具体)?([一-鿿a-z]{2,8}?)(?:是|有)?(?:多少|什么|谁|哪[个家天位])")
_EVENT = re.compile(r"(?:会不会|是否会|会否|会(?=[一-鿿]{2,12}[吗么呢]$)|导致|引发|引起|造成)"
                    r"(?:导致|引发|引起|造成)?([一-鿿]{2,12}?)(?:吗|么|呢)?$")


def _normal(text):
    return unicodedata.normalize("NFKC", text).strip().casefold()


def _continuation(context, tail, comma):
    # Only unqualified subjectless follow-ups. Never extend the end-anchored event guard.
    if not context or _EVENT.search(_normal(context)) or len(_versions(_normal(context)))>1:
        return False
    # A request to justify the same decision contributes no new search target.
    if re.fullmatch(r"(?:请|并请)?(?:说明|解释|给出|列出)(?:判断)?(?:依据|理由|原因)",tail) and _ASK.search(context):
        return True
    if (re.fullmatch(r"(?:该|应)?(?:如何|怎么)(?:判断|判定)|(?:按手册|按规定)?是否(?:应|要|需要)(?:安排)?更换",tail)
            and not re.search('分别|两者|前者|后者|或者|两[项种个组份批]|和|与|或|、',context)
            and re.search(r"\d",context) and len(context.strip())>=5):
        return True
    if (comma and '分别' in context and re.search('试验|实验|测试|研究|观测|对比|仿真',context)
            and _PAIRED_OBSERVATION.fullmatch(tail)):
        return not re.search('其他|另一|如果|假如|对于|分别对|换成|改用',tail)
    if re.search('分别|两者|前者|后者|或者|两[项种个组份批]|和|与|或|、',context):
        return False
    return bool(_ELIDED.fullmatch(tail) and len(_STRIP.sub('',context).strip())>=4)


def split_question(question):
    """保留共用前提。仅在明显的并列提问处分开，供查阅和答复共用。"""
    parts = []
    boundary = ""
    for i,sentence in enumerate(_SENTENCES.split(question)):
        if i%2:
            boundary += sentence
            continue
        if not sentence.strip():
            continue
        chunk = ""
        for phrase in re.split("[,，]", sentence):
            phrase = phrase.strip()
            # “除……外，还要……”中的排除项是背景，不能当作独立索取一个值。
            if (not chunk and parts and boundary.lstrip("，,") == "还要"
                    and re.search(r"(?:除了|除[^，,]{1,32}外)[^，,]*$",parts[-1])
                    and not _ASK.search(parts[-1])):
                chunk = parts.pop() + "，还要" + phrase
                continue
            if (not chunk and parts and re.fullmatch(r"[。？?；;]+",boundary)
                    and _continuation(parts[-1],phrase,False)):
                chunk = parts.pop()
            elif _ASK.search(chunk) and _ASK.search(phrase) and not _continuation(chunk,phrase,True):
                parts.append(chunk.strip())
                chunk = ""
            chunk += ("，" if chunk else "") + phrase
        if chunk:
            parts.append(chunk)
        boundary = ""
    return list(dict.fromkeys(parts))


def _fields(row):
    """仅索引明确的检索字段。附注始终归属原判断，推测、模型建议不参与。"""
    yield "问题", row["question"]
    for concept in row.get("concepts", ()):
        yield "概念", concept
    for group, items in (("主句", [row]), ("限制", row.get("limits", ())),
                         ("解释", row.get("explanations", ()))):
        for item in items:
            yield group, item["claim"]
            for ref in item.get("refs", ()):
                if ref.get("摘句") and ref["摘句"] != item["claim"]:
                    yield group + "原话", ref["摘句"]
                for key in ("材料编号", "位置"):
                    if ref.get(key):
                        yield group + key, str(ref[key])


def _vectors(parts, fields, pool):
    # 子句分别编码，防止长主句淹没一条短脚注。同一段话在本次查阅中只编码一次。
    cards, keys, passages = {}, {}, defaultdict(list)
    for ident, items in fields.items():
        spans = [(label, text) for label, text, _ in items if not label.endswith(("材料编号", "位置"))]
        # 口语问法中的对象和动作有时分别出现在题名和主句中。
        spans.append(("问题与主句", _normal(pool[ident]["question"] + " " + pool[ident]["claim"])))
        for i, (label, text) in enumerate(spans):
            if text not in keys:
                key = keys[text] = ("memory", ident, i)
                cards[key] = dict(title="", topic="", tags="", rule=text, scope="", limits="",
                                  version=pool[ident]["version"])
            passages[ident].append((label, keys[text]))
    results = {}
    for part in parts:
        scores = retrieval.dense_scores(part, cards, "card")
        results[part] = {}
        for k, spans in passages.items():
            best = max((scores.get(key, -1), label) for label, key in spans)
            # 留下三个已有分数的最小值。脚注、标签或题名单独相似都不能抬高这个分数。
            core = {label: scores.get(key, -1) for label, key in spans
                    if label in ("问题", "主句", "问题与主句")}
            agreement = min(core.values()) if len(core) == 3 else -1
            results[part][k] = (*best, agreement)
    return results


def _literal(needle, text):
    """匹配短语，避免把 CSV 当作 CSVX 或把 3.1 当作 13.1。"""
    a, b = (re.sub(r"\s+", "", s) for s in (needle, text))
    if not a or a not in b:
        return False
    left = r"(?<![a-z0-9])" if a[0].isascii() and a[0].isalnum() else ""
    right = r"(?![a-z0-9])" if a[-1].isascii() and a[-1].isalnum() else ""
    return bool(re.search(left + re.escape(a) + right, b))


def _versions(text):
    return {next(x for x in m.groups() if x is not None) for m in _VERSION.finditer(text)}


def focus_supported(part, rows):
    """同名对象可能涉及不同事项。只核明示的版本、属性和事件，不能据此推断因果。"""
    q = _normal(part).rstrip("?!。.")
    versions, focus, event = _versions(q), _FOCUS.search(q), _EVENT.search(q)
    if not (versions or focus or event):
        return True
    body = " ".join(_normal(text) for row in rows for label, text in _fields(row)
                    if label not in ("问题", "概念") and not label.endswith(("材料编号", "位置")))
    if versions and not versions <= _versions(body):
        return False
    for query in (focus, event):
        if query:
            target = terms(query[1]) - _STOP
            if target and target.isdisjoint(terms(body)):
                return False
    return True


def _lexical(tokens, items, idf, q):
    found, labels = set(), []
    phrase = False
    for label, text, words in items:
        # 材料编号与页码只按明确指向查找，不让通用数字混入关键词。
        meta = label.endswith(("材料编号", "位置"))
        literal = (len(text) >= 2 and _literal(text, q)) if meta else _literal(q, text)
        if label == "概念" and len(text) >= 3:
            literal |= _literal(text, q)
        shared = set() if meta else tokens & words
        if literal or shared:
            labels.append(label)
            found.update(shared)
            phrase |= literal
    # 长问句只重合一两个词时，不凭孤立的实体名认定主题一致。
    # 两个相邻双字片段可能仅仅来自同一个三字词。分离的两个线索则保留。
    if not phrase and (not any(not t.isnumeric() for t in found)
                       or len(found) < 2 and len(tokens) > 3
                       or len(tokens) > 8 and len(set("".join(found))) <= 3):
        return None
    score = math.fsum(idf[t] for t in found) + (2 if phrase else 0)
    return score, "关键词·" + "、".join(dict.fromkeys(labels)), found, phrase


def _similarity(part, row):
    """短句间比较不加检索指令。只重算一个候选的两处正文，不将用户问句写入缓存。"""
    with retrieval.LOCK:
        encode = retrieval.encoder()
        query = encode(part)[0]
        return min(float((encode(_normal(row[key])) @ query).max()) for key in ("question", "claim"))


def _second_look(part, scores, peers, pool):
    """仅对询问做法的弱命中补查。至少有两个主题才可比较，平分时仍留空。"""
    if not _PROCEDURE.search(part):
        return {}
    groups = {}
    for key, value in scores.items():
        topic = peers[key][0]
        groups[topic] = max(groups.get(topic, (-1, "")), (value, key))
    if len(groups) < 2:
        return {}
    (best, key), (second, _) = sorted(groups.values(), reverse=True)[:2]
    # 本机量化模型的试验门槛。只补回最靠前的一个主题，按正常流程带回其余条件。
    if best < .45 or best - second < .03:
        return {}
    try:
        if not _similarity(part, pool[key]) >= .54:
            return {}
    except Exception:
        # 补查是可选步骤。无法复核时，保留常规检索已得出的空结果。
        return {}
    return {key: "语义补查·题名和主句分别核对后均相近"}


def _rank(part, fields, vectors, mode, pool, peers):
    q = _normal(part)
    # 先去整段疑问词，再切双字，避免把“怎么办”的“么办”当作额外依据。
    tokens = terms(_STRIP.sub(" ", q))
    counts = Counter(t for items in fields.values()
                     for t in tokens & set().union(*(w for _, _, w in items)))
    idf = {t: math.log((len(fields) + 1) / (n + .5)) + .25 for t, n in counts.items()}
    lexical, dense, agreement = {}, {}, {}
    multi_version = len(_versions(q)) > 1
    approved = {}
    for ident, items in fields.items():
        group = peers[ident] if multi_version else [ident]
        if group[0] not in approved:
            approved[group[0]] = focus_supported(part, [pool[k] for k in group])
        if not approved[group[0]]:
            continue
        if mode != "vector":
            match = _lexical(tokens, items, idf, q)
            if match:
                lexical[ident] = match
        score, label, agreement[ident] = vectors.get(ident, (-1, "", -1))
        if score >= (.50 if ident in lexical else .56):
            dense[ident] = score, "语义·" + label

    # 先过滤弱匹配，再按两条路线的名次融合。无论库多小，都允许两路同时为空。
    if not lexical and not dense:
        return _second_look(part, agreement, peers, pool)
    peak = max((x[0] for x in dense.values()), default=0)
    dense = {k: v for k, v in dense.items() if v[0] >= peak - .055}
    best = max((x[0] for x in lexical.values()), default=0)
    lexical = {k: v for k, v in lexical.items() if v[0] >= best * .40}
    # 只有公共词、没有语义支持，且全部命中词被更具体的结果覆盖。保留原句和明确指向。
    joint = [lexical[k][2] for k in dense if k in lexical]
    lexical = {k: (score, label) for k, (score, label, words, phrase) in lexical.items()
               if k in dense or phrase or not any(words < other for other in joint)}
    reasons, rrf = defaultdict(list), Counter()
    for route in (lexical, dense):
        previous = None
        for i, key in enumerate(sorted(route, key=lambda k: -route[k][0]), 1):
            score, why = route[key]
            if score != previous:
                rank = i
                previous = score
            rrf[key] += 1 / (60 + rank)
            reasons[key].append(why)
    return {k: "，".join(reasons[k]) for k in sorted(rrf, key=lambda k: (-rrf[k], k))}


def _covers_quotes(longer, shorter):
    """Strict extensions of the same located quotations, not text similarity."""
    if (not shorter.get("question") or shorter["question"] != longer.get("question")
            or not shorter.get("refs") or shorter.get("limits") or shorter.get("explanations")
            or len(shorter["refs"]) != len(longer.get("refs", []))):
        return False
    grew = False
    for a, b in zip(shorter["refs"], longer["refs"]):
        if any(a.get(k) is None or a[k] != b.get(k) for k in ("材料编号", "版本", "位置", "起")):
            return False
        if any(a.get(k) != b.get(k) for k in ("消息号", "发言人")):
            return False
        x, y = a.get("摘句"), b.get("摘句")
        if (not isinstance(x,str) or not x or not isinstance(y,str) or not y.startswith(x)
                or any(type(r.get(k)) is not int for r in (a,b) for k in ("起","止"))
                or a["止"] - a["起"] != len(x) or b["止"] - b["起"] != len(y)):
            return False
        grew |= len(y) > len(x)
    return grew


def _complete_neighbors(ids, seeds, pool):
    # No new ID or inference. Use only independently reached reviewed rows.
    # Defer a fragment within graph slots. Direct hits retain their positions.
    movable = [k for k in ids if k not in seeds]
    later = {k for k in movable if any(_covers_quotes(pool[j],pool[k]) for j in movable if j!=k)}
    if not later:
        return ids
    improved = iter(sorted(movable, key=later.__contains__))
    return [k if k in seeds else next(improved) for k in ids]


def _topic_peers(pool, topics):
    groups = defaultdict(list)
    peers = {}
    for key, row in pool.items():
        group = re.sub(r"\s+", "", _normal(topics.get(key, row["question"]))).rstrip("?!。.")
        peers[key] = groups[group] if group else []
        peers[key].append(key)
    return peers


def retrieve(question, rows, *, limit=5, mode="hybrid", graph=None, expand_graph=True):
    """召回完整判断。仅查询传入快照，编号和 exact 不扩展同题判断。

    direct 说明该判断本身被检索命中。matched_parts 含同题对照，direct_parts 仅含直接命中的分问。
    unmatched 包括没有候选或因条数上限而未能展示的分问。
    消融对照可设 expand_graph=False，保留同一份本体分组，只关闭沿边查找。
    """
    if mode not in retrieval.MODES or type(limit) is not int or limit < 0:
        raise ValueError("请选择有效的检索方式，条数须为非负整数。")
    if not isinstance(question, str):
        raise ValueError("问题须为文字。")
    pool = {}
    for row in rows:
        key = row["id"]
        if key in pool:
            raise ValueError("同一判断须由宿主提供唯一的当前版本。")
        pool[key] = row
    topics, incoming = reviewed_axes(pool, graph)
    peers = _topic_peers(pool, topics)
    q = question.strip()
    ids = {k: "编号" for k in pool if _normal(k) == _normal(q)}
    if ids or retrieval.exact(q):
        mode = "exact"
    graph_enabled = expand_graph and bool(graph and graph.get("nodes")) and mode == "hybrid" and limit > 0
    parts = ([q] if mode == "exact" and q else split_question(q))
    notice = ""
    fields = {k: [(label, text, terms(text)) for label, t in _fields(row) if (text := _normal(t))]
              for k, row in pool.items()}
    vectors = {}
    if pool and parts and mode in ("hybrid", "vector"):
        try:
            vectors = _vectors(parts, fields, pool)
        except Exception:
            if mode == "vector":
                return dict(hits=[], mode="unavailable", parts=parts, unmatched=parts,
                            truncated=False, notice="本机向量检索未就绪，请改用关键词或混合检索。")
            mode = "lexical"
            notice = "本机向量检索未就绪，本次仅使用关键词。"

    rankings, paths, original, instance_paths = {}, {}, {}, {}
    cut = False
    for part in parts:
        if mode == "exact":
            ranked = ids or {k: "原句·" + label for k, items in fields.items()
                             for label, text, _ in items if _literal(_normal(part), text)}
        else:
            ranked = _rank(part, fields, vectors.get(part, {}), mode, pool, peers)
            for first in dict.fromkeys(peers[k][0] for k in ranked):
                for peer in peers[first]:
                    ranked.setdefault(peer, "同题对照")
        original[part] = tuple(ranked)
        if graph_enabled:
            from team_memory.memory_graph_recall import expand
            seeds = [k for k, why in ranked.items() if why != "同题对照"][:limit]
            # Rerank a bounded candidate list before applying the user's display limit.
            window = min(40,limit * 2) if limit > 1 else limit
            nearby = expand(part, list(pool.values()), graph, seeds, limit=max(limit,window),
                            hops=4 if graph.get("instance_index") else 2)
            cut |= nearby["truncated"]
            for k, via in nearby["paths"].items():
                if k in pool and via:
                    paths.setdefault(k, []).extend(via)
            if nearby.get("instance_paths"):
                if len(parts) == 1:
                    topics = orient_topics(topics, incoming, nearby["instance_paths"])
                    peers = _topic_peers(pool, topics)
                neighborhood = {}
                for k in nearby["ids"]:
                    route = nearby["instance_paths"].get(k)
                    if route:
                        if k not in instance_paths or len(route) < len(instance_paths[k]):
                            instance_paths[k] = route
                        if len(route) == 1:
                            neighborhood[k] = "实体命中"
                            continue
                    neighborhood[k] = ranked.get(k, "知识关联")
                for k, why in ranked.items():
                    neighborhood.setdefault(k, why)
                # A graph-only hit may also have a conflicting or negative
                # sibling. Expose that reviewed comparison when space permits.
                for k in nearby["instance_paths"]:
                    if k in topics:
                        for peer in peers[k]:
                            neighborhood.setdefault(peer, "同题对照")
                ranked = neighborhood
            elif nearby["added"]:
                neighborhood = _complete_neighbors([k for k in nearby["ids"] if k in pool],ranked,pool)
                reordered = {k: ranked.get(k, "知识关联") for k in neighborhood}
                ranked = {**reordered, **ranked}
        rankings[part] = ranked

    # 每个分问先取一个，再轮流补齐。去重只用持久编号，不按问题或原话合并。
    ordered = list(dict.fromkeys(k for batch in zip_longest(*rankings.values())
                                 for k in batch if k is not None))
    baseline = set(list(dict.fromkeys(k for batch in zip_longest(*original.values())
                                        for k in batch if k is not None))[:limit]) if paths else set()
    hits = []
    displayed = set(ordered[:limit])
    for key in ordered[:limit]:
        matched = [part for part in parts if key in rankings[part]]
        why = dict.fromkeys(rankings[p][key] for p in matched if rankings[p][key] != "同题对照")
        # A path is a discovery aid. It cannot on its own certify an answer.
        direct_parts = [p for p in matched if rankings[p][key] not in ("同题对照", "知识关联")]
        hit = dict(deepcopy(pool[key]), direct=bool(direct_parts), matched_parts=matched, direct_parts=direct_parts,
                   match=" / ".join(why) or "同题对照")
        if key in topics:
            hit["source_question"] = hit["question"]
            hit["question"] = topics[key]
            if any(k not in displayed for k in peers[key]):
                hit["topic_truncated"] = True
        if key in instance_paths:
            hit["instance_path"] = deepcopy(instance_paths[key])
        if key in paths:
            hit.update(paths=list(dict.fromkeys(paths[key]))[:4], via_graph=key not in baseline)
        hits.append(hit)
    unmatched = [part for part in parts if not any(part in h["matched_parts"] for h in hits)]
    truncated = len(ordered) > limit or cut
    if graph_enabled and paths and mode == "lexical":
        notice = "本机向量检索未就绪，本次使用关键词和知识关联。"
    if truncated:
        notice += "还有判断未展示，请扩大条数后再核对不同条件。"
    if unmatched:
        notice += "部分问题未找到可显示的判断。" if hits else "未找到可显示的相关判断。"
    return dict(hits=hits, mode=mode, notice=notice, parts=parts,
                unmatched=unmatched, truncated=truncated)


def retrieve_sessions(question, question_date, authorized_sessions, *, limit=7, characters=8400, semantic=True):
    """只读已授权英文原始会话，供宿主选择。不会把窗口当作已审批知识。
    输入字段为 date、turns，每轮仅含 [role, content]。位置为本次快照内的序号。
    """
    from team_memory.session_focus import retrieve as read_history
    return read_history(question, question_date, authorized_sessions, limit=limit,
                        characters=characters, semantic=semantic)
