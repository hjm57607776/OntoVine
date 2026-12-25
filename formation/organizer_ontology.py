"""05 只读本体对照。上游提供已获准的 04 报告、类表和关系表。"""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re

from team_memory.ontology import REMINDERS, Vocabulary, clusters, norm, rank
from .analyzer import _unique_object
from .class_comparison import PARTS, _expand, _features, compare
from .ontology_candidates import select_fragment
from .ontology_review import _compact, _instance
from .ontology_stage import _digest, stage
from .ontology_pairs import mapping_stamp
from .ontology_targets import TargetReview
from .organizer_compare import _located, _version


_FIELDS = {
    "概念": ("名称", "含义", "上位"),
    "关系": ("名称", "起点", "终点"),
    "别名": ("原词", "对应", "范围"),
    "说法": ("主语", "关系", "宾语", "限定"),
}


def _text(s):
    return isinstance(s, str) and bool(s.strip()) and s.strip() == s


def _visible(item):
    version = item.get("版本")
    current = item.get("当前版本", version)
    return (all(item.get(key, True) is True for key in ("可读", "有效", "可见"))
            and not (item.get("挂起") or item.get("整份挂起") or item.get("处理") == "挂起")
            and ("版本" not in item or _version(version))
            and type(version) is type(current) and current == version)


def _draft(value):
    if isinstance(value, str):
        value = json.loads(value, object_pairs_hook=_unique_object)
    if not isinstance(value, dict) or set(value) != set(_FIELDS) | {"待核"}:
        raise ValueError("草案字段不完整或越界")
    if not isinstance(value["待核"], list) or not all(map(_text, value["待核"])):
        raise ValueError("待核应为文字列表")
    for kind, fields in _FIELDS.items():
        if not isinstance(value[kind], list):
            raise ValueError("草案应按类型分列")
        keys = set(fields) | {"依据"}
        for row in value[kind]:
            extra = {"概念": {"要素", "类型"}, "关系": {"含义"}, "说法": {"极性"}}.get(kind, set())
            if not isinstance(row, dict) or "依据" not in row or not set(row) <= keys | extra:
                raise ValueError("草案行字段不完整或越界")
            if "名称" in fields and not _text(row.get("名称")):
                raise ValueError("缺少名称，无法定位依赖它的提案")
            refs = row["依据"]
            if not isinstance(refs, list) or not refs or not all(map(_text, refs)) or len(set(refs)) != len(refs):
                raise ValueError("依据应为不重复的原子编号")
            if "要素" in row:
                if not isinstance(row["要素"], dict) or set(row["要素"]) != set(PARTS):
                    raise ValueError("对照要素不完整")
                _features(row["要素"])
    return value


def _incomplete(kind, row):
    """已确认行身份和依据。缺少局部字段不得当作没有限定或没有上位。"""
    missing = [k for k in _FIELDS[kind] if not _text(row.get(k))
               and not (k in ("上位", "范围", "限定") and row.get(k) == "")]
    # Legacy captures declared only the endpoint types. An explicitly supplied
    # definition must be usable, even though the field is optional for replay.
    if kind == "关系" and "含义" in row and not _text(row["含义"]):
        missing.append("含义")
    return "缺少或无法读取" + "、".join(missing) + "。" if missing else ""


def _catalog(classes, relations):
    """沿用类库的单继承对照格式，关系两端引用类编号。先验上位链，再按族聚类。"""
    _, expanded = _expand(classes)
    sc = {"concepts": {}, "relations": {}}
    for group, items in (("concepts", classes), ("relations", relations)):
        for row in items:
            key, label, aliases = row["编号"], row["名称"], row.get("别名", [])
            if (not _visible(row) or not _text(key) or key in sc[group] or not _text(label) or not norm(label)
                    or not isinstance(aliases, list) or not all(map(_text, aliases))
                    or ("含义" in row and not _text(row["含义"]))):
                raise ValueError("已有名称、别名或编号无效")
            for alias in row.get("限定别名", []):
                if not _visible(alias) or not _text(alias["原词"]) or not _text(alias["范围"]):
                    raise ValueError("已有别名缺少适用范围")
            item = dict(label=label, aliases=aliases, active=True, definition=row.get("含义", ""))
            if group == "concepts":
                item.update(parent=row.get("上位"))
            else:
                item.update(left=row["起点"], right=row["终点"])
                if any(item[side] not in sc["concepts"] for side in ("left", "right")):
                    raise ValueError("已有关系缺少已知端点")
            sc[group][key] = item
    return sc, expanded


