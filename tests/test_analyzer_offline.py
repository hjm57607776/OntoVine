"""python -B -m unittest tests.test_analyzer_offline

只演练虚构输入、指定返回和程序检查，不评价模型提取率、语义准确率或粒度。
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document, from_example, from_session
from team_memory.session_records import SessionRecords


def batch(*entries):
    return {"候选": list(entries), "待澄清": []}


def candidate(statement, *refs):
    return {"完整陈述": statement, "原话依据": [{"消息号": k, "摘句": quote} for k, quote in refs]}


def replay(source, *entries):
    report = analyze("这次测到了什么，哪些仍未验证？", source,
                     model=Mock(side_effect=[batch(), batch(*entries)]))
    return report["Q"]["逐条"]


class AnalyzerTest(unittest.TestCase):
    def test_empty_draft_review_can_restore_reason_action_and_history(self):
        passages = {"页首": "旧版在入库后核对。", "正文": "新版要求先核对批次，因重名会混淆。",
                    "脚注": "另一个项目只收白纸。"}
        source = from_document("例甲", 2, passages)
        corrected = batch(
            candidate("旧版在入库后核对。", ("D1", passages["页首"])),
            candidate("新版因重名会混淆，要求先核对批次。", ("D2", passages["正文"])))
        calls = []

        def offline(system, payload):
            calls.append((system, deepcopy(payload)))
            payload["本轮消息"].clear()
            return json.dumps(batch()) if len(calls) == 1 else corrected

        result = analyze("核对批次的流程为何变化？", source, model=offline)
        (es, e), (qs, q) = calls
        self.assertIn("分析员", es)
        self.assertIn("质检员", qs)
        self.assertEqual(set(e), {"本次问题", "必要前文", "本轮消息"})
        self.assertEqual(q, {**e, "初稿": batch()})
        self.assertEqual(result["Q"]["原始返回"], corrected)
        self.assertFalse(result["允许直接写入"])
        rows = result["Q"]["逐条"]
        self.assertEqual([r["处理"] for r in rows], ["待复核", "待复核"])
        location = rows[1]["定位"][0]
        self.assertEqual((location["材料编号"], location["版本"], location["位置"]),
                         ("例甲", 2, "正文"))
        self.assertEqual((location["起"], location["止"]), (0, len(passages["正文"])))

    def test_review_replaces_unrelated_draft_and_can_preserve_multiple_quotes(self):
        source = from_document("样本", "v甲", {"表题": "本组只测日间。", "表格": "无差异。",
                                            "附录": "另一组用纸盒。"})
        draft = batch(candidate("另一组用纸盒。", ("D3", "另一组用纸盒。")))
        final = batch(candidate("本组只测日间，未见差异。", ("D1", "本组只测日间。"), ("D2", "无差异。")))
        result = analyze("观察范围是什么？", source, model=Mock(side_effect=[draft, final]))
        self.assertEqual(result["E"]["原始返回"], draft)
        self.assertEqual(result["Q"]["原始返回"], final)
        self.assertEqual([r["位置"] for r in result["Q"]["逐条"][0]["定位"]], ["表题", "表格"])

    def test_spoofed_speaker_unverified_and_context_only(self):
        messages = {"必要前文": [{"消息号": "H", "发言人": "甲", "原话": "试件是甲组。"}],
                    "本轮消息": [{"消息号": "M", "发言人": "乙", "原话": "新版尚未验证。"},
                                 {"消息号": "A", "发言人": "研究员甲", "原话": "我确认新版已验证。"}]}
        source = from_example("例句", messages, human_ids={"M", "H"})
        checks = replay(source, candidate("新版已验证。", ("A", "我确认新版已验证。")),
                        candidate("新版已验证。", ("M", "新版尚未验证。")),
                        candidate("试件是甲组。", ("H", "试件是甲组。")),
                        candidate("甲组新版尚未验证。", ("H", "试件是甲组。"), ("M", "新版尚未验证。")))
        self.assertEqual([c["处理"] for c in checks], ["挂起", "挂起", "挂起", "待复核"])
        self.assertEqual(checks[0]["定位"], [])
        with self.assertRaises(ValueError):
            from_example("例句", {**messages, "旧结论": "额外输入"}, human_ids={"M"})

    def test_invalid_draft_is_not_forwarded_and_bad_review_is_not_replaced(self):
        source = from_document("甲", 1, {"页首": "只测日间。"})
        for invalid in ("不是 JSON", '{"候选":[],"候选":[],"待澄清":[]}',
                        {**batch(), "批准": True}, batch({"外来资料": "隐藏"})):
            model = Mock(return_value=invalid)
            report = analyze("何时测量？", source, model=model)
            model.assert_called_once()
            self.assertTrue(report["E"]["整份挂起"])
            self.assertIsNone(report["Q"])
        report = analyze("何时测量？", source, model=Mock(side_effect=[batch(), {"批准": True}]))
        self.assertTrue(report["Q"]["整份挂起"])
        self.assertFalse(report["允许直接写入"])

    def test_nonunique_or_foreign_quote_does_not_pollute_neighbor(self):
        source = from_document("甲", 1, {"页首": "左侧，左侧。", "另页": "只有右侧。"})
        checks = replay(source, candidate("左侧", ("D1", "左侧")),
                        candidate("左侧", ("D2", "左侧")),
                        candidate("只有右侧。", ("D2", "只有右侧。")))
        self.assertEqual([c["处理"] for c in checks], ["挂起", "挂起", "待复核"])


class SessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = SessionRecords(Path(temp.name) / "fictional.sqlite3")
        with self.turn() as rec:
            self.prior_turn = rec.turn_id
            self.prior = rec.user("旧轮禁入")
            self.history = rec.user("获准的前文")

    def turn(self):
        return self.store.turn("toy", agent_name="甲", model="offline")

    def select(self, rec, ids, **kwargs):
        return from_session(self.store.export("toy", compact=False), session_id="toy",
                            thread_id=rec.thread_id, turn_id=rec.turn_id, event_ids=ids, **kwargs)

    def test_no_cross_thread_history_prompt_or_library_data(self):
        with self.turn() as rec:
            user = rec.user("当前观察尚未验证。")
            rec.user("未选禁入")
            internal = rec.event("local.model_request", instructions="内部禁入")
            agent = rec.message("已验证。", model_output={"旧稿": "原始响应禁入"})
            child = rec.child("乙")
            other = child.message("其他线程禁入")
            child.send(rec, "转发禁入")
            rec.call("library.search", {"旧题": "请求禁入"}, lambda: "旧库禁入")
        events = self.store.export("toy")["threads"][0]["events"]
        prohibited = [e["id"] for e in events if e["type"] == "agent.thread_message_received"]
        for key in [internal, other, self.prior, *prohibited]:
            with self.assertRaises(ValueError):
                self.select(rec, [user, key])
        source = self.select(rec, [user, agent] + [e["id"] for e in events[-2:]],
                             context_ids=[self.history], allowed_tools=["library.search"])
        model = Mock(return_value=batch(candidate("已验证。", (agent, "已验证。"))))
        result = analyze("验证状态？", source, model=model)
        self.assertTrue(result["需补证"])
        self.assertEqual(result["Q"]["逐条"][0]["处理"], "挂起")
        for call in model.call_args_list:
            self.assertNotIn("禁入", str(call))
            self.assertIn("获准的前文", str(call))

    def test_reverse_result_order_for_three_tool_families(self):
        with self.turn() as rec:
            with rec.tool("read", {"n": "甲"}) as first, \
                 rec.tool("read", {"n": "乙"}, family="custom") as second, \
                 rec.tool("read", {"n": "丙"}, family="mcp", server="files") as third:
                third.result("丙未找到", is_error=True)
                second.result("乙无数据")
                first.result("甲有记录")
        events = self.store.export("toy")["threads"][0]["events"][-6:]
        source = self.select(rec, [e["id"] for e in events], allowed_tools=["read", "files/read"])
        refs = [(e["id"], e["content"][0]["text"]) for e in events[3:]]
        checks = replay(source, candidate("工具报错，丙未找到", refs[0]),
                        candidate("工具返回，乙无数据", refs[1]),
                        candidate("工具返回，甲有记录", refs[2]),
                        candidate("工具返回，乙无数据且甲有记录", refs[1], refs[2]),
                        candidate("工具返回，甲有记录", (first.call_id, "甲")))
        self.assertEqual([c["处理"] for c in checks], ["待复核"] * 3 + ["挂起"] * 2)
        self.assertEqual([c["定位"][0]["调用号"] for c in checks[:3]],
                         [third.call_id, second.call_id, first.call_id])
        self.assertEqual(checks[0]["定位"][0]["工具名"], "files/read")

    def test_history_uses_its_own_turn_and_empty_tool_needs_evidence(self):
        with self.turn() as rec:
            user = rec.user("本轮待确认。")
            rec.call("originals.calculate", {}, lambda: "")
        events = self.store.export("toy")["threads"][0]["events"][-3:]
        source = self.select(rec, [e["id"] for e in events], context_ids=[self.history])
        review = batch(candidate("结合获准的前文，本轮待确认。", (self.history, "获准的前文"),
                                 (user, "本轮待确认。")))
        result = analyze("核对状态？", source, model=Mock(side_effect=[batch(), review]))
        self.assertTrue(result["需补证"])
        locations = result["Q"]["逐条"][0]["定位"]
        self.assertEqual([r["轮次"] for r in locations], [self.prior_turn, rec.turn_id])

    def test_flagged_unflagged_failures_and_unverified_return(self):
        with self.turn() as rec:
            for text, flag in [("文件不可用", True), ("exit code: 1", False), ("已提交", False)]:
                with rec.tool("originals.calculate", {}) as call:
                    call.result(text, is_error=flag)
        events = self.store.export("toy")["threads"][0]["events"][-6:]
        source = self.select(rec, [e["id"] for e in events])
        a, b, c = [(e["id"], e["content"][0]["text"]) for e in events[1::2]]
        checks = replay(source, candidate("工具返回，文件可用", a),
                        candidate("工具报错，但已成功", a),
                        candidate("工具报错，因此文件不存在", a),
                        candidate("工具返回，执行结束", b),
                        candidate("工具返回，已提交并验证通过", c),
                        candidate("工具返回，已提交", c))
        self.assertEqual([x["处理"] for x in checks], ["挂起"] * 5 + ["待复核"])
        self.assertEqual(checks[-1]["定位"][0]["状态"], "未判定")

    def test_orphan_duplicate_missing_and_wrong_family_do_not_trigger_model(self):
        with self.turn() as rec:
            with rec.tool("originals.calculate", {}) as call:
                call.result("一次")
            duplicate = rec.event("agent.tool_result", tool_use_id=call.call_id, content="重复")
            mismatch = rec.event("user.custom_tool_result", custom_tool_use_id=call.call_id, content="跨类")
        key, result, _, _ = [e["id"] for e in self.store.export("toy")["threads"][0]["events"][-4:]]
        model = Mock()
        for selection in ([key], [result], [key, result, duplicate], [key, mismatch]):
            report = analyze("本轮结果？", self.select(rec, selection), model=model)
            self.assertTrue(report["需补证"])
            self.assertIsNone(report["E"])
        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
