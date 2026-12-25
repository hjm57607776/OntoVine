"""05 局部隔离回归。只重放构造草案，不访问模型或知识库。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from formation.organizer_ontology import propose_ontology
from tests.test_organizer_ontology import draft, incoming


def proposal():
    plan = draft("仪器", "传感器", "测量量", "温度", "校验方法")
    plan["概念"][1]["上位"] = "仪器"
    plan["概念"][3]["上位"] = "测量量"
    plan["关系"] = [dict(名称="测量", 起点="仪器", 终点="测量量", 依据=["A1"])]
    plan["说法"] = [dict(主语="传感器", 关系="测量", 宾语="温度", 限定="本次校验",
                      极性="肯定", 依据=["A1"])]
    return plan


class OntologyIsolationTests(unittest.TestCase):
    def setUp(self):
        self.data = incoming("本次校验时，传感器测量温度。", "仪器测量什么？")

    def run_plan(self, plan, data=None):
        model = Mock(return_value=plan)
        out = propose_ontology(self.data if data is None else data, model=model)
        model.assert_called_once()
        self.assertFalse(out["允许直接写入"])
        return out

    def test_local_subject_object_errors_do_not_drop_valid_subtypes(self):
        plan = proposal()
        claim = plan["说法"][0]
        plan["说法"] = [dict(claim, 主语="校验方法"), claim, dict(claim, 宾语="仪器"),
                      dict(claim, 主语="现场这台设备")]
        out = self.run_plan(plan)
        audit = out["本体核验"]
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertNotIn("暂停原因", audit)
        self.assertEqual([r["原序号"] for r in audit["隔离项"]], [1, 3, 4])
        self.assertIn("主语", audit["隔离项"][0]["原因"])
        self.assertIn("宾语", audit["隔离项"][1]["原因"])
        self.assertEqual([r["原说法"] for r in audit["说法复核"]], [claim])
        self.assertEqual(audit["统计"]["暂缓关系"], 0)

    def test_version_or_instance_blocks_only_its_own_dependents(self):
        for name, kind in [("软件 4.3 版", "类别"), ("某台探头", "实例"), ("教学材料", "类别")]:
            with self.subTest(name=name):
                plan = proposal()
                plan["概念"][0].update(名称=name, 类型=kind)
                plan["概念"][1]["上位"] = name
                plan["概念"].reverse()
                plan["关系"][0]["起点"] = name
                plan["别名"] = [dict(原词="探头", 对应="传感器", 范围="本次", 依据=["A1"])]
                audit = self.run_plan(plan)["本体核验"]
                self.assertEqual(audit["状态"], "部分暂停")
                self.assertEqual([r["类型"] for r in audit["隔离项"]], ["概念", "概念", "关系", "别名", "说法"])
                self.assertEqual(len(audit["名称复核"]), 3)
                self.assertFalse(audit["说法复核"])

    def test_missing_local_field_never_becomes_an_unconditional_claim(self):
        plan = proposal()
        del plan["说法"][0]["限定"]
        audit = self.run_plan(plan)["本体核验"]
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertIn("限定", audit["隔离项"][0]["原因"])
        self.assertEqual(audit["关系复核"][0]["处理"], "暂缓采用")
        self.assertEqual(audit["统计"]["暂缓关系"], 1)
        del plan["关系"][0]["起点"]
        audit = self.run_plan(plan)["本体核验"]
        self.assertEqual([r["类型"] for r in audit["隔离项"]], ["关系", "说法"])

    def test_negative_cannot_be_used_as_positive_relation(self):
        data = incoming("本次校验时，传感器没有测量温度。", "仪器测量什么？")
        for flag in ("肯定", "待核", None, "否定"):
            with self.subTest(flag=flag):
                plan = proposal()
                if flag is None:
                    del plan["说法"][0]["极性"]
                else:
                    plan["说法"][0]["极性"] = flag
                out = self.run_plan(plan, data)
                audit = out["本体核验"]
                if flag == "否定":
                    self.assertEqual(audit["状态"], "完成")
                    item = out["本体提案"][-1]
                    self.assertEqual(item["极性"], "否定")
                    self.assertFalse(item["可作证据"])
                    self.assertNotIn("候选表达", audit["说法复核"][0])
                    self.assertEqual(self.run_plan(plan)["本体核验"]["状态"], "部分暂停")
                else:
                    self.assertEqual(audit["状态"], "部分暂停")
                    self.assertFalse(audit["说法复核"])
                    self.assertEqual(audit["隔离项"][0]["原提案"], plan["说法"][0])

    def test_missing_extra_context_is_different_from_negating_a_claim(self):
        plan = proposal()
        row = plan["说法"][0]
        row["限定"] = "本次校验。附录没有给出更多设备参数。"
        audit = self.run_plan(plan)["本体核验"]
        self.assertEqual(audit["状态"], "完成")
        self.assertEqual(audit["说法复核"][0]["原说法"], row)
        row["限定"] += "本次校验没有测量温度。"
        self.assertEqual(self.run_plan(plan)["本体核验"]["状态"], "部分暂停")

    def test_placeholder_note_is_scoped_to_its_atom_not_sibling_or_prefix(self):
        data = deepcopy(self.data)
        data["原子"].append(dict(deepcopy(data["原子"][0]), 编号="A10"))
        plan = proposal()
        plan["说法"].append(dict(plan["说法"][0], 依据=["A10"]))
        plan["待核"] = ["A10 指明的动作没有合适谓词，上条说法仅为占位。"]
        audit = self.run_plan(plan, data)["本体核验"]
        held, = audit["隔离项"]
        self.assertEqual(held["依据"], ["A10"])
        self.assertIn("占位", held["原因"])
        self.assertEqual(audit["说法复核"][0]["原说法"]["依据"], ["A1"])
        self.assertEqual(audit["统计"]["暂缓关系"], 0)

    def test_qualitative_difference_survives_a_separate_missing_value_note(self):
        data = incoming("两台仪器的采样频率不同。", "比较两台仪器。")
        plan = draft("仪器")
        plan["关系"] = [dict(名称="采样频率不同", 起点="仪器", 终点="仪器", 依据=["A1"])]
        row = dict(主语="仪器", 宾语="仪器", 关系="采样频率不同", 限定="", 极性="肯定", 依据=["A1"])
        plan["说法"] = [row]
        for note in ("未给出具体频率值。", "没有提供具体数值"):
            row["限定"] = "两台仪器的采样频率不同；" + note
            audit = self.run_plan(plan, data)["本体核验"]
            self.assertEqual(audit["状态"], "完成")
            self.assertEqual(audit["说法复核"][0]["原说法"], row)
        for scope in ("未给出具体数值。", "没有证据表明采样频率不同；未给出具体数值。",
                      "采样频率不同；未给出具体数值，未验证差异。"):
            row["限定"] = scope
            self.assertEqual(self.run_plan(plan, data)["本体核验"]["状态"], "部分暂停")
        row["限定"] = "两台仪器的采样频率不同；未给出具体数值。"
        contrary = incoming("两台仪器的采样频率没有差异。", "比较两台仪器。")
        self.assertEqual(self.run_plan(plan, contrary)["本体核验"]["状态"], "部分暂停")

    def test_missing_value_cannot_override_the_action_of_providing_a_value(self):
        plan = proposal()
        plan["关系"][0]["名称"] = "提供"
        plan["说法"][0].update(关系="提供", 限定="传感器提供温度；未提供具体温度值。")
        audit = self.run_plan(plan)["本体核验"]
        self.assertEqual(audit["状态"], "部分暂停")

    def test_named_placeholder_holds_relation_and_only_its_dependents(self):
        plan = proposal()
        plan["关系"].append(dict(plan["关系"][0], 名称="读取"))
        plan["说法"].append(dict(plan["说法"][0], 关系="读取"))
        plan["待核"] = ["“读取”这条关系暂时借作占位，动作仍需核实。"]
        audit = self.run_plan(plan)["本体核验"]
        self.assertEqual([(h["类型"], h["原序号"]) for h in audit["隔离项"]],
                         [("关系", 2), ("说法", 2)])
        self.assertEqual(audit["说法复核"][0]["原说法"]["关系"], "测量")

    def test_negative_must_match_the_action_it_denies(self):
        data = incoming("传感器测量温度，没有记录校验方法。", "仪器测量什么？")
        plan = proposal()
        plan["说法"][0]["极性"] = "否定"
        audit = self.run_plan(plan, data)["本体核验"]
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertIn("否定未能直接对应", audit["隔离项"][0]["原因"])
        self.assertFalse(audit["说法复核"])

    def test_unsafe_inputs_stop_before_model(self):
        for changes in [dict(可读=False), dict(可见=None), dict(当前版本=7),
                        dict(完整陈述="内容已修改。"), dict(版本=None), dict(挂起=True)]:
            with self.subTest(changes=changes):
                data = deepcopy(self.data)
                data["原子"][0].update(changes)
                model = Mock()
                out = propose_ontology(data, model=model)
                model.assert_not_called()
                self.assertEqual(out["本体核验"]["状态"], "暂停")
                self.assertFalse(out["本体提案"])

    def test_unresolvable_reference_or_identity_stops_the_entire_draft(self):
        for error in ("未授权依据", "重名", "循环上位"):
            with self.subTest(error=error):
                plan = proposal()
                if error == "未授权依据":
                    plan["说法"][0]["依据"] = ["A99"]
                elif error == "重名":
                    plan["概念"].append(plan["概念"][0])
                else:
                    plan["概念"][0]["上位"] = "传感器"
                out = self.run_plan(plan)
                self.assertEqual(out["本体核验"]["状态"], "暂停")
                self.assertIn("暂停原因", out["本体核验"])
                self.assertFalse(out["本体提案"])
