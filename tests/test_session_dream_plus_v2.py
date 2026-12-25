"""新入口仅附加提示，单独检查歧义边界。"""
import unittest
from team_memory.session_dream_plus_v2 import _quantity, _duplicate


class AddedChecks(unittest.TestCase):
    def test_count_needs_a_matching_noun(self):
        q = "how many white tiles did i buy?"
        quote = ["i bought 9 white tiles."]
        self.assertTrue(_quantity(q, "you bought 8 white tiles.", quote))
        self.assertIsNone(_quantity(q, "you bought 9 white tiles.", quote))
        self.assertIsNone(_quantity(q, "you bought 8 floor gutters.", quote))
        self.assertIsNone(_quantity(q, "you bought 8 white tiles.", quote + ["i returned one."]))

    def test_distinguish_intended_from_realized(self):
        for q, quote, wrong, right in [
            ("how much did i pay?", "the list price was $75 but i paid $60.", "$75.", "$60."),
            ("what speed did i record?", "the goal was 5 m/s but i recorded 4 m/s.", "5 m/s", "4 m/s"),
            ("what did i measure?", "my target was 5 kg but i measured 3 kg.", "5 kg", "3 kg"),
        ]:
            with self.subTest(q=q):
                self.assertTrue(_quantity(q, wrong, [quote]))
                self.assertIsNone(_quantity(q, right, [quote]))
                self.assertIsNone(_quantity("how much was the target?", wrong, [quote]))

    def test_no_assumption_about_conversion_or_rounding(self):
        for answer, quote in [
            ("1 kg.", "it weighed 1000 g."),
            ("$25", "i paid $20 plus tax."),
            ("roughly 7 kg", "it weighed 6.9 kg."),
            ("€10", "i paid $9."),
            ("2 kg", "it weighed 1-3 kg."),
        ]:
            self.assertIsNone(_quantity("how much was it?", answer, [quote]))

    def test_two_events_on_one_day_can_be_independent(self):
        q = "how many times did i attend the concert?"
        a = "2 concerts."
        first = "i attended the concert on june 15."
        self.assertTrue(_duplicate(q, a, [first, "that june 15 concert was my only concert."]))
        for extra in ("i attended the concert on june 15.",
                      "that june 15 concert was my only concert in the morning.",
                      "i attended another concert on june 15.",
                      "that july 15 concert was my only concert."):
            self.assertIsNone(_duplicate(q, a, [first, extra]))
