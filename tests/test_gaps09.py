"""仅用合成的小句检查资料缺口提示。"""
import unittest

from reflect_bridge.gaps09 import GUIDANCE, annotation, explicit_gap


class GapTests(unittest.TestCase):
    def check_phrases(self, expected, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertIs(explicit_gap(text), expected)

    def test_written_absence(self):
        self.check_phrases(True, "通知没写夜班如何交接。", "口径尚未明确。", "附录中未单独列出成本。",
                           "手册对此不作规定。", "时限并未在附件中写明。", "此项暂无相关记录。",
                           "交接时间没有明确规定。", "原文没有对应条款。", "湿度字段为空。",
                           "手册没说折扣计算规则。", "附件没有列出总工时。")

    def test_no_hit_or_question(self):
        self.check_phrases(False, "", None, "本次没找到换班说明。", "目前未检索到该手册。",
                           "已查资料没有找到记录。", "是否未列出数量？", "没有写明吗", "文档可能没写。")

    def test_prohibition_or_negative_fact(self):
        self.check_phrases(False, "严禁雨天开机。", "未经许可不得入内。", "不得无记录放行。",
                           "没有发生故障。", "未记录到异常。", "并非未规定。", "数据未提高。",
                           "日志没有记录到异常。", "不是没有写。")

    def test_conditional_missing_input(self):
        self.check_phrases(False, "如果没有提供批号，请补填。", "未注明日期时，须人工复核。",
                           "未提交说明不得进入。", "缺少起始温度，无法代入。", "条件尚未满足。",
                           "未提供发票的，不予受理。")

    def test_partial_and_computable(self):
        text = "每箱装六袋，现有两箱。清单没有写总袋数。"
        self.assertTrue(explicit_gap(text))
        self.assertIn("推算", annotation({"claim": text}))
        self.assertFalse(explicit_gap("每箱六袋，两箱可按乘法求总数。"))
        self.assertLessEqual(len(GUIDANCE), 230)

    def test_only_approved_fields(self):
        phrase = "附件未写换货地址。"
        row = {"claim": "本批按时入库。", "question": phrase, "suggestion": phrase,
               "refs": [{"位置": phrase, "摘句": "已入库。"}], "pending": [{"claim": phrase}]}
        self.assertEqual("", annotation(row))
        for patch in ({"refs": [{"摘句": phrase}]}, {"limits": [{"claim": phrase}]},
                      {"explanations": [{"refs": [{"摘句": phrase}]}]}):
            note = annotation({**row, **patch})
            self.assertIn("缺项", note)
            self.assertNotIn(phrase, note)
