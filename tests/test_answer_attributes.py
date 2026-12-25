import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from tests.test_memory_answer import card, atom, manual


def hit(q, row):
    return dict(row, direct=True, matched_parts=[q.rstrip("？")], match="语义·主句")


class AnswerAttributes(unittest.TestCase):
    def test_same_object_is_insufficient(self):
        for obj, attr, unrelated, actual in (
            ("探头", "外壳材料", "测量温度", "外壳材料为钛合金"),
            ("清洗装置", "消毒剂", "送回实验室", "消毒剂用乙醇"),
            ("观测台", "定位协议", "可以上网", "定位协议为示例甲"),
        ):
            q = f"{obj}采用哪种{attr}？"
            row = card("A", q, obj+unrelated, attr, "1")
            check = Mock()
            out = answer(q, [hit(q, row)], model=check)
            check.assert_not_called()
            self.assertEqual((out["status"],out["citations"]), ("no_evidence",[]))
            row["limits"].append(atom(obj+actual, "附录", "2"))
            out = answer(q, [hit(q, row)])
            self.assertEqual(out["status"], "answered")
            self.assertEqual(out["citations"][-1]["摘句"], obj+actual)

    def test_unstated_property_and_later_evidence(self):
        q = "产品 2.2 版导出的 CSV 用哪种字符编码？"
        row = manual()
        self.assertEqual(answer(q,[hit(q,row)])["status"],"no_evidence")
        row["limits"].append(atom("CSV 文件未注明字符编码。","说明","2"))
        self.assertEqual(answer(q,[hit(q,row)])["status"],"no_evidence")
        row["limits"][-1] = atom("CSV 文件的编码为 UTF-8。","另一个示例的补充说明","3")
        self.assertEqual(answer(q,[hit(q,row)])["status"],"answered")

    def test_named_sample_first_still_cites_each_source(self):
        for query, first in [("样品甲和样品丙", "甲"), ("样品丙", "丙"), ("样品甲", "甲")]:
            q = f"{query}的冷却记录如何？"
            rows = [hit(q,card(k, "冷却记录", f"样品{k}的冷却记录为{v}小时。", k, "1"))
                    for v,k in enumerate("甲丙",1)]
            out = answer(q,rows)
            self.assertEqual(set(out["used_ids"]), {"甲","丙"})
            self.assertEqual(out["used_ids"][0],first)
            self.assertEqual(out["citations"][0]["材料编号"],first)
            self.assertEqual([c["n"] for c in out["citations"]],[1,2])

    def test_related_evidence_cannot_substitute_the_requested_operation(self):
        for question, wrong, right in (
            ("设施怎样报修", "周五预约参观设施。", "设施维修请拨分机 13。"),
            ("怎么报名参与测试", "只发布测试时间。", "测试报名在前台。"),
            ("样机怎么收费", "样机借用须带证件。", "样机免费试用。"),
            ("怎么租场地", "场地开放到下午。", "场地租用需出示证件。"),
            ("实验工具如何回收", "实验工具使用时要登记。", "实验工具回收须登记。"),
            ("如何补办通行证", "通行证只限本人使用。", "通行证挂失后由前台补办。"),
            ("在哪里学习拉琴", "拉琴需要预约。", "拉琴课程安排在三楼。"),
            ("观测室可以临时增加人数吗", "请预约观测室。", "观测室人数上限为五人，禁止加人。"),
            ("如何开具发票", "可以在设备上退款。", "电子发票可在前台开具。"),
            ("怎么申请退款", "可以申请改期。", "如需退款请联系前台。"),
        ):
            for claim, expected in ((wrong,"no_evidence"),(right,"answered")):
                with self.subTest(question=question, expected=expected):
                    out=answer(question,[hit(question, card("X",question,claim,"操作说明","1"))])
                    self.assertEqual(out["status"],expected)

    def test_temporal_phrase_does_not_become_subject(self):
        q="打印完的时候交给谁"
        out=answer(q,[hit(q,card("X","材料归档","打印完成后交给值班员。","说明","3"))])
        self.assertEqual(out["status"],"answered")
