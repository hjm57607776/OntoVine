"""独立核对组名修饰词与持续动作的终点，不使用评测回包。"""
import unittest
from unittest.mock import Mock

from formation.organizer_ontology import _polarity_issue, propose_ontology
from tests.test_organizer_ontology import draft, incoming


def check(row, claim, *quotes):
    refs = [dict(摘句=text) for text in quotes or (claim,)]
    return _polarity_issue(row, {"A1": dict(陈述=claim, 原话依据=refs)})


class GroupComparison(unittest.TestCase):
    claim = "加热组比未加热组早3小时完成测试。"
    row = dict(主语="组别", 关系="完成", 宾语="测试", 极性="肯定",
               限定="加热组比未加热组早3小时完成。", 依据=["A1"])

    def test_keeps_comparison_and_evidence(self):
        text = self.claim.replace("3", " 3 ")
        plan = draft("组别", "测试")
        plan["关系"] = [dict(名称="完成", 起点="组别", 终点="测试", 依据=["A1"])]
        plan["说法"] = [self.row]
        out = propose_ontology(incoming(text, "完成测试的时间有何差异？"), model=Mock(return_value=plan))
        self.assertEqual(out["本体核验"]["隔离项"], [])
        self.assertEqual(out["本体核验"]["说法复核"][0]["原说法"], self.row)
        self.assertEqual(out["原子"][0]["原话依据"][0]["摘句"], text)
        self.assertFalse(out["允许直接写入"])

    def test_qualified_context(self):
        text = "记录甲只在20℃下观测到期末，" + self.claim
        row = dict(self.row, 主语="加热组", 限定="记录甲20℃下，" + self.claim)
        self.assertEqual(check(row, text), "")
        for changed in ("记录乙", "记录甲35℃下", "记录甲20℃下和30℃下", "假如记录甲20℃下"):
            self.assertTrue(check(row, text, changed + "，" + self.claim))

    def test_no_unrelated_or_reversed_predicate(self):
        for change in (dict(极性="否定"), dict(主语="未加热组"), dict(宾语="操作"), dict(关系="通过"),
                       dict(限定=""), dict(限定=self.claim.replace("早", "晚")),
                       dict(限定=self.claim.replace("小时", "天")), dict(限定=self.claim.replace("3", "5"))):
            with self.subTest(change=change):
                self.assertTrue(check(dict(self.row, **change), self.claim))
        for text in (self.claim.replace("未加热", "未冷却"), self.claim.replace("完成", "未完成"),
                     self.claim.replace("3", "4"), "若符合要求，" + self.claim, "尚未证实，" + self.claim,
                     "加热组未完成测试。", "未加热组完成测试。", "加热组完成测试。"):
            with self.subTest(text=text):
                self.assertTrue(check(self.row, self.claim, self.claim, text))
                self.assertTrue(check(self.row, text, self.claim))


class EndpointDenial(unittest.TestCase):
    row = dict(主语="项目", 关系="持续至", 宾语="年底", 极性="否定", 限定="项目甲", 依据=["A1"])
    claim = "项目甲没有持续到年底。"

    def test_duration_with_endpoint(self):
        self.assertEqual(check(self.row, self.claim, "本月统计。", self.claim), "")
        self.assertEqual(check(dict(self.row, 关系="持续到"), "项目甲未持续至年底。"), "")
        self.assertTrue(check(dict(self.row, 关系="检测至"), "项目甲没有检测到年底。"))
        self.assertTrue(check(dict(self.row, 宾语="目标"), "项目甲没有持续到目标。"))

    def test_ambiguous_denials(self):
        for text in ("项目乙没有持续到年底。", "项目甲没有持续到月底。", "项目甲没有延续到年底。",
                     "没有持续到年底。", "项目甲并非没有持续到年底。", "如果项目甲没有持续到年底。",
                     "没有证据表明，项目甲没有持续到年底。", "项目甲可能持续到年底。",
                     "项目甲持续至年底。", "项目甲已持续到年底。"):
            with self.subTest(text=text):
                self.assertTrue(check(self.row, self.claim, self.claim, text))
                self.assertTrue(check(self.row, text, self.claim))
        row = dict(self.row, 限定="部门甲的项目")
        self.assertTrue(check(row, "部门乙的项目没有持续到年底。", "项目没有持续到年底。"))
        self.assertTrue(check(row, "项目没有持续到年底。"))
        self.assertEqual(check(row, "部门甲的项目没有持续到年底。", "部门甲进行了调查。", "项目没有持续到年底。"), "")


class EmbeddedObjectDenial(unittest.TestCase):
    row = dict(主语="仪器", 关系="测量温度", 宾语="温度", 极性="否定", 限定="仪器甲", 依据=["A1"])
    claim = "仪器甲没有测量温度。"

    def test_complete_predicate_preserves_denial(self):
        plan = draft("仪器", "温度")
        plan["关系"] = [dict(名称="测量温度", 起点="仪器", 终点="温度", 依据=["A1"])]
        plan["说法"] = [self.row]
        out = propose_ontology(incoming(self.claim, "仪器甲测量了什么？"), model=Mock(return_value=plan))
        self.assertEqual(out["本体核验"]["隔离项"], [])
        statement, = out["本体核验"]["说法复核"]
        self.assertEqual(statement["原说法"], self.row)
        self.assertFalse(statement["直接等同"])
        self.assertFalse(out["允许直接写入"])

    def test_complete_predicate_is_literal(self):
        for change in (dict(极性="肯定"), dict(宾语="湿度"), dict(宾语="测量温度"),
                       dict(关系="测量温度上限"), dict(限定="仪器乙")):
            with self.subTest(change=change):
                self.assertTrue(check(dict(self.row, **change), self.claim))
        for text in ("仪器乙没有测量温度。", "没有测量温度。", "仪器甲没有测量。", "仪器甲没有测量湿度。",
                     "仪器甲没有测量温度上限。", "仪器甲测量了温度。", "仪器甲测量温度。",
                     "如果仪器甲没有测量温度。", "仪器甲并非没有测量温度。", "没有证据表明，仪器甲没有测量温度。"):
            with self.subTest(text=text):
                self.assertTrue(check(self.row, text, self.claim))
                self.assertTrue(check(self.row, self.claim, text))
        self.assertTrue(check(self.row, self.claim, self.claim, "仪器甲测量了温度。"))

    def test_context_must_identify_owner_and_keep_denial_separate(self):
        row = dict(self.row, 主语="项目", 关系="持续到年底", 宾语="年底", 限定="工厂甲的项目")
        claim = "工厂甲的项目没有持续到年底。"
        context = "工厂甲完成了首轮检查。"
        denial = "项目没有持续到年底。"
        self.assertEqual(check(row, claim, context + denial), "")
        self.assertEqual(check(row, claim, context, denial), "")
        for quote in (denial, context.replace("甲", "乙") + denial, context.replace("。", "，") + denial,
                      context + "项目持续到年底。", context + denial + "项目持续至年底。",
                      context + "项目没有持续至年底。", "工厂甲的项目持续至年底。" + denial):
            with self.subTest(quote=quote):
                self.assertTrue(check(row, claim, quote))
