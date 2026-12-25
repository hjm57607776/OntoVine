"""第四阶段。只读本地虚构样例，使用隔离库；未接外部模型。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from team_memory.memory_revision import RevisionStore, memory_graph, sample_evidence, sample_graph
from team_memory.memory_store import MemoryStore
from tests.test_memory_store import NOTE, sources, workflow
from formation.analyzer import from_document


W_LOST = {"W.time", "W.copy", "W.frequency", "W.St", "WA.compare"}


class RevisionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "events.sqlite"
        self.store = RevisionStore(self.path)
        self.graph = sample_graph()

    def _plan(self, target="W.time", **kwargs):
        return self.store.preview(self.graph, target, reason="核对后确认", **kwargs)

    def _apply(self, target="W.time", **kwargs):
        return self.store.apply(self.graph, self._plan(target, **kwargs), checked=True)

    def test_sample_measurements_and_declared_correction(self):
        evidence = sample_evidence()
        self.assertIn("C-01", evidence["correction"])
        self.assertIn("仅限 W-1", evidence["correction"])
        for name, end, frequency, st in (("W", 7.4, 2.5, .25), ("A", 7, 3., .3)):
            case = evidence[name]
            self.assertEqual(case["window"], [5., end])
            self.assertEqual(case["cycles"], 6)
            self.assertEqual(case["frequency"], frequency)
            self.assertEqual(case["mean_speed"], 1.)
            self.assertEqual(case["St"], st)

    def test_preview_approval_reopen_and_recovery(self):
        before = self.path.read_bytes()
        plan = self._plan()
        self.assertEqual(set(plan["affected"]), W_LOST)
        self.assertEqual(plan["paths"]["WA.compare"], ["W.time", "W.frequency", "W.St", "WA.compare"])
        self.assertTrue({"A.St", "A.frequency", "W.geometry", "T1"} <= set(plan["retained"]))
        self.assertEqual(self.path.read_bytes(), before)
        for checked in (False, 1, "yes"):
            with self.assertRaises(ValueError):
                self.store.apply(self.graph, plan, checked=checked)
        self.assertFalse(self.store.state(self.graph)["paused"])
        key = self.store.apply(self.graph, plan, checked=True)
        reopened = RevisionStore(self.path)
        self.assertEqual(set(reopened.state(self.graph)["paused"]), W_LOST)
        with self.assertRaises(ValueError):
            reopened.restore(self.graph, key)
        self.assertEqual(set(reopened.restore(self.graph, key, checked=True)), W_LOST)
        state = RevisionStore(self.path).state(self.graph)
        self.assertFalse(state["paused"])
        event, = state["events"]
        self.assertFalse(event["active"])
        self.assertTrue(event["ended_at"])
        with self.assertRaises(ValueError):
            reopened.restore(self.graph, key, checked=True)
        with self.assertRaises(ValueError):
            reopened.apply(self.graph, plan, checked=True)

    def test_revoking_one_reader_does_not_change_other_reader_or_event_history(self):
        before = self.path.read_bytes()
        blocked = self.store.state(self.graph, denied=["W.time"])
        self.assertEqual(set(blocked["hidden"]), W_LOST)
        self.assertFalse(blocked["paused"] or blocked["events"])
        self.assertIn("W.geometry", blocked["available"])
        self.assertIn("WA.compare", self.store.state(self.graph)["available"])
        self.assertEqual(self.path.read_bytes(), before)
        self._apply()
        private = self.store.state(self.graph, denied=["W.time"])
        self.assertFalse(private["events"] or private["paused"])
        self.assertEqual(set(private["hidden"]), W_LOST)
        self.assertEqual(set(self.store.state(self.graph)["paused"]), W_LOST)

    def test_independent_time_covers_frequency_but_not_a_missing_condition(self):
        self.graph.append(dict(id="W.alt", kind="source", label="另行校准并核准的时间记录"))
        freq = next(r for r in self.graph if r["id"] == "W.frequency")
        freq["requires"][0].append("W.alt")
        self.assertEqual(set(self._plan()["affected"]), {"W.time", "W.copy"})
        self._apply()
        self.assertIn("W.St", self.store.state(self.graph)["available"])
        private = self.store.state(self.graph, denied={"W.alt"})
        self.assertNotIn("WA.compare", private["available"])
        self.assertIn("WA.compare", private["hidden"])
        self._apply("W.mean_speed")
        state = self.store.state(self.graph)
        self.assertIn("W.frequency", state["available"])
        self.assertTrue({"W.St", "WA.compare"} <= set(state["paused"]))
        self.assertIn("A.St", state["available"])

    def test_overlap_does_not_restore_other_active_errors(self):
        first = self._apply()
        second = self._apply("W.geometry")
        self.assertEqual(set(self.store.restore(self.graph, first, checked=True)),
                         {"W.time", "W.copy", "W.frequency"})
        self.assertEqual(set(self.store.state(self.graph)["paused"]), {"W.geometry", "W.St", "WA.compare"})
        self.assertEqual(set(self.store.restore(self.graph, second, checked=True)),
                         {"W.geometry", "W.St", "WA.compare"})

    def test_distinct_issues_at_the_same_node_require_separate_recovery(self):
        a = self._apply(issue="校时")
        b = self._apply(issue="截取窗口")
        self.assertNotEqual(a, b)
        self.assertFalse(self.store.restore(self.graph, a, checked=True))
        self.assertEqual(set(self.store.state(self.graph)["paused"]), W_LOST)
        self.assertEqual(set(self.store.restore(self.graph, b, checked=True)), W_LOST)

    def test_concurrent_dream_and_human_clues_converge_without_double_revision(self):
        plans = [self._plan("A.draft_speed", origin=origin) for origin in ("human", "dream")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda p: self.store.apply(self.graph, p, checked=True), plans))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(self.store.apply(self.graph, plans[0], checked=True), ids[0])
        state = self.store.state(self.graph)
        self.assertEqual(set(state["paused"]), {"A.draft_speed", "A.draft_St"})
        self.assertTrue({"A.time", "A.frequency", "A.mean_speed", "A.St"} <= set(state["available"]))
        event, = state["events"]
        self.assertEqual(len(event["clues"]), 2)
        self.assertEqual(set(event["origins"]), {"human", "dream"})

    def test_modified_preview_dependency_or_competing_event_requires_new_preview(self):
        plan = self._plan()
        altered = deepcopy(plan)
        altered["affected"].clear()
        with self.assertRaises(ValueError):
            self.store.apply(self.graph, altered, checked=True)
        newer = self.graph + [dict(id="derived", requires=[["WA.compare"]])]
        with self.assertRaises(ValueError):
            self.store.apply(newer, plan, checked=True)
        self._apply("W.geometry")
        with self.assertRaises(ValueError):
            self.store.apply(self.graph, plan, checked=True)
        self.assertIn("W.frequency", self.store.state(self.graph)["available"])

    def test_current_graph_and_target_version_control_propagation_and_disclosure(self):
        key = self._apply()
        newer = self.graph + [dict(id="derived", requires=[["WA.compare"]])]
        self.assertIn("derived", self.store.state(newer)["paused"])
        for version in (2, "1"):
            revised = deepcopy(newer)
            revised[0]["version"] = version
            self.assertFalse(self.store.state(revised)["events"])
            self.assertFalse(self.store.state(revised)["paused"])
            with self.assertRaises(PermissionError):
                self.store.restore(revised, key, checked=True)
        self.assertFalse(self.store.state([])["events"])
        self.assertIn("derived", self.store.restore(newer, key, checked=True))

    def test_real_store_projection_requires_all_sources_including_a_limit(self):
        docs = dict(sources(note=None), 勘注=from_document("勘注", 1, {"附页": NOTE}))
        out = workflow(docs, None, verify=lambda *_: dict(问题="相同", 条件="收窄原范围", 结论="范围内保留"))
        memory = MemoryStore(self.path.with_name("judgments.sqlite"))
        memory.save_draft(out, docs)
        item, = memory.pending(docs)
        memory.decide(item["id"], "accept", docs, checked=True)
        raw = memory.visible(docs)
        self.graph = memory_graph(raw)
        self.assertFalse(self.store.filter_rows(raw, denied=["勘注"]))
        self.assertEqual(self.store.filter_rows(raw), raw)
        key = self._apply("勘注")
        self.assertFalse(self.store.filter_rows(raw))
        self.assertEqual(memory.visible(docs), raw)
        self.store.restore(self.graph, key, checked=True)
        self.assertEqual(self.store.filter_rows(raw), raw)
        self._apply(item["id"])
        self.assertFalse(self.store.filter_rows(raw))
        self.assertIn("手册", self.store.state(self.graph)["available"])

    def test_cycles_dangling_edges_and_unknown_targets_cannot_approve(self):
        for nodes in ([dict(id="a"), dict(id="a")], [dict(id="a", requires=[[]])],
                      [dict(id="a", requires=[["b"]])], [dict(id="a", requires=[["a"]])]):
            with self.assertRaises(ValueError):
                self.store.preview(nodes, "a", reason="错误")
        with self.assertRaises(PermissionError):
            self._plan("未知")
        self.assertFalse(self.store.state(self.graph)["events"])

    def test_later_replacement_evidence_and_restoring_the_wrong_event(self):
        first = self._apply()
        self.graph.append(dict(id="W.alt", kind="source"))
        freq = next(r for r in self.graph if r["id"] == "W.frequency")
        freq["requires"][0].append("W.alt")
        self.assertIn("WA.compare", self.store.state(self.graph)["available"])
        second = self._apply("W.alt")
        self.assertNotIn("WA.compare", self.store.state(self.graph)["available"])
        self.store.restore(self.graph, second, checked=True)
        self.assertEqual(set(self.store.state(self.graph)["paused"]), {"W.time", "W.copy"})
        self.assertEqual(set(self.store.restore(self.graph, first, checked=True)), {"W.time", "W.copy"})

    def test_event_store_must_not_add_tables_to_the_memory_database(self):
        path = self.path.with_name("other.sqlite")
        MemoryStore(path)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            RevisionStore(path)
        self.assertEqual(before, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
