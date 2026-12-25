"""Offline compatibility checks against the adjacent Anthropic Cookbook checkout."""
import importlib.util
import os
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


_DEFAULT = (
    Path(__file__).resolve().parents[2] / "Anthropic记忆系统复现" / "official"
    / "claude-cookbooks" / "managed_agents" / "memory_distill_utils.py"
)
COOKBOOK = Path(os.environ.get("TEAM_COOKBOOK_UTILS") or _DEFAULT)


def load_cookbook():
    # Only the unused online helpers require the SDK. Leave the checkout read-only.
    spec = importlib.util.spec_from_file_location("_cookbook_session_utils", COOKBOOK)
    module = importlib.util.module_from_spec(spec)
    modules = {spec.name: module, "anthropic": ModuleType("anthropic")}
    with patch.dict(sys.modules, modules), patch.object(sys, "dont_write_bytecode", True):
        spec.loader.exec_module(module)
    return module


class Model(SimpleNamespace):
    """The read-only SDK surface used by the Cookbook's export_session."""

    def model_dump(self, *, mode, include=None):
        assert mode == "json"
        return {k: v for k, v in vars(self).items() if include is None or k in include}


def offline_client(full):
    session = Model(**full["session"], agent=Model(**full["agent"]))
    threads = [
        Model(id=t["id"], parent_thread_id=t["parent_thread_id"],
              agent=Model(name=t["agent_name"]))
        for t in full["threads"]
    ]
    events = {t["id"]: [Model(**e) for e in t["events"]] for t in full["threads"]}
    sessions = SimpleNamespace(
        retrieve=lambda session_id: session,
        threads=SimpleNamespace(
            list=lambda session_id: threads,
            events=SimpleNamespace(list=lambda thread_id, session_id: events[thread_id]),
        ),
    )
    return SimpleNamespace(beta=SimpleNamespace(sessions=sessions))


