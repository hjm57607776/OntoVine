"""只读英文回答的内部一致性检查。没有提示不表示答案正确。"""
from datetime import date
from decimal import Decimal
import re


_MONTHS = ("january february march april may june july august september "
           "october november december").split()
_MONTH = "|".join(m[:3] + "(?:" + m[3:] + ")?" for m in _MONTHS)
_DATE = re.compile(
    rf"\b(?:(\d{{4}})([-/])(\d{{1,2}})\2(\d{{1,2}})"
    rf"|(?:({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
    rf"|(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})\.?)(?:,?\s+(\d{{4}}))?)\b"
)
_ORDER = re.compile(
    r"\b(?:(before|earlier than|prior to|preceded(?! by)|followed by|then)"
    r"|(after|later than|following|preceded by))\b"
)
_AMBIGUOUS = re.compile(
    r"\b(?:not|no|never|or|if|maybe|might|possibly|probably|roughly|about|around|"
    r"approximately|estimated|at least|at most|between|until|through)\b|n['’]t\b|\?"
)


def _as_date(m, common_year):
    year, _, month, day, month1, day1, day2, month2, year2 = m.groups()
    if year:
        return date(int(year), int(month), int(day))
    number = next(i for i, name in enumerate(_MONTHS, 1) if name.startswith(month1 or month2))
    return date(int(year2 or common_year), number, int(day1 or day2))


def _check_order(text, dates):
    left, right = dates
    lead = text[:left.start()]
    middle = text[left.end():right.start()]
    # “in 2022, ...”可补两处省略的年份，不从另一条记录借用年份。
    year = re.match(r"(?:in|during)\s+(\d{4})[,: ]", lead)
    try:
        a, b = (_as_date(m, year[1] if year else "") for m in dates)
    except ValueError:
        return
    if a == b or re.search(r"\b(?:from|starting|ending)\b", lead + middle):
        return
    links = list(_ORDER.finditer(middle))
    if len(links) == 1:
        if re.search(r"[.!?;]", middle[:links[0].start()]):
            return
        earlier = bool(links[0][1])
    elif not links:
        # 两个事件对照时，先后声明也可能位于第一处日期之前。
        m = re.search(r"\b(?:came|occurred|happened|was)\s+(first|earlier|later|last)"
                      r"(?:\s+(?:on|in))?[\s,(:-]*$", lead)
        if not m or not re.search(r"\b(?:whereas|while|then|compared to|was on|and|vs|versus)\b", middle):
            return
        earlier = m[1] in ("first", "earlier")
    else:
        return
    if (a < b) != earlier:
        reason = "早于" if earlier else "晚于"
        return f"待复查：回答称 {a} {reason} {b}，与给出的日历日期顺序相反。"


_NUM = re.compile(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\w)")
_SKIP_SUM = re.compile(
    rf"\b(?:{_MONTH}|including|includes?|such as|examples?|among|subtotal|"
    r"each|per|average|rate|remaining|excluding|except|minus|less|off|discount|"
    r"through|from|to|up to|more than|fewer than|one|two|three|four|five|six|"
    r"seven|eight|nine|ten|half|dozen|hundred|thousand|million|x)\b"
    r"|[/%~×–—−]|\d\s*-|-\s*\d|\d:\d|\.\.\."
)
_UNIT = re.compile(
    r"\s*(dollars?|usd|euros?|eur|pounds?|gbp|cents?|"
    r"liters?|litres?|milliliters?|ml|l|gallons?|ounces?|oz|cups?|"
    r"kilograms?|kg|grams?|g|lbs?|km|kilometers?|miles?|meters?|m|cm|inches|feet|"
    r"gb|mb|tb|bytes?|watts?|kwh|hours?|minutes?|seconds?|days?|weeks?|months?|years?)\b"
)
_SYMBOL = {"$": "usd", "£": "gbp", "€": "eur", "dollar": "usd", "euro": "eur"}
_TOTAL = re.compile(r"\b(?:total|altogether|combined|in all|sum)\b")


def _amount(item):
    numbers = list(_NUM.finditer(item))
    if len(numbers) != 1:
        return None
    n = numbers[0]
    before, after = item[:n.start()].strip(), item[n.end():].strip()
    if re.search(r"\d", before + after) or len(n[0]) > 18:
        return None
    suffix = _UNIT.match(after)
    prefix = _SYMBOL.get(before[-1:])
    if suffix and prefix:
        return None
    if suffix:
        unit = suffix[1].removesuffix("s")
        return Decimal(n[0].replace(",", "")), _SYMBOL.get(unit, unit)
    return Decimal(n[0].replace(",", "")), prefix


