"""Scope same-topic comparison to a reviewed subject and predicate.

The intake question describes the user's task. A single task may cover
multiple independent questions. Only a current, authorized graph can
disambiguate them. Never promote an unreviewed proposal to a topic.
"""
from collections import defaultdict

from team_memory.memory_graph import row_fingerprint
from team_memory.memory_instances import grounded_pair, name_key


def reviewed_axes(pool, graph):
    """Build both indexes without changing stored rows or their fingerprints."""
    if not graph or not graph.get("instance_index"):
        return {}, {}
    fingerprints = graph.get("fingerprints", {})
    if pool.keys() != fingerprints.keys() or any(
            row_fingerprint(row) != fingerprints[k] for k, row in pool.items()):
        return {}, {}
    candidates = defaultdict(dict)
    incoming = defaultdict(dict)
    for edge in graph.get("edges", []):
        pair = edge.get("instances")
        relation = edge.get("relation")
        if not pair or not isinstance(relation, str) or not relation.strip():
            continue
        for proof in edge.get("assertions", []):
            # A joint proof does not identify which judgment owns the relation.
            owners = proof.get("ids", [])
            if len(owners) != 1 or owners[0] not in pool:
                continue
            k = owners[0]
            quotes = [ref["摘句"] for ref in pool[k].get("refs", [])]
            endpoints = grounded_pair({"限定": proof.get("qualifier")}, quotes)
            if endpoints is None or endpoints != (pair.get("source"), pair.get("target")):
                continue
            subject = endpoints[0]
            # The value is intentionally excluded. Two competing values for
            # one property must still be compared, including negative evidence.
            key = name_key(subject), name_key(relation)
            candidates[k][key] = f"{subject} · {relation}"
            reverse = name_key(endpoints[1]), name_key(relation)
            incoming[k][reverse] = f"{endpoints[1]} · {relation}（反向查找）"

    unique = {k: next(iter(options.items())) for k, options in candidates.items()
              if len(options) == 1}
    by_task = defaultdict(set)
    for k, (key, _) in unique.items():
        by_task[name_key(pool[k]["question"])].add(key)
    forward = {k: label for k, (_, label) in unique.items()
               if len(by_task[name_key(pool[k]["question"])]) > 1}
    reverse = {k: next(iter(values.values())) for k, values in incoming.items()
               if len(values) == 1 and k in unique}
    return forward, reverse


def reviewed_topics(pool, graph):
    return reviewed_axes(pool, graph)[0]


def orient_topics(topics, incoming, paths):
    """Group by the known end of each step, including unseen alternatives.

    Asking who produced A must compare all producers of A. The same factory's
    product B is a different question. Only the comparison key changes. Never
    invert a predicate or turn a navigation path into evidence.
    """
    reverse = {name_key(incoming[k]) for k, path in paths.items()
               if k in incoming and path and not path[-1]["forward"]}
    if not reverse:
        return topics
    # Include competing and negative statements even if graph traversal skipped
    # them. Otherwise a less highly ranked alternative could go unnoticed.
    # A → B ← C is a common search result. Starting from A, the walk back
    # from B to C must not reorient the earlier A → B step. Only statements
    # without a route (such as a negative sibling) inherit another step's axis.
    oriented = dict(topics)
    for k, label in incoming.items():
        if path := paths.get(k):
            if not path[-1]["forward"]:
                oriented[k] = label
        elif name_key(label) in reverse:
            oriented[k] = label
    return oriented
