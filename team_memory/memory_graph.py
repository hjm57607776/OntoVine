"""Project the approved, currently readable claims into an in-memory graph.

Call build_graph with MemoryStore.visible rows *after* permission, revision
and expiry filtering, plus Taxonomy.state for that same view. Rebuild after a
source, review or ACL change. Never use a word match as an assertion.

The endpoint matching loop adapts Graphiti's _edge_types_for_endpoints.
Changes, attribution and full license in memory_graph_sources.md.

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
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re
import unicodedata

from team_memory.ontology import Vocabulary, norm
from team_memory.memory_instances import grounded_pair, name_key

_FIELDS = ("材料编号", "版本", "位置", "摘句", "消息号", "起", "止", "发言人", "来源类型")
_GLOBAL = {"通用", "全局", "不限", "所有场景", "全局通用", "全部场景", "global", "all", "通用场景"}


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode("utf8")).hexdigest()


def row_fingerprint(row):
    """Bind the graph to the whole reviewed claim, including its attached notes."""
    return _digest(row)


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _current(r):
    return (isinstance(r, dict)
            and all(r.get(f, True) is True for f in
                    ("可见", "可读", "有效", "active", "checked", "eligible", "visible"))
            and not any(r.get(f) for f in ("挂起", "整份挂起", "blocked", "blockers", "retired"))
            and r.get("处理") != "挂起"
            and ("当前版本" not in r or "版本" in r and type(r["版本"]) is type(r["当前版本"])
                 and r["版本"] == r["当前版本"]))


def _ref(ref):
    if (not _current(ref) or not all(_text(ref.get(f)) for f in ("材料编号", "位置", "摘句"))
            or not (type(ref.get("版本")) is int and ref["版本"] > 0 or _text(ref.get("版本")))):
        return None
    if "起" in ref or "止" in ref:
        lo, hi = ref.get("起"), ref.get("止")
        if type(lo) is not int or type(hi) is not int or lo < 0 or hi - lo != len(ref["摘句"]):
            return None
    if any(k in ref and not _text(ref[k]) for k in ("消息号", "发言人", "来源类型")):
        return None
    return {f: ref[f] for f in _FIELDS if f in ref}


def _part(p):
    if not _current(p) or not _text(p.get("claim")) or not isinstance(p.get("refs"), list):
        return None
    refs = [_ref(x) for x in p["refs"]]
    if refs and all(refs):
        return dict(claim=p["claim"], refs=refs)


def _statements(rows):
    for r in rows.values():
        item = _part(r)
        version = r.get("version")
        if (not item or r.get("status", "accepted") != "accepted"
                or type(version) is not int or version < 1
                or any(not isinstance(r.get(field, []), list) for field in ("limits", "explanations"))):
            continue
        item.update(id=r["id"], version=version,
                    limits=[_part(p) for p in r.get("limits", [])],
                    explanations=[_part(p) for p in r.get("explanations", [])])
        if all(item["limits"] + item["explanations"]):
            yield item


def readable_statements(rows):
    """Copy just reviewed text and anchored references from the host's authorized view."""
    return list(_statements(_unique(rows, "id")))


def _unique(items, field):
    """Quarantine every occurrence of a duplicate identity, even if one was revoked."""
    pool = [r for r in items if isinstance(r, dict) and _text(r.get(field))]
    counts = Counter(r[field] for r in pool)
    return {r[field]: r for r in pool if counts[r[field]] == 1 and _current(r)}


def _parts(r):
    yield r
    yield from r["limits"]
    yield from r["explanations"]


def _proof(item, pointers):
    """Proposal atom versions may be draft hashes. Match the original document
    version and exact source coordinates to *current* claim parts instead.
    """
    c, used, evidence = item.get("candidate"), item.get("used_ids"), item.get("evidence")
    if not (_current(c) and isinstance(used, list) and used and all(map(_text, used))
            and set(used) <= pointers.keys() and isinstance(evidence, list) and evidence
            and isinstance(c.get("依据"), list) and all(map(_text, c["依据"]))):
        return None
    proof, owners, atoms = [], set(), set()
    for block in evidence:
        if (not _current(block) or not _text(block.get("编号")) or block["编号"] in atoms
                or not (type(block.get("版本")) is int and block["版本"] > 0 or _text(block.get("版本")))
                or not _current(block.get("来源")) or not isinstance(block.get("原话依据"), list)
                or not block["原话依据"]):
            return None
        source = block["来源"]
        refs = [_ref(r) for r in block["原话依据"]]
        if any(not r or source.get("材料编号") != r["材料编号"]
               or type(source.get("版本")) != type(r["版本"]) or source["版本"] != r["版本"]
               for r in refs):
            return None
        # Every cited atom must still exist as a single source-aligned part.
        signature = _digest(refs)
        match = sorted(k for k in used if signature in pointers[k])
        if not match:
            return None
        owners.update(match)
        atoms.add(block["编号"])
        proof.append(dict(atom=block["编号"], ids=match, refs=refs))
    if owners == set(used) and atoms == set(c["依据"]):
        return dict(id=item["id"], ids=sorted(owners), evidence=proof)


