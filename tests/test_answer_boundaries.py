import unittest
from team_memory.memory_application import comparisons
from team_memory.memory_synthesis import interpret

class Copying(unittest.TestCase):
    def test_final_reading(self):
        rule="风压达到或超过1.1兆帕时，通过本项。"
        c=dict(kind="claim",n=1,claim=rule,摘句=rule)
        for phrase in ("逐渐升至","缓慢降到","升到","降至"):
            step,=comparisons("风压"+phrase+"1.1MPa时怎么办？",[c])
            self.assertTrue(step['satisfied'])
        for phrase in ("没有升到","尚未升至","从0.7升到","预计降至"):
            self.assertFalse(comparisons("风压"+phrase+"1.1MPa时怎么办？",[c]))

    def test_copied_interval_only(self):
        rule="仅在区间 [-1, 5] 内有保证。"
        c=dict(kind="claim",n=1,claim=rule,摘句=rule)
        def render(t):
            return interpret("范围是什么？",dict(status='answered',citations=[c]),lambda *_:dict(sentences=[dict(text=t,refs=[1])]))['state']
        self.assertNotEqual(render(rule),'invalid')
        for s in (rule+"[1]",rule.replace("5","1"),rule+"[5, 5]"):
            self.assertEqual(render(s),'invalid')
