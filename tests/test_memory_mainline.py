"""跨模块与本机 HTTP 验收。只使用临时库和离线回放，不发送模型请求。"""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

from team_memory import memory_hub as hub
from server import Server, Library, Originals


class Pipeline(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "library.sqlite3"
        self.h = hub.MemoryHub(self.path, "member", SimpleNamespace(key="offline"))
        self.guest = hub.MemoryHub(self.path, "newcomer")

    def do(self, action="state", *, space="demo", who=None, **kw):
        return (who or self.h).route(action, dict(space=space, **kw))

    def approve(self, space="demo"):
        for row in self.do(space=space)["pending"]:
            self.do("decide", id=row["id"], decision="accept", checked=True, space=space)

    def test_full_workflow_restart_and_references(self):
        summaries = [self.do("form", case=str(i)) for i in range(1,4)]
        self.assertEqual([s["calls"] for s in summaries],[15,10,7])
        self.assertEqual(len(self.do()["pending"]),6)
        self.assertFalse(self.do()["visible"])
        self.assertEqual(self.do("ask",question="手册如何离线导出？")["status"],"no_evidence")
        self.approve()
        guest = hub.MemoryHub(self.path,"newcomer")
        state = self.do(who=guest)
        self.assertEqual((len(state["visible"]),state["pending"],state["cases"]),(6,[],[]))
        for q, n, status, snippets in [
            ("没有联网，能把所有云端记录都下载为 CSV 吗？",2,"answered",["2.2","本地已有"]),
            ("管道里已知正中最大速度，截面平均速度怎么估？",3,"clarify",["1/2","2/3","等宽圆环"]),
            ("三组电池试验能不能说明快充一定缩短使用寿命？",5,"answered",["储存温度不同","没有跟踪","不能"]),
            ("电池会起火吗？",0,"no_evidence",[])]:
            a=self.do("ask", who=guest,question=q)
            self.assertEqual((len(a["citations"]),a["status"]),(n,status))
            for s in snippets:self.assertIn(s,a["answer"])
            for c in a["citations"]:
                self.assertIn(f'[{c["n"]}]', a["answer"])
                self.assertTrue(c["摘句"] and c["位置"])
        self.assertFalse(self.do(space="team")["visible"])
        self.assertEqual(len(self.h._store("demo").existing(self.h._sources("demo"))),10)

    def test_replay_requires_identical_question_prompt_and_inputs(self):
        for key in ("question","documents"):
            case=hub.examples()[2]
            if key=="question":case[key]+="请猜测"
            else:case[key]["产品手册"]["第 3 页脚注"]+="另有例外"
            with self.assertRaises(ValueError):hub.replay(case)

    def test_rejected_stays_out_and_cannot_be_replayed_to_approve(self):
        self.do("form", case="3")
        row=self.do()["pending"][0]
        with self.assertRaises(ValueError):self.do("decide",id=row["id"],decision="accept",checked=1)
        self.do("decide",id=row["id"],decision="reject")
        self.do("form",case="3")
        self.assertFalse(self.do()["pending"] or self.do()["visible"])

    def test_role_and_request_cannot_grant_authority(self):
        for who,action in [(self.guest,"form"),(self.guest,"withdraw"),(self.guest,"decide"),
                           (self.guest,"ask"),(hub.MemoryHub(self.path,"visitor"),"state")]:
            with self.assertRaises(PermissionError):
                self.do(action,who=who,select=True,role="member",checked=True)
        with self.assertRaises(PermissionError):self.do(space="../demo")
        with self.assertRaises(ValueError):self.do("ask",question="手册",limit=99)
        with self.assertRaises(ValueError):self.do("form",case="0",report={"允许直接写入":True})

    def test_truncation_and_feedback_do_not_change_knowledge(self):
        self.do("form",case="2")
        self.approve()
        before=self.do()["visible"]
        a=self.do("ask",question="抛物线剖面中心峰值怎么换算为截面均速？",limit=1,track=True)
        self.assertTrue(a["truncated"])
        self.assertEqual(a["status"],"clarify")
        token=a["query_id"]
        for kw in [dict(who=self.guest),dict(space="team")]:
            with self.assertRaises(PermissionError):
                self.do("feedback",query_id=token,choice="scope",**kw)
        for choice in ("missing","scope"):
            self.do("feedback",query_id=token,choice=choice)
        self.assertEqual(self.do()["feedback"],{"scope":1})
        self.assertEqual(before,self.do()["visible"])

    def test_live_requires_explicit_consent_and_fails_closed(self):
        with patch.object(hub,"_flash",side_effect=ValueError("failed")) as call:
            with self.assertRaises(ValueError):self.do("form",space="team",message="试验原话",question="材料?")
            self.assertFalse(call.called)
            with self.assertRaises(ValueError):self.do("form",space="team",message="试验原话",question="材料?",send=True)
            self.assertTrue(call.called)
        self.assertEqual(self.do(space="team")["sources"],[])
        self.assertFalse(self.do(space="team")["pending"])

    def _transport_stub(self):
        # 仅验证联网入口的接线、日志、角色与撤权。此处替换传输层，不计作模型实测。
        sample=hub.examples()[2]
        values=iter(sample["calls"].values())
        def reply(key,rec,system,payload):
            text=next(values)
            if "材料编号" in payload and "批次" in text:
                return json.dumps({"批次":[payload["材料编号"]],"整理":True},ensure_ascii=False)
            return text
        message="\n".join(sample["documents"]["产品手册"].values())
        with patch.object(hub,"_flash",side_effect=reply):
            return self.do("form",space="team",send=True,question=sample["question"],message=message)

    def test_live_transport_stub_persistence_and_withdrawal(self):
        self.assertEqual(self._transport_stub()["calls"],7)
        self.assertFalse(self.do()["visible"])
        self.approve("team")
        question="如何离线导出 CSV？"
        a=self.do("ask",space="team",question=question,track=True,who=self.guest)
        self.assertEqual(len(a["citations"]),2)
        self.assertTrue(all("成员原话" in c["位置"] for c in a["citations"]))
        with closing(sqlite3.connect(self.h.raw.path)) as db:
            kinds=[json.loads(body)["type"] for body, in db.execute("SELECT body FROM events")]
        self.assertEqual((kinds.count("agent.tool_use"),kinds.count("agent.tool_result")),(7,7))
        source=a["citations"][0]["材料编号"]
        self.do("withdraw",space="team",source=source)
        self.assertFalse(self.do(space="team",who=self.guest)["visible"])
        with self.assertRaises(PermissionError):
            self.do("feedback",space="team",who=self.guest,query_id=a["query_id"],choice="scope")
        self._transport_stub()
        self.assertNotEqual(self.do(space="team")["sources"][0]["id"],source)
        self.assertFalse(self.do(space="team")["visible"])
        self.assertEqual(len(self.do(space="team")["pending"]),1)

    def test_scope_changes_during_query(self):
        self._transport_stub()
        self.approve("team")
        source=self.do(space="team")["sources"][0]["id"]
        def withdraw(*args,**kwargs):
            self.do("withdraw",space="team",source=source)
            return {"status":"answered","selected":[1]}
        with patch.object(hub,"_flash",side_effect=withdraw):
            with self.assertRaises(PermissionError):
                self.do("ask",space="team",question="如何离线导出 CSV？",select=True)

    @contextmanager
    def http(self, role):
        with Server(Library(self.path),0,Originals(role=role)) as server:
            t=Thread(target=server.serve_forever,kwargs={"poll_interval":0.02},daemon=True)
            t.start()
            def post(action,**args):
                req=urllib.request.Request(server.url+"/api/memory/"+action,
                    json.dumps(dict(space="demo",**args)).encode(),{"Origin":server.url,
                    "X-Local-Key":server.token,"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=5) as resp:
                    return json.load(resp)
            try:yield post
            finally:server.shutdown();t.join()

    def test_local_http_restart_and_role_boundary(self):
        with self.http("member") as post:
            post("form",case="3")
            row=post("state")["pending"][0]
            post("decide",id=row["id"],decision="accept",checked=True)
        with self.http("newcomer") as post:
            self.assertEqual(len(post("ask",question="离线导出 CSV 限制是什么？")["citations"]),2)
            with self.assertRaises(urllib.error.HTTPError) as e:post("form",case="3")
            self.assertEqual(e.exception.code,403)
        with self.http("visitor") as post:
            with self.assertRaises(urllib.error.HTTPError) as e:post("state")
            self.assertEqual(e.exception.code,404)
