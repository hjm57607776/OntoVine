"""Integration checks with explicit test-only model doubles, never benchmark inputs."""
import json
from pathlib import Path
import unittest

from team_memory.memory_hub import MemoryHub
from team_memory import unified_dream
from team_memory.memory_graph import build_graph
from tests import test_memory_hierarchy as fixtures
from tests.test_memory_graph import judgment, part
from tests.test_review_impact import transcript
from tests import test_memory_graph as graph_fixtures


class UnifiedWorkbench(unittest.TestCase):
    def setUp(self):
        data = self.data = fixtures.HierarchyTests()
        self.addCleanup(data.doCleanups)
        data.setUp()
        self.sent = []
        self.hub = MemoryHub(Path(data.tax.path).parent / "hub.sqlite3", "member", model_port=self.respond)
        self.hub._sources = lambda space: data.docs
        self.hub._store = lambda space: data.store
        self.hub._taxonomy = lambda space: data.tax
        self.mode = ""

    def respond(self, system, payload):
        self.sent.append(payload)
        if payload.get("stage") == "plan":
            if self.mode == "withdraw":
                self.data.store.rows.pop("MX")
            order = [b["n"] for b in reversed(payload["batches"])]
            return json.dumps(dict(order=[] if self.mode == "invalid" else order))
        if "tasks" in payload:
            nums = [t["n"] for t in payload["tasks"]]
            if self.mode == "omit":
                return json.dumps(dict(ok=nums[1:], issues=[]))
            edge = next(t for t in payload["tasks"] if t.get("kind") == "edge")
            nums.remove(edge["n"])
            return json.dumps(dict(ok=nums, issues=[dict(n=edge["n"], refs=edge["refs"],
                                  kind="direction", reason="需重新对照这条边的方向")]))
        fn = fixtures.dream if "cases" in payload else fixtures.induce
        return json.dumps(fn(system, payload))

    respond.name = "fixture"

    def review(self):
        return self.hub.route("review_run", dict(space="team", send=True, full=True))

    def test_remodel_pins_only_approved_owner_definitions_and_ancestors(self):
        from team_memory.memory_remodel import context, _include_definitions
        d = self.data
        state = d.tax.state(d.store, d.docs)
        catalog = context(state, "MX")
        self.assertEqual(set(catalog["bindings"]), {"压力传感器", "安装于", "平台"})
        self.assertFalse(context(state, "unknown")["bindings"])
        self.assertNotIn("P20", str(catalog))
        parent = next(c for c in catalog["classes"] if c["名称"] == "传感器")
        child = next(c for c in catalog["classes"] if c["名称"] == "压力传感器")
        child["上位"] = parent["编号"]
        payload = dict(已有类=[child], 已有关系=[])
        _include_definitions(payload, catalog, catalog["bindings"])
        self.assertCountEqual([c["名称"] for c in payload["已有类"]], ["传感器", "压力传感器", "平台"])
        self.assertEqual([r["名称"] for r in payload["已有关系"]], ["安装于"])

    def test_only_member_with_explicit_scope_and_consent(self):
        for params in [dict(space="demo", send=True), dict(space="team", send=1),
                       dict(space="team", send=True, full="yes"), dict(space="team")]:
            with self.assertRaises(PermissionError):
                self.hub.route("review_run", params)
        self.hub.role = "newcomer"
        with self.assertRaises(PermissionError):
            self.review()
        self.assertFalse(self.sent)

    def test_full_flow_and_local_impacts_do_not_approve_or_change_facts(self):
        report = self.review()
        self.assertEqual(report["queued"], 1)
        self.assertEqual(report["executed"][0]["kind"], "ontology")
        self.assertFalse(report["changed"])
        self.assertEqual(self.data.parent_of(), "")
        self.assertNotIn("P20", str(self.sent[0]))
        self.assertEqual(report["calls"]["plan"], 1)
        self.assertEqual(report["impacts"][0]["task"]["assignee"], "Organizer")
        self.assertEqual(report["impacts"][0]["dependencies"]["statements"], [])
        self.assertEqual(report["impacts"][0]["dependencies"]["edges"],
                         [report["suggestions"][0]["edge_id"]])
        self.assertIn("history", report["plan"]["skipped"])
        self.assertEqual({x["layer"] for x in report["checks"]}, {"atom", "link"})
        json.dumps(report, allow_nan=False)

    def test_bad_plan_falls_back_and_preserves_coverage(self):
        self.mode = "invalid"
        r = self.review()
        self.assertEqual(r["plan"]["model_status"], "rejected")
        self.assertEqual(r["plan"]["coverage"]["review"]["remaining"], 0)

    def test_missing_endpoint_and_general_rule_do_not_get_the_same_finding(self):
        data = graph_fixtures.MemoryGraphTests()
        data.setUp()
        data.statement("A", qualifier="主语实例：试验甲；位置：入口")
        data.statement("B", qualifier="平行板")
        values = list(data.rows.values())
        result = unified_dream.projection_audit(values, data.graph(), data.tax, ["A", "B"])
        self.assertEqual(result["without_edges"], ["A"])
        self.assertEqual([e["target"] for e in result["missing"]], ["A"])
        self.assertFalse(unified_dream.projection_audit(values, data.graph(), data.tax, ["B"])["missing"])

    def test_omitted_item_discards_even_an_earlier_hierarchy_proposal(self):
        self.mode = "omit"
        with self.assertRaises(ValueError):
            self.review()
        self.assertTrue(any("cases" in q for q in self.sent))
        self.assertFalse(self.hub.route("hierarchy", {"space": "team"})["pending"])

    def test_withdrawal_during_planning_stops_all_content_reads(self):
        self.mode = "withdraw"
        with self.assertRaises(PermissionError):
            self.review()
        self.assertEqual(len(self.sent), 1)

    def test_history_and_attachment_findings_keep_their_own_targets(self):
        a = judgment("A", "圆管均速取峰值的一半。")
        a["explanations"] = [part("A", "沿板间距做线平均。", "附注")]
        b = judgment("B", "平行板均速取峰值的三分之二。")
        for r in (a, b):
            r["question"] = "如何换算？"
        rows = [a,b]
        old = transcript({"A": a, "B": b})
        graph = build_graph(rows, {"classes": [], "relations": [], "active": []})

        def call(stage, system, data):
            if stage == "plan":
                return {"order": [x["n"] for x in data["batches"]]}
            if stage == "history":
                return {"verdicts": [dict(i=x["i"], supported=False) for x in data["draft"]]}
            edge = next(x for x in data["tasks"] if x["layer"] == "link")
            return dict(ok=[x["n"] for x in data["tasks"] if x is not edge],
                        issues=[dict(n=edge["n"], refs=edge["refs"], kind="attachment",
                                     reason="平行板的解释错挂到圆管。")])
        result = unified_dream.inspect(rows, graph, {}, [old], call, full=True, guard=lambda: None)
        self.assertEqual(result["impacts"][0]["dependencies"]["attachments"], ["explanation:1"])
        self.assertEqual(len(result["answers"][0]["report"]["suggestions"]), 2)
        self.assertTrue(any(c["layer"] == "composite" for c in result["checks"]))
