"""04 在可见快照内挑选比较对象。位置与相关度是线索，不能据此核实关系。"""
from collections import Counter, defaultdict
from copy import deepcopy
import math
import re

from team_memory import retrieval


DEFAULTS = dict(window=20, limit=5, batch_limit=3, min_score=0.42, expand=50)


def settings(policy):
    if policy is None:
        return DEFAULTS.copy()
    if not isinstance(policy, dict) or set(policy) - DEFAULTS.keys():
        raise ValueError("未知的检索参数")
    cfg = {**DEFAULTS, **policy}
    for name, value in cfg.items():
        if name == "min_score":
            if type(value) not in (int, float) or not 0 <= value <= 1:
                raise ValueError("语义门槛须在 0 到 1 之间")
        elif type(value) is not int or value < 0:
            raise ValueError("候选范围应是非负整数")
    return cfg


def terms(text):
    words = re.findall(r"[\u4e00-\u9fff]+|[a-z]+\d*|\d+(?:\.\d+)?", text.casefold())
    return {part for word in words for part in (
        [word] if word.isascii() else [word[i:i+2] for i in range(len(word)-1)])}


_NOTE = re.compile(r"^(.+?)(?:表注|脚注|图注|附注|注释|注)(?:[（(]?[0-9０-９零〇一二三四五六七八九十百]+[）)]?)?$")


def _place(position):
    return re.sub(r"\s+", "", position)


def _places(row):
    return {_place(ref["位置"]) for ref in row.get("原话依据", [])
            if isinstance(ref.get("位置"), str) and ref["位置"].strip()}


def paired_positions(positions):
    """对同一份原件仅建一次索引。保留确切位置，配对时忽略空白。"""
    actual = defaultdict(list)
    for position in positions:
        actual[_place(position)].append(position)
    pairs = defaultdict(set)
    for label, notes in actual.items():
        match = _NOTE.match(label)
        if match:
            for body in actual.get(match[1], ()):
                for note in notes:
                    pairs[body].add(note)
                    pairs[note].add(body)
    return pairs


def note_of(note, target):
    """明确的同版本位置配对，仅说明值得对读，不代表适用范围已核实。"""
    source = note.get("来源", {})
    if (not source.get("材料编号") or source.get("版本") is None
            or source != target.get("来源")
            or type(source["版本"]) is not type(target["来源"]["版本"])):
        return False
    bases = _places(target)
    return any(m and m[1] in bases for m in map(_NOTE.match, _places(note)))


def note_scope_allows(row, target):
    """A supplemental ontology match may not move a footnote to another body."""
    return not (row.get("来源", {}).get("材料编号") and any(_NOTE.match(p) for p in _places(row))) or note_of(row, target)


def _paired_places(pool, selected):
    """从已选旧文找出同一版本、同一位置的正文或注释，避免逐对检查整个旧库。"""
    anchors = defaultdict(list)
    for k in selected:
        row = pool[k]
        source = row["来源"]
        if source.get("材料编号"):
            anchors[source["材料编号"]].append(row)
    if not anchors:
        return
    for k, row in pool.items():
        if k in selected:
            continue
        peers = anchors.get(row["来源"].get("材料编号"), ())
        if any(note_of(row, peer) or note_of(peer, row) for peer in peers):
            yield k


# 仅用于排序，匹配到标记并不能证明两条矛盾。
_NEGATIVE = re.compile(r"不(?!同)|未|没有|无效|禁|否|反例|推翻|失效|撤回|更正|纠正|勘误|\b(?:no|not|never)\b", re.I)
_WHEN = re.compile(r"\d{4}[-./]\d{1,2}(?:[-./]\d{1,2})?|\d+(?:\.\d+)?\s*(?:年|月|日|小时|分钟|秒|版|代)|(?<![a-zA-Z0-9])[vV]\d+(?:\.\d+)*")


def _literal(text, ident):
    return bool(ident and re.search(r"(?<![a-zA-Z0-9_])" + re.escape(ident)
                                    + r"(?![a-zA-Z0-9_])", text))


