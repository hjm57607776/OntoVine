"""Numeric comparisons can be conditions without negating the predicate."""
import unittest
from unittest.mock import Mock
from tests.test_organizer_ontology import incoming, draft
from formation.organizer_ontology import _polarity_issue, propose_ontology

class ThresholdReview(unittest.TestCase):
    original='只有偏差不超过 1.5% 且两项均同向，才能通过检查。'
    def issue(self,claim,scope=None,quote=None,action='判断'):
        row=dict(主语='标准',关系=action,宾语='检查',极性='肯定',限定=scope or claim,依据=['A1'])
        return _polarity_issue(row,{'A1':dict(陈述=claim,原话依据=[dict(摘句=quote or claim)])})
    def test_actual_handoff(self):
        p=draft('标准','检查')
        p['关系']=[dict(名称='判断',起点='标准',终点='检查',依据=['A1'])]
        p['说法']=[dict(主语='标准',关系='判断',宾语='检查',极性='肯定',限定='必须偏差不超过 1.5%，且两项均同向',依据=['A1'])]
        out=propose_ontology(incoming(self.original,'如何判断检查是否通过？'),model=Mock(return_value=p))
        self.assertEqual(out['本体核验']['隔离项'],[])
        self.assertTrue(any(x['类型']=='说法' for x in out['本体提案']))
        self.assertFalse(out['允许直接写入'])
    def test_guard_in_all_positions(self):
        for text in ('条件为 ABC 不超过 1.5%，且两项均同向。','要求 XYZ 不低于 3 kPa。','偏差不大于2时通过。'):
            self.assertEqual(self.issue(text),'')
        for change in ('只有偏差不超过 1.5%','必须偏差不超过 1.5%，且两项均反向',
                       self.original.replace('1.5%','15%'),self.original.replace('1.5%','1.5'),
                       self.original.replace('偏差','电流'),self.original.replace('不超过','不低于')):
            self.assertTrue(self.issue(self.original,scope=change))
            self.assertTrue(self.issue(self.original,quote=change))
    def test_reject_denial_and_uncertainty(self):
        for text in ('要求 ABC 不超过 1.5%，不能证明其他项。','要求 ABC 不超过 1.5%，没有通过。',
                     'ABC 不超过 1.5% 时是否通过？','要求 ABC 不超过约 1.5%。',
                     '要求 ABC 不超过1.5%至2%。','要求 ABC 不超过 1.5%，DEF 不低于1。',
                     '要求 ABC 不超过 1.5%，禁止入库。','要求 ABC 不能证明收敛。'):
            self.assertTrue(self.issue(text), text)
        self.assertTrue(self.issue(self.original,action='超过'))
