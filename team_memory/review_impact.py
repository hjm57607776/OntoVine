"""Bound a dream finding to current evidence and route a proposed repair.

The host supplies one authorized snapshot (rows, build_graph, Cycle._answers).
This module has no store, model port or approval path. An assignment is not a
draft. A shared subject, question or class is not evidence of derivation.
"""
from collections import defaultdict
from copy import deepcopy
import json

from team_memory.dream_history import inspect_answer
from team_memory.memory_graph import readable_statements, row_fingerprint
from team_memory.memory_synthesis import _strict


_TASKS = {
    "atom": ("Analyzer", "回到原始摘句，重新提取有疑点的判断或附注。",
             ["逐项对读原话、数字、单位、否定和适用边界。", "检查依赖它的说法仍有无独立依据。"]),
    "link": ("Organizer", "核对两端原文，重拟关联方向或解除误挂，保留两端的独立判断。",
             ["分别核对两端身份、工况和版本。", "检查新归属与原结论，不能由相似性推出解释或限制。"]),
    "composite": ("Organizer", "按问题重新组织结论，逐条附上条件和出处。",
                  ["对照各分支是否被遗漏、错并或扩大。", "反查例外工况，核对改写后能否区分不同答案。"]),
    "ontology": ("Organizer", "对照类型定义、关系端点和反例，重新提出本体建议。",
                 ["检查受约束的关系与层级。", "重新核对方向、角色和反例，再交成员决定。"]),
    "history": ("Organizer", "标注需更正的历史解读，另拟有据的解释，保留原回答记录。",
                ["只对读实际引用的句子。", "历史回答不能成为修订原件的依据。"]),
}
_STALE = "判断、证据或复核范围已变化，请按当前权限重新复核。"


def _parts(row):
    yield "claim", row
    for name in ("limit", "explanation"):
        for i, part in enumerate(row[name + "s"], 1):
            yield f"{name}:{i}", part


def _citation(ref):
    # These are the four fields retained by dream_history.answer_transcript.
    return tuple(ref[k] for k in ("材料编号", "版本", "位置", "摘句"))


def _answer_lines(data, lookup):
    """Resolve only the final writer's actual citations, never its candidate pool."""
    use, result = data["threads"][0]["events"]
    if (data["session"]["status"] != "idle" or data["dream_input"]["kind"] != "answer"
            or use["name"] not in ("memory.interpret", "memory.interpret_retry")
            or result.get("is_error") or result["tool_use_id"] != use["id"]):
        raise ValueError()
    evidence = use["input"]["context"]["evidence"]
    bindings = data["dream_input"]["bindings"]
    if not evidence or len(evidence) != len(bindings):
        raise ValueError()
    owners = []
    for i, (label, refs) in enumerate(zip(evidence, bindings), 1):
        key = (label["kind"], label["claim"], tuple(map(_citation, refs)))
        found = lookup.get(key, ())
        if len(found) != 1 or label["n"] != i:
            raise ValueError()
        owners.append(found[0])
    checks = inspect_answer(data)["checks"]
    lines = json.loads(result["content"][0]["text"], object_pairs_hook=_strict)["sentences"]
    return {c["target"]: {owners[n-1] for n in line["refs"]} for c, line in zip(checks, lines)}