def _records(atoms):
    """保持原子和引用定位在同一复核摘要内。会话的内容指纹不充当版本号。"""
    records = []
    for atom in atoms:
        key, claim, refs, source = (atom[k] for k in ("编号", "完整陈述", "原话依据", "来源"))
        version = atom.get("版本")
        if (not _visible(atom) or not _version(version)
                or not _text(key) or not _text(claim) or not _located(atom, source)
                or not _visible(source) or not all(_visible(ref) for ref in refs)
                or atom.get("处理", "待复核") != "待复核" or atom.get("疑点")):
            raise ValueError("原子缺少完整陈述或原话依据")
        if str(version).startswith("候选:"):
            body = {k: atom[k] for k in ("来源", "完整陈述", "原话依据")}
            if version != "候选:" + _digest(body):
                raise ValueError("原子版本和内容不一致")
        locations = {}
        for r in refs:
            if "材料编号" in source:
                locations[f"{source['材料编号']}@{source['版本']}#{r['位置']}"] = r["位置"]
        records.append({"编号": key, "陈述": claim, "原话依据": refs,
                        "来源": source, "版本": atom.get("版本"), "核过的材料": locations})
    if len({r["编号"] for r in records}) != len(records):
        raise ValueError("原子编号重复")
    return records


# 只把版本、语气等线索用于发现可能误用的提案。它们不能证明一句话为真。
_VERSION = re.compile(r"(?:第?\d+(?:\.\d+)*版|版本[号为:]?\d+(?:\.\d+)*|[vV]\d+(?:\.\d+)+)$")
_NEG = re.compile(r"未(?!来)|不(?!同|仅|断|少|论|变)|没有|并非|否定|禁止|"
                  r"无(?:法|效|需|权|证据|依据|记录|明显)|\b(?:no|not|never|without)\b|n't\b", re.I)
# 仅识别限定里关于额外资料缺失的说明。原文和原子的否定检查不受影响。
_MISSING_CONTEXT = re.compile(r"(?:未|没有|不曾)(?:给出|说明|列出|讨论|涉及|披露|提到|提供|提及)"
                              r"(?=其[他它余]|另外|更多|进一步|额外)")
_VALUE_NOTE = re.compile(r"[；;，,。]\s*(?:未|没有)(?:给出|提供|列出|注明|披露|报告)"
                         r"具体的?(?P<quantity>[\u4e00-\u9fffA-Za-z]{0,10})值[。.]?\s*$")
_PLACEHOLDER = re.compile(r"占位(?!符)|临时借用|临时代用|\bplaceholder\b", re.I)

# Only remove the polarity cue in a repeated numeric *condition*. Never edit the
# statement or its citations. A missing subject, unit mismatch or mixed passage
# falls back to the conservative whole-sentence check.
_BOUND = re.compile(
    r"(?P<metric>(?<![a-zA-Z0-9_])[A-Za-z][A-Za-z0-9_]*|"
    r"(?:^|(?<=[，,。；;\s])|(?<=要求)|(?<=必须)|(?<=只有)|(?<=若))[\u4e00-\u9fff]{2,14})\s*"
    r"(?P<op>不超过|不高于|不低于|不大于|不小于)\s*"
    r"(?P<number>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>[%％]|℃|°C|mm|cm|km|ms|s|K|Hz|Pa|kPa|MPa|m/s|m|次|个|秒|天)?"
    r"(?=\s*(?:$|[。；;，,、]|且|并且|方可|方能|才能|时|的条件))")
_BOUND_CONTEXT = re.compile(r"须|条件|应当|只有|若|方可|才能|方能|要求|时|需|限于|判据|上限|下限")
_BOUND_UNCERTAIN = re.compile(r"是否|可能|能否|假设|也许|或许|大概|[?？]|并非|不一定|未必|[约近]\s*[0-9]")


