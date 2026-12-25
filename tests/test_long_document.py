"""长材料故障注入与交接边界。所有模型均为本地替身，不衡量实际模型提取率。"""
import unittest
from unittest.mock import Mock

from formation.analyzer import analysis_budget, analyze, from_document, from_example
from formation.atom_structure import build_atom_candidates
from tests.test_analyzer_offline import batch, candidate


def extract(payload, keep=lambda text: True):
    rows = payload["本轮消息"]
    return batch(*(candidate(r["原话"], (r["消息号"], r["原话"]))
                   for r in rows if keep(r["原话"])))


def run(passages, callback, **options):
    src = from_document("获准摘录", "v3", passages)
    model = Mock(side_effect=callback)
    report = analyze("依据有哪些限制？", src, model=model, document_policy=options)
    assert model.call_count <= analysis_budget(src, options)
    return report, build_atom_candidates(report), model


class LongDocumentTests(unittest.TestCase):
    def test_key_passage_at_start_middle_end_with_deterministic_length_fault(self):
        def model(_, payload):
            if sum(len(r["原话"]) for r in payload["本轮消息"]) > 6000:
                return batch()
            return extract(payload, lambda s: "观测只覆盖" in s)

        for target in (1, 18, 35):
            passages = {f"第{i}页": "观测只覆盖雨天。" if i == target
                        else f"第{i}页无关记录。" + "映射说明。" * 45 for i in range(1, 36)}
            _, old, baseline = run(passages, model, chars=9000, rows=40)
            self.assertEqual((len(old["候选"]), baseline.call_count), (0, 2))
            report, out, calls = run(passages, model)
            self.assertEqual((len(out["候选"]), calls.call_count), (1, 4))
            self.assertEqual(out["候选"][0]["原话依据"][0]["位置"], f"第{target}页")
            self.assertFalse(out["需补证"])
            self.assertEqual(len(report["分段"]), 2)
            self.assertNotIn("初稿", calls.call_args_list[2].args[1])
            self.assertEqual(len(calls.call_args_list[3].args[1]["初稿"]["候选"]),
                             int(target == 35))

    def test_independent_body_and_note_at_boundary_retain_one_copy_each(self):
        passages = {"开头": "周报目录。", "第4页": "传感器支持低温测量。", "第4页脚注": "低温测量仅限静止标本。",
                    "附录": "参考文献。", "结尾": "书目。"}
        report, out, calls = run(passages, lambda _, p: extract(p, lambda s: "低温" in s), rows=3)
        self.assertFalse(out["需补证"])
        self.assertEqual([r["完整陈述"] for r in out["候选"]], list(passages.values())[1:3])
        self.assertEqual([r["原话依据"][0]["版本"] for r in out["候选"]], ["v3", "v3"])
        self.assertEqual(calls.call_count, 2 * len(report["分段"]))
        self.assertTrue(all(len(c.args[1]["本轮消息"]) <= 3 for c in calls.call_args_list))
        self.assertFalse(out["允许直接写入"])

    def test_distant_anchored_condition_and_unresolved_missing_note(self):
        passages = {"表1": "采样装置支持自动换挡。", "记录": "无关。", "章节": "附录。",
                    "后记": "参考书。", "索引": "条目。", "表1表注": "自动换挡仅限低速。"}
        report, out, calls = run(passages, lambda _, p: extract(p, lambda s: "换挡" in s), rows=4)
        self.assertIn("表1表注", [r["位置"] for r in calls.call_args_list[0].args[1]["本轮消息"]])
        self.assertEqual(len(out["候选"]), 2)
        self.assertFalse(out["需补证"])
        _, omitted, _ = run(passages, lambda _, p: extract(p, lambda s: "支持" in s), rows=4)
        self.assertEqual(len(omitted["候选"]), 1)
        self.assertTrue(omitted["需补证"][0]["分段缺口"])
        self.assertEqual(omitted["需补证"][0]["注释消息号"], "D6")

    def test_single_oversize_passage_offsets_and_literal_origin(self):
        quote = "研究未包含夜间样本。"
        text = "无关说明。" * 14 + quote + "附录说明。" * 15

        def locate(_, p):
            return batch(*(candidate(quote, (r["消息号"], quote))
                           for r in p["本轮消息"] if quote in r["原话"]))

        _, out, calls = run({"同页": text}, locate, chars=90)
        self.assertTrue(all(sum(len(r["原话"]) for r in c.args[1]["本轮消息"]) <= 90
                            for c in calls.call_args_list))
        row, = out["候选"]
        ref, = row["原话依据"]
        self.assertEqual((ref["消息号"], ref["位置"], ref["起"]), ("D1", "同页", text.index(quote)))
        self.assertEqual(text[ref["起"]:ref["止"]], ref["摘句"])
        self.assertFalse(out["需补证"])

    def test_forced_split_reports_risk_and_never_chooses_an_ambiguous_quote(self):
        quote = "连续多次"
        text = quote + "观测" * 55 + quote

        def locate(_, p):
            return batch(*(candidate(quote, (r["消息号"], quote))
                           for r in p["本轮消息"] if quote in r["原话"]))

        _, out, _ = run({"单段": text}, locate, chars=90)
        self.assertFalse(out["候选"])
        self.assertTrue(out["挂起"])
        self.assertIn("强制切分", str(out["需补证"]))

    def test_max_windows_fails_closed_and_retains_only_supplied_evidence(self):
        passages = {f"位置{i}": f"编号{i}的记录。" for i in range(12)}
        report, out, calls = run(passages, lambda _, p: extract(p), rows=4, max_windows=1)
        self.assertEqual(calls.call_count, 2)
        self.assertTrue(all(x["分段缺口"] for x in out["需补证"]))
        self.assertEqual(len(out["需补证"]), len(report["分段"]) - 1)
        self.assertEqual(len(out["候选"]), 4)
        self.assertNotIn("编号11的记录。", str(calls.call_args_list))
        self.assertNotIn("编号11的记录。", str(out))

    def test_missing_draft_question_list_is_visible_and_never_implied_in_review(self):
        def missing(_, p):
            result = extract(p)
            if "初稿" not in p:
                del result["待澄清"]
            return result

        passages = {f"段{i}": f"说明{i}。" for i in range(5)}
        report, out, calls = run(passages, missing, rows=3)
        self.assertTrue(report["E"]["完整性警报"])
        self.assertNotIn("待澄清", calls.call_args_list[1].args[1]["初稿"])
        self.assertEqual(len(out["候选"]), 5)
        self.assertFalse(out["需补证"])

    def test_bad_question_id_from_another_segment_quarantines_only_that_section(self):
        def invalid(_, p):
            result = extract(p)
            if "初稿" in p and p["本轮消息"][0]["消息号"] == "D1":
                result["待澄清"] = [{"问题": "哪里？", "消息号": ["D6"]}]
            return result

        passages = {f"段{i}": f"说明{i}。" for i in range(6)}
        report, out, _ = run(passages, invalid, rows=3)
        self.assertEqual(out["需补证"][0]["段号"], 1)
        self.assertNotIn("说明0。", str(out["候选"]))
        self.assertFalse(out["待澄清"])
        self.assertTrue(out["候选"])
        self.assertIn("未通过", report["分段"][0]["状态"])

    def test_failure_stops_further_calls_without_leaking_provider_text(self):
        def interrupted(_, p):
            if p["本轮消息"][0]["消息号"] != "D1":
                raise RuntimeError("内部错误信息")
            return extract(p)

        _, out, calls = run({f"页{i}": f"记录{i}。" for i in range(7)}, interrupted, rows=3)
        self.assertEqual(calls.call_count, 3)
        self.assertTrue(out["候选"])
        self.assertNotIn("内部错误信息", str(out))
        self.assertIn("中断", str(out["需补证"]))

    def test_short_docs_and_authorized_conversation_keep_existing_path(self):
        short = from_document("A", 1, {"节": "简短。"})
        conversation = from_example("例", {"必要前文": [], "本轮消息": [
            {"消息号": "M", "发言人": "同事", "原话": "只测了一个样本。" * 10}]}, human_ids={"M"})
        for src in (short, conversation):
            self.assertEqual(analysis_budget(src, {"chars": 30}), 2)
            model = Mock(return_value=batch())
            result = analyze("测量限制？", src, model=model, document_policy={"chars": 30})
            self.assertEqual(model.call_count, 2)
            self.assertNotIn("分段", result)
        for opts in ({"rows": 2}, {"chars": 0}, {"max_windows": True},
                     {"max_windows": 99}, {"unknown": 1}):
            with self.assertRaises(ValueError):
                analysis_budget(short, opts)
