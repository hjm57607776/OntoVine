"""四份原件限定读取。只在内存中改变测试输入，模拟模型调用。"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from team_memory.evidence import Originals
from cookbook_transcript import render_text
from team_memory.library import Missing
from team_memory.memory_dream import (analyze_transcript, record_transcript, review_calculation,
                          review_memories, review_sample, sample_transcript)


def inputs():
    archive = Originals()
    drafts = Originals(manifest=Path(__file__).resolve().parents[1]/"case_sources.json")
    return [archive.current("P1"), archive.current("A"), archive.current("A-CL"), drafts.current("A-01")]


def changed(doc, old, new):
    doc["lines"] = [line.replace(old, new) for line in doc["lines"]]


def sample(speed="1.00", freq="3.00", st="0.30"):
    docs = inputs()
    for old, new in (("1.50 m/s", speed+" m/s"), ("3.00 Hz", freq+" Hz"), ("St＝0.20", "St＝"+st)):
        changed(docs[-1], old, new)
    return docs


def statuses(result):
    return {c["target"]: c["status"] for c in result["checks"]}


class IndependentAudit(unittest.TestCase):
    def test_only_designated_originals_and_no_writes(self):
        seen = []
        read = Originals.read
        def restricted(reader, code, version):
            self.assertIn(code, {"A", "P1", "A-CL", "A-01"})
            seen.append(code)
            return read(reader, code, version)
        with patch.object(Originals, "read", restricted):
            r = review_sample()
        self.assertCountEqual(seen, ["A", "P1", "A-CL", "A-01"])
        self.assertFalse(r["changed"])
        self.assertEqual(statuses(r), {"A.draft_speed":"review", "A.draft_D":"keep",
                                      "A.draft_frequency":"keep", "A.draft_St":"review"})
        result = r["calculation"]
        self.assertEqual((len(result["peaks"]), result["periods"], result["frequency"]), (7, 6, 3))
        self.assertEqual((result["speed"], result["st"], result["step"]), (1, .3, .01))
        finding, = r["suggestions"]
        self.assertEqual(finding["target"], "A.draft_speed")
        self.assertIn("入口峰值", finding["reason"])
        self.assertIn("P1 v1", finding["reason"])
        self.assertIn("0.3", finding["proposal"])
        self.assertEqual({r["材料编号"] for r in finding["refs"]}, {"A","P1","A-CL","A-01"})
        self.assertTrue(all(r["摘句"] and r["位置"] and r["版本"] for r in finding["refs"]))
        derived, = [c for c in r["checks"] if c.get("depends_on")]
        self.assertEqual(derived["depends_on"], [finding["target"]])

    def test_less_privileged_cannot_read_or_send(self):
        model = Mock()
        with self.assertRaises(Missing):
            review_sample(role="newcomer", model=model)
        model.assert_not_called()

    def test_correct_draft_and_shifted_evidence(self):
        docs = sample()
        docs[0]["lines"].reverse()
        docs[1]["lines"].insert(1, "无关说明。")
        docs[-1]["lines"].insert(0, "交接日期待填。")
        before = deepcopy(docs)
        r = review_calculation(*docs)
        self.assertEqual(docs, before)
        self.assertEqual(set(statuses(r).values()), {"keep"})
        self.assertFalse(r["suggestions"])
        speed, = [c for c in r["checks"] if c["target"].endswith("speed")]
        self.assertEqual(speed["refs"][0]["位置"], "第 4 行")
        self.assertTrue(all(ref["摘句"] in docs[0]["lines"] for ref in speed["refs"] if ref["材料编号"]=="P1"))

    def test_alternative_wrong_field_and_independent_arithmetic_error(self):
        r = review_calculation(*sample(freq="2.50", st="0.25"))
        self.assertEqual([s["target"] for s in r["suggestions"]], ["A.draft_frequency"])
        self.assertEqual(statuses(r)["A.draft_speed"], "keep")
        r = review_calculation(*sample(st="0.39"))
        self.assertEqual([s["target"] for s in r["suggestions"]], ["A.draft_St"])
        r = review_calculation(*sample(speed="1.50", st="0.39"))
        self.assertEqual(len(r["suggestions"]), 2)

    def test_peak_and_time_really_recomputed(self):
        docs = sample(speed="2.00", st="0.15")
        changed(docs[1], "峰值 1.5 m/s", "峰值 3.0 m/s")
        self.assertFalse(review_calculation(*docs)["suggestions"])
        # 人造等间隔三角波，只改变时间列和升力值，峰与窗口仍可核对。
        docs = sample(freq="2.00", st="0.20")
        series = docs[2]["lines"]
        for i in range(1, len(series)):
            batch, t, _ = series[i].split(",")
            y = abs((round(float(t)*100) % 50)-25)
            series[i] = f"{batch},{t},{y}"
        r = review_calculation(*docs)
        self.assertEqual(r["calculation"]["periods"], 4)
        self.assertFalse(r["suggestions"])

    def test_missing_data_pauses_only_dependent_checks(self):
        docs = inputs()
        docs[2]["lines"].pop(30)
        r = review_calculation(*docs)
        self.assertEqual(statuses(r)["A.draft_frequency"], "unknown")
        self.assertEqual(statuses(r)["A.draft_St"], "unknown")
        self.assertEqual([s["target"] for s in r["suggestions"]], ["A.draft_speed"])
        docs = inputs()
        changed(docs[1], "二维抛物线形式", "未核实剖面")
        r = review_calculation(*docs)
        self.assertEqual(statuses(r)["A.draft_speed"], "unknown")
        self.assertEqual(statuses(r)["A.draft_frequency"], "keep")
        self.assertFalse(r["suggestions"])

    def test_duplicate_measurement_or_wrong_batch(self):
        docs = inputs()
        docs[-1]["lines"].append("另一条参考速度 1.0 m/s。")
        self.assertEqual(statuses(review_calculation(*docs))["A.draft_speed"], "unknown")
        docs[2]["source"]["code"] = "其他批"
        with self.assertRaises(ValueError):
            review_calculation(*docs)

    def test_blind_callback_cannot_overrule_consistent_time(self):
        def candidate(_, payload):
            self.assertEqual(set(payload), {"records"})
            self.assertNotRegex(str(payload), "review|keep|status|纠错意见|验收答案|depends_on|建议复核")
            proposals = [dict(n=r["n"], kind="value", evidence=[1]) for r in payload["records"]
                         if r["claim"].startswith(("参考速度", "升力频率"))]
            return dict(suggestions=proposals)
        r = review_sample(model=candidate)
        self.assertEqual(r["model_status"], "applied")
        self.assertEqual(r["model_rejected"], 1)
        self.assertEqual([s["target"] for s in r["model_suggestions"]], ["A.draft_speed"])
        self.assertEqual(statuses(r)["A.draft_frequency"], "keep")


def judgment(key, claim, quote=None, **extra):
    return dict(id=key, version=1, claim=claim, limits=[], explanations=[],
                refs=[dict(材料编号="教材", 版本=2, 位置="表2", 摘句=quote or claim)], **extra)


class Periodic(unittest.TestCase):
    def test_priority_is_bounded_and_feedback_is_not_evidence(self):
        rows = [judgment("a", "报告 2。"), judgment("b", "已读。"), judgment("c","结果正常。")]
        rows[-1]["version"] = 3
        r = review_memories(rows, feedback={"b":{"incorrect":4}}, limit=1)
        self.assertEqual((r["selected"], r["remaining"]), (["b"], 2))
        self.assertFalse(r["suggestions"])
        r = review_memories(rows, feedback={"b":{"incorrect":4}}, reviewed={"b":3}, limit=1)
        self.assertEqual(r["selected"], ["a"])
        r = review_memories(rows[1:], limit=1)
        self.assertEqual(r["selected"], ["c"])
        r = review_memories(rows, reviewed={"a":5,"b":3,"c":2}, limit=1)
        self.assertEqual(r["selected"], ["c"])
        for bad in (False, -1, 21, 1.2):
            with self.assertRaises(ValueError):
                review_memories(rows, limit=bad)

    def test_local_flags_and_attached_limit_provenance(self):
        rows = [judgment("a","均值 0.3。","均值 0.5。"), judgment("b","所有记录均可导出。","仅本地可导出。"),
                judgment("c","支持。","不支持。"), judgment("d","均值 0.30。","均值 0.3。")]
        rows[3]["limits"].append(dict(claim="采用 3 组样品。",
            refs=[dict(材料编号="手册", 版本=3, 位置="脚注", 摘句="仅 2 组样品。")]))
        before = deepcopy(rows)
        r = review_memories(rows)
        self.assertEqual(rows, before)
        self.assertFalse(r["changed"])
        issues = {s["target"]:s for s in r["suggestions"]}
        self.assertEqual(len(issues), 4)
        for key, kind in (("a","数值"), ("b","范围"), ("c","肯定"), ("d","脚注")):
            self.assertIn(kind, issues[key]["reason"])
        rows[3]["limits"].clear()
        self.assertFalse(review_memories(rows[3:])["suggestions"])

    def test_no_pending_stale_or_invalid_evidence_leaks(self):
        rows = [judgment("a","内容", status="pending"), judgment("b","旧记录", 当前版本=2),
                judgment("c","受限", 可读=False), judgment("d","缺少附注")]
        rows[3]["limits"] = [dict(claim="无定位", refs=[])]
        model = Mock()
        self.assertEqual(review_memories(rows, model=model)["selected"], [])
        self.assertEqual(review_memories([judgment("x","已批")], limit=0, model=model)["selected"], [])
        model.assert_not_called()
        with self.assertRaises(ValueError):
            review_memories([rows[0] | {"status":"accepted"}, judgment("a","重复")])

    def test_model_candidate_is_bound_to_selected_quotes_only(self):
        row = judgment("私有编号", "表内资料。", 备注="内部信息")
        def response(system, payload):
            self.assertIn("suggestions", system)
            self.assertNotRegex(str(payload), "私有编号|内部信息|批注|未选中原文")
            payload.clear()
            return '{"suggestions":[{"n":1,"kind":"support","evidence":[1]}]}'
        r = review_memories([row,judgment("z","未选中原文")], feedback={"私有编号":{"scope":2}},
                            limit=1, model=response)
        self.assertEqual(r["model_status"], "applied")
        suggestion, = r["suggestions"]
        self.assertEqual((suggestion["target"], suggestion["origin"]), ("私有编号", "model"))
        self.assertIn("教材 v2 表2", suggestion["reason"])
        self.assertNotIn("内部信息", str(r))
        self.assertFalse(r["changed"])

    def test_forgery_unbound_citations_and_provider_failures(self):
        row = judgment("t","均值 7。","均值 1。")
        valid = dict(n=1,kind="support",evidence=[1])
        for response in (dict(suggestions=[valid, valid]), dict(suggestions=[dict(valid, n=True)]),
                         dict(suggestions=[dict(valid, evidence=[2])]), dict(suggestions=[dict(valid, 改写="伪造")]),
                         '{"suggestions":[],"suggestions":[]}', None):
            model = Mock(return_value=response) if response else Mock(side_effect=RuntimeError("伪造"))
            r = review_memories([row], model=model)
            self.assertEqual(r["model_status"], "fallback")
            self.assertNotIn("伪造", str(r))
            self.assertEqual(r["suggestions"][0]["origin"], "local")

    def test_mutation_during_model_call_does_not_release_results(self):
        row = judgment("t","已核。")
        def change(*_):
            row["可读"] = False
            return {"suggestions":[]}
        with self.assertRaises(PermissionError):
            review_memories([row], model=change)


class SingleTranscript(unittest.TestCase):
    def original(self, *events):
        return dict(log_format="managed_agents_export", session=dict(id="session-1",title="复查输入"),
                    agent=dict(name="原始记录"), threads=[dict(id="primary", parent_thread_id=None,
                               agent_name="原始记录", events=list(events))])

    def test_reconstructed_session_has_real_tools_but_no_decision_and_replays_offline(self):
        with patch("team_memory.memory_dream.review_calculation", side_effect=AssertionError("不能先判")):
            transcript = sample_transcript()
        text = render_text(transcript)
        for expected in ("USER:", "TOOL CALL evidence.compute", "TOOL RESULT (evidence.compute)",
                         "A-01", "1.50 m/s", "A-CL", "P1"):
            self.assertIn(expected, text)
        self.assertNotRegex(text, "R-01|复核意见|验收答案|suggestions|draft_speed|depends_on")
        before = json.loads(json.dumps(transcript))
        model = Mock(return_value={"suggestions":[]})
        with patch.object(Originals, "current", side_effect=AssertionError("不得重读")):
            report = analyze_transcript(before, model=model)
        self.assertEqual(before, transcript)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(report["suggestions"][0]["target"], "A.draft_speed")
        self.assertEqual(statuses(report)["A.draft_frequency"], "keep")
        self.assertEqual(report["calculation"], review_sample()["calculation"])

    def test_disconnected_or_modified_tool_result_is_not_accepted(self):
        data = sample_transcript()
        event = data["threads"][0]["events"][-1]
        model = Mock()
        for substituted in (dict(tool_use_id="其他调用"), dict(is_error=True),
                            dict(content=[dict(type="text",text="{}")])):
            with self.subTest(fields=substituted):
                broken = deepcopy(data)
                broken["threads"][0]["events"][-1] = dict(event, **substituted)
                with self.assertRaises(ValueError):
                    analyze_transcript(broken, model=model)
        model.assert_not_called()

    def test_reconstructed_record_uses_only_its_own_excerpts(self):
        row = judgment("k","浓度为 3。","浓度为 2。",feedback="不能发给模型",suggestions=["旧提议"])
        row["refs"][0].update(工具名="工具甲", 调用号="t5", 私有字段="不要给出")
        t = record_transcript(row)
        self.assertIn("重建", t["note"])
        self.assertIn("t5", render_text(t))
        self.assertNotRegex(str(t), "旧提议|不能发给模型|不要给出")
        self.assertEqual(analyze_transcript(t)["checks"], review_memories([row])["checks"])
        with self.assertRaises(PermissionError):
            record_transcript(dict(row, status="pending"))

    def test_true_session_preserved_and_01_input_used_per_ref_not_model_reply(self):
        one, two = judgment("a","甲项。"), judgment("b","乙项。")
        two["limits"].append(dict(claim="仅本次。",refs=[dict(材料编号="教材",版本=2,位置="注",摘句="仅本次。")]))
        evidence = [dict(来源类型="原件",位置="表2",原话=r["claim"]) for r in (one, two)]
        call = dict(type="agent.tool_use", id="01-call", name="memory.01",
                    input=dict(system="不作证据",context={"本轮消息":evidence}))
        generated = dict(type="agent.tool_result", id="01-result", tool_use_id="01-call", is_error=False,
                         content=[dict(type="text",text="仅本次。模型给出的意见。")])
        original = self.original(call, generated)
        model = Mock(return_value={"suggestions":[]})
        transcript = record_transcript([one,two], original=original)
        self.assertEqual({k:transcript[k] for k in original}, original)
        result = analyze_transcript(transcript, model=model)
        self.assertEqual(statuses(result), {"a":"checked","b":"unknown"})
        self.assertEqual(result["evidence_events"], {"a":["01-call"]})
        self.assertNotRegex(str(model.call_args), "乙项|模型给出的意见|不作证据")
        self.assertEqual(model.call_count, 1)
        evidence.append(dict(来源类型="原件",位置="注",原话="仅本次。"))
        self.assertNotEqual(transcript["threads"], original["threads"])
        result = analyze_transcript(record_transcript([one,two], original=original), model=model)
        self.assertEqual(statuses(result), {"a":"checked","b":"checked"})
        self.assertEqual(len(model.call_args.args[1]["records"]), 2)
        self.assertEqual(model.call_count, 2)

    def test_user_message_must_match_material_session_line_and_contiguous_span(self):
        text = "无关内容。\n本次直径为 6。"
        digest = sha256(json.dumps([text,"session-1"], ensure_ascii=False, separators=(",",":")).encode()).hexdigest()
        original = self.original(dict(type="user.message",id="u",content=[dict(type="text",text=text)]))
        row = judgment("m","直径为 6。")
        row["refs"][0].update(材料编号="对话-"+digest[:20],版本=1,位置="成员原话 · 第 2 行",起=2,止=8)
        self.assertEqual(analyze_transcript(record_transcript(row,original=original))["evidence_events"], {"m":["u"]})
        model = Mock()
        for change in (dict(位置="成员原话 · 第 1 行"),dict(起=1),dict(摘句="直径6。"),dict(版本=2),
                       dict(材料编号="对话-另一份")):
            bad = deepcopy(row)
            bad["refs"][0].update(change)
            r = analyze_transcript(record_transcript(bad,original=original),model=model)
            self.assertEqual(statuses(r), {"m":"unknown"})
            self.assertFalse(r["suggestions"])
        original["session"]["id"] = "不同会话"
        r = analyze_transcript(record_transcript(row,original=original),model=model)
        self.assertEqual(statuses(r), {"m":"unknown"})
        model.assert_not_called()

    def test_document_tool_result_requires_matching_name_version_and_call(self):
        row = judgment("s","已登记。")
        row["refs"][0]["位置"] = "第 1 行"
        source = dict(code="教材",version=2)
        call = dict(type="agent.tool_use",name="originals.current",id="t",input=source)
        raw = json.dumps(dict(source=source,lines=["已登记。"]))
        reply = dict(type="agent.tool_result",id="r",tool_use_id="t",is_error=False,
                     content=[dict(type="text",text=raw)])
        for c, r, expected in ((call,reply,"checked"),(dict(call,name="memory.01"),reply,"unknown"),
                               (call,dict(reply,is_error=True),"unknown"),(call,dict(reply,tool_use_id="x"),"unknown"),
                               (dict(call,input=dict(code="教材",version=3)),reply,"unknown")):
            packet = record_transcript(row, original=self.original(c,r))
            self.assertEqual(statuses(analyze_transcript(packet)), {"s":expected})
