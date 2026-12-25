"""V11。只在传入的可见快照内补全证据，每次查阅最多返回 16 组。"""
from collections import defaultdict
import re
import unicodedata

from reflect_bridge.edition10 import CONTEXT as BASE_CONTEXT, Edition10
from reflect_bridge.rank09 import _normal, _words


CONTEXT = BASE_CONTEXT + (
    "发布记录可核对版次，具体含义须回查该版正文。逐个对照型号后缀、上下标和运算符，勿把邻近条目拼成同一对象。"
)
LIMIT = 16
_RELEASE = re.compile(r"发布|生效|颁布|施行|修订|替代|撤回|批准|发行|版次|修正|更新|release", re.I)
_BODY = re.compile(
    r"定义|指的是|是指|指代|表示|含义|意为|记作|称为|简称|用于|取值|计算|等于|"
    r"不得|必须|应当|须在|上限|下限|[=<>≤≥≠≈∈∝≡]|\b(?:means|denotes|defined)\b", re.I)
# 只做辅助排序。保留大小写与上下标，避免 NFKC 将 x² 变成 x2。
_NAME = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]+[-_]?\d+[A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*"
    r"(?:[ \t]+(?:[A-Z][a-z]+|[A-Z]{1,6})(?![a-zA-Z0-9]))?"
    r"|[A-Za-zΑ-ω](?![A-Za-z0-9])(?:_[A-Za-zΑ-ω0-9]+)?)"
    r"(?:\^[+-]?\d+)?[⁰¹²³⁴⁵⁶⁷⁸⁹₀-₉'′″*∗+⁺⁻−±~∞-]*")
_WIDTH = str.maketrans({n: n - 0xFEE0 for n in range(0xFF01, 0xFF5F)})


def _names(text):
    labels = _NAME.findall(unicodedata.normalize("NFC", text.translate(_WIDTH)))
    return {s for s in labels if not re.fullmatch(r"[vV]\d+(?:\.\d+)*", s)}


def _doc(row):
    m = row.get("metadata") or {}
    if m.get("doc"):
        return ("doc", m.get("family"), m["doc"], m.get("revision"), m.get("issued"), m.get("status"))
    sources = {ref["材料编号"] for ref in row.get("refs", ()) if ref.get("材料编号")}
    if len(sources) == 1:
        return ("ref", sources.pop(), row.get("version"))
    return ("row", row["id"])


def _evidence(row):
    # 限定在同份原件内去重。任一限制、解释、摘句或位置不同均保留。
    def key(part):
        refs = tuple((r.get("位置"), r.get("材料编号"), r.get("摘句")) for r in part.get("refs", ()))
        return part["claim"], refs
    return key(row), tuple(map(key, row.get("limits", ()))), tuple(map(key, row.get("explanations", ())))


def _text(row):
    parts = (row, *row.get("limits", ()), *row.get("explanations", ()))
    return " ".join(dict.fromkeys(t for p in parts for t in
                    (p["claim"], *(r.get("摘句", "") for r in p.get("refs", ())))))


class Edition11(Edition10):
    def select(self, query, rows):
        seeds = super().select(query, rows)
        if seeds and str(seeds[0]["id"]).casefold() == query.strip().casefold():
            return seeds

        selected, seen, anchors = [], set(), {}
        for row in seeds:
            doc = _doc(row)
            signature = doc, _evidence(row)
            if signature not in seen:
                selected.append(row)
                seen.add(signature)
                anchors.setdefault(doc, []).append(row)

        families = {doc[1] for doc in anchors if doc[0] == "doc" and doc[1]}
        query_terms, wanted = _words(_normal(query)), _names(query)
        missing = wanted.difference(*(_names(_text(r)) for r in selected))
        gaps = {doc for doc, hits in anchors.items()
                if all(_RELEASE.search(r["claim"]) and not _BODY.search(r["claim"]) for r in hits)}
        # 从种子只走一跳。同族已发布原件各自独立，不沿补回的条目继续扩散。
        groups = defaultdict(list)
        for row in rows:
            doc = _doc(row)
            peer = doc[0] == "doc" and doc[1] in families and doc[-1] == "published"
            if doc not in anchors and not peer and not missing:
                continue
            text = _text(row)
            names = _names(text)
            absent = bool(missing & names)
            if doc not in anchors and not peer and not absent:
                continue
            signature = doc, _evidence(row)
            if signature in seen:
                continue
            seen.add(signature)
            same = wanted & names
            if wanted and not same and any(a[0] == b[0] for a in wanted for b in names):
                continue
            overlap = query_terms & _words(_normal(text))
            body = bool(_BODY.search(text))
            release = bool(_RELEASE.search(row["claim"])) and not body
            if release and not _RELEASE.search(query):
                continue
            if not (same or overlap or body and doc in gaps):
                continue
            groups[doc].append(((absent, bool(same), body, len(overlap), not release), row))

        # 首轮每份原件只争取一个位置。有正文缺口的发布记录优先，第二轮补条件。
        def priority(doc):
            return doc in gaps, groups[doc][0][0], doc not in anchors

        for group in groups.values():
            group.sort(key=lambda pair: pair[0], reverse=True)
        order = sorted(groups, key=priority, reverse=True)
        for turn in range(2):
            for doc in order:
                if len(selected) >= LIMIT:
                    return selected
                if turn < len(groups[doc]):
                    score, row = groups[doc][turn]
                    if turn == 0 or score[1] or score[3]:
                        selected.append(row)
        return selected
