"""Synthetic checks only. No benchmark inputs."""
from unittest import TestCase
from team_memory.memory_reason_scope import build_scope, check_scope
from tests.test_memory_reason_scope import cite, item, plan


class Recheck(TestCase):
    def test_numeric_updates(self):
        for q in ["把初值换成0.25，位置是多少？", "初始点 x₀ 换成 −3 后呢？",
                  "学习率从0.3换成0.2", "把起始值换成12毫米。", "把输入值换成-4。"]:
            with self.subTest(q=q):
                self.assertTrue(check_scope(q, [cite(1, "使用二倍关系。")], [], plan())["ok"])

    def test_model_or_object_change(self):
        for q in ["把初值换成3，同时换成另一台设备", "型号换成5", "目标函数改为常数4",
                  "把版本改成2", "把初值换成3x。", "目标函数换成5。"]:
            with self.subTest(q=q):
                self.assertFalse(check_scope(q, [cite(1, "使用二倍关系。")], [], plan())["ok"])

    def test_required_condition_survives(self):
        cs = [cite(1, "仅适用于低温。")]
        self.assertFalse(check_scope("把初值换成3。", cs, [], plan())["ok"])

    def test_repeated_observation(self):
        for text in ("读数为35", "观测值为4.7", "本次试验中测量值为3.1"):
            c = cite(1, text+"。")
            st = item(c, "说法", 主语="样本", 关系="具有", 宾语="测量值", 限定=text, 极性="肯定")
            scope = build_scope([c], [st])
            self.assertFalse(scope["conditions"])
            self.assertEqual(scope["statements"][0]["qualifier"], text)

    def test_actual_scope_kept(self):
        for label in ["温度为22", "低温", "仅在温度为22时", "型号为3"]:
            c = cite(1, "读数为35。")
            st = item(c, "说法", 主语="样本", 关系="具有", 宾语="测量值", 限定=label, 极性="肯定")
            self.assertTrue(build_scope([c], [st])["conditions"])

    def test_sample_background(self):
        for text in ("在该样本中，读数为43。", "在本次实验中，平均读数为1.6。"):
            self.assertFalse(build_scope([cite(1, text)], [])["conditions"])
        self.assertTrue(build_scope([cite(1, "在常温下，读数为43。")], [])["conditions"])

    def test_missing_field_is_not_a_prerequisite(self):
        cs = [cite(1, "取输入的两倍。"), cite(2, "报告未记录运输日期。", "limit")]
        self.assertTrue(check_scope("输入6。", cs, [], plan([1, 2]))["ok"])
        op = dict(id="x", op="abs", args=[dict(src="q", text="6")], refs=[2])
        self.assertFalse(check_scope("输入6。", cs, [], plan([1, 2], steps=[op]))["ok"])
        self.assertFalse(check_scope("输入6。", [cite(1, "报告未记录运输日期。")], [], plan())["ok"])

    def test_real_limit_not_relabeled(self):
        for text in ("报告未记录日期时必须停用。", "仅适用于本次试验。", "若超温则需先停机。",
                     "在该样本中，读数上限为43。", "未验证的版本不得使用。"):
            cs = [cite(1, "取输入的两倍。"), cite(2, text, "limit")]
            with self.subTest(text=text):
                self.assertFalse(check_scope("输入6。", cs, [], plan([1, 2]))["ok"])
