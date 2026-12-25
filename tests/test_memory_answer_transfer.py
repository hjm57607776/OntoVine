"""给回答层直接传候选，分开验证召回和证据是否可以支持回答。"""
import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from tests.test_memory_answer import card


def candidate(q, claim, *, source="工单", title="车间", match="语义·主句"):
    row = card("id-" + source, title, claim, source, "第 17 行")
    return dict(row, direct=True, matched_parts=[q], match=match)


class AnswerTransfer(unittest.TestCase):
    def test_metric_requires_value_for_the_same_object_and_quantity(self):
        q = "GX-7 的实测压力是多少"
        model = Mock()
        for claim in ("GX-8 实测压力为 21 kPa。", "GX-7 的压力由受力除以面积得到。",
                      "GX-7 实测压力待测。GX-7 实测温度为 44 度。",
                      "GX-7 压力的理论参考值为 19 kPa。",
                      "GX-7 实测压力的参考值为 19 kPa。", "GX-7 未记录实测压力。"):
            with self.subTest(claim=claim):
                result = answer(q, [candidate(q, claim, title=q)], model=model)
                self.assertEqual((result["status"], result["citations"]), ("no_evidence", []))
        model.assert_not_called()
        row = candidate(q, "GX-7 实测压力为 21 kPa。")
        result = answer(q, [row])
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"][0]["摘句"], row["claim"])

    def test_revised_value_requires_revised_record(self):
        q = "校正后的实测电流是多少"
        for prefix, expected in (("原始", "no_evidence"), ("校正后", "answered")):
            row = candidate(q, prefix + "实测电流为 0.7 A。")
            self.assertEqual(answer(q, [row])["status"], expected)

    def test_time_and_comparison_cannot_use_a_shared_word(self):
        for q, claim in (("地铁出口的客流峰值在哪个时段", "出口处瞬时流量峰值为 8。"),
                         ("合唱分组和器乐比赛有什么区别", "合唱分组的规模必须小于 20 人。")):
            self.assertEqual(answer(q, [candidate(q, claim)])["status"], "no_evidence")

    def test_symbol_must_occur_in_material_and_match_as_token(self):
        q = "RT 如何定义"
        rows = [candidate(q, "RTA 表示预估返回时间。", source="流程", title=q),
                candidate(q, "RT 表示平均响应时间。", source="运维")]
        self.assertEqual(answer(q, rows)["used_ids"], ["id-运维"])

    def test_alternate_order_and_explanation_are_distinct_from_missing_scope(self):
        rows = [card("leaf", "重量折算", "低温仓的纸箱包装，净重为总重的 4/5。", "手册", "节一"),
                card("bare", "重量折算", "常温仓的纸袋包装，净重为总重的 9/10。", "手册", "节二")]
        r = answer("包装采用纸袋，常温仓净重如何折算", rows)
        self.assertEqual((r["status"], r["used_ids"]), ("answered", ["bare", "leaf"]))
        self.assertEqual(answer("常温仓净重如何折算", rows)["status"], "clarify")
        self.assertEqual(answer("常温仓按公式折算净重可以吗", rows)["status"], "clarify")
        self.assertEqual(answer("重量折算有什么条件", rows)["status"], "answered")

    def test_truncated_explanation_remains_marked_and_is_no_advice(self):
        q = "折算比例适用于哪些条件"
        row = candidate(q, "常温仓的简易包装，净重为总重的 9/10。")
        r = answer(q, {"hits": [row], "truncated": True})
        self.assertTrue(r["truncated"])
        self.assertIn("条数已达上限", r["answer"])
        self.assertEqual(r["status"], "answered")
        q = "常温仓的简易包装净重怎么折算"
        r = answer(q, {"hits": [dict(row, matched_parts=[q])], "truncated": True})
        self.assertEqual(r["status"], "clarify")

    def test_keep_competing_topic_if_it_answers_a_different_subquestion(self):
        first, second = "借书期限怎么延长", "开放时间有哪些"
        a = candidate(first, "借书期满前可申请续借。", source="借阅")
        b = candidate(first, "周一至周五开放。", source="开放", match="语义·问题", title="图书馆")
        self.assertEqual(answer(first, [a, b])["used_ids"], ["id-借阅"])
        b["matched_parts"].append(second)
        r = answer(first + "？" + second, [a, b])
        self.assertEqual((r["status"], r["used_ids"]), ("answered", ["id-借阅", "id-开放"]))
