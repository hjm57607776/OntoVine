"""Synthetic citations and proof routes, no model and no benchmark materials."""
import unittest
from team_memory.memory_reason_scope import build_scope, check_scope
from tests.test_memory_reason_scope import cite, item, plan


def step(via, refs, depends=()):
    return dict(goal=1, via=via, refs=list(refs), depends=list(depends))


def evaluate(cs, route, goal="核对关系", active=(), proofs=()):
    p = plan([c["n"] for c in cs], "explain", goals=[goal], route=route, proofs=list(proofs))
    return check_scope("按给出的定义核对关系。", cs, active, p)["ok"]


class Scope08(unittest.TestCase):
    def test_local_hints(self):
        texts = ["历史样本中测得3毫米。", "定义为二者之和。", "报告未给出误差。", "开关损坏时不适用。",
                 "仅限室内。", "面板呈灰色。", "反例中出现偏移。", "假定输入稳定。"]
        cs = [cite(i, text) for i, text in enumerate(texts, 1)]
        kinds = ["sample", "rule", "gap", "exception", "condition", "fact", "counterexample", "inference"]
        self.assertEqual(build_scope(cs, [])["uses"], [dict(ref=i, role=k) for i, k in enumerate(kinds, 1)])
        self.assertFalse(build_scope([dict(cs[0], 可见=False)], [])["uses"])

    def test_counterexample_quoted_and_indirect(self):
        cs = [cite(1, "反例中 x=2。")]
        route = [step("quote", [1]), step("deduce", [], [1])]
        self.assertTrue(evaluate(cs, route, "反例否定全称命题"))
        self.assertFalse(evaluate(cs, route, "证明所有对象符合规律"))
        self.assertTrue(evaluate(cs, [step("contrast", [1])]))

    def test_gap_cannot_support_formula(self):
        cs = [cite(1, "报告未给出功率。"), cite(2, "设 x 为实数。")]
        self.assertTrue(evaluate(cs, [step("gap", [1]), step("deduce", [2])]))
        self.assertFalse(evaluate(cs, [step("quote", [1]), step("deduce", [2], [1])]))
        self.assertFalse(evaluate(cs, [step("contrast", [1]), step("quote", [2], [1]),
                                       step("deduce", [2], [2])]))

    def test_scope_is_local_to_one_step(self):
        cs = [cite(i, "测量响应。", owner=str(i)) for i in (1, 2)]
        active = [item(c, "说法", 主语="仪器", 关系="测量", 宾语="响应", 限定=label, 极性="肯定")
                  for c, label in zip(cs, ["暖机前", "暖机后"])]
        self.assertTrue(evaluate(cs, [step("deduce", [1]), step("deduce", [2])], active=active))
        self.assertFalse(evaluate(cs, [step("quote", [1]), step("deduce", [2], [1])], active=active))
        self.assertTrue(evaluate(cs, [step("contrast", [1, 2])], active=active))

    def test_symbolic_premise(self):
        proof = dict(op=">=", left=1, right=0, refs=[1])
        for text, ok in [("假设 x 是实数。", True), ("仅此一个反例，x=2。", False),
                         ("历史样本中 x=2。", False), ("面板是灰色。", False)]:
            self.assertEqual(evaluate([cite(1, text)], [], proofs=[proof]), ok, text)
        self.assertFalse(evaluate([cite(1, "设 x 为实数。")], [], proofs=[dict(proof, refs=[2])]))

    def test_input_is_scoped_and_untrusted(self):
        cs = [cite(1, "设备甲采用红光。", owner="a"), cite(2, "设备乙采用蓝光。", owner="b")]
        self.assertFalse(evaluate(cs, [step("deduce", [1, 2])]))
        self.assertTrue(evaluate(cs, [step("contrast", [1, 2])]))
        self.assertFalse(evaluate(cs, [step("deduce", [1], [1])]))
        self.assertFalse(evaluate(cs, [step("quote", [3])]))
