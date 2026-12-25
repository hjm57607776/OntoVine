"""Contract-only tests. No benchmark answers or production model calls."""
import unittest
from copy import deepcopy
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import assess
from team_memory.memory_recall import retrieve, split_question
from team_memory.memory_synthesis import interpret
from tests.test_memory_answer import atom, card


def source():
    return card("id-info", "光学台读数",
                "OR-3 光学台用同一时间窗内两只探头的平均照度差作记录。", "资料", "第 1 行")


METRIC = "资料记录的是平均照度差，能据此推断瞬时照度差也等于这个数值吗？"
NEW_DEVICE = "能否依据 OR-3 的平均照度差记录，推断另一台光学台也必须记录平均照度差？"


class CrossApplicationTests(unittest.TestCase):
    def test_read_only_contrast_after_factual_rejection(self):
        for question in (METRIC, NEW_DEVICE,
                         "根据 OR-3 的平均照度差记录，能据此推断 OR-6 也使用平均照度差吗？"):
            with self.subTest(question=question):
                snap=retrieve(question,[source()],mode="lexical")
                before=deepcopy(snap)
                def selector(prompt, payload):
                    self.assertIn("仅可返回这两种状态",prompt)
                    self.assertEqual(payload["question"],question)
                    self.assertEqual(len(payload["candidates"]),1)
                    return {"status":"boundary","selected":[1]}
                result=answer(question,snap,model=selector)
                self.assertEqual(result["status"],"clarify")
                self.assertTrue(result.get("boundary"))
                self.assertEqual(result["model_status"],"applied")
                self.assertEqual(result["citations"][0]["摘句"],source()["claim"])
                for task in ("research","calculation","qa"):
                    self.assertFalse(assess("member",task,"advise",result,authorized=True,scope_id="id-info")["allowed"])
                self.assertEqual(snap,before)

    def test_only_comparison_can_be_selected_and_abstention_is_respected(self):
        snap=retrieve(METRIC,[source()],mode="lexical")
        for model in (None,Mock(side_effect=ValueError("private")),
                      Mock(return_value={"status":"answered","selected":[1]}),
                      Mock(return_value={"status":"boundary","selected":[999]}),
                      Mock(return_value={"status":"no_evidence","selected":[]})):
            r=answer(METRIC,snap,model=model)
            self.assertEqual((r["status"],r["used_ids"],r["citations"]),("no_evidence",[],[]))
            self.assertNotIn("private",str(r))

    def test_missing_reading_and_missing_reference_do_not_admit_analogy(self):
        for q in ("根据平均照度差记录，能推断实测照度具体是多少吗？",
                  "OR-6 的实测照度是多少？",
                  "平均照度差的实测值呢？",
                  "根据样品称重记录，能否推断平均照度差等于这个数值吗？",
                  "由 OR-9 的平均照度差，能推断 OR-6 的光强也等于这个数值吗？"):
            with self.subTest(q=q):
                model=Mock(return_value=dict(status="boundary",selected=[1]))
                result=answer(q,retrieve(q,[source()],mode="lexical"),model=model)
                self.assertEqual((result["status"],result["citations"]),("no_evidence",[]))
                model.assert_not_called()

    def test_comparison_declines_partial_or_unreadable_evidence(self):
        s=retrieve(METRIC,[source()],mode="lexical")
        hidden=deepcopy(s)
        hidden["hits"][0]["limits"]=[dict(atom("仅适合室内。","资料","第 2 行"),可读=False)]
        for snap in [hidden,dict(s,truncated=True),dict(s,unmatched=["另一问"])]:
            model=Mock()
            out=answer(METRIC,snap,model=model)
            self.assertEqual(out["status"],"no_evidence")
            model.assert_not_called()

    def test_id_is_not_a_reading_but_negative_measurements_still_count(self):
        q = "PS-09 的实测压力是多少"
        for claim, expected in (("PS-09 的实测压力以表压为准。","no_evidence"),
                                ("PS-09 的实测压力为 -13 kPa。","answered")):
            item=card("p","传感器",claim,"采集记录","读数行")
            self.assertEqual(answer(q,[item])["status"],expected)

    def test_interpretation_still_requires_independent_review(self):
        result=answer(METRIC,retrieve(METRIC,[source()],mode="lexical"),
                      model=lambda *_:dict(status="boundary",selected=[1]))
        def generate(*_):
            return {"sentences":[{"text":s,"refs":[1]} for s in (
                "记录用的是同一时间窗内两只探头的平均照度差。",
                "仅凭平均照度差不能判断所问的瞬时照度差等于平均照度差。",
                "还需瞬时照度差和平均照度差的关系。")]}
        def rejected(*_):
            return {"verdicts":[{"i":n,"supported":n!=2} for n in (1,2,3)]}
        self.assertNotIn("text",interpret(METRIC,result,generate))
        self.assertNotIn("text",interpret(METRIC,result,generate,verify=rejected))


class QualifiedFollowupTests(unittest.TestCase):
    def test_exclusion_is_background(self):
        q="写入试验档案时，除了测量值，还要保存哪些条件？"
        self.assertEqual(split_question(q),[q[:-1]])
        self.assertEqual(len(split_question("试验温度是多少，还要保存哪些条件？")),2)
        self.assertEqual(len(split_question("除了样品号还要记录什么，另外冷库温度是多少？")),2)

    def test_procedure_keeps_context_but_not_next_subject(self):
        q="取样发现标签破损；接下来应如何处置，还能继续收样吗？"
        self.assertEqual(split_question(q),["取样发现标签破损，接下来应如何处置","还能继续收样吗"])
        self.assertEqual(len(split_question("设备是否会引起振动；接下来应如何处置？")),2)
        self.assertEqual(len(split_question("取样发现标签破损；另一个试验该如何处置？")),2)
        self.assertEqual(len(split_question("取样发现标签破损；接下来应如何处置；费用是多少？")),2)
