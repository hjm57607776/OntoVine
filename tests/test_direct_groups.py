"""Structural tests only. The independent live model evaluations have their own sealed files."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from formation.organizer_compare import compare_memories
from formation.organizer_ontology import propose_ontology
from formation.organizer_links import propose_links
from formation.organizer_composite import compose_memory
from tests.test_organizer_compare import handoff
from team_memory.memory_hub import MemoryHub

class Attachments(unittest.TestCase):
    def setUp(self):
        self.data=propose_ontology(compare_memories('怎样复核技术规范？',[handoff('手册','检查仅限本机记录。','检查需要三个步骤。','检查步骤需要结合版本。')]))
        self.one=dict(依据编号='A2',目标编号='A1',关系='解释',理由='检查步骤。')
        self.two=dict(依据编号='A3',目标编号='A2',关系='限制',理由='版本要求。')
    def trial(self,second):
        calls=[]
        def worker(s,p):
            calls.append(p)
            return {'知识关联':[self.one,self.two] if len(calls)==1 else second}
        r=propose_links(self.data,model=worker,discover=True,direct_groups=True)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[1]['需复核的中间编号'],['A2'])
        return r
    def test_silent_drop_cannot_release(self):
        for attempt in ([],[self.one],[self.one,self.two]):
            r=self.trial(attempt)
            self.assertEqual(len(r['关联提案']),2)
            self.assertFalse(compose_memory(r)['复合草稿']['结论'])
    def test_independent_judgment_preserves_direct_limit(self):
        r=self.trial([self.two])
        rows=compose_memory(r)['复合草稿']['结论']
        self.assertEqual(len(rows),2)
        self.assertEqual(next(x for x in rows if x['编号']=='A2')['限制'][0]['编号'],'A3')
        self.assertFalse(r['允许直接写入'])
    def test_triangle_needs_all_direct_restrictions(self):
        scope=handoff('手册','导出检查适用于本机的设备。','导出检查需要本机的完整版本。','导出检查不支持本机的测试版本。')
        data=propose_ontology(compare_memories('导出时如何检查版本？',[scope]))
        ab=dict(self.one,关系='限制')
        ac=dict(self.two,目标编号='A1')
        for edges,expected in [([ab,self.two],0),([ab,self.two,ac],1),([ab,self.two,dict(ac,关系='解释')],0)]:
            r=propose_links(data,model=lambda *_:{'知识关联':edges},discover=True,direct_groups=True)
            rows=compose_memory(r)['复合草稿']['结论']
            self.assertEqual(len(rows),expected)
            if rows:
                self.assertEqual(len(rows[0]['限制']),2)
                self.assertFalse(rows[0]['可单独使用'])
                self.assertTrue(all(not x['可作证据'] for x in rows[0]['限制']))
    def test_explicit_host_only(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'x.sqlite3'
            with self.assertRaises(TypeError):MemoryHub(path,'member',model_port={})
            with self.assertRaises(ValueError):
                MemoryHub(path,'member').route('form',dict(space='team',message='测试',question='测试？',send=True,model_port={'name':'invalid'}))
