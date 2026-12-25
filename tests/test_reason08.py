"""End to end proof and numbering checks with synthetic local inputs."""
from unittest import TestCase
from unittest.mock import Mock
from team_memory.memory_reason import reason,_recoverable_partial
from team_memory.memory_answer import _render
from team_memory.memory_reason_calc import calculate
from tests.test_reason07 import row


class Bridge08(TestCase):
    def setUp(self):
        self.rows=[row('a','试验日为周三。'), row('b','原式 z×z 中的 z 为任意实数。')]
        z=dict(src=2,text='z')
        proof=dict(op='>=',left=['mul',z,dict(z)],right=0,refs=[2])
        self.plan=dict(mode='explain',goals=['平方符号'],steps=[],conditions=[],bindings=[],refs=[2],
                       route=[dict(goal=1,via='deduce',refs=[2],depends=[])],proofs=[proof])
        self.writer=Mock(return_value=dict(sentences=[dict(text='由此推出，(z×z) ≥ 0。',refs=[2],primary=True)]))
        self.reader=Mock(return_value=dict(verdicts=[dict(i=1,supported=True)],applicable=True,complete=True))
    def ask(self,*plans):
        return reason('实数的平方是否非负？',dict(hits=self.rows),[],planner=Mock(side_effect=plans),
                      writer=self.writer,reviewer=self.reader,record=Mock())
    def test_verified(self):
        r=self.ask(self.plan)
        self.assertEqual(r['status'],'answered',r)
        t=r['reasoning']
        self.assertEqual(t['route'][0]['refs'],[1])
        self.assertEqual(t['proofs'][0]['refs'],[1])
        self.assertEqual([a['src'] for a in t['proofs'][0]['left'][1:]],[1,1])
        self.assertEqual(self.plan['proofs'][0]['left'][1]['src'],2)
    def test_cannot_skip(self):
        bad=dict(self.plan,proofs=[dict(self.plan['proofs'][0],op='<')])
        for retry in (bad,dict(self.plan,proofs=[])):
            self.assertEqual(self.ask(bad,retry)['reasoning']['held'],'proof')
        self.writer.assert_not_called()
        self.reader.assert_not_called()
    def test_partial(self):
        t=_recoverable_partial(self.rows,_render(self.rows,[])[1],self.plan,dict(text='实数。[2]'))['reasoning']
        self.assertFalse(t.get('proofs') or t.get('route'))
    def test_rates(self):
        for label,unit in (('千克每秒','kg/s'),('升/秒','L/s')):
            op=dict(id='total',op='add',args=[dict(src='q',text='1 '+label),dict(src=1,text='2 '+unit)])
            self.assertEqual(calculate('输入为 1 '+label+'。',[dict(n=1,摘句='输出为 2 '+unit+'。')],[op])[0]['unit'],unit)
