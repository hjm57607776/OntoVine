"""多轮迭代的端到端接口契约。模型均为本地替身，不测模型语义能力。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock
from formation.analyzer import analysis_budget, from_document
from formation.lead_workflow import run_workflow
from formation.organizer_composite import compose_memory
from formation.organizer_links import propose_links
from tests.test_lead_improvements import BODY, QUESTION, doc, extract, unclear
from tests.test_organizer_compare import existing
from tests.test_organizer_compare import handoff
from formation.organizer_compare import compare_memories


def longdoc():
    return from_document("说明", 1, {f"页{i}": f"设备只能在工况{i}下操作。" for i in range(1,7)})


class Integration(unittest.TestCase):
    def test_long_doc_cannot_take_budget_needed_for_its_review(self):
        calls = Mock(side_effect=extract)
        x = run_workflow("查", {"长":longdoc(),"短":doc(BODY)}, analyzer_model=calls, budget=3,
                         document_policy={"rows":3})
        self.assertEqual(x["简报"]["未完成"], ["长"])
        self.assertEqual(calls.call_count,2)
        self.assertIsNone(x["复合草稿"])
        self.assertNotIn("工况",str(calls.call_args_list))

    def test_every_segment_is_reviewed_once_and_local_input_is_explicit(self):
        calls = Mock(side_effect=extract)
        source = longdoc()
        policy = {"rows":3}
        budget = analysis_budget(source,policy)
        x = run_workflow("查", {"长":source}, analyzer_model=calls, organize=False,
                         budget=budget,document_policy=policy)
        self.assertEqual(x["简报"]["模型调用"],budget)
        self.assertTrue(all("不据此向人提问" in c.args[0] and len(c.args[1]["本轮消息"]) <= 3
                            for c in calls.call_args_list))
        self.assertEqual(len(x["分析批次"][0]["候选"]),6)
        self.assertEqual(len(x["分析批次"][0]["分段"]), budget//2)
        self.assertFalse(x["简报"]["需补查"])

    def test_partial_windows_cannot_be_presented_as_complete(self):
        never = Mock()
        x = run_workflow("查",{"长":longdoc()},analyzer_model=extract, ontology_model=never,
                         document_policy={"rows":3,"max_windows":1})
        self.assertTrue(x["简报"]["需补查"])
        self.assertIn("分段未核齐", x["简报"]["结束原因"])
        self.assertTrue(x["分析批次"][0]["候选"])
        self.assertIsNone(x["复合草稿"])
        never.assert_not_called()

    def test_supplement_checks_expanded_window_count_before_sending(self):
        ex = from_document("手册",2,dict(BODY, **{f"补页{i}":f"第{i}项条件。" for i in range(7)}))
        x = run_workflow(QUESTION,{"册":doc(BODY)},analyzer_model=unclear,budget=4,
                         document_policy={"rows":3},supplement=lambda *_:ex)
        self.assertEqual(x["简报"]["模型调用"],2)
        self.assertIn("预算", x["补查"]["原因"])
        self.assertIn("册",x["简报"]["分析缺口"])

    def test_revision_during_planning_and_review_cannot_be_added(self):
        for when in ("plan","review"):
            row=existing("记录内文绝不传递。",可读=False)
            never=Mock()
            def plan(_, payload):
                if when=="plan":
                    row["可读"]=True
                return {"批次":[["书"]],"整理":True}
            def review(s,p):
                if when=="review":row["可读"]=True
                return extract(s,p)
            x=run_workflow(QUESTION,{"书":doc(BODY)},planner=plan,analyzer_model=review,
                compare_model=never,recall=lambda *_:["K1"],existing=[row])
            self.assertTrue(x["简报"]["需补查"])
            self.assertNotIn("记录内文",str(x))
            self.assertFalse(x["复合草稿"])
            never.assert_not_called()

    def test_revocation_at_ontology_stops_before_link_and_removes_old_results(self):
        row=existing("旧记录撤权后不得在结果显示。")
        def revoke(*_):
            row["可读"]=False
            return {"概念":[],"关系":[],"别名":[],"说法":[],"待核":[]}
        never=Mock()
        x=run_workflow(QUESTION,{"书":doc(BODY)},analyzer_model=extract,existing=[row],
            recall=lambda *_:["K1"],ontology_model=revoke,links_model=never)
        never.assert_not_called()
        self.assertTrue(x["简报"]["需补查"])
        self.assertNotIn("旧记录撤权",str(x))

    def test_only_prompt_changes_in_concise_ontology(self):
        sent=[]
        def respond(s,p):
            sent.append((s,deepcopy(p)))
            return {"概念":[],"关系":[],"别名":[],"说法":[],"待核":[]}
        for switch in (True,False):
            run_workflow(QUESTION,{"书":doc(BODY)},analyzer_model=extract,
                         ontology_model=respond,concise_ontology=switch)
        self.assertEqual(sent[0][1],sent[1][1])
        self.assertLess(len(sent[0][0]),len(sent[1][0]))
        self.assertNotRegex(sent[0][0],"甲|乙|丙|圆管|快充|导出 CSV|A[1-9]")

    def test_composition_rejects_record_version_with_wrong_type(self):
        report=propose_links(compare_memories("核对", [handoff("乙","新记录。")],
            existing=[existing("旧记录。")], recall=lambda *_:["K1"]))
        ver=report["对照"][0]["旧版本"]
        self.assertIs(type(ver),int)
        report["对照"][0]["旧版本"]=float(ver)
        with self.assertRaises(ValueError):
            compose_memory(report)
