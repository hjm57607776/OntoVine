"""原子候选的只读写入前检查。未触发规则仍要复核，绝不改写原话或发布。"""
from copy import deepcopy
import re
import unicodedata


_ID = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]+[-_]?\d+[A-Za-z0-9_-]*|[A-Z0-9]+\s*[批组])")
# An English sentence-ending period does not make "$120." a dotted identifier.
_NUMBER = re.compile(r"(?<![A-Za-z0-9.])[-+]?\d+(?:\.\d+)?"
                     r"(?:(?![A-Za-z0-9]|\.(?=\S))|(?=(?:kg|mg|g|km|cm|mm|m|ms|ml|mL|L|kWh|kW|W|MPa|kPa|Pa|Hz|MHz|h|s)(?![A-Za-z0-9])))")
_SCOPE = re.compile(r"^(?:本轮|下面|后面|本次)?(?:只讨论|只说|仅讨论|只限|仅限|仅针对|仅本次)[^。！？；，]{1,90}。")
_POINTER = re.compile(r"^(?:请|先把|把|这次)?(?:它(?!们)|那份|这份|这个|那个|该项)")
_MULTI = re.compile(r"、|以及|另一|两(?:个|种|组|台|份)|和(?:一|另|[A-Za-z])|与(?:一|另|[A-Za-z])")
_TREND = re.compile(r"^(?:这|那)(?:个|一|种)(?:数值|变化|实验|试验|整体|观测)?(?:现象|趋势|规律|序列)")
_SERIES = re.compile(r"(?<![a-zA-Z0-9.])[-+]?\d+(?:\.\d+)?(?:\s*、\s*[-+]?\d+(?:\.\d+)?)+(?![a-zA-Z0-9.])")


def _cited_series(pointer, previous, quotes):
    """A cited sequence may describe one trend. Never guess which individual value was meant."""
    if not _TREND.match(pointer) or not previous or not any(
            ref['摘句'].strip()==previous.strip() for ref in quotes):
        return False
    if re.search(r"分别|各自|两者|不同|各组|各台|对照组|两个|多组",previous):
        return False
    rest,count=_SERIES.subn("序列",previous)
    # Named input settings separated by a list mark do not enumerate observed objects.
    rest=re.sub(r"(?<=\d)、(?=(?:初值|初始值|步长|次数|精度|迭代数|时间步长)\s*[为=:：]?\s*[-+]?\d)", "，", rest)
    return (count==1 and not _MULTI.search(rest)
            and bool(re.search(r"逐[次步渐]|依次|序列|每步|连续|逐轮|每轮|递[增减]",rest)))
_SAME = re.compile(r"(?:同一|同一份|这|该|上述)(批|组|台|份)")


def _tokens(pattern, text):
    return {re.sub(r"\s+", "", x) for x in pattern.findall(unicodedata.normalize("NFKC", text))}


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


_RULE_POINTER = re.compile(r"^这(?:个|项|条)(?:标准|判据|规则|要求|限制|阈值)")
_RULE_NOUN = re.compile(r"标准|判据|规则|要求|阈值|上限|下限|需满足|必须")
_BOUND = re.compile(r"不得超过|不超过|不高于|不低于|至少|至多|超过|大于|小于|[<>≤≥]")
_ALTERNATIVES = re.compile(r"分别|各自|另一|另有|或|两(?:个|种|组|项|条|套)(?:标准|判据|规则|要求|限制|阈值)|多个|不同|、")


def _cited_single_rule(pointer, previous, quotes, previous_id):
    """A pointer to a rule must include the adjacent, unambiguous bound verbatim."""
    if not _RULE_POINTER.match(pointer) or not previous_id:
        return False
    if len(_RULE_NOUN.findall(previous)) != 1 or len(_BOUND.findall(previous)) != 1:
        return False
    last = re.split(r"[。！？；]", previous.strip().rstrip("。！？；"))[-1].strip()
    if _ALTERNATIVES.search(last) or _POINTER.match(last) or last.startswith(("前者", "后者", "其中", "该", "其")):
        return False
    if not (_RULE_NOUN.search(last) and _BOUND.search(last) and len(_NUMBER.findall(last)) == 1):
        return False
    return any(q["消息号"] == previous_id and last in q["摘句"] for q in quotes)


