import json
import unittest
from decimal import localcontext

from team_memory.memory_reason_calc import GUIDE, calculate


def lit(text, src="q"):
    return {"src": src, "text": text}


def step(op, *args, name="a", **kwargs):
    return dict(id=name, op=op, args=list(args), **kwargs)


def cite(n, quote):
    return dict(n=n, 摘句=quote, claim="审核摘要中出现9mm")


class ReasonCalculations(unittest.TestCase):
    def test_guide_and_equality_boundary(self):
        q = "甲为-1.2mm，乙为0.8mm。"
        citations = [cite(2, "绝对差不得超过2mm。")]
        steps = json.loads(GUIDE.splitlines()[1])
        for op, expected in [("<", False), ("<=", True), ("==", True),
                             ("!=", False), (">=", True), (">", False)]:
            steps[1]["op"] = op
            trace = calculate(q, citations, steps)
            self.assertEqual(json.loads(json.dumps(trace)), trace)
            self.assertEqual(trace[0]["value"], "2.0")
            self.assertEqual(trace[0]["unit"], "mm")
            self.assertIs(trace[1]["value"], expected)
            self.assertEqual(trace[1]["refs"], [2])
            self.assertEqual(trace[1]["unit"], "")

    def test_decimal_and_transitive_provenance(self):
        q = "初始值为0.1 毫米。"
        c = [cite(3, "偏移量为0.2mm"), cite(1, "上限为0.3毫米"), cite(7, "两者相加")]
        steps = [step("add", lit("0.1 毫米"), lit("0.2mm", 3), refs=[7]),
                 step("==", "a", lit("0.3毫米", 1), name="check")]
        with localcontext() as ctx:
            ctx.prec = 1
            total, check = calculate(q, c, steps)
            self.assertEqual(ctx.prec, 1)
        self.assertEqual(total["value"], "0.3")
        self.assertEqual(total["refs"], [3, 7])
        self.assertIs(check["value"], True)
        self.assertEqual(check["refs"], [1, 3, 7])

    def test_rate_and_ratio(self):
        q = "起点为−2米，终点为6m，历时4秒，另行3s，系数为25％。"
        trace = calculate(q, [], [
            step("sub", lit("6m"), lit("−2米")),
            step("div", "a", lit("4秒"), name="speed"),
            step("mul", lit("3s"), "speed", name="distance"),
            step("mul", "distance", lit("25％"), name="part"),
            step("div", "part", lit("6m"), name="ratio"),
            step("abs", lit("−2米"), name="magnitude"),
        ])
        self.assertEqual([(t["value"], t["unit"]) for t in trace], [
            ("8", "m"), ("2", "m/s"), ("6", "m"), ("1.5", "m"), ("0.25", ""), ("2", "m")])

    def test_bounded_iteration(self):
        for count, expected in [("0次", "5"), ("3步", "-1"), ("100轮", "-195"),
                                ("101次", None), ("-1", None), ("0.5", None), ("3秒", None)]:
            q = "起始5Pa，步长为-2帕，共" + count
            plan = [step("repeat_add", lit("5Pa"), lit("-2帕"), lit(count))]
            if expected is None:
                with self.assertRaises(ValueError):
                    calculate(q, [], plan)
            else:
                self.assertEqual(calculate(q, [], plan)[0]["value"], expected)

    def test_repeat_multiplier(self):
        q = "起始8mm，每步为前值的50%，共3轮"
        plan = [step("repeat_mul", lit("8mm"), lit("50%"), lit("3轮"))]
        trace, = calculate(q, [], plan)
        self.assertEqual((trace["value"], trace["unit"]), ("1.000", "mm"))
        plan[0]["args"][1] = lit("8mm")
        self.assertEqual(trace["args"][1]["text"], "50%")
        with self.assertRaises(ValueError):
            calculate(q, [], plan)

    def test_signed_unit_and_substring_guards(self):
        for q, snippet in [
            ("-13mm", "13mm"), ("− 13mm", "13mm"), ("+13mm", "13mm"),
            ("13毫米", "13"), ("13 mm", "13"), ("13mm", "13m"),
            ("13毫米每秒", "13毫米"), ("13米每秒", "13米"), ("13 m/s", "13 m"),
            ("13光年", "13"), ("13%", "13"), ("13‰", "13"), ("13℃", "13"),
            ("13.2", "13"), ("0.13", "13"), ("1,300", "300"), ("213", "13"),
            ("13e-5", "13"), ("13e-5", "5"), ("ID13", "13"), ("第13条", "13"),
            ("13±1", "13"), ("±13", "13"), ("13和14", "13和14"), ("13和13", "13"),
            ("13", "14"), ("13", ""), ("13", "NaN"), ("13", "1+2"),
        ]:
            with self.subTest(q=q, snippet=snippet), self.assertRaises(ValueError):
                calculate(q, [], [step("abs", lit(snippet))])
        result, = calculate("甲为13和乙为13", [], [step("abs", lit("乙为13"))])
        self.assertEqual(result["value"], "13")

    def test_only_original_quotes(self):
        c = [cite(1, "原件写明8mm。")]
        for arg in [lit("9mm", 1), lit("8mm"), lit("8mm", 2), lit("8mm", True),
                    lit("8mm", 1.0), lit("8mm", "1"), lit("8mm", []),
                    dict(lit("8mm", 1), unit="mm"), 8, "8mm", False]:
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                calculate("题中无数值", c, [step("abs", arg)])

    def test_no_false_precision_or_unit_inference(self):
        for op, left, right in [
            ("div", "1", "3"), ("div", "2", "0"), ("add", "1m", "2mm"),
            ("<=", "1Pa", "2kPa"), ("absdiff", "1Pa", "2"), ("sub", "1", "2s"),
            ("mul", "1kg", "2m"), ("div", "1m", "2kg"),
        ]:
            with self.subTest(op=op, left=left, right=right), self.assertRaises(ValueError):
                calculate(f"甲为{left}，乙为{right}", [], [step(op, lit(left), lit(right))])

    def test_no_unsafe_or_partial_plans(self):
        self.assertEqual(calculate("", [], []), [])
        a = step("abs", lit("2"))
        b = step("abs", "a", name="b")
        plans = [
            None, {}, [None], [[]], [{}], [dict(a, value="99")], [dict(a, args="2")],
            [dict(a, id="1")], [dict(a, op=[])], [dict(a, op="__import__('os')")],
            [dict(a, args=["2*3"])], [a, a], [b, a], [dict(a, refs=[True])],
            [dict(a, refs=[4])], [dict(a, refs="1")], [step("mul", lit("2"))],
            [step("==", lit("2"), lit("3")), b],
            [dict(a, id=f"s{i}") for i in range(13)],
            [a] + [step("mul", f"s{i-1}" if i else "a", f"s{i-1}" if i else "a",
                        name=f"s{i}") for i in range(10)],
        ]
        for plan in plans:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                calculate("甲为2，乙为3", [cite(1, "公式")], plan)


if __name__ == "__main__":
    unittest.main()
