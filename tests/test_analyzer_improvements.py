"""跨领域虚构原文与预设模型回复，验证 01–03 的处理边界。"""
import json
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document, from_example
from formation.atom_structure import build_atom_candidates
from tests.test_analyzer_offline import batch, candidate


def replay(passages, draft, review):
    model = Mock(side_effect=[draft, review])
    result = analyze("现有记录能支持哪些判断？", from_document("记录", 3, passages), model=model)
    return result, build_atom_candidates(result), model


class AnalyzerImprovementTests(unittest.TestCase):
    def test_footnote_alone_flags_the_uncited_body_without_writing_an_answer(self):
        body = "观测站启用了远程校时。"
        note = "远程校时仅在夜间进行。"
        passages = {"第 4 页": body, "第4页脚注": note}
        ref = candidate(note, ("D2", note))
        form = batch(ref)
        report, out, model = replay(passages, form, form)
        for call in model.call_args_list:
            self.assertIn("哪怕问题只问限制", call.args[0])
            self.assertNotIn("远程校时", call.args[0])
        self.assertEqual(report["Q"]["原始返回"], form)
        gap, = out["需补证"]
        self.assertEqual((gap["消息号"], gap["注释消息号"]), ("D1", "D2"))
        self.assertEqual([c["完整陈述"] for c in out["候选"]], [note])
        self.assertNotIn(body, str(out))
        corrected = batch(candidate(body, ("D1", body)), ref)
        _, completed, _ = replay(passages, form, corrected)
        self.assertEqual(completed["需补证"], [])
        self.assertEqual([r["原话依据"][0]["位置"] for r in completed["候选"]], list(passages))

    def test_footnote_alone_does_not_require_an_unrelated_or_distant_passage(self):
        body = "观测站启用了远程校时。"
        note = "远程校时仅在夜间进行。"
        for passages in ({"第4页": "建筑外墙已完成粉刷。", "第4页脚注": note},
                         {"第2页": body, "第4页脚注": note},
                         {"第4页": body, "附录": "值班表。", "第4页脚注": note},
                         {"第4页脚注": note}):
            with self.subTest(passages=passages):
                form = batch(candidate(note, ("D" + str(len(passages)), note)))
                _, out, _ = replay(passages, form, form)
                self.assertEqual(out["需补证"], [])
                self.assertEqual(len(out["候选"]), 1)

    def test_missing_draft_questions_are_visible_and_rechecked_from_the_source(self):
        text = "两组设备同时运行。"
        row = candidate(text, ("D1", text))
        draft = {"候选": [row]}
        raw = json.dumps(draft, ensure_ascii=False)
        review = batch(row)
        review["待澄清"] = [{"消息号": ["D2"], "问题": "停机的是哪一组？"}]
        report, out, model = replay({"正文": text, "记录": "它已经停机。"}, raw, review)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(report["E"]["返回原文"], raw)
        self.assertEqual(report["E"]["原始返回"], draft)
        self.assertTrue(report["E"]["完整性警报"])
        self.assertEqual(model.call_args.args[1]["初稿"], draft)
        for call in model.call_args_list:
            self.assertIn('"待澄清":[]', call.args[0])
        self.assertEqual(out["待澄清"], review["待澄清"])
        self.assertEqual(out["候选"][0]["完整陈述"], text)
        self.assertFalse(out["允许直接写入"])

    def test_missing_review_questions_never_mean_no_questions(self):
        text = "电机未启动。"
        missing = {"候选": [candidate(text, ("D1", text))]}
        for draft in (missing, {**missing, "待澄清": []}):
            with self.subTest(draft=draft):
                report, out, _ = replay({"记录": text}, draft, missing)
                self.assertEqual(report["Q"]["原始返回"], missing)
                self.assertIn("未报告待澄清", str(out["整份挂起"]))
                self.assertEqual(out["候选"], [])

    def test_no_recovery_of_empty_missing_extra_or_unverified_draft_fields(self):
        text = "电机未启动。"
        row = candidate(text, ("D1", text))
        for draft in ({"候选": []}, {"待澄清": []}, {"候选": None},
                      {"候选": [row], "澄清": []}, {"候选": [row], "待澄清": None},
                      {"候选": [dict(row, 状态="已核")]},
                      {"候选": [candidate(text, ("D9", text))]},
                      {"候选": [row, candidate(text, ("D1", "并无此句"))]}):
            with self.subTest(draft=draft):
                report, out, model = replay({"记录": text}, draft, batch(row))
                self.assertEqual(model.call_count, 1)
                self.assertIsNone(report["Q"])
                self.assertTrue(out["整份挂起"])
                self.assertEqual(out["候选"], [])

    def test_prompt_does_not_suggest_answers_and_inference_never_becomes_evidence(self):
        text = "复测只在室内进行。"
        explanation = "暂不能据此判断室外环境中的表现。"
        draft = batch(candidate("复测只在室内进行，因此不能排除其他条件。", ("D1", text)))
        final = batch(dict(candidate(text, ("D1", text)), AI推断=explanation))
        report, out, model = replay({"记录页": text}, draft, final)
        for c in model.call_args_list:
            prompt = c.args[0]
            self.assertIn("AI推断", prompt)
            self.assertNotRegex(prompt, r"快充|容量保持率|圆管|平行板|CSV|室外环境")
        self.assertEqual(report["E"]["逐条"][0]["处理"], "挂起")
        self.assertEqual(report["Q"]["原始返回"], final)
        row, = out["候选"]
        self.assertEqual(row["完整陈述"], text)
        self.assertEqual(row["AI推断"], {"说明": explanation, "依据序号": [1],
                                       "可作证据": False, "处理": "待复核"})
        self.assertNotIn(explanation, str(row["原话依据"]))
        self.assertFalse(out["允许直接写入"])

    def test_untrusted_inference_cannot_supply_status_or_fake_sources(self):
        text = "复查只覆盖本季度。"
        base = candidate(text, ("D1", text))
        fake = dict(base, AI推断={"说明": "通过", "可作证据": True})
        bad_quote = dict(candidate(text, ("D1", "并无此句")), AI推断="推测甲")
        _, out, _ = replay({"说明": text}, batch(), batch(fake, bad_quote, base))
        self.assertEqual([x["序号"] for x in out["候选"]], [3])
        self.assertEqual([x["序号"] for x in out["挂起"]], [1, 2])
        self.assertNotIn("AI推断", out["候选"][0])
        self.assertNotIn("推测甲", str(out))

    def test_approved_document_order_is_only_a_locator_even_when_note_comes_first(self):
        note = "限静止工件。"
        rule = "边缘误差满足要求。"
        passages = {"图注": note, "图示": rule, "下一节": "本节讲安装方法。"}
        form = batch(candidate(note, ("D1", note)),
                     dict(candidate("静止工件的边缘误差满足要求。", ("D2", rule), ("D1", note)),
                          AI推断="对移动工件仍需另测。"))
        _, out, _ = replay(passages, form, form)
        a, b = out["候选"]
        self.assertEqual(a["原话依据"][0]["相邻消息号"], ["D2"])
        self.assertEqual(b["原话依据"][0]["相邻消息号"], ["D1", "D3"])
        self.assertEqual([e["位置"] for e in b["原话依据"]], ["图示", "图注"])
        self.assertEqual(b["AI推断"]["依据序号"], [1, 2])
        self.assertNotIn("安装方法", str(out))
        self.assertNotIn("关系", a)

    def test_direct_negative_in_multiple_quotes_and_clipped_negative(self):
        a = "夜间不允许切换模式。"
        b = "仅限本批样机。"
        c = "线路尚未接通。"
        form = batch(candidate("夜间允许切换模式。", ("D1", a), ("D2", b)),
                     candidate("接通。", ("D3", "接通。")), candidate(c, ("D3", c)))
        _, out, _ = replay({"范围": a, "样机": b, "状态": c}, batch(), form)
        self.assertEqual([c["序号"] for c in out["候选"]], [3])
        self.assertEqual(len(out["挂起"]), 2)
        self.assertTrue(all("否定" in c["疑点"][0] for c in out["挂起"]))

    def test_statistics_and_caution_stay_distinct(self):
        a = "两种涂层的附着力差异无统计学意义。"
        b = "两种涂层的实测厚度完全相同。"
        caution = "研究者指出，不能推断两种涂层的附着力相等。"
        form = batch(candidate("两种涂层的附着力完全相同。", ("D1", a)),
                     candidate("不能推断两种涂层的附着力相等。", ("D1", a), ("D3", caution)),
                     candidate(b, ("D2", b)))
        _, out, _ = replay({"附着力": a, "厚度": b, "注释": caution}, batch(), form)
        self.assertEqual([c["序号"] for c in out["挂起"]], [1])
        self.assertEqual([c["序号"] for c in out["候选"]], [2, 3])

    def test_ambiguous_reference_is_local_and_does_not_hide_an_independent_fact(self):
        one, two = "库房有两台照相机。", "它已归还。"
        safe = "借用清单已经更新。"

        def message(key, body):
            return {"消息号": key, "发言人": "同事", "原话": body}

        source = from_example("例", {"必要前文": [message("H", one)],
                                    "本轮消息": [message("M", two), message("N", safe)]},
                              human_ids={"H", "M", "N"})
        reply = batch(candidate("照相机已归还。", ("M", two)), candidate(safe, ("N", safe)))
        report = analyze("哪些物品已归还？", source, model=Mock(side_effect=[batch(), reply]))
        out = build_atom_candidates(report)
        self.assertEqual(out["挂起"][0]["处理"], "待澄清")
        self.assertEqual(out["候选"][0]["完整陈述"], safe)
        self.assertNotIn("相邻消息号", out["候选"][0]["原话依据"][0])
