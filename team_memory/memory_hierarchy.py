"""独立的跨批上位关系审议。只保存依据编号和指纹。

调用端提供同一空间、同一权限下的当前原件和获准判断；调用者负责成员权限和
空间写锁。归纳、复盘均只提出建议。核准后的层级叠加到当前可见的 05 定义上，
不覆盖原提案。撤回、失效或冲突时，原类别、原关系仍可独立使用。
"""
from copy import deepcopy
import json
from uuid import uuid4

from formation.organizer_ontology import _catalog
from team_memory.memory_graph import _digest, build_graph, readable_statements


_STALE = "本体或原件已变化，请重新核对当前资料。"


def current_rows(store, docs):
    from team_memory.memory_cycle import ActiveDefinitions
    if isinstance(store, ActiveDefinitions):
        return [row for row in store.store.visible(docs) if row["id"] in store.allowed]
    return store.visible(docs)


def _fingerprint(item):
    # A refreshed class may still use the old id. Pin the actual current proof.
    return _digest([item["kind"], item["candidate"], item["evidence"], item["used_ids"],
                    item.get("refreshed_from")])


def _identity(record):
    return "H" + _digest({k: v for k, v in record.items() if k != "id"})[:32]


def _valid(record, items, statements):
    return (record.get("id") == _identity(record)
            and isinstance(record.get("sources"), dict) and record["sources"]
            and isinstance(record.get("statements"), dict) and record["statements"]
            and {record["child"], record["parent"]} <= record["sources"].keys()
            and all(k in items and _fingerprint(items[k]) == value
                    for k, value in record["sources"].items())
            and all(k in statements and _digest(statements[k]) == value
                    for k, value in record["statements"].items()))


def _population(record, items, statements):
    """Bind the pending recommendation to all claims for its two classes.

    A new counterexample needs its own review even if the previously cited
    positive witnesses remain available. Approval changes that policy: from
    then on only the reviewed dependencies, constraints and retirement apply.
    """
    labels = {items[k]["candidate"]["名称"] for k in (record["child"], record["parent"])}
    versions = {}
    for ident, item in items.items():
        claim = item["candidate"]
        if item["kind"] != "说法" or not labels.intersection((claim["主语"], claim["宾语"])):
            continue
        versions[ident] = [_fingerprint(item),
                           [_digest(statements.get(k)) for k in item["used_ids"]]]
    return _digest(versions)


def _records(db, *, approved=False):
    states = "('accepted')" if approved else "('pending','accepted')"
    for ident, status, data in db.execute(
            "SELECT id,status,manifest FROM hierarchies WHERE status IN " + states + " ORDER BY rowid"):
        obj = json.loads(data)
        if ident == obj.get("id") == _identity(obj):
            yield status, obj


def _trial(classes, relations, child, parent):
    table = {c["编号"]: c for c in classes}
    if child == parent or child not in table or parent not in table:
        raise ValueError("需核对两个不同的在用类别。")
    if table[child]["上位"]:
        raise ValueError("该类已有直接上位，不能自动替换。")
    updated = [dict(c, 上位=parent) if c["编号"] == child else c for c in classes]
    # Includes descendants. Adding this parent must not break existing fields.
    _catalog(updated, relations)
    return updated


def project(db, classes, relations, active, rows):
    """Apply approved changes to the per-request projection, never the raw store."""
    visible = {v["id"]: v for v in readable_statements(rows)}
    by_id = {t["id"]: t for t in active}
    applied = {}
    for _, record in _records(db, approved=True):
        child, parent = record["child"], record["parent"]
        if child not in by_id or by_id[child].get("hierarchy") or not _valid(record, by_id, visible):
            continue
        try:
            updated = _trial(classes, relations, child, parent)
        except (ValueError, RecursionError):
            continue
        classes[:] = updated
        by_id[child]["hierarchy"] = record
        applied[child] = record["id"]
    return applied


