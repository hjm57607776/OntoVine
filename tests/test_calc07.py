import unittest

from team_memory.memory_reason_calc import calculate


def lit(text, src="q"):
    return dict(src=src, text=text)


def step(name, op, *args):
    return dict(id=name, op=op, args=list(args))


class LocalEvidence(unittest.TestCase):
    def test_signs_in_formula(self):
        quote = "令增益为 (7−3λ)，仅在给定区间适用。"
        refs = [{"n": 3, "摘句": quote}]
        for operand, op, signed in [("3λ", "sub", "3"), ("−3λ", "add", "-3")]:
            a, b = calculate("取λ=0.4。", refs, [
                step("c", "mul", lit(operand, 3), lit("0.4")),
                step("r", op, lit("(7", 3), "c")])
            entry, = a["resolved"]
            self.assertEqual(entry["value"], signed)
            self.assertIn(entry["excerpt"], quote)
            self.assertEqual(b["value"], "5.8")
            self.assertEqual(b["refs"], [3])

    def test_no_free_coefficients(self):
        for source, operand in [("(-3λ)", "3λ"), ("(6-3λ)", "-3"),
                                ("(6-3)", "3"), ("区域6-3λ", "3λ"),
                                ("(6-3m)", "3m"), ("(6-3λm)", "3λ"),
                                ("(6-3λ)", "6-3λ"), ("(6-3λ)和(6-3λ)", "3λ")]:
            with self.subTest(source=source, operand=operand), self.assertRaises(ValueError):
                calculate(source, [], [step("p", "abs", lit(operand))])

    def test_shared_units_with_exact_context(self):
        source = "另一组作废。压力读数分别为 94、102、118 千帕。请保留记录。"
        rows = calculate(source, [], [step("p", "to_MPa", lit("102")),
                                      step("q", "to_MPa", lit("118 千帕")),
                                      step("d", "sub", "q", "p")])
        self.assertEqual(rows[2]["value"], "0.016")
        self.assertEqual(rows[0]["resolved"], [
            dict(operand=1, value="102", unit="kPa", excerpt="压力读数分别为 94、102、118 千帕")])

    def test_no_guessing_in_list(self):
        for q in ["压力为-12、33帕。", "压力为112、33帕。", "压力为12、33帕每秒。",
                  "压力为12、33帕、4千帕。", "压力为12、33千帕至1兆帕。",
                  "温度和压力分别为12、33帕。", "高度为12、33千帕。",
                  "压力为12、12、33千帕。", "数据为12，另有33千帕。"]:
            with self.subTest(q=q), self.assertRaises(ValueError):
                calculate(q, [], [step("v", "to_Pa", lit("12"))])

    def test_derived_units_and_scientific_values(self):
        q = "密度 2.4 kg/m³，长度 3m，来流 8米每秒，黏度 1.2×10⁻³ 帕秒。"
        r = calculate(q, [], [step("a", "mul", lit("2.4 kg/m³"), lit("8米每秒")),
                              step("b", "mul", "a", lit("3m")),
                              step("c", "div", "b", lit("1.2×10⁻³ 帕秒"))])
        self.assertEqual(r[1]["unit"], "Pa·s")
        self.assertEqual((r[2]["value"], r[2]["unit"]), ("48000", ""))
        r, = calculate("给定 6e-4 Pa·s。", [], [step("a", "abs", lit("6e-4 Pa·s"))])
        self.assertEqual(r["value"], "0.0006")

    def test_reject_truncated_scientific_notation(self):
        for q, text in [("6.4×10⁻³ 帕秒", "6.4"), ("6.4×10⁻³ 帕秒", "10"),
                        ("6.4×10⁻³ 帕秒", "6.4×10⁻³"), ("6e-12", "6e-1"),
                        ("6e-003", "6e-003"), ("6e-12", "-12")]:
            with self.subTest(q=q), self.assertRaises(ValueError):
                calculate(q, [], [step("a", "abs", lit(text))])

    def test_discrete_first_hit(self):
        for op, expected in [("first_abs_lt", "3"), ("first_abs_le", "2")]:
            rec, = calculate("初始偏差-12mm，倍率-50%，阈值3mm。", [], [
                step("a", op, lit("-12mm"), lit("-50%"), lit("3mm"))])
            self.assertEqual((rec["value"], rec["unit"]), (expected, "步"))
        rec, = calculate("初始偏差0，倍率2，阈值1。", [], [
            step("a", "first_abs_lt", lit("0"), lit("2"), lit("1"))])
        self.assertEqual(rec["value"], "0")

    def test_mismatched_and_unreachable(self):
        for threshold in ("0m", "1s", "-2m", "3"):
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                calculate("初值4m，倍率1.0，阈值" + threshold, [], [
                    step("a", "first_abs_le", lit("4m"), lit("1.0"), lit(threshold))])

    def test_signed_gradient_and_inverse(self):
        times = "初压80 kPa，终压44 kPa，距离9m，耗时3s。"
        diff, grad, rate, delta = calculate(times, [], [
            step("d", "sub", lit("44 kPa"), lit("80 kPa")),
            step("g", "div", "d", lit("9m")),
            step("r", "div", "d", lit("3s")),
            step("x", "mul", lit("9m"), "g")])
        self.assertEqual((grad["value"], grad["unit"]), ("-4", "kPa/m"))
        self.assertEqual((rate["value"], rate["unit"]), ("-12", "kPa/s"))
        self.assertEqual((delta["value"], delta["unit"]), (diff["value"], diff["unit"]))

    def test_rates_preserve_scale(self):
        for numerator, denominator, expected in [
            ("16米", "8秒", "m/s"), ("16m/s", "8s", "m/s²"), ("16m/s", "8m", "s⁻¹"),
            ("16K", "8m", "K/m"), ("16℃", "8m", "°C/m"),
            ("16kPa", "8mm", None), ("16m/s", "8mm", None),
            ("16kPa/m", "8m", None), ("16m", "8毫秒", None),
        ]:
            plan = [step("r", "div", lit(numerator), lit(denominator))]
            q = "差为" + numerator + "，间隔为" + denominator + "。"
            with self.subTest(q=q):
                if expected:
                    rec, = calculate(q, [], plan)
                    self.assertEqual((rec["unit"], rec["value"]), (expected, "2"))
                else:
                    with self.assertRaises(ValueError):
                        calculate(q, [], plan)
