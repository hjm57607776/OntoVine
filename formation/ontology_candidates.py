"""Authorized, read-only schema retrieval for the Organizer. See ontology_sources.md."""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import re
import unicodedata

from team_memory.ontology import norm


def _text(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _tokens(value):
    tokens = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9_]+[+-]?|[^\W\d_]", _text(value)):
        if "\u3400" <= word[0] <= "\u9fff":
            tokens.update(word[i:i + 2] for i in range(len(word) - 1))
        else:
            tokens.add(word)
    return tokens


def _mentioned(label, text):
    # Do not match Re inside 'pressure', or y inside y⁺.
    token = _text(label)
    if not token:
        return False
    left = r"(?<![a-z0-9_])" if re.match("[a-z0-9_]", token[0]) else ""
    right = r"(?![a-z0-9_+-])" if re.match("[a-z0-9_+-]", token[-1]) else ""
    return bool(re.search(left + re.escape(token) + right, text))


def _document(row, names):
    pieces = [row["名称"], *row.get("别名", []), row.get("含义", "")]
    for alias in row.get("限定别名", []):
        pieces.extend((alias["原词"], alias["范围"]))
    for part in ("定义", "属性", "关系", "约束"):
        for key, value in row.get(part, {}).items():
            pieces.extend((key, value))
    for field in ("上位", "起点", "终点"):
        if row.get(field):
            pieces.append(names[row[field]])
    return " ".join(dict.fromkeys(filter(None, pieces)))


def _dense(queries, docs, embed):
    """EDC retrieve_similar_relations, adapted for multi-chunk local BGE and both node kinds."""
    from team_memory.retrieval import CACHE, INSTRUCTION, LOCK, encoder
    with LOCK:
        encode = encoder() if embed is None else embed
        import numpy as np

        def vector(text):
            value = np.asarray(encode(text), dtype=np.float32)
            if value.ndim not in (1, 2) or not value.size or not np.isfinite(value).all():
                raise ValueError("空向量或非法向量")
            value = np.atleast_2d(value)
            sizes = np.linalg.norm(value, axis=1, keepdims=True)
            if (sizes <= 0).any():
                raise ValueError("零向量")
            return value / sizes

        def document(text):
            if embed is not None:
                return vector(text)
            key = ("ontology", sha256(text.encode("utf-8")).digest())
            if key not in CACHE:
                CACHE[key] = vector(text)
                if len(CACHE) > 2000:
                    CACHE.popitem(last=False)
            CACHE.move_to_end(key)
            return CACHE[key]

        chunks = [document(doc) for doc in docs]
        matrix = np.vstack(chunks)
        offsets = np.cumsum([0, *(len(chunk) for chunk in chunks[:-1])])
        best = np.full(len(chunks), -np.inf)
        for text in queries:
            query_embedding = vector(INSTRUCTION + text if embed is None else text)
            scores = query_embedding @ matrix.T
            best = np.maximum(best, np.maximum.reduceat(scores.max(axis=0), offsets))
        highest_score_indices = np.argsort(-best, kind="stable")
        return {int(index): float(best[index]) for index in highest_score_indices}


