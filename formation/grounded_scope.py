"""只比较可见文本写明的适用条件。相符不能证明同题、结论正确或原件有效。"""
from decimal import Decimal
import re
import unicodedata


_LEFT = r"(?<![a-zA-Z0-9_])"
_RIGHT = r"(?![a-zA-Z0-9_])"
_VERSION_NUMBER = r"[0-9]{1,12}(?:\.[0-9]{1,12}){0,5}"
_VERSION = re.compile(
    rf"{_LEFT}(?:(?:version|ver\.?|release|v|版本)\s*[:#]?\s*(?P<op><=|>=|[=<>≤≥])?\s*"
    rf"(?P<version>{_VERSION_NUMBER})|(?P<edition>{_VERSION_NUMBER})\s*版){_RIGHT}(?!\.\d)", re.I)
_CODE = re.compile(_LEFT + r"[A-Za-z]{1,20}[-_]?\d+[A-Za-z0-9_-]*" + _RIGHT)
_OBJECT = re.compile(
    _LEFT + r"(?P<kind>(?i:group|team|project|model|device|batch|site|region|plan|"
    r"sample|server|node|case|account|tenant|experiment|dataset|cluster)|"
    r"分组|组别|项目|型号|设备|批次|区域|方案|样本|服务器|节点|账户|实验|数据集)"
    r"(?:\s*(?:[:=#]|为)\s*|\s+|(?<=[一-鿿]))"
    r"(?P<name>[A-Z0-9][A-Za-z0-9_-]{0,40}|[a-z]|[甲乙丙丁])" + _RIGHT)
_GROUP = re.compile(_LEFT + r"([A-Z0-9]+|[甲乙丙丁])\s*(组|批)")
_DECIMAL = r"[-+]?[0-9]+(?:\.[0-9]+)?"
_UNIT = (r"(?:%|°[CF]|[kKMGT]?i?[Bb]|[kMGT]?Hz|[kM]?Pa|kg|mg|g|km|cm|mm|m|"
         r"ms|s|h|seconds?|mins?|minutes?|hours?|days?|years?|毫秒|秒|分钟|小时|天|年|岁|米|千克)")
_NUMBER = re.compile(rf"(?<![A-Za-z0-9_.]){_DECIMAL}(?!\.\d)(?:\s*{_UNIT}{_RIGHT}|{_RIGHT})")
_KEY = r"[a-zA-Z][a-zA-Z0-9_-]{0,39}|[一-鿿]{1,12}"
_OP = r"<=|>=|[=<>≤≥]|不小于|不超过|至少|至多|大于|小于|为|等于|(?i:at least|at most|more than|less than)"
_PARAM = re.compile(
    rf"{_LEFT}(?P<key>{_KEY})\s*(?:is\s+)?(?P<op>{_OP})\s*"
    rf"(?P<value>{_DECIMAL})(?![.,]\d)(?:\s*(?P<unit>{_UNIT}))?{_RIGHT}")
_STATE = re.compile(
    rf"{_LEFT}(?P<key>{_KEY})\s*(?:(?P<link>(?i:is)\s+|[=:]\s*|为))?"
    r"(?P<value>(?i:\b(?:enabled|disabled|on|off|true|false)\b)|开启|关闭|启用|禁用)")
_OPTION = re.compile(
    rf"{_LEFT}(?P<key>{_KEY})\s*=\s*(?P<value>[a-zA-Z][a-zA-Z0-9_-]{{0,39}})"
    r"(?=\s|[?,;!。]|[.](?!\w)|$)")
_WITH = re.compile(
    _LEFT + r"(?P<op>with(?:out)?)\s+(?:the\s+|an?\s+)?(?P<key>[a-z][a-z0-9_-]*)"
    r"(?=\s*(?:[,.;?!。]|$))", re.I)
_CONDITION = re.compile(
    r"\b(?:if|unless|except|provided that|assuming|only (?:for|on|in)|with(?:out)?|"
    r"when(?!\s+(?:can|will|did|do|is|are|was|should|would)\b))\b|"
    r"如果|若|当(?!.?前)|仅限|仅在|除非|不含|不适用|只适用|前提是", re.I)