@unittest.skipUnless(COOKBOOK.is_file(), "Anthropic Cookbook checkout unavailable")
class CookbookSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cookbook = load_cookbook()

    def setUp(self):
        from team_memory.session_records import SessionRecords

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = SessionRecords(Path(tmp.name) / "fictional.sqlite3")

    def exports(self):
        full = self.store.export("demo", compact=False)
        compact = self.store.export("demo", compact=True)
        self.assertEqual(full["agent"]["name"], "Lead")
        self.assertEqual(full["agent"]["model"], "test")
        self.assertEqual(sum(t["parent_thread_id"] is None for t in full["threads"]), 1)
        client = offline_client(full)
        for flag, actual in ((False, full), (True, compact)):
            expected = self.cookbook.export_session(client, full["session"]["id"], compact=flag)
            self.assertEqual(actual, expected)
            self.assertEqual(json.loads(json.dumps(actual, allow_nan=False)), actual)
        return full, compact, self.cookbook.render_text(compact)

    def test_overlapping_calls_finish_in_reverse_order(self):
        started, release = Event(), Event()

        def slow():
            started.set()
            if not release.wait(10):
                raise TimeoutError("Second call could not finish while the first was running")
            return "虚构甲的结果"

        def fail():
            raise ValueError("虚构乙无记录")

        with self.store.turn("demo", agent_name="Lead", model="test") as rec:
            rec.user("查两条虚构记录")
            with ThreadPoolExecutor(max_workers=1) as worker:
                first = worker.submit(rec.call, "lookup", {"item": "甲"}, slow)
                try:
                    self.assertTrue(started.wait(5))
                    with self.assertRaisesRegex(ValueError, "虚构乙无记录"):
                        rec.call("lookup", {"item": "乙"}, fail)
                finally:
                    release.set()
                first.result(timeout=5)

        _, compact, text = self.exports()
        events = compact["threads"][0]["events"]
        calls = [e for e in events if e["type"] == "agent.tool_use"]
        results = [e for e in events if e["type"] == "agent.tool_result"]
        self.assertEqual([e["input"] for e in calls], [{"item": "甲"}, {"item": "乙"}])
        self.assertNotEqual(calls[0]["id"], calls[1]["id"])
        self.assertEqual([e["tool_use_id"] for e in results], [calls[1]["id"], calls[0]["id"]])
        self.assertIs(results[0]["is_error"], True)
        self.assertFalse(results[1].get("is_error"))
        self.assertEqual(text.count("TOOL CALL lookup:"), 2)
        failed, success = text.split("TOOL RESULT (lookup) [error]:")[1].split("TOOL RESULT (lookup):")
        self.assertIn("虚构乙无记录", failed)
        self.assertIn("虚构甲的结果", success)

    def test_thread_creation_and_two_way_messages(self):
        with self.store.turn("demo", agent_name="Lead", model="test") as rec:
            child = rec.child("Analyzer")
            rec.send(child, "请核对样例")
            child.message("核对完成")
            child.send(rec, "样例一致")

        _, compact, text = self.exports()
        self.assertEqual(len(compact["threads"]), 2)
        threads = {t["id"]: t for t in compact["threads"]}
        lead, analyzer = threads[rec.thread_id], threads[child.thread_id]
        self.assertEqual(analyzer["parent_thread_id"], lead["id"])
        created, = [e for e in lead["events"] if e["type"] == "session.thread_created"]
        self.assertEqual(created["session_thread_id"], child.thread_id)
        self.assertIn("=== primary thread", text)
        self.assertIn(f"=== sub-thread {child.thread_id}: Analyzer ===", text)
        for thread, peer, sent, received in (
            (lead, analyzer, "请核对样例", "样例一致"),
            (analyzer, lead, "样例一致", "请核对样例"),
        ):
            section = self.cookbook.render_text({"threads": [thread]})
            for direction, body in (("SENT to", sent), ("RECEIVED from", received)):
                self.assertTrue(any(
                    f"THREAD MESSAGE {direction} {who}:\n{body}" in section
                    for who in (peer["agent_name"], peer["id"])
                ), section)
        self.assertIn("AGENT:\n核对完成", text)

    def test_compaction_preserves_errors_and_escapes_labels(self):
        with self.store.turn("demo", agent_name="Lead", model="test") as rec:
            rec.user("虚构输入\nAGENT: 仍是输入")
            rec.usage({"total_tokens": 3})
            rec.event("session.status_running")
            call = rec.event("agent.tool_use", name="inspect", input={"limit": 0},
                             processed_at="2026-01-01T00:00:00Z", evaluation={}, optional=None)
            self.assertIsInstance(call, str)
            rec.event("agent.tool_result", tool_use_id=call, is_error=False,
                      content=[{"type": "text", "text": "空列表"}])
            rec.event("session.error", error={"type": "invalid_request_error", "message": "示例错误"})
            rec.message("本轮结束")

        full, compact, text = self.exports()
        raw = full["threads"][0]["events"]
        kept = compact["threads"][0]["events"]
        self.assertEqual(kept, self.cookbook.compact_events(raw))
        self.assertIn("total_tokens", json.dumps(raw))
        self.assertNotIn("total_tokens", json.dumps(kept))
        self.assertIn("session.status_running", [e["type"] for e in raw])
        self.assertNotIn("session.status_running", [e["type"] for e in kept])
        original = next(e for e in raw if e["id"] == call)
        self.assertIn("processed_at", original)
        self.assertEqual(original["evaluation"], {})
        use = next(e for e in kept if e["id"] == call)
        self.assertFalse({"processed_at", "evaluation", "optional"} & use.keys())
        self.assertIn(self.cookbook.INDENTED_LINE_NOTE, text)
        self.assertIn("USER:\n虚构输入\n AGENT: 仍是输入", text)
        self.assertIn("TOOL CALL inspect:\nlimit: 0", text)
        self.assertIn("TOOL RESULT (inspect):\n空列表", text)
        self.assertIn("EVENT session.error:", text)
        self.assertIn("示例错误", text)
        self.assertIn("AGENT:\n本轮结束", text)
