"""一个依据有多份已审说法、一个定义有多组备选时，逐份复核。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from team_memory.memory_cycle import ActiveDefinitions
from team_memory.memory_taxonomy import Taxonomy, _id
from tests.test_memory_taxonomy import concept, proposal


class DefinitionAlternatives(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tax = Taxonomy(Path(tmp.name) / "taxonomy.db")
        self.rows = []
        self.store = Mock()
        self.store.taxonomy_sources.side_effect = lambda _: deepcopy(self.rows)
        for name in ("试验", "工况", "模型"):
            self.add(concept(name))
        self.original = self.add(self.definition("原定义"))
        self.use = self.add(self.relation("原关系", "采用"))
        self.check = self.add(self.relation("其他关系", "验证"))

    def add(self, row, *, approve=True, quote=None):
        if quote:
            row["依据明细"][0]["原话依据"][0]["摘句"] = quote
        self.rows.append(row)
        key = _id(row)
        if approve:
            self.tax.decide(self.store, {}, key, "accept", checked=True)
        return key

    @staticmethod
    def definition(doc):
        return proposal("概念", doc, 名称="算例", 类型="类别", 上位="", 含义="给定参数的一次模拟")

    @staticmethod
    def relation(doc, label):
        return proposal("关系", doc, 名称=label, 起点="算例", 终点="模型")

    @staticmethod
    def statement(doc, label):
        return proposal("说法", doc, 主语="算例", 关系=label, 宾语="模型", 限定="工况甲", 极性="肯定")

    def visible(self, *hidden):
        allowed = {i for p in self.rows for i in p["used_ids"]} - {"M" + doc for doc in hidden}
        state = self.tax.state(ActiveDefinitions(self.store, allowed), {})
        return {v["id"]: v for v in state["active"]}

    def test_same_evidence_can_have_another_active_witness(self):
        replacement = self.add(self.definition("复算"), approve=False)
        first = self.add(self.statement("复算", "采用"))
        second = self.add(self.statement("复算", "验证"))
        self.tax.decide(self.store, {}, self.check, "retire")
        current = self.visible("原定义")
        self.assertIn(self.original, current)
        self.assertEqual(current[self.original]["refreshed_from"], replacement)
        self.assertIn(first, current)
        self.assertNotIn(second, current)
        self.assertNotIn(self.check, current)
        self.tax.decide(self.store, {}, first, "retire")
        self.assertNotIn(self.original, self.visible("原定义"))

    def test_invalid_parent_candidate_does_not_discard_a_valid_relation(self):
        # 甲的引文对类别缩写有歧义。乙可以印证原定义，丙是独立关系的唯一替代出处。
        text = "试验（简称算例）和工况（简称算例）。"
        self.add(self.definition("甲"), approve=False, quote=text)
        self.add(self.statement("甲", "验证"), quote=text)
        good = self.add(self.definition("乙"), approve=False)
        self.add(self.statement("乙", "验证"))
        rel = self.add(self.relation("丙", "采用"), approve=False)
        self.add(self.statement("丙", "采用"))
        current = self.visible("原定义", "原关系")
        self.assertEqual(current[self.original]["refreshed_from"], good)
        self.assertIn(self.use, current)
        self.assertEqual(current[self.use]["refreshed_from"], rel)
        self.assertNotIn(self.use, self.visible("原定义", "原关系", "乙"))

    def test_witnesses_must_agree_on_the_whole_set_of_owners(self):
        self.add(self.definition("复算"), approve=False)
        mismatched = self.statement("复算", "采用")
        mismatched["used_ids"] = ["M另一条"]
        self.add(mismatched)
        self.add(self.statement("复算", "验证"))
        self.assertNotIn(self.original, self.visible("原定义"))
