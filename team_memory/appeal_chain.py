"""Validate the shape of an appeal against the current, authorized ontology.

The path is a navigation aid only. Identity, meaning and applicability still
need to be verified independently from the original quotations.
"""
from copy import deepcopy

from team_memory.memory_graph import readable_statements, row_fingerprint
from team_memory.memory_graph_recall import _edge_key
from team_memory.memory_instances import name_key


def _authorized(step, raw, graph, nodes, denied):
    """A reverse traversal does not reverse the stored predicate or its evidence."""
    owners = raw["ids"]
    for edge in graph["edges"]:
        if (edge["polarity"] != "肯定" or edge["ids"] != owners or _edge_key(edge) in denied
                or edge.get("instances") != dict(source=step["source"], target=step["target"])
                or edge["relation"] != step["relation"] or edge["limits"] != raw["limits"]
                or nodes[edge["source"]]["label"] != step["source_type"]
                or nodes[edge["target"]]["label"] != step["target_type"]):
            continue
        if not any(rel["id"] == edge["relation_id"] and rel["label"] == edge["relation"]
                   and rel["source"] in nodes[edge["source"]]["lineage"]
                   and rel["target"] in nodes[edge["target"]]["lineage"]
                   for rel in graph["relations"]):
            continue
        # A note or exception may mention the same two names. Verify that
        # these assertions actually cite the main statements at these locations.
        proved = set()
        for assertion in edge["assertions"]:
            guards = sorted({p["claim"] for k in assertion["ids"] for p in graph["statements"][k]["limits"]})
            if assertion["conditions"] != guards:
                continue
            for block in assertion["evidence"]:
                for key in block["ids"]:
                    if (key in assertion["ids"] and key in owners
                            and block["refs"] == graph["statements"][key]["refs"]):
                        proved.add(key)
        if proved == set(owners):
            return True
    return False


def _chain(draft, citations, hits, graph):
    from team_memory.memory_synthesis import _bound_rows, _trace, _cited_path

    refs = draft["refs"]
    if (not isinstance(refs, list) or not refs or len(refs) != len(set(refs))
            or any(type(n) is not int or not 1 <= n <= len(citations) for n in refs)):
        return []
    selected = [citations[n - 1] for n in refs]
    owners = {c["id"] for c in selected}
    required = {c["n"] for c in citations if c["id"] in owners and c["kind"] in ("claim", "limit")}
    if not required <= set(refs) or draft["quotes"] != [c["claim"] for c in selected]:
        return []
    rows = _bound_rows(citations, hits)
    if not rows:
        return []
    for row in readable_statements(rows.values()):
        key = row["id"]
        if (type(graph["versions"][key]) is not int or graph["versions"][key] != row["version"]
                or row_fingerprint(graph["statements"][key]) != row_fingerprint(row)):
            return []
    trace = _trace(draft, citations, rows)
    if any(row_fingerprint(draft[k]) != row_fingerprint(v) for k, v in trace.items()):
        return []
    nodes = {n["id"]: n for n in graph["nodes"]}
    denied = {_edge_key(e) for e in graph["edges"] if e["polarity"] == "否定"}
    claims = [c for c in selected if c["kind"] == "claim"]
    by_owner = {k: [c for c in claims if c["id"] == k] for k in owners}
    for key in owners:
        path = rows[key].get("instance_path")
        steps = _cited_path(path, by_owner)
        if not 2 <= len(steps) <= 4 or steps not in trace["paths"] or key not in path[-1]["ids"]:
            continue
        if {k for e in path for k in e["ids"]} != owners:
            continue
        names = {name_key(s[k]) for s in steps for k in ("source", "target")}
        if len(names) != len(steps) + 1:
            continue
        if all(_authorized(s, e, graph, nodes, denied) for s, e in zip(steps, path)):
            return deepcopy(steps)
    return []


def chain_for(draft, citations, hits, graph):
    """Return a verified two-to-four hop projection, or [] to decline appeal."""
    if not graph:
        return []
    try:
        return _chain(draft, citations, hits, graph)
    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
        return []
