"""撤权发生在各类回调前后时，停止后续交接。全部为单机模拟。"""
import unittest
from unittest.mock import Mock
from formation.analyzer import from_document
from formation.version_dependencies import pin_record
from formation.lead_workflow import run_compact_workflow as run
from tests.test_organizer_compare import existing
from tests.test_lead_improvements import BODY, QUESTION, doc, extract


def state():
    text="仅限旧册授权读者可见。"
    src=from_document("旧册",1,{"表1":text})
    rows=[pin_record(existing(text,name="旧册"),src)]
    return rows, {"旧册":src}


class SnapshotTests(unittest.TestCase):
    def check_redacted(self,out):
        self.assertTrue(out["简报"]["需补查"])
        self.assertFalse(out["简报"]["允许直接采用"])
        self.assertFalse(out["查阅"])
        self.assertIsNone(out["整理报告"])
        self.assertIsNone(out["复合草稿"])
        self.assertNotIn("仅限旧册",str(out))
        self.assertNotIn("K1",str(out))

    def test_mutating_original_container_or_version_cannot_grant_access(self):
        for change in (lambda rows,docs:rows.clear(),
                       lambda rows,docs:docs.clear(),
                       lambda rows,docs:docs.update(旧册=from_document("旧册",2,{"表1":"新内容。"})),
                       lambda rows,docs:rows[0].update(可读=1),
                       lambda rows,docs:rows[0].update(当前版本=1.0)):
            rows,docs=state()
            def plan(s,p):
                change(rows,docs)
                return {"批次":[["书"]],"整理":True}
            never=Mock()
            x=run(QUESTION,{"书":doc(BODY)},planner=plan,existing=rows,current_sources=docs,
                  analyzer_model=extract,recall=lambda *_:["K1"],compare_model=never)
            self.check_redacted(x)
            never.assert_not_called()

    def test_exception_after_revocation_does_not_return_previous_outputs(self):
        for key in ("ontology_model","composite_model"):
            rows,docs=state()
            called=[]
            def revoke(*_):
                called.append(key)
                rows[0]["可读"]=False
                raise RuntimeError("错误不外传")
            x=run(QUESTION,{"书":doc(BODY)},existing=rows,current_sources=docs,analyzer_model=extract,
                  recall=lambda *_:["K1"],**{key:revoke})
            self.assertEqual(called,[key])
            self.check_redacted(x)
            self.assertNotIn("错误不外传",str(x))

    def test_verify_must_not_allow_the_next_call(self):
        rows,docs=state()
        never=Mock()
        def revoke(*_):
            rows[0]["可读"]=False
            return {}
        x=run(QUESTION,{"书":doc(BODY)},existing=rows,current_sources=docs,analyzer_model=extract,
              recall=lambda *_:["K1"],verify=revoke,compare_model=never)
        self.check_redacted(x)
        never.assert_not_called()

    def test_no_more_comparisons_if_first_revokes(self):
        recorded=[]
        rows=[existing("仅限旧册授权读者可见。",k) for k in ("K1","K2")]
        def compare(s,p):
            recorded.append(p["旧记录"]["编号"])
            rows.clear()
            return {"判定":0,"理由":"待核","旧错已证实":False}
        x=run(QUESTION,{"书":doc(BODY)},existing=rows,analyzer_model=extract,
              recall=lambda *_:["K1","K2"],compare_model=compare)
        self.assertEqual(len(recorded),1)
        self.check_redacted(x)

    def test_withdraw_analyzer_input_after_extract(self):
        docs={"秘密编号":doc(BODY)}
        seen=[]
        def revoke(s,p):
            docs.clear()
            seen.append(True)
            return extract(s,p)
        x=run(QUESTION,docs,analyzer_model=revoke)
        self.assertEqual([True],seen)
        self.check_redacted(x)
        self.assertNotIn("秘密编号",str(x))

    def test_snapshot_of_iterators(self):
        rows,docs=state()
        x=run(QUESTION,{},existing=iter(rows),current_sources=iter(docs.values()),
              recall=lambda *_:["K1"],budget=0)
        self.assertEqual(x["查阅"][0]["编号"],"K1")
        self.assertFalse(x["简报"]["需补查"])
