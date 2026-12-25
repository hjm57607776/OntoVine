"""离线验证 06 的程序边界。模型回答与宿主核实事实均预设，不评判语义准确率。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from formation.organizer_compare import compare_memories
from formation.organizer_ontology import propose_ontology
from formation.organizer_links import propose_links
from tests.test_experience_relations import CASES
from tests.test_organizer_compare import existing, handoff


def replay(case):
    old, new = case["旧记录"], case["新记录"]
    report = compare_memories(
        case["题名"], [handoff(new["来源"], new["原话"])],
        existing=[existing(old["原话"], name=old["来源"], version=old["版本"])],
        recall=lambda *_: ["K1"], verify=lambda *_: case["认定"])
    return propose_ontology(report)


def battery():
    evidence = handoff("乙", "乙测得快充组先达到指定容量阈值。", "乙的两组在试验前的储存温度不同。")
    other = handoff("丙", "丙未跟踪至寿命终点。")
    facts = {"问题": "相同", "条件": "收窄原范围", "结论": "范围内保留", "依据关系": "已核实同源"}
    report = compare_memories("快充是否缩短循环寿命？", [evidence, other],
                              verify=lambda a, b: facts if b["编号"] == "A2" else {})
    return propose_ontology(report)


LIMIT = {"依据编号": "A2", "目标编号": "A1", "关系": "限制", "理由": "两组温度不同，不能只归因于快充。"}


class LinkTest(unittest.TestCase):
    def test_eight_cases_and_unknown_across_stages(self):
        roles = {"独立验证": "支持", "补充知识": "解释", "补充限制": "限制", "明确纠错": "反驳"}
        for case in CASES:
            with self.subTest(case=case["题名"]):
                before = replay(case)
                original = deepcopy(before)
                result = propose_links(before)
                self.assertEqual(before, original)
                self.assertFalse(result["允许直接写入"])
                relation = case["预期"]
                self.assertEqual(result["关联待核"],
                                 ["K1", "A1"] if relation in ("明确纠错", "结论冲突") else [])
                if relation not in roles:
                    self.assertEqual(result["知识关联"], [])
                    continue
                item, = result["知识关联"]
                self.assertEqual((item["依据编号"], item["目标编号"], item["关系"]),
                                 ("A1", "K1", roles[relation]))
                self.assertEqual(item["目标版本"], case["旧记录"]["版本"])
                self.assertEqual(item["依据版本"], before["原子"][0]["版本"])
                self.assertEqual(item["独立依据增量"], int(relation == "独立验证"))
                self.assertEqual(item["处理"], "待复核")

    def test_table_note_only_limits_its_own_observation(self):
        before = battery()
        before["本体提案"] = [{"字段": "仅用于类定义"}]
        before["主控简报"] = "简报猜测"
        model = Mock(return_value=json.dumps({"知识关联": [LIMIT]}))
        result = propose_links(before, model=model)
        system, payload = model.call_args.args
        self.assertIn("主控简报", system)
        self.assertEqual(set(payload), {"问题", "对照", "原子", "旧记录"})
        self.assertEqual([a["编号"] for a in payload["原子"]], ["A1", "A2"])
        self.assertNotIn("简报猜测", str(payload))
        self.assertNotIn("仅用于类定义", str(payload))
        self.assertEqual(result["本体提案"], before["本体提案"])
        item, = result["知识关联"]
        self.assertEqual(item["原话依据"], before["原子"][1]["原话依据"])
        self.assertEqual(item["原话依据"][0]["位置"], "第2段")
        self.assertEqual(item["独立依据增量"], 0)
        self.assertEqual(result["关联待核"], [])
        self.assertTrue(result["待核"])  # 丙的比较和 05 未决仍在

    def test_limitation_can_arrive_before_the_observation(self):
        source = handoff("丙", "试验未跟踪至寿命终点。", "前 100 次循环中两组容量差异未达统计显著。")
        facts = {"方向": "反向", "问题": "相同", "条件": "收窄原范围", "结论": "范围内保留"}
        report = compare_memories("短期结果能说明什么？", [source], verify=lambda *_: facts)
        item, = propose_links(propose_ontology(report))["知识关联"]
        self.assertEqual((item["依据编号"], item["目标编号"], item["关系"]), ("A1", "A2", "限制"))

    def test_omission_reversal_extra_fields_and_duplicate_rows_hold_target(self):
        report = battery()
        bad = [[], [dict(LIMIT, 关系="支持")], [dict(LIMIT, 目标编号="A3")],
               [dict(LIMIT, 目标编号="A2", 依据编号="A1")], [dict(LIMIT, 依据编号="本体提案")],
               [dict(LIMIT, 原话依据=[{"摘句": "模型补写"}])], [LIMIT, LIMIT]]
        for reply in [*({"知识关联": x} for x in bad), '{"知识关联":[],"知识关联":[]}', "异常"]:
            with self.subTest(reply=reply):
                result = propose_links(report, model=Mock(return_value=reply))
                self.assertEqual(result["知识关联"], [])
                self.assertEqual(result["关联待核"], ["A1"])

    def test_same_source_unverified_or_incomparable_never_adds_support(self):
        for changes in ({"待核": True}, {"条件": "不同"}, {"依据关系": "未知"},
                        {"原数据": "同批"}, {"独立性依据": ""}, {"独立依据增量": 0}):
            with self.subTest(changes=changes):
                report = replay(CASES[1])
                report["对照"][0].update(changes)
                model = Mock()
                self.assertEqual(propose_links(report, model=model)["知识关联"], [])
                model.assert_not_called()

    def test_broken_references_never_enter_model(self):
        for damage in ("缺目标", "版本漂移", "重号对照", "摘句错位", "等长替换", "无位置", "假出处"):
            with self.subTest(damage=damage):
                report = battery()
                pair = report["对照"][0]
                quote = report["原子"][1]["原话依据"][0]
                if damage == "缺目标":
                    report["原子"].pop(0)
                elif damage == "版本漂移":
                    pair["旧版本"] = "另一版"
                elif damage == "重号对照":
                    report["对照"].append(pair)
                elif damage == "摘句错位":
                    quote["止"] += 1
                elif damage == "等长替换":
                    quote["摘句"] = quote["摘句"].replace("不同", "相同")
                elif damage == "无位置":
                    quote.pop("位置")
                else:
                    quote["来源类型"] = "主控简报"
                model = Mock()
                out = propose_links(report, model=model)
                self.assertEqual(out["知识关联"], [])
                self.assertGreater(len(out["待核"]), len(report["待核"]))
                model.assert_not_called()

    def test_explicit_revocation_cancels_snapshot(self):
        for change in ({"可读": False}, {"有效": False}, {"当前版本": "已换版"}, {"编号": "A1"}):
            report = replay(CASES[1])
            report["旧记录"][0].update(change)
            model = Mock()
            with self.assertRaises(ValueError):
                propose_links(report, model=model)
            model.assert_not_called()