def _direct(atom, pool, quoted):
    """硬线索不占普通名额。同一文档本身不是逐条可比的证据。"""
    docs = Counter(r["来源"].get("材料编号") for r in pool.values())
    reasons = {}
    for key, row in pool.items():
        doc = row["来源"].get("材料编号")
        if _literal(quoted, key):
            reasons[key] = "正文引用"
        elif (doc and docs[doc] == 1 and doc != atom["来源"].get("材料编号")
              and len(doc) > 1 and _literal(quoted, doc)):
            reasons[key] = "原件明确指向"
        elif note_of(atom, row) or note_of(row, atom):
            reasons[key] = "同一表注或脚注"
    return reasons


def _lexical(query, pool):
    """中文相邻两字、英文词与数字。只从可见材料估计词频，借用 BM25 的 IDF。"""
    tokens = terms(query)
    common = {k: tokens & terms(row["完整陈述"]) for k, row in pool.items()}
    counts = Counter(term for overlap in common.values() for term in overlap)
    idf = {t: math.log((len(pool) + 1) / (n + .5)) for t, n in counts.items()}
    weights = {k: math.fsum(idf[t] for t in overlap) for k, overlap in common.items()}
    return common, weights


def _semantic(query, pool, recall):
    """保留宿主注入的已筛选列表顺序。先验证召回编号确属当前可见集合。"""
    # 挂起正文只供本地复核。外部召回与本机向量模型都不接收它或联读索引。
    pool = {k: row for k, row in pool.items() if row.get("处理") != "挂起"}
    if not pool:
        return [], {}, ""
    if recall is not None:
        rows = [{k: value for k, value in row.items() if k != "需联读"} for row in pool.values()]
        hits = recall(query, deepcopy(rows))
        return list(dict.fromkeys(k for k in hits if isinstance(k, str) and k in pool)), {}, ""
    cards = {k: dict(code=k, version=row["版本"], rule=row["完整陈述"],
                     title="", topic="", tags="", scope="", limits="") for k, row in pool.items()}
    try:
        scores = retrieval.dense_scores(query, cards, "card")
    except Exception:
        return [], {}, "本机向量检索未就绪。本次仅凭文字与明确指向核对，语义改写有漏查风险。"
    scores = {k: value for k, value in scores.items() if k in pool}
    return sorted(scores, key=scores.get, reverse=True), scores, ""


def _different(a, b):
    def dates(text):
        return {re.sub(r"\s+", "", t).lower() for t in _WHEN.findall(text)}
    return (bool(_NEGATIVE.search(a)) != bool(_NEGATIVE.search(b))
            or dates(a) != dates(b))


def _reasons(atom, pool, common, weights, vectors, scores, cfg, batch):
    """相关性线索。局部表注只有在有独立上下文依据时才跨资料比较。"""
    best = max(scores.values(), default=0)
    floor = max(cfg['min_score'], best - .055)
    injected = set(vectors) if not scores else set()
    hints = {}
    for k, row in pool.items():
        current = atom["完整陈述"]
        old = row["完整陈述"]
        same_source = row["来源"] == atom["来源"]
        overlap = len(common[k])
        relevance = scores.get(k, -1)
        clues = []
        # 宽泛单词不能凭排名入选。小词库里的长短语保留连续命中。
        if weights[k] >= .7 or overlap >= 2 and (len(pool) <= 3 or weights[k] >= .35):
            clues.append("文字相近")
        if k in injected or relevance >= max(floor, .5 if not clues else 0):
            clues.append("语义相近")
        if current.strip() and (overlap >= 2 or relevance >= max(floor, .65)):
            if _different(current, old):
                clues.append("否定或时段变化")
        if batch:
            # 同一来源相邻陈述有机会说明彼此，即使没有共用某个词。
            if same_source and abs(atom["序号"] - row["序号"]) == 1:
                clues.append("同源相邻")
            # 一条表注可能说明相应的正文，未必也说明另一份报告。
            # 不据位置一刀切。强语义匹配或有较多共同用语时仍允许跨来源核对。
            if (not same_source and any(_NOTE.match(p) for p in _places(atom) | _places(row))
                    and relevance < .75 and 3 * overlap < min(len(terms(old)), len(terms(current)))):
                clues.clear()
        if clues:
            hints[k] = clues
    return hints


