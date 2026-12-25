"""04 新旧核对。回放模拟 E/Q 和整理员建议，验证交接与权限，不评价模型正确率。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

from formation.analyzer import analyze, from_document
from formation.atom_structure import build_atom_candidates
from formation.organizer_compare import compare_memories
from tests.test_analyzer_offline import batch, candidate
from tests.test_experience_relations import CASES


def handoff(name, *lines):
    passages = {f"第{i}段": line for i, line in enumerate(lines, 1)}
    source = from_document(name, 1, passages)
    response = batch(*(candidate(line, (f"D{i}", line)) for i, line in enumerate(lines, 1)))
    return build_atom_candidates(analyze("怎样解读这项观察？", source, model=Mock(
        side_effect=[response, response])))


def existing(text, key="K1", name="甲", version=1, **changes):
    row = {"编号": key, "可读": True, "版本": version, "当前版本": version,
           "完整陈述": text, "来源": {"材料编号": name, "版本": 1},
           "原话依据": [{"摘句": text, "位置": "表1"}]}
    return {**row, **changes}


class CompareTest(unittest.TestCase):
    def test_all_eight_and_unresolved_with_real_handoff(self):
        for case in CASES:
            with self.subTest(case=case["题名"]):
                before, after = case["旧记录"], case["新记录"]
                old = existing(before["原话"], name=before["来源"], version=before["版本"])
                current = handoff(after["来源"], after["原话"])
                unchanged = deepcopy((old, current))
                out = compare_memories(case["题名"], [current], existing=[old],
                                       recall=lambda q, rows: ["K1"],
                                       verify=lambda a, b: case["认定"])
                self.assertEqual((old, current), unchanged)
                pair, = out["对照"]
                self.assertEqual(pair["关系"], case["预期"])
                self.assertEqual(pair["旧版本"], before["版本"])
                self.assertEqual(pair["新版本"], out["原子"][0]["版本"])
                self.assertEqual(pair["独立依据增量"], int(case["预期"] == "独立验证"))
                self.assertEqual(out["原子"][0]["原话依据"], current["候选"][0]["原话依据"])
                self.assertFalse(out["允许直接写入"])

    def test_scope_before_recall_and_untrusted_recall_ids(self):
        old = [existing("获准", 备注="未投影"),
               existing("无权限", "K2", 可读=False),
               existing("旧版已变", "K3", 当前版本=2),
               existing("缺当前版", "K4", 当前版本=None),
               existing("证据错位", "K5", 原话依据=[{"位置":"表", "摘句":"错位", "版本":2}]),
               existing("缺明确权限", "K6", 可读=1)]
        recall = Mock(return_value=["K2", "K3", "K1", "K1", "K9"])
        model = Mock(return_value='{"判定":0,"理由":"待核","旧错已证实":false}')
        out = compare_memories("问题", [handoff("报告", "内容待核。")],
                               existing=old, recall=recall, model=model)
        self.assertEqual([r["编号"] for r in recall.call_args.args[1]], ["K1"])
        self.assertEqual([r["编号"] for r in out["旧记录"]], ["K1"])
        model.assert_called_once()
        self.assertIs(out["对照"][0]["模型与核对一致"], True)
        for doc in (*[x["完整陈述"] for x in old[1:]], "未投影"):
            self.assertNotIn(doc, str((out, recall.call_args, model.call_args)))

    def test_new_only_note_compared_and_blocked_atoms_not_sent(self):
        lines = ("乙报告快充组更早达到阈值。", "乙两组的储存温度不同。", "内部疑点。")
        current = handoff("试验乙", *lines)
        current["挂起"].append({"序号": 3, "疑点": ["模拟状态矛盾"]})
        blocked = handoff("封存材料", "未通过整份质检。")
        blocked["整份挂起"] = ["无效复核"]
        model = Mock(return_value={"判定": 4, "理由": "乙表注限制乙的解释范围。", "旧错已证实": False})
        facts = dict(问题="相同", 条件="收窄原范围", 结论="范围内保留")
        out = compare_memories("快充影响寿命吗", [current, blocked], model=model,
                               verify=lambda a, b: facts)
        model.assert_called_once()
        pair, = out["对照"]
        self.assertEqual((pair["旧编号"], pair["新编号"], pair["关系"]), ("A1", "A2", "补充限制"))
        self.assertFalse(pair["待核"])
        self.assertEqual(out["旧记录"], [])
        self.assertNotIn("内部疑点", str((out, model.call_args)))
        self.assertNotIn("封存材料", str((out, model.call_args)))
        self.assertIn("本次获准范围", out["检索"][0]["说明"])

    def test_earlier_note_can_limit_a_later_atom_only_with_verified_direction(self):
        current = handoff("乙", "乙两组的储存温度不同。", "乙报告快充组更早达到阈值。")
        facts = dict(方向="反向", 问题="相同", 条件="收窄原范围", 结论="范围内保留")
        model = Mock(return_value=dict(判定=4, 理由="温度限制该次观察的解释范围。", 旧错已证实=False))
        pending, = compare_memories("快充", [current], model=model)["对照"]
        self.assertTrue(pending["待核"])
        self.assertIsNone(pending["关系"])
        out = compare_memories("快充", [current], model=model, verify=lambda a, b: facts)
        row, = out["对照"]
        self.assertEqual((row["旧编号"], row["新编号"], row["关系"]), ("A2", "A1", "补充限制"))
        self.assertEqual(row["旧版本"], out["原子"][1]["版本"])
        self.assertEqual(model.call_args.args[1]["旧记录"]["编号"], "A2")
        self.assertFalse(row["待核"])

    def test_suggestion_cannot_prove_independence_or_correct_an_old_version(self):
        observations = [handoff(x, "试验中两组均值不同。") for x in ("甲", "乙")]
        model = Mock(return_value={"判定": 2, "理由": "另有一份文件。", "旧错已证实": False})
        independent = dict(问题="相同", 条件="可比", 结论="相同", 依据关系="已核实独立", 独立性依据="试验记录")
        for evidence in ({}, dict(independent, 原数据="同批")):
            pair, = compare_memories("观察是否重复？", observations, model=model,
                                      verify=lambda a, b: evidence)["对照"]
            self.assertTrue(pair["待核"])
            self.assertEqual(pair["独立依据增量"], 0)
            self.assertIsNone(pair["关系"])
        model.return_value = {"判定": 7, "理由": "新出现的说法更可靠。", "旧错已证实": True}
        pair, = compare_memories("复核旧版", observations, model=model,
                                  verify=lambda a,b: dict(问题="相同", 条件="可比", 结论="不相容"))["对照"]
        self.assertEqual(pair["关系"], "结论冲突")
        self.assertFalse(pair["旧错已证实"])
        self.assertTrue(pair["待核"])

    def test_model_mismatch_or_bad_json_pauses_without_overwriting_facts(self):
        batches = [handoff("报告甲", "快充组更早达到阈值。"), handoff("报告乙", "快充组更早达到阈值。")]
        facts = dict(问题="相同", 条件="可比", 结论="相同", 依据关系="已核实独立", 独立性依据="核过两份独立试验记录")
        for reply in (dict(判定=1, 理由="相同内容", 旧错已证实=False),
                      '{"判定":1,"判定":2,"理由":"错误","旧错已证实":false}',
                      dict(判定=2, 理由="相同内容", 旧错已证实=False, 允许直接写入=True)):
            row, = compare_memories("怎样解读？", batches, model=Mock(return_value=reply),
                                     verify=lambda a,b: facts)["对照"]
            self.assertEqual(row["关系"], "独立验证")
            self.assertEqual(row["独立依据增量"], 0)
            self.assertTrue(row["待核"])
            self.assertFalse(row["模型与核对一致"])

    def test_projection_reuses_local_vector_lexical_and_reference_routes(self):
        current = handoff("报告乙", "引文提到 K1 和手册丙，均值增大。")
        old = [existing("旧数据", name="第一份"),
               existing("山峰高度", "K2", name="手册丙"),
               existing("均值降低", "K3", name="第二份"),
               existing("平均数提升", "K4", name="第四份"),
               existing("无权内容", "K5", 可读=False)]
        with patch("team_memory.retrieval.dense_scores", return_value={"K1":0.1, "K2":0.1, "K3":0.2, "K4":0.9}) as dense:
            data = compare_memories("比较", [current], existing=old)
            self.assertEqual(set(dense.call_args.args[1]), {"K1", "K2", "K3", "K4"})
            self.assertEqual(set(data["检索"][0]["旧编号"]), {"K1", "K2", "K3", "K4"})
        with patch("team_memory.retrieval.dense_scores", side_effect=RuntimeError("离线故障")):
            data = compare_memories("比较", [current], existing=old)
            self.assertEqual(set(data["检索"][0]["旧编号"]), {"K1", "K2", "K3"})
            self.assertIn("向量检索未就绪", json.dumps(data["待核"], ensure_ascii=False))
