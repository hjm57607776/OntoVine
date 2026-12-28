"""Offline, disposable archives for the private chat sidebar and correction inbox."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from server import Workspace, project_server
from team_memory.calculations import CalculationDesk
from team_memory.chat import route as chat_route
from team_memory.chat_files import ChatFiles
from team_memory.chat_history import ChatHistory
from team_memory.dialogue import Dialogue
from team_memory.evidence import Originals
from team_memory.library import BASE, Library, Missing
from team_memory.projects import ProjectStore
from team_memory.team import Team
from tools import backup
from tools.history import legacy_sessions


def history(path, actor="local", *, project=False):
    orig = Originals(BASE / "examples")
    orig.correction_ledger = CalculationDesk(path, orig, project=project)
    dialogue = Dialogue(Library(path), Team(path.with_suffix(".team.sqlite3"), orig), actor=actor,
                        authorization_check=(lambda: True) if project else None)
    return ChatHistory(dialogue)


def record(chat, session, question="question", answer="answer", *, legacy=False, output=None):
    with chat.records.turn(session, agent_name="Dialogue", model="fixture") as rec:
        if not legacy:
            rec.event("local.owner", actor=chat.actor)
        rec.user(question)
        rec.message(answer, model_output=output)
        return rec.turn_id


class TestChatHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "materials.sqlite3"
        self.chat = history(self.path)

    def members(self):
        return [history(self.path, actor, project=True) for actor in ("alice", "bob")]

    def test_list_search_star_rename_restart_backup_preserves_every_event(self):
        h = self.chat
        self.assertEqual(h.route("list", {}), dict(items=[], total=0, unread=0))
        self.assertFalse(h.records.path.exists())
        record(h, "a", "  旧的\n提问", "English Keyword", legacy=True)
        before = h.records.export("a", compact=False)
        record(h, "b", "其他问题", "其他答复")
        raw = h.records.path.read_bytes()
        self.assertEqual(h.route("list", dict(q="ＫＥＹword"))["items"][0]["title"], "旧的 提问")
        self.assertEqual(h.records.path.read_bytes(), raw)
        with self.assertRaises(ValueError):
            h.route("rename", dict(session="a", title="password=sensitive"))
        h.route("rename", dict(session="a", title="新标题"))
        h.route("star", dict(session="a", starred=True))
        self.assertEqual(h.records.export("a", compact=False), before)
        restored = self.root / "copy.sqlite3"
        with closing(sqlite3.connect(h.records.path)) as source, closing(
                sqlite3.connect(restored.with_suffix(".sessions.sqlite3"))) as target:
            source.backup(target)
        for path in (self.path, restored):
            fresh = history(path)
            summary, = fresh.route("list", dict(q="新标题", starred=True))["items"]
            self.assertEqual(summary["session"], "a")
            self.assertTrue(summary["starred"])
            self.assertEqual(fresh.route("list", dict(limit=1, offset=1))["items"][0]["session"], "b")
            self.assertEqual(fresh.resume("a")[0]["assistant"], "English Keyword")
        h.route("star", dict(session="a", starred=False))
        self.assertFalse(h.route("list", dict(starred=True))["items"])

    def test_own_turns_only_even_for_mixed_sessions_and_same_username_as_local(self):
        alice, bob = self.members()
        record(alice, "legacy", "Secret legacy", legacy=True)
        record(alice, "mixed", "mine", "my data")
        secret = record(bob, "mixed", "private", "Bob's answer")
        record(bob, "other", "private", "private")
        alice.route("rename", dict(session="mixed", title="Alice's title"))
        self.assertEqual(history(self.path, project=True).route("list", {})["total"], 0)
        self.assertEqual(bob.route("detail", dict(session="mixed"))["title"], "private")
        self.assertNotIn("private", str(alice.route("list", {})))
        self.assertEqual(alice.route("list", dict(q="private"))["total"], 0)
        self.assertEqual(alice.resume("mixed")[0]["assistant"], "my data")
        self.assertFalse(alice.user_turns([("mixed", secret)]))
        for sid in ("other", "legacy", "unknown"):
            for action, extra in (("detail", {}), ("rename", {"title": "a"}), ("star", {"starred": True})):
                with self.assertRaises(Missing):
                    alice.route(action, dict(session=sid, **extra))
            with self.assertRaises(Missing):
                alice.resume(sid)

    def test_offline_revocation_after_member_appends_a_turn(self):
        store = ProjectStore(self.root / "store")
        path = store.create("flow") / "data/materials.sqlite3"
        for member in ("ann", "mei"):
            store.add_user(member, secrets.token_urlsafe(18))
            store.grant("flow", member, "member")
        ann, mei = (history(path, actor, project=True) for actor in ("ann", "mei"))
        record(ann, "old", answer="legacy", legacy=True)
        legacy_sessions(store, "flow", session="old", actor="ann")
        ann.route("rename", dict(session="old", title="Ann private"))
        record(ann, "old", answer="Ann only")
        self.assertEqual(len(ann.resume("old")), 2)
        self.assertEqual(legacy_sessions(store, "flow")[0]["answers"], 1)
        legacy_sessions(store, "flow", session="old", remove=True)
        self.assertEqual([r["assistant"] for r in ann.resume("old")], ["Ann only"])
        legacy_sessions(store, "flow", session="old", actor="mei")
        self.assertEqual([r["assistant"] for r in mei.resume("old")], ["legacy"])
        self.assertNotIn("Ann", str(mei.route("detail", dict(session="old"))))

    def test_only_complete_unambiguous_primary_dialogue_pairs_are_searchable(self):
        h = self.chat
        for name in ("incomplete", "duplicate", "child", "other_agent", "bad_owner", "errored"):
            try:
                agent = "Analysis" if name == "other_agent" else "Dialogue"
                with h.records.turn(name, agent_name=agent, model="fixture") as rec:
                    rec.event("local.owner", actor="local")
                    if name == "child":
                        rec = rec.child("Dialogue")
                    rec.user("question")
                    if name != "incomplete":
                        rec.message("hidden")
                    if name == "duplicate":
                        rec.message("second")
                    if name == "bad_owner":
                        rec.event("local.owner", actor="local")
                    if name == "errored":
                        raise RuntimeError("interrupted")
            except RuntimeError:
                pass
        self.assertEqual(h.route("list", {})["total"], 0)

    def test_resume_six_usable_turns_and_revalidate_citations_each_request(self):
        h = self.chat
        for i in range(8):
            record(h, "one", str(i), str(i) * 1900)
        output = dict(chat_evidence=True, citations=[dict(kind="attachment", quote="private quote")],
                      status="answered", note="sensitive", model="fixture", model_status="off")
        tid = record(h, "one", "follow-up", "private answer", output=output)
        valid = Mock(return_value="ok")
        h.dialogue.citation_checker = Mock(return_value=valid)
        turns = h.resume("one")
        self.assertEqual(len(turns), 6)
        self.assertTrue(turns[-1]["attachment"])
        self.assertEqual(len(turns[0]["assistant"]), 1700)
        self.assertEqual(h.user_turns([("one", tid)])[("one", tid)]["user"], "follow-up")
        valid.return_value = "stale"
        self.assertEqual([t["user"] for t in h.resume("one")], list("234567"))
        self.assertFalse(h.user_turns([("one", tid)]))
        detail = h.route("detail", {"session": "one"})
        self.assertEqual(detail["paused"], 1)
        self.assertNotIn("sensitive", str(detail))
        self.assertNotIn("private", str(detail))
        self.assertIsNone(detail["turns"][-1]["assistant"])
        self.assertEqual(h.route("list", dict(q="private"))["total"], 0)
        alert, = h.route("alerts", {})["items"]
        self.assertEqual(alert["status"], "stale")
        self.assertEqual(h.route("read", dict(all=True))["unread"], 0)
        valid.return_value = "ok"
        self.assertEqual(h.route("alerts", {})["items"][0]["status"], "restored")
        self.assertEqual(h.route("alerts", {})["unread"], 1)
        self.assertEqual(h.resume("one")[-1]["turn_id"], tid)

    def approve(self, ledger):
        run = ledger.route("run", {"batch": "A"}, actor="bob")
        ledger.route("approve", dict(id=run["id"], checked=True), actor="bob")
        return {n["key"]: n["id"] for n in run["nodes"]}

    def pause(self, ledger, target):
        args = dict(target=target, reason="private reviewer text")
        plan = ledger.route("preview", args, actor="bob")
        return ledger.route("apply", dict(**args, token=plan["token"], checked=True), actor="bob")["event"]

    def test_cross_member_correction_read_restart_and_multiple_causes(self):
        a, b = self.members()
        nodes = self.approve(b.ledger)
        record(a, "private-session", "Alice A 批 St 是多少？", "private answer A 批 St = 0.30。")
        record(b, "other-session", "Bob A 批 St 是多少？", "Bob A 批 St = 0.30。")
        self.assertEqual(a.route("alerts", {})["unread"], 0)
        first = self.pause(b.ledger, nodes["time"])
        self.assertEqual(a.route("list", {})["unread"], 1)
        notice, = a.route("alerts", {})["items"]
        self.assertEqual(notice["status"], "paused")
        self.assertEqual(notice["session"], "private-session")
        for text in ("Bob", "other-session", "private reviewer", "private answer"):
            self.assertNotIn(text, str(notice))
        self.assertEqual(a.resume("private-session"), [])
        self.assertNotIn("private answer", str(a.route("detail", dict(session="private-session"))))
        self.assertEqual(a.route("list", dict(q="private answer"))["total"], 0)
        with self.assertRaises(Missing):
            b.route("read", dict(id=notice["id"]))
        self.assertEqual(a.route("read", dict(id=notice["id"]))["unread"], 0)
        a, b = self.members()
        self.assertEqual(a.route("alerts", {})["unread"], 0)
        self.assertEqual(b.route("alerts", {})["unread"], 1)
        second = self.pause(b.ledger, nodes["frequency"])
        b.ledger.route("restore", dict(event=first, checked=True), actor="bob")
        self.assertEqual(a.route("alerts", {})["items"][0]["status"], "paused")
        b.ledger.route("restore", dict(event=second, checked=True), actor="bob")
        restored, = a.route("alerts", {})["items"]
        self.assertEqual(restored["status"], "restored")
        self.assertNotEqual(notice["id"], restored["id"])
        with self.assertRaises(Missing):
            a.route("read", dict(id=notice["id"]))
        self.assertEqual(a.route("alerts", {})["unread"], 1)
        self.assertIn("private answer", a.resume("private-session")[0]["assistant"])
        self.assertEqual(a.route("read", dict(all=True))["unread"], 0)

    def test_pause_and_restore_while_offline_updates_notification(self):
        a, b = self.members()
        nodes = self.approve(b.ledger)
        record(a, "a", "A 批 St 是多少？", "A 批 St = 0.30。")
        for _ in range(2):
            event = self.pause(b.ledger, nodes["time"])
            b.ledger.route("restore", dict(event=event, checked=True), actor="bob")
            reply = a.route("alerts", {})
            self.assertEqual(reply["items"][0]["status"], "restored")
            self.assertEqual(reply["unread"], 1)
            a.route("read", dict(all=True))

    def test_calculation_history_rechecks_non_calculation_evidence(self):
        a, b = self.members()
        self.approve(b.ledger)
        record(a, "private", "A 批 St 是多少？", "linked secret A 批 St=0.30。",
               output=dict(chat_evidence=True, citations=[{"kind": "memory"}]))
        a.dialogue.citation_checker = lambda: lambda _: "paused"
        raw = a.ledger.route("history", {}, actor=a.actor)
        self.assertIn("linked secret", str(raw))
        safe = a.filter_calculations(raw)
        self.assertNotIn("linked secret", str(safe))
        self.assertEqual(safe["items"][0]["status"], "paused")
        self.assertEqual(b.filter_calculations(raw)["items"], [])

    def test_concurrent_metadata_and_authorization_guard(self):
        a, b = self.members()
        record(a, "mine")
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(a.route, action, dict(session="mine", **data))
                     for action, data in (("star", dict(starred=True)), ("rename", dict(title="new")))]
            for task in tasks:
                task.result()
        summary, = a.route("list", {})["items"]
        self.assertEqual((summary["starred"], summary["title"]), (True, "new"))
        self.assertEqual(b.route("list", {})["total"], 0)
        a.dialogue.authorization_check = Mock(side_effect=[True, True, False])
        with self.assertRaises(PermissionError):
            a.route("rename", dict(session="mine", title="revoked"))
        a.dialogue.authorization_check = lambda: True
        self.assertEqual(a.route("detail", dict(session="mine"))["title"], "new")
        a.dialogue.authorization_check = lambda: False
        with self.assertRaises(PermissionError):
            a.resume("mine")
        a.dialogue.authorization_check = lambda: True
        a.dialogue.team.role = "visitor"
        with self.assertRaises((Missing, PermissionError)):
            a.route("alerts", {})

    def test_reference_checks_are_reused_within_a_request_only(self):
        h = self.chat
        valid = Mock(return_value="ok")
        h.dialogue.citation_checker = Mock(return_value=valid)
        for i in range(50):
            record(h, str(i), output=dict(chat_evidence=True, status="answered",
                   citations=[{"kind": "memory", "id": "x", "version": 1 if i else 2}]))
        self.assertEqual(h.route("list", {})["total"], 50)
        self.assertEqual(valid.call_count, 2)
        valid.return_value = "paused"
        self.assertEqual(h.route("alerts", {})["unread"], 50)
        self.assertEqual(valid.call_count, 4)
        self.assertEqual(h.dialogue.citation_checker.call_count, 2)

    def test_review_is_owner_inspectable_but_excluded_from_resumed_chat(self):
        a, b = self.members()
        self.approve(a.ledger)
        record(a, "unclear", "A 批的升力频率？", "频率是 3。")
        raw = a.ledger.route("history", {}, actor=a.actor)
        self.assertEqual(a.filter_calculations(raw)["items"][0]["answer"], "频率是 3。")
        self.assertEqual(a.route("alerts", {})["items"][0]["status"], "review")
        self.assertEqual(a.resume("unclear"), [])
        self.assertEqual(b.route("alerts", {})["unread"], 0)
        key = raw["items"][0]["links"][0]["id"]
        a.ledger.route("history_decide", dict(id=key, decision="confirm", checked=True), actor=a.actor)
        self.assertEqual(a.route("alerts", {})["items"][0]["status"], "restored")
        self.assertEqual(a.resume("unclear")[0]["assistant"], "频率是 3。")

    def test_approved_team_memory_pause_restore_then_withdraw_source(self):
        app = Workspace(Library(self.path), Originals(BASE / "examples"))
        self.addCleanup(app.memory.stop_maintenance)
        h = ChatHistory(app.dialogue)
        text = "实测经验要求龙舟泵启动前必须核对冷却水流量。"
        result = chat_route(app.dialogue, "ask", {"message": text})
        chat_route(app.dialogue, "share", dict(id=result["suggestion"], confirmed=True, topic="龙舟泵要求"))
        item, = app.memory.route("state", dict(space="team"))["pending"]
        app.memory.route("decide", dict(space="team", id=item["id"], decision="accept", checked=True))
        with patch("team_memory.memory_recall._vectors", return_value={}):
            reply = app.dialogue.ask("龙舟泵启动前必须核对什么？")
        source = reply["citations"][0]["refs"][0]["code"]
        session = reply["session"]
        args = dict(space="team", target=source, reason="待核对")
        preview = app.memory.route("preview", args)
        event = app.memory.route("apply", dict(args, checked=True, token=preview["token"]))
        self.assertEqual(h.route("alerts", {})["items"][0]["status"], "paused")
        self.assertEqual(h.resume(session), [])
        self.assertNotIn("冷却水流量", str(h.route("detail", dict(session=session))))
        app.memory.route("restore", dict(space="team", event=event["event"], checked=True))
        self.assertIn("冷却水流量", h.resume(session)[0]["assistant"])
        self.assertEqual(h.route("alerts", {})["items"][0]["status"], "restored")
        app.memory.route("withdraw", dict(space="team", source=source))
        self.assertEqual(h.route("alerts", {})["items"][0]["status"], "stale")
        self.assertEqual(h.resume(session), [])
        self.assertNotIn("冷却水流量", str(h.route("detail", dict(session=session))))

    def test_project_backup_attachments_and_authorized_resume(self):
        store, other = (ProjectStore(self.root / name) for name in ("original", "copy"))
        pw = secrets.token_urlsafe(18)
        store.create("flow")
        store.add_user("ann", pw)
        store.grant("flow", "ann", "member")
        with project_server(store, "flow", "ann") as app:
            app.session.login("ann", pw)
            app.start_project()
            h = ChatHistory(app.dialogue)
            files = ChatFiles(app.dialogue)
            text = b64encode(b"Cooling pressure should stay in the green range.").decode()
            fid = files.upload("notes.txt", text)["file"]["id"]
            sid = app.dialogue.ask("Cooling pressure", attachments=[fid])["session"]
            self.assertTrue(h.resume(sid)[0]["attachment"])
            h.route("star", dict(session=sid, starred=True))
        bundle = self.root / "snapshot.zip"
        backup.create(store, "flow", bundle)
        backup.restore(other, "flow", bundle)
        with self.assertRaises(PermissionError):
            other.authenticate("flow", "ann", pw)
        for member in ("bob", "ann"):
            other.add_user(member, pw)
            other.grant("flow", member, "member")
            with project_server(other, "flow", member) as app:
                app.session.login(member, pw)
                app.start_project()
                h = ChatHistory(app.dialogue)
                if member == "bob":
                    self.assertEqual(h.route("list", {})["total"], 0)
                    with self.assertRaises(Missing):
                        app.dialogue.ask("继续", session=sid)
                    continue
                self.assertEqual(h.route("list", dict(starred=True))["total"], 1)
                self.assertIn("green range", h.resume(sid)[0]["assistant"])
                ChatFiles(app.dialogue).remove(fid)
                self.assertEqual(h.route("alerts", {})["items"][0]["status"], "stale")
                self.assertNotIn("green range", str(h.route("detail", {"session": sid})))
                self.assertEqual(h.route("list", {"q": "green range"})["total"], 0)
                self.assertEqual(h.resume(sid), [])
                self.assertEqual(app.dialogue.ask("继续", session=sid)["session"], sid)

    def test_reject_extra_actor_field_and_invalid_arguments(self):
        for action, data in (("list", {"actor": "local"}), ("star", {"session": "x", "starred": 1}),
                             ("list", {"limit": True}), ("list", {"q": "a" * 201}),
                             ("read", {"all": True, "id": "x"}), ("read", {"all": False}),
                             ("rename", {"session": "x", "title": "  "}), ("read", {}),
                             ("detail", {"session": []}), ("unknown", {})):
            with self.subTest(action=action, data=data), self.assertRaises(ValueError):
                self.chat.route(action, data)
