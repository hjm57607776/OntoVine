"""05 → 06. Find pairs worth reading, without asserting a link or changing 04.

Only the host supplies the current authorized graph. 05 can name new atoms
but cannot select old IDs, read the library or promote a proposal to evidence.
"""
from collections import defaultdict
from copy import deepcopy
from itertools import chain, combinations, product
import unicodedata

from .ontology_stage import _digest
from .recall_filter import note_scope_allows, settings


def mapping_stamp(report):
    """Bind proposals to the question, exact versions and evidence seen at 05."""
    return _digest([report["问题"], report["原子"], report["本体提案"],
                    report["本体核验"]["状态"]])


# Bounds apply only to extra comparisons, never to existing notes or links.
MAX_EXTRA = 24
MAX_BUCKET = 32


def _name(s):
    # Keep signs and punctuation in technical names. No fuzzy alias matching.
    return unicodedata.normalize("NFC", s).strip() if isinstance(s, str) and len(s) <= 96 else ""


def approved_index(graph):
    """Use proof-backed nodes and directed assertions, not free text mentions."""
    broad = {n["parent"] for n in graph["nodes"] if n.get("parent")}
    nodes = {n["id"]: n for n in graph["nodes"] if n["id"] not in broad}
    labels = defaultdict(set)
    for key, node in nodes.items():
        for name in [node["label"], *node.get("aliases", [])]:
            labels[_name(name)].add(key)
    names = {s: nodes[next(iter(ids))]["label"] for s, ids in labels.items() if s and len(ids) == 1}
    bindings = defaultdict(set)
    for n in nodes.values():
        bindings[(n["label"],)].update(n["ids"])
    def signature(e):
        return e["source"], e["relation"], e["target"], _name(e.get("limits", ""))

    denied = {signature(e) for e in graph["edges"] if e["polarity"] == "否定"}
    for edge in graph["edges"]:
        a, b = edge["source"], edge["target"]
        if (a not in nodes or b not in nodes or edge["polarity"] != "肯定"
                or signature(edge) in denied or not _name(edge["relation"])):
            continue
        left, right = nodes[a]["label"], nodes[b]["label"]
        for key in ((left,), (right,), (left, edge["relation"], right)):
            bindings[key].update(edge["ids"])
    return names, bindings, graph["versions"]


def _keys(report, new, names):
    """Constrain the evidence IDs to the actual handoff from 05."""
    groups = defaultdict(set)
    concepts, relations = {}, set()
    for item in report["本体提案"]:
        c = item.get("候选", {})
        ids = c.get("依据")
        if (item.get("仅供复核") is not True or not ids or ids != item.get("依据")
                or not set(ids) <= new or item.get("隔离")
                or any(text in item.get("建议", "") for text in ("暂缓", "同批近名", "不符", "重名"))):
            continue
        name = _name(c.get("名称"))
        if item.get("建议") == "同名或别名待辨":
            # An exact, unique name in the approved graph permits comparison
            # only. Homonyms and scoped aliases cannot cross this boundary.
            exact = [h for h in item.get("近名", []) if h.get("same")]
            if len(exact) != 1 or name not in names:
                continue
        if item["类型"] == "概念" and name and c.get("类型", "类别") == "类别":
            concepts[name] = names.get(name, name)
            groups[(concepts[name],)].update(ids)
        elif item["类型"] == "关系" and name:
            # 05 already checks direction and subclass compatibility, including
            # statements whose actual endpoints are narrower than the rule.
            relations.add(name)
    for item in report["本体提案"]:
        if item.get("类型") != "说法" or item.get("仅供复核") is not True or item.get("隔离"):
            continue
        c = item["候选"]
        a, pred, b = (_name(c[k]) for k in ("主语", "关系", "宾语"))
        if (c.get("极性") != "肯定" or c["依据"] != item["依据"] or not set(c["依据"]) <= new
                or a not in concepts or b not in concepts or pred not in relations):
            continue
        groups[(concepts[a], pred, concepts[b])].update(c["依据"])
    return groups


def _stamp(report):
    # 07 (including an offline save_draft rebuild) checks the same report.
    return _digest([mapping_stamp(report), report["旧记录"], report["对照"], report["本体对照"]])


def extra_pairs(report):
    if not report.get("本体对照") and "本体对照摘要" not in report:
        return
    if report.get("本体对照摘要") != _stamp(report):
        raise ValueError("本体对照或原文版本已变，请重新核对。")
    for row in report["本体对照"]:
        if row["补查"]:
            yield tuple(row["编号"])