def _check_threshold(row, atoms):
    """Can each original citation and the proposed scope prove the same numeric guard?"""
    if (row.get("极性") != "肯定" or not row["依据"]
            or re.search(r"超过|高于|低于|大于|小于|超出|等于|超限|证明|推出", row["关系"])):
        return False
    def guard(text):
        marks = list(_BOUND.finditer(text))
        if len(marks) != 1 or _BOUND_UNCERTAIN.search(text) or not _BOUND_CONTEXT.search(text):
            return None
        m = marks[0]
        if _NEG.search(text[:m.start("op")] + " " + text[m.end():]):
            return None
        paired = re.match(r"\s*[，,]?\s*((?:且|并且)[^，,。;；]*)", text[m.end():])
        metric = re.sub(r"^(?:必须|只有|若|要求)", "", m["metric"])
        if not metric:
            return None
        return (metric, m["op"], m["number"], m["unit"], paired[1].strip() if paired else "")
    expected = guard(row["限定"])
    return bool(expected) and all(
        atom["原话依据"] and guard(atom["陈述"]) == expected
        and all(guard(r["摘句"]) == expected for r in atom["原话依据"])
        for atom in (atoms[k] for k in row["依据"]))


def _placeholders(draft, atoms):
    """按原子编号、关系名定位模型已自报的占位。不能以整份待核文字的顺序猜指代。"""
    claims, relations = set(), set()
    for note in draft["待核"]:
        if not _PLACEHOLDER.search(note):
            continue
        refs = {key for key in atoms if re.search(r"(?<![A-Za-z0-9_])" + re.escape(key)
                                                  + r"(?![A-Za-z0-9_])", note)}
        names = {r["名称"] for r in draft["关系"] if r["名称"] in note}
        if refs:
            hits = {i for i, row in enumerate(draft["说法"], 1) if refs.intersection(row["依据"])}
            named = {i for i in hits if draft["说法"][i-1].get("关系") in names}
            claims.update(named or hits)
        elif names:
            relations.update(names)
        elif len(draft["说法"]) == 1:
            claims.add(1)
        else:
            raise ValueError("待核说明里有占位，无法定位具体说法")
    return claims, relations


def _negative_scope(row):
    scope = row["限定"]
    note = _VALUE_NOTE.search(scope)
    # 仅跳过独立的尾注。若主判断就是提供数值、未明说该判断或仍含否定，继续拦截。
    if (note and row.get("极性") == "肯定" and row["关系"] in scope[:note.start()]
            and not re.search(r"给出|提供|列出|注明|披露|报告", row["关系"])
            and not _NEG.search(note["quantity"])):
        scope = scope[:note.start()]
    return _NEG.search(_MISSING_CONTEXT.sub("", scope))


_GROUP_COMPARISON = re.compile(
    r"(?P<group>[\u4e00-\u9fffA-Za-z]{1,12}组)(?:比|较)未(?P=group)"
    r"(?:先|更早|更晚|(?:早|晚|提前|推迟)\d+(?:\.\d+)?(?:秒|分钟|小时|天|周|月|年|次(?:循环)?))")
_NON_ASSERTION = re.compile(r"假如|如果|若|推测|预计|计划|猜测|待核|待验证|据称|或将|预期|设想|声称|证据不足")


def _group_comparison(row, atoms):
    """“未”仅修饰成对组名。比较方向、差值、动作和对象须逐字可查。"""
    if row.get("极性") != "肯定" or not row["依据"]:
        return False
    action, obj = row["关系"], row["宾语"]
    scope = re.sub(r"[ \t]+", "", row["限定"]).rstrip("。")
    context, _, comparison = scope.rpartition("，")
    pair = _GROUP_COMPARISON.match(comparison)
    if (not pair or row["主语"] not in ("组别", "组", pair["group"])
            or comparison[pair.end():] not in (action, action + obj)):
        return False
    expected = pair[0] + action + obj
    if _NEG.search(context + pair["group"] + action + obj) or "没" in expected:
        return False

    def matches(text):
        text = re.sub(r"[ \t]+", "", text).rstrip("。")
        prefix, _, clause = text.rpartition("，")
        if (clause != expected or _NEG.search(prefix) or _BOUND_UNCERTAIN.search(text)
                or _NON_ASSERTION.search(text) or re.search(r"[没，,。；;\n]", prefix)):
            return False
        # 限定可省去前句的另一动作，但必须保留原有的对象及工况。
        if prefix == context:
            return True
        head = re.sub(r"只?在(?=\d)", "", prefix, count=1)
        return context.endswith("下") and head.startswith(context) and not re.search(r"下|\d", head[len(context):])

    return all(atom["原话依据"] and matches(atom["陈述"])
               and all(matches(r["摘句"]) for r in atom["原话依据"])
               for atom in (atoms[k] for k in row["依据"]))