def _key(s):
    return unicodedata.normalize("NFKC", s).casefold()


def _definitions(items, table, kind):
    for ident, record in table.items():
        if ident not in items or items[ident][0] != kind:
            continue
        _, c, proof = items[ident]
        if _text(c.get("名称")) and c["名称"] == record.get("名称"):
            yield record, c, proof


def _nodes(items, classes):
    # Names here are the canonical names already resolved by Taxonomy, never aliases.
    names = Counter(norm(r["名称"]) for r in classes.values() if _text(r.get("名称")))
    nodes = {}
    for r, c, proof in _definitions(items, classes, "概念"):
        parent = r.get("上位", "")
        if (names[norm(c["名称"])] != 1 or not _text(c.get("含义")) or c["含义"] != r.get("含义")
                or c.get("类型", "类别") != "类别" or not isinstance(parent, str)
                or parent and parent not in classes
                or c.get("上位") != (classes[parent].get("名称") if parent else "")):
            continue
        nodes[r["编号"]] = dict(**proof, label=c["名称"], description=c["含义"], parent=parent,
                              aliases=[], scoped_aliases=[], alias_sources=[])
    schema = dict(concepts={k: dict(parent=n["parent"], active=True) for k, n in nodes.items()})
    for k in list(nodes):
        try:
            nodes[k]["lineage"] = sorted(Vocabulary.lineage(schema, k))
        except ValueError:  # Absent parent, expired supporting row, or cycle.
            del nodes[k]
    return nodes


def _aliases(items, nodes, classes, labels):
    choices = defaultdict(list)
    reserved = {norm(x) for x in labels}
    for kind, c, proof in items.values():
        if kind != "别名" or not all(_text(c.get(key)) for key in ("原词", "对应", "范围")):
            continue
        node = labels.get(c["对应"])
        term, scope = c["原词"], c["范围"]
        if node is None or norm(term) in reserved:
            continue
        row = classes[node]
        record = dict(**proof, term=term, scope=scope)
        if norm(scope) in _GLOBAL and isinstance(row.get("别名"), list) and term in row["别名"]:
            choices[norm(term)].append((node, record))
        elif (isinstance(row.get("限定别名"), list)
              and dict(原词=term, 范围=scope) in row["限定别名"]):
            nodes[node]["scoped_aliases"].append(record)
    scoped = {norm(a["term"]) for n in nodes.values() for a in n["scoped_aliases"]}
    for name, pairs in choices.items():
        if name in scoped or len(pairs) != 1:
            continue
        key, alias = pairs[0]
        nodes[key]["aliases"].append(alias["term"])
        nodes[key]["alias_sources"].append(alias)


def _relations(items, nodes, relations):
    names = Counter(norm(r["名称"]) for r in relations.values() if _text(r.get("名称")))
    for r, c, proof in _definitions(items, relations, "关系"):
        src, dst = r.get("起点"), r.get("终点")
        if (names[norm(c["名称"])] == 1 and _text(src) and _text(dst) and src in nodes and dst in nodes
                and nodes[src]["label"] == c.get("起点") and nodes[dst]["label"] == c.get("终点")):
            yield dict(**proof, label=c["名称"], source=src, target=dst,
                       description=c.get("含义") if _text(c.get("含义")) else "")


def _edge_types_for_endpoints(source, target, nodes, signatures):
    """Adapted from Graphiti 0.32.1, edge_operations.py, Apache-2.0.

    Use the reviewed lineage as endpoint labels. No generic Entity wildcard,
    no model classes, no implicit match when the type signature is unknown.
    """
    matching = set()
    for source_label in nodes[source]["lineage"]:
        for target_label in nodes[target]["lineage"]:
            matching.update(signatures.get((source_label, target_label), ()))
    return matching


