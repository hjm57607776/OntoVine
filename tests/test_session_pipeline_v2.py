"""Offline contract tests: use no benchmark answers, no network and no regular team database."""
import unittest
from copy import deepcopy
from team_memory.session_formation_v2 import extract
from team_memory.session_organize_v2 import review,form,release
from team_memory.session_rescue_v2 import supplement
from team_memory.session_events_v2 import answer

def history():
    return dict(question='How many samples did the two lab trials produce?',date='2026/06/12 (Fri) 13:30',
                lines=[dict(n=1,session=4,turn=2,start=0,date='2026/06/01 (Mon) 08:20',role='user',
                            quote='My first trial produced 12 samples. Retained mass was 7kg.'),
                       dict(n=2,session=6,turn=3,start=0,date='2026/06/02 (Tue) 09:10',role='user',
                            quote='My second trial produced 4 samples.')])
def check(x,facts):
    return review(x,dict(facts=facts),lambda s,p:dict(hold=[],repair=[]))
class Pipeline(unittest.TestCase):
    def test_period_and_units(self):
        x=history()
        v=check(x,[[1,'The retained mass was 9kg.'],[1,'The retained mass was 7kg.'],
                   [2,'The count was 9.'],[2,'The second trial produced 4 samples.']])
        self.assertEqual([a['序号'] for a in v['quarantine']],[1,3])
        self.assertEqual(len(v['checked']),2)
    def test_session_time_is_not_a_quantity(self):
        v=check(history(),[[1,'On 2026/06/01 (Mon), the user reported 12 samples.'],
                           [1,'On 2026/06/02, the user reported 12 samples.']])
        self.assertEqual(len(v['checked']),1)
        self.assertNotIn('2026',v['checked'][0][1])
        self.assertEqual(len(v['quarantine']),1)
    def test_no_label_and_foreign_locator(self):
        x=dict(history(),answer='DONT LEAK',targets=[1,4],classes=['DONT LEAK'])
        def callback(s,p):
            self.assertNotIn('DONT LEAK',str(p))
            return {'facts':[[99,'invented'],[False,'invalid'],[1,'The mass was 7kg.']]}
        a=extract(x,callback)
        self.assertEqual(len(a['facts']),1)
        self.assertEqual(len(a['rejected']),2)
    def test_missing_pass_is_scoped(self):
        x=history();v=check(x,[[1,'Trial one made 12 samples.']])
        def cb(k,s,p,field):
            if k=='supplement':
                self.assertEqual([r[0] for r in p['lines']],[2])
                return dict(facts=[[1,'repeat'],[2,'Trial two made 4 samples.']])
            return dict(hold=[],repair=[])
        result=supplement(x,v,cb)
        self.assertEqual(len(result['checked']),2)
        self.assertEqual(len(v['checked']),1)
    def test_reopened_compound_with_local_types_and_sum(self):
        x=history()
        v=check(x,[[1,'Trial one made 12 samples.'],[2,'Trial two made 4 samples.']])
        def ontology(s,p):
            ids=[a[0] for a in p['atoms']]
            return dict(classes=[['Trial','An experimental run','',ids],['Sample','A specimen','',ids]],
                        relations=[['produces','Trial','Sample',ids]],groups=[[n,'lab','past'] for n in ids])
        o=form(x,v,ontology);pub=release(x,v,o)
        self.assertTrue(pub['stats']['revoked_ok'] and pub['stats']['restored_ok'])
        self.assertEqual(len(pub['view']),2)
        self.assertTrue(all('Sample' in item['classes'] for item in pub['view']))
        def events(s,p):
            self.assertNotIn('lines',p)
            return dict(operation='sum',sources=[1,2],events=[
                dict(key=r['claim'],source=r['id'],value=12 if 'one' in r['claim'] else 4) for r in p['rows']],unit='samples')
        self.assertEqual(answer(x['question'],x['date'],pub['view'],events)['answer'],'16 samples')
        wrong=deepcopy(x)
        wrong['lines'][0]['quote']='Access to the trial has changed.'
        self.assertFalse(release(wrong,v,o)['rows'])
    def test_empty_has_no_read_side_channels(self):
        x=history();v=check(x,[])
        pub=release(x,v,form(x,v,self.fail))
        self.assertEqual(answer(x['question'],x['date'],pub['view'],self.fail)['status'],'no_evidence')