def _direct_denial(row, records):
    """只认能逐字对应两端的直接否定。省略主语、双重否定和相反引文留待复核。"""
    subject, action, obj = (re.escape(row[k]) for k in ("主语", "关系", "宾语"))
    # 主语用类别名时，只从独立限定项取唯一的具体编号，原子和引文仍须逐字对应。
    named = {part.strip() for part in re.split(r"[，,。;；]", row["限定"])
             if re.fullmatch(subject + r"(?:[甲乙丙丁戊己庚辛壬癸]|[A-Za-z]\d*|\d+)", part.strip())}
    if len(named) > 1:
        return False
    if named:
        subject = re.escape(next(iter(named)))
    # 关系名已逐字包含末尾宾语时，原文必须给出完整关系名。只拆出动作核查冲突，
    # 不改写提案，也不为较短的动作、相近宾语或省略的主语补字。
    embedded = row["关系"] != row["宾语"] and row["关系"].endswith(row["宾语"])
    verb = action.removesuffix(obj) if embedded else action
    predicate = action if embedded else action + r"\s*" + obj
    # 仅持续性动作接明确终点时，“至”和“到”可互换。不能泛化到“检测到”等结果补语。
    endpoint = (re.fullmatch(r"(?:跟踪|追踪|随访|持续|延续|延长|推迟)[至到]", verb)
                and re.search(r"(?:终点|末期|末尾|截止日|结束时|期末|年末|月末|月底|年底)$", obj))
    owner = None
    if endpoint or embedded:
        if endpoint:
            verb = verb[:-1] + "[至到]"
            if not embedded:
                predicate = verb + r"\s*" + obj
        mention = re.compile(rf"{verb}\s*{obj}|{subject}.*(?:{verb}|{obj})", re.I)
        owner = re.fullmatch(r"([^，,。;；]+)的" + subject, row["限定"].rstrip("。"))
        if _BOUND_UNCERTAIN.search(row["限定"]) or _NON_ASSERTION.search(row["限定"]):
            return False
    direct = re.compile(subject + r"\s*(?P<denial>(?:并|也|仍|尚|均|都)?(?:未|不|没有|并非)"
                        r"(?:曾|再|实际|进行|继续)?|(?:did|does|do)(?:\s+not|n't)|never|not)?\s*"
                        + predicate + r"\s*$", 0 if embedded else re.I)

    def agrees(texts):
        found = False
        identified = not (embedded and owner)
        for text in texts:
            if not identified and text.strip().startswith(owner[1]):
                identified = True
            for clause in re.split(r"[，,。.;；!！\n]", text):
                match = direct.search(clause)
                if (endpoint or embedded) and mention.search(clause):
                    if not match or _BOUND_UNCERTAIN.search(text) or _NON_ASSERTION.search(text):
                        return False
                    # 允许原子依据上文补出主体的归属，但不得混用其他对象或转述条件。
                    prefix = clause[:match.start()].strip()
                    if prefix and (not prefix.endswith("的") or prefix + row["主语"] not in row["限定"]):
                        return False
                    body = text.strip().rstrip("。.!！")
                    if clause.strip() != body:
                        # 允许同一引文的首句交代主体归属。直接否定必须独立成句。
                        context, sep, last = body.partition("。")
                        if not (embedded and owner and sep and last.strip() == clause.strip()
                                and context.startswith(owner[1])):
                            return False
                if not match:
                    continue
                prefix = clause[:match.start()]
                if not match["denial"] or _NEG.search(prefix) or re.search(r"是否|可能|假如|如果", prefix):
                    return False
                found = True
        return found and identified

    return all((not owner or atom["陈述"].startswith(owner[0]))
               and agrees([atom["陈述"]]) and agrees(r["摘句"] for r in atom["原话依据"])
               for atom in records)


