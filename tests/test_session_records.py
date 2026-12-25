"""Replayable offline checks of raw, compact and durable session records."""
import json
import tempfile
import unittest
from pathlib import Path
from team_memory.session_records import SessionRecords
from cookbook_transcript import CONVERSATION_EVENTS, render_text
from team_memory.evidence import Originals


class RecordTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "sessions.sqlite3"
        self.store = SessionRecords(self.path)

    def test_twelve_event_kinds_and_archive(self):
        with self.store.turn("a", agent_name="Lead", model="offline") as rec:
            rec.user("请核对")
            child = rec.child("Analyzer")
            rec.send(child, "单独核对")
            child.call("search", {}, lambda: {"found": 0})
            child.call("locate", {"n":0}, lambda: False, family="custom")
            child.call("read", {}, lambda: "original", family="mcp", server="files")
            child.event("session.error", error={"message":"missing page"})
            child.send(rec, "returned")
            rec.message("仍待核")
            rec.usage({"input_tokens":4})
        reopened = SessionRecords(self.path)
        path = reopened.save("a", self.folder/"export")
        actual = json.loads((path/"session_export.json").read_bytes())
        self.assertEqual(actual, reopened.export("a",compact=False))
        self.assertIn("local.usage", {e["type"] for t in actual["threads"] for e in t["events"]})
        data = reopened.export("a")
        self.assertEqual({e["type"] for t in data["threads"] for e in t["events"]}, CONVERSATION_EVENTS)
        text = (path/"transcript.txt").read_text(encoding="utf8")
        self.assertEqual(text, render_text(data))
        self.assertIn("TOOL RESULT (files/read):",text)
        self.assertIn("TOOL RESULT (locate):",text)
        self.assertNotIn("local.usage",text)
        self.assertNotIn("unknown tool",text)
        with self.assertRaises(FileExistsError): reopened.save("a",path)

    def test_multiple_turns_retained_and_sessions_separate(self):
        for i in range(9):
            with self.store.turn("a", agent_name="test",model="offline") as rec:
                rec.user("Q"+str(i))
                rec.message("A"+str(i))
        with self.store.turn("b",agent_name="test",model="offline") as other:
            other.user("other")
            with self.assertRaises(ValueError): other.send(rec, "mismatch")
        events = SessionRecords(self.path).export("a")["threads"][0]["events"]
        self.assertEqual(len(events),18)
        self.assertEqual(len({e["turn_id"] for e in events}),9)
        self.assertEqual(events[0]["content"][0]["text"],"Q0")
        with self.assertRaises(KeyError):self.store.export("missing")

    def test_failed_action_then_retry(self):
        originals = Originals()
        with self.store.turn("case", agent_name="tool-test",model="offline") as rec:
            with self.assertRaises(ValueError):
                rec.call("calculate", {"batch":"P1"}, lambda:originals.calculate("P1"))
            val = rec.call("calculate", {"batch":"A"}, lambda:originals.calculate("A"))
        self.assertAlmostEqual(val["st"],0.3)
        events=SessionRecords(self.path).export("case")["threads"][0]["events"]
        self.assertEqual([e['is_error'] for e in events[1::2]],[True,False])
        self.assertEqual([e['tool_use_id'] for e in events[1::2]],[e['id'] for e in events[::2]])
        self.assertEqual(json.loads(events[-1]['content'][0]['text']),val)

    def test_filter_known_sensitive_values(self):
        sensitive = "private-sentinel"
        with self.store.turn("safe",agent_name="test",model="offline") as rec:
            rec.user("Bearer "+sensitive)
            value={"api_key":sensitive, "response":{"password":sensitive,"note":"visible"}}
            self.assertIs(value,rec.call("inspect",{"Authorization":sensitive},lambda:value))
            rec.message("visible",model_output={"reasoning_content":sensitive})
        self.assertNotIn(sensitive.encode(), self.path.read_bytes())
        self.assertIn("visible",render_text(self.store.export("safe")))
        self.assertNotIn(sensitive, json.dumps(self.store.export("safe",compact=False)))

    def test_unfinished_call_not_relabelled_as_success(self):
        with self.store.turn("x",agent_name="test",model="offline") as rec:
            with rec.tool("incomplete",{}): pass
            with rec.tool("failed",{}) as item:
                item.result({"status":"failed"},is_error=True)
                with self.assertRaises(ValueError):item.result("duplicate")
        events=self.store.export("x")["threads"][0]["events"]
        self.assertEqual([e['is_error'] for e in events[1::2]],[True,True])

if __name__=="__main__": unittest.main()