def select_fragment(question, atoms, classes=(), relations=(), *, limit=24, embed=None):
    """Return a bounded set of seeds plus ancestors and endpoints, never membership decisions.

    Supply an already authorized snapshot, using the same class/relationship format as
    propose_ontology. embed(text) may return a vector or a matrix of chunk vectors.
    None selects local BGE when narrowing is needed. False disables semantic ranking.
    """
    from .organizer_ontology import _catalog, _visible
    classes, relations = list(classes), list(relations)
    _catalog(classes, relations)
    if type(limit) is not int or limit < 1:
        raise ValueError("候选数量必须是正整数")
    if not isinstance(question, str):
        raise ValueError("问题必须是文字")
    queries = []
    for row in atoms:
        claim = row.get("完整陈述") or row.get("陈述") or row.get("claim")
        if (not _visible(row) or not _visible(row.get("来源", {}))
                or not isinstance(claim, str) or not claim.strip()):
            raise ValueError("只检索已获准且有完整陈述的原子")
        excerpts = []
        for ref in row.get("原话依据", []):
            if isinstance(ref, dict):
                if not _visible(ref):
                    raise ValueError("原话依据不可用")
                ref = ref["摘句"]
            if not isinstance(ref, str):
                raise ValueError("原话依据缺少摘句")
            excerpts.append(ref)
        queries.append(" ".join(dict.fromkeys([claim, *excerpts])))
    if not queries or not (classes or relations):
        return dict(classes=[], relations=[], matches=[], truncated=False, warnings=[])
    queries = list(dict.fromkeys(queries))
    # The question adds context for ambiguous terminology. It is never evidence.
    text = _text("\n".join(queries))
    question = _text(question)
    terms = _tokens(text)
    context = _tokens(question)
    rows = classes + relations
    names = {row["编号"]: row["名称"] for row in classes}
    positions = {row["编号"]: i for i, row in enumerate(classes)}
    docs = [_document(row, names) for row in rows]
    warnings, dense = [], {}
    if embed is not False and (embed is not None or len(rows) > limit):
        try:
            dense = _dense(queries, docs, embed)
        except Exception as exc:
            # Optional encoder errors must neither lose lexical candidates nor echo text.
            warnings.append(f"向量检索不可用（{type(exc).__name__}），仅按名称、别名和定义检索。")

    labels, references = defaultdict(set), defaultdict(set)
    reasons, keywords = {}, {}
    for i, (row, doc) in enumerate(zip(rows, docs)):
        primary = [row["名称"], *row.get("别名", [])]
        scoped = [item["原词"] for item in row.get("限定别名", [])]
        for name in (row["编号"], *primary):
            references[(i < len(classes), norm(name))].add(i)
        for name in primary + scoped:
            if _mentioned(name, text):
                labels[(i < len(classes), norm(name))].add(i)
        reason = []
        if _mentioned(row["名称"], text):
            reason.append("名称")
        if any(_mentioned(label, text) for label in primary[1:]):
            reason.append("别名")
        if any(_mentioned(label, text) for label in scoped):
            reason.append("限定别名待核范围")
        if any(_mentioned(label, question) for label in primary):
            reason.append("问题用词")
        tokens = _tokens(doc)
        overlap = len(tokens & terms)
        keywords[i] = (overlap + .25 * len(tokens & context)) / max(1, len(tokens)) ** .5
        if overlap:
            reason.append("定义或端点关键词")
        reasons[i] = reason

    # Name mentions outrank paraphrases. Reciprocal ranks let either retrieval route win.
    scores = defaultdict(float)
    lexical = sorted((i for i in keywords if keywords[i] > 0), key=lambda i: -keywords[i])
    for ranked in (lexical, list(dense)):
        for order, i in enumerate(ranked, 1):
            scores[i] += 1 / (12 + order)

    def order_key(i):
        direct = any(reason in reasons[i] for reason in ("名称", "别名", "限定别名待核范围"))
        return (not direct, "问题用词" not in reasons[i], -scores[i], -dense.get(i, -1), i)

    pool = [i for i in range(len(rows)) if len(rows) <= limit or i in scores or reasons[i]]
    seeds = sorted(pool, key=order_key)[:limit]
    selected = set(seeds)
    # Keep collisions visible, otherwise truncation can make a polysemous alias look unique.
    for indices in labels.values():
        if len(indices) > 1 and indices & selected:
            for i in indices:
                selected.add(i)
                reasons[i].append("同名待辨")
    # Follow declared restrictions, never every incoming edge of a common ancestor.
    # A set of visited indices makes self-references and reciprocal constraints finite.
    queue = sorted(selected)
    def include(j, reason):
        if j not in selected:
            selected.add(j)
            queue.append(j)
        if reason not in reasons[j]:
            reasons[j].append(reason)

    for i in queue:
        row = rows[i]
        for field in ("起点", "终点", "上位"):
            if row.get(field):
                include(positions[row[field]], field)
        for predicate, target in row.get("关系", {}).items():
            for concept, name in ((False, predicate), (True, target)):
                for j in sorted(references.get((concept, norm(name)), ())):
                    include(j, "类别声明的关系目标" if concept else "类别声明的关系")
    matches = []
    for i in [*seeds, *sorted(selected.difference(seeds))]:
        matches.append(dict(类型="概念" if i < len(classes) else "关系", 编号=rows[i]["编号"],
                            线索=reasons[i], 关键词=round(keywords[i], 4),
                            语义相似度=round(dense[i], 4) if i in dense else None, 种子=i in seeds))
    return dict(classes=[deepcopy(row) for i, row in enumerate(classes) if i in selected],
                relations=[deepcopy(row) for i, row in enumerate(relations, len(classes)) if i in selected],
                matches=matches, truncated=len(selected) < len(rows), warnings=warnings)