def _polarity_issue(row, atoms):
    """有否定线索、混合引文或标记不一致时不推定肯定关系。"""
    flag = row.get("极性")
    if "极性" in row and flag not in ("肯定", "否定"):
        return "原文的肯定或否定尚待核实。"
    if _NEG.search(row["关系"]):
        return "请把否定单列到极性字段，避免把否定两次读成肯定。"
    quoted = [any(_NEG.search(r["摘句"]) for r in atoms[k]["原话依据"]) for k in row["依据"]]
    claims = [bool(_NEG.search(atoms[k]["陈述"])) for k in row["依据"]]
    if flag == "否定":
        if not all(quoted) or not all(claims):
            return "否定说法缺少一致的原子和原文依据。"
        if not _direct_denial(row, (atoms[k] for k in row["依据"])):
            return "原文或原子中的否定未能直接对应主语、关系与宾语，保留原意待核。"
    elif ((any(quoted) or any(claims) or _negative_scope(row))
          and not _check_threshold(row, atoms) and not _group_comparison(row, atoms)):
        return "陈述、限定或引文含否定线索，不能作肯定关系使用。"
    return ""


def _context_object_issue(row, atoms):
    """若所有原子与引文都只在前置情境提到宾语，不能把它当作主句的属性值。"""
    if row.get("极性") == "否定":
        return ""
    subject, action, obj = (_compact(row[k]) for k in ("主语", "关系", "宾语"))
    attribute = re.fullmatch(r"(?:具有|拥有|带有|含有)(.+)", action)
    if not attribute:
        return ""

    def only_in_context(text):
        head, comma, body = _compact(text).partition(",")
        return (comma and head.endswith(("时", "条件下", "情况下", "过程中"))
                and obj in head and obj not in body and subject not in head and subject in body
                and attribute[1] in body and action not in body)

    for key in row["依据"]:
        atom = atoms[key]
        if not only_in_context(atom["陈述"]) or not all(only_in_context(r["摘句"]) for r in atom["原话依据"]):
            return ""
    return f"宾语「{obj}」只出现在情境限定中，主句描述的是「{attribute[1]}」，需核对关系及其对象。"


def _alias_issue(row, atoms):
    """反例足以阻止合并。两个名词同现从来不是同义证据。"""
    first, second = (re.escape(_compact(row[k])) for k in ("原词", "对应"))
    negative = r"(?:并非|并不是|不是|不等于|不同于|不可等同于|不能等同于|≠|isnot|differsfrom)"
    denied = re.compile(f"(?:{first}{negative}{second}|{second}{negative}{first})")
    for key in row["依据"]:
        atom = atoms[key]
        if any(denied.search(_compact(line))
               for line in (atom["陈述"], *(r["摘句"] for r in atom["原话依据"]))):
            return "依据明确区分这两个术语，不能按别名归并。"
    return ""


def _experience_outcome_issue(row, atoms):
    """Only block explicit contradictions. A missing outcome cannot prove success or failure."""
    if (row.get("极性") != "肯定"
            or not re.search(r"有效|生效|奏效|成功|失败|解决|改善|提高|降低|消除|导致", row["关系"])):
        return ""
    unresolved = re.compile(r"仅(?:为)?(?:建议|计划|设想)|只(?:是|提出了?)(?:建议|计划|设想)|"
                            r"(?:效果|结果|成效)(?:仍|尚|有|还)?(?:不确定|待(?:核实|验证|确认)|未知|不明)")
    for key in row["依据"]:
        atom = atoms[key]
        if unresolved.search(atom["陈述"]) or any(unresolved.search(r["摘句"]) for r in atom["原话依据"]):
            return "依据中有建议或结果待定的说明，先核实该次尝试和实际效果。"
    return ""


