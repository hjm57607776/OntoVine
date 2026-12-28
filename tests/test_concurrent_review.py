"""An in-flight model cannot hold the project writer or publish stale work."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from team_memory import memory_hub
from team_memory.dialogue import Dialogue
from team_memory.memory_cycle import Cycle


class ConcurrentReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "materials.db"
        self.connection = SimpleNamespace(key="offline")
        self.hub = memory_hub.MemoryHub(self.path, "member", self.connection)
        self.peer = memory_hub.MemoryHub(self.path, "member", SimpleNamespace(key="peer"))
        self.assertIs(self.hub.writer, self.peer.writer)
        self.store = self.hub._store("team")
        self.seed(self.hub)
        self.docs = self.hub._sources("team")
        self.source, = self.docs
        item, = self.store.pending(self.docs)
        self.owner = item["id"]
        self.hub.route("decide", dict(space="team", id=self.owner, decision="accept", checked=True))

    def seed(self, hub):
        sample = memory_hub.examples()[2]
        replies = iter(sample["calls"].values())

        def reply(call, rec, system, payload):
            text = next(replies)
            if "材料编号" in payload and "批次" in text:
                return json.dumps(dict(批次=[payload["材料编号"]], 整理=True), ensure_ascii=False)
            return text

        with patch.object(memory_hub, "_flash", side_effect=reply):
            hub.route("form", dict(space="team", send=True, question=sample["question"],
                                        message="\n".join(sample["documents"]["产品手册"].values())))

    def action(self, name):
        return self.hub.route(name, dict(space="team", send=True, id=self.owner,
                                         message="复查新材料。", question="新材料有何变化？"))

    def withdraw_while_blocked(self, name):
        started, resume = Event(), Event()

        def slow(*args):
            started.set()
            if not resume.wait(10):
                raise AssertionError("timed out waiting for withdrawal")
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=slow) as request, \
                ThreadPoolExecutor(max_workers=2) as executor:
            task = executor.submit(self.action, name)
            try:
                if not started.wait(5):
                    task.result(timeout=3)
                    self.fail("no model request")
                # Same project, same writer. Withdrawal must finish while
                # the original call is still waiting for a response.
                withdrawal = executor.submit(self.peer.route, "withdraw",
                                             dict(space="team", source=self.source))
                self.assertTrue(withdrawal.result(timeout=3)["withdrawn"])
                self.assertFalse(task.done())
            finally:
                resume.set()
            with self.assertRaises(PermissionError):
                task.result(timeout=8)
            self.assertEqual(request.call_count, 1)
        self.assertEqual(self.hub._sources("team"), {})
        self.assertFalse(self.store.visible({}))
        self.assertFalse(self.store.pending(self.docs))

    def test_form_and_withdraw_use_short_independent_writes(self):
        self.withdraw_while_blocked("form")

    def test_remodel_rechecks_owner_and_cannot_save_after_withdrawal(self):
        with patch("team_memory.memory_remodel.save") as save:
            self.withdraw_while_blocked("remodel")
            save.assert_not_called()

    def test_scan_cannot_save_even_if_the_workflow_catches_a_revocation(self):
        def recover(inputs, *, model, wrapper):
            try:
                model("复盘", {"材料": "试验"})
            except PermissionError:
                pass
            return dict(workflow={"failures": 0}, index="", pages={}, selected=[self.owner],
                        suggestions=[dict(target=self.owner, origin="old", reason="旧快照")])

        with patch("team_memory.memory_cycle.execute", side_effect=recover):
            self.withdraw_while_blocked("scan")
        with closing(sqlite3.connect(Cycle(self.path, "team").logfile)) as db:
            for table in ("rounds", "alerts", "directory"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_recheck_active_definitions_after_last_reply_before_draft_commit(self):
        term = next(t for t in self.hub.route("taxonomy", {"space": "team"})["pending"]
                    if t["kind"] == "概念" and t["can_accept"])

        def change(*args, **kwargs):
            self.peer.route("taxonomy_decide", dict(space="team", id=term["id"],
                                                    decision="accept", checked=True))
            return {"简报": {"草稿已交回": True, "结束原因": "完成"}, "轨迹": []}

        with patch.object(memory_hub, "workflow", side_effect=change), \
                patch.object(memory_hub.MemoryStore, "save_draft") as save:
            with self.assertRaises(PermissionError):
                self.action("form")
            save.assert_not_called()
        self.assertEqual(self.hub._sources("team"), self.docs)

    def test_new_connection_or_revoked_identity_stops_an_in_flight_task(self):
        allowed = True
        self.hub.authorization_check = lambda: allowed

        def revoke(*args, **kwargs):
            nonlocal allowed
            allowed = False
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=revoke) as send:
            with self.assertRaises(PermissionError):
                self.action("form")
            self.assertEqual(send.call_count, 1)
        allowed = True

        def reconnect(*args, **kwargs):
            self.connection.key = "replacement"
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=reconnect) as send:
            with self.assertRaises(PermissionError):
                self.action("form")
            self.assertEqual(send.call_count, 1)
        self.assertEqual(self.hub._sources("team"), self.docs)
        self.assertFalse(self.store.pending(self.docs))

    def test_disconnect_and_reenter_same_key_invalidates_original_call(self):
        dialogue = Dialogue(Mock(path=self.path), Mock())
        key = "sk-" + "X"*15
        dialogue.configure(key)
        self.hub.dialogue = dialogue
        previous = dialogue.connection

        def reconnect(*args):
            dialogue.configure("")
            dialogue.configure(key)
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=reconnect) as send:
            with self.assertRaises(PermissionError):
                self.action("form")
            self.assertEqual(send.call_count, 1)
        self.assertIsNot(previous, dialogue.connection)
        self.assertEqual(self.hub._sources("team"), self.docs)
        self.assertFalse(self.store.pending(self.docs))

    def test_reauthorizing_identical_content_does_not_resume_old_call(self):
        def reauthorize(*args):
            self.peer.route("withdraw", dict(space="team", source=self.source))
            self.seed(self.peer)
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=reauthorize) as send:
            with self.assertRaises(PermissionError):
                self.action("form")
            self.assertEqual(send.call_count, 1)
        current = self.hub._sources("team")
        self.assertNotIn(self.source, current)
        self.assertEqual(len(current), 1)
        self.assertEqual(len(self.store.pending(current)), 1)
        self.assertFalse(self.store.visible(current))

    def test_pause_then_restore_still_invalidates_the_original_snapshot(self):
        def restore(*args):
            values = dict(space="team", target=self.owner, reason="试验条件待核")
            plan = self.peer.route("preview", values)
            action = self.peer.route("apply", dict(values, token=plan["token"], checked=True))
            self.peer.route("restore", dict(space="team", event=action["event"], checked=True))
            return "{}"

        with patch.object(memory_hub, "_flash", side_effect=restore) as send:
            with self.assertRaises(PermissionError):
                self.action("form")
            self.assertEqual(send.call_count, 1)
        self.assertEqual(self.hub._sources("team"), self.docs)
        self.assertFalse(self.store.pending(self.docs))
