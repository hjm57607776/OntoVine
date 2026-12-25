"""Cross-batch taxonomy review on one authorized, versioned working set."""
from team_memory.memory_cycle import ActiveDefinitions
from team_memory.memory_graph import build_graph
from team_memory.memory_maintenance import stale_records


def current_scope(store, cycle, docs, journal):
    rows = cycle.filtered(store.visible(docs))
    blocked = {x["id"] for x in stale_records(rows, journal) if x["blocked"]}
    rows = [r for r in rows if r["id"] not in blocked]
    return ActiveDefinitions(store, {r["id"] for r in rows}), rows


def analyze(graph, catalog, request, *, guard):
    """Use fresh requests for discovery and review, without a shared chat context.

    The model port has no write tools. Only the caller can submit reviewed pairs.
    """
    from team_memory.memory_induction import induce
    from team_memory.ontology_dream import review

    def port(stage):
        def invoke(system, payload):
            guard()
            result = request(stage, system, payload)
            guard()
            return result
        return invoke

    guard()
    induction = induce(graph, catalog, port("induction"), guard=guard)
    guard()
    dream = review(graph, catalog, induction, port("dream"), guard=guard)
    guard()
    return induction, dream


def run(hub, store, cycle, docs, taxonomy, rec):
    grant = hub._connection()
    if grant is None:
        raise PermissionError()

    def view():
        if grant is not hub._connection() or docs != hub._sources("team"):
            raise PermissionError("连接或可用材料已改变，请重新发起复盘。")
        scope, rows = current_scope(store, cycle, docs, hub.maintenance.journal)
        return scope, rows, taxonomy.state(scope, docs)

    _, original, catalog = view()
    graph = build_graph(original, catalog)
    labels = {c["编号"]: c["名称"] for c in catalog["classes"]}

    def guard():
        _, rows, definitions = view()
        if rows != original or any(definitions[k] != catalog[k] for k in ("classes", "relations", "active")):
            raise PermissionError("依据或分类已更改，请重新发起复盘。")

    def request(stage, system, payload):
        role = {"induction": "Organizer", "dream": "Reviewer"}[stage]
        return rec.call("memory.hierarchy." + stage, dict(role=role, instructions=system, context=payload),
                        lambda: hub._send(rec, system, payload))

    induction, dream = analyze(graph, catalog, request, guard=guard)
    # Never hold the writer lock during an external model call. Withdrawal
    # remains possible even when the model is slow.
    with hub.writer:
        guard()
        scope, _, _ = view()
        count = taxonomy.stage_hierarchy(scope, docs, induction, dream) if dream["proposals"] else 0
        guard()
        rec.event("local.hierarchy", count=count, snapshot=induction["snapshot"])
    return dict(count=count, labels=labels, induction=induction, dream=dream)