def _isolate(draft, records, targets):
    """先验全局标识，再按上位链、关系端点和具体说法逐级隔离。"""
    atoms = {r["编号"]: r for r in records}
    documents = {_compact(r["来源"]["材料编号"]) for r in records if "材料编号" in r["来源"]}
    for section in _FIELDS:
        if any(not set(row["依据"]) <= atoms.keys() for row in draft[section]):
            raise ValueError("依据指向未授权的原子")
    concepts = {row["名称"]: row for row in draft["概念"]}
    if len(concepts) != len(draft["概念"]):
        raise ValueError("重名导致依赖无法定位")
    # 关系只能被说法引用。所有重名声明及其依赖一并隔离，不凭端点、排列先后或依据代选。
    counts = Counter(row["名称"] for row in draft["关系"])
    repeated = {name for name, count in counts.items() if count > 1}
    placeholder_claims, placeholder_relations = _placeholders(draft, atoms)
    remaining = {name: [] for name in _FIELDS}
    remaining["待核"] = draft["待核"]
    stopped = []

    def keep_or_hold(kind, i, row, reason):
        if reason:
            stopped.append(dict(类型=kind, 原序号=i, 原因=reason, 依据=row["依据"], 原提案=row))
        else:
            remaining[kind].append(row)

    # 有依赖的类即使先于上位类出现，也能查到整条上位链。
    lineage = {}
    for i, row in enumerate(draft["概念"], 1):
        here, path, reason = row["名称"], set(), ""
        while here:
            if here in path:
                raise ValueError("上位链循环")
            if here not in concepts:
                reason = f"上位「{here}」不存在。"
                break
            item = concepts[here]
            issue = _incomplete("概念", item)
            if issue:
                reason = f"「{here}」{issue}"
                break
            if (item.get("类型", "类别") != "类别" or _VERSION.search(_compact(here))
                    or _instance(here, item["含义"], documents)):
                reason = f"「{here}」疑似具体对象、版本或类型未定，不能直接用作类别。"
                break
            path.add(here)
            here = item["上位"]
        if not reason:
            lineage[row["名称"]] = path
        keep_or_hold("概念", i, row, reason)

    usable = {}
    for i, row in enumerate(draft["关系"], 1):
        reason = _incomplete("关系", row)
        if row["名称"] in repeated:
            reason = "关系重名，无法唯一定位声明，需核实各自的含义和端点。"
        elif row["名称"] in placeholder_relations or _PLACEHOLDER.search(row["名称"]):
            reason = "本轮将该关系标为占位，不能用于连接对象。"
        if not reason and row.get("含义"):
            existing = targets.relations.get(norm(row["名称"]), ())
            if len(existing) == 1:
                definition = targets.sc["relations"][next(iter(existing))]["definition"]
                if definition and _compact(definition) != _compact(row["含义"]):
                    reason = "与已有同名关系的定义文字不同，请核对动作与方向后再复用。"
        if not reason:
            bad = [s for s in ("起点", "终点") if row[s] not in lineage]
            if bad:
                reason = "、".join(bad) + "未声明或其类别已暂停。"
        if not reason:
            usable[row["名称"]] = row
        keep_or_hold("关系", i, row, reason)
    for i, row in enumerate(draft["别名"], 1):
        reason = _incomplete("别名", row)
        if not reason and row["对应"] not in lineage:
            reason = "对应类别不可用。"
        if not reason:
            reason = _alias_issue(row, atoms)
        keep_or_hold("别名", i, row, reason)
    for i, row in enumerate(draft["说法"], 1):
        reason = _incomplete("说法", row)
        if i in placeholder_claims or (not reason and _PLACEHOLDER.search(row["限定"])):
            reason = "模型注明该说法仅为占位，不能据此建立关系。"
        if reason:
            keep_or_hold("说法", i, row, reason)
            continue
        relation = usable.get(row["关系"])
        if row["关系"] in repeated:
            reason = "所用关系重名，暂不选用任一声明。" + _polarity_issue(row, atoms)
        elif relation is None:
            reason = "所用关系未声明或已暂停。"
        else:
            issues = []
            for term, side in (("主语", "起点"), ("宾语", "终点")):
                if relation[side] not in lineage.get(row[term], ()):
                    issues.append(f"{term}「{row[term]}」未能对齐{side}「{relation[side]}」或其子类。")
            reason = ("".join(issues) or _experience_outcome_issue(row, atoms)
                      or _polarity_issue(row, atoms) or _context_object_issue(row, atoms)
                      or targets.check(i, row, concepts, lineage))
        keep_or_hold("说法", i, row, reason)
    return remaining, stopped


