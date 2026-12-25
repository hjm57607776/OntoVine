"""04 检索范围与模型核对分开验收。虚构短材料，模型均为模拟回调。"""
from copy import deepcopy
from unittest.mock import patch, Mock
import unittest

from formation.organizer_compare import compare_memories, _find, _terms, _visible
from formation.recall_filter import note_of
from team_memory import retrieval
from tests.test_organizer_compare import existing, handoff


def old(i, text, **fields):
    return existing(text, key=f"K{i}", name=f"旧记录{i}", **fields)


def atom(text):
    return {"来源": {"材料编号": "新材料", "版本": 3},
            "完整陈述": text, "原话依据": [{"摘句": text}]}


class RecallFilterTest(unittest.TestCase):
    def test_local_bge_rephrasing_and_common_word(self):
        query = "通道里的速度沿高度怎么求平均？"
        current = atom("希望从中心峰值换算。")
        hit = old(1, "平行板入口流速剖面对板间距积分后除以板间距，得到截面均速。")
        self.assertFalse(_terms(query+current["完整陈述"]) & _terms(hit["完整陈述"]))
        noise = [old(i, f"第 {i} 组电池的平均容量保持率随温度升高而下降。") for i in range(2,101)]
        rows = noise + [old(101, query, 可读=False), old(102, query, 当前版本=2)]
        for expected, extra in [(["K1"], [hit]), ([], [])]:
            found, warning = _find(query, current, _visible(rows + extra), None)
            if "向量检索未就绪" in warning:
                self.skipTest("本机未配置离线 BGE，另测降级")
            self.assertEqual(found, expected)
            self.assertFalse(warning)

    def test_explicit_reference_and_version_bound_dependencies_survive_zero(self):
        refs = [dict(编号=f"K{i}", 版本=1) for i in (2,3,4,5)]
        visible = [old(1, "仅支持部分功能。", 限制=refs),
                   old(2,"条件原文。"), old(3,"无权资料。", 可读=False),
                   old(4,"过期资料。", version=2), old(5,"已撤销资料。", 有效=False)]
        sample = handoff("说明", "这次更正明确指向 K1。")
        model = Mock(return_value={"判定": 0, "理由": "需核实", "旧错已证实": False})
        out = compare_memories("核查更正", [sample], existing=visible,
                               policy={"limit":0}, recall=lambda *_:["K4","K5"], model=model)
        self.assertEqual([r["编号"] for r in out["旧记录"]], ["K1","K2"])
        self.assertEqual(out["检索"][0]["旧库范围"]["强制数"], 2)
        self.assertEqual(model.call_count, 2)
        for marker in ("需联读", "K3", "K4", "K5", "已撤销资料"):
            self.assertNotIn(marker, str(model.call_args_list))
        self.assertTrue(out["旧记录"][0]["需补查"])
        self.assertIn("请勿单独采用", out["检索"][0]["说明"])
        for key in ("K3","K4","K5"):
            self.assertNotIn(key,str(out))

    def test_unknown_conditions_warn_even_without_truncation(self):
        main = old(1,"规则原文。",限制=[dict(编号="K7",版本=1)])
        for changes in ({"当前版本":2},{"可读":False},{"version":2},{"有效":False}):
            row = old(7,"条件机密。",**changes)
            result = compare_memories("核查 K1",[handoff("材料","复核。")],
                                      existing=[main,row],recall=lambda *_:[])
            self.assertEqual(result["筛选汇总"]["截断数"],0)
            self.assertTrue(result["筛选汇总"]["需补查"])
            self.assertTrue(result["旧记录"][0]["需补查"])
            self.assertNotIn("条件机密",str(result))
            self.assertNotIn("K7",str(result))
            hits, warning = _find("核查 K1",atom("复核。"),_visible([main,row]),lambda *_:[])
            self.assertEqual(hits,["K1"])
            self.assertIn("请勿单独采用",warning)

    def test_note_in_old_document_follows_host_record_after_cutoff(self):
        body = existing("支持这项功能。", name="说明书")
        limit = existing("只适用于本地材料。",key="K2", name="说明书",
                         原话依据=[{"摘句":"只适用于本地材料。","位置":"表1 表注"}])
        other = dict(limit, 编号="K3",来源={"材料编号":"说明书","版本":2})
        out = compare_memories("能否使用", [handoff("记录","需要检查功能。")],
                               existing=[body,limit,other], policy={"limit":1},
                               recall=lambda *_:["K1"])
        self.assertEqual(out["检索"][0]["旧编号"],["K1","K2"])
        self.assertEqual(out["检索"][0]["旧库范围"]["强制数"],1)
        self.assertIn("同一表注或脚注",out["对照"][1]["匹配线索"])

    def test_direct_notes_in_both_orders_even_when_ordinary_pairs_disabled(self):
        for head, foot in (("第 2 页 表 1", "第2页表1 表注"),
                           ("推导 1","推导 1 注"),("第 3 页","第 3 页脚注")):
            packet = handoff("报告","观测结果。","仪器只覆盖一段时间。","别处的脚注。")
            rows = packet["候选"]
            for row, place in zip(rows, [head,foot,"另一页脚注"]):
                row["原话依据"][0]["位置"] = place
            for _ in range(2):
                out = compare_memories("观测到什么", [packet], policy={"batch_limit":0})
                pair, = out["对照"]
                self.assertIn("同一表注或脚注", pair["匹配线索"])
                self.assertTrue(pair["待核"])
                refs = {row["完整陈述"]: row for row in out["原子"]}
                note, main = refs["仪器只覆盖一段时间。"], refs["观测结果。"]
                self.assertTrue(note_of(note, main))
                self.assertFalse(note_of(main, note))
                self.assertFalse(note_of(note, dict(main, 来源={"材料编号":"报告","版本":2})))
                packet["候选"].reverse()

    def test_one_experiments_note_is_not_automatically_anothers_exception(self):
        alpha = handoff("甲","试验甲出现局部振动。","试验甲的两组采用不同转速。")
        beta = handoff("乙","试验乙两组均未发生密封故障。")
        for row, place in zip(alpha["候选"], ["表3","表3表注"]):
            row["原话依据"][0]["位置"] = place
        with patch("team_memory.retrieval.dense_scores",return_value={}):
            report = compare_memories("两份试验有何发现？", [alpha,beta])
        found = {(r["旧编号"],r["新编号"]) for r in report["对照"]}
        self.assertIn(("A1","A2"),found)
        self.assertNotIn(("A2","A3"),found)

    def test_denial_or_timing_changes_keep_a_comparison_slot(self):
        for difference in ("设备不允许联网读写。","设备 2023 年允许联网读写。"):
            docs = [old(i,"设备允许联网读写。") for i in range(1,15)]
            docs.append(old(15, difference))
            out = compare_memories("当前规则", [handoff("更新","设备允许联网读写。")],
                                   existing=docs, policy={"window":2,"limit":3},
                                   recall=lambda *_: [f"K{i}" for i in range(1,16)])
            self.assertIn("K15",out["检索"][0]["旧编号"])
            self.assertLessEqual(len(out["对照"]),3)
            self.assertTrue(out["筛选汇总"]["需补查"])
            self.assertTrue(out["检索"][0]["旧库范围"]["扩查"])
            self.assertTrue(all(r["待核"] for r in out["对照"]))

    def test_twelve_unlinked_new_inputs_limit_only_local_comparisons(self):
        # 隔离排序环境，验证编排、权限和核对预算。另有真实 BGE 集成测试。
        with patch.object(retrieval, "dense_scores", side_effect=lambda q, cards, category: dict.fromkeys(cards, 0.91)):
            self._check_twelve_unlinked_new_inputs_limit_only_local_comparisons()

    @unittest.skipUnless((retrieval.MODEL / "model_quantized.onnx").is_file(), "需要本地中文 BGE")
    def test_with_local_bge_twelve_unlinked_new_inputs_limit_only_local_comparisons(self):
        self._check_twelve_unlinked_new_inputs_limit_only_local_comparisons()

    def _check_twelve_unlinked_new_inputs_limit_only_local_comparisons(self):
        records = [handoff(f"消息{i}","用探头检测进口压力。") for i in range(12)]
        model = Mock(return_value={"判定":1, "理由":"原话相似", "旧错已证实":False})
        result = compare_memories("如何检测进口压力？", records, model=model,
                                  policy={"batch_limit":2})
        info = result["筛选汇总"]
        self.assertEqual(info["同批原组合数"],66)
        self.assertEqual(info["同批送核对数"],21)
        self.assertEqual(info["截断数"],45)
        self.assertEqual(model.call_count,21)
        self.assertEqual(len(result["原子"]),12)
        self.assertTrue(all(x["关系"] is None and x["待核"] for x in result["对照"]))

    def test_inference_does_not_participate_in_comparison(self):
        packet = handoff("材料","实测的转速下降。","注释为仅报告工况甲。")
        baseline = compare_memories("转速如何？", [packet])
        annotated = deepcopy(packet)
        note = {"说明":"不能证明新叶片一定更好。","可作证据":False,
                "处理":"待复核","依据序号":[1]}
        annotated["候选"][0]["AI推断"] = note
        model, verifier = Mock(return_value={}), Mock(return_value={})
        result = compare_memories("转速如何？",[annotated],model=model,verify=verifier)
        model.assert_called_once()
        self.assertNotIn(note["说明"],str((model.call_args,verifier.call_args)))
        self.assertEqual(result["原子"][0]["AI推断"],note)
        self.assertEqual(result["原子"][0]["版本"],baseline["原子"][0]["版本"])

    def test_fallback_ignores_frequency_noise_and_reports_semantic_gap(self):
        docs = [old(i, f"电池平均容量第 {i} 批。") for i in range(10)]
        docs.append(old(20, "求截面平均速度。"))
        with patch("team_memory.retrieval.dense_scores",side_effect=OSError("不可用")):
            out = compare_memories("求平均速度", [handoff("报告","已给出截面形状。")],
                                   existing=docs)
        self.assertEqual(out["检索"][0]["旧编号"],["K20"])
        self.assertTrue(out["筛选汇总"]["需补查"])
        self.assertIn("向量检索未就绪",str(out["待核"]))

    def test_missing_boolean_is_display_only_even_with_independent_verification(self):
        packet = handoff("材料","本次只比较两个测点。","其余测点未使用。")
        correction = dict(问题="相同", 条件="可比", 结论="不相容", 指向旧版=1,
                          旧错已核实=True, 复核依据="经复核的原件")
        for code in (0, 1, 2, 3, 4, 5, 6, 8):
            answer = {"判定":code,"理由":"需要确认适用条件。"}
            result = compare_memories("适用范围", [packet], model=Mock(return_value=answer))
            pair, = result["对照"]
            self.assertEqual(pair["模型建议"],answer)
            self.assertNotIn("旧错已证实",pair["模型建议"])
            self.assertIn("漏填",pair["建议"])
            self.assertIn("漏填",str(result["待核"]))
            self.assertTrue(pair["待核"])
            self.assertFalse(pair["旧错已证实"])
            self.assertIsNone(pair["关系"])
            self.assertIsNone(pair["模型与核对一致"])
            self.assertEqual(pair["独立依据增量"],0)
        result = compare_memories("复核 K1", [handoff("报告","复核。")],
                                  existing=[old(1,"旧资料。")],verify=lambda *_:correction,
                                  model=Mock(return_value='{"判定":5,"理由":"两种情况。"}'))
        pair, = result["对照"]
        self.assertEqual(pair["模型建议"]["判定"],5)
        self.assertTrue(pair["待核"])
        self.assertFalse(pair["旧错已证实"])
        self.assertIsNone(pair["关系"])
        self.assertFalse(result["允许直接写入"])

    def test_missing_boolean_exception_rejects_corrections_and_all_other_defects(self):
        packet = handoff("材料","本次只比较两个测点。","其余测点未使用。")
        for invalid in ({"判定":7,"理由":"请求纠正。"}, {"判定":5,"理由":" "},
                        {"判定":5,"理由":1}, {"判定":5,"理由":"需核","旧错已证实":None},
                        {"判定":1,"理由":"需核","多余字段":True}, {"判定":False,"理由":"需核"},
                        {"判定":5.0,"理由":"需核"}, {"判定":9,"理由":"需核"},
                        '{"判定":7,"判定":5,"理由":"重复字段"}'):
            pair, = compare_memories("适用范围",[packet],model=Mock(return_value=invalid))["对照"]
            self.assertEqual(pair["模型建议"],{})
            self.assertTrue(pair["待核"])
            self.assertIsNone(pair["关系"])
            self.assertFalse(pair["旧错已证实"])
            self.assertIn("字段无效", pair["建议"])

    def test_invalid_policy(self):
        for policy in ({"limit":-1},{"batch_limit":False},{"min_score":float("nan")},
                       {"window":0.1},{"ignored":2}):
            with self.assertRaises(ValueError):
                compare_memories("问题",[],policy=policy)


if __name__ == "__main__":
    unittest.main()