_NEG = re.compile(r"\b(?:no|not|never|cannot|[a-z]+n't|without|except|unless|excluded?)\b"
                  r"|没有|禁止|未|非|不(?!小于|超过|同)|无", re.I)
_AMBIGUOUS = re.compile(
    r"\b(?:except|unless|excluding|instead of|rather than|versus|vs|between|"
    r"or(?!\s+(?:later|newer|higher|earlier|older|lower)\b)|"
    r"roughly|about(?=\s+\d)|approximately|around)\b|除非|排除|不适用|对比|或者|大约|约为|≈", re.I)
_ASKED_STATE = re.compile(r"(?:^|[.?!;\n])\s*(?:is|are|was|were|should|can)\s+(?:the\s+)?$", re.I)
_OPERATOR = {"≤": "<=", "≥": ">=", "不小于": ">=", "不超过": "<=", "至少": ">=", "至多": "<=",
             "大于": ">", "小于": "<", "为": "=", "等于": "=", "at least": ">=", "at most": "<=",
             "more than": ">", "less than": "<", "before": "<", "after": ">", "since": ">=",
             "starting from": ">=", "starting with": ">=", "earlier than": "<", "later than": ">"}
_PREFIX = re.compile(
    rf"(?P<op>{_OP}|before|after|since|starting (?:from|with)|earlier than|later than)\s*$", re.I)
_VERSION_SUFFIX = re.compile(
    r"\s*(\+|以上|以下|之前|之后|(?:or|and)\s+(?:later|newer|higher|earlier|older|lower)\b)", re.I)
_CONJUNCTION = re.compile(r"\b(?:the|a|an|and|is|in|on|for|under)\b|为|时|且|并且|在|下", re.I)
_CHINESE_PREFIX = re.compile(r"^(?:如果有|如果|若|当|在|仅当|且)")


def _unique(values):
    return list(dict.fromkeys(values))


def _version_bound(text, match):
    left, right = text[:match.start()], text[match.end():]
    prefix, suffix = _PREFIX.search(left), _VERSION_SUFFIX.match(right)
    op = _OPERATOR.get(match["op"], match["op"]) or "="
    if prefix:
        op = prefix["op"].casefold()
        op = _OPERATOR.get(op, op)
        left = left[:prefix.start()]
    if suffix:
        token = suffix[1].casefold()
        op = {"之前": "<", "之后": ">"}.get(token, "<=" if token.endswith(
            ("以下", "earlier", "older", "lower")) else ">=")
        right = right[suffix.end():]
    # 同时给出多个界限、预发布标签、通配符或省略版本标记的区间，交回原文核对。
    uncertain = bool(sum(bool(x) for x in (prefix, suffix, match["op"])) > 1 or
                     re.match(r"\s*(?:[-~–—/]|\.?\*|\.x|(?:to|through)\s+\d)", right, re.I))
    owner = re.search(r"([A-Za-z][a-zA-Z0-9_-]*)\s+$", left)
    name = owner[1].casefold() if owner else ""
    if name in {"a", "the", "in", "on", "for", "from", "under", "at", "with", "using", "is", "to",
                "if", "when", "only", "since", "before", "after", "of", "requires", "version",
                "use", "used", "about", "supports", "support", "and", "or"}:
        name = ""
    return op, name, uncertain, (prefix.start() if prefix else match.start(),
                                 match.end() + (suffix.end() if suffix else 0))


