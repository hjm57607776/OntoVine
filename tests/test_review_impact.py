"""Cross-layer review must not suspend an independently supported fact."""
from copy import deepcopy
import json
from unittest import TestCase

from team_memory.dream_history import answer_transcript, inspect_answer
from team_memory.memory_graph import build_graph
from team_memory.review_impact import ImpactIndex, compare, trace
from tests import test_memory_graph as graph_cases


def transcript(rows):
    a, b = rows["A"], rows["B"]
    evidence = [dict(n=1, kind="claim", claim=a["claim"]),
                dict(n=2, kind="explanation", claim=a["explanations"][0]["claim"]),
                dict(n=3, kind="claim", claim=b["claim"])]
    ctx = dict(question="应如何换算？", evidence=evidence)
    use = dict(type="agent.tool_use", name="memory.interpret", id="u", input=dict(context=ctx))
    answer = {"sentences": [dict(text="正文与说明", refs=[1, 2]), dict(text="仅正文", refs=[1])]}
    reply = dict(type="agent.tool_result", tool_use_id="u", content=[dict(text=json.dumps(answer))])
    turn = dict(session=dict(status="idle", id="session"), threads=[
        dict(parent_thread_id=None, events=[use, reply])])
    return answer_transcript(turn, list(rows.values()))


class ImpactTests(TestCase):
    def setUp(self):
        self.data = graph_cases.MemoryGraphTests()
        self.data.setUp()
        self.data.statement("A")
        self.data.statement("B", qualifier="平行板")
        self.rows = self.data.rows
        for k in ("A", "B"):
            self.rows[k]["question"] = "本次算例的网格如何选择？"
        self.rows["A"]["explanations"].append(graph_cases.part("A", "需要考虑壁面梯度。", "注"))
        self.history = transcript(self.rows)
        self.graph = self.data.graph()

    def index(self):
        return ImpactIndex(self.rows.values(), self.graph, history=[self.history])

    def test_direct_proof_only_and_actual_answer_citations(self):
        before = deepcopy((self.rows, self.graph, self.history))
        index = self.index()
        result = index.trace("A", "atom", part="claim")
        deps = result["dependencies"]
        self.assertEqual(deps["statements"], ["A"])
        self.assertEqual(deps["composites"], ["A"])
        self.assertEqual(deps["attachments"], ["explanation:1"])
        self.assertEqual(deps["assertions"], ["A"])
        self.assertEqual(deps["history"], sorted(inspect_answer(self.history)["selected"]))
        self.assertIn("B", result["related"]["statements"])
        self.assertFalse(index.trace("B", "atom")["dependencies"]["history"])
        self.assertFalse(result["changed"])
        self.assertEqual(result["task"]["assignee"], "Analyzer")
        self.assertIsNone(result["task"]["draft"])
        self.assertEqual(before, (self.rows, self.graph, self.history))

    def test_wrong_attachment_is_not_an_atomic_error(self):
        index = self.index()
        result = index.trace("A", "link", issue=dict(
            layer="link", target="A", version=1, scope=["A", "B"],
            refs=self.rows["A"]["explanations"][0]["refs"]))
        deps = result["dependencies"]
        self.assertFalse(deps["statements"])
        self.assertFalse(deps["assertions"])
        self.assertEqual(deps["attachments"], ["explanation:1"])
        self.assertEqual(len(deps["history"]), 1)
        self.assertTrue(deps["history"][0].endswith("-1"))
        self.assertTrue(result["related"]["history"][0].endswith("-2"))
        self.assertEqual(result["task"]["assignee"], "Organizer")
        self.assertEqual(result["task"]["scope"], ["A", "B"])
        composite = index.trace("A", "composite", issue={"scope": ["A", "B"]})
        self.assertEqual(composite["dependencies"]["composites"], ["A", "B"])
        self.assertFalse(composite["dependencies"]["statements"])
        self.assertFalse(composite["dependencies"]["history"])

    def test_edge_scope_and_independent_support(self):
        self.data.statement("C2")
        self.graph = self.data.graph()
        edge = next(e["id"] for e in self.graph["edges"] if "A" in e["ids"])
        result = self.index().trace("A", "link", edge_id=edge)
        self.assertEqual(result["dependencies"]["assertions"], ["A"])
        self.assertEqual(result["related"]["alternative_edges"], [edge])
        self.assertFalse(result["dependencies"]["statements"])
        self.assertRaises(PermissionError, self.index().trace, "B", "link", edge_id=edge)
        impact = self.index().trace("P", "ontology")
        self.assertEqual(impact["dependencies"]["classes"], ["P"])
        self.assertIn(edge, impact["related"]["schema_edges"])
        self.assertFalse(impact["dependencies"]["edges"])

    def test_no_leak_when_access_removed_or_ambiguous(self):
        rows = [r for k, r in self.rows.items() if k != "B"]
        self.assertRaises(PermissionError, ImpactIndex, rows, self.graph)
        current = build_graph(rows, self.data.tax)
        result = trace(rows, current, "A", "atom", history=[self.history])
        self.assertEqual(result["unresolved_history"], 1)
        self.assertFalse(result["dependencies"]["history"])
        self.assertNotIn("B", result["related"]["statements"])
        self.assertRaises(PermissionError, trace, rows, current, "B", "atom")
        self.assertRaises(PermissionError, trace, rows, current, "A", "link", issue={"scope": ["A", "B"]})
        self.assertRaises(PermissionError, trace, rows, current, "A", "link", issue={"version": 2})
        self.rows["twin"] = dict(self.rows["A"], id="twin")
        self.graph = self.data.graph()
        self.assertEqual(self.index().trace("A", "history")["unresolved_history"], 1)

    def test_limit_only_reopens_the_conditioned_edge(self):
        self.data.statement("D", qualifier="平行板", guard="只在入口剖面充分发展时。")
        graph = self.data.graph()
        result = trace(self.rows.values(), graph, "D", "link", part="limit:1")
        self.assertEqual(result["dependencies"]["assertions"], ["D"])
        self.assertEqual(result["dependencies"]["attachments"], ["limit:1"])
        self.assertFalse(result["dependencies"]["statements"])

    def test_scope_cannot_restore_a_denied_question_or_malformed_citation(self):
        stale = deepcopy(self.history)
        stale["dream_input"]["bindings"][0][0]["版本"] = 2
        index = ImpactIndex(self.rows.values(), self.graph, history=[stale])
        first = index.trace("A", "history")
        self.assertEqual(first["unresolved_history"], 1)
        self.assertFalse(first["dependencies"]["history"])
        self.assertEqual(compare(first, first, checked=True, remaining=[])["status"], "awaiting_recheck")
        self.rows["A"]["question"] = "已更新"
        self.assertRaises(PermissionError, ImpactIndex, self.rows.values(), self.graph)

    def test_compare_requires_new_verified_snapshot_and_never_publishes(self):
        original = self.index().trace("A", "atom")
        self.assertEqual(compare(original, original, remaining=[])["status"], "awaiting_recheck")
        self.assertEqual(compare(original, original, checked=True, remaining=[])["status"], "not_reproduced")
        self.rows["A"]["version"] = 2
        self.rows["A"]["claim"] += "限原工况。"
        current = trace(self.rows.values(), self.data.graph(), "A", "atom")
        self.assertEqual(compare(original, current, checked=True,
                                 remaining=[dict(target="A")])["status"], "needs_revision")
        report = compare(original, current, checked=True, remaining=[])
        self.assertEqual(report["status"], "ready_for_review")
        self.assertFalse(report["changed"])
        self.assertRaises(PermissionError, compare, original, dict(current, target="C"))
