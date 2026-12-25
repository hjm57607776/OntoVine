"""07 只读回放 01 到 07。预设模型回复，验证组织与引用，不评估真实模型。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from formation.organizer_compare import compare_memories
from formation.organizer_ontology import propose_ontology
from formation.organizer_links import propose_links
from formation.organizer_composite import compose_memory
from tests.test_organizer_compare import existing, handoff
from tests.test_organizer_links import battery, replay
from tests.test_experience_relations import CASES


class CompositeTest(unittest.TestCase):
    def test_eight_cases_and_uncertain_pairs(self):
        roles = {"重复转述": "转述", "独立验证": "支持", "补充限制": "限制", "补充知识": "解释"}
        for case in CASES:
            with self.subTest(case=case["题名"]):
                report = propose_links(replay(case))
                before = deepcopy(report)
                out = compose_memory(report, target_versions={"K1": case["旧记录"]["版本"]})
                self.assertEqual(report, before)
                draft = out["复合草稿"]
                self.assertFalse(out["允许直接写入"] or draft["允许直接写入"])
                self.assertEqual(draft["问题"], case["题名"])
                items, kind = draft["结论"], case["预期"]
                if kind in roles:
                    root, = items
                    self.assertEqual(root["编号"], "K1")
                    ref, = root[roles[kind]]
                    self.assertEqual(ref["独立依据增量"], int(kind == "独立验证"))
                    for key in ("版本", "完整陈述", "原话依据", "来源"):
                        self.assertEqual(ref[key], report["原子"][0][key])
                        self.assertEqual(root[key], report["旧记录"][0][key])
                elif kind == "不同条件":
                    self.assertEqual([i["编号"] for i in items], ["K1", "A1"])
                elif kind in ("结论冲突", "明确纠错", "全新问题"):
                    self.assertEqual(items, [])
                    self.assertEqual(draft["状态"], "暂缓")
                    self.assertIn("A1", draft["暂缓"])
                else:
                    self.assertTrue(out["待核"])
                    self.assertEqual([i["编号"] for i in items], ["A1"])
                    self.assertEqual(items[0]["支持"], [])

    def test_unrelated_search_hit_is_not_a_confirmed_target(self):
        def verify(a, b):
            if a["编号"] == "K1" or b["编号"] == "A3":
                return {"问题": "不同"}
            return {"问题": "相同", "条件": "收窄原范围", "结论": "范围内保留"}
        before = compare_memories("导出有什么要求？", [
            handoff("手册", "新版可以离线导出。", "离线导出只能读取本地记录。",
                    "在线同步需要网络。")],
            existing=[existing("测量首裂速率。")], recall=lambda *_: ["K1"], verify=verify)
        report = propose_links(propose_ontology(before))
        draft = compose_memory(report)["复合草稿"]
        main, = draft["结论"]
        self.assertEqual(main["编号"], "A1")
        self.assertEqual(main["限制"][0]["编号"], "A2")
        self.assertEqual(draft["暂缓"], ["A3"])
        self.assertNotIn("测量首裂", str(draft))
        with self.assertRaises(ValueError):
            compose_memory(report, target_versions={"K1": "过期版本"})

    def test_model_can_reorder_but_not_relocate_limits(self):
        report = propose_links(battery())
        report["本体提案"] = [{"仅作提案": "甲温度一定相同"}]
        report["主控简报"] = "猜测丙和乙一样"
        def plan(system, payload):
            self.assertIn("条件", system)
            self.assertEqual(set(payload), {"问题", "结论"})
            self.assertNotIn("甲温度一定相同", str(payload))
            self.assertNotIn("猜测丙和乙一样", str(payload))
            payload["结论"][0]["限制"].clear()
            return json.dumps({"结论顺序": ["A3", "A1"], "暂缓": []})
        out = compose_memory(report, model=plan)
        c, b = out["复合草稿"]["结论"]
        self.assertEqual((c["编号"], c["限制"]), ("A3", []))
        self.assertEqual(b["编号"], "A1")
        self.assertEqual(b["限制"][0]["原话依据"][0]["位置"], "第2段")
        self.assertNotIn("甲温度一定相同", str(out["复合草稿"]))

    def test_missing_or_changed_limit_pauses_only_affected_item(self):
        for mode in ("漏提", "关联丢失", "关联换版", "改正文"):
            with self.subTest(mode=mode):
                model = Mock(return_value={"知识关联": []}) if mode == "漏提" else None
                report = propose_links(battery(), model=model)
                if mode == "关联丢失":
                    report["知识关联"].clear()
                if mode == "关联换版":
                    report["知识关联"][0]["依据版本"] = 77
                if mode == "改正文":
                    report["原子"][1]["完整陈述"] = "两组温度相同。"
                draft = compose_memory(report)["复合草稿"]
                self.assertEqual([i["编号"] for i in draft["结论"]], ["A3"])
                self.assertEqual(draft["暂缓"], ["A1", "A2"])

    def test_different_conditions_keep_reason_in_its_own_group(self):
        def verify(a, b):
            if a["来源"] == b["来源"]:
                return {"问题": "相同", "条件": "可比", "结论": "相容", "新增内容": "解释"}
            return {"问题": "相同", "条件": "不同", "分支可并存": True}
        report = compare_memories("怎样计算截面均速？", [
            handoff("平板", "理想抛物线平板入口，均速为峰值的 2/3。"),
            handoff("圆管", "轴对称理想抛物线圆管入口，均速为峰值的 1/2。",
                    "圆管求截面均速时，越靠外的等宽圆环权重越大。")], verify=verify)
        result = compose_memory(propose_links(propose_ontology(report)))
        plate, pipe = result["复合草稿"]["结论"]
        self.assertEqual(plate["解释"], [])
        self.assertIn("2/3", plate["完整陈述"])
        self.assertIn("1/2", pipe["完整陈述"])
        self.assertIn("圆环", pipe["解释"][0]["完整陈述"])

    def test_revoke_or_expire_before_prompt(self):
        for changes in ({"可读": False}, {"当前版本": 999}, {"有效": False}):
            report = propose_links(replay(CASES[0]))
            report["旧记录"][0].update(changes)
            model = Mock()
            with self.assertRaises(ValueError):
                compose_memory(report, model=model)
            model.assert_not_called()

    def test_dangling_id_or_rewrite_does_not_replace_draft(self):
        report = propose_links(battery())
        for response in ({"结论顺序": ["A1"], "暂缓": []},
                         {"结论顺序": ["A1", "A1"], "暂缓": ["A3"]},
                         {"结论顺序": ["A1", "A3", "A7"], "暂缓": []},
                         {"结论顺序": ["A1", "A3"], "暂缓": [], "陈述": "擅自改写"}):
            draft = compose_memory(report, model=Mock(return_value=response))["复合草稿"]
            self.assertEqual(draft["结论"], [])
            self.assertEqual(draft["状态"], "暂缓")
        draft = compose_memory(report, model=Mock(return_value={
            "结论顺序": ["A3"], "暂缓": ["A1"]}))["复合草稿"]
        self.assertEqual(draft["暂缓"], ["A1"])
        self.assertEqual(draft["结论"][0]["编号"], "A3")
