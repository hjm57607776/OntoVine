"""自拟条件对照。只依赖标准库和本轮提供的文本。"""
import json
import operator
import unittest
from itertools import product

from formation.grounded_scope import compare, compare_profiles, describe


class GroundedScopeTests(unittest.TestCase):
    def check(self, status, *pairs):
        for history, question in pairs:
            with self.subTest(history=history, question=question):
                profile = describe(history)
                original = json.dumps(profile, ensure_ascii=False)
                result = compare(question, json.loads(original))
                self.assertEqual(status, result["status"], result)
                self.assertTrue(result["reason"])
                self.assertEqual(result, compare_profiles(describe(question), profile))
                self.assertEqual(original, json.dumps(profile, ensure_ascii=False))

    def test_evidence_survives_round_trip(self):
        p = describe("For batch XY-41, if pressure <= 2.5 kPa, do not reset on v1.12. Wait 30 s.")
        self.assertEqual(["1.12"], p["versions"])
        self.assertEqual(["batch XY-41"], p["objects"])
        self.assertEqual(["2.5 kPa", "30 s"], p["numbers"])
        self.assertEqual(["if pressure <= 2.5 kPa"], p["conditions"])
        self.assertIn("not reset", p["negations"][0])
        self.assertEqual(p, json.loads(json.dumps(p)))

    def test_versions_are_not_decimal_values(self):
        self.check("compatible", ("In v2.4, try this.", "Does it work on version 2.4?"),
                   ("Since v2.9", "v2.10"), ("version >= 2.9", "version = 2.10"),
                   ("v3 or later", "v4"), ("v3+", "v3"),
                   ("Before version 2.2", "v2.1"), ("Tool v3.2", "For Tool v3.2?"))
        self.check("conflict", ("v1", "v11"), ("v2.9+", "v2.8"), ("v2.10", "v2.1"),
                   ("Before v2", "v2"), ("Tool v3.2", "For Tool v3.3?"))
        self.check("unknown", ("Widget v2", "Gadget v3"), ("v2", "v2.1"), ("v2.1", "v2"),
                   ("v1.x", "v2"), ("v2-beta", "v3"), ("v1 through 4", "v3"),
                   ("Upgrade from v1 to v2", "v3"), ("v1", "Compare v2 and v3"),
                   ("Use v2", "Which version?"), ("No version given.", "v2"))

    def test_scope_is_directional(self):
        self.check("compatible", ("count >= 5", "count=5"), ("count >= 5", "count > 5"),
                   ("count > 5", "count >= 6"), ("count < 5", "count < 4"),
                   ("if speed is less than 1.5 m", "speed=1.499 m"),
                   ("if temperature <= 0 °C", "temperature = -3.5 °C"))
        self.check("unknown", ("count > 5", "count >= 5"), ("count = 5", "count >= 5"),
                   ("count <= 5", "count >= 5"), ("count < 6", "count > 4"),
                   ("if count >= 1 and count < 3", "count = 2"))
        self.check("conflict", ("count >= 5", "count < 5"), ("count > 5", "count <= 5"),
                   ("count < 1", "count=1"), ("count = 2", "count > 2"),
                   ("if budget is at most 5 GB", "budget=6 GB"))

    def test_interval_pairs_against_sets(self):
        # 取所有端点、相邻端点的中点和两边界外的代表点。用整数的两倍表示半整数。
        ops = {"=": operator.eq, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
        cases = [(describe(f"k {op} {n}"), {x for x in range(-5, 6) if f(x, 2 * n)})
                 for op, f in ops.items() for n in range(-2, 3)]
        for (query, q), (history, h) in product(cases, repeat=2):
            expected = "compatible" if q <= h else "conflict" if q.isdisjoint(h) else "unknown"
            self.assertEqual(expected, compare_profiles(query, history)["status"], (query, history))

    def test_do_not_unify_unrelated_numbers(self):
        self.check("unknown", ("wait 200 ms", "Can we wait 300 ms?"),
                   ("height=3 m", "width=4 m"), ("limit=10 GB", "limit=10240 MB"),
                   ("limit=1 GB", "limit=1 Gb"), ("limit=1", "limit=2 GB"),
                   ("speed=3 m/s", "speed=4 m/min"), ("size=2 acres", "size=4 hectares"),
                   ("limit=1-5", "limit=3"), ("deadline 2025-01-01", "deadline 2025-02-01"),
                   ("PN-2, limit=4", "PN-3, limit=5"))

    def test_object_alignment(self):
        self.check("compatible", ("For model X-4", "Does model X-4 comply?"),
                   ("group A", "group a"), ("mode=local", "mode=local"))
        self.check("unknown", ("group A", "model B"), ("group A", "Who is eligible?"),
                   ("group A and B", "group B"), ("batch XY-9", "XY-9"),
                   ("group A v3", "v3"), ("group A, v2", "v5"))
        self.check("conflict", ("model X-4", "model X-40"), ("group A", "group B"),
                   ("mode=local", "mode=remote"), ("batch XY-9", "batch XY-10"))

    def test_negated_action_and_queried_state_are_not_input_values(self):
        self.check("compatible", ("With Wi-Fi, enable recovery", "Try again with Wi-Fi?"),
                   ("Without the cache, use disk", "Can this run without cache?"),
                   ("When cache is disabled, wait", "cache=off"))
        self.check("conflict", ("When cache is enabled, wait", "if cache is disabled?"),
                   ("Without Wi-Fi, keep a log", "Can I do this with Wi-Fi?"))
        self.check("unknown", ("Do not switch on v2.", "v3"),
                   ("Cache is disabled.", "Is cache enabled?"),
                   ("Not for group A", "group B"), ("Except for v3", "v4"),
                   ("Without a backup, use this.", "Can we use the method?"))

    def test_free_conditions_cannot_be_dropped(self):
        self.check("unknown", ("If the hatch is closed, proceed.", "Can I proceed?"),
                   ("If the hatch is closed and load <= 5 kg, proceed.", "load=3 kg"),
                   ("if the hatch is closed", "if the hatch is open"), ("", ""), ("run", "run"))
        self.assertEqual("unknown", compare("v3", {})["status"])

    def test_chinese_and_full_width(self):
        self.check("compatible", ("版本２.１以上", "Ｖ２.２"), ("３.２版", "版本3.2"),
                   ("若压力不超过５ｋＰａ，等待。", "压力为４kPa"))
        self.check("conflict", ("甲组", "乙组"), ("版本3之前", "v3"),
                   ("如果压力小于５kPa，停止。", "压力为5kPa"), ("当缓存开启时", "缓存关闭"))
        self.check("unknown", ("不适用甲组", "乙组"), ("仅在低温时使用。", "可以使用吗？"))


if __name__ == "__main__":
    unittest.main()
