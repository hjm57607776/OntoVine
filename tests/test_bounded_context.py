import unittest
from team_memory.memory_answer import _FACTOR, _specified
from team_memory.memory_recall import split_question

class TestBoundedContext(unittest.TestCase):
    def test_interval_scope_is_whole_or_absent(self):
        for prefix in ('若 t 在区间 [-2, 4] 时','当 y ∈ (1.5，2.8] 时','当 x∈[1,7) 时'):
            match=_FACTOR.match(prefix+'，单位代价为 5%。')
            self.assertEqual(match[1],prefix)
            self.assertFalse(_specified(match[1],prefix.split(',')[0].split('，')[0]))
        self.assertIsNone(_FACTOR.match('闭区间 [0, 3] 的最大值为 5。'))
        self.assertEqual(_FACTOR.match('当超出标准时，附加量为 8%。')[1],'当超出标准时')

    def test_bare_followup(self):
        self.assertEqual(len(split_question('实测磨损量为3 mm。按手册是否要安排更换？请说明依据。')),1)
        self.assertEqual(len(split_question('该方法能否通过复验？请说明理由。')),1)
        self.assertEqual(len(split_question('实测磨损量为3 mm。若用新型号是否要更换？')),2)
        self.assertEqual(len(split_question('两套密封件磨损量分别为1和3 mm。是否需要更换？')),2)
        self.assertEqual(len(split_question('另一台的读数是多少？请说明材料成分。')),2)