def _proposals(draft, audit, classes, sc, pending):
    peers = {kind: {r["名称"]: dict(label=r["名称"], active=True) for r in draft[kind]}
             for kind in ("概念", "关系")}

    def proposal(kind, row, action, **extra):
        if kind in peers:
            name = row["名称"]
            extra["同批近名"] = rank(peers[kind], name, skip=name)
            if any(hit["same"] for hit in extra["同批近名"]):
                pending.append(f"{kind}「{name}」在同一批有疑似同义项，分清含义前不合并。")
                action = "同批近名待辨"
                if kind == "概念":
                    matches.pop(name, None)
        return {"类型": kind, "依据": list(row["依据"]), "候选": deepcopy(row),
                "建议": action, "仅供复核": True, **extra}

    matches = {}
    for check in audit["名称复核"]:
        row = check["原候选"]
        name = row["名称"]
        hits = rank(sc["concepts"], name)
        action = check["处理"]
        extra = {"近名": hits, "复核标识": check["复核标识"]}
        if "要素" in row:
            extra["模型字段预比"] = compare(dict(row["要素"], 名称=name), classes)
        inspected = check.get("对照", {})
        exact = {h["key"] for h in hits if h["same"]}
        if action == "复用" and (not exact or exact == {inspected["最接近类"]}):
            matches[name] = inspected["最接近类"]
        elif exact and (action in ("复用", "提议大类", "提议子类", "补对照要素")
                        or len(exact) > 1):
            action = "同名或别名待辨"
        elif action == "补对照要素" and not classes:
            action = "首版概念草案"
        if exact:
            extra["建模线索"] = "同名或别名候选，先核对定义和约束"
        elif row["上位"]:
            extra["建模线索"] = "子类候选，核实区别是否稳定"
        elif classes:
            extra["建模线索"] = "独立类别候选，核实已有类别能否表达"
        else:
            extra["建模线索"] = "从原子提出首版类别"
        if action not in ("复用", "提议子类", "提议大类", "补通用属性"):
            reason = inspected.get("待核原因") or action
            pending.append(f"概念「{name}」{reason}")
        yield proposal("概念", row, action, **extra)

    for check in audit["关系复核"]:
        row = check["原关系"]
        hits = rank(sc["relations"], row["名称"])
        exact = [h["key"] for h in hits if h["same"]]
        action = check["处理"]
        if action != "暂缓采用" and exact:
            if len(exact) != 1 or not all(row[k] in matches for k in ("起点", "终点")):
                action = "关系重名或端点归类待核"
            else:
                target = sc["relations"][exact[0]]
                compatible = all(target[side] in Vocabulary.lineage(sc, matches[row[k]])
                                 for k, side in (("起点", "left"), ("终点", "right")))
                action = "端点符合，核对关系含义" if compatible else "端点与已有关系不符，暂缓采用"
        pending.append(f"关系「{row['名称']}」{action}")
        yield proposal("关系", row, action, 近名=hits)
    for check in audit["别名复核"]:
        row = check["原别名"]
        pending.append(f"别名「{row['原词']}」{check['处理']}")
        yield proposal("别名", row, check["处理"], 全局替换=False, 近名=rank(sc["concepts"], row["原词"]))
    for check in audit["说法复核"]:
        statement = check["原说法"]
        polarity = statement.get("极性", "未标注")
        if polarity == "否定":
            check.pop("候选表达", None)
            check.update(直接等同=False, 建议="否定说法，保留完整限定与否定标记，不建立肯定关系")
        yield proposal("说法", statement, check["建议"], 极性=polarity, 可作证据=False)


