"""Plan review tasks over a single authorized snapshot. No model output is executable.

The caller supplies current visible rows and already authorized history IDs, and
rechecks permissions and versions around each call. A budget counts work batches,
not model requests inside a batch. Scheduling never means review has succeeded.
"""
from collections import Counter
import json

from team_memory.memory_graph import readable_statements, row_fingerprint


PROMPT = """你是团队记忆梦境的 Lead，只做调度。每个批号 n 对应本机已授权的一项任务。
review 核查原子判断、知识关联和复合记忆，ontology 对照全局本体，history 核对历史回答。
根据疑点 flagged、指定变化 changed、版本大于一 revised、引用相关依据 related、限制和解释 notes、关系 edges、数值 numbers 等统计决定优先级。
先关注有疑点和可能波及其他判断的批次。预算 budget 是最多安排的批次数。required=true 的批次不可省略。
full=true 必须安排所有批次。日常模式可选安排有价值的其他批次。至少安排一批。
只返回 JSON 对象 {"order":[整数批号,...]}。批号不得重复。禁止编写脚本、作内容判断或发布修改。"""


def _ids(values, *, unique=False):
    if isinstance(values, (str, bytes)):
        raise ValueError("请提供编号列表。")
    result = list(values)
    if (any(not isinstance(k, str) or not k.strip() for k in result)
            or unique and len(result) != len(set(result))):
        raise ValueError("对象编号不能为空或重复。")
    return result


def _links(history_links, allowed):
    result = {}
    for key, values in (history_links or {}).items():
        linked = set(_ids(values))
        if not linked <= allowed:
            raise PermissionError("历史回答引用的判断不在当前范围。")
        result[key] = linked
    return result


def _scope(rows, graph):
    statements = readable_statements(rows)
    visible = {r["id"] for r in statements}
    if (len(rows) != len(visible)
            or graph["statements"] != {r["id"]: r for r in statements}
            or graph["fingerprints"] != {r["id"]: row_fingerprint(r) for r in rows}
            or graph["versions"] != {r["id"]: r["version"] for r in statements}):
        raise PermissionError("授权判断与图快照不一致，请重新读取。")
    for section in ("nodes", "relations", "edges"):
        for entry in graph[section]:
            if not set(entry["ids"]) <= visible or any(
                    not set(a["ids"]) <= visible for a in entry.get("assertions", [])):
                raise PermissionError("图中存在超出授权范围的依据。")
    return visible


def _related(graph, flagged):
    """Actual joint support and identical excerpts, never every member of a type."""
    if not flagged:
        return set(), False
    statements = graph["statements"]
    if not flagged <= statements.keys():
        raise PermissionError("疑点不在本次可核对的判断中。")

    def spans(row):
        for part in (row, *row["limits"], *row["explanations"]):
            for ref in part["refs"]:
                yield tuple(ref.get(k) for k in ("材料编号", "版本", "位置", "消息号", "起", "止", "摘句"))

    source = {s for k in flagged for s in spans(statements[k])}
    related = {k for k, r in statements.items() if not source.isdisjoint(spans(r))}
    for edge in graph["edges"]:
        # Different proofs grouped under one edge can be fully independent.
        for proof in edge["assertions"]:
            if not flagged.isdisjoint(proof["ids"]):
                related.update(proof["ids"])
    definition = any(not flagged.isdisjoint(x["ids"])
                     for group in ("nodes", "relations") for x in graph[group])
    return related - flagged, definition


def prioritize(tasks, graph, flagged, *, history_links=None):
    """Stable reorder of the remaining host tasks, without adding work or access."""
    flagged = set(_ids(flagged))
    related, definition = _related(graph, flagged)
    links = _links(history_links, graph["statements"].keys())

    def rank(task):
        ids = task["ids"]
        if task["kind"] == "review":
            if not flagged.isdisjoint(ids):
                return 0
            if not related.isdisjoint(ids):
                return 1
        elif task["kind"] == "history":
            if any(not flagged.isdisjoint(links.get(k, ())) for k in ids):
                return 1
        elif task["kind"] == "ontology" and definition:
            return 1
        return 2

    return sorted(tasks, key=rank)


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复字段。")
    return result


def _order(raw, total, required, budget):
    reply = json.loads(raw, object_pairs_hook=_object) if isinstance(raw, str) else raw
    if not isinstance(reply, dict) or set(reply) != {"order"}:
        raise ValueError("无效的计划。")
    order = reply["order"]
    if (not isinstance(order, list) or not 1 <= len(order) <= budget
            or any(type(n) is not int or not 1 <= n <= total for n in order)
            or len(set(order)) != len(order) or not required.issubset(order)):
        raise ValueError("计划超出范围、重复或漏了必查项。")
    return order