def _scope_checks(statement, quotes, messages, order):
    problems, question = [], ""
    evidence = "\n".join(q["摘句"] for q in quotes)
    missing = _tokens(_ID, statement) - _tokens(_ID, evidence)
    if missing:
        problems.append("摘句没有覆盖对象 " + "、".join(sorted(missing)))
    numbers = _tokens(_NUMBER, statement) - _tokens(_NUMBER, evidence)
    if numbers:
        problems.append("摘句没有覆盖数值 " + "、".join(sorted(numbers)))

    for q in quotes:
        key, text = q["消息号"], q["摘句"]
        whole = messages[key]["原话"]
        earlier = order[:order.index(key)]
        start = whole.index(text)
        before = [messages[k]["原话"] for k in earlier] + [whole[:start]]
        context = [p for p in before if p.strip()]
        if (_POINTER.match(text.strip()) and context and (_MULTI.search(context[-1]) or
                _RULE_POINTER.match(text.strip()) and (_ALTERNATIVES.search(context[-1]) or len(_BOUND.findall(context[-1]))>1))
                and not _cited_series(text.strip(),context[-1],quotes)
                and not _cited_single_rule(text.strip(),context[-1],quotes,
                                           earlier[-1] if earlier and not whole[:start].strip() else None)):
            problems.append("前文有多个对象，本轮仅用单数指代")
            question = "这里具体指哪一个对象？"
        for marker in _SAME.finditer(text):
            noun = marker.group(1)
            if noun in "批组" and not any(k.endswith(noun) for k in _tokens(_ID, evidence)):
                if any(k.endswith(noun) for k in _tokens(_ID, "\n".join(context))):
                    problems.append("指代所需的对象仍在引文之外")
        scope = _SCOPE.match(whole.strip())
        if scope:
            clause = scope.group()
            required = _tokens(_ID, clause) | _tokens(_NUMBER, clause)
            if len(whole.strip()) > len(clause) and text.strip() == clause and len(quotes) == 1:
                problems.append("范围可能与后面的陈述拆开")
            elif start >= len(clause) and clause not in evidence:
                problems.append("引文漏掉同一消息开头的适用范围")
            elif required - (_tokens(_ID, statement) | _tokens(_NUMBER, statement)):
                problems.append("陈述未带上原话开头的对象或数值限定")
        if re.search(r"^(?:我)?(?:怀疑|瞎猜|猜测)", text) and re.search(r"没有|未做|没做", text):
            problems.append("缺少验证的猜测可能被单独立项")
        if len(quotes) == 1 and re.search(r"转述|复述", text) and earlier:
            problems.append("转述可能被另列成独立陈述")
    return list(dict.fromkeys(problems)), question


def inspect_atom_batch(source, output, *, human_ids):
    """human_ids 由调用方的可信消息元数据给出，模型无权指定。返回值仅供授权复核者查看。"""
    report = {"原始消息": deepcopy(source), "原始返回": deepcopy(output),
              "整份挂起": [], "逐条": [], "允许直接写入": False}
    failures = report["整份挂起"]
    if not isinstance(source, dict) or any(not isinstance(source.get(k), list) for k in ("必要前文", "本轮消息")):
        failures.append("输入消息结构错误")
        return report
    messages = {}
    for item in source["必要前文"] + source["本轮消息"]:
        if (not isinstance(item, dict) or not all(_nonempty(item.get(k)) for k in ("消息号","发言人","原话"))
                or item["消息号"] in messages):
            failures.append("原始消息缺字段或消息号重复")
            return report
        messages[item["消息号"]] = item
    current = {m["消息号"] for m in source["本轮消息"]} & set(human_ids)
    if (not isinstance(output, dict) or set(output) != {"候选", "待澄清"}
            or not all(isinstance(v, list) for v in output.values())):
        failures.append("返回字段不合约定，保留整份返回")
        return report
    for q in output["待澄清"]:
        if (not isinstance(q, dict) or set(q) != {"问题", "消息号"} or not _nonempty(q["问题"])
                or not isinstance(q["消息号"], list)
                or not all(_nonempty(k) and k in messages for k in q["消息号"])
                or not current.intersection(q["消息号"])):
            failures.append("澄清项或相关消息号无效")
            return report
    for index, row in enumerate(output["候选"], 1):
        reasons, locations, question = [], [], ""
        if (not isinstance(row, dict) or set(row) != {"完整陈述", "原话依据"}
                or not _nonempty(row["完整陈述"]) or not isinstance(row["原话依据"], list)
                or not row["原话依据"]):
            reasons.append("候选字段不完整或越界")
        else:
            for ref in row["原话依据"]:
                if (not isinstance(ref, dict) or set(ref) != {"消息号","摘句"}
                        or not all(_nonempty(v) for v in ref.values()) or ref["消息号"] not in messages):
                    reasons.append("消息号或引文无效")
                    continue
                k, quote = ref["消息号"], ref["摘句"]
                raw = messages[k]["原话"]
                pos = raw.find(quote)
                if pos < 0 or raw.find(quote, pos+1) >= 0:
                    reasons.append("摘句无法唯一定位")
                elif k not in human_ids:
                    reasons.append("引文来自未经认可的发言者")
                else:
                    locations.append({"消息号": k, "起": pos, "止": pos+len(quote)})
            if not current.intersection(r["消息号"] for r in locations):
                reasons.append("缺本轮人类原话")
            if not reasons:
                reasons, question = _scope_checks(row["完整陈述"], row["原话依据"], messages, list(messages))
        report["逐条"].append({"序号": index, "定位": locations, "疑点": reasons,
                              "处理": "待澄清" if question else "挂起" if reasons else "待复核",
                              "建议追问": question})
    return report
