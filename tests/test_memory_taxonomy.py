"""独立临时库。主线接线测试回放保存的 05，边界测试在获批提案接口注入本地样本。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from formation.organizer_ontology import _catalog
from team_memory.memory_hub import documents, examples, replay
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy
from tests.test_memory_store import workflow, sources


def proposal(kind, doc, **fields):
    ref = dict(材料编号=doc, 位置="表 1", 版本=1, 摘句="已核对原话")
    return dict(batch_id="B"+doc, 类型=kind, 候选=dict(依据=["A1"], **fields), 隔离=False,
                建议="待复核", used_ids=["M"+doc],
                依据明细=[dict(编号="A1", 版本=1, 来源=dict(材料编号=doc, 版本=1), 原话依据=[ref])])


def concept(label, parent="", **extra):
    return proposal("概念", label, 名称=label, 上位=parent, 含义=label+"的定义。", **extra)


def alias(name, target, scope="通用"):
    return proposal("别名", name+target, 原词=name, 对应=target, 范围=scope)


class TaxonomyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "taxonomy.db"
        self.tax = Taxonomy(self.path)
        self.rows = []
        self.store = Mock()
        self.store.taxonomy_sources.side_effect = lambda _: deepcopy(self.rows)

    def state(self):
        return self.tax.state(self.store, {})

    def add(self, row, *, accept=True):
        self.rows.append(row)
        item = self.state()["pending"][-1]
        if accept:
            self.assertTrue(item["can_accept"], item["blockers"])
            self.assertEqual(self.tax.decide(self.store, {}, item["id"], "accept", checked=True), "accepted")
        return item

    def test_only_approved_current_sources_and_real_reuse_in_next_05(self):
        store = MemoryStore(self.path.with_name("approved.db"))
        case = next(case for case in examples() if "产品手册" in case["documents"])
        docs = documents(case)
        store.save_draft(replay(case), docs)
        self.assertFalse(self.tax.state(store, docs)["pending"])
        judgment, = store.pending(docs)
        store.decide(judgment["id"], "accept", docs, checked=True)
        pending = self.tax.state(store, docs)["pending"]
        c = next(p for p in pending if p["candidate"].get("名称") == "离线导出")
        self.assertEqual(c["used_ids"], [judgment["id"]])
        self.assertEqual(len(c["evidence"]), 2)
        self.assertTrue(all(e["原话依据"][0]["摘句"] for e in c["evidence"]))
        self.assertFalse(self.tax.context(store, docs)["classes"])
        with self.assertRaises(PermissionError):
            self.tax.decide(store, {}, c["id"], "accept", checked=True)
        self.tax.decide(store, docs, c["id"], "accept", checked=True)
        context = Taxonomy(self.path).context(store, docs)
        seen = []
        def inspect(_, payload):
            seen.append(payload)
            return dict(概念=[], 关系=[], 别名=[], 说法=[], 待核=[])
        workflow(sources(), ontology_model=inspect, **context)
        self.assertEqual(seen[0]["已有类"], context["classes"])
        self.assertEqual(seen[0]["已有类"][0]["名称"], "离线导出")
        self.assertNotIn("候选:", str(context))
        self.assertNotIn("原话依据", str(context))
        self.assertEqual(self.tax.context(store, {}), dict(classes=[], relations=[]))
        self.assertFalse(self.tax.state(store, {})["active"])
        self.assertEqual(self.tax.context(store, sources(version=2))["classes"], [])

    def test_cross_judgment_evidence_must_all_be_approved_and_authorized(self):
        store = MemoryStore(self.path.with_name("flow.db"))
        case = next(case for case in examples() if "圆管" in case["documents"])
        docs = documents(case)
        store.save_draft(replay(case), docs)
        a, b = store.pending(docs)
        def targets():
            return [r for r in self.tax.state(store, docs)["pending"]
                    if r["candidate"].get("名称") == "截面均速"]
        store.decide(a["id"], "accept", docs, checked=True)
        self.assertFalse(targets())
        store.decide(b["id"], "accept", docs, checked=True)
        item, = targets()
        self.assertEqual(set(item["used_ids"]), {a["id"], b["id"]})
        self.tax.decide(store, docs, item["id"], "accept", checked=True)
        self.assertTrue(self.tax.context(store, docs)["classes"])
        self.assertFalse(self.tax.context(store, {"圆管": docs["圆管"]})["classes"])

    def test_decision_reloads_inputs_and_cannot_invent_or_change_definitions(self):
        item = self.add(concept("文档"), accept=False)
        ident = item["id"]
        with self.assertRaises(PermissionError):
            self.tax.decide(self.store, {}, "T伪造", "accept", checked=True)
        for flag in (False, 1, "true"):
            with self.assertRaises(ValueError):
                self.tax.decide(self.store, {}, ident, "accept", checked=flag)
        item["candidate"]["含义"] = "浏览器篡改"
        self.tax.decide(self.store, {}, ident, "accept", checked=True)
        self.assertNotIn("浏览器篡改", str(self.state()))
        self.rows[0]["used_ids"] = ["M新版"]
        self.assertFalse(self.state()["classes"])
        self.assertNotEqual(ident, self.state()["pending"][0]["id"])

    def test_mid_review_withdrawal_rolls_back(self):
        ident = self.add(concept("测试项"), accept=False)["id"]
        self.store.taxonomy_sources.side_effect = [self.rows, [], self.rows]
        with self.assertRaises(PermissionError):
            self.tax.decide(self.store, {}, ident, "accept", checked=True)
        self.assertEqual(self.state()["pending"][0]["id"], ident)

    def test_held_draft_and_unknown_type_cannot_be_accepted(self):
        for row in (dict(concept("被隔离"), 隔离=True), dict(concept("暂缓"), 建议="暂缓采用"),
                    concept("具体产品", 类型="实例"), concept("循环", parent="循环")):
            p = self.add(row, accept=False)
            self.assertFalse(p["can_accept"])
            with self.assertRaises(ValueError):
                self.tax.decide(self.store, {}, p["id"], "accept", checked=True)
            self.assertEqual(self.tax.decide(self.store, {}, p["id"], "reject"), "rejected")
        self.assertFalse(self.state()["active"])
        self.assertFalse(self.state()["pending"])

    def test_alias_scope_synonym_and_ambiguous_meaning(self):
        self.add(concept("雷诺数"))
        self.assertFalse(self.add(concept("Re"), accept=False)["can_accept"])
        self.add(alias("Re", "雷诺数"))
        self.assertFalse(self.add(concept("ＲＥ"), accept=False)["can_accept"])
        self.add(alias("流动指标", "雷诺数", "仅此算例"))
        self.assertFalse(self.add(alias("未知", "雷诺数", ""), accept=False)["can_accept"])
        class_row, = self.state()["classes"]
        self.assertEqual(class_row["别名"], ["Re"])
        self.assertEqual(class_row["限定别名"], [{"原词":"流动指标", "范围":"仅此算例"}])
        item = self.add(concept("雷诺数上限"), accept=False)
        self.assertTrue(item["can_accept"])
        self.assertTrue(item["warnings"])

    def test_ancestor_fields_cannot_be_overwritten(self):
        def fields(value):
            return dict(定义={"类型":"速度"}, 属性={}, 关系={}, 约束={"单位":value})
        self.add(concept("速度", 要素=fields("m/s")))
        self.add(concept("均速", parent="速度"))
        p = self.add(concept("另一个均速", parent="均速", 要素=fields("km/h")), accept=False)
        self.assertIn("冲突", str(p["blockers"]))
        _, inherited = _catalog(self.state()["classes"], [])
        self.assertEqual(inherited[self.state()["classes"][1]["编号"]][0]["约束·单位"], "m/s")

    def test_endpoints_direction_and_negative_statements(self):
        self.add(concept("测量"))
        self.add(concept("入口测量", "测量"))
        relation = self.add(proposal("关系", "r", 名称="读出", 起点="测量", 终点="读数"), accept=False)
        self.assertFalse(relation["can_accept"])
        self.add(concept("读数"))
        self.tax.decide(self.store, {}, relation["id"], "accept", checked=True)
        self.add(proposal("说法", "s", 主语="入口测量", 关系="读出", 宾语="读数", 限定="当次", 极性="否定"))
        backward = proposal("说法", "t", 主语="读数", 关系="读出", 宾语="入口测量", 限定="当次", 极性="肯定")
        self.assertFalse(self.add(backward, accept=False)["can_accept"])
        self.assertNotIn("当次", str(self.tax.context(self.store, {})))
        self.assertEqual(self.state()["active"][-1]["candidate"]["极性"], "否定")

    def test_withdraw_parent_stops_descendants_and_does_not_rebind_to_same_name(self):
        self.add(concept("参数"))
        self.add(concept("速度", "参数"))
        self.add(alias("流速", "速度"))
        self.add(proposal("关系", "r", 名称="比较", 起点="速度", 终点="速度"))
        self.rows.pop(0)
        self.assertEqual(self.tax.context(self.store, {}), {"classes": [], "relations": []})
        self.assertEqual(len(self.state()["paused"]), 3)
        new = self.add(dict(concept("参数"), batch_id="补充新来源"))
        self.assertEqual([c["名称"] for c in self.state()["classes"]], ["参数"])
        self.assertEqual(self.tax.decide(self.store, {}, new["id"], "retire"), "retired")
        self.assertFalse(self.state()["active"])

    def test_count_is_a_reminder_not_a_limit(self):
        self.add(concept("流量"))
        for i in range(13):
            self.add(alias(f"代号{i}", "流量"))
        self.assertEqual(len(self.state()["classes"][0]["别名"]), 13)
        self.assertTrue(self.state()["warnings"])

    def test_double_approval_is_serialized(self):
        ident = self.add(concept("体积"), accept=False)["id"]
        def decide(_):
            try:
                return self.tax.decide(self.store, {}, ident, "accept", checked=True)
            except PermissionError:
                return "stale"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(decide, [1,2]), ["accepted", "stale"])
        self.assertEqual(len(self.state()["classes"]), 1)
