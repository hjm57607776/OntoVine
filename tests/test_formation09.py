from unittest import TestCase
from reflect_bridge.formation09 import needs_second_pass,select_batch,repeat_prompt

class SecondPassTests(TestCase):
    def test_compare(self):
        one=dict(held=2,missing=False,proposed=1)
        two=dict(held=0,missing=False,proposed=3)
        self.assertTrue(needs_second_pass(one))
        self.assertFalse(needs_second_pass(two))
        self.assertEqual(select_batch({'a':one,'b':two}),'b')
        self.assertEqual(select_batch({'a':two,'b':two}),'a')
        self.assertEqual(select_batch({'a':one,'b':dict(error='stopped')}),'a')
        self.assertIsNone(select_batch({'b':dict(error='stopped')}))
    def test_scope(self):
        for message in ['只负责本体建模','负责排序','只负责材料授权','使用原文复核']:
            self.assertEqual(repeat_prompt(message),message)
        for message in ['分析员','知识关联，依据编号']:
            self.assertTrue(repeat_prompt(message).startswith(message))
            self.assertGreater(len(repeat_prompt(message)),len(message))