def _comparisons(groups, previous, current):
    """Emit bounded groups, plus one hop over approved, still supported edges.

    A path to another concept is distinct from both atoms asserting a triple.
    No triples are composed and reverse lookups keep the original direction.
    """
    for key, ids in groups.items():
        old = previous.get(key, set())
        if len(ids) + len(old) > MAX_BUCKET:
            yield key, None
            continue
        yield key, chain(combinations(sorted(ids), 2), product(sorted(ids), sorted(old)))
    for edge, owners in previous.items():
        if len(edge) != 3 or edge[0] == edge[2] or not owners:
            continue
        left, right = (edge[0],), (edge[2],)
        if not (left in groups or right in groups) or not all(current(k) for k in owners):
            continue
        for start, end in ((left, right), (right, left)):
            ids = groups.get(start)
            if not ids:
                continue
            other = groups.get(end, set())
            old = previous.get(end, set())
            path = ("沿关系", *edge)
            if len(ids) + len(other) + len(old) > MAX_BUCKET:
                yield path, None
                continue
            yield path, product(sorted(ids), sorted((old | other) - owners))


def select_pairs(report, records, new, eligible, valid, *, pool=None, approved=None, verify=None):
    """Intersect postings before any text is sent. Never override a 04 veto."""
    if report.get("本体核验", {}).get("状态") not in ("完成", "部分暂停"):
        return
    if not report.get("本体提案"):
        return
    if report.get("本体映射摘要") != mapping_stamp(report):
        report["待核"].append("本体映射与原子快照不一致，本轮只按原有对照核查。")
        return
    names, previous, versions = approved or ({}, {}, {})
    pool = pool or {}
    cfg = settings(report.get("筛选汇总", {}).get("策略"))
    groups = _keys(report, new, names)
    seen = {frozenset((r["新编号"], r["旧编号"])) for r in report["对照"]}
    blocked = set(report["关联待核"])

    def current(key):
        return (key in pool and key not in new and key not in blocked
                and not pool[key].get("需补查") and pool[key].get("处理") != "挂起"
                and type(pool[key]["版本"]) is type(versions.get(key)) and pool[key]["版本"] == versions[key])

    scores = defaultdict(set)
    skipped = False
    for key, pairs in _comparisons(groups, previous, current):
        if pairs is None:
            skipped = True
            continue
        for a, b in pairs:
            if a == b or {a, b} & blocked or (b not in new and not current(b)):
                continue
            pair = frozenset((a, b))
            if pair in seen and pair not in eligible:
                continue
            if b in new and a > b:
                a, b = b, a
            scores[a, b].add(key)

    def rank(pair):
        keys = scores[pair]
        return -sum(len(k) == 3 for k in keys), -len(keys), pair

    hints, added = [], 0
    used = defaultdict(int)
    for a, b in sorted(scores, key=rank):
        extra = frozenset((a, b)) not in seen
        if extra:
            bucket = "batch_limit" if b in new else "limit"
            if not cfg[bucket]:
                continue
            if (added >= MAX_EXTRA or used[a, bucket] >= cfg[bucket]
                    or b in new and used[b, bucket] >= cfg[bucket]):
                skipped = True
                continue
            other = records[b] if b in new else pool[b]
            if (not valid(records[a], other) or not note_scope_allows(records[a], other)
                    or not note_scope_allows(other, records[a])):
                continue
            if verify is not None:
                facts = verify(deepcopy(other), deepcopy(records[a]))
                if (not isinstance(facts, dict) or facts.get("问题") == "不同"
                        or facts.get("条件") == "不同" or facts.get("结论") == "不相容"
                        or facts.get("指向旧版") or facts.get("旧错已证实")):
                    continue
            if b not in new:
                # Keep the previous conclusion and all of its restrictions
                # together. Missing/withdrawn dependencies cannot be bypassed.
                refs = [b, *other.get("需联读", [])]
                if (len(refs) > MAX_BUCKET or any(k not in pool or k in new or k in blocked
                        or not valid(records[a], pool[k]) for k in refs)):
                    continue
                for k in refs:
                    if k not in records:
                        records[k] = deepcopy(pool[k])
                        report["旧记录"].append(records[k])
            added += 1
            used[a, bucket] += 1
            if b in new:
                used[b, bucket] += 1
        keys = scores[a, b]
        hints.append({"编号": [a, b], "补查": extra,
                      "共同概念": sorted(k[0] for k in keys if len(k) == 1)[:4],
                      "共同关系": sorted(list(k) for k in keys if len(k) == 3)[:2],
                      "关联路径": sorted(list(k[1:]) for k in keys if len(k) == 4)[:2]})
    if skipped:
        report["待核"].append("本体候选范围较大，已限制本轮补查，不能据此认定没有其他关联。")
        report["本体补查截断"] = True
    if hints:
        report["本体对照"] = hints
        report["本体对照摘要"] = _stamp(report)