def _mentions(nodes, statements, bind):
    """Exact unambiguous terms provide navigation only. No new edge follows."""
    terms = defaultdict(set)
    for key, n in nodes.items():
        for word in [n["label"], *n["aliases"]]:
            text = _key(word)
            if len(text) >= 2:
                terms[text].add(key)
    single = {s: next(iter(keys)) for s, keys in terms.items() if len(keys) == 1}
    if not single:
        return
    def token(s):
        left = r"(?<![a-z0-9_])" if re.match("[a-z0-9_]", s) else ""
        right = r"(?![a-z0-9_])" if re.match("[a-z0-9_]", s[-1]) else ""
        return left + re.escape(s) + right
    matcher = re.compile("|".join(map(token, sorted(single, key=lambda s: (-len(s), s)))))
    for i, r in statements.items():
        for p in _parts(r):
            for m in matcher.finditer(_key(p["claim"])):
                bind([i], single[m.group()], "mention")


def build_graph(rows, taxonomy):
    """Return a revocable JSON projection. No database, model call or global cache."""
    rows = _unique(rows, "id")
    statements = {r["id"]: r for r in _statements(rows)}
    pointers = {k: {_digest(p["refs"]) for p in _parts(r)} for k, r in statements.items()}
    items = {}
    approved = _unique(taxonomy.get("active", []), "id")
    for ident, item in approved.items():
        proof = _proof(item, pointers)
        if proof:
            items[ident] = item.get("kind"), item["candidate"], proof
    classes = _unique(taxonomy.get("classes", []), "编号")
    if any("hierarchy" in item for item in approved.values()):
        from team_memory.memory_hierarchy import graph_projection
        graph_projection(approved, items, classes, statements)
    nodes = _nodes(items, classes)
    labels = {r["label"]: key for key, r in nodes.items()}
    _aliases(items, nodes, classes, labels)
    relations = {r["label"]: r for r in _relations(items, nodes, _unique(taxonomy.get("relations", []), "编号"))}
    signatures = defaultdict(set)
    for rel in relations.values():
        signatures[rel["source"], rel["target"]].add(rel["label"])

    bindings = {k: set() for k in statements}
    reasons = defaultdict(list)

    def bind(ids, node, kind):
        for i in ids:
            if kind == "mention" and node in bindings[i]:
                continue
            bindings[i].add(node)
            reasons[i].append(dict(node=node, kind=kind, ids=list(ids)))

    for ident, node in nodes.items():
        bind(node["ids"], ident, "concept")
        for a in node["alias_sources"] + node["scoped_aliases"]:
            bind(a["ids"], ident, "alias")

    edges = {}
    for kind, c, proof in items.values():
        if kind != "说法" or not all(_text(c.get(k)) for k in ("主语", "关系", "宾语")):
            continue
        src, dst, predicate = labels.get(c["主语"]), labels.get(c["宾语"]), c["关系"]
        limits, polarity = c.get("限定"), c.get("极性")
        if (src is None or dst is None or polarity not in ("肯定", "否定") or not isinstance(limits, str)
                or predicate not in _edge_types_for_endpoints(src, dst, nodes, signatures)):
            continue
        pair = grounded_pair(c, (r["摘句"] for b in proof["evidence"] for r in b["refs"]))
        # A missing instance cannot be repaired by treating the assertion as
        # a relation between *all* members of the two classes.
        if not pair and re.search(r"(?:主语|宾语)实例\s*[:：]", limits):
            continue
        guards = sorted({limit["claim"] for i in proof["ids"] for limit in statements[i]["limits"]})
        # Do not merge the reverse, a negation, a different qualification, or a
        # different rule. Preserve each reviewed assertion and its sources.
        rid = relations[predicate]["id"]
        edge_id = "E" + _digest([src, rid, dst, polarity, limits, guards])[:32]
        edge = edges.setdefault(edge_id, dict(id=edge_id, source=src, target=dst, relation=predicate,
            relation_id=rid, limits="；".join(dict.fromkeys(x for x in [limits, *guards] if x)),
            polarity=polarity, ids=[], assertions=[]))
        edge["assertions"].append(dict(**proof, qualifier=limits, conditions=guards))
        edge["ids"] = sorted(set(edge["ids"]).union(proof["ids"]))
        if pair:
            edge["instances"] = dict(source=pair[0], target=pair[1])
        for node in (src, dst):
            bind(proof["ids"], node, "assertion")
    _mentions(nodes, statements, bind)
    instance_index = defaultdict(list)
    for offset, edge in enumerate(edges.values()):
        for name in edge.get("instances", {}).values():
            instance_index[name_key(name)].append(offset)
    return dict(nodes=list(nodes.values()), relations=list(relations.values()), edges=list(edges.values()),
                instance_index=dict(instance_index),
                bindings={k: sorted(v) for k, v in bindings.items()}, binding_details=dict(reasons),
                versions={k: r["version"] for k, r in statements.items()},
                fingerprints={k: row_fingerprint(rows[k]) for k in statements},
                statements=statements)
