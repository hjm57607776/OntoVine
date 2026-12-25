"""Contract checks with locally constructed lab notes. No model service."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from team_memory.session_events_v2 import answer, ABSTAIN


WHEN = "2026/03/02 (Mon) 09:30"


def note(text, date="2026/02/28 (Sat) 21:05", **changes):
    row = dict(claim=text, quote=text, role="user", classes=["observation"],
               group="lab", status="past", date=date)
    row.update(changes)
    return row


def read(notes, response, question="What did we record?"):
    reader = Mock(return_value=response)
    result = answer(question, WHEN, notes, reader)
    reader.assert_called_once()
    json.dumps(result, allow_nan=False)
    return result


class SessionEventTests(unittest.TestCase):
    def test_only_approved_projection_and_one_reader_with_own_reference_dates(self):
        notes = [
            note("I measured the ceramic sample yesterday.", private="SECRET"),
            note("Do not treat the old profile as final.", status="denial"),
            note("Consider a different sample today.", role="assistant", status="advice",
                 date="2026/03/01 (Sun) 18:00"),
        ]
        before = deepcopy(notes)
        model = Mock(return_value=dict(operation="direct", answer="The ceramic sample.",
                                      sources=[1], events=[]))
        r = answer("Which sample did I measure three days ago?", WHEN, notes, model)
        model.assert_called_once()
        system, payload = model.call_args.args
        self.assertIn("Do not treat", json.dumps(payload))
        self.assertNotIn("Do not treat", system)
        self.assertNotIn("SECRET", json.dumps(payload))
        self.assertEqual([i["id"] for i in payload["rows"]], [1, 2, 3])
        hints = {h["source"]: h["date"] for h in payload["calendar_hints"]}
        self.assertEqual(hints, {1: "2026-02-27", 3: "2026-03-01", "question": "2026-02-27"})
        self.assertEqual((r["sources"], r["operation"]), ([1], "direct"))
        self.assertEqual(r["checks"]["calls"], 1)
        self.assertFalse(r["checks"]["semantic_verified"])
        payload["rows"][0]["classes"].append("mutated")
        self.assertEqual(before, notes)

    def test_empty_or_withdrawn_skips_request(self):
        model = Mock()
        for rows in ([], [note("Old data", status="revoked")]):
            r = answer("What was the reading?", WHEN, rows, model)
            self.assertEqual((r["status"], r["answer"], r["sources"]),
                             ("no_evidence", ABSTAIN, []))
        model.assert_not_called()

    def test_skip_revoked_without_renumbering(self):
        notes = [note("Retired record", status="paused"), note("Use run A.")]
        reader = Mock(return_value=dict(operation="direct", answer="A", sources=[2]))
        r = answer("Which run is active?", WHEN, notes, reader)
        self.assertEqual([v["id"] for v in reader.call_args.args[1]["rows"]], [2])
        self.assertEqual(r["sources"], [2])
        for k in [1, 0, 3, -1, True, "2", 2.0, None]:
            with self.subTest(k=k):
                result = read(notes, dict(operation="direct", answer="A", sources=[k]))
                self.assertEqual((result["status"], result["sources"]), ("invalid", []))

    def test_no_reference_no_statement(self):
        notes = [note("No test performed.")]
        r = read(notes, dict(operation="abstain", answer="", sources=[], events=[]))
        self.assertEqual(r["status"], "no_evidence")
        for v in [dict(operation="direct", sources=[], answer="A"),
                  dict(operation="direct", sources=[1], answer=ABSTAIN),
                  dict(operation="run", answer="invalid operation"),
                  dict(operation="abstain", sources=[1]), None, 2, []]:
            self.assertEqual(read(notes, v)["status"], "invalid")

    def test_same_source_two_events_repeated_elsewhere(self):
        notes = [note("We found defects X and Y."), note("We saw X again.")]
        events = [dict(key="X", source=1), dict(key=" Y ", source=1), dict(key="x", source=2)]
        r = read(notes, dict(operation="count", events=events, unit="defects",
                             answer="99 defects", sources=[1, 2]), "How many different defects?")
        self.assertEqual(r["answer"], "2 defects")
        self.assertEqual(r["sources"], [1, 2])
        self.assertEqual(r["events"][0]["sources"], [1, 2])
        self.assertEqual((r["checks"]["duplicates"], r["checks"]["distinct"]), (1, 2))
        events[0]["value"] = 5
        self.assertEqual(read(notes, dict(operation="count", events=events))["status"], "invalid")

    def test_signed_decimal_local_sum_no_double_counting(self):
        notes = [note("Electrode A gained 0.1 g, electrode B gained 0.2 g."),
                 note("The reported increase for B is still 0.2 g. C lost 0.05 g.")]
        events = [dict(key="A", source=1, value=0.1),
                  dict(key="B", source=1, value=0.2),
                  dict(key="b", source=2, value="0.20"),
                  dict(key="C", source=2, value=-0.05)]
        r = read(notes, dict(operation="sum", events=events, unit="g", answer="0.45 g"))
        self.assertEqual(r["answer"], "0.25 g")
        self.assertEqual(r["sources"], [1, 2])
        self.assertEqual(r["events"][1]["sources"], [1, 2])

    def test_unsupported_quantities_and_conflicting_mentions(self):
        notes = [note("The gain was 6 mg."), note("I have a different reading for it.")]
        for v in [True, "2+2", "6mg", "1e999", "NaN", 1e100, float("inf"), [], None]:
            event = dict(key="mass", source=1, value=v)
            with self.subTest(value=v):
                self.assertEqual(read(notes, dict(operation="sum", events=[event]))["status"],
                                 "invalid")
        mixed = [dict(key="mass", source=1, value=6, unit="g")]
        self.assertEqual(read(notes, dict(operation="sum", unit="mg", events=mixed))["status"],
                         "invalid")
        conflict = [dict(key="mass", source=1, value=6), dict(key="mass", source=2, value=2)]
        r = read(notes, dict(operation="sum", events=conflict))
        self.assertEqual((r["status"], r["sources"]), ("no_evidence", []))

    def test_order_by_event_date_not_mention_date(self):
        notes = [note("Sensor B went online on Feb 21. C followed on Feb 24."),
                 note("The earlier sensor A went online on Feb 14.", date=WHEN)]
        events = [dict(key="B", source=1, date="2026-02-21"),
                  dict(key="C", source=1, date="2026-02-24"),
                  dict(key="A", source=2, date="2026-02-14")]
        for operation, expected in (("first", "A"), ("last", "C"), ("order", "A → B → C")):
            r = read(notes, dict(operation=operation, events=events))
            self.assertEqual(r["answer"], expected)
            self.assertEqual(r["checks"]["ordered"], ["A", "B", "C"])

    def test_missing_precision_or_operand_is_not_an_order(self):
        notes = [note("A passed in February. B passed on Feb 16.")]
        events = [dict(key="A", source=1, date="2026-02"),
                  dict(key="B", source=1, date="2026-02-16")]
        for op in ("first", "last", "order", "elapsed"):
            r = read(notes, dict(operation=op, unit="days", events=events))
            self.assertEqual(r["status"], "no_evidence")
        r = read(notes, dict(operation="first", events=events[:1]))
        self.assertEqual(r["status"], "no_evidence")

    def test_elapsed_uses_calendar_not_model_arithmetic(self):
        notes = [note("Test started Feb 28 at 18:15 and finished March 1 at 00:45.")]
        events = [dict(key="start", source=1, date="2026-02-28T18:15"),
                  dict(key="finish", source=1, date="2026-03-01T00:45")]
        for unit, out in (("hours", "6.5 hours"), ("minutes", "390 minutes"), ("days", "1 day")):
            result = read(notes, dict(operation="elapsed", unit=unit, events=events, answer="wrong"))
            self.assertEqual(result["answer"], out)
        events[1]["date"] = "2026-02-29"
        self.assertEqual(read(notes, dict(operation="elapsed", unit="days", events=events))["status"],
                         "invalid")

    def test_elapsed_question_date_anchor_is_not_a_citation(self):
        notes = [note("I started monitoring on February 28.")]
        events = [dict(key="start", source=1, date="2026-02-28"),
                  dict(key="today", date="question")]
        r = read(notes, dict(operation="elapsed", unit="days", events=events), "How many days ago?")
        self.assertEqual(r["answer"], "2 days")
        self.assertEqual(r["sources"], [1])
        self.assertEqual(r["events"][1]["anchor"], "question")
        events[1]["source"] = 0
        self.assertEqual(read(notes, dict(operation="elapsed", unit="days", events=events))["status"],
                         "invalid")

    def test_transport_failure_does_not_retry_or_become_abstention(self):
        reader = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            answer("What did the analyzer say?", WHEN, [note("ok")], reader)
        reader.assert_called_once()


if __name__ == "__main__":
    unittest.main()
