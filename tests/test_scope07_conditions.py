"""Offline scope checks with synthetic statements and local argument references."""
import unittest

from team_memory.memory_reason_scope import check_scope


def cite(n, text, kind="claim", raw=None):
    return dict(n=n, id="visible", version=1, kind=kind, claim=text, 摘句=raw or text,
                材料编号="demo", 版本=2, 位置=f"段落{n}")


def lit(t, src="q"):
    return dict(src=src, text=t)


def step(op, *args, name="cmp", **kw):
    return dict(op=op, id=name, args=list(args), **kw)


def check(q, refs, steps=(), state=None, evidence="", mode="apply"):
    conditions = [dict(ref=len(refs), state=state, quote=evidence)] if state else []
    plan = dict(mode=mode, refs=list(range(1, len(refs)+1)), conditions=conditions, steps=list(steps))
    return check_scope(q, refs, [], plan)["ok"]


class ConditionTests(unittest.TestCase):
    def setUp(self):
        self.q = "测量压力为11kPa。"
        self.refs = [cite(1, "检测压力。"), cite(2, "压力低于12kPa。", "limit")]
        self.reading, self.bound = lit("11kPa"), lit("12kPa", 2)

    def test_actual_boundary_must_be_compared_in_right_direction(self):
        for op, flip, ok in [("<", False, True), (">", True, True), (">=", True, False),
                             ("<=", False, False), ("==", True, False), (">", False, False)]:
            args = [self.reading, self.bound]
            if flip:
                args.reverse()
            with self.subTest(op=op, flip=flip):
                self.assertEqual(check(self.q, self.refs, [step(op, *args)], "context"), ok)

    def test_ref_alone_is_not_an_operand(self):
        self.assertFalse(check(self.q, self.refs, [step("<", self.reading, self.reading, refs=[2])], "context"))
        self.assertFalse(check(self.q, self.refs, [step("<", self.bound, self.bound)], "context"))
        self.assertFalse(check(self.q, self.refs, [step("<", self.reading, lit("2kPa", 2))], "context"))

    def test_summary_cannot_replace_original_threshold(self):
        refs = [self.refs[0], dict(self.refs[1], 摘句="压力不得低于12kPa。")]
        self.assertFalse(check(self.q, refs, [step("<", self.reading, self.bound)], "context"))

    def test_unit_conversion_carries_provenance_but_math_does_not_preserve_a_bound(self):
        q = "测量压力为11000Pa，单位换成千帕后符合条件吗？"
        values = [step("to_kPa", lit("11000Pa"), name="p"), step("<", "p", self.bound)]
        self.assertTrue(check(q, self.refs, values, "context"))
        other = [step("to_Pa", self.bound, name="v"), step("<", lit("11000Pa"), "v")]
        self.assertTrue(check(q, self.refs, other, "context"))
        fake = [step("sub", self.bound, self.bound, name="v"), step("<", self.reading, "v")]
        self.assertFalse(check(self.q, self.refs, fake, "context"))

    def test_both_interval_ends_are_required(self):
        refs = [self.refs[0], cite(2, "压力高于5kPa且低于12kPa。", "limit")]
        hi = step("<", self.reading, self.bound)
        lo = step(">", self.reading, lit("5kPa", 2), name="lo")
        self.assertFalse(check(self.q, refs, [hi], "context"))
        self.assertTrue(check(self.q, refs, [hi, lo], "context"))

    def test_tested_predicate_cannot_hide_separate_conditions(self):
        compare = [step("<", self.reading, self.bound)]
        cond = cite(2, "当压力低于12kPa时，记录结果。")
        self.assertTrue(check(self.q, [self.refs[0], cond], compare, "context"))
        for text in ("在低温模式下，压力低于12kPa。", "仅在室温，压力低于12kPa。",
                     "压力低于12kPa，仅适用于常温。"):
            with self.subTest(text=text):
                self.assertFalse(check(self.q, [self.refs[0], cite(2, text)], compare, "context"))

    def test_change_of_units_does_not_authorize_a_change_of_object(self):
        refs = [cite(1, "设备甲测量压力。")]
        self.assertTrue(check("设备甲，单位换成千帕。", refs))
        self.assertTrue(check("设备甲读数11000Pa换成kPa。", refs))
        q = "设备甲换成设备乙，单位换成千帕。"
        self.assertFalse(check(q, refs))
        self.assertTrue(check(q, refs, mode="contrast"))
        self.assertFalse(check("设备甲换成无编号原型机。", refs))

    def test_both_inclusion_and_exclusion_must_hold(self):
        refs = [self.refs[0], cite(2, "仅适用于玻璃管，不适用于金属管。", "limit")]
        self.assertTrue(check("玻璃管", refs, state="excluded", evidence="玻璃管"))
        self.assertFalse(check("塑料管", refs, state="excluded", evidence="塑料管"))
        self.assertFalse(check("不是玻璃管", refs, state="excluded", evidence="玻璃管"))
        self.assertFalse(check("玻璃管、金属管", refs, state="excluded", evidence="玻璃管"))

    def test_exception_needs_a_quote_with_negation_and_no_conflict(self):
        refs = [self.refs[0], cite(2, "如果结冰时不得使用。", "limit")]
        self.assertTrue(check("未结冰", refs, state="excluded", evidence="未结冰"))
        self.assertFalse(check("未结冰", refs, state="excluded", evidence="结冰"))
        self.assertFalse(check("先前未结冰，现在结冰", refs, state="excluded", evidence="未结冰"))
        self.assertFalse(check("结冰", refs, state="excluded", evidence="结冰"))

    def test_uncertainty_is_not_a_negative_observation(self):
        refs = [self.refs[0], cite(2, "结冰时不得使用。", "limit")]
        for phrase in ("不能排除结冰", "尚未完全排除结冰", "无法确认无结冰"):
            self.assertFalse(check(phrase, refs, state="excluded", evidence=phrase))

    def test_context_does_not_restore_an_inaccessible_or_stale_quote(self):
        for pending in (dict(current=False), dict(可读=False), dict(status="pending")):
            refs = [self.refs[0], dict(self.refs[1], **pending)]
            self.assertFalse(check(self.q, refs, [step("<", self.reading, self.bound)], "context"))
