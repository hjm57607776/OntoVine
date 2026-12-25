"""State boundaries of the shared workbench. All tests use disposable data."""
from contextlib import closing
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from team_memory.memory_hub import MemoryHub
from team_memory.memory_dream import review_sample
from team_memory.memory_cycle import checked_review, Cycle
from team_memory.memory_synthesis import interpret


class Interpretation(TestCase):
    def setUp(self):
        self.data = dict(status="answered",citations=[
            dict(n=1,claim="示例仅适用于 2.2 版。",kind="claim"),
            dict(n=2,claim="仅本机。",kind="limit")])
        self.good = {"sentences":[dict(text="仅 2.2 版本机可用。",refs=[1,2])]}
        self.pass_one = {"verdicts":[{"i":1,"supported":True}]}

    def test_check_sees_only_cited_sentences(self):
        check=Mock(return_value=self.pass_one)
        a=interpret("条件？",self.data,lambda *_:self.good,verify=check)
        self.assertEqual(a["state"],"shown")
        self.assertTrue(a["text"].endswith("[1][2]"))
        self.assertEqual(check.call_args.args[1]["draft"][0]["quotes"],["示例仅适用于 2.2 版。","仅本机。"])

    def test_cannot_pass_when_inventing_facts_or_missing_conditions(self):
        for text,refs in [("范围扩大至 4.0。",[1,2]),("仅 2.2 版。",[1]),("无范围。",[3]),("引用[5]",[1,2])]:
            value=interpret("条件？",self.data,lambda *_:dict(sentences=[dict(text=text,refs=refs)]))
            self.assertNotIn("text",value)
        self.data["status"]="clarify"
        self.assertEqual(interpret("情况？",self.data,lambda *_:self.good)["state"],"incomplete")

    def test_reject_missing_repeated_or_negative_checks(self):
        for votes in [[],[dict(i=1,supported=False)], [dict(i=True,supported=True)],
                      [dict(i=1,supported=True)]*2]:
            result=interpret("条件？",self.data,lambda *_:self.good,
                             verify=lambda *_:dict(verdicts=votes))
            self.assertEqual(result["state"],"unverified")
        result=interpret("条件？",self.data,lambda *_:self.good,
                         verify=lambda *_:'{"verdicts":[],"verdicts":[{"i":1,"supported":true}]}')
        self.assertEqual(result["state"],"invalid")

    def test_no_evidence_no_model(self):
        model=Mock()
        self.assertEqual(interpret("?",{"status":"no_evidence","citations":[]},model)["state"],"skipped")
        model.assert_not_called()


class Workbench(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"materials.db"
        self.h=MemoryHub(self.path,"member",SimpleNamespace(key="offline"))
        self.reader=MemoryHub(self.path,"newcomer")

    def call(self,action,reader=False,**kw):
        return (self.reader if reader else self.h).route(action,dict(space="demo",**kw))

    def install(self):
        self.call('form',case="3")
        item=self.call("state")["pending"][0]
        self.call('decide',id=item["id"],decision="accept",checked=True)
        return item["id"]

    def test_amendment_hides_answer_taxonomy_and_old_atoms(self):
        item=self.install()
        props=self.call("taxonomy")
        term=next(t for t in props["pending"] if t["kind"]=="概念" and t["can_accept"])
        self.call("taxonomy_decide",id=term["id"],decision="accept",checked=True)
        self.assertTrue(self.call("taxonomy")["classes"])
        params={"target":"产品手册","reason":"本版待核"}
        plan=self.call("preview",**params)
        self.assertIn(item,plan["affected"])
        with self.assertRaises(ValueError):self.call("apply",**params,token="bad",checked=True)
        event=self.call("apply",**params,token=plan["token"],checked=True)
        self.assertFalse(self.call("state",reader=True)["visible"])
        self.assertFalse(self.call("taxonomy")["classes"])
        self.assertEqual(self.call("ask",question="离线导出",reader=True)["status"],"no_evidence")
        self.assertFalse(self.h._store("demo").existing(self.h._sources("demo"),allowed_ids=set()))
        self.h=MemoryHub(self.path,"member")
        self.assertFalse(self.call("state")["visible"])
        self.call("restore",event=event["event"],checked=True)
        self.assertTrue(self.call("taxonomy")["classes"])
        self.assertEqual(self.call("state",reader=True)["visible"][0]["id"],item)

    def test_cross_role_requests_rejected(self):
        for action in ["cycle","scan","apply","restore","preview","taxonomy","taxonomy_decide","history"]:
            with self.assertRaises(PermissionError):self.call(action,reader=True)
        with self.assertRaises(PermissionError):self.h.route("cycle",{"space":"team","lab":True})
        with self.assertRaises(PermissionError):self.call("scan",send=True)
        with self.assertRaises(PermissionError):self.call("taxonomy_decide",id="invented",decision="accept",checked=True)

    def test_two_separate_events_and_recovery(self):
        self.install()
        a=self.call("scan",lab=True)
        self.assertFalse(a["changed"])
        self.assertEqual([s["target"] for s in a["suggestions"]],["A.draft_speed"])
        changes=[]
        for ident,n in [("W.time",5),("A.draft_speed",2)]:
            opts=dict(lab=True,target=ident,dream=ident.startswith("A"))
            plan=self.call("preview",**opts)
            self.assertEqual(len(plan["affected"]),n)
            with self.assertRaises(ValueError):self.call("apply",**opts,token=plan["token"])
            changes.append(self.call("apply",**opts,token=plan["token"],checked=True))
        self.assertEqual(len(self.call("cycle",lab=True)["state"]["paused"]),7)
        self.assertEqual(len(self.call("state",reader=True)["visible"]),1)
        self.call("restore",lab=True,event=changes[0]["event"],checked=True)
        self.assertEqual(set(self.call("cycle",lab=True)["state"]["paused"]),{"A.draft_speed","A.draft_St"})

    def test_daily_local_review_and_new_feedback(self):
        self.install()
        with patch('team_memory.memory_hub._flash') as network:
            self.call("state")
            self.call("state")
            a=self.call("ask",question="如何离线导出 CSV？",track=True)
            self.call("feedback",query_id=a["query_id"],choice="scope")
            self.call("state")
            self.call("state")
            network.assert_not_called()
        with closing(sqlite3.connect(Cycle(self.path,"demo").logfile)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM rounds").fetchone()[0],2)

    def test_duplicate_keys_one_retry_and_no_automatic_change(self):
        model=Mock(side_effect=['{"suggestions":[],"suggestions":[]}', '{"suggestions":[]}'])
        a=checked_review(review_sample,model)
        self.assertEqual(model.call_count,2)
        self.assertEqual(model.call_args_list[0].args[1],model.call_args_list[1].args[1])
        self.assertTrue(a["retried"])
        self.assertEqual(a["model_status"],"applied")
        self.assertFalse(a["changed"])
        repeated=Mock(return_value="bad")
        self.assertEqual(checked_review(review_sample,repeated)["model_status"],"fallback")
        self.assertEqual(repeated.call_count,2)
        failed=Mock(side_effect=OSError())
        self.assertEqual(checked_review(review_sample,failed)["model_status"],"fallback")
        self.assertEqual(failed.call_count,1)
