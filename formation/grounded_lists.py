"""只为一条授权发言建立清单索引。原片段及其定位一直由调用方保管。"""
from dataclasses import dataclass, field
import re


_MARKER = re.compile(
    r"(?P<bullet>[-*+](?=\s)|[•◦●▪‣–—])|"
    r"(?P<num>\d{1,6}|[一二三四五六七八九十百零〇]+|[a-zA-Z])"
    r"(?:[、)）]|[.．](?!\d)(?=\s|[\u3400-\u9fff*]))|"
    r"[(（](?P<bracket>\d{1,6}|[一二三四五六七八九十百零〇]+|[a-zA-Z])[)）]"
)
_LIMIT = re.compile(
    r"^(?:如果|若|当.+时|仅|只有|除非|除了|前提|适用|限制|条件|例外|注意|备注|否则|不适用|"
    r"(?:if|when|unless|only|except|provided|otherwise|conditions?|limits?|restrictions?|"
    r"exceptions?|notes?)\b)", re.I,
)
_STRONG = re.compile(r"^(\*\*|__)(.+?)\1(?:[：:].*|\s+.*)?$|^【(.+?)】[：:]?$")
_ATX = re.compile(r"^(#{1,6})\s+(.+)")
_ORDERED = ("number", "letter", "han")
_BREAK = re.compile(r"^(?:-{3,}|\*{3,}|_{3,}|(?:```|~~~).*)$")


@dataclass
class _Line:
    key: str
    label: str
    indent: int
    marker: str = ""
    restart: bool = False
    level: int = 0
    bold: bool = False
    colon: bool = False
    limit: bool = False
    gap: bool = False

    @property
    def short(self):
        return len(self.label) <= 100 and not re.search(r"[。！？.!?；;]$", self.label)


def _line(row):
    raw = row["text"].expandtabs(4)
    text = raw.strip()
    line = _Line(row["id"], text, len(raw) - len(raw.lstrip()))
    line.gap = bool(re.search(r"\n[ \t\r]*\n\s*$", raw))
    if atx := _ATX.match(text):
        line.level = len(atx[1])
        text = re.sub(r"\s+#+$", "", atx[2])
    elif marker := _MARKER.match(text):
        n = marker["num"] or marker["bracket"]
        if n:
            line.marker = "number" if n.isdecimal() else "letter" if n.isascii() else "han"
            line.restart = n in ("1", "一", "a", "A")
        else:
            line.marker = marker["bullet"]
        text = text[marker.end():].strip()
    line.bold = bool(_STRONG.fullmatch(text))
    text = text.replace("**", "").replace("__", "").strip()
    line.colon = text.endswith((":", "："))
    line.label = text.rstrip(":：").strip("【】 ").strip()
    line.limit = bool(_LIMIT.match(line.label))
    return line


@dataclass
class _Heading:
    line: _Line
    rank: int
    limits: list = field(default_factory=list)


def _rank(line, after, items):
    """先用明确的 Markdown 层级。无井号时，只在清单前推断短标题。"""
    if line.level:
        return line.level
    if line.marker:
        if items and items[0].marker == line.marker and items[0].indent == line.indent:
            return 0
        # 只有确有下一级时才把编号项提升为对象。普通缩进子弹仍是清单子项。
        child = after and (after.indent > line.indent or (
            after.marker != line.marker and (after.marker or (line.bold and after.colon))
        ))
        if not child or not (line.bold or line.colon or (
            line.marker in _ORDERED and line.short
        )):
            return 0
    elif not (line.bold or line.colon or line.limit or (
        line.short and after and (after.marker or after.limit or (
            (after.colon or after.bold) and not (items and not items[0].marker)
        ))
    )):
        return 0
    # 同缩进下，连续的两层标题是对象和小节。仅改变加粗或冒号不能推断父子。
    base = 7 + line.indent * 3
    if line.limit:
        return base + 2
    if after and not after.limit and not after.level and (after.bold or after.colon):
        if not after.marker or after.colon:
            return base
    return base + 1


def groups(rows) -> list[dict]:
    """返回标题路径、最近标题 anchor 与有序 members。无标题时用首项作锚。

    同一发言内的重复文字仍保留各自的 id。一个标题可以属于多个小节，
    但每个小节只包含自己的清单。混合发言或编号有歧义时不输出索引。
    """
    if (len({(r["bank"], r["seq"], r["turn"], r["role"]) for r in rows}) != 1
            or len({r["id"] for r in rows}) != len(rows)):
        return []
    lines = [_line(row) for row in rows]
    multiline = any("\n" in row["text"] for row in rows)
    headings = []
    items = []
    result = []
    sections = set()

    def finish():
        if items and (len(items) > 1 or (headings and items[0].marker)):
            context = [key for h in headings for key in (h.line.key, *h.limits)]
            title = " / ".join(h.line.label for h in headings) or items[0].label
            result.append({
                "title": title,
                "anchor": headings[-1].line.key if headings else items[0].key,
                "kind": "section" if len(headings) > 1 else "list",
                "members": context + [item.key for item in items],
            })
        items.clear()

    fenced = False
    for i, line in enumerate(lines):
        before = lines[i - 1] if i else None
        after = lines[i + 1] if i + 1 < len(lines) else None
        # 长条目会按句或字符切开。同行且字符连续才可恢复为原条目的续片。
        if (items and multiline and not rows[i - 1]["text"].endswith("\n")
                and rows[i - 1]["end"] == rows[i]["start"]):
            items.append(line)
            continue
        if fenced or not line.label or _BREAK.match(line.label):
            finish()
            headings.clear()
            if line.label.startswith(("```", "~~~")):
                fenced = not fenced
            continue

        # 有缩进的续行或子项随主项保留。编号、标题和条件均不改写原文。
        if items and not line.level and line.indent > items[0].indent:
            items.append(line)
            continue
        if line.limit and not (line.marker or line.level or line.colon):
            if items and not (after and after.marker):
                if not re.match(r"^(?:if|when)\b|^(?:如果|若)", line.label, re.I):
                    items.append(line)
                finish()
                continue
            if not items and headings and not (after and after.marker):
                headings[-1].limits.append(line.key)
                continue

        if line.marker:
            # 同级标记返回，即使该条不再带子清单，也必须离开前一个对象。
            for j, h in enumerate(headings):
                if h.line.marker == line.marker and h.line.indent == line.indent:
                    finish()
                    del headings[j:]
                    break
        # 无项目符号时，下一行重复已见小节名，可据此识别新对象的短标题。
        repeat = (items and not items[0].marker and after and after.colon and headings
                  and (headings[0].line.key, after.label) in sections)
        rank = _rank(line, after, [] if repeat else items)
        if rank:
            finish()
            while headings and headings[-1].rank >= rank:
                headings.pop()
            if headings and line.colon:
                sections.add((headings[0].line.key, line.label))
            headings.append(_Heading(line, rank))
            continue

        if line.marker:
            if items and (line.marker != items[0].marker or line.restart
                          or line.indent < items[0].indent
                          or (before.gap and not headings and line.marker not in _ORDERED)):
                finish()
            items.append(line)
        elif (headings and headings[-1].line.colon and line.short
              and (not items or not items[0].marker) and not before.gap):
            # 明确冒号后的逐行短项。普通连续句子不因相邻而进入索引。
            items.append(line)
        else:
            finish()
            # 普通说明句不进入清单，也不终止有明确层级的 Markdown 章节。
            headings[:] = [h for h in headings if h.line.level]
    finish()
    return result