def _check_sum(text):
    # 一条回答只处理一组明细。区间、日期、多个数字组成的单项均交给人工。
    if _SKIP_SUM.search(text):
        return
    group = re.fullmatch(r"([^()]+?)\s*\(([^()]+)\)\s*(?:in total|altogether)?[.!]?", text)
    if group:
        head, body = group.groups()
    elif text.count("=") == 1 and "+" in text:
        head, body = text.rstrip(".").split("=")
        if "+" in head:
            head, body = body, head
    else:
        return
    total = _amount(head)
    if not total or _TOTAL.search(body):
        return
    parts = re.split(r"\s*\+\s*|,(?!\d{3}\b)\s*(?:and\s+)?|\s+(?:and|plus)\s+|;\s*", body)
    if len(parts) < 2:
        return
    explicit = "+" in body or " plus " in body
    if not explicit and not _TOTAL.search(head) and not re.search(r"\band\b", body):
        # “总数 + 有类别名的并列项”可以省略 total；裸编号列表不足以说明相加。
        if not all(re.match(r"\d+\s+[a-z]", part.strip()) for part in parts):
            return
    if re.search(r"\b(?:19|20)\d{2}\b", body) and not explicit:
        return
    amounts = [_amount(part) for part in parts]
    if None in amounts:
        return
    units = {unit for _, unit in amounts}
    if units != {total[1]}:
        if not (explicit and units == {None} and all(_NUM.fullmatch(x.strip()) for x in parts)):
            return
    result = sum(value for value, _ in amounts)
    if total[0] != result:
        return f"待复查：回答写的总数为 {total[0]:f}，所列 {len(parts)} 项相加为 {result:f}，请核对分项是否独立且完整。"


def _duration(text, dates):
    header=re.match(r"^(\d+) (days?|weeks?)\b", text)
    if not header or not (re.search(r"\b(?:passed|elapsed)\b",text) or text[header.end():].lstrip().startswith("(")):
        return
    try:
        first,last=(_as_date(match,"") for match in dates)
    except ValueError:
        return
    days=abs((last-first).days)
    factor=7 if header[2].startswith('week') else 1
    if days%factor==0 and days!=int(header[1])*factor:
        return f"待复查。首句写了 {header[0]}，但所列两个日期相差 {days} 天，请核对日期和计算口径。"


def _list_total(text):
    # Explicit count list. Ignore container descriptors like "in a 2-litre bag".
    match=re.fullmatch(r"(\d+) [a-z ]{1,36} in total:\s*(.+)", text)
    if not match or re.search(r"\b(?:including|subtotal|from|each|per|excluding|plus tax)\b",text):
        return
    parts=re.split(r",\s+(?:(?:and|plus) )?|\s+(?:and|plus)\s+",match[2])
    if len(parts)<2:return
    amounts=[]
    for part in parts:
        part=re.sub(r"\b(?:in|inside) (?:the |a )?\d+-(?:gallon|liter|litre|inch|foot|kg|lb)\b","",part)
        item=re.fullmatch(r"(\d+)\s+[a-z][^0-9$%]*",part)
        if not item:return
        amounts.append(int(item[1]))
    if sum(amounts)!=int(match[1]):
        return f"待复查。所列 {len(amounts)} 项相加为 {sum(amounts)}，与回答开头的 {match[1]} 不一致。请先排除重复项。"


def review_answer(question: str, answer: str) -> list[str]:
    """只用回答本身，不读取提问、历史片段或参考答案，不改写结果。"""
    if not isinstance(answer, str) or not answer.strip():
        return []
    text = " ".join(answer.lower().split())
    if _AMBIGUOUS.search(text):
        return []
    dates = list(_DATE.finditer(text))
    if len(dates) == 2:
        reason = _duration(text, dates) or _check_order(text, dates)
    elif not dates:
        if re.search(r"\b(?:discount|difference|saved|saving|retailed|originally|cheaper|reduced|dropped)\b",text):
            return []
        reason = _list_total(text) or _check_sum(text)
    else:
        reason = None
    return [reason] if reason else []
