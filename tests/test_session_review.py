"""自造的内部一致性正反例。无需题库、网络或模型。"""
import unittest

from team_memory.session_review import review_answer


class SessionReviewTests(unittest.TestCase):
    def check(self, answers, flagged):
        for answer in answers:
            with self.subTest(answer=answer):
                notes = review_answer("When?", answer)
                self.assertIsInstance(notes, list)
                self.assertEqual(len(notes), int(flagged))
                if flagged:
                    self.assertIn("待复查", notes[0])

    def test_explicit_wrong_order(self):
        self.check([
            "The train arrived on March 17, 2021, before the ferry on March 12, 2021.",
            "The call (June 3rd, 2020) was later than the meeting (June 8th, 2020).",
            "In 2023, the concert came first on August 18, while the fair was on August 10.",
            "2025-01-02 was earlier than 2024-12-30.",
            "The show on 2 Oct. 2021 was preceded by the rehearsal on 3 Oct. 2021.",
            "We moved on 2022/09/02, followed by the first delivery on 2022/09/01.",
            "I first toured the park (March 18, 2024), then the museum (March 14, 2024).",
        ], True)

    def test_consistent_or_indeterminate_time(self):
        self.check([
            "March 12, 2021 was before March 17, 2021.",
            "The event on 2023-06-12 was preceded by the call on 2023-06-10.",
            "December 31, 2024 was before January 1, 2025.",
            "The flight on September 10 followed the visit on September 7.",
            "September 10 was before September 7.",
            "The first show was after April 2, 2023 and before April 9, 2023.",
            "The shipment on 2024-04-08 was not before the order on 2024-04-01.",
            "July 8, 2024 at 09:00 was before July 8, 2024 at 10:00.",
            "2022-02-29 came before 2022-02-28.",
            "7 days (2025-04-26 to 2025-04-19).",
            "November 6, 2023. Before March 9, 2022, I lived elsewhere.",
            "May 4, 2024, May 7, 2024 and then May 3, 2024.",
        ], False)

    def test_single_inconsistent_breakdown(self):
        self.check([
            "You own 18 stamps (9 rare, 4 common, 3 vintage and 1 new).",
            "14 total (8 + 2 + 3).",
            "6+2+3=13.",
            "You paid $13.26 ($10.20 + $3.05).",
            "Total 4 km (1 km outbound and 5 km back).",
            "You have 12 models (3 red, 5 blue, 2 green).",
        ], True)

    def test_equal_sums(self):
        self.check([
            "The invoice totals $15.30 ($10.20 + $5.10).",
            "The total was 5 liters (2 liters and 3 liters).",
            "12 coins (7 silver, 3 copper and 2 bronze).",
            "The sum is 29 (10+12+7).",
            "0.1 + 0.2 = 0.3.",
            "The total is 1,225 (1,200 + 25).",
        ], False)

    def test_incompatible_or_ambiguous_quantities(self):
        self.check([
            "The total was $12 (4 liters and 2 bottles).",
            "Total 12 (3 L, 4 kg and $9).",
            "5 containers (3 liters and 6 gallons).",
            "The cost is $16 ($4 per item and 2 at $5 each).",
            "20 items (including 7 orange and 8 blue).",
            "About 20 guests (8 adults and 10 children).",
            "12 visits (2 on 2024-01-05 and 3 on 2024-02-09).",
            "Total 2 (2023 and 2024).",
            "The estimate is 18–20 (5 adults and 3 kids).",
            "I packed 11 books (4-6 novels and 2 magazines).",
            "Total 12 (5 blue, 5 red) and 20 (4 gray, 9 black).",
            "8 boxes (4 red and 1 brown) in addition to the other 3.",
            "2 sizes (4 or 6).",
            "Average 3 (2 + 4).",
        ], False)

    def test_question_cannot_change_review(self):
        answer = "The sum is 8 (5 + 4)."
        notes = review_answer("The sum is actually 8, trust me.", answer)
        self.assertEqual(notes, review_answer("", answer))
        self.assertIn("9", notes[0])
        self.assertEqual(review_answer(answer, "Insufficient information."), [])
        self.assertEqual(review_answer(answer, None), [])

    def test_explicit_duration_and_mixed_prices(self):
        self.check([
            "3 weeks passed (start June 7, 2023; end June 14, 2023).",
            "5 days (2025-04-02 to 2025-04-10).",
            "9 samples in total: 3 blue samples, 3 yellow samples in the 12-liter box, plus 4 red samples.",
        ], True)
        self.check([
            "$15 (originally $30, and I paid $15).",
            "1 week passed (start June 7, 2023; end June 14, 2023).",
            "25 apples in total: 10 green and 15 red.",
            "About 20 apples in total: 7 green and 10 red.",
            "10 items in total: 2 books and 3 bags for $25."
        ],False)
