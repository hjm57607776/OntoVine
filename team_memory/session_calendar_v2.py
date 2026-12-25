"""英文会话中的日历提示。只定位短语，不判断事件是否发生。

参照 Hindsight engine/query_analyzer.py 的相对基准日、上个星期几、
日历周及月份边界，和 LongMemEval temp_query_search_pruning.py 的
区间表示。此处在检索后工作，不裁剪证据，不用机器当前日期兜底。
"""
from calendar import monthrange
from collections import Counter
from datetime import date, timedelta
import re


_BASE = re.compile(r"^\s*(\d{4})([/\-])(\d{1,2})\2(\d{1,2})(?=\b|T\d)")
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_NUMBERS = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
_N = dict(zip(_NUMBERS, range(1, len(_NUMBERS) + 1)), a=1)
_REL = re.compile(
    rf"\b(?:(?:the )?day (?:before yesterday|after tomorrow)|today|yesterday|tomorrow"
    rf"|(?:last|next) (?:{'|'.join(_WEEKDAYS)})"
    rf"|(?:last|this|next) (?:month|week|year)"
    rf"|(?:[1-9]\d{{0,3}}|{'|'.join(_N)}) (?:days?|weeks?) ago)\b", re.I
)
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
          r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_ABS = (rf"(?:\d{{4}}[-/]\d{{1,2}}[-/]\d{{1,2}}|\d{{1,2}}[-/]\d{{1,2}}(?:[-/]\d{{2,4}})?"
        rf"|{_MONTH}\.? \d{{1,4}}(?:st|nd|rd|th)?|\d{{1,2}}(?:st|nd|rd|th)? {_MONTH}|\d{{4}})")
_AFTER = re.compile(rf"^[\s,(:\-–—]*(?:(?:on|was|is|in|of) )?{_ABS}\b", re.I)
_BEFORE = re.compile(rf"\b{_ABS}[\s,(:\-–—]*$", re.I)
_UNCERTAIN = re.compile(
    r"(?:\b(?:about|around|roughly|approximately|nearly|almost|maybe|over|under|"
    r"at least|at most|more than|less than|up to|not|every|each|before|after|"
    r"days? from|weeks? from|weeks? and|or|and a half|couple of|a few|the past)"
    r"\s+|[~≈<>–—-]\s*|\d[.,])$", re.I
)


def _base(value):
    m = _BASE.match(value) if isinstance(value, str) else None
    if m:
        try:
            return date(int(m[1]), int(m[3]), int(m[4]))
        except ValueError:
            pass
    return None


def _period(base, direction, unit):
    if unit == "week":
        start = base + timedelta(days=direction * 7 - base.weekday())
        return start, start + timedelta(days=6)
    if unit == "month":
        year, index = divmod(base.year * 12 + base.month - 1 + direction, 12)
        start = date(year, index + 1, 1)
        return start, start.replace(day=monthrange(year, index + 1)[1])
    return date(base.year + direction, 1, 1), date(base.year + direction, 12, 31)


def _resolve(phrase, base):
    if phrase.endswith(" ago"):
        n, unit, _ = phrase.split()
        count = int(n) if n.isdigit() else _N[n]
        if (count == 1) == unit.endswith("s"):
            return None
        delta = -count * (7 if unit.startswith("week") else 1)
    elif phrase.startswith(("last ", "this ", "next ")):
        when, unit = phrase.split()
        direction = {"last": -1, "this": 0, "next": 1}[when]
        if unit not in _WEEKDAYS:
            first, last = _period(base, direction, unit)
            return {"from": first.isoformat(), "to": last.isoformat()}
        # 上/下一个星期几严格在参考日之前/之后；同星期几时移动整周。
        difference = _WEEKDAYS.index(unit) - base.weekday()
        delta = direction * ((direction * difference) % 7 or 7)
    elif " " in phrase:
        delta = -2 if "before" in phrase else 2
    else:
        delta = {"yesterday": -1, "today": 0, "tomorrow": 1}[phrase]
    return {"date": (base + timedelta(days=delta)).isoformat()}


def _hints(source, timestamp, text):
    base = _base(timestamp)
    if base is None or not isinstance(text, str):
        return []
    result, seen = [], set()
    for m in _REL.finditer(text):
        phrase = m[0].lower()
        before, after = text[max(0, m.start()-54):m.start()], text[m.end():m.end()+54]
        if phrase in seen or _AFTER.match(after) or _BEFORE.search(before):
            continue
        if _UNCERTAIN.search(before) or re.match(r"^\s+(?:of|or|ago)\b", after, re.I):
            continue
        try:
            value = _resolve(phrase, base)
        except (ValueError, OverflowError):
            continue
        if value:
            seen.add(phrase)
            result.append(dict(source=source, at=m.start(), phrase=m[0], **value))
            if len(result) == 2:
                break
    return result


def calendar_hints(question: str, question_date: str, excerpts: list[dict]) -> list[dict]:
    """source 为 question 或原片段编号。at 为在对应字符串中从 0 起的字符位置。

    date 是该短语的日历日。from、to 是包含首尾的范围，不能据此认定事件日。
    每处只用自身日期。最多 6 条，每个来源先各取一条，再考虑同一来源的第二条。
    """
    rows = [r for r in excerpts if isinstance(r, dict) and type(r.get("id")) is int and r["id"] > 0]
    occurrences = Counter(r["id"] for r in rows)
    groups = [_hints("question", question_date, question)]
    for row in rows:
        if occurrences[row["id"]] == 1:
            groups.append(_hints(row["id"], row.get("date"), row.get("text")))
    return [group[i] for i in (0, 1) for group in groups if len(group) > i][:6]
