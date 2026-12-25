from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from team_memory.memory_hub import MemoryHub
from team_memory.memory_topics import Topics


def part(key, text, location="正文"):
    return dict(claim=text, refs=[dict(材料编号=key, 版本=1, 位置=location, 摘句=text, 起=0, 止=len(text))])


def row(key, *, question="标准工况", claim="压力阈值为 2", **kw):
    return dict(id=key, version=1, question=question, **part(key, claim),
                limits=[part(key, "仅限常温", "表注")],
                explanations=[part(key, "取平均值", "附注")], **kw)


def model(system, payload):
    return json.dumps(dict(sections=[dict(title="压力", summary="模型分节草案",
                                        ids=[g["id"] for g in payload["groups"]])]))


class TopicTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)/"unit.db"
        self.t = Topics(self.base.with_suffix(".team-topics.sqlite3"))
        self.live = [row("a"), row("b", question="电池寿命", claim="另一材料")]
        self.read = lambda: self.live
        self.t.journal.reserve(self.live, initialize=True)

    def start(self, question="标准工况", **kw):
        return self.t.start(self.read, question, checked=True, **kw)["id"]

    def add(self, record, *, effect="unrelated"):
        self.live.append(record)

        def adapter(req):
            if "reply" not in req:
                return dict(system="指令", message="核对")
            return dict(kind="lasting", effects={"O1": effect} if req["pool"] else {},
                        actions=dict(creates=[]))

        seq = self.t.journal.next(self.read, lambda *a: "{}", adapter=adapter,
                                  choose=lambda r, prior: prior[:1] if effect != "unrelated" else [])["seq"]
        self.t.journal.decide(self.read, seq, decision="accept", checked=True, authority=True)

    def test_read_only_and_registration_guards(self):
        self.assertFalse(self.t.pending(self.read))
        self.assertFalse(self.t.path.exists())
        for question in ("", "?", "secret token sk-1234567890"):
            with self.assertRaises(ValueError):
                self.start(question)
        with self.assertRaises(PermissionError):
            self.start(ids=["foreign"])
        with self.assertRaises(ValueError):
            self.t.start(self.read, "标准工况", checked=1)
        with self.assertRaises(ValueError):
            self.start("不存在的话题")
        with self.assertRaises(ValueError):
            self.start(ids=["a", "a"])
        self.live[0]["status"] = "pending"
        with self.assertRaises(PermissionError):
            self.start()

    def test_offline_rebuild_full_evidence_and_restart(self):
        key = self.start(auto=False)
        self.assertFalse(self.t.pending(self.read))
        self.assertFalse(self.t.view(self.read)["topics"])
        self.assertEqual(self.t.refresh(self.read, key)["state"], "refreshed")
        db = Topics(self.t.path)
        self.assertEqual(db.refresh(self.read, key)["state"], "unchanged")
        topic, = db.view(self.read)["topics"]
        self.assertTrue(topic["fresh"])
        self.assertEqual(topic["sections"], [])
        source, = topic["groups"][0]["evidence"]
        self.assertEqual(source, {k: v for k, v in self.live[0].items() if k != "question"})
        self.assertNotIn("另一材料", str(topic))
        self.assertNotIn("仅限常温".encode(), self.t.path.read_bytes())
        self.live.clear()
        self.assertFalse(db.view(self.read)["topics"])
        self.assertNotIn("标准工况", str(db.view(self.read, member=True)))
        self.assertEqual(db.refresh(self.read, key, self.fail)["state"], "blocked")

    def test_model_suggestion_separate_until_checked(self):
        key = self.start()
        pending = self.t.pending(self.read)
        self.assertEqual([p["id"] for p in pending], [key])
        call = Mock(side_effect=model)
        seq = self.t.refresh(self.read, key, call)["seq"]
        self.assertEqual(self.t.refresh(self.read, key, call)["state"], "unchanged")
        self.assertEqual(call.call_count, 1)
        self.assertNotIn("另一材料", str(call.call_args))
        self.assertIn("仅限常温", str(call.call_args))
        self.assertFalse(self.t.view(self.read)["topics"])
        self.assertFalse(self.t.pending(self.read))
        self.assertEqual(self.t.pending(self.read, all_current=True), pending)
        review, = self.t.view(self.read, member=True)["topics"]
        self.assertNotIn("sections", review)
        self.assertEqual(review["review"]["seq"], seq)
        for invalid in (False, 1, "yes"):
            with self.assertRaises(ValueError):
                self.t.decide(self.read, key, seq, checked=invalid, decision="accept")
        self.t.decide(self.read, key, seq, checked=True, decision="accept")
        with self.assertRaises(ValueError):
            self.t.decide(self.read, key, seq, checked=True, decision="accept")
        final, = self.t.view(self.read)["topics"]
        self.assertEqual(final["sections"], review["review"]["sections"])
        self.assertEqual(final["groups"], review["review"]["groups"])
        self.assertNotIn("review", final)
        self.assertNotIn("模型分节草案", str(self.live))

    def test_rejection_keeps_valid_local_index(self):
        key = self.start()
        self.t.refresh(self.read, key)
        initial = self.t.view(self.read)
        seq = self.t.refresh(self.read, key, model)["seq"]
        self.assertEqual(initial, self.t.view(self.read))
        self.t.decide(self.read, key, seq, checked=True, decision="reject")
        self.assertEqual(initial, self.t.view(self.read))
        self.assertNotIn("模型分节草案", str(self.t.view(self.read, member=True)))
        self.assertFalse(self.t.pending(self.read))

    def test_unrelated_pending_does_not_suspend_every_topic(self):
        pressure=self.start()
        battery=self.start("电池寿命")
        for key in (pressure,battery):self.t.refresh(self.read,key)
        self.live.append(row("d",question="电池寿命",claim="待核依据"))
        self.t.journal.reserve(self.live)
        self.assertEqual([x["id"] for x in self.t.view(self.read)["topics"]],[pressure])
        self.assertEqual(self.t.refresh(self.read,battery,self.fail)["state"],"blocked")
        self.assertEqual(self.t.pending(self.read),[])
        self.assertFalse(self.t.journal.view(self.live)["fresh"])

    def test_unrelated_change_then_additional_same_topic(self):
        key = self.start("设备安全", ids=["a"])
        self.t.refresh(self.read, key)
        self.add(row("c", question="电池寿命", claim="另外的电池结论"))
        self.assertTrue(self.t.view(self.read)["fresh"])
        self.add(row("d", question="标准工况？", claim="限于未损伤试件"))
        self.assertEqual(self.t.view(self.read), dict(fresh=False, topics=[]))
        stamp = self.t.pending(self.read)[0]["fingerprint"]
        self.add(row("e", claim="只在标准实验室核实"))
        self.assertEqual(self.t.refresh(self.read, key, self.fail, expected=stamp)["state"], "skipped")
        self.t.refresh(self.read, key)
        groups = self.t.view(self.read)["topics"][0]["groups"]
        self.assertEqual([g["main"] for g in groups], ["a", "d", "e"])

    def test_review_required_after_changed_limit_and_before_acceptance(self):
        key = self.start()
        seq = self.t.refresh(self.read, key, model)["seq"]
        changed = deepcopy(self.live.pop(0))
        changed["limits"][0]["refs"][0]["位置"] = "新表注"
        self.live.append(changed)
        self.assertFalse(self.t.pending(self.read))
        self.assertNotIn("模型分节草案", str(self.t.view(self.read, member=True)))
        self.live.pop()
        self.add(changed)
        self.assertTrue(self.t.pending(self.read))
        with self.assertRaises(ValueError):
            self.t.decide(self.read, key, seq, checked=True, decision="accept")
        self.t.refresh(self.read, key)
        current = self.t.view(self.read)
        self.assertNotIn("模型分节草案", str(current))
        self.assertIn("新表注", str(current))

    def test_repeated_group_provenance_and_newly_retired_main(self):
        key = self.start()
        self.t.refresh(self.read, key)
        self.add(row("c"), effect="repeats")
        self.t.refresh(self.read, key)
        group, = self.t.view(self.read)["topics"][0]["groups"]
        self.assertEqual(group["main"], "a")
        self.assertEqual([e["id"] for e in group["evidence"]], ["a", "c"])
        self.assertTrue(all(e["limits"][0]["refs"] for e in group["evidence"]))
        self.add(row("d", claim="新版阈值为 3"), effect="changes")
        self.assertFalse(self.t.view(self.read)["fresh"])
        self.t.refresh(self.read, key)
        updated = self.t.view(self.read)["topics"][0]["groups"]
        self.assertEqual([g["main"] for g in updated], ["c", "d"])

    def test_expiry_invalidates_without_source_edit(self):
        dated = row("x", metadata=dict(valid_until="2025-06-30"))
        with patch("team_memory.memory_maintenance.date", wraps=date) as calendar:
            calendar.today.return_value = date(2025, 6, 30)
            self.add(dated)
            key = self.start()
            self.t.refresh(self.read, key)
            self.assertIn("2025-06-30", str(self.t.view(self.read)))
            calendar.today.return_value = date(2025, 7, 1)
            self.assertFalse(self.t.view(self.read)["fresh"])
            self.t.refresh(self.read, key)
            self.assertNotIn("2025-06-30", str(self.t.view(self.read)))

    def test_refuse_partial_foreign_duplicate_or_malformed_model_output(self):
        key = self.start()
        self.add(row("c"))
        valid = dict(title="小节", summary="草案", ids=["G1", "G2"])
        for reply in ("!", '{"sections":[],"sections":[]}', dict(sections=[]),
                      dict(sections=[dict(valid, ids=["G1"])]),
                      dict(sections=[dict(valid, ids=["G1", "G9"])]),
                      dict(sections=[dict(valid, ids=["G1", "G2", "G2"])]),
                      dict(sections=[dict(valid, refs=[])]), dict(sections=[dict(valid, title="")])):
            with self.assertRaises(ValueError):
                self.t.refresh(self.read, key, lambda *a: reply)
        with self.assertRaises(TimeoutError):
            self.t.refresh(self.read, key, Mock(side_effect=TimeoutError))
        self.assertTrue(self.t.pending(self.read))
        self.assertNotIn("草案", str(self.t.view(self.read, member=True)))
        self.assertEqual(self.t.refresh(self.read, key, model)["state"], "review")

    def test_recheck_before_send_during_send_and_before_return(self):
        key = self.start()

        def changed():
            return Mock(side_effect=[self.live, self.live[1:]])

        call = Mock(side_effect=model)
        with self.assertRaises(PermissionError):
            self.t.refresh(changed(), key, call)
        call.assert_not_called()

        def revoke(*args):
            self.live.pop(0)
            return model(*args)
        with self.assertRaises(PermissionError):
            self.t.refresh(self.read, key, revoke)
        self.live.insert(0, row("a"))
        self.assertTrue(self.t.pending(self.read))
        self.t.refresh(self.read, key)
        with self.assertRaises(PermissionError):
            self.t.view(changed())

    def test_approval_rollback_on_reader_change(self):
        key = self.start()
        seq = self.t.refresh(self.read, key, model)["seq"]
        read = Mock(side_effect=[self.live, self.live[1:]])
        with self.assertRaises(PermissionError):
            self.t.decide(read, key, seq, checked=True, decision="accept")
        self.assertFalse(self.t.view(self.read)["topics"])
        self.t.decide(self.read, key, seq, checked=True, decision="accept")
        self.assertTrue(self.t.view(self.read)["fresh"])

    def test_single_inflight_model_and_no_lock_during_call(self):
        key = self.start()
        other = Topics(self.t.path)
        active, release = Event(), Event()

        def suspended(*args):
            active.set()
            self.assertTrue(release.wait(10))
            return model(*args)

        with ThreadPoolExecutor(max_workers=1) as pool:
            work = pool.submit(self.t.refresh, self.read, key, suspended)
            try:
                self.assertTrue(active.wait(6))
                self.assertFalse(other.pending(self.read))
                self.assertEqual(other.refresh(self.read, key, self.fail)["state"], "blocked")
            finally:
                release.set()
            self.assertEqual(work.result()["state"], "review")

    def test_no_client_approval_or_transport_injection(self):
        key = self.start()
        for action in ("topic_start", "topic_refresh", "topic_decide"):
            with self.assertRaises(PermissionError):
                self.t.route(action, dict(id=key, member=True, checked=True), self.read)
        with self.assertRaises(ValueError):
            self.t.route("topic_refresh", dict(id=key, send=True, model="fake"), self.read, member=True)
        self.t.route("topic_refresh", dict(id=key, sections=["fake"]), self.read,
                     member=True, model=self.fail)
        self.assertNotIn("fake", str(self.t.view(self.read)))

    def test_hub_read_only_roles_and_team_isolation(self):
        port = Mock(side_effect=model)
        port.name = "offline"
        member = MemoryHub(self.base, "member", model_port=port)
        guest = MemoryHub(self.base, "newcomer")
        with patch.object(member, "_maintenance_rows", self.read), patch.object(guest, "_maintenance_rows", self.read):
            key = member.route("topic_start", dict(space="team", question="标准工况", checked=True))["id"]
            args = dict(space="team", id=key)
            with self.assertRaises(PermissionError):
                guest.route("topic_refresh", args)
            with self.assertRaises(PermissionError):
                member.route("topics", dict(args, space="demo"))
            member.route("topic_refresh", args)
            self.assertTrue(guest.route("topics", args)["fresh"])
            port.assert_not_called()
            seq = member.route("topic_refresh", dict(args, send=True))["seq"]
            self.assertEqual(port.call_count, 1)
            self.assertNotIn("模型分节草案", str(guest.route("topics", args)))
            member.route("topic_decide", dict(args, seq=seq, decision="accept", checked=True))
            self.assertIn("模型分节草案", str(guest.route("topics", args)))
            self.assertEqual(port.call_count, 1)
