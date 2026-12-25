import unittest
from team_memory.memory_answer import _value_supported, _attribute_supported

def hit(text, **flags):
    return [dict(claim=text, refs=[{"材料编号":"记录"}], limits=[], explanations=[], **flags)]

class ProcedureReadings(unittest.TestCase):
    def test_sequence_needs_every_named_action(self):
        rows=hit("先冲洗，然后消毒，最后取样。")
        self.assertTrue(_attribute_supported("冲洗、消毒和取样按什么顺序做",rows))
        self.assertFalse(_attribute_supported("冲洗、称重和取样按什么顺序做",rows))
        self.assertFalse(_attribute_supported("冲洗和取样按什么顺序做",hit("冲洗和取样不可省略。")))
    def test_separate_action_and_values(self):
        rows=hit("先等待指针稳定，再记录每台仪器的读数。")
        self.assertTrue(_value_supported("如何依次记录各点读数",rows))
        self.assertFalse(_value_supported("这几个点的读数",rows))
        self.assertFalse(_value_supported("如何依次保存各点读数",rows))
        self.assertFalse(_value_supported("怎样依次记录各点读数",hit("应记录读数。")))
    def test_unrelated_steps_do_not_suffice(self):
        rows=hit("先检查，再记录读数。",match="同题对照")
        self.assertFalse(_value_supported("如何依次记录各点读数",rows))
        self.assertFalse(_attribute_supported("检查和记录按什么顺序做",rows))
        self.assertFalse(_value_supported("如何记录气压读数",hit("先检查，再记录温度读数。")))
