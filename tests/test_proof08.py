import unittest
from team_memory.memory_proof import verify
from team_memory.memory_reason_calc import calculate

C = [{"n": 1, "摘句": "无量纲实数 x、r、e_n，倍率 0.5。距离 y=3m。"},
     {"n": 2, "摘句": "另一种 x"}]


def atom(text, src=1):
    return {"src": src, "text": text}


def proof(lhs, rhs, op="identity", refs=None):
    return {"op": op, "left": lhs, "right": rhs, "refs": refs or [1]}


X, R, E = map(atom, ("x", "r", "e_n"))


class TestProof08(unittest.TestCase):
    def test_identity(self):
        p = proof(["mul", ["add", X, 1], ["sub", X, 1]], ["sub", ["mul", X, X], 1])
        result, = verify("", C, [p], [], [1])
        self.assertEqual(result["formula"], "((x+1)×(x−1)) = ((x×x)−1)")
        self.assertTrue(result["value"])

    def test_iteration(self):
        p = proof(["mul", R, ["mul", R, E]], ["mul", ["mul", R, R], E])
        self.assertIn("e_n", verify("", C, [p], [], [1])[0]["formula"])

    def test_minimum(self):
        z = ["sub", X, 1]
        square = ["mul", z, z]
        verify("", C, [proof(square, 0, ">=")], [], [1])
        with self.assertRaises(ValueError):
            verify("", C, [proof(square, 0, ">")], [], [1])

    def test_invalid(self):
        for expr in (False, 9, "x", "exec()", atom("n"), atom("z"), atom("m"),
                     atom("3m"), atom("y"), atom("x", 2), ["div", X, X],
                     ["div", X, 0], ["add", X, 0, X]):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                verify("", C, [proof(expr, expr)], [], [1, 2])

    def test_no_unsupported_assertions(self):
        for p in (proof(X, 1), proof(X, 0, ">="), proof(0, 0),
                  proof(X, atom("x", 2), refs=[1, 2])):
            with self.assertRaises(ValueError):
                verify("", C, [p], [], [1, 2])

    def test_step_replay(self):
        a = atom("0.5")
        results = calculate("", C, [{"id": "v", "op": "add", "args": [a, a]}])
        p = proof("v", 1)
        verify("", C, [p], results, [1])
        results[0]["value"] = "9"
        with self.assertRaises(ValueError):
            verify("", C, [p], results, [1])

    def test_bounded(self):
        term = X
        for _ in range(11):
            term = ["neg", term]
        for batch in ([proof(term, term)], [proof(X, X)]*7):
            with self.assertRaises(ValueError):
                verify("", C, batch, [], [1])