def propose_ontology(comparison, *, model=None, classes=(), relations=(), annotations=None,
                     limit=24, embed=None):
    """一轮 model(system, payload) 返回 DISCOVER 格式的字典或 JSON 文本。

    classes 和 relations 是调用方已授权的在用定义。只认独立传入的复核标注，
    格式沿用 ontology_stage.stage。模型不能指定区别稳定、共同属性归属或批准。
    """
    out = deepcopy(comparison)
    out.update(允许直接写入=False, 本体提案=[], 本体核验={"状态": "无原子", "隔离项": []})
    pending = out["待核"]

    def stop(reason):
        out["本体核验"].update(状态="暂停", 暂停原因=reason)
        pending.append("本体待核。" + reason)
        return out

    if comparison.get("允许直接写入") is not False or not _visible(comparison):
        return stop("需要只读的核对报告。")
    if not out["原子"]:
        return out
    if model is None:
        return stop("本轮未提供本体建模模型。")
    try:
        records = _records(out["原子"])
        classes, relations = list(classes), list(relations)
        sc, expanded = _catalog(classes, relations)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
        return stop("请核对原子依据、已有类的继承和已有关系的端点。")
    # 不传 04 的旧记录、模型对照草稿、复核标注或库外材料。
    system = Path(__file__).with_suffix(".md").read_text(encoding="utf-8")
    atoms = [{"编号": r["编号"], "完整陈述": r["陈述"],
              "原话依据": [ref["摘句"] for ref in r["原话依据"]]} for r in records]
    try:
        fragment = select_fragment(out["问题"], atoms, classes, relations, limit=limit, embed=embed)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
        return stop("本体候选检索失败，请核对输入和候选数量。")
    retrieval = dict(已有类数=len(classes), 已有关系数=len(relations),
                     送审类数=len(fragment["classes"]), 送审关系数=len(fragment["relations"]),
                     种子上限=limit, 已截取=fragment["truncated"], 命中=fragment["matches"],
                     提醒=fragment["warnings"])
    out["本体核验"]["候选检索"] = retrieval
    payload = {"问题": out["问题"], "原子": atoms,
               "已有类": fragment["classes"], "已有关系": fragment["relations"]}
    raw = model(system, deepcopy(payload))
    try:
        draft = _draft(deepcopy(raw))
        targets = TargetReview(sc, expanded)
        draft, blocked = _isolate(draft, records, targets)
        out["本体核验"]["隔离项"] = blocked
        for item in blocked:
            pending.append(f"本体待核。{item['类型']}第 {item['原序号']} 项。{item['原因']}")
        if blocked and not any(draft[k] for k in _FIELDS):
            return stop("本轮提案均需先核对，保留原子与隔离原因。")
        # 将问题和关系列入原有 stage 的输入摘要，过期标注不得跨版本生效。
        scope = {"对照": [], "问题": out["问题"], "已有关系": relations}
        if blocked:
            scope["隔离摘要"] = _digest(blocked)
        audit = stage(draft, records, scope, classes, annotations)
        represented = {key for kind in _FIELDS for row in draft[kind] for key in row["依据"]}
        audit.update(状态="部分暂停" if blocked else "完成", 隔离项=blocked, 关系目标核对=targets.results,
                     候选检索=retrieval, 未建模原子=[r["编号"] for r in records if r["编号"] not in represented])
        out["本体核验"] = audit
        if "暂停原因" in audit:
            return stop(audit["暂停原因"])
        audit["已有分组"] = {k: clusters(sc, k) for k in sc}
        audit["规模提醒"] = []
        for group, kind in (("concepts", "概念"), ("relations", "关系")):
            count = len(sc[group])
            if count >= REMINDERS[group]:
                audit["规模提醒"].append(f"在用{kind}已有 {count} 项，建议检查近名和分组，仍可继续提案。")
        notes = list(draft["待核"])
        lost = {i["原提案"]["关系"] for i in blocked
                if i["类型"] == "说法" and _text(i["原提案"].get("关系"))}
        lost.difference_update(x["关系"] for x in draft["说法"])
        for check in audit["关系复核"]:
            if check["原关系"]["名称"] in lost:
                check["处理"] = "暂缓采用"
                check["原因"].append("引用该关系的说法都已隔离，保留定义待核。")
        audit["统计"]["暂缓关系"] = sum(x["处理"] == "暂缓采用" for x in audit["关系复核"])
        notes.extend(item["reason"] for item in audit["草案检查"]["problems"] if item["level"] == "待核")
        out["本体提案"] = list(_proposals(draft, audit, classes, sc, notes))
        out["本体映射摘要"] = mapping_stamp(out)
        pending.extend("本体待核。" + msg for msg in dict.fromkeys(notes))
    except (ValueError, TypeError, KeyError, RecursionError, AttributeError):
        return stop("草案、引用或核对要素无效，不按名称自动归类。")
    return out
