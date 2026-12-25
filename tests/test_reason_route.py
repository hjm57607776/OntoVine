"""Offline contract tests for the integration; no evaluation questions or answer labels."""
from unittest import TestCase
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from team_memory.memory_reason import reason
from team_memory.memory_hub import MemoryHub

def row(key,text):
    return dict(id=key,version=1,claim=text,limits=[],explanations=[],
          refs=[dict(材料编号="报告"+key,版本=1,位置="正文",摘句=text)])
class Route(TestCase):
    def setUp(self):
        self.q='若温差达到 6℃，会报警吗？'
        self.found={'hits':[row('A','电压超过 30V 需要另行检查。'),row('B','温差达到 6℃ 时报警。')]}
        self.plan=dict(mode='apply',goals=['判断是否报警'],refs=[2],bindings=[],conditions=[],
                       steps=[dict(id='x',op='>=',args=[dict(src='q',text='6℃'),dict(src=2,text='6℃')])])
        self.writer=Mock(return_value=dict(sentences=[dict(text='按题设，温差达到 6℃，会报警。',refs=[2],primary=True)]))
        self.verify=Mock(return_value=dict(verdicts=[dict(i=1,supported=True)],applicable=True,complete=True))
    def run_case(self):
        return reason(self.q,self.found,[],planner=Mock(return_value=self.plan),writer=self.writer,
                     reviewer=self.verify,record=Mock())
    def test_single_ref_and_version(self):
        r=self.run_case()
        self.assertEqual(r['used_ids'],['B'])
        self.assertIn('[1]',r['interpretation']['text'])
        self.assertEqual(r['reasoning']['results'][0]['args'][1]['src'],1)
        self.assertTrue(r['reasoning']['results'][0]['value'])
        self.assertEqual(r['citations'][0]['摘句'],self.found['hits'][1]['claim'])
    def test_unverified_draft_hidden(self):
        self.verify.return_value['complete']=False
        r=self.run_case()
        self.assertEqual(r['reasoning']['held'],'review')
        self.assertNotIn('会报警',str(r))
    def test_input_not_in_prompt(self):
        self.plan['steps'][0]['args'][0]['text']='7℃'
        r=self.run_case()
        self.assertEqual(r['used_ids'],[])
        self.writer.assert_not_called()
    def test_empty_and_missing(self):
        self.plan.update(mode='missing',steps=[],refs=[])
        self.assertEqual(self.run_case()['status'],'no_evidence')
        self.found['hits']=[]
        self.assertEqual(self.run_case()['status'],'no_evidence')
        self.writer.assert_not_called()
    def test_capability(self):
        with TemporaryDirectory() as d:
            for role,select in [('newcomer',True),('member',False)]:
                h=MemoryHub(Path(d)/'x.sqlite3',role)
                with self.assertRaises(PermissionError):
                    h.route('ask',dict(space='team',question=self.q,reason=True,select=select,interpret=True))
