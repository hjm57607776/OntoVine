"""Workbench authorization, request isolation and human acceptance paths."""
import json
from pathlib import Path
import unittest

from team_memory.memory_hub import MemoryHub
from team_memory.ontology_dream import _shared_fields
from formation.class_comparison import _expand
from tests import test_memory_hierarchy as fixtures


class Port:
    name = "unit-test"

    def __init__(self):
        self.sent = []
        self.change = None

    def __call__(self, system, payload):
        self.sent.append(payload)
        if self.change:
            self.change()
        respond = fixtures.dream if "cases" in payload else fixtures.induce
        return json.dumps(respond(system, payload))


class SiblingReview(unittest.TestCase):
    def test_shared_missing_conflicting_and_inherited_fields(self):
        classes = [dict(编号=c, 上位="P" if c != "P" else "", 定义={c: c}, 属性={}, 关系={}, 约束={})
                   for c in ["P", "A", "B", "C"]]
        classes[0]["属性"]["型号"] = "文本"
        for child, target in zip(classes[1:3], ["平台", "部件"]):
            child["属性"]["量程"] = "区间"
            child["关系"]["安装于"] = target
        results = {x["field"]: x for x in _shared_fields(*_expand(classes))}
        self.assertEqual(set(results), {"属性·量程", "关系·安装于"})
        self.assertEqual(results["属性·量程"]["kind"], "shared_field")
        self.assertEqual(results["属性·量程"]["missing"], ["C"])
        self.assertEqual(results["关系·安装于"]["kind"], "field_variants")
        self.assertNotIn("量程", classes[0]["属性"])


class Workbench(unittest.TestCase):
    def setUp(self):
        self.data = fixtures.HierarchyTests()
        self.addCleanup(self.data.doCleanups)
        self.data.setUp()
        self.port = Port()
        self.hub = MemoryHub(Path(self.data.tax.path).parent / "hub.sqlite3", "member", model_port=self.port)
        self.hub._sources = lambda space: self.data.docs
        self.hub._store = lambda space: self.data.store
        self.hub._taxonomy = lambda space: self.data.tax

    def run_job(self):
        return self.hub.route("hierarchy_run", dict(space="team", send=True))

    def test_no_model_or_browser_can_approve_silently(self):
        report = self.run_job()
        self.assertEqual(report["count"], 1)
        self.assertNotIn("decisions", self.port.sent[-1])
        self.assertIn("cases", self.port.sent[-1])
        self.assertEqual(self.data.parent_of(), "")
        info = self.hub.route("hierarchy", {"space": "team"})
        item, = info["pending"]
        cmd = dict(space="team", id=item["id"], decision="accept")
        with self.assertRaises(ValueError):
            self.hub.route("hierarchy_decide", cmd)
        self.hub.route("hierarchy_decide", dict(cmd, checked=True))
        self.assertEqual(self.data.parent_of(), self.data.parent)
        self.assertEqual(self.run_job()["dream"]["reviews"][0]["origin"], "existing")
        self.hub.route("hierarchy_decide", dict(cmd, checked=True, decision="retire"))
        self.assertEqual(self.data.parent_of(), "")

    def test_permission_change_during_first_request_stops_dream(self):
        self.port.change = lambda: self.data.store.rows.pop("MX")
        with self.assertRaises(PermissionError):
            self.run_job()
        self.assertEqual(len(self.port.sent), 1)
        self.assertFalse(self.hub.route("hierarchy", dict(space="team"))["pending"])

    def test_team_member_consent_required(self):
        for v in (dict(space="team"), dict(space="demo", send=True), dict(space="team", send=1)):
            with self.assertRaises(PermissionError):
                self.hub.route("hierarchy_run", v)
        self.hub.role = "newcomer"
        for action in ("hierarchy", "hierarchy_run", "hierarchy_decide"):
            with self.assertRaises(PermissionError):
                self.hub.route(action, dict(space="team", send=True))
        self.assertEqual(self.port.sent, [])
