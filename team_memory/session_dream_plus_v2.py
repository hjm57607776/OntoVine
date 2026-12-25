"""在原 run_dream 报告上做一次可选的离线复核。保留原入口和 Lead 记录。

只看回答已经引用的材料，既不搜索未引用判断，也不读取评测标签。
高置信疑点进入回答待核清单，不能暂停原件、重写答案或代替人工核查。
"""
from decimal import Decimal
import re

from team_memory.session_dream_v2 import run_dream as _base
from team_memory.session_review import _DATE


_NUMBER = re.compile(
    r"(?<![\w.,+\-])(?:(?P<money>[$£€])\s*)?"
    r"(?P<value>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<decimal>\d+))?"
    r"(?:\s*(?P<unit>m/s|km/h|mph|kg|mg|g|ml|l|cm|mm|km|m|kwh|kw|w|"
    r"milliliters?|liters?|grams?|kilograms?|meters?|miles?|lbs?|usd|dollars?|euros?))?"
    r"(?![\w%]|\.\d)")
_UNITS = {"dollar": "$", "usd": "$", "euro": "€", "kilogram": "kg", "gram": "g",
          "milliliter": "ml", "liter": "l", "meter": "m"}
_ROLE = re.compile(
    r"\b(?:(?P<reference>budget(?:ed)?|allocat(?:ed|ion)|estimat(?:e|ed)|"
    r"quot(?:e|ed)|listed|advertised|projected|expected|planned|target|goal|"
    r"original price|sticker price|list price)|"
    r"(?P<actual>pay|paid|spent|spend|charged|measur(?:e|ed)|record(?:ed)?|achiev(?:e|ed)|"
    r"actual(?:ly)?|out of pocket|final price))\b")
_AMBIGUOUS = re.compile(
    r"\b(?:about|around|roughly|almost|approximately|more than|less than|up to|"
    r"at least|at most|per|each|every|daily|weekly|average|difference|percent|"
    r"remaining|left|extra|discount|refund|tax|fees?|tips?|change|increase|decrease|"
    r"not|never|maybe|if|or|possibly|including|except|twice|half|dozen|hundred|"
    r"thousand|million|billion|from|between|range|plus|minus|combined)\b|"
    r"n['’]t\b|[$£€]\s*-|[~%×=+–—]|\d\s*[-/]\s*\d")
_COUNT = re.compile(r"\bhow many ([a-z-]+(?: [a-z-]+){0,3}?) "
                    r"(?:do|does|did|had|has|have|can|could|are|were|was|is)\b")
_MEASURE = re.compile(r"\b(?:how much|how far|how fast|how heavy|what (?:was|is|speed|weight|mass|"
                      r"did (?:i|we) (?:measure|pay|spend|record|achieve)))\b")


def _role(text):
    cues = list(_ROLE.finditer(text))
    return cues[-1].lastgroup if cues else None


def _amounts(text):
    for m in _NUMBER.finditer(text):
        unit = m["unit"] or ""
        if m["money"] and unit:
            continue
        unit = m["money"] or _UNITS.get(unit.removesuffix("s"), unit)
        number = m["value"].replace(",", "") + ("." + m["decimal"] if m["decimal"] else "")
        # 角色只使用该数字前面同一小句里的最近信号。
        clause = re.split(r"[.;,:!?]|\b(?:but|and)\b", text[:m.start()])[-1]
        yield Decimal(number), unit, _role(clause[-55:]), text[m.end():].strip()


def _quantity(q, answer, quotes):
    if len(quotes) != 1 or _AMBIGUOUS.search(" ".join([q, answer, *quotes])):
        return
    src = quotes[0]
    values, output = list(_amounts(src)), list(_amounts(answer))
    if len(output) != 1 or not values or _DATE.search(src):
        return
    value, unit, role, suffix = output[0]
    if any(v[1] != unit for v in values):
        return
    if not unit:
        # 无量纲的数量必须能在问题、原话和回答中定位到同一计数对象。
        obj = _COUNT.search(q)
        if not obj or len(values) != 1 or obj[1] in {"times", "days", "years", "months", "weeks"}:
            return
        noun = re.compile(re.escape(obj[1]) + r"\b")
        if not noun.match(values[0][3]) or not noun.match(suffix):
            return
    elif not _MEASURE.search(q):
        return
    if len(values) == 1:
        observed, _, source_role, _ = values[0]
        if value != observed and not (source_role == "reference" and _role(q) == "actual"):
            return "唯一引文与回答对同一数量或单位给出不同数字，请核对原值和所问范围。"
    elif (len(values) == 2 and unit and _role(q) == "actual" and role != "reference"
          and {n[2] for n in values} == {"reference", "actual"}):
        by_role = {cue: n for n, _, cue, _ in values}
        if value == by_role["reference"] and value != by_role["actual"]:
            return "问题要实际值，回答选中的数额对应预算、标价或目标。请对照引文中的实际值。"


def _duplicate(q, answer, quotes):
    # 相同日期本身不足以合并事件，还需明确回指、相同的事件名和数量冲突。
    if len(quotes) < 2 or "how many" not in q or _AMBIGUOUS.search(q):
        return
    head = answer.split("(", 1)[0]
    match = re.search(r"\b(?:[2-9]|[1-9]\d+|two|three|four|five) ([a-z]{3,}?)s\b", head)
    if not match or _AMBIGUOUS.search(head):
        return
    event = match[1]
    if not re.search(r"\b" + event + r"(?:s|ed|ing)?\b", q):
        return
    dates = []
    repeat = False
    for quote in quotes:
        if (not re.search(r"\b" + event + r"(?:s|ed|ing)?\b", quote)
                or re.search(r"\b(?:another|different|again|second|twice|several|two|both|more)\b", quote)):
            return
        anchors = _DATE.findall(quote)
        if len(anchors) != 1:
            return
        dates.append(anchors[0])
        repeat |= bool(re.search(r"\b(?:my|our|the) (?:one and )?only " + event + r"[.!]?$", quote)
                       or re.search(r"\bthe same " + event + r" (?:i|we) mentioned\b", quote))
    if repeat and len(set(dates)) == 1:
        return "同一日期的引文中明确说只有一次或指回同一次，回答却计为多次。请核对是否重复计数。"


def run_dream(rows: list, question: str, reply: dict, *, model=None) -> dict:
    """只追加来自本次额外检查的提示。基础答案、引用、目录、任务计数保持原样。"""
    result = _base(rows, question, reply, model=model)
    result["plus_review"] = []
    if not result["answer_checked"]:
        return result
    originals = {r["id"] for r in rows}
    check, = [c for c in result["checks"] if c["target"] not in originals
              and c["target"].startswith("answer-") and c["observed"] == reply["answer"]]
    quotes = [r["摘句"].strip().lower() for r in check["refs"]]
    for rule in (_quantity, _duplicate):
        note = rule(question.lower(), reply["answer"].lower(), quotes)
        if note:
            result["plus_review"].append(note)
    if result["plus_review"]:
        text = "\n".join(result["plus_review"])
        check.update(status="review", reason=check["reason"] + "\n" + text)
        check.setdefault("local_review", []).extend(result["plus_review"])
        result["answer_review"].extend(result["plus_review"])
        if result["answer_suggestions"]:
            # 已有建议保留原始来源，额外原因在 plus_review 单独交付。
            return result
        tip = dict(target=check["target"], reason=text, origin="local", refs=check["refs"],
                   proposal="核对数值角色、适用对象或同一事件重复提及；未确认前保留原状。")
        result["answer_suggestions"].append(tip)
        result["suggestions"].append(tip)
    return result