def graph_projection(approved, items, classes, statements):
    """A caller may project fewer rows than when Taxonomy.state was requested.

    Require the original approved sources again. If a witness is unavailable,
    fall back to the unmodified root class instead of leaking the parent.
    """
    eligible = {k: approved[k] for k in items}
    for child, item in eligible.items():
        if "hierarchy" not in item or child not in classes or item["kind"] != "概念":
            continue
        record = item["hierarchy"]
        kind, definition, proof = items[child]
        parent = classes[child].get("上位")
        if definition.get("上位") != "":
            continue
        if (not isinstance(record, dict) or record.get("child") != child or parent not in classes
                or parent != record.get("parent") or not _valid(record, eligible, statements)):
            classes[child] = dict(classes[child], 上位="")
            continue
        info = {k: deepcopy(record[k]) for k in ("id", "assertion_ids", "used_ids", "edges")}
        items[child] = (kind, dict(definition, 上位=classes[parent]["名称"]), dict(proof, hierarchy=info))


def _snapshot(db, store, docs):
    from team_memory.memory_taxonomy import _proposals, _state
    rows = current_rows(store, docs)
    proposals = _proposals(store, docs)
    catalog = _state(db, proposals, rows=rows)
    return rows, catalog, (proposals[1:], _digest(rows))


def _guard(store, docs, stamp):
    from team_memory.memory_taxonomy import _proposals
    if stamp != (_proposals(store, docs)[1:], _digest(current_rows(store, docs))):
        raise PermissionError(_STALE)


def _manifest(proposal, verdict, graph, catalog):
    child, parent = proposal["child"], proposal["parent"]
    if (proposal["decision"] != "subclass" or verdict["decision"] != "propose"
            or verdict["origin"] != "new" or (child, parent) != (verdict["child"], verdict["parent"])
            or not proposal["edges"] or not verdict["edges"]):
        raise ValueError("归纳与复盘未对同一方向达成一致。")
    _trial(catalog["classes"], catalog["relations"], child, parent)
    edges = {e["id"]: e for e in graph["edges"]}
    ids = sorted(set(proposal["edges"] + verdict["edges"]))
    if not set(ids) <= edges.keys():
        raise ValueError("层级依据不存在。")
    chosen = [edges[k] for k in ids]
    nodes = {k for e in chosen for k in (e["source"], e["target"])}
    if not {child, parent} <= nodes:
        raise ValueError("缺少能追溯至两个类别的依据。")
    assertions = sorted({p["id"] for e in chosen for p in e["assertions"]})
    used = sorted({k for e in chosen for k in e["ids"]})
    lineage = {k for n in graph["nodes"] if n["id"] in nodes for k in n["lineage"]}
    sources = set(assertions) | {e["relation_id"] for e in chosen} | nodes | lineage
    active = {a["id"]: a for a in catalog["active"]}
    owners = {k for ident in sources for k in active[ident]["used_ids"]}
    if not assertions or not used or not owners <= graph["statements"].keys():
        raise ValueError("层级依据不完整。")
    # Refiling a rejected/retired suggestion must never revive the old approval
    # id, which may already be a dependency of a now-suspended assertion.
    record = dict(attempt=uuid4().hex, child=child, parent=parent,
                  assertion_ids=assertions, used_ids=used,
                  edges=ids, induction=sorted(proposal["edges"]), dream=sorted(verdict["edges"]),
                  sources={k: _fingerprint(active[k]) for k in sorted(sources)},
                  statements={k: _digest(graph["statements"][k]) for k in sorted(owners)})
    record["population"] = _population(record, active, graph["statements"])
    record["id"] = _identity(record)
    return record