def _conditions(text, spans):
    conditions, unresolved = [], []
    # 遮去已解析字段，保留同一前提中的其他限制。数值相符不能覆盖未核实的条件。
    masked = list(text)
    for start, end in spans:
        masked[start:end] = " " * (end - start)
    for match in _CONDITION.finditer(text):
        tail = text[match.end():match.end() + 120]
        boundary = re.search(r"[,;?!。！？\n]|\.(?!\d)|\bthen\b", tail, re.I)
        end = match.end() + (boundary.start() if boundary else len(tail))
        phrase = text[match.start():end].strip()
        conditions.append(phrase)
        rest = _CONJUNCTION.sub(" ", "".join(masked[match.end():end]))
        if rest.strip() or not phrase[len(match[0]):].strip():
            unresolved.append(phrase.casefold())
    return _unique(conditions), _unique(unresolved)


def describe(text: str) -> dict:
    """保留可回看线索及能对齐的约束。所有字段均可直接通过 JSON 往返。"""
    text = unicodedata.normalize("NFKC", text).replace("’", "'").replace("−", "-")
    versions, objects, constraints = [], [], []
    spans = []
    uncertain = bool(_AMBIGUOUS.search(text))

    def add(match, key, value, op="=", unit="", owner=""):
        constraints.append(dict(key=key, value=value, op=op, unit=unit, owner=owner))
        spans.append(match.span())

    for match in _VERSION.finditer(text):
        number = match["version"] or match["edition"]
        versions.append(number)
        op, owner, unclear, span = _version_bound(text, match)
        uncertain |= unclear
        add(match, "version", number, op, owner=owner)
        spans[-1] = span

    for pattern in (_OBJECT, _GROUP):
        for match in pattern.finditer(text):
            kind, name = match.groups() if pattern is _OBJECT else (match[2], match[1])
            if _VERSION.fullmatch(name) or name in {"The", "For", "Is", "With", "In", "To", "Ages"}:
                continue
            objects.append(match[0])
            add(match, "object:" + kind.casefold(), name.casefold())
            if re.match(r"(?:\s+and\s+|,\s*|、|和|与)[A-Z0-9甲乙丙丁]\b", text[match.end():]):
                uncertain = True

    def occupied(match):
        return any(start < match.end() and end > match.start() for start, end in spans)

    codes = [m for m in _CODE.finditer(text) if not occupied(m)]
    references = spans + [m.span() for m in codes]
    numbers = _unique(m[0] for m in _NUMBER.finditer(text)
                      if not any(a <= m.start() < b for a, b in references))
    for match in _PARAM.finditer(text):
        if occupied(match):
            continue
        key = _CHINESE_PREFIX.sub("", match["key"])
        if not key or key.casefold() in ("is", "are", "be", "it", "than"):
            continue
        op = match["op"].casefold()
        add(match, "number:" + key, match["value"], _OPERATOR.get(op, op), match["unit"] or "")
        tail = text[match.end():]
        uncertain |= bool(re.match(r"\s*(?:/|(?:[-~–—±]|\.\.)\s*\d)", tail))
        if not match["unit"] and re.match(r"\s+(?!(?:then|and|if|when|is|for|on)\b)[a-z]", tail, re.I):
            uncertain = True

    for match in _STATE.finditer(text):
        key = _CHINESE_PREFIX.sub("", match["key"]).casefold()
        if not key or occupied(match) or key in {"is", "are", "be", "it", "turn", "switch", "not", "this", "that"}:
            continue
        value = match["value"].casefold()
        if value in {"on", "off", "true", "false"} and not match["link"]:
            continue
        if value in {"on", "off"} and re.match(r"\s+[A-Za-z0-9]", text[match.end():]):
            continue
        uncertain |= bool(_ASKED_STATE.search(text[:match.start()]))
        enabled = value in {"enabled", "on", "true", "开启", "启用"}
        add(match, "state:" + key, "on" if enabled else "off")
    for match in _OPTION.finditer(text):
        if not occupied(match):
            add(match, "option:" + _CHINESE_PREFIX.sub("", match["key"]), match["value"])
    for match in _WITH.finditer(text):
        if not occupied(match):
            add(match, "presence:" + match["key"].casefold(),
                "yes" if match["op"].casefold() == "with" else "no")

    untyped = [m[0] for m in codes if not occupied(m)]
    conditions, unresolved = _conditions(text, spans)
    negations = []
    for match in _NEG.finditer(text):
        negations.append(text[match.start():match.end() + 40].splitlines()[0].strip())
        if not occupied(match):
            uncertain = True
    return dict(versions=_unique(versions), objects=_unique(objects + untyped), numbers=numbers,
                conditions=conditions, negations=_unique(negations), constraints=constraints,
                unresolved=unresolved, untyped=_unique(untyped), uncertain=uncertain)


