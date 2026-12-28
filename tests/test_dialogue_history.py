"""Live dialogue, previously unowned archives and correction propagation."""
from contextlib import closing
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from server import Server
from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals
from team_memory.library import BASE, Library
from team_memory.projects import ProjectStore
from team_memory.session_records import SessionRecords
from tools.history import legacy_sessions


def stored(path, name, actor=None):
    archive = SessionRecords(path.with_suffix(".sessions.sqlite3"))
    with archive.turn(name, agent_name="Dialogue", model="fixture") as rec:
        if actor:
            rec.event("local.owner", actor=actor)
        rec.user("A 批的 St 是多少？")
        rec.message("A 批的 St = 0.30。")


def answer(text):
    return dict(answer=text, kind="none"), "fixture", {}


class DialogueHistory(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.base / "materials.sqlite3"
        self.app = self.enterContext(Server(Library(self.path), 0, Originals(BASE / "examples")))
        self.chat = self.app.dialogue
        self.chat.key = secrets.token_hex(12)
        self.desk = self.app.calculations

    def approve(self):
        run = self.desk.route("run", {"batch": "A"})
        self.desk.route("approve", dict(id=run["id"], checked=True))
        return next(n["id"] for n in run["nodes"] if n["key"] == "time")

    def pause(self, target):
        reason = "原始时间单位待核对"
        plan = self.desk.route("preview", dict(target=target, reason=reason))
        return self.desk.route("apply", dict(target=target, reason=reason, token=plan["token"], checked=True))

    def test_filter_saved_context_and_new_answer_before_delivery(self):
        target = self.approve()
        with patch("team_memory.dialogue.flash", return_value=answer("A 批的 St = 0.30。")) as send:
            first = self.chat.turn("A 批的 St 是多少？")
            self.assertEqual(first["calculation"]["status"], "active")
            owner = self.chat.records.export(first["session"], compact=False)["threads"][0]["events"][0]
            self.assertEqual((owner["type"], owner["actor"]), ("local.owner", "local"))
            event = self.pause(target)
            second = self.chat.turn("请再核对一次 A 批 St。", first["session"])
            self.assertEqual(send.call_args.args[1], [])
            self.assertNotIn("0.30", str(second))
            self.assertEqual(second["calculation"]["status"], "paused")
        saved = self.desk.route("history", {})
        self.assertEqual(len(saved["items"]), 2)
        self.assertTrue(all(i["answer"] is None for i in saved["items"]))
        self.desk.route("restore", dict(event=event["event"], checked=True))
        self.assertTrue(all("0.30" in i["answer"] for i in self.desk.route("history", {})["items"]))

    def test_recheck_before_delivering_in_flight_follow_up(self):
        target = self.approve()
        with patch("team_memory.dialogue.flash", return_value=answer("A 批的 St = 0.30。")):
            first = self.chat.turn("A 批结果？")

        def slow(call, history, *args, **kwargs):
            self.assertEqual(history, [dict(user="A 批结果？", assistant=first["answer"])])
            self.pause(target)
            return answer("不应该发布的后续结论")

        with patch("team_memory.dialogue.flash", side_effect=slow), self.assertRaises(PermissionError):
            self.chat.turn("据此判断", first["session"])
        self.assertNotIn("不应该发布", str(self.chat.records.export(first["session"])))

    def test_retroactive_match_for_pre_upgrade_local_archive(self):
        stored(self.path, "earlier")
        target = self.approve()
        item, = self.desk.route("history", {})["items"]
        self.assertEqual(item["status"], "active")
        event = self.pause(target)
        self.assertIn(item["id"], event["paused"])
        self.assertIsNone(self.desk.route("history", {})["items"][0]["answer"])

    def test_only_offline_verified_member_may_be_linked_to_unowned_session(self):
        store = ProjectStore(self.base / "new")
        root = store.create("flow")
        for user, role in (("ann", "member"), ("mei", "member"), ("reader", "newcomer")):
            store.add_user(user, secrets.token_urlsafe(18))
            store.grant("flow", user, role)
        path = root / "data/materials.sqlite3"
        stored(path, "old")
        stored(path, "new", "mei")
        desk = CalculationDesk(path, self.app.originals, project=True)
        r = desk.route("run", dict(batch="A"), actor="ann")
        desk.route("approve", dict(id=r["id"], checked=True), actor="ann")
        self.assertFalse(desk.route("history", {}, actor="ann")["items"])
        unassigned, = legacy_sessions(store, "flow")
        self.assertEqual(unassigned["session"], "old")
        self.assertNotIn("0.30", str(unassigned))
        for session, user in (("new", "ann"), ("old", "reader"), ("old", "unknown")):
            with self.assertRaises((ValueError, PermissionError)):
                legacy_sessions(store, "flow", session=session, actor=user)
        with store.exclusive("flow"), self.assertRaises(RuntimeError):
            legacy_sessions(store, "flow", session="old", actor="ann")
        legacy_sessions(store, "flow", session="old", actor="ann")
        with self.assertRaises(ValueError):
            legacy_sessions(store, "flow", session="old", actor="mei")
        for name, session in (("ann", "old"), ("mei", "new")):
            item, = desk.route("history", {}, actor=name)["items"]
            self.assertEqual(item["session"], session)
        legacy_sessions(store, "flow", session="old", remove=True)
        self.assertFalse(desk.route("history", {}, actor="ann")["items"])
        with closing(sqlite3.connect(path.with_suffix(".sessions.sqlite3"))) as db:
            self.assertEqual(db.execute("SELECT old_actor,new_actor FROM dialogue_owner_audit").fetchall(),
                             [(None, "ann"), ("ann", None)])
