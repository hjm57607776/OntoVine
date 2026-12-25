"""From a frozen material set to review, graph navigation and withdrawal. Temp DB only."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from benchmarks.ontology_case import approve
from team_memory.memory_hub import MemoryHub, documents, examples, replay
from tests.test_memory_store import sources, workflow


class Port:
    name = "test"
    def __init__(self):
        self.payloads = []

    def __call__(self, system, payload):
        self.payloads.append(payload)
        k = payload["原子"][0]["编号"]
        return dict(概念=[dict(名称="离线导出",含义="无网络连接时导出本机记录",上位="",依据=[k])],
                    关系=[],别名=[],说法=[],待核=[])


class Bootstrap(unittest.TestCase):
    def test_read_during_first_archive_creation_has_no_grants(self):
        from contextlib import closing
        import sqlite3
        with TemporaryDirectory() as d:
            h=MemoryHub(Path(d)/"new.sqlite3","member")
            h.raw.path.touch()
            self.assertEqual(h._sources("team"), {})
            with closing(sqlite3.connect(h.raw.path)) as db:
                db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY)")
                self.assertEqual(h._sources("team"), {})
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone())


class CompleteEvidence(unittest.TestCase):
    def item(self, text, version=1, question="混合效率", where="记录1"):
        return dict(question=question, refs=[dict(材料编号=where,版本=version,位置="第1行",
                       起=0,止=len(text),摘句=text,消息号="D1")])

    def test_prioritize_nested_whole_quotes_without_changing_direct_hit_slots(self):
        from team_memory.memory_recall import _complete_neighbors
        pool = {"direct":self.item("甲"), "P":self.item("甲改变了入口速度"),
                "Q":self.item("乙改变了入口速度"),
                "A":self.item("甲改变了入口速度，混合效率上升。"),
                "B":self.item("乙改变了入口速度，混合效率没有变化。")}
        ids = ["direct","P","A","Q","B"]
        self.assertEqual(_complete_neighbors(ids,{"direct"},pool),["direct","A","B","P","Q"])
        self.assertEqual(_complete_neighbors(ids,{"direct","P"},pool),["direct","P","A","B","Q"])

    def test_different_locator_scope_or_notes_are_not_covered(self):
        from team_memory.memory_recall import _covers_quotes
        a=self.item("记录")
        for b in [self.item("记录"),self.item("记录。",version=2),self.item("记录。",question="另一问"),
                  self.item("记录。",where="记录2"),self.item("其他记录。")]:
            self.assertFalse(_covers_quotes(b,a))
        self.assertFalse(_covers_quotes(self.item("记录。"),dict(a,limits=[dict(claim="限定")])))
        bad=self.item("记录。")
        bad["refs"][0]["止"]+=1
        self.assertFalse(_covers_quotes(bad,a))

    def test_same_topic_top_hit_does_not_disappear_at_literal_anchor(self):
        from team_memory.memory_graph_recall import expand
        rows=[dict(id=i,version=1,question="原问题",claim="已核陈述") for i in "123"]
        nodes=[dict(id=n,label=n,ids=[]) for n in ("首要概念","共用测量","调整方法","目标观察")]
        edges=[dict(ids=[k],source=src,target=dst,polarity="肯定",relation="有依据的联系")
            for k,src,dst in (("1","首要概念","共用测量"),("2","共用测量","调整方法"),("3","调整方法","目标观察"))]
        graph=dict(nodes=nodes,edges=edges,bindings={e["ids"][0]:[e["source"],e["target"]] for e in edges})
        self.assertIn("3",expand("首要概念",rows,graph,["2","1"],limit=3,hops=1)["added"])
        rows[1]["question"]="另一个问题"
        self.assertNotIn("3",expand("首要概念",rows,graph,["2","1"],limit=3,hops=1)["added"])


class Workbench(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h=MemoryHub(Path(tmp.name)/"isolated.db","member",model_port=Port())
        self.store=self.h._store("team")
        self.docs={}
        access=patch.object(self.h, "_sources",side_effect=lambda space:dict(self.docs))
        access.start()
        self.addCleanup(access.stop)

    def call(self,action,**data):
        return self.h.route(action,dict(space="team",**data))

    def test_rebuild_is_a_draft_and_pinned_to_source_version(self):
        self.docs=sources()
        self.store.save_draft(workflow(self.docs),self.docs)
        ident=self.store.pending(self.docs)[0]["id"]
        with self.assertRaises(PermissionError):
            self.call("remodel",id=ident,send=True)
        self.call("decide",id=ident,checked=True,decision="accept")
        visible=self.store.visible(self.docs)
        with self.assertRaises(PermissionError):
            self.call("remodel",id=ident)
        self.assertEqual(self.call("remodel",id=ident,send=True)["created"],1)
        self.assertEqual(len(self.h._port.payloads[0]["原子"]),2)
        self.assertEqual(self.call("remodel",id=ident,send=True)["created"],0)
        self.assertFalse(self.call("graph")["nodes"])
        approve(self.h)
        self.assertEqual(self.call("graph")["nodes"][0]["label"],"离线导出")
        self.assertEqual(visible,self.store.visible(self.docs))
        self.h.role="newcomer"
        with self.assertRaises(PermissionError):
            self.call("remodel",id=ident,send=True)
        self.h.role="member"
        self.docs=sources(version=3)
        self.assertFalse(self.call("graph")["nodes"])

    def test_change_during_rebuild(self):
        self.docs=sources()
        self.store.save_draft(workflow(self.docs),self.docs)
        approve(self.h)
        ident=self.store.visible(self.docs)[0]["id"]
        def withdraw(*_):
            self.docs.clear()
            return dict(概念=[],关系=[],别名=[],说法=[],待核=[])
        self.h._port=withdraw
        with self.assertRaises(PermissionError):
            self.call("remodel",id=ident,send=True)
        self.assertFalse(self.call("taxonomy")["pending"])

    def test_three_archived_cases(self):
        for c in examples():
            with self.subTest(question=c["question"]):
                self.docs=documents(c)
                self.store.save_draft(replay(c),self.docs)
                approve(self.h)
                g=self.call("graph")
                self.assertTrue(g["edges"])
                self.assertTrue(all(e["assertions"] for e in g["edges"]))
                with patch("team_memory.memory_recall._vectors",return_value={}):
                    ask=lambda **kw:self.call("ask",question=c["question"],**kw)
                    result=ask(lessons=True)
                    self.assertEqual(result["graph"]["edges"],len(g["edges"]))
                    self.assertEqual(result["lessons"]["model_status"],"skipped")
                    self.assertNotIn("graph",ask(graph=False))
                    self.assertNotIn("graph",ask(mode="lexical"))
                    self.assertNotIn("graph",ask(mode="exact"))
                    self.assertNotIn("graph",ask(organized=False))
                    self.assertTrue(ask(limit=1)["matches"])
                    self.assertEqual(len(ask(limit=1)["matches"]),1)
                    self.h.role="newcomer"
                    self.assertTrue(ask()["graph"]["edges"])
                    self.h.role="member"
                self.docs.clear()
                self.assertFalse(self.call("graph")["nodes"])
                self.assertFalse(self.call("ask",question=c["question"],lessons=True)["lessons"]["lessons"])

    def test_review_changed_while_searching(self):
        c=examples()[-1]
        self.docs=documents(c)
        self.store.save_draft(replay(c),self.docs)
        approve(self.h)
        active=self.call("taxonomy")["active"]
        self.assertTrue(active)
        def retire(*a):
            self.call("taxonomy_decide",id=active[-1]["id"],decision="retire",checked=True)
            return {}
        with patch("team_memory.memory_recall._vectors",side_effect=retire), self.assertRaises(PermissionError):
            self.call("ask",question=c["question"],lessons=True)
