"""Conservative, local identification of numerical claims in archived dialogue.

Only the reply can assert a value. Its question (or an explicit follow-up to
the preceding turn) can supply context. A link never authorizes publication.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re
from unicodedata import normalize

_ID = re.compile(r"(?<![a-z0-9])([rdq])([0-9a-f]{24})(?![a-z0-9])", re.I)
_BATCH = re.compile(
    r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{0,63})\s*(?:批|工况|算例)"
    r"|(?:批次|工况|算例|[Bb]atch|[Cc]ase)\s*(?:编号)?\s*[:#]?\s*([A-Z][A-Z0-9]{0,63})(?![A-Za-z0-9])"
)
_DIFF = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]*)\s*(?:批)?\s*(?:−|-|减去?)\s*([A-Z][A-Z0-9]*)(?![A-Za-z0-9])")
_FOLLOWUP = re.compile(r"^(?:那么?|再看|该批|同[一]?批|它的|这[一]?批|上述|前面|上[一]?轮|对应的)")
_NEGATIVE = re.compile(
    r"不(?:是|等于|为|应|成立|支持|能|可|确定|明确|知道|适用|可信|正确)|并非|没有|未(?:核|确认|知|验证|确定|给出|提供)"
    r"|假[设如定]|如果|若|猜|可能|是否|无(?:法|依据)|(?:算|写|弄)?错|误[用差]|待(?:核|确认|查)|[?？]"
    r"|\b(?:if|not|incorrect|assum\w*|possibly)\b", re.I)
_FIELDS = {
    "delta_st": r"Δ\s*St|(?:St|斯特劳哈尔数)\s*(?:的)?差(?:值)?",
    "st": r"斯特劳哈(?:尔)?数|(?<![a-z])St(?![a-z])",
    "re": r"雷诺数|(?<![a-z])Re(?![a-z])",
    "frequency": r"(?:升力|脱涡|振荡)?频率|(?<![a-z])(?:frequency|f)(?![a-z])",
    "speed": r"截面均速|(?:入口|截面)?平均(?:速度|流速)|均速|U平均|Umean",
    "umax": r"入口峰值(?:速度)?|峰值速度|U_?max",
    "diameter": r"(?:圆柱)?直径|(?<![a-z])(?:diameter|D)(?![a-z])",
    "nu": r"运动[黏粘]度|ν",
    "step": r"(?:采样|导出|输出)间隔",
    "integration": r"(?:时间)?积分步长",
    "periods": r"(?:完整)?周期数",
    "duration": r"(?:统计)?窗口时长",
}
_LABEL = re.compile("|".join(f"(?P<{k}>{v})" for k, v in _FIELDS.items()), re.I)
_NUMBER = r"[+-]?(?:\d{1,18}(?:\.\d{1,18})?|\.\d{1,18})(?:[Ee][+-]?\d{1,2})?"
_VALUE = re.compile(r"\s*(?:(?:的值|取值|结果|数值|计算结果|大约|约|等于|为|是|取|[=:≈~])\s*){0,5}"
                    r"(?P<number>" + _NUMBER + r")(?![\d.])\s*"
                    r"(?P<unit>m(?:\^?2)?\s*/\s*s(?![a-z])|[a-z%°]+(?:/[a-z]+)?|"
                    r"平方米每秒|米每秒|毫米|厘米|米|毫秒|每秒|秒|千赫兹|兆赫兹|赫兹|个|无量纲)?", re.I)
_UNITS = {
    "": {"": 1, "无量纲": 1}, "个": {"": 1, "个": 1},
    "s": {"s": 1, "秒": 1, "ms": .001, "毫秒": .001},
    "m": {"m": 1, "米": 1, "mm": .001, "毫米": .001, "cm": .01, "厘米": .01},
    "m/s": {"m/s": 1, "米每秒": 1, "cm/s": .01, "mm/s": .001},
    "m²/s": {"m2/s": 1, "m^2/s": 1, "平方米每秒": 1},
    "Hz": {"hz": 1, "赫兹": 1, "khz": 1000, "千赫兹": 1000},
}


def _scope(text):
    ids = {kind.upper() + digits.lower() for kind, digits in _ID.findall(text)}
    batches = {a or b for a, b in _BATCH.findall(text)}
    batches.update(a + " − " + b for a, b in _DIFF.findall(text))
    return ids, batches


def context(question, answer):
    """Only carry a unique object to an immediately adjacent explicit follow-up."""
    ids, batches = _scope(normalize("NFKC", question + "\n" + answer))
    if len(ids) <= 1 and len(batches) <= 1:
        return ids, batches
    return set(), set()


def _fit(node, value):
    """Distinguish an incompatible quantity from a case needing human review."""
    if value is None:
        return "未给出数值，请核实引用"
    unit = (value["unit"] or "").casefold().replace(" ", "")
    scale = _UNITS[node["unit"]].get(unit)
    if scale is None and unit:
        return None
    try:
        number = Decimal(value["number"])
        expected = Decimal(str(node["value"])) / Decimal(str(scale or 1))
    except InvalidOperation:
        return None
    # Permit rounded output such as 0.2941, but not coarse whole-number
    # coincidences or an unbounded relative tolerance for small deltas.
    if number != expected:
        exp = number.as_tuple().exponent
        if (exp >= 0 or len(number.as_tuple().digits) < 3
                or abs(number - expected) > min(Decimal(5).scaleb(exp-1), abs(expected) / 200)):
            return None
    return "缺少单位，请核实引用" if scale is None else ""


def _claims(text, asked):
    """A question can supply the metric only for a single, bare numerical reply."""
    text = _ID.sub("", text)
    labels = list(_LABEL.finditer(text))
    if not labels:
        if len(asked) == 1:
            value = _VALUE.match(text)
            if value and not re.search(r"\d|[~至±%<>]", text[value.end():]):
                yield next(iter(asked)), value
        return
    for index, match in enumerate(labels):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        tail = text[match.end():end]
        value = _VALUE.match(tail)
        if value is not None:
            if not re.search(r"\d|[~至±%<>]", tail[value.end():]):
                yield match.lastgroup, value
        elif len(labels) == 1 and not re.search(r"[\d<>≠]", tail):
            yield match.lastgroup, None


class Matcher:
    """Index approved quantities once per ledger snapshot, never by numeric value alone."""
    def __init__(self, records):
        self.index = defaultdict(list)
        self.by_id = {}
        for record in records.values():
            if not record["approved_by"]:
                continue
            nodes = {n["key"]: n for n in record["nodes"] if n["key"] in _FIELDS}
            if record["kind"] == "citation":
                parent = records[record["parents"][0]]
                metric = record["citation_key"]
                target = next(n for n in parent["nodes"] if n["key"] == metric)
                nodes = {metric: dict(target, id=record["nodes"][0]["id"])}
            else:
                for key in nodes:
                    self.index[record["batch"], key].append(record["id"])
            self.by_id[record["id"]] = (record, nodes)

    def links(self, question, answer, prior):
        question, answer = (normalize("NFKC", text).strip() for text in (question, answer))
        question_ids, question_batches = _scope(question)
        answer_ids, answer_batches = _scope(answer)
        asked = {m.lastgroup for m in _LABEL.finditer(_ID.sub("", question))}
        links = {}
        statements = re.split(r"[;\n。!]|(?<!\d)\.|\.(?!\d)", answer)
        clauses = [c for s in statements if not _NEGATIVE.search(s) for c in s.split(",")]
        for index, clause in enumerate(clauses):
            if not clause.strip():
                continue
            own_ids, own_batches = _scope(clause)
            ids = own_ids or answer_ids or question_ids
            batches = own_batches or answer_batches or question_batches
            if not ids and not batches and _FOLLOWUP.search(question):
                ids, batches = prior
            if not ids and not batches:
                continue
            for key, value in _claims(clause, asked):
                scope = {b for b in batches if (" − " in b) == (key == "delta_st")}
                options = ids or {i for b in scope for i in self.index.get((b, key), [])}
                hits = []
                for ident in sorted(options):
                    if ident not in self.by_id:
                        continue
                    record, nodes = self.by_id[ident]
                    if key not in nodes or (scope and record["batch"] not in scope):
                        continue
                    node = nodes[key]
                    reason = _fit(node, value)
                    if reason is not None:
                        hits.append((ident, record["batch"], node, reason))
                for ident, batch, node, reason in hits:
                    if len(hits) > 1 or len(ids) > 1 or (not ids and len(scope) > 1):
                        reason = "多个批次或版本，请核对实际依据"
                    automatic = not reason
                    reason = reason or ("记录编号、物理量与数值吻合" if ids else "批次、物理量与数值吻合")
                    item = dict(_claim=(index, key), record_id=ident, node=node["id"], key=key, batch=batch,
                                label=node["label"], reason=reason, decision="auto" if automatic else "candidate")
                    if automatic or (ident, key) not in links:
                        links[ident, key] = item
        return list(links.values())
