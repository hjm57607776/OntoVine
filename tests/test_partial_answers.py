"""仅用合成的已授权快照与本地回调，验证分问和引用边界。"""
import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import assess
from team_memory.memory_recall import retrieve, split_question
from tests.test_memory_recall import row, statement


class PartialAnswers(unittest.TestCase):
    question = "哪台设备明显振动，入口温度是多少？"

    def setUp(self):
        self.known = row("B", "设备运行记录", "乙号机明显振动，出口温度为 20 度。",
                         limits=[statement("仅在低速阶段观察。")])
        self.peer = row("A", "设备运行记录", "甲号机保持平稳，入口温度为 40 度。")

    def test_choice_is_a_question_but_a_shared_premise_is_not(self):
        for first in ("哪个样品发生破损", "请问哪一组提前结束", "哪台设备明显振动"):
            self.assertEqual(split_question(first + "，环境湿度是多少？"), [first, "环境湿度是多少"])
        self.assertEqual(split_question("不论哪个批次，环境湿度是多少？"),
                         ["不论哪个批次，环境湿度是多少"])

    def test_different_metric_and_peer_cannot_supply_a_reading(self):
        hits = retrieve(self.question, [self.known, self.peer], mode="lexical")
        self.assertEqual(hits["hits"][1]["direct_parts"], ["入口温度是多少"])
        for model in (None, Mock(return_value={"status": "answered", "selected": [1]})):
            result = answer(self.question, hits, model=model)
            self.assertEqual(result["status"], "clarify")
            self.assertIn("无法确认“入口温度”", result["answer"])
            self.assertIn("乙号机明显振动", result["answer"])
            self.assertEqual([c["kind"] for c in result["citations"]], ["claim", "limit", "claim"])
            self.assertEqual(assess("member", "qa", "read", result)["code"], "reference_only")
            for action in ("advise", "execute"):
                self.assertFalse(assess("member", "qa", action, result, authorized=True)["allowed"])

    def test_supported_quantity_and_independent_second_subject(self):
        both = row("B", "设备运行记录", "乙号机明显振动。入口温度为 20 度。")
        independent = row("C", "仓储记录", "仓库湿度为 60%。")
        for q in (self.question, "哪台设备明显振动？仓库湿度是多少？"):
            hits = retrieve(q, [both, independent], mode="lexical")
            self.assertEqual(answer(q, hits)["status"], "answered")

    def test_unreadable_incomplete_and_rejected_claims_stay_out(self):
        for bad in (dict(self.known, 可读=False), dict(self.known, refs=[]),
                    dict(self.known, status="pending")):
            hits = retrieve(self.question, [bad, self.peer], mode="lexical")
            result = answer(self.question, hits)
            self.assertEqual((result["status"], result["citations"]), ("no_evidence", []))
        reject = Mock(return_value={"status": "no_evidence", "selected": []})
        self.assertEqual(answer(self.question, [self.known], model=reject)["citations"], [])
        self.assertEqual(answer("入口温度是多少？", [self.known])["status"], "no_evidence")