def plan(rows, graph, history_ids=(), *, model=None, full=False, changed=(), flagged=(),
         budget=None, batch_size=20, history_batch_size=2, history_links=None):
    """Select and order bounded, typed tasks. Only anonymous statistics leave the host."""
    if (type(full) is not bool or type(batch_size) is not int or not 1 <= batch_size <= 20
            or type(history_batch_size) is not int or history_batch_size < 1
            or budget is not None and (type(budget) is not int or budget < 1)):
        raise ValueError("请检查复盘模式、批次大小和预算。")
    rows = list(rows)
    visible = _scope(rows, graph)
    history = _ids(history_ids, unique=True)
    changed, flagged = set(_ids(changed)), set(_ids(flagged))
    must = changed | flagged
    links = _links(history_links, visible)
    if not must <= visible or not links.keys() <= set(history):
        raise PermissionError("复盘范围超出当前授权。")
    related, definition = _related(graph, must)
    counts = Counter(k for edge in graph["edges"] for k in edge["ids"])
    notes = {r["id"]: len(r["limits"]) + len(r["explanations"]) for r in graph["statements"].values()}
    numbers = {r["id"] for r in rows if any(c.isdigit() for c in r["claim"])}
    tasks, summaries = [], []

    def add(kind, ids, required=False, **stats):
        tasks.append(dict(kind=kind, ids=ids))
        summaries.append(dict(n=len(tasks), kind=kind, count=len(ids), required=full or required, **stats))

    def priority(k):
        if k in must:
            return 0 if k in flagged else 1
        return 2 if k in related else 3

    ids = sorted((r["id"] for r in rows), key=priority)
    for start in range(0, len(ids), batch_size):
        group = ids[start:start + batch_size]
        add("review", group, not must.isdisjoint(group),
            flagged=len(flagged.intersection(group)), changed=len(changed.intersection(group)),
            revised=sum(graph["versions"][k] > 1 for k in group),
            related=len(related.intersection(group)), notes=sum(notes[k] for k in group),
            edges=sum(counts[k] for k in group), numbers=len(numbers.intersection(group)))
    if graph["nodes"]:
        add("ontology", [], classes=len(graph["nodes"]), relations=len(graph["relations"]),
            edges=len(graph["edges"]), related=int(definition))
    impacted = {key for key, cited in links.items() if not must.isdisjoint(cited)}
    history.sort(key=lambda k: k not in impacted)
    for start in range(0, len(history), history_batch_size):
        group = history[start:start + history_batch_size]
        add("history", group, related=len(impacted.intersection(group)))

    budget = min(len(tasks), budget if budget is not None else (len(tasks) if full else 3))
    required = {s["n"] for s in summaries if s["required"]}
    if len(required) > budget:
        raise ValueError(f"至少需要 {len(required)} 批才能覆盖必查内容，请调整预算。")
    default = sorted(summaries, key=lambda s: (not s["required"], -s.get("flagged", 0),
                                              -s.get("changed", 0), -s.get("related", 0),
                                              -s.get("revised", 0), -s.get("notes", 0),
                                              -s.get("numbers", 0)))
    order = [s["n"] for s in default[:budget]]
    status = "off" if tasks else "empty"
    reasons = []
    if model is not None and tasks:
        raw = model(PROMPT, dict(stage="plan", full=full, budget=budget, batches=summaries))
        if _scope(rows, graph) != visible:
            raise PermissionError("规划期间授权已改变。")
        try:
            order = _order(raw, len(tasks), required, budget)
            status = "applied"
        except (ValueError, RecursionError):
            status = "rejected"
            reasons.append("模型计划越界、漏项或格式无效，已改用本机排程。")
    selected = [tasks[n-1] for n in order]
    coverage, skipped = {}, {}
    for kind, total in (("review", len(ids)), ("ontology", int(bool(graph["nodes"]))),
                        ("history", len(history))):
        count = sum(1 if kind == "ontology" else len(t["ids"]) for t in selected if t["kind"] == kind)
        coverage[kind] = dict(total=total, scheduled=count, remaining=total-count)
        if not total:
            skipped[kind] = {"review": "无可复核判断", "ontology": "无可复核本体",
                             "history": "无已授权历史回答"}[kind]
        elif not count:
            skipped[kind] = "本轮未安排"
    return dict(tasks=selected, coverage=coverage, skipped=skipped, full=full, budget=budget,
                order=order, model_status=status, reasons=reasons)
