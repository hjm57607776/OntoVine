"""Bounded retrieval on the authorized graph. Paths are NOT inferred facts.

Graphiti 0.32.1 search_utils.rrf is reproduced below without changes.
The surrounding code is local. See memory_graph_recall_sources.md.
"""
"""
Copyright 2024, Zep Software, Inc.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""
from collections import Counter, defaultdict, deque
import math
import re
import unicodedata

from formation.grounded_scope import compare_profiles, describe
from formation.recall_filter import terms
from team_memory.memory_graph import row_fingerprint
from team_memory.memory_instances import name_key, token_pattern


# takes in a list of rankings of uuids
def rrf(
    results: list[list[str]], rank_const=1, min_score: float = 0
) -> tuple[list[str], list[float]]:
    scores: dict[str, float] = defaultdict(float)
    for result in results:
        for i, uuid in enumerate(result):
            scores[uuid] += 1 / (i + rank_const)

    scored_uuids = [term for term in scores.items()]
    scored_uuids.sort(reverse=True, key=lambda term: term[1])

    sorted_uuids = [term[0] for term in scored_uuids]

    return [uuid for uuid in sorted_uuids if scores[uuid] >= min_score], [
        scores[uuid] for uuid in sorted_uuids if scores[uuid] >= min_score
    ]


def _normal(s):
    return unicodedata.normalize("NFKC", s).strip().casefold()


def _token(term):
    left = r"(?<![a-z0-9_])" if re.match("[a-z0-9_]", term) else ""
    right = r"(?![a-z0-9_])" if re.match("[a-z0-9_]", term[-1]) else ""
    return left + re.escape(term) + right


def _anchors(question, nodes):
    """Longest exact mention, only within the stated scope of an alias."""
    text, terms = _normal(question), defaultdict(set)
    for key, node in nodes.items():
        words = [node["label"], *node.get("aliases", [])]
        for alias in node.get("scoped_aliases", []):
            scope = _normal(alias["scope"])
            if scope and re.search(_token(scope), text):
                words.append(alias["term"])
        for word in words:
            term = _normal(word)
            if len(term) >= 2 and term in text:
                terms[term].add(key)
    if not terms:
        return {}
    pattern = "|".join(_token(s) for s in sorted(terms, key=lambda s: (-len(s), s)))
    found = {}
    for m in re.finditer(pattern, text):
        options = terms[m[0]]
        if len(options) == 1:
            found.setdefault(next(iter(options)), m[0])
    return found


def _snapshot_matches(pool, graph):
    for key, version in graph.get("versions", {}).items():
        if key not in pool or version != pool[key].get("version"):
            return False
    if "fingerprints" in graph:
        fp = graph["fingerprints"]
        if pool.keys() != fp.keys() or any(fp[k] != row_fingerprint(r) for k, r in pool.items()):
            return False
    return True


def _profile(row):
    return describe("；".join([row.get("question", ""), row.get("claim", ""),
                              *(p["claim"] for p in row.get("limits", []))]))


def _conflicts(profile, context):
    return any(compare_profiles(p, profile)["status"] == "conflict" for p in context)


def _edge_key(edge):
    return (edge["source"], edge["target"], edge["relation"], _normal(edge.get("limits", "")))


def _origin(key, row):
    if len(key) <= 10:
        return "初搜 " + key
    text = " ".join((row.get("question") or row.get("claim") or "").split())
    return "初搜「" + text[:25] + ("…" if len(text) > 25 else "") + "」"


def _reference(key):
    return "依据 " + key if len(key) <= 10 else "完整依据见下"


def _instance_roots(question, index):
    """Prefer the complete name over embedded names of other entities."""
    text = name_key(question)
    possible = [key for key in index if len(key) >= 2 and key in text]
    if not possible:
        return {}
    pattern = "|".join(token_pattern(key) for key in sorted(possible, key=lambda k: (-len(k), k)))
    return dict.fromkeys(m[0] for m in re.finditer(pattern, text))


def _instance_recall(question, pool, graph, nodes, roots, denied, seeds, limit, hops):
    """Follow only grounded directed assertions, in either reading direction.

    A shared spelling across different roles is navigational only. Rank entire
    paths, so a useful final link doesn't crowd out its connecting evidence.
    """
    index, edges = graph["instance_index"], graph["edges"]
    requested = terms(question) - terms(" ".join(roots))
    seed_rank = {k: i for i, k in enumerate(seeds)}
    # Rank by the words a route explains outside the explicit entity names.
    # The cited text is particularly useful when predicate labels are in a
    # different language. No domain-specific predicate dictionary is needed.
    clues, profiles = {}, {}

    def inspect(i):
        if i in clues:
            return clues[i]
        edge = edges[i]
        pair = edge.get("instances")
        if (not pair or edge["polarity"] != "肯定" or _edge_key(edge) in denied
                or not edge["ids"] or not set(edge["ids"]) <= pool.keys()
                or edge["source"] not in nodes or edge["target"] not in nodes):
            return None
        words = terms(edge["relation"])
        for k in edge["ids"]:
            row = pool[k]
            words.update(terms(row["claim"]))
            for ref in row["refs"]:
                words.update(terms(ref["摘句"]))
        words -= terms(" ".join(pair.values()))
        clues[i] = requested & words
        return clues[i]

    scope = describe(question)
    queue = deque(((key,), (), (scope,), None, 0, 0) for key in roots)
    routes = []
    budget = max(64, min(512, 24 * limit))
    while queue and budget:
        visited, path, context, previous_type, changes, mismatches = queue.popleft()
        key = visited[-1]
        options = []
        for i in index[key]:
            if inspect(i) is None:
                continue
            edge = edges[i]
            pair = edge["instances"]
            forward = name_key(pair["source"]) == key
            start, end = ("source", "target") if forward else ("target", "source")
            nxt = name_key(pair[end])
            if name_key(pair[start]) != key or nxt in visited:
                continue
            current = edge[start]
            mismatch = int(previous_type is not None and previous_type not in nodes[current]["lineage"]
                           and current not in nodes[previous_type]["lineage"])
            turn = int(bool(path) and path[-1][1] != forward)
            rank = min(seed_rank.get(k, len(seeds)) for k in edge["ids"])
            priority = (nxt not in roots, -len(clues[i]), mismatch, turn, rank, i)
            options.append((priority, i, forward, nxt, edge[end], turn, mismatch))

        for _, i, forward, nxt, next_type, turn, mismatch in sorted(options):
            if not budget:
                break
            budget -= 1
            edge = edges[i]
            if i not in profiles:
                profiles[i] = (describe(edge["limits"]), *(_profile(pool[k]) for k in edge["ids"]))
            if any(_conflicts(p, context) for p in profiles[i]):
                continue
            route = (*path, (i, forward))
            routes.append((route, nxt in roots, changes + turn, mismatches + mismatch))
            if len(route) < min(4, hops) and nxt not in roots:
                queue.append(((*visited, nxt), route, context + profiles[i], next_type,
                              changes + turn, mismatches + mismatch))

    frequencies = Counter(t for words in clues.values() for t in words)
    weights = {t: math.log1p(len(clues) / n) for t, n in frequencies.items()}

    def rank_route(item):
        route, connected, changes, mismatches = item
        covered = set().union(*(clues[i] for i, _ in route))
        # A detour repeating an already matched word earns nothing.
        value = math.fsum(weights[t] for t in covered) / math.sqrt(len(route))
        return (not connected, -value, len(route), mismatches, changes)

    paths, steps = {}, {}
    for route, _, _, _ in sorted(routes, key=rank_route):
        trace, line = [], ""
        for i, forward in route:
            edge = edges[i]
            pair, rel = edge["instances"], edge["relation"]
            a, b = pair["source"], pair["target"]
            if not line:
                line = "问题命中 " + (a if forward else b)
            line += f" ─{rel}→ {b}" if forward else f" ←{rel}─ {a}"
            trace.append(dict(source=a, target=b, relation=rel, forward=forward,
                              source_type=nodes[edge["source"]]["label"],
                              target_type=nodes[edge["target"]]["label"],
                              ids=list(edge["ids"]), limits=edge["limits"]))
            for k in edge["ids"]:
                if k not in steps or len(trace) < len(steps[k]):
                    steps[k] = list(trace)
                    paths[k] = [line + " · " + _reference(k)]
    order = list(dict.fromkeys([*steps, *seeds]))
    chosen = order[:limit]
    return dict(ids=chosen, added=[k for k in chosen if k not in seeds],
                paths={k: paths[k] for k in chosen if k in paths},
                instance_paths={k: steps[k] for k in chosen if k in steps},
                truncated=not budget or len(order) > limit)


def expand(question, rows, graph, seed_ids, *, limit=5, hops=2):
    """Return ranked row IDs and navigation hints, never generated claims.

    rows must be the current authorized, reusable view passed to build_graph.
    Rebuild the projection after review/ACL changes. Call per subquestion.
    """
    counts = Counter(r["id"] for r in rows)
    pool = {r["id"]: r for r in rows if counts[r["id"]] == 1
            and r.get("status", "accepted") == "accepted" and r.get("visible", True)
            and r.get("active", True) and not r.get("blocked")}
    seeds = list(dict.fromkeys(k for k in seed_ids if k in pool))
    limit = max(0, limit)
    out = dict(ids=seeds[:limit], paths={}, added=[], truncated=len(seeds) > limit)
    if not (limit and hops > 0 and question.strip() and graph and _snapshot_matches(pool, graph)):
        return out

    nodes = {n["id"]: n for n in graph["nodes"] if set(n.get("ids", [])) <= pool.keys()}
    roots = _anchors(question, nodes)
    broad = {n.get("parent") for n in nodes.values()}
    bindings = graph["bindings"]
    details = graph.get("binding_details", {})
    adj, mentions = defaultdict(list), defaultdict(list)
    supports = set()
    denied = {_edge_key(edge) for edge in graph["edges"]
              if edge["polarity"] == "否定" and edge["ids"] and set(edge["ids"]) <= pool.keys()}
    instances = _instance_roots(question, graph.get("instance_index", {}))
    if instances:
        return _instance_recall(question, pool, graph, nodes, instances, denied, seeds, limit, hops)
    for edge in graph["edges"]:
        ids = edge["ids"]
        supports.update(ids)
        a, b = edge["source"], edge["target"]
        if (edge.get("instances") or edge["polarity"] != "肯定" or _edge_key(edge) in denied
                or not ids or not set(ids) <= pool.keys()
                or a == b or a not in nodes or b not in nodes):
            continue
        adj[a].append((edge, b, True))
        adj[b].append((edge, a, False))
    # A claim bound by an assertion may only be reached via that assertion.
    # Otherwise a negative/qualified assertion could bypass the edge check.
    for k, bound in bindings.items():
        if k not in pool or k in supports:
            continue
        for node in bound:
            kinds = {x["kind"] for x in details.get(k, []) if x["node"] == node}
            if not kinds or "mention" in kinds or "concept" in kinds:
                mentions[node].append((k, "concept" in kinds))

    question_scope = describe(question)
    profiles = {}

    def profile(key):
        if key not in profiles:
            profiles[key] = _profile(pool[key])
        return profiles[key]

    queue = deque()
    if roots:
        for node, term in roots.items():
            label = nodes[node]["label"]
            name = label if _normal(label) == term else f"{term}（{label}）"
            queue.append(((node,), "问题命中 " + name, (question_scope,)))
    # A literal concept must not hide a direct hit already supported by that
    # same topic. Require a common reviewed node, not just two similar titles.
    def same_topic(key):
        q = pool[key].get("question", "")
        bound = set(bindings.get(key, ())) - broad
        if not q or not bound:
            return False
        for other in seeds:
            if other == key:
                continue
            if pool[other].get("question") != q or _conflicts(profile(other), (question_scope, profile(key))):
                continue
            other_nodes = set(bindings.get(other, ())) - broad
            if not (other_nodes & roots.keys() and other_nodes & bound):
                continue
            if any(other in e["ids"] for n in other_nodes & roots.keys() for e, _, _ in adj[n]):
                return True
        return False

    if not roots or (seeds and same_topic(seeds[0])):
        # Only use the leading direct hit, never a collection of unrelated
        # lower-ranked hits or arbitrary co-mentions.
        for key in seeds[:1]:
            if key in supports and not any(key in e["ids"] for n in bindings.get(key, [])
                                           for e, _, _ in adj[n]):
                continue
            if _conflicts(profile(key), (question_scope,)):
                continue
            for node in bindings.get(key, []):
                if node in nodes and node not in broad:
                    path = f"{_origin(key, pool[key])} → {nodes[node]['label']}"
                    queue.append(((node,), path, (question_scope, profile(key))))

    # Allow forward and reverse walks but don't jump between different
    # questions just because both used the same input or measured the same Y.
    queue = deque((*root, None) for root in queue)
    budget = max(32, min(256, limit * 12))
    paths, best = defaultdict(list), {}
    cut = False

    def offer(key, path, cost):
        if path not in paths[key] and len(paths[key]) < 3:
            paths[key].append(path)
        if key not in best or cost < best[key]:
            best[key] = cost

    while queue and budget > 0:
        visited, path, context, direction = queue.popleft()
        node, depth = visited[-1], len(visited) - 1
        budget -= 1
        if node in broad:
            continue
        # Bound generic fan-out without classifying subject matter by keyword.
        if depth < min(hops, 3):
            for edge, nxt, forward in adj[node]:
                if nxt in visited or nxt in broad or (direction is not None and forward != direction):
                    continue
                if budget <= 0:
                    cut = True
                    break
                budget -= 1
                guard = edge.get("limits", "")
                scope = describe(guard)
                if _conflicts(scope, context):
                    continue
                expanded = context + (scope,)
                if any(_conflicts(profile(k), expanded) for k in edge["ids"]):
                    continue
                label = edge["relation"] + (f"（{guard}）" if guard else "")
                arrow = f" ─{label}→ " if forward else f" ←{label}─ "
                link = path + arrow + nodes[nxt]["label"]
                for key in edge["ids"]:
                    offer(key, link + " · " + _reference(key), (depth, 0))
                scope_chain = expanded + tuple(profile(k) for k in edge["ids"])
                queue.append((visited + (nxt,), link, scope_chain, forward))
        if len(mentions[node]) > max(12, 2 * limit):
            cut = True
            continue
        for key, definition in mentions[node]:
            if _conflicts(profile(key), context):
                continue
            reason = "概念定义" if definition else "同一概念"
            offer(key, f"{path} · {reason} · {_reference(key)}", (depth + int(definition), 1))
    novel = [k for k in sorted(best, key=best.get) if k not in seeds]
    order, _ = rrf([seeds, novel])
    chosen = order[:limit]
    return dict(ids=chosen, added=[k for k in chosen if k not in seeds],
                paths={k: paths[k] for k in chosen if k in paths},
                truncated=cut or bool(queue) or len(order) > limit)
