"""Run a bounded dream over a single authorized snapshot.

The reviewer's findings never grant write access to judgments. Only verified
hierarchy nominations enter the existing pending queue, after the last guard.
"""
from collections import Counter, defaultdict

from team_memory import dream_planner, memory_reviewer
from team_memory.dream_history import inspect_answer
from team_memory.hierarchy_workflow import analyze, current_scope
from team_memory.memory_graph import build_graph
from team_memory.review_impact import ImpactIndex


def projection_audit(rows, graph, catalog, ids):
    """Account for assertions the graph could not represent.

    Never guess a missing endpoint, and never require instance names of a
    general rule. A second, working assertion can cover the same source.
    """
    seen = {p["id"] for edge in graph["edges"] for p in edge["assertions"]}
    linked = {k for edge in graph["edges"] if edge.get("instances") for k in edge["ids"]}
    chosen = set(ids)
    projected = {k for edge in graph["edges"] for k in edge["ids"]}
    dropped = defaultdict(list)
    for item in catalog.get("active", []):
        if item["kind"] != "说法" or item["id"] in seen:
            continue
        for key in chosen.intersection(item["used_ids"]):
            dropped[key].append(item["id"])
    missing = []
    for row in rows:
        key = row["id"]
        if key in dropped and key not in linked:
            missing.append(dict(target=key, assertions=dropped[key], refs=row["refs"],
                                reason="有已审说法未进入关系图，请核对原文中的两端、方向与限定。",
                                assignee="Organizer"))
    return dict(selected=len(chosen), with_instances=len(chosen & linked),
                without_edges=sorted(chosen - projected), missing=missing)


def _history_links(rows, history):
    def key(r):
        return tuple(r[k] for k in ("材料编号", "版本", "位置", "摘句"))
    by_ref = defaultdict(set)
    for row in rows:
        for item in (row, *row["limits"], *row["explanations"]):
            for r in item["refs"]:
                by_ref[key(r)].add(row["id"])
    return {sid: sorted({ident for refs in turn["dream_input"]["bindings"]
                         for r in refs for ident in by_ref[key(r)]})
            for sid, turn in history.items()}


def inspect(rows, graph, catalog, history, call, *, full, guard, flagged=()):
    """The Lead may reorder work but cannot add data, approve or create tools."""
    turns = {item["session"]["id"]: item for item in history}
    if len(turns) != len(history):
        raise ValueError("历史回答编号重复。")
    links = _history_links(rows, turns)
    requests = Counter()

    def port(stage):
        def invoke(system, payload):
            guard()
            result = call(stage, system, payload)
            guard()
            requests[stage] += 1
            return result
        return invoke

    plan = dream_planner.plan(rows, graph, list(turns), full=full, model=port("plan"),
                              flagged=flagged, history_links=links)
    remaining = list(plan["tasks"])
    executed, checks, issues, impacts, answers = [], [], [], [], []
    hierarchy = None
    index = None
    while remaining:
        task = remaining.pop(0)
        kind, ids = task["kind"], task["ids"]
        affected = set()
        if kind == "review":
            batch = memory_reviewer.review(rows, graph, ids, model=port("review"))
            if batch["model_status"] != "applied" or set(batch["selected"]) != set(ids):
                raise ValueError("本批复核没有完整覆盖已排判断。")
            checks.extend(batch["checks"])
            for problem in batch["suggestions"]:
                target = problem["target"]
                if index is None:
                    index = ImpactIndex(rows, graph, history=history)
                field = problem.get("part")
                part = "claim" if field == "claim" else None
                if field in ("limits", "explanations"):
                    part = f"{field[:-1]}:{problem['index'] + 1}"
                impact = index.trace(target, problem["layer"], issue=problem,
                                     edge_id=problem.get("edge_id") or None, part=part)
                impacts.append(impact)
                issues.append(problem)
                affected.update([target, *problem.get("scope", [])])
        elif kind == "history":
            for sid in ids:
                report = inspect_answer(turns[sid], model=port("history"))
                if report["model_status"] != "applied":
                    raise ValueError("历史回答的独立核验未完成。")
                answers.append(dict(session=sid, report=report))
                # A suspect answer does not make the underlying evidence wrong.
                if report["suggestions"]:
                    affected.update(links[sid])
        elif kind == "ontology" and hierarchy is None:
            a, b = analyze(graph, catalog, lambda stage, s, d: port(stage)(s, d), guard=lambda: None)
            hierarchy = dict(induction=a, dream=b,
                             labels={c["编号"]: c["名称"] for c in catalog["classes"]})
        else:
            raise ValueError("复盘计划有重复或未知任务。")
        executed.append(task)
        if affected and remaining:
            remaining = dream_planner.prioritize(remaining, graph, sorted(affected), history_links=links)

    if full:
        covered = [k for t in executed if t["kind"] == "review" for k in t["ids"]]
        if (Counter(covered) != Counter(r["id"] for r in rows)
                or Counter(a["session"] for a in answers) != Counter(turns.keys())
                or (graph["nodes"] and hierarchy is None)):
            raise ValueError("完整复盘有遗漏。请检查计划和当前授权。")
    projection = projection_audit(rows, graph, catalog,
                                  [k for t in executed if t["kind"] == "review" for k in t["ids"]])
    guard()
    return dict(plan=plan, executed=executed, checks=checks, suggestions=issues,
                impacts=impacts, answers=answers, hierarchy=hierarchy,
                projection=projection, calls=dict(requests), changed=False)


def run(hub, store, cycle, docs, taxonomy, rec, *, full):
    grant = hub._connection()
    journal = hub.maintenance.journal
    if grant is None:
        raise PermissionError()
    scope, rows = current_scope(store, cycle, docs, journal)
    catalog = taxonomy.state(scope, docs)
    graph = build_graph(rows, catalog)
    history = cycle._answers(rows, full=full, shown_only=True)
    votes = cycle.votes(rows)
    flagged = [r["id"] for r in rows if any(votes.get(r["id"], {}).get(k)
               for k in ("incorrect", "scope", "missing"))]

    def guard():
        if hub._connection() is not grant or hub._sources("team") != docs:
            raise PermissionError("授权或材料发生变化，复盘已中止。")
        view, current = current_scope(store, cycle, docs, journal)
        active = taxonomy.state(view, docs)
        if current != rows or any(active[k] != catalog[k] for k in ("classes", "relations", "active")):
            raise PermissionError("判断或本体发生变化，请重新复盘。")

    def call(stage, system, payload):
        role = {"plan": "Lead", "induction": "Organizer"}.get(stage, "Reviewer")
        return rec.call("memory.review." + stage, dict(role=role, instructions=system, context=payload),
                        lambda: hub._send(rec, system, payload))

    result = inspect(rows, graph, catalog, history, call, full=full, guard=guard, flagged=flagged)
    with hub.writer:
        guard()
        if history != cycle._answers(rows, full=full, shown_only=True):
            raise PermissionError("历史回答已变化，请重新复盘。")
        section = result["hierarchy"]
        result["queued"] = 0
        if section and section["dream"]["proposals"]:
            result["queued"] = taxonomy.stage_hierarchy(
                scope, docs, section["induction"], section["dream"])
        rec.event("local.review", calls=result["calls"], issues=len(result["suggestions"]),
                  history=len(result["answers"]), queued=result["queued"])
    return result