def _relation(query, history):
    """问题范围是历史范围子集才算相符。部分相交只能待核。"""
    if query["unit"] != history["unit"] or query["owner"] != history["owner"]:
        return "unknown"
    a, b = query["value"], history["value"]
    if query["key"] == "version":
        a, b = (tuple(map(int, value.split("."))) for value in (a, b))
        # v2 可能表示整个系列，不能据此排除 v2.1，反向也不能直接采信。
        if len(a) != len(b) and a[:min(len(a), len(b))] == b[:min(len(a), len(b))]:
            return "unknown"
    elif query["key"].startswith("number:"):
        a, b = Decimal(a), Decimal(b)
    q, h = query["op"], history["op"]

    def contains(op, bound, point):
        return {"=": point == bound, ">": point > bound, ">=": point >= bound,
                "<": point < bound, "<=": point <= bound}[op]

    if q == "=":
        return "compatible" if contains(h, b, a) else "conflict"
    if h == "=":
        return "unknown" if contains(q, a, b) else "conflict"
    if q[0] == h[0]:
        narrower = contains(h[0], b, a) or a == b and (q == h or len(q) == 1)
        return "compatible" if narrower else "unknown"
    overlap = contains(h[0], b, a) or a == b and len(q) == len(h) == 2
    return "unknown" if overlap else "conflict"


def _group(profile):
    groups = {}
    for item in profile["constraints"]:
        values = groups.setdefault(item["key"], [])
        if item not in values:
            values.append(item)
    return groups


def compare(question: str, profile: dict) -> dict:
    """只拒绝已对齐轴上的明确互斥。unknown 应保留候选并核对限定。"""
    return compare_profiles(describe(question), profile)


def compare_profiles(query: dict, profile: dict) -> dict:
    """批量检索时可在本轮预先计算 describe(question)，不跨请求缓存原文。"""
    fields = {"constraints", "uncertain", "unresolved", "untyped"}
    if not all(isinstance(p, dict) and fields <= p.keys() for p in (query, profile)):
        return dict(status="unknown", reason="尚未提取适用条件。")
    if query["uncertain"] or profile["uncertain"]:
        return dict(status="unknown", reason="含例外、否定或不确定范围，需核对原句。")
    requested, recorded = _group(query), _group(profile)
    if any(len(items) > 1 for items in (*requested.values(), *recorded.values())):
        return dict(status="unknown", reason="同一条件有多项取值，需分开核对。")
    missing = set(requested) ^ set(recorded)
    if set(query["untyped"]) != set(profile["untyped"]) or any(k.startswith("object:") for k in missing):
        return dict(status="unknown", reason="缺少可对齐的对象或编号。")
    for key in sorted(set(requested) & set(recorded)):
        a, b = requested[key][0], recorded[key][0]
        state = _relation(a, b)
        if state == "conflict":
            return dict(status=state, reason=f"{key} 范围互斥，问题 {a['op']}{a['value']}{a['unit']}，"
                        f"记录 {b['op']}{b['value']}{b['unit']}。")
        if state == "unknown":
            missing.add(key)
    if missing:
        return dict(status="unknown", reason="缺少对应条件或范围无法确认，需核对 " + "、".join(sorted(missing)) + "。")
    if set(query["unresolved"]) != set(profile["unresolved"]):
        return dict(status="unknown", reason="有未能对齐的前提，不能推定通用。")
    if not requested and not query["unresolved"]:
        return dict(status="unknown", reason="没有可核对的显式条件。")
    return dict(status="compatible", reason="已识别的适用条件相符，仍需核实对象和结论。")
