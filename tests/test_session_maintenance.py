import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from formation.grounded_scope import describe
from team_memory.session_maintenance import SessionMaintenance,related_turns
from tests.test_topics_sessions import passage

def row(k,turn=0,**opts):
    return passage(k,turn=turn,profile=describe(''),**opts)

class Incremental(unittest.TestCase):
    def setUp(self):
        self.work=SessionMaintenance(Path(self.enterContext(TemporaryDirectory()))/'active.db')
        self.rows=[row('a'),row('b',1,metadata={'valid_until':'2026-01-02'})]
    def run_at(self,day,write=False):
        return self.work.process('first',lambda:self.rows,today=day,write=write)
    def test_validity_changes_without_a_write(self):
        x=self.run_at('2026-01-02',True)
        self.assertEqual(x['duplicates'],[['a','b']])
        with self.assertRaises(PermissionError):self.run_at('2026-01-03')
        now=self.run_at('2026-01-03',True)
        self.assertEqual(now['topics'][0]['keys'],['a'])
        self.assertEqual((now['written'],now['flags'][0]['kind']),(1,'expired'))
        self.assertEqual(self.run_at('2026-01-03',True)['written'],0)
    def test_duplicate_text_requires_same_speaker_same_context(self):
        self.rows[1]['role']='other'
        self.rows.append(row('c',2,seq=2))
        result=self.run_at('2026-01-01',True)
        self.assertEqual(result['duplicates'],[])
        self.assertEqual(len(result['topics']),2)
        index={r['id']:r for r in self.rows}
        self.assertEqual(related_turns(result['topics'][0],index,['a'],lambda x:True),[])
        with self.assertRaises(PermissionError):
            related_turns(result['topics'][0],index,['c'],lambda x:True)
    def test_can_only_expand_readable_evidence(self):
        result=self.run_at('2026-01-01',True)
        byid={r['id']:r for r in self.rows}
        self.assertEqual(related_turns(result['topics'][0],byid,['a'],lambda x:True),['b'])
        self.assertEqual(related_turns(result['topics'][0],byid,['a'],lambda x:x['id']!='b'),[])
        self.rows[0]['visible']=False
        with self.assertRaises(PermissionError):self.run_at('2026-01-02')
    def test_no_leak_if_bank_or_source_changes(self):
        self.run_at('2026-01-01',True)
        self.rows[1]['text']='Keep the water cold.'
        with self.assertRaises(PermissionError):self.run_at('2026-01-01')
        self.rows[1]['bank']='second'
        with self.assertRaises(PermissionError):self.run_at('2026-01-01',True)
