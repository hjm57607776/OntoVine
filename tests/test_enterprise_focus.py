"""Local protocol and safety checks. No network requests or benchmark answers."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import assess, matched_scope
from team_memory.memory_synthesis import interpret
from team_memory.memory_hub import MemoryHub
from tests.test_memory_answer import manual, atom, card


def rows():
    a = manual()
    a["refs"].append({**a["refs"][0], "位置": "表 1"})
    b = card("M-14", a["question"], "离线导出的 CSV 默认使用逗号分隔。", "产品手册", "第 4 页")
    b["limits"].append(atom("自定义分隔符仅用于高级模式。", "产品手册", "第 4 页注"))
    return [a, b]


def votes(*needed):
    return {"verdicts": [dict(i=i, supported=True, needed=b) for i,b in enumerate(needed, 1)]}


class EnterpriseFocus(TestCase):
    def setUp(self):
        self.q = "支持离线导出 CSV 吗？"
        self.result = answer(self.q, rows())
        self.lines = [
            dict(text="产品 2.2 版支持离线导出 CSV。", refs=[1,2]),
            dict(text="只限本地已有记录。", refs=[3]),
            dict(text="默认使用逗号分隔。", refs=[4]),
            dict(text="自定义分隔符仅用于高级模式。", refs=[5])]

    def present(self, review, *, lines=None):
        return interpret(self.q, self.result, lambda *_: dict(sentences=lines or self.lines),
                         verify=lambda *_: review)

    def test_only_display_changes_and_all_citations_survive(self):
        baseline = deepcopy(self.result)
        r = self.present(votes(True, False, False, False))
        self.assertEqual(self.result, baseline)
        self.assertEqual(r["primary_refs"], [1,2,3])
        self.assertEqual(r["detail_refs"], [4,5])
        self.assertIn("本地",r["text"])
        self.assertNotIn("分隔",r["text"])
        self.assertIn("高级",r["details"])

    def test_mixed_sentence_pulls_in_dependent_limit(self):
        lines = [self.lines[0], dict(text="限本地已有记录，默认使用逗号分隔。", refs=[3,4]), self.lines[3]]
        r = self.present(votes(True, False, False),lines=lines)
        self.assertNotIn("details",r)
        self.assertIn("高级",r["text"])

    def test_standalone_limit_can_be_the_entire_answer(self):
        self.q = "自定义分隔符在哪个模式下可用？"
        r = self.present(votes(True,False,False,False),lines=self.lines[-1:]+self.lines[:-1])
        self.assertEqual(r["text"],"自定义分隔符仅用于高级模式。[5]")
        self.assertEqual(r["detail_refs"],[1,2,3,4])

    def test_failed_check_for_hidden_sentence_still_blocks_display(self):
        review = votes(True,True,False,False)
        review["verdicts"][-1]["supported"] = False
        self.assertEqual(self.present(review), {"state":"unverified"})
        self.assertEqual(self.present(votes(True,True,False),lines=self.lines[:-1]),{"state":"incomplete"})
        self.lines[-1]["text"] = "高级模式要求 9.1 版。"
        self.assertEqual(self.present(votes(True,True,False,False)),{"state":"invalid"})

    def test_bad_flags_invalid_or_full_display(self):
        review = votes(True,True,False,False)
        review["verdicts"][0].pop("needed")
        self.assertEqual(self.present(review),{"state":"unverified"})
        self.assertEqual(self.present(votes(True,True,False,1)),{"state":"unverified"})
        for v in review["verdicts"]:
            v.pop("needed", None)
        for flags in (review,votes(False,True,False,False)):
            r=self.present(flags)
            self.assertNotIn("details",r)
            self.assertIn("高级",r["text"])
        r=interpret(self.q,self.result,lambda *_: dict(sentences=self.lines))
        self.assertIn("高级",r["text"])

    def test_clarification_never_hidden(self):
        self.result["status"] = "clarify"
        review = votes(True,False,False,False)
        self.assertEqual(self.present(review),{"state":"incomplete"})
        self.lines[0]["text"] = "你用的是产品 2.2 版吗？"
        self.assertIn("？",self.present(review)["text"])

    def test_real_ask_path_needs_no_extra_model_call(self):
        port = Mock(side_effect=[dict(status="answered",selected=[1]),
                                 dict(sentences=self.lines),votes(True,True,False,False)])
        port.name = "local-test"
        with TemporaryDirectory() as tmp:
            hub = MemoryHub(Path(tmp)/"trial.db","member",model_port=port)
            r = hub._ask("team",dict(question=self.q, select=True, interpret=True),rows())
        self.assertEqual(port.call_count,3)
        self.assertEqual(len(port.call_args.args[1]["draft"]),4)
        self.assertEqual(len(r["citations"]),5)
        self.assertIn("高级", r["answer"])
        self.assertNotIn("高级", r["interpretation"]["text"])
        self.assertIn("高级", r["interpretation"]["details"])


class ScopeRecognition(TestCase):
    def record(self, question, claim, ident="sample"):
        return card(ident, question, claim, "独立资料", "A")

    def test_workflow_with_later_threshold_is_not_a_branch(self):
        q = "怎样检验样品的干燥程度？"
        for text in ("先称量样品，然后加热。复称的质量变化低于 3% 时记录结果。",
                     "首先称量样品，随后烘干，记录质量变化为 2% 的试样。",
                     "第一步称量样品，第二步按照比例为 1/3 的设置烘干。"):
            with self.subTest(text=text):
                r = answer(q,[self.record(q,text)])
                self.assertEqual(r["status"],"answered")
                self.assertIn(text,r["answer"])
                self.assertIsNone(matched_scope(text,r))
                self.assertFalse(assess("member", "calculation", "advise",r,
                                       authorized=True,scope_id=matched_scope(text,r))["allowed"])

    def test_definition_is_not_a_selected_condition(self):
        q = "示例函数的线性近似是什么？"
        for text in ("示例函数为 h(t)=2/(1+t)，线性近似为 2-2t。",
                     "定义 G(u)=3+u，线性近似为 3+u。",
                     "h(t)=3*t，线性近似为 3*t。"):
            with self.subTest(text=text):
                r = answer(q,[self.record(q,text)])
                self.assertEqual(r["status"],"answered")
                self.assertIsNone(matched_scope(text,r))
                self.assertEqual(r["citations"][0]["摘句"],text)

    def test_explicit_conditional_numeric_rules_still_require_scope(self):
        q = "调整系数是多少？"
        for text in ("当 g(t)=0 时，调整系数为 1/3。","若函数为 h(t)=1，调整系数为 1/2。",
                     "低温工况，调整系数为 1/3。"):
            with self.subTest(text=text):
                r = answer(q,[self.record(q,text)])
                self.assertEqual(r["status"],"clarify")
                self.assertIsNone(matched_scope(q,r))

    def test_multiple_branches_can_be_compared_but_not_chosen_by_comparison(self):
        q = "调整系数怎么选？"
        data = [self.record(q,"低温工况，调整系数为 1/3。","c"),
                self.record(q,"高温工况，调整系数为 1/2。","h")]
        self.assertEqual(answer(q,data)["status"],"clarify")
        comparison = "比较不同工况下的调整系数。"
        compare = answer(comparison,data)
        self.assertEqual(compare["status"],"answered")
        self.assertEqual(len(compare["citations"]),2)
        self.assertIsNone(matched_scope(comparison,compare))
        specific = "高温工况，调整系数怎么选？"
        self.assertEqual(matched_scope(specific, answer(specific,data)),"h")

    def test_no_override_of_model_clarification(self):
        q = "怎样测量样品质量？"
        sample = self.record(q,"先预热，再称量样品，质量变化低于 2% 时记录结果。")
        r = answer(q,[sample],model=lambda *_: dict(status="clarify",selected=[1]))
        self.assertEqual((r["status"],r["model_status"]),("clarify","applied"))
