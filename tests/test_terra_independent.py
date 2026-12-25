"""Fresh Terra evaluation is isolated, append-only, and fail-closed on bad joins."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from benchmarks import raw_source as intake
from benchmarks import raw_flow as flow
from benchmarks import raw_atoms as extract
from benchmarks import raw_delta as improve
from benchmarks import raw_dream as audit
from benchmarks.raw_source import get,save,sha
class FreshTrial(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory();self.addCleanup(d.cleanup)
        lock=patch.object(intake,'R',Path(d.name));lock.start();self.addCleanup(lock.stop)
        self.k='s003'
        self.x=dict(question='When did the run finish?',date='2025/02/22 (Sat) 10:00',
           lines=[dict(session=0,turn=0,start=0,role='user',date='2025/02/21 (Fri) 12:00',n=1,
                       quote='Yesterday I finished the calibration run.'),
                  dict(session=1,turn=0,start=0,role='user',date='2025/02/16 (Sun) 15:00',n=2,
                       quote='I am planning to calibrate the scale.')],input_sha='x')
        save(self.k,'windows',self.x)
    def test_atom_hold_fallback_keeps_original(self):
        extract.consume(self.k,'1:The run was finished on February 20.')
        before=get(self.k,'atoms')
        self.assertFalse(before['checked'])
        improve.restore(self.k)
        self.assertEqual(get(self.k,'atoms1')['checked'],[[1,self.x['lines'][0]['quote']]])
        self.assertEqual(before,get(self.k,'atoms'))
        self.assertFalse(intake.path(self.k,'types1').exists())
    def test_type_and_edge_scope(self):
        d=flow.decode('Trial=test run|uses@1|Device@1=instrument|pf',2)
        self.assertEqual(d['relations'][0][3],['A1'])
        self.assertEqual(d['groups'][1][2],'plan')
        with self.assertRaises(ValueError):flow.decode('Trial|uses|Device@1|pf',2)
        with self.assertRaises(ValueError):flow.decode('Trial@3',2)
        with self.assertRaises(ValueError):flow.decode('Trial|uses|Trial',1)
    def test_immutable_trace(self):
        extract.consume(self.k,'1');extract.consume(self.k,'1')
        with self.assertRaises(ValueError):extract.consume(self.k,'2')
        with self.assertRaises(ValueError):flow.cited('3|outside',[{},{}])
        with self.assertRaises(ValueError):flow.cited('1,1|duplicated',[{},{}])
    def test_no_evidence(self):
        k=self.k;extract.consume(k,'-');flow.propose(k,'-');flow.publish(k)
        flow.respond(k,'-');flow.dream(k);save(k,'second',dict(changed=False))
        audit.decide(k,'skip');audit.evaluate(k)
        d=get(k,'lead')
        self.assertTrue(d['report']['skipped']);self.assertFalse(d['calls'])
        self.assertFalse(get(k,'audit')['changed'])
    def test_native_dream_proposal_is_read_only(self):
        k=self.k;extract.consume(k,'1,2')
        flow.propose(k,'CalibrationRun=calibration test|||pf');flow.publish(k)
        self.assertTrue(get(k,'pub')['stats']['revoked_ok'])
        flow.respond(k,'1|February 21');flow.dream(k)
        save(k,'second',dict(changed=False))
        original=sha(get(k,'reply'));pub=sha(get(k,'pub'))
        with self.assertRaises(ValueError):audit.decide(k,'scope@1|1|February 20')
        audit.decide(k,'time|1|February 20');audit.evaluate(k)
        result=get(k,'audit');lead=get(k,'lead')
        self.assertTrue(result['changed']);self.assertFalse(result['written'])
        self.assertEqual(lead['report']['model_status'],'applied')
        self.assertEqual(lead['report']['workflow']['inputs_processed'],len(lead['calls']))
        self.assertEqual(original,sha(get(k,'reply')));self.assertEqual(pub,sha(get(k,'pub')))
        self.assertEqual(result['review']['deck']['rows'][1]['hints'][0][1],'2025-02-20')
    def test_new_search_must_not_replace_existing(self):
        k=self.k;extract.consume(k,'1')
        a=get(k,'atoms')
        save(k,'plans',dict(base='',parent=sha(a),extra=[dict(self.x['lines'][1],n=3)]))
        with self.assertRaises(AssertionError):improve.more_atoms(k,'2')
        improve.more_atoms(k,'1')
        self.assertEqual(get(k,'atoms2')['checked'][0],a['checked'][0])
        self.assertEqual(len(get(k,'atoms2')['checked']),2)

    def test_split_long_quote_keeps_offsets_and_relation_roles(self):
        text='\n'.join(['Record offset '+str(i) for i in range(10)]+['']+['Next observation '+str(i) for i in range(10)])
        self.x['lines'][0].update(quote=text,start=48)
        model=flow.decode('Observation|belongsTo|Log|||'.rstrip('|'),1)
        x,a,t,p=flow.pin_long_sources(self.x,dict(checked=[[1,text]]),dict(model=model))
        self.assertEqual(len(p),2)
        for n,c in a['checked']:
            row=x['lines'][n-1];i=row['start']-48
            self.assertEqual(c,text[i:i+len(c)])
            self.assertLessEqual(len(c.splitlines()),16)
        self.assertEqual(t['relations'][0][3],['A1','A2'])
    def test_budgets_use_unbroken_text_and_no_duplicate_context(self):
        from benchmarks.raw_budget import pack,ranked
        a,b=self.x['lines'];n=len(a['quote'])+len(b['quote'])
        for mode in ('initial','secondary','alternating','spread'):
            allrows=ranked([a,a,b],[b,a],mode)
            self.assertEqual(pack(allrows,n)['items'],2)
            self.assertEqual(pack(allrows,n-1)['items'],1)
            self.assertEqual(pack(allrows,1)['items'],0)
    def test_policy_has_no_grading_fields(self):
        from benchmarks.raw_score import choice,RULES
        r=dict(status=['answered']*3+['no_evidence'],reason='time',refs=[[1],[1],[1],[]])
        self.assertEqual(choice('no_retraction',r),2)
        self.assertEqual(choice('all',r),3)
        self.assertTrue(all(choice(k,r) in range(4) for k in RULES))
    def test_unfinished_cannot_be_reported_as_complete(self):
        from benchmarks.raw_score import freeze
        with self.assertRaisesRegex(ValueError,'not finished'):freeze()
if __name__=='__main__':unittest.main()
