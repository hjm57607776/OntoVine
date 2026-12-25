"""python -B -m unittest tests.test_atom_structure

虚构材料和手写模型返回通过真实 analyze 流程。只验证结构交接，不测语义质量。
"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document, from_example, from_session
from formation.atom_structure import build_atom_candidates
from team_memory.session_records import SessionRecords
from tests.test_analyzer_offline import batch, candidate


def replay(source, review, draft=None):
    model = Mock(side_effect=[batch() if draft is None else draft, review])
    return analyze("本次记录支持什么判断，有哪些限制？", source, model=model)


class AtomStructureTest(unittest.TestCase):
    def test_different_conditions_same_origin_and_no_automatic_split_or_merge(self):
        # 3.2 旧题 Q28。同一段原文可以支持两条，不当成两份独立材料。
        text = "同一叶片，工况 A 在 8° 下出现分离，工况 B 在 3° 下没有分离。"
        source = from_document("叶片记录", 2, {"试验表": text})
        both = candidate(text, ("D1", text))
        rows = batch(candidate("此叶片工况 A 在 8° 下出现分离。", ("D1", text)),
                     candidate("此叶片工况 B 在 3° 下没有分离。", ("D1", text)))
        report = replay(source, rows, batch(both))
        original = deepcopy(report)
        result = build_atom_candidates(report)
        self.assertEqual(report, original)
        self.assertFalse(result["允许直接写入"])
        self.assertEqual([c["完整陈述"] for c in result["候选"]], [c["完整陈述"] for c in rows["候选"]])
        a, b = result["候选"]
        self.assertEqual(a["原话依据"], b["原话依据"])
        ref = a["原话依据"][0]
        self.assertEqual((ref["材料编号"], ref["版本"], ref["位置"]), ("叶片记录", 2, "试验表"))
        self.assertEqual(text[ref["起"]:ref["止"]], ref["摘句"])
        # 即使 Q 没有拆开，程序也不能凭逗号代拆或放行。
        unsplit = build_atom_candidates(replay(source, batch(both)))
        self.assertEqual([r["处理"] for r in unsplit["候选"]], ["待复核"])

    def test_multiple_quotes_keep_proposal_reason_and_cost(self):
        # 技术专题讲解中的后台复核方案，按提议原意保留代价。
        plan = "首版先做小批量的后台复核。"
        reason = "这样比每晚改写全文更容易查出是哪次整理出了错，"
        cost = "代价是轮到某条旧记忆可能要等一段时间。"
        source = from_document("后台复核", "草案", {"方案": plan, "取舍": reason + cost})
        review = batch(
            candidate("为便于定位整理错误，首版建议小批量后台复核。", ("D1", plan), ("D2", reason)),
            candidate("首版小批量后台复核可能使旧记忆等待一段时间。", ("D1", plan), ("D2", cost)))
        report = replay(source, review)
        result = build_atom_candidates(report)
        a, b = result["候选"]
        self.assertEqual([r["摘句"] for r in a["原话依据"]], [plan, reason])
        self.assertEqual([r["摘句"] for r in b["原话依据"]], [plan, cost])
        self.assertEqual(b["原话依据"][1]["起"], len(reason))
        report["Q"]["逐条"][0]["定位"][0]["版本"] = "另一版"
        changed = build_atom_candidates(report)
        self.assertEqual([c["序号"] for c in changed["挂起"]], [1])
        self.assertEqual(changed["候选"], [b])

    def test_context_and_speaker_stay_with_their_quotes(self):
        prior, current = "试件是甲组。", "新版尚未验证。"
        source = from_example("试件", {
            "必要前文": [{"消息号": "H", "发言人": "甲", "原话": prior}],
            "本轮消息": [{"消息号": "M", "发言人": "乙", "原话": current}]
        }, human_ids={"H", "M"})
        review = batch(candidate("乙称甲组新版尚未验证。", ("H", prior), ("M", current)),
                       candidate("甲组新版已验证。", ("H", prior), ("M", current)))
        result = build_atom_candidates(replay(source, review))
        refs = result["候选"][0]["原话依据"]
        self.assertEqual([r["发言人"] for r in refs], ["甲", "乙"])
        self.assertNotEqual(refs[0]["原话SHA256"], refs[1]["原话SHA256"])
        self.assertEqual([c["序号"] for c in result["挂起"]], [2])

    def test_tool_observation_is_not_assistant_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SessionRecords(Path(folder) / "fictional.sqlite3")
            with store.turn("toy", agent_name="甲", model="offline") as rec:
                rec.call("originals.calculate", {}, lambda: "已提交")
                assistant = rec.message("已验证。")
            snapshot = store.export("toy", compact=False)
        call, returned, _ = snapshot["threads"][0]["events"][-3:]
        source = from_session(snapshot, session_id="toy", thread_id=rec.thread_id,
                              turn_id=rec.turn_id, event_ids=[call["id"], returned["id"], assistant])
        review = batch(candidate("工具返回，已提交", (returned["id"], "已提交")),
                       candidate("已验证。", (assistant, "已验证。")),
                       candidate("工具返回，已提交并验证通过", (returned["id"], "已提交")))
        result = build_atom_candidates(replay(source, review))
        self.assertEqual([c["序号"] for c in result["挂起"]], [2, 3])
        ref = result["候选"][0]["原话依据"][0]
        self.assertEqual((ref["调用号"], ref["来源类型"], ref["状态"]), (call["id"], "工具返回", "未判定"))

    def test_absent_failed_and_empty_review_never_use_draft(self):
        source = from_document("例甲", 1, {"表题": "本组只测日间。"})
        draft = batch(candidate("本组只测日间。", ("D1", "本组只测日间。")))
        for report in (replay(source, batch(), "无效初稿"), replay(source, "无效复核", draft)):
            result = build_atom_candidates(report)
            self.assertTrue(result["整份挂起"])
            self.assertEqual(result["候选"], [])
        question = {"消息号": ["D1"], "问题": "这里具体指哪一组？"}
        result = build_atom_candidates(replay(source, {"候选": [], "待澄清": [question]}, draft))
        self.assertEqual(result["待澄清"], [question])
        self.assertEqual(result["候选"], [])
        self.assertFalse(result["整份挂起"])