def stage(db, store, docs, induction, dream):
    """Local host only; input is the two full, independently validated reports."""
    from team_memory import memory_induction, ontology_dream
    db.execute("BEGIN IMMEDIATE")
    rows, catalog, stamp = _snapshot(db, store, docs)
    graph = build_graph(rows, catalog)
    signature = memory_induction.snapshot(graph, catalog)
    if (not isinstance(induction, dict) or not isinstance(dream, dict)
            or induction.get("snapshot") != signature or dream.get("snapshot") != signature):
        raise PermissionError(_STALE)
    memory_induction.validate(graph, catalog, induction)
    ontology_dream.validate(graph, catalog, induction, dream)
    if induction["state"] != "ready" or dream["state"] != "ready":
        return 0
    proposals = {p["id"]: p for p in induction["proposals"]}
    waiting = {(p["child"], p["parent"]) for p in _queue(db, rows, catalog)["pending"]}
    added = 0
    for verdict in dream["proposals"]:
        proposal = proposals.get(verdict["id"])
        if not proposal:
            raise ValueError("复盘未找到原归纳提议。")
        record = _manifest(proposal, verdict, graph, catalog)
        pair = record["child"], record["parent"]
        if pair in waiting:
            continue
        waiting.add(pair)
        added += db.execute("INSERT OR IGNORE INTO hierarchies(id,status,manifest) VALUES(?,'pending',?)",
                            (record["id"], json.dumps(record, sort_keys=True))).rowcount
    _guard(store, docs, stamp)
    return added


def _queue(db, rows, catalog):
    queue = dict(active=[], pending=[], paused=[])
    active = {t["id"]: t for t in catalog["active"]}
    statements = {v["id"]: v for v in readable_statements(rows)}
    for status, record in _records(db):
        if not _valid(record, active, statements):
            continue  # Do not disclose even the pair if its evidence is no longer visible.
        if status == "pending" and record["population"] != _population(record, active, statements):
            continue
        child, parent = record["child"], record["parent"]
        labels = [active[k]["candidate"]["名称"] for k in (child, parent)]
        blockers = []
        if status == "accepted":
            state = "active" if active[child].get("hierarchy") == record else "paused"
            if state == "paused":
                blockers.append("现有层级或属性冲突，暂不使用。")
        else:
            state = "pending"
            try:
                _trial(catalog["classes"], catalog["relations"], child, parent)
            except (ValueError, RecursionError):
                blockers.append("请核对当前上位、循环或继承属性冲突。")
        row = {k: record[k] for k in ("id", "child", "parent", "edges", "assertion_ids", "used_ids")}
        row.update(child_label=labels[0], parent_label=labels[1], decision=status,
                   reason=f"归纳引用 {len(record['induction'])} 条关系。须核对所有子类实例是否符合父类定义。",
                   dream_reason=f"独立复查引用 {len(record['dream'])} 条关系，建议人工审核。",
                   evidence=[statements[k] for k in record["used_ids"]],
                   blockers=blockers, can_accept=state == "pending" and not blockers)
        queue[state].append(row)
    return queue


def review(db, store, docs):
    db.execute("BEGIN")
    rows, catalog, stamp = _snapshot(db, store, docs)
    queue = _queue(db, rows, catalog)
    _guard(store, docs, stamp)
    return queue


def decide(db, store, docs, ident, decision, *, checked=False):
    if not isinstance(ident, str) or decision not in ("accept", "reject", "retire"):
        raise ValueError("请选择已有的层级提案和有效操作。")
    db.execute("BEGIN IMMEDIATE")
    rows, catalog, stamp = _snapshot(db, store, docs)
    queue = _queue(db, rows, catalog)
    pool = queue["active"] + queue["paused"] if decision == "retire" else queue["pending"]
    selected = next((p for p in pool if p["id"] == ident), None)
    if selected is None:
        raise PermissionError(_STALE)
    if decision == "accept" and (checked is not True or not selected["can_accept"]):
        raise ValueError("请先逐项核对父子定义、适用范围与原始依据，处理冲突。")
    status = {"accept": "accepted", "reject": "rejected", "retire": "retired"}[decision]
    db.execute("UPDATE hierarchies SET status=?, changed=CURRENT_TIMESTAMP WHERE id=?", (status, ident))
    _guard(store, docs, stamp)
    return status