def _rank(pool, weights, vectors, hints, cfg, capacity):
    """按两路排名融合。相关候选在首窗外、窗口不足时，最多扩大一次。"""
    lexical = sorted((k for k in pool if weights[k]), key=weights.get, reverse=True)

    def window(n):
        ranks = [{k: i for i, k in enumerate(route[:n], 1)}
                 for route in (vectors, lexical)]
        def priority(k):
            score = math.fsum(1 / (60 + r[k]) for r in ranks if k in r)
            return -score, ranks[0].get(k, math.inf), k
        return sorted((k for k in hints if any(k in r for r in ranks)), key=priority)

    n = cfg["window"]
    ranked = window(n)
    expanded = bool(n and cfg["expand"] > n and len(ranked) < min(len(hints), capacity))
    if expanded:
        ranked = window(cfg["expand"])
    if n:
        # 文字和语义都没命中的相邻记录也有机会进入。同一优先名额留给反例。
        for k, clues in hints.items():
            if "同源相邻" in clues and k not in ranked:
                ranked.append(k)
        for clue in ("同源相邻", "否定或时段变化"):
            first = next((k for k in ranked if clue in hints[k]), None)
            if first is None:
                first = next((k for k in hints if clue in hints[k]), None)
            if first is not None:
                if first in ranked:
                    ranked.remove(first)
                ranked.insert(0, first)
    return ranked[:capacity], expanded


def select(question, atom, pool, recall, cfg, *, batch=False):
    """返回本轮需比较的编号、线索、范围与降级提示，均限传入快照。"""
    gap = ("部分原件版本或依赖尚未核齐，已暂停相关查阅，请先补查。"
           if getattr(pool, "version_gap", False) else "")
    empty = dict(范围数=0, 强制数=0, 普通数=0, 截断数=0, 未入选数=0, 扩查=False, 需补查=bool(gap))
    if not pool:
        return {}, empty, gap
    query = (("" if batch else question) + " " + atom["完整陈述"]).strip()
    quoted = query + " " + " ".join(r["摘句"] for r in atom["原话依据"])
    required = _direct(atom, pool, quoted)
    # 明确指向的记录不挤占相似记录的窗口。
    remaining = {k: row for k, row in pool.items() if k not in required}
    matched = {k: [why] for k, why in required.items()}
    notice, expanded, ordinary, hints = "", False, [], {}
    if remaining:
        # 按全体可见项估计词频。硬线索优先只改变取候选的名额。
        common, weights = _lexical(query, pool)
        weights = {k: weights[k] for k in remaining}
        vectors, scores, notice = _semantic(query, pool, recall)
        vectors = [k for k in vectors if k in remaining]
        scores = {k: scores[k] for k in vectors if k in scores}
        hints = _reasons(atom, remaining, common, weights, vectors, scores, cfg, batch)
        capacity = cfg["batch_limit" if batch else "limit"]
        ordinary, expanded = _rank(remaining, weights, vectors, hints, cfg, capacity)
        matched.update((k, hints[k]) for k in ordinary)
    # 限一跳补齐。精确位置只提供核对线索，与宿主已核的依赖分开记录。
    related_notes = [] if batch else list(_paired_places(pool, matched))
    for k in list(matched):
        for other in pool[k].get("需联读", ()):
            if other in pool and other not in matched:
                matched[other] = ["已知关联"]
    for k in related_notes:
        matched.setdefault(k, ["同一表注或脚注"])
    notice += gap
    if any(pool[k].get("需补查") for k in matched):
        notice += "部分适用条件或关联资料尚未核齐，补查前请勿单独采用主句。"
    skipped = len(set(hints)-set(matched))
    scope = dict(范围数=len(pool), 强制数=len(matched)-len(ordinary), 普通数=len(ordinary),
                 截断数=skipped, 未入选数=len(pool)-len(matched), 扩查=expanded,
                 需补查=bool(skipped or notice))
    return matched, scope, notice
