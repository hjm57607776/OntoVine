"""离线模拟模型，运行实际 01–08。预置语义判断，不评价模型正确率。"""
import json
from threading import Barrier, Event
import unittest
from unittest.mock import Mock, patch
from team_memory import retrieval

from formation.analyzer import from_document
from formation.lead_workflow import run_workflow


def sources():
    return {"甲": from_document("手册", 3, {"第 1 页": "本产品可离线导出。"}),
            "乙": from_document("勘注", 2, {"注释": "本产品只允许导出本地记录。"})}


def script(system, payload):
    m = payload["本轮消息"][0]
    return {"候选": [{"完整陈述": m["原话"],
                     "原话依据": [{"消息号": m["消息号"], "摘句": m["原话"]}]}],
            "待澄清": []}


def verify(a, b):
    return {"问题": "相同", "条件": "收窄原范围", "结论": "范围内保留"}


class LeadTests(unittest.TestCase):
    def test_full_chain_no_leaks_and_original_order_after_parallel_plan(self):
        # 隔离排序环境，验证编排、权限和核对预算。另有真实 BGE 集成测试。
        with patch.object(retrieval, "dense_scores", side_effect=lambda q, cards, category: dict.fromkeys(cards, 0.91)):
            self._check_full_chain_no_leaks_and_original_order_after_parallel_plan()

    @unittest.skipUnless((retrieval.MODEL / "model_quantized.onnx").is_file(), "需要本地中文 BGE")
    def test_with_local_bge_full_chain_no_leaks_and_original_order_after_parallel_plan(self):
        self._check_full_chain_no_leaks_and_original_order_after_parallel_plan()

    def _check_full_chain_no_leaks_and_original_order_after_parallel_plan(self):
        planner = Mock(return_value=json.dumps({"批次": [["乙", "甲"]], "整理": True}))
        barrier = Barrier(2, timeout=5)
        logs = []

        def worker(system, payload):
            logs.append(payload)
            if "初稿" not in payload:
                barrier.wait()
            return script(system, payload)

        onto = Mock(return_value={"概念": [], "关系": [], "别名": [], "说法": [], "待核": []})
        links = Mock(return_value={"知识关联": [{"依据编号": "A2", "目标编号": "A1",
                                            "关系": "限制", "理由": "仅限本地。"}]})
        arrange = Mock(return_value={"结论顺序": ["A1"], "暂缓": []})
        old = Mock(return_value={"判定": 4, "理由": "收窄适用范围。", "旧错已证实": False})
        x = run_workflow("能导出哪些内容？", sources(), planner=planner, analyzer_model=worker,
                         compare_model=old, verify=verify, ontology_model=onto,
                         links_model=links, composite_model=arrange, budget=9)
        self.assertEqual(x["简报"]["模型调用"], 9)
        self.assertTrue(x["简报"]["已整理"])
        self.assertFalse(x["允许直接写入"])
        self.assertEqual(x["简报"]["未完成"], [])
        self.assertEqual(x["计划"]["批次"], [["乙", "甲"]])
        self.assertEqual(set(planner.call_args.args[1]),
                         {"问题", "材料编号", "最大并行数", "允许整理", "剩余调用次数"})
        for payload in logs:
            self.assertLessEqual(set(payload), {"本次问题", "必要前文", "本轮消息", "初稿"})
            self.assertEqual(len(payload["本轮消息"]), 1)
        self.assertEqual([step["步骤"][:2] for step in x["轨迹"][-4:]], ["04", "05", "06", "07"])
        row, = x["复合草稿"]["结论"]
        self.assertEqual(row["原话依据"][0]["材料编号"], "手册")
        self.assertEqual(row["限制"][0]["原话依据"][0]["位置"], "注释")
        self.assertEqual(row["版本"], x["整理报告"]["原子"][0]["版本"])
        self.assertFalse(x["复合草稿"]["允许直接写入"])
        self.assertFalse(x["待核"])

    def test_invalid_or_expanded_plan_stops_before_execution(self):
        never = Mock()
        for groups in [[["甲"]], [["甲", "丙"]], [["甲", "甲"]], [["乙", "甲"]], [[], ["甲"], ["乙"]]]:
            with self.subTest(groups=groups):
                p = Mock(return_value={"批次": groups, "整理": False})
                result = run_workflow("问题", sources(), max_workers=1, planner=p, analyzer_model=never)
                self.assertIsNone(result["计划"])
        for raw in [{"批次": [["甲", "乙"]], "整理": True},
                    {"批次": [["甲", "乙"]], "整理": False, "操作": "发布"},
                    '{"批次":[["甲","乙"]],"整理":true,"整理":false}']:
            p = Mock(return_value=raw)
            x = run_workflow("问题", sources(), organize=False, planner=p, analyzer_model=never)
            self.assertIsNone(x["计划"])
            self.assertEqual(x["简报"]["模型调用"], 1)
        never.assert_not_called()

    def test_queries_only_use_visible_current_records_no_models(self):
        base = {"编号": "K1", "版本": 1, "当前版本": 1, "可读": True,
                "来源": {"材料编号": "手册", "版本": 3}, "完整陈述": "可以导出。",
                "原话依据": [{"位置": "第 1 页", "摘句": "可以导出。"}]}
        pool = [base, dict(base, 编号="K2", 可读=False), dict(base, 编号="K3", 当前版本=2)]
        recall = Mock(return_value=["K3", "K2", "K1"])
        never = Mock()
        x = run_workflow("导出", {}, recall=recall, existing=pool, planner=never, budget=0)
        self.assertEqual([r["编号"] for r in recall.call_args.args[1]], ["K1"])
        self.assertEqual([r["编号"] for r in x["查阅"]], ["K1"])
        self.assertIsNone(x["复合草稿"])
        self.assertEqual(x["简报"]["模型调用"], 0)
        never.assert_not_called()

    def test_later_batch_waits_and_no_organizer_for_check_only(self):
        completed = Event()
        logs = []

        def model(s, payload):
            key = payload["本轮消息"][0]["位置"]
            logs.append((key, completed.is_set()))
            if key == "注释" and "初稿" in payload:
                completed.set()
            return script(s, payload)

        x = run_workflow("核查", sources(), planner=lambda *_: {"批次": [["乙"], ["甲"]], "整理": False},
                         analyzer_model=model)
        self.assertEqual(logs, [("注释", False)] * 2 + [("第 1 页", True)] * 2)
        self.assertIsNone(x["整理报告"])
        self.assertEqual(x["简报"]["已分析"], 2)

    def test_one_failure_preserves_other_outputs_without_retry_or_leaking_body(self):
        def model(s, p):
            if p["本轮消息"][0]["位置"] == "注释":
                raise RuntimeError("不向主控转发异常正文")
            return script(s, p)

        x = run_workflow("导出", sources(), analyzer_model=model)
        self.assertEqual(x["简报"]["未完成"], ["乙"])
        self.assertEqual(x["简报"]["模型调用"], 3)
        self.assertEqual(len(x["分析批次"]), 1)
        self.assertNotIn("异常正文", str(x))
        self.assertIsNone(x["复合草稿"])

    def test_budget_prevents_half_review_and_stops_mid_organization(self):
        for budget in [0, 1, 2, 3]:
            with self.subTest(budget=budget):
                callback = Mock(side_effect=script)
                x = run_workflow("问题", sources(), analyzer_model=callback, budget=budget)
                self.assertEqual(callback.call_count, budget // 2 * 2)
                self.assertEqual(len(x["分析批次"]), budget // 2)
                self.assertIsNone(x["整理报告"])
        never = Mock()
        x = run_workflow("问题", sources(), analyzer_model=script, ontology_model=never, budget=4)
        never.assert_not_called()
        self.assertEqual(len(x["整理报告"]["原子"]), 2)
        self.assertIn("预算", x["简报"]["结束原因"])
        self.assertIsNone(x["复合草稿"])

    def test_no_progress_stops_without_replanning_or_replacing_empty_result(self):
        def callback(s, p):
            return {"候选": [], "待澄清": []} if "初稿" in p else script(s, p)
        x = run_workflow("问题", sources(), analyzer_model=callback)
        self.assertIsNone(x["整理报告"])
        self.assertEqual(x["简报"]["模型调用"], 4)
        self.assertIn("没有可交接", x["简报"]["结束原因"])
        self.assertTrue(all(not b["候选"] for b in x["分析批次"]))
