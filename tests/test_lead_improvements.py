"""08 离线联测。所有模型为假回调，仅检验流程、出处和权限。"""
from pathlib import Path
import unittest
from unittest.mock import Mock

from formation.analyzer import from_document
from formation.lead_workflow import run_workflow
from tests.test_analyzer_offline import batch, candidate
from tests.test_organizer_compare import existing
from tests.test_organizer_ontology import draft


QUESTION = "本版可导出哪些记录？"
BODY = {"第3页": "本版本支持本地批量导出。"}
FULL = {**BODY, "第3页脚注": "本版本只允许导出已归档的内容。"}


def doc(passages=FULL, name="手册", version=2):
    return from_document(name, version, passages)


def extract(system, payload):
    return batch(*(candidate(m["原话"], (m["消息号"], m["原话"])) for m in payload["本轮消息"]))


def unclear(system, payload):
    answer = extract(system, payload)
    if len(payload["本轮消息"]) == 1:
        answer["待澄清"].append({"问题": "需核对注释是否有限制。", "消息号": ["D1"]})
    return answer


def check(**kwargs):
    return run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=unclear, **kwargs)


class LeadImprovements(unittest.TestCase):
    def test_blind_planner_has_only_generic_format(self):
        system = (Path(__file__).parents[1] / "formation" / "lead_workflow.md").read_text(encoding="utf8")
        self.assertNotRegex(system, r"平行板|圆管|导出 CSV|容量保持率|快充|储存温度|寿命|甲|乙|丙|A[1-9]")
        self.assertIn("二维数组", system)
        self.assertIn("布尔值", system)

    def test_04_read_only_and_organizer_apply_limit_and_keep_gaps(self):
        records = [existing("旧本记录可导出。", f"K{i}", name=f"册{i}") for i in range(4)]
        hit = Mock(return_value=[r["编号"] for r in records])
        out = run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=extract, recall=hit,
                           recall_policy={"limit": 1}, existing=records)
        brief = out["简报"]
        self.assertEqual(len(out["查阅"]), 1)
        self.assertEqual(len(out["整理报告"]["旧记录"]), 1)
        self.assertEqual(brief["筛选汇总"]["策略"]["limit"], 1)
        self.assertGreater(brief["筛选汇总"]["截断数"], 0)
        self.assertTrue(brief["需补查"])
        self.assertFalse(brief["已整理"])

    def test_04_unavailable_condition_marks_only_visible_record(self):
        head = existing("当前规则。", 限制=[{"编号": "K8", "版本": 1}])
        hidden = existing("未授权的限制。", "K8", 可读=False)
        never = Mock()
        out = run_workflow("核查 K1", {}, existing=[head, hidden], recall=lambda *_: [],
                           supplement=never, recall_policy={"limit": 0}, budget=0)
        never.assert_not_called()
        self.assertEqual(out["简报"]["待补查旧记录"], ["K1"])
        self.assertTrue(out["简报"]["需补查"])
        self.assertNotIn("K8", str(out))
        self.assertNotIn("未授权的限制", str(out))

    def test_05_partial_hold_keeps_usable_proposals_without_publishing(self):
        plan = draft("记录", "文件")
        plan["概念"][1]["上位"] = "未声明类别"
        out = run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=extract,
                           ontology_model=Mock(return_value=plan))
        self.assertEqual(out["轨迹"][-3]["状态"], "部分暂停")
        self.assertEqual(out["简报"]["本体隔离数"], 1)
        self.assertEqual(out["简报"]["本体状态"], "部分暂停")
        self.assertEqual(len(out["整理报告"]["本体提案"]), 1)
        self.assertTrue(out["简报"]["草稿已交回"])
        self.assertFalse(out["简报"]["已整理"] or out["简报"]["允许直接采用"])

    def test_06_discovery_never_promotes_unconfirmed_links(self):
        suggestion = {"依据编号": "A2", "目标编号": "A1", "关系": "限制", "理由": "有使用范围。"}
        for proposals in ([], [suggestion]):
            with self.subTest(proposals=proposals):
                model = Mock(return_value={"知识关联": proposals})
                out = run_workflow(QUESTION, {"书": doc()}, analyzer_model=extract, links_model=model)
                brief = out["简报"]
                model.assert_called_once()
                self.assertEqual(brief["已核关联数"], 0)
                self.assertEqual(brief["关联提案数"], len(proposals))
                self.assertEqual(brief["待核原话数"], 1-len(proposals))
                self.assertEqual(brief["不可单独使用"], ["A1"])
                self.assertTrue(brief["待核数"])
                self.assertEqual(brief["本体状态"], "暂停")
                self.assertEqual(brief["模型调用"], 3)
                self.assertFalse(brief["已整理"] or brief["允许直接采用"] or out["允许直接写入"])
                self.assertTrue(brief["草稿已交回"])
        never = Mock()
        disabled = run_workflow(QUESTION, {"书": doc()}, analyzer_model=extract,
                                discover_links=False, links_model=never)
        never.assert_not_called()
        self.assertFalse(disabled["整理报告"]["发现关联"])

    def test_07_stale_target_stops_after_06_with_report_intact(self):
        options = dict(analyzer_model=extract, existing=[existing("旧记录可导出。")],
                       recall=lambda *_: ["K1"])
        ok = run_workflow(QUESTION, {"书": doc(BODY)}, target_versions={"K1": 1}, **options)
        self.assertTrue(ok["简报"]["草稿已交回"])
        out = run_workflow(QUESTION, {"书": doc(BODY)}, target_versions={"K1": 2}, **options)
        self.assertFalse(out["简报"]["草稿已交回"])
        self.assertEqual(out["轨迹"][-1]["状态"], "暂停")
        self.assertIn("知识关联", out["整理报告"])

    def test_07_empty_draft_is_never_finished(self):
        out = run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=extract,
                           composite_model=lambda *_: {"结论顺序": [], "暂缓": ["A1"]})
        self.assertTrue(out["简报"]["草稿已交回"])
        self.assertFalse(out["简报"]["已整理"])
        self.assertEqual(out["简报"]["暂缓"], ["A1"])
        self.assertEqual(out["简报"]["草稿状态"], "暂缓")

    def test_08_once_with_authorized_extension_clear_context_and_budget(self):
        authorized = Mock(return_value=doc())
        analyzer = Mock(side_effect=unclear)
        out = run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=analyzer, budget=4,
                           supplement=authorized, organize=False)
        authorized.assert_called_once_with("书", {"材料编号": "手册", "版本": 2})
        self.assertEqual(out["简报"]["模型调用"], 4)
        self.assertEqual(out["补查"]["状态"], "已补充")
        self.assertEqual(len(out["补查"]["初次分析"]["候选"]), 1)
        self.assertEqual(len(out["分析批次"][0]["候选"]), 2)
        self.assertEqual(out["分析批次"][0]["候选"][1]["原话依据"][0]["位置"], "第3页脚注")
        self.assertEqual(out["简报"]["分析缺口"], {})
        self.assertFalse(out["待核"])
        for call in analyzer.call_args_list[2:]:
            self.assertNotIn("需核对注释", str(call.args[1]))
            self.assertNotIn("整理报告", str(call.args[1]))

    def test_08_no_access_changed_material_and_no_budget_keep_original(self):
        for source in [None, doc(BODY), doc(version=3), doc(name="别册"), doc({**FULL, "第3页": "换句。"})]:
            with self.subTest(source=source):
                host = Mock(return_value=source)
                out = check(supplement=host)
                host.assert_called_once()
                self.assertEqual(out["补查"]["状态"], "未补充")
                self.assertEqual(out["简报"]["模型调用"], 2)
                self.assertEqual(out["简报"]["分析缺口"], {"书": {"待澄清": 1}})
                self.assertTrue(out["简报"]["需补查"])
                self.assertEqual(out["复合草稿"]["结论"][0]["完整陈述"], BODY["第3页"])
        never = Mock()
        self.assertIn("预算", check(budget=3, supplement=never)["补查"]["原因"])
        prior = check(budget=4, supplement=never, ontology_model=lambda *_: draft())
        self.assertEqual(prior["简报"]["本体状态"], "完成")
        self.assertEqual(prior["简报"]["待核数"], 1)
        never.assert_not_called()
        self.assertIn("未配置", check()["补查"]["原因"])
        denied = check(supplement=Mock(side_effect=PermissionError("不得转发该段正文")))
        self.assertNotIn("不得转发", str(denied))

    def test_08_no_progress_or_losing_original_never_loops(self):
        for action in ("丢弃判断", "没有新增引用", "仍待澄清"):
            def worker(system, payload):
                answer = unclear(system, payload)
                if len(payload["本轮消息"]) > 1:
                    if action == "仍待澄清":
                        answer["待澄清"].append({"问题": "还有别的条件吗？", "消息号": ["D1"]})
                    else:
                        answer["候选"].pop(0 if action == "丢弃判断" else 1)
                return answer
            authorized = Mock(return_value=doc())
            out = run_workflow(QUESTION, {"书": doc(BODY)}, analyzer_model=worker, supplement=authorized)
            authorized.assert_called_once()
            self.assertEqual(out["简报"]["模型调用"], 4)
            self.assertEqual(out["补查"]["状态"], "未补充")
            self.assertEqual(out["分析批次"], [out["补查"]["初次分析"]])
            self.assertTrue(out["简报"]["需补查"])
