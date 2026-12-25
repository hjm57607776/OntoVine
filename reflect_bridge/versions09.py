"""给 Reflect 补充文档版本线索。每次只在本次授权快照内计算。"""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _targets(meta, visible):
    refs = meta.get("supersedes")
    if not isinstance(refs, (tuple, list)):
        return frozenset()
    return frozenset(_text(ref) for ref in refs if _text(ref) in visible)


def _brief(names, count=None):
    if count is None:
        count = len(names)
    return "、".join(sorted(names)[:3]) + (f"等{count}份" if count > 3 else "")


def _family(docs):
    """同一文档可能拆成多行。先合并文档，再判定替代关系。"""
    known, uncertain = {}, set()
    for doc, entries in docs.items():
        variants = {(_text(m.get("status")), _text(m.get("issued")),
                     _text(m.get("revision")), _targets(m, docs)) for _, m in entries}
        if len(variants) != 1:
            uncertain.add(doc)
            continue
        status, issued, _, refs = variants.pop()
        if status == "published":
            known[doc] = issued, refs

    # 方向为新版 -> 被替代文档。日期只用于发现倒置，绝不据此创建边。
    graph = {doc: refs.intersection(known) for doc, (_, refs) in known.items()}
    for doc, refs in graph.items():
        for old in refs:
            if known[doc][0] and known[old][0] and known[doc][0] < known[old][0]:
                uncertain.update((doc, old))
    while True:
        edges = {doc: refs - uncertain for doc, refs in graph.items() if doc not in uncertain}
        try:
            TopologicalSorter(edges).prepare()
            break
        except CycleError as error:
            uncertain.update(error.args[1])

    successors = defaultdict(set)
    for doc, refs in edges.items():
        for old in refs:
            successors[old].add(doc)
    candidates = sorted(set(edges) - successors.keys())
    notes = {doc: "版本信息冲突，替代关系未定，须核对原文" for doc in uncertain}
    for doc, refs in edges.items():
        parts = []
        if refs:
            parts.append("明确替代" + _brief(refs))
        if doc in successors:
            newer = {name + ("（" + known[name][0] + "发布）" if known[name][0] else "")
                     for name in successors[doc]}
            parts.append("历史版本，已被" + _brief(newer) + "替代，按所问时点回查")
        elif len(candidates) > 1:
            others = _brief([name for name in candidates[:4] if name != doc], len(candidates) - 1)
            parts.append("与" + others + "并列发布，如有冲突则未定，勿按日期或版号取舍")
        elif uncertain:
            parts.append("同组版本关系未定，须核对原文")
        else:
            parts.append("可见资料中未见本版被替代")
        notes[doc] = "。".join(parts)
    return notes


def annotations(rows):
    """返回可见行 id 到说明的映射，不改写原始记录或使用正文推测版本。"""
    result = {}
    groups = defaultdict(lambda: defaultdict(list))
    labels = {"published": "已发布", "draft": "草稿，不能作为正式依据",
              "withdrawn": "已撤回，仅供历史回查"}
    for row in rows:
        key, meta = row["id"], row.get("metadata")
        result[key] = ""
        if not isinstance(meta, dict) or not meta:
            continue
        family, doc, revision, issued, status = (
            _text(meta.get(field)) for field in ("family", "doc", "revision", "issued", "status"))
        fields = [family, doc, "版号" + revision if revision else "", issued,
                  labels.get(status, "发布状态未定")]
        result[key] = " · ".join(item for item in fields if item)
        if family and doc:
            groups[family][doc].append((key, meta))

    for docs in groups.values():
        for doc, note in _family(docs).items():
            for key, _ in docs[doc]:
                result[key] += "。" + note
    return result
