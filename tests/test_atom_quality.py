"""合成材料与指定模型回复。只测试 Q 的交接和预警，不评测模型判断力。"""
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document, from_example
from formation.atom_structure import build_atom_candidates
from tests.test_analyzer_offline import batch, candidate


class AtomQualityTest(unittest.TestCase):
    def review(self, question, source, draft, final):
        model = Mock(side_effect=[draft, final])
        report = analyze(question, source, model=model)
        self.assertEqual(model.call_count, 2)
        first, second = (call.args[1] for call in model.call_args_list)
        self.assertEqual(set(first), {"本次问题", "必要前文", "本轮消息"})
        self.assertEqual(second, {**first, "初稿": draft})
        handoff = build_atom_candidates(report)
        self.assertFalse(handoff["允许直接写入"])
        return report["Q"]["原件对照"], handoff

    def test_restore_endpoint_note_and_remove_unrelated_storage(self):
        title = "恒温下比较快充与常规充电。"
        table = "前 100 次循环，两组容量保持率未见显著差异。"
        note = "本试验没有跟踪至寿命终点。"
        other = "低温储存另设一组。"
        source = from_document("丙", 2, {"表题": title, "表2": table, "表注": note, "附录": other})
        draft = batch(candidate("两组寿命相等。", ("D2", table)), candidate(other, ("D4", other)))
        final = batch(candidate("恒温下，快充与常规充电组前 100 次循环的容量保持率未见显著差异。",
                                ("D1", title), ("D2", table)), candidate(note, ("D3", note)))
        rows, handoff = self.review("快充会影响寿命吗？", source, draft, final)
        # “未见显著差异”在初稿被扩大成“相等”，先挂起，修订后才可交接。
        self.assertEqual([r["初稿待复核"] for r in rows], [[], [], [], [2]])
        self.assertEqual(rows[1]["初稿挂起或待澄清"], [1])
        self.assertEqual([r["复核稿待复核"] for r in rows], [[1], [1], [2], []])
        self.assertEqual([c["完整陈述"] for c in handoff["候选"]],
                         [c["完整陈述"] for c in final["候选"]])
        self.assertEqual(handoff["候选"][1]["原话依据"][0]["位置"], "表注")

    def test_empty_draft_multiple_quotes_and_multiple_claims_same_passage(self):
        a, b, c = "适用于稳态。", "需要等温边界。", "没有研究瞬态。"
        source = from_document("理论说明", 1, {"适用条件": a + b + c, "致谢": "感谢同事。"})
        final = batch(candidate("稳态下需要等温边界。", ("D1", a), ("D1", b)),
                      candidate(c, ("D1", c)))
        rows, handoff = self.review("推导有哪些限制？", source, batch(), final)
        self.assertEqual([r["复核稿待复核"] for r in rows], [[1, 2], []])
        self.assertEqual(len(handoff["候选"]), 2)
        self.assertFalse(handoff["需补证"])

    def test_n09_literal_reversal_held_separately_from_other_conclusion(self):
        a, b = "样品没有破裂。", "试验中未观察到分离。"
        source = from_document("试验", 1, {"一": a, "二": b})
        wrong = candidate("样品已经破裂。", ("D1", a))
        final = batch(wrong, candidate(b, ("D2", b)))
        rows, handoff = self.review("试验观察到什么？", source, batch(wrong), final)
        self.assertEqual(rows[0]["初稿挂起或待澄清"], [1])
        self.assertEqual(rows[0]["复核稿挂起或待澄清"], [1])
        self.assertEqual(rows[0]["复核稿待复核"], [])
        self.assertIn("否定", handoff["挂起"][0]["疑点"][0])
        self.assertEqual([c["序号"] for c in handoff["候选"]], [2])

    def test_n14_unquoted_name_mapping_and_repaired_citations(self):
        prior, current = "第一台为甲设备，第二台为乙设备。", "第二台已经移走。"
        source = from_example("试验", {
            "必要前文": [{"消息号": "H", "发言人": "甲", "原话": prior}],
            "本轮消息": [{"消息号": "M", "发言人": "乙", "原话": current}]
        }, human_ids={"H", "M"})
        bad = batch(candidate("乙设备已移走。", ("M", current)))
        rows, handoff = self.review("哪一台移走了？", source, batch(), bad)
        self.assertEqual([r["消息号"] for r in rows], ["M"])
        self.assertFalse(handoff["候选"])
        self.assertIn("对应关系", handoff["挂起"][0]["疑点"][0])
        fixed = batch(candidate("乙设备已移走。", ("H", "第二台为乙设备。"), ("M", current)))
        rows, handoff = self.review("哪一台移走了？", source, bad, fixed)
        self.assertEqual(rows[0]["复核稿待复核"], [1])
        self.assertEqual([r["消息号"] for r in handoff["候选"][0]["原话依据"]], ["H", "M"])

    def test_unresolved_reference_and_unsupported_quote(self):
        source = from_document("叶片", 1, {"两种工况": "甲和乙分别试算。", "附注": "它出现分离。"})
        question = {"消息号": ["D1", "D2"], "问题": "出现分离的是哪种工况？"}
        final = batch(candidate("甲工况出现分离。", ("D2", "甲出现分离。")))
        final["待澄清"].append(question)
        rows, handoff = self.review("哪种工况出现分离？", source, batch(), final)
        self.assertFalse(handoff["候选"])
        self.assertTrue(handoff["挂起"])
        self.assertEqual([r["澄清问题"] for r in rows], [[1], [1]])
        self.assertEqual(handoff["待澄清"], [question])

    def test_reference_alone_cannot_establish_meaning(self):
        text = "两组的差异未达到统计显著。"
        source = from_document("附表", 1, {"正文": text})
        wrong = batch(candidate("两组完全相等。", ("D1", text)))
        rows, handoff = self.review("能认为两组相等吗？", source, wrong, wrong)
        # 保留旧故障的相同输入。即使两稿都错、引用能定位，也须拦下。
        self.assertEqual(rows[0]["复核稿待复核"], [])
        self.assertEqual(rows[0]["复核稿挂起或待澄清"], [1])
        self.assertFalse(handoff["候选"])
        self.assertIn("相等", handoff["挂起"][0]["疑点"][0])


if __name__ == "__main__":
    unittest.main()
