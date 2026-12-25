"""Exercise the host loop without a model service or any evaluation material."""
import unittest
from unittest.mock import Mock, patch
from team_memory.memory_hub import _supplement
from team_memory.memory_reason import reason


def row(key, text):
    return dict(id=key,version=1,claim=text,limits=[],explanations=[],match='abc',
                refs=[dict(材料编号=key,版本=1,位置='正文',摘句=text)])


class Loop(unittest.TestCase):
    def setUp(self):
        self.x=row('a','样本颜色为橙色。')
        self.y=row('b','记录地点是南区。')
        self.found=dict(hits=[self.x],notice='',truncated=False)
        self.plan=dict(mode='explain',goals=['说明颜色'],refs=[1],bindings=[],conditions=[],steps=[])
        self.a=dict(text=self.x['claim'],primary=True,refs=[1])
        self.b=dict(text='记录地点是西区。',primary=True,refs=[2])
        self.writer=Mock(return_value=dict(sentences=[self.a]))
        self.planner=Mock(return_value=self.plan)
        self.reviewer=Mock(return_value=dict(verdicts=[dict(i=1,supported=True)],complete=True,applicable=True,standalone=[]))
        self.done=Mock()

    def run_qa(self,limit=2):
        def lookup(q):
            return _supplement(q,[self.x,self.y],self.found,'hybrid',limit)
        return reason('颜色和地点是什么？',self.found,[],planner=self.planner,writer=self.writer,
                      reviewer=self.reviewer,lookup=lookup,record=self.done)

    def test_blocked_double_lookup(self):
        self.planner.return_value={'lookup':'记录地点'}
        with patch('team_memory.memory_hub.retrieve',return_value=dict(hits=[self.y])) as get:
            self.assertEqual(self.run_qa()['reasoning']['held'],'plan')
            self.assertEqual(get.call_count,1)
            self.writer.assert_not_called()

    def test_expand_and_reindex(self):
        self.planner.side_effect=[dict(lookup='地点'),dict(self.plan,refs=[2])]
        self.writer.return_value=dict(sentences=[dict(text=self.y['claim'],primary=True,refs=[2])])
        with patch('team_memory.memory_hub.retrieve',return_value=dict(hits=[self.x,self.y])) as get:
            out=self.run_qa()
            get.assert_called_once_with('地点',[self.x,self.y],mode='hybrid',limit=2)
        self.assertEqual(out['used_ids'],['b'])
        self.assertEqual(out['reasoning']['reads'][0]['added'],1)
        self.assertIn('[1]',out['interpretation']['text'])
        self.assertEqual(self.planner.call_args.args[1]['evidence'][1]['摘句'], self.y['claim'])

    def test_bounded_replace(self):
        self.planner.side_effect=[dict(lookup='地点'),self.plan]
        self.writer.return_value=dict(sentences=[dict(text=self.y['claim'],primary=True,refs=[1])])
        with patch('team_memory.memory_hub.retrieve',return_value=dict(hits=[self.y])):
            out=self.run_qa(1)
        self.assertEqual(out['used_ids'],['b'])
        self.assertEqual(len(self.found['hits']),1)
        self.assertTrue(self.found['truncated'])

    def test_empty_can_search(self):
        self.found['hits']=[]
        self.planner.side_effect=[dict(lookup='颜色'),self.plan]
        with patch('team_memory.memory_hub.retrieve',return_value=dict(hits=[self.x])):
            self.assertEqual(self.run_qa()['used_ids'],['a'])

    def test_repair_once(self):
        self.writer.side_effect=[dict(sentences=[dict(self.a,text='颜色编号42')]),dict(sentences=[self.a])]
        r=self.run_qa()
        self.assertEqual(self.writer.call_count,2)
        self.assertEqual(self.writer.call_args.args[1]['correction']['code'],'number')
        self.assertEqual(self.reviewer.call_count,1)
        self.assertEqual(r['status'],'answered')

    def test_reject_unchanged_draft(self):
        self.writer.return_value=dict(sentences=[dict(self.a,text='颜色编号42')])
        r=self.run_qa()
        self.assertEqual(self.writer.call_count,2)
        self.assertEqual(r['reasoning']['held'],'review')
        self.assertNotIn('编号42',str(r))
        self.reviewer.assert_not_called()

    def partial(self, independent):
        self.found['hits'].append(self.y)
        self.planner.return_value=dict(self.plan,goals=['颜色','地点'],refs=[1,2])
        self.writer.return_value=dict(sentences=[self.a,self.b])
        self.reviewer.side_effect=[
          dict(verdicts=[dict(i=1,supported=True),dict(i=2,supported=False)],applicable=False,complete=False,standalone=[1]),
          dict(verdicts=[dict(i=1,supported=True)],independent=independent,safe=True)]
        r=self.run_qa()
        self.assertEqual(self.reviewer.call_count,2)
        self.assertEqual(self.writer.call_count,1)
        self.assertNotIn('西区',str(r))
        return r

    def test_only_verified_fragment(self):
        r=self.partial(True)
        self.assertEqual(r['status'],'clarify')
        self.assertTrue(r['reasoning']['partial'])
        self.assertEqual(r['used_ids'],['a'])
        self.assertIn('橙色',r['interpretation']['text'])
        self.assertNotIn('南区',str(r))

    def test_no_fragment_on_second_veto(self):
        self.assertEqual(self.partial(False)['reasoning']['held'],'review')
