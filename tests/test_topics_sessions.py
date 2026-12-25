from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from team_memory.memory_topics import SessionTopics, session_topics


def passage(key, seq=0, turn=0, start=0, text="Keep the water warm.", **fields):
    return dict(bank="first", seq=seq, turn=turn, loc=f"{seq}.{turn}", id=key, text=text,
                start=start, end=start+len(text), role="assistant", **fields)


class SessionIndexTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"会话 目录.sqlite3"
        self.index = SessionTopics(self.path)
        self.rows = [passage("a"), passage("b", start=20), passage("c", start=60),
                     passage("d", turn=2), passage("e", seq=1)]
        self.reader = lambda: self.rows

    def test_contiguous_source_segments_no_question_features(self):
        one, two = session_topics(reversed(self.rows))
        self.assertEqual(one["keys"], ["a", "b", "c", "d"])
        self.assertEqual([s["keys"] for s in one["segments"]], [["a", "b"], ["c"], ["d"]])
        self.assertEqual(two["keys"], ["e"])
        injected = [dict(r, question="exam question", answer="exam reference", score=99) for r in self.rows]
        self.assertEqual(session_topics(injected), [one, two])
        self.index.sync("first", lambda: injected)
        for text in (b"exam question", b"exam reference", b"water warm"):
            self.assertNotIn(text, self.path.read_bytes())

    def test_scoped_incremental_updates_and_restart(self):
        self.assertFalse(self.index.view("first", self.reader)["fresh"])
        self.assertFalse(self.path.exists())
        synced = self.index.sync("first", self.reader)
        self.assertEqual(synced["written"], 2)
        self.assertEqual(self.index.sync("first", self.reader)["written"], 0)
        index = SessionTopics(self.path)
        self.rows[1]["text"] = "Keep the water cold."
        stale = index.view("first", self.reader)
        self.assertFalse(stale["fresh"])
        self.assertEqual(stale["topics"], synced["topics"][1:])
        delta = index.sync("first", self.reader)
        self.assertEqual((delta["written"], delta["unchanged"]), (1, 1))
        self.assertNotEqual(delta["topics"][0]["fingerprint"], synced["topics"][0]["fingerprint"])
        self.rows.append(passage("f"))
        self.assertFalse(index.view("first", self.reader)["fresh"])
        self.rows[-2]["visible"] = False
        delta = index.sync("first", self.reader)
        self.assertEqual((delta["written"], delta["removed"]), (1, 1))
        self.assertNotIn("e", delta["topics"][0]["keys"])
        self.assertTrue(index.view("first", self.reader)["fresh"])

    def test_bank_isolation_including_complete_withdrawal(self):
        second = [dict(r, bank="second") for r in self.rows]
        self.index.sync("first", self.reader)
        self.index.sync("second", lambda: second)
        with self.assertRaises(PermissionError):
            self.index.sync("second", self.reader)
        with self.assertRaises(PermissionError):
            session_topics([*self.rows, *second])
        self.assertEqual(self.index.sync("first", lambda: [])["removed"], 2)
        self.assertTrue(self.index.view("second", lambda: second)["fresh"])
        self.assertFalse(self.index.view("first", self.reader)["topics"])

    def test_unavailable_and_invalid_records(self):
        extra = [passage("p", text="I prefer pizza."), passage("q", kind="request"),
                 passage("v", visible=False), passage("h", kind="hold"), passage("x", active=False)]
        self.assertFalse(session_topics(extra))
        for change in (dict(start=-1), dict(turn=True), dict(end=0)):
            with self.assertRaises(ValueError):
                session_topics([dict(self.rows[0], **change)])
        with self.assertRaises(ValueError):
            session_topics([*self.rows, self.rows[0]])

    def test_recheck_at_read_and_before_commit(self):
        self.index.sync("first", self.reader)
        for method in (self.index.sync, self.index.view):
            drift = deepcopy(self.rows)
            drift[0]["profile"] = {"subject": "other"}
            changing = iter((drift, []))
            with self.assertRaises(PermissionError):
                method("first", lambda: next(changing))
            self.assertTrue(self.index.view("first", self.reader)["fresh"])
