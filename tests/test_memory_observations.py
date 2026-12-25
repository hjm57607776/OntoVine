import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from team_memory.memory_observations import Journal
from team_memory.memory_hub import MemoryHub

def row(key,claim,**metadata):
    return dict(id=key,claim=claim,version=1,metadata=metadata,question='q',limits=[],explanations=[],
                refs=[{'材料编号':key,'位置':'1','摘句':claim}])

class JournalTest(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=Path(t.name)/'team.sqlite3'
        self.j=Journal(self.path)
        self.live=[row('a','标准工况的阈值为 3')]
        self.j.reserve(self.live,initialize=True)
        self.live.append(row('b','标准工况的阈值为 3'))
        self.get=lambda:self.live

    def check(self,effect='repeats',model=lambda a,b:'{}'):
        def adapter(input):
            if 'reply' not in input:return dict(system='rules',message='text')
            return dict(actions=dict(creates=[]),effects=dict(O1=effect),kind='lasting')
        return self.j.next(self.get,model,adapter=adapter,choose=lambda fresh,prior:prior)['seq']

    def test_identical_provenance_counts_once(self):
        seq=self.check()
        self.assertFalse(self.j.view(self.live)['fresh'])
        self.assertFalse(self.j.view(self.live)['review'])
        with self.assertRaises(ValueError):self.j.decide(self.get,seq,decision='accept',checked=False)
        self.j.decide(self.get,seq,decision='accept',checked=True)
        group=self.j.view(self.live)['groups'][0]
        self.assertEqual(group['distinct_quotes'],1)
        self.assertEqual(len(group['evidence']),2)
        self.assertEqual(len(self.j.view(self.live)['groups']),1)
        with self.assertRaises(ValueError):self.j.decide(self.get,seq,decision='accept',checked=True)

    def test_revoke_while_deciding(self):
        seq=self.check()
        self.live.pop(0)
        with self.assertRaises(ValueError):self.j.decide(self.get,seq,decision='accept',checked=True)
        self.assertNotIn('O1',str(self.j.view(self.live,member=True)))
        self.assertFalse(self.j.view(self.live)['fresh'])

    def test_changed_while_model_running(self):
        def changed(*args):
            self.live.pop()
            return '{}'
        with self.assertRaises(PermissionError):self.check(model=changed)
        self.assertTrue(self.j.view(self.live)['fresh'])

    def test_model_fails_then_retry(self):
        with self.assertRaises(ValueError):self.check(model=lambda *args:'!')
        self.assertFalse(self.j.view(self.live)['fresh'])
        self.assertTrue(self.check())

    def test_lost_source_after_review(self):
        self.live[1]=row('b','同义改写，另一原件')
        seq=self.check()
        self.j.decide(self.get,seq,decision='accept',checked=True)
        self.live.pop(0)
        view=self.j.view(self.live,member=True)
        self.assertNotIn('标准工况',str(view))
        self.assertFalse(view['history'])
        self.assertFalse(view['fresh'])
        self.assertEqual(len(view['raw']),1)

    def test_repeat_never_retires_other_sources(self):
        self.j.decide(self.get,self.check(),decision='accept',checked=True)
        self.live.append(row('c','替代甲的正式记录'))
        self.j.decide(self.get,self.check('changes'),decision='accept',checked=True,authority=True)
        self.assertEqual({m['main']['id'] for m in self.j.view(self.live)['groups']},{'b','c'})
        self.live.append(row('d','再次确认'))
        self.check()
        prior=self.j.view(self.live,member=True)['review'][0]['prior']
        self.assertNotIn('a',[v['id'] for v in prior])
        self.live.pop(1)
        self.assertFalse(self.j.view(self.live)['fresh'])

    def test_recheck_before_model(self):
        def hook(request):
            self.live.pop()
            return {'system':'x','message':'x'}
        with self.assertRaises(PermissionError):
            self.j.next(self.get,lambda *a:self.fail('model got stale material'),adapter=hook,choose=lambda r,p:p)

    def test_checked_replacement(self):
        self.live[1]=row('b','新阈值为 1')
        seq=self.check('changes')
        with self.assertRaises(ValueError):self.j.decide(self.get,seq,decision='accept',checked=True)
        self.j.decide(self.get,seq,decision='accept',checked=True,authority=True)
        self.assertEqual([z['main']['id'] for z in self.j.view(self.live)['groups']],['b'])
        self.assertEqual(self.j.view(self.live,member=True)['history'][0]['previous'],['a'])
        self.assertEqual(len(self.live),2)

    def test_conflict_same_day_and_draft(self):
        base=dict(family='管道',status='published',issued='2026-01-02')
        for i,alt in enumerate([{},dict(issued='2026-01-01'),dict(issued='2026-02-02',status='draft'),
                              dict(issued='2026-02-02',family='另一产品'),dict(issued='2026-02-02',supersedes=[])]):
            self.j=Journal(self.path.with_name(f'{i}.db'))
            self.live=[row('a','甲',doc='old',**base)]
            self.j.reserve(self.live,initialize=True)
            self.live.append(row('b','乙',**{**base,'doc':'new','supersedes':['old'],**alt}))
            seq=self.check('changes')
            with self.assertRaises(ValueError):self.j.decide(self.get,seq,decision='accept',checked=True,authority=True)
            self.j.decide(self.get,seq,decision='separate',checked=True)
            self.assertEqual(len(self.j.view(self.live)['groups']),2)

    def test_gateway_read_and_access(self):
        h=MemoryHub(self.path.with_name('gateway.db'),'member')
        v=dict(space='team')
        self.assertEqual(h.route('observation_start',dict(v,checked=True)),{'registered':0})
        self.assertTrue(h.route('observations',v)['fresh'])
        with self.assertRaises(ValueError):h.route('consolidate',v)
        guest=MemoryHub(h.path,'newcomer')
        self.assertTrue(guest.route('observations',v)['fresh'])
        for act in ['consolidate','observation_start','observation_decide']:
            with self.assertRaises(PermissionError):guest.route(act,dict(v,checked=True))
