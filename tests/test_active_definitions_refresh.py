"""两批算例经过真实工作流、判断审阅、本体审阅、纠错和图投影。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from formation.analyzer import from_document
from team_memory.memory_cycle import ActiveDefinitions, Cycle
from team_memory.memory_graph import build_graph
from team_memory.memory_remodel import draft, save
from team_memory.memory_revision import memory_graph
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy
from tests.test_memory_store import workflow


def propose(*_):
    return dict(
        概念=[dict(名称="算例", 含义="一次仿真", 上位="", 类型="类别", 依据=["A1", "A2"]),
              dict(名称="模型", 含义="仿真采用的模型", 上位="", 类型="类别", 依据=["A1", "A2"])],
        关系=[dict(名称="采用", 起点="算例", 终点="模型", 含义="算例采用的模型", 依据=["A1", "A2"])],
        说法=[dict(主语="算例", 关系="采用", 宾语="模型", 极性="肯定", 限定=f"仅此算例{j}",
                   依据=[f"A{j}"]) for j in (1, 2)],
        别名=[dict(原词="工况", 对应="算例", 范围="仅本案例", 依据=["A1", "A2"])], 待核=[])


class RefreshDefinitions(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.tax = Taxonomy(root / "taxonomy.db")
        self.store = MemoryStore(root / "records.db")
        self.cycle = Cycle(root / "hub.db", "team")
        self.docs = {}
        for doc, first, second in [("流道甲", "需纠正", "乙"), ("流道丙", "丙", "丁")]:
            docs = {doc: from_document(doc, 1, {"表1": first + "算例采用层流模型。",
                                              "表2": second + "算例采用湍流模型。"})}
            report = workflow(docs, None, ontology_model=propose, **self.tax.context(self.store, self.docs))
            self.docs.update(docs)
            self.store.save_draft(report, docs)
            for row in self.store.pending(docs):
                self.store.decide(row["id"], "accept", docs, checked=True)
            for item in self.tax.state(self.store, self.docs)["pending"]:
                # 第二批只审说法，重复定义不再核准，别名也不重复核准。
                if doc == "流道甲" or item["kind"] == "说法":
                    self.tax.decide(self.store, self.docs, item["id"], "accept", checked=True)
        self.before = self.tax.state(self.store, self.docs)
        self.rows = self.store.visible(self.docs)
        self.removed = next(r["id"] for r in self.rows if "需纠正" in r["claim"])
        graph = memory_graph(self.rows)
        preview = self.cycle.revisions.preview(graph, self.removed, reason="原件内容有误")
        self.event = self.cycle.revisions.apply(graph, preview, checked=True)
        self.live = self.cycle.filtered(self.rows)
        self.active = ActiveDefinitions(self.store, {r["id"] for r in self.live})

    def _remodel_one(self):
        owner = next(r["id"] for r in self.live if "丙算例" in r["claim"])
        atoms = self.store.existing(self.docs, allowed_ids={owner})
        current = ActiveDefinitions(self.store, {owner})
        self.assertFalse(self.tax.state(current, self.docs)["active"])

        def model(_, payload):
            row, = payload["原子"]
            response = propose()
            response.update(别名=[], 说法=response["说法"][:1])
            for kind in ("概念", "关系", "说法"):
                for candidate in response[kind]:
                    candidate["依据"] = [row["编号"]]
            return response

        proposals, reason = draft("算例采用什么模型", atoms, self.tax.context(self.store, self.docs), model)
        self.assertFalse(reason)
        self.assertEqual(len(proposals), 4)
        return owner, atoms, proposals, current

    def _approve_remodeled_statement(self, owner):
        item, = [v for v in self.tax.state(self.store, self.docs)["pending"]
                 if v["kind"] == "说法" and v["used_ids"] == [owner]]
        self.tax.decide(self.store, self.docs, item["id"], "accept", checked=True)
        return item["id"]

    def test_remodeled_batch_refreshes_only_after_review_and_without_old_values(self):
        owner, atoms, proposals, current = self._remodel_one()
        self.assertEqual(save(self.store, owner, atoms, proposals), 4)
        self.assertEqual(save(self.store, owner, atoms, proposals[::-1]), 0)
        self.assertFalse(self.tax.state(current, self.docs)["active"])
        approved = self._approve_remodeled_statement(owner)
        state = self.tax.state(current, self.docs)
        self.assertEqual(len(state["classes"]), 2)
        self.assertEqual(len(state["relations"]), 1)
        graph = build_graph([r for r in self.live if r["id"] == owner], state)
        self.assertEqual({k for e in graph["edges"] for k in e["ids"]}, {owner})
        self.assertNotIn("需纠正", str(state))
        self.assertFalse(self.tax.state(current, {})["active"])
        self.tax.decide(self.store, self.docs, approved, "retire")
        self.assertFalse(self.tax.state(current, self.docs)["active"])

    def test_separate_remodels_cannot_witness_one_another(self):
        owner, atoms, proposals, current = self._remodel_one()
        for item in proposals:
            self.assertEqual(save(self.store, owner, atoms, [item]), 1)
        self._approve_remodeled_statement(owner)
        self.assertFalse(self.tax.state(current, self.docs)["active"])

    def test_only_current_evidence_keeps_approved_definition_ids_and_graph(self):
        current = self.tax.state(self.active, self.docs)
        self.assertEqual(len(self.live), 3)
        self.assertNotIn("需纠正", str(current))
        self.assertNotIn(self.removed, str(current))
        self.assertNotIn("需纠正", str(self.active.taxonomy_sources(self.docs)))
        refreshed = [v for v in current["active"] if "refreshed_from" in v]
        self.assertEqual({v["id"] for v in refreshed},
                         {v["id"] for v in self.before["active"] if v["kind"] in ("概念", "关系")})
        for item in refreshed:
            self.assertEqual({e["来源"]["材料编号"] for e in item["evidence"]}, {"流道丙"})
        self.assertEqual([v["kind"] for v in current["active"]].count("说法"), 3)
        self.assertNotIn("别名", [v["kind"] for v in current["active"]])
        self.assertFalse(any(c.get("限定别名") for c in current["classes"]))
        graph = build_graph(self.live, current)
        self.assertEqual({i for e in graph["edges"] for i in e["ids"]}, {r["id"] for r in self.live})
        self.cycle.revisions.restore(memory_graph(self.rows), self.event, checked=True)
        restored = ActiveDefinitions(self.store, {r["id"] for r in self.cycle.filtered(self.rows)})
        self.assertEqual(self.tax.state(restored, self.docs), self.before)

    def test_withdrawn_document_or_unsupported_partial_proof_cannot_restore_a_definition(self):
        for doc in self.docs:
            with self.subTest(doc=doc):
                view = self.tax.state(self.active, {doc: self.docs[doc]})
                self.assertFalse(view["active"])
        partial = ActiveDefinitions(self.store, {r["id"] for r in self.live if "丁" not in r["claim"]})
        self.assertFalse(self.tax.state(partial, self.docs)["active"])

    def test_rejected_replacement_immediately_invalidates_refresh(self):
        item = next(v for v in self.tax.state(self.active, self.docs)["active"] if v["kind"] == "关系")
        self.tax.decide(self.active, self.docs, item["refreshed_from"], "reject")
        self.assertFalse(self.tax.state(self.active, self.docs)["active"])
        self.assertTrue(self.tax.state(self.store, self.docs)["relations"])

    def test_retired_original_stays_retired_even_if_paused_record_is_restored(self):
        item = next(v for v in self.tax.state(self.active, self.docs)["active"] if v["kind"] == "关系")
        self.tax.decide(self.active, self.docs, item["id"], "retire")
        self.assertFalse(self.tax.state(self.active, self.docs)["active"])
        self.cycle.revisions.restore(memory_graph(self.rows), self.event, checked=True)
        restored = ActiveDefinitions(self.store, {r["id"] for r in self.cycle.filtered(self.rows)})
        self.assertFalse(self.tax.state(restored, self.docs)["relations"])

    def test_disappearing_original_during_retirement_rolls_back(self):
        item = next(v for v in self.tax.state(self.active, self.docs)["active"] if v["kind"] == "关系")
        before = self.store.taxonomy_sources(self.docs)
        # 现行判断和重复提案均未变，只有原定义所在的暂停项失去源文件授权。
        after = [v for v in before if v["类型"] != "关系" or self.removed not in v["used_ids"]]
        with patch.object(self.store, "taxonomy_sources", side_effect=[before, after]):
            with self.assertRaises(PermissionError):
                self.tax.decide(self.active, self.docs, item["id"], "retire")
        self.assertTrue(self.tax.state(self.active, self.docs)["relations"])

    def test_retired_supporting_statement_is_never_reinstated(self):
        item = next(v for v in self.tax.state(self.active, self.docs)["active"]
                    if v["kind"] == "说法" and v["evidence"][0]["来源"]["材料编号"] == "流道丙")
        self.tax.decide(self.active, self.docs, item["id"], "retire")
        self.assertFalse(self.tax.state(self.active, self.docs)["active"])

    def test_same_name_cannot_replace_definition_or_bypass_review(self):
        for change in (dict(含义="算例推荐的模型"), dict(起点="模型", 终点="算例"),
                       dict(隔离=True), dict(建议="暂缓采用"), dict(可读=False)):
            with self.subTest(change=change):
                rows = deepcopy(self.store.taxonomy_sources(self.docs))
                item = next(v for v in rows if v["类型"] == "关系"
                            and v["依据明细"][0]["来源"]["材料编号"] == "流道丙")
                if "可读" in change:
                    item["依据明细"][0]["原话依据"][0].update(change)
                elif change.keys() & {"隔离", "建议"}:
                    item.update(change)
                else:
                    item["候选"].update(change)
                with patch.object(self.store, "taxonomy_sources", return_value=rows):
                    self.assertFalse(self.tax.state(self.active, self.docs)["active"])
