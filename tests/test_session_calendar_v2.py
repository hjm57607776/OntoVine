"""合成片段，独立于模型和评测库。"""
from copy import deepcopy
import unittest

from team_memory.session_calendar_v2 import calendar_hints


class SessionCalendar(unittest.TestCase):
    def test_separate_reference_dates_and_literal_spans(self):
        question = "What happened yesterday?"
        rows = [
            dict(id=6, date="2024/03/01 (Fri) 22:10 UTC", text="user: Yesterday I moved.", extra="secret"),
            dict(id=3, date="2024/03/02 (Sat) 01:00", text="user: Today I moved."),
        ]
        old = deepcopy(rows)
        result = calendar_hints(question, "2025/01/01 (Wed) 00:00", rows)
        self.assertEqual([h["source"] for h in result], ["question", 6, 3])
        self.assertEqual([h["date"] for h in result], ["2024-12-31", "2024-02-29", "2024-03-02"])
        for item, text in zip(result, [question]+[r["text"] for r in rows]):
            self.assertEqual(set(item), {"source", "at", "phrase", "date"})
            self.assertEqual(item["at"], text.index(item["phrase"]))
        self.assertEqual(rows, old)

    def test_previous_and_next_are_strict(self):
        for base, expected in [
            ("2024/03/01 (Fri) 22:00", ["2024-02-23", "2024-03-08"]),
            ("2024/02/29 (Thu) 22:00", ["2024-02-23", "2024-03-01"]),
        ]:
            out = calendar_hints("Last Friday and next Friday.", base, [])
            self.assertEqual([x["date"] for x in out], expected)

    def test_offsets(self):
        for phrase, value in [
            ("two weeks ago", "2024-02-16"), ("a week ago", "2024-02-23"),
            ("3 days ago", "2024-02-27"), ("tomorrow", "2024-03-02"),
            ("the day before yesterday", "2024-02-28"), ("day after tomorrow", "2024-03-03")
        ]:
            self.assertEqual(calendar_hints(phrase, "2024/03/01", [])[0]["date"], value)

    def test_periods_do_not_become_dates(self):
        for phrase, first, last in [
            ("Last month", "2024-02-01", "2024-02-29"),
            ("next week", "2024-03-04", "2024-03-10"),
            ("last week", "2024-02-19", "2024-02-25"),
            ("last year", "2023-01-01", "2023-12-31")
        ]:
            self.assertEqual(calendar_hints(phrase, "2024-03-01", []),
                             [{"source":"question", "at":0, "phrase":phrase, "from":first, "to":last}])

    def test_ambiguous_and_existing_dates(self):
        for phrase in ("on March 2, 2024", "March 2, 2024 (yesterday)", "Yesterday, March 2",
                       "last Friday of each month", "last time", "next time", "Friday",
                       "the last few days", "about two weeks ago", "one or two days ago",
                       "1.5 weeks ago", "2-3 days ago", "a couple of weeks ago", "two months ago",
                       "yesterday (2024/03/02)", "last year (2023)"):
            with self.subTest(phrase=phrase):
                self.assertEqual(calendar_hints(phrase, "2024/03/03", []), [])

    def test_invalid_date_and_ambiguous_source(self):
        rows = [dict(id=i, date="2024/02/01", text="today") for i in [1, 1, True, 0]]
        rows.append(dict(id=2, date="unknown", text="yesterday"))
        self.assertEqual(calendar_hints("today", "2023/02/29", rows), [])

    def test_budget_and_deduplication(self):
        rows = [dict(id=i, date="2021/01/02", text="Today, today, yesterday, tomorrow") for i in range(1, 9)]
        hints = calendar_hints("", "", rows)
        self.assertEqual([h["source"] for h in hints], list(range(1,7)))
        self.assertEqual([h["phrase"] for h in calendar_hints("", "", rows[:1])], ["Today", "yesterday"])