class ImpactIndex:
    """Index once per authorized review run. Discard when sources or access change."""

    def __init__(self, rows, graph, *, history=()):
        rows = list(rows)
        visible = {r["id"]: r for r in readable_statements(rows)}
        originals = {r["id"]: r for r in rows if isinstance(r, dict) and r.get("id") in visible}
        pins = {k: row_fingerprint(row) for k, row in originals.items()}
        if (graph.get("statements") != visible or graph.get("fingerprints") != pins
                or graph.get("versions") != {k: r["version"] for k, r in visible.items()}):
            raise PermissionError(_STALE)
        self.pins = pins
        self.rows = visible
        self.parts = {k: dict(_parts(r)) for k, r in visible.items()}
        self.questions = {k: r.get("question") for k, r in originals.items()}
        self.bindings = {k: set(graph["bindings"][k]) for k in visible}
        self.nodes = {n["id"]: n for n in deepcopy(graph["nodes"])}
        self.relations = deepcopy(graph["relations"])
        self.edges = {e["id"]: e for e in deepcopy(graph["edges"])}
        lookup = defaultdict(list)
        for owner, parts in self.parts.items():
            for key, item in parts.items():
                lookup[key.split(":")[0], item["claim"], tuple(map(_citation, item["refs"]))].append((owner, key))
        self.answers = {}
        self.unresolved = 0
        for data in history:
            try:
                self.answers.update(_answer_lines(data, lookup))
            except (ValueError, KeyError, IndexError, TypeError, AttributeError, PermissionError):
                # Do not disclose texts, identifiers or guesses about a withdrawn answer.
                self.unresolved += 1

    def trace(self, target, kind, *, edge_id=None, part=None, issue=None):
        if target not in self.rows or kind not in _TASKS:
            raise PermissionError(_STALE)
        row = self.rows[target]
        issue = {} if issue is None else issue
        scope = {target, *issue.get("scope", ())}
        if (issue.get("target", target) != target or issue.get("layer", kind) != kind
                or issue.get("version", row["version"]) != row["version"]
                or not scope <= self.rows.keys()):
            raise PermissionError(_STALE)
        parts = self.parts[target]
        if part is not None and part not in parts:
            raise PermissionError(_STALE)
        if edge_id is not None and (edge_id not in self.edges or target not in self.edges[edge_id]["ids"]):
            raise PermissionError(_STALE)
        chosen = set(parts) if part is None else {part}
        if kind == "link":
            chosen.discard("claim")
            if edge_id is not None and part is None:
                chosen.clear()
        if part is None and issue.get("refs"):
            cited = {_citation(r) for r in issue["refs"]}
            hits = {name for name in chosen if any(_citation(r) in cited for r in parts[name]["refs"])}
            if hits:
                chosen = hits
        notes = chosen - {"claim"}
        if kind == "atom" and "claim" in chosen:
            notes = set(parts) - {"claim"}

        def cites(proof):
            return any(target in item["ids"] and any(parts[k]["refs"] == item["refs"] for k in chosen)
                       for item in proof["evidence"])

        definitions = kind in ("atom", "ontology")
        classes = {k for k, n in self.nodes.items() if definitions and cites(n)}
        relations = {r["id"] for r in self.relations if definitions and cites(r)}
        hierarchies = {n["hierarchy"]["id"] for n in self.nodes.values()
                       if definitions and target in n.get("hierarchy", {}).get("used_ids", [])}
        affected, alternate, assertions, structural = set(), set(), set(), set()
        for key, edge in self.edges.items():
            if edge["relation_id"] in relations or any(
                    classes.intersection(self.nodes[edge[end]]["lineage"]) for end in ("source", "target")):
                structural.add(key)
            if target not in edge["ids"] or kind in ("history", "composite"):
                continue
            if edge_id is not None and key != edge_id:
                continue
            linked = set()
            for proof in edge["assertions"]:
                if target not in proof["ids"]:
                    continue
                guard = any(k.startswith("limit:") and parts[k]["claim"] in proof["conditions"] for k in notes)
                if cites(proof) or guard or key == edge_id:
                    linked.add(proof["id"])
            if linked:
                affected.add(key)
                assertions.update(linked)
                if any(p["id"] not in linked and target not in p["ids"] for p in edge["assertions"]):
                    alternate.add(key)

        # A co-citation can warrant checking the attachment. It cannot show
        # that the source text, a peer claim, or the entire answer is wrong.
        cited, nearby = set(), set()
        for answer, use in self.answers.items():
            bound = {key for owner, key in use if owner == target}
            if not bound:
                continue
            if (kind in ("history", "atom") and bound & chosen
                    or kind == "link" and "claim" in bound and bound & notes):
                cited.add(answer)
            else:
                nearby.add(answer)
        related = {k for k in self.rows if k in scope or self.bindings[k] & self.bindings[target]
                   or self.questions[target] and self.questions[k] == self.questions[target]} - {target}
        branches = scope if kind == "composite" else {target} if kind in ("atom", "link") else set()
        dependencies = dict(statements=[target] if kind == "atom" and "claim" in chosen else [],
                            attachments=sorted(notes) if kind in ("atom", "link") else [],
                            assertions=sorted(assertions), edges=sorted(affected), classes=sorted(classes),
                            relations=sorted(relations), hierarchies=sorted(hierarchies),
                            composites=sorted(branches), history=sorted(cited))
        related = dict(statements=sorted(related), history=sorted(nearby),
                       schema_edges=sorted(structural - affected), alternative_edges=sorted(alternate))
        assignee, action, checks = _TASKS[kind]
        # Added/expired answers alone never prove a repair to the source.
        basis = row_fingerprint([kind, target, part, self.edges.get(edge_id), {k: self.pins[k] for k in scope}])
        snapshot = row_fingerprint([basis, dependencies])
        task = dict(assignee=assignee, target=target, scope=sorted(scope), snapshot=snapshot,
                    action=action, checks=list(checks), reviewer="Reviewer", status="assigned", draft=None)
        return dict(target=target, kind=kind, version=row["version"], part=part, edge_id=edge_id,
                    snapshot=snapshot, basis=basis, dependencies=dependencies, related=related, task=task,
                    unresolved_history=self.unresolved, changed=False)


def trace(rows, graph, target, kind, *, history=(), edge_id=None, part=None, issue=None):
    return ImpactIndex(rows, graph, history=history).trace(target, kind, edge_id=edge_id, part=part, issue=issue)


def compare(before, after, *, checked=False, remaining=None):
    """Compare the same target after independent review. No implicit approvals.

    The host must verify full coverage before setting checked. An empty result
    from a skipped or failed review cannot clear an earlier finding.
    """
    if (any(before[k] != after[k] for k in ("target", "kind", "part", "edge_id"))
            or before["task"]["scope"] != after["task"]["scope"] or before["version"] > after["version"]):
        raise PermissionError(_STALE)
    scope = set(before["task"]["scope"])
    changed = before["basis"] != after["basis"]
    status = "awaiting_recheck"
    if checked is True and isinstance(remaining, list) and not after["unresolved_history"]:
        if any(scope.intersection(set(s.get("scope", ())) | {s.get("target")}) for s in remaining):
            status = "needs_revision"
        elif changed:
            status = "ready_for_review"
        else:
            status = "not_reproduced"
    return dict(target=after["target"], kind=after["kind"], status=status,
                before=before["snapshot"], after=after["snapshot"], changed=False)
