import unittest
from team_memory.memory_reason_calc import calculate

def lit(t):
    return dict(src="q",text=t)

def plan(a,b,op="sub"):
    return [dict(id="v",op=op,args=[lit(a),lit(b)])]

class Counters(unittest.TestCase):
    def test_counter_plus_noun(self):
        op=plan("26 条","12 条")
        item,=calculate("共26 条测温记录，有12 条记录已归档。",[],op)
        self.assertEqual((item["value"],item["unit"]),("14","条"))
    def test_forbid_implicit_conversion(self):
        for txt,a,b in [("26条样本，12条样本","26","12条"),("26条样本，12组样本","26条","12组"),
                        ("26条/秒，12条/秒","26条","12条"),("第26条规则，第12条规则","26条","12条"),
                        ("26条每秒，12条每秒","26条","12条")]:
            with self.subTest(txt=txt),self.assertRaises(ValueError):calculate(txt,[],plan(a,b))
    def test_connective(self):
        self.assertEqual(calculate("旋钮系数按0.3、1.7交替。",[],plan("0.3","1.7","mul"))[0]["value"],"0.51")
        with self.assertRaises(ValueError):
            calculate("旋钮系数为0.3、1.7毫伏。",[],plan("0.3","1.7","mul"))
