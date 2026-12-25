"""Offline maintenance checks. No production database, API key or external model."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from team_memory.memory_hub import MemoryHub
from team_memory.memory_maintenance import Maintenance, stale_records
from team_memory.memory_observations import fingerprint
from team_memory.memory_store import MemoryStore


def row(key, text=None, **meta):
    text = text or "仪器阈值为 " + key
    return dict(id=key, version=1, question="仪器阈值", claim=text, metadata=meta,
                limits=[], explanations=[],
                refs=[{"材料编号":"doc-"+key, "位置":"1", "版本":1, "摘句":text}])


def adapter(request):
    if "reply" not in request:
        return dict(system="离线核查", message=request["new"]["text"])
    return dict(kind="lasting", actions=dict(creates=[]),
                effects={"O1":request["reply"]["effect"]} if request["pool"] else {})


class Queue(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder)/"team.db"
        self.live = [row("a")]
        self.read = lambda: deepcopy(self.live)
        self.model = Mock(return_value=dict(effect="unrelated"))
        self.worker = Maintenance(self.path, self.read, self.model)
        self.journal = self.worker.journal
        self.journal.reserve(self.read(), initialize=True)
        self.enterContext(patch("team_memory.memory_observations.invoke", side_effect=adapter))
        self.enterContext(patch("team_memory.memory_observations.candidates", side_effect=lambda fresh,old:old[:1]))

    def decisions(self):
        view = self.journal.view(self.read(), member=True)
        return {x["new"]["id"]:x["proposal"].get("seq") for x in view["review"]}

    def test_bounded_round_restart_and_out_of_order_review(self):
        self.live.extend(map(row, "bcdef"))
        self.assertEqual(self.worker.status()["queued"], 5)
        self.model.assert_not_called()
        with self.assertRaises(ValueError):
            self.worker.run(limit=4)
        self.assertEqual(self.worker.run()["processed"], 3)
        self.assertEqual(self.worker.status()["review"], 3)
        decisions = self.decisions()
        self.journal.decide(self.read, decisions["d"], decision="separate", checked=True)
        restarted = Maintenance(self.path, self.read, self.model)
        self.assertFalse(restarted.enabled)
        self.assertEqual(restarted.run()["processed"], 2)
        self.assertEqual(restarted.run()["processed"], 0)
        self.assertEqual(self.model.call_count, 5)
        self.assertEqual(self.worker.status()["review"], 4)
        self.assertEqual(self.live[0], row("a"))

    def test_failed_request_needs_explicit_retry_and_does_not_stop_others(self):
        self.live += [row("b"), row("c")]
        self.model.side_effect = [OSError("private provider details"), dict(effect="unrelated")]
        result = self.worker.run()
        self.assertEqual([x["state"] for x in result["results"]], ["failed","review"])
        restarted = Maintenance(self.path, self.read, self.model)
        self.assertEqual(restarted.run()["processed"], 0)
        status = restarted.status()
        self.assertEqual(status["failed"], 1)
        self.assertNotIn("private", str(status))
        self.model.side_effect = None
        self.assertEqual(restarted.run(retry=True)["processed"], 1)
        self.assertEqual(restarted.status()["failed"], 0)
        self.assertEqual(self.model.call_count, 3)

    def test_expired_lease_recovers_unsent_only(self):
        self.live += [row("b"), row("c")]
        self.journal.reserve(self.live)
        tasks = self.worker._pending(self.journal.backlog(self.live))
        self.worker._claim(tasks, False)
        self.assertEqual(self.worker.run()["processed"], 0)
        with self.worker._db() as db:
            db.execute("UPDATE attempt SET deadline=0")
        self.assertEqual(self.worker.run(limit=1)["processed"], 1)
        self.worker._claim(tasks[1:], False)
        with self.worker._db() as db:
            db.execute("UPDATE attempt SET deadline=0,state='sent' WHERE deadline IS NOT NULL")
        self.assertEqual(self.worker.run()["processed"], 0)
        self.assertEqual(self.worker.status()["failed"], 1)
        self.assertEqual(self.worker.run(retry=True)["processed"], 1)

    def test_duplicate_workers_and_manual_consolidation_share_a_claim(self):
        self.live.append(row("b"))
        entered, finish = Event(), Event()
        def slow(*args):
            entered.set()
            finish.wait(5)
            return dict(effect="unrelated")
        self.model.side_effect = slow
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(self.worker.run)
            try:
                self.assertTrue(entered.wait(3))
                other = Maintenance(self.path, self.read, self.model)
                self.assertEqual(other.run()["processed"], 0)
                self.assertEqual(self.journal.next(self.read,self.model)["state"], "busy")
            finally:
                finish.set()
            self.assertEqual(task.result(timeout=5)["processed"], 1)
        self.model.assert_called_once()

    def test_replacement_invalidates_other_proposal_and_removal_requires_recheck(self):
        self.live += [row("b"),row("c")]
        self.model.return_value = dict(effect="changes")
        self.worker.run()
        proposed = self.decisions()
        self.assertEqual(self.worker.status()["stale"][0]["kind"], "conflict")
        with self.assertRaises(ValueError):
            self.journal.decide(self.read, proposed["c"], decision="accept", checked=True)
        self.journal.decide(self.read, proposed["c"], decision="accept", checked=True, authority=True)
        self.assertIsNone(self.decisions()["b"])
        with self.assertRaises(ValueError):
            self.journal.decide(self.read, proposed["b"], decision="separate", checked=True)
        self.assertEqual(self.worker.run()["processed"], 1)
        self.assertNotEqual(self.decisions()["b"], proposed["b"])
        self.live.pop()
        status = self.worker.status()
        self.assertNotIn("doc-c", str(status))
        self.assertEqual(status["queued"], 2)
        self.assertTrue(all(x["kind"] == "dependency" for x in status["stale"]))
        self.assertFalse(self.journal.view(self.read())["fresh"])

    def test_permission_change_in_flight_drops_reply(self):
        self.live.append(row("b"))
        def revoke(*args):
            self.live.pop()
            return dict(effect="changes")
        self.model.side_effect = revoke
        self.assertEqual(self.worker.run()["results"][0]["state"], "cancelled")
        self.assertFalse(self.worker.status()["history"])
        self.assertFalse(self.decisions())

    def test_version_change_and_duplicate_keys_do_not_publish(self):
        self.live.append(row("b"))
        self.model.return_value = '{"effect":"changes","effect":"unrelated"}'
        self.assertEqual(self.worker.run()["results"][0]["state"], "failed")
        self.model.return_value = dict(effect="unrelated")
        self.live[-1]["version"] = 2
        self.assertEqual(self.worker.run()["processed"], 1)
        self.assertEqual(self.worker.status()["failed"], 0)
        self.assertTrue(self.decisions()["b"])
        self.live[-1]["checked"] = False
        with self.assertRaises(PermissionError):
            self.worker.run()
        self.assertEqual(self.model.call_count, 2)

    def test_disputed_time_is_not_a_retraction(self):
        original=row("g","装置记录已开放。")
        original["refs"][0]["摘句"]+="旧版的有效期至2024年1月1日。"
        checks=[original,row("x","有效期至2023-03-01？"),row("y","有效期至2024-12-01，后延期。"),
             row("z","有效期至2025年2月30日。"),row("diff","有效期至2023-04-03",valid_until="2031-10-04")]
        result=stale_records(checks,today="2026-01-02")
        self.assertEqual([r["kind"] for r in result],["validity_check"]*len(checks))
        self.assertFalse(any(r["blocked"] for r in result))
        row2=row("h")
        row2["explanations"]=[row("e","参照系有效期至2020-01-10")]
        self.assertFalse(stale_records([row2],today="2026-01-02"))

    def test_expiry_needs_a_deadline_not_a_publication_date(self):
        rows = [row("a", issued="2000-02-03"), row("b", valid_until="2026-01-01"),
                row("c", "仪器试用有效期至2025年12月31日。"), row("d", status="withdrawn"),
                row("e", status="published", family="A", doc="1"),
                row("f", status="published", family="B", doc="2", supersedes=["1"])]
        before = fingerprint(rows)
        flags = stale_records(rows, today=date(2026,1,1))
        self.assertEqual([x["id"] for x in flags], ["c","d"])
        self.assertEqual(fingerprint(rows), before)
        rows[-1]["metadata"]["family"] = "A"
        flags = stale_records(rows, today="2026-01-02")
        self.assertEqual([x["kind"] for x in flags], ["expired","expired","withdrawn","superseded"])
        self.assertFalse(flags[-1]["blocked"])


class Port:
    name = "offline"
    def __init__(self):
        self.send = Mock(return_value=dict(effect="unrelated"))

    def __call__(self, system, payload):
        return self.send(system,payload)


class Routes(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder)/"memory.db"
        self.port = Port()
        self.hub = MemoryHub(self.path,"member",model_port=self.port)
        self.live = [row("a")]
        self.enterContext(patch.object(MemoryStore, "visible", side_effect=lambda docs:deepcopy(self.live)))
        self.enterContext(patch("team_memory.memory_observations.invoke", side_effect=adapter))
        self.enterContext(patch("team_memory.memory_observations.candidates", side_effect=lambda fresh,old:old[:1]))
        self.addCleanup(self.shutdown)

    def shutdown(self):
        thread = self.hub.maintenance.stop()
        if thread:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def call(self, action, **v):
        return self.hub.route(action, {"space":"team", **v})

    def test_access_and_opt_in(self):
        guest = MemoryHub(self.path,"newcomer")
        for action in ("maintenance","maintenance_start","maintenance_stop","maintenance_run",
                       "maintenance_retry","topic_start","topic_refresh","topic_decide"):
            args = dict(send=True, checked=True, role="member", initialize=True)
            with self.assertRaises(PermissionError):
                guest.route(action,dict(space="team", **args))
            with self.assertRaises(PermissionError):
                self.call(action, space="demo", **args)
        for args in (dict(send=True), dict(checked=True), dict(send=1,checked=True),
                     dict(send=True,checked=True)):
            with self.assertRaises(ValueError):
                self.call("maintenance_start", **args)
        self.assertFalse(self.call("maintenance")["enabled"])
        self.call("observation_start", checked=True)
        self.live.append(row("b"))
        self.assertEqual(self.call("maintenance")["queued"], 1)
        self.port.send.assert_not_called()
        result = self.call("maintenance_run", checked=True, send=True, decision="accept", reply={})
        self.assertEqual(result["review"], 1)
        self.assertFalse(self.call("observations")["fresh"])
        self.assertFalse(self.call("maintenance_stop")["enabled"])

    def test_stop_during_call_discards_model_result_and_cancels_next_dispatch(self):
        self.call("observation_start", checked=True)
        self.live += [row("b"),row("c")]
        entered, finish = Event(), Event()
        def delay(*args):
            entered.set()
            finish.wait(5)
            return dict(effect="changes")
        self.port.send.side_effect = delay
        try:
            self.call("maintenance_start", checked=True, send=True)
            self.assertTrue(entered.wait(3))
            self.assertFalse(self.call("maintenance_stop")["enabled"])
        finally:
            finish.set()
        self.shutdown()
        self.assertEqual(self.call("maintenance")["review"], 0)
        self.port.send.assert_called_once()

    def test_expired_not_sent_as_current_but_original_available(self):
        self.live[0] = row("a","仪器有效至2000年01月01日")
        a = self.call("ask", question="a",mode="exact")
        self.assertFalse(a["used_ids"])
        self.assertEqual(a["stale"][0]["kind"],"expired")
        self.assertEqual(a["stale"][0]["refs"][0]["材料编号"],"doc-a")
        self.assertFalse(a["permissions"]["advise"]["allowed"])
        self.live.clear()
        self.assertNotIn("doc-a",str(self.call("ask",question="a", mode="exact")))
        self.port.send.assert_not_called()

    def test_auto_topic_only_when_due_and_checked(self):
        self.call("observation_start",checked=True)
        tid = self.call("topic_start",question="仪器阈值",checked=True)["id"]
        self.port.send.return_value = dict(sections=[dict(title="限值",summary="待审意见",ids=["G1"])])
        guest = MemoryHub(self.path, "newcomer")
        result = self.call("maintenance_run", checked=True,send=True)
        self.assertEqual(result["results"], [dict(kind="topic_refresh",state="review")])
        self.assertEqual(result["history"][0]["kind"],"topic_refresh")
        self.assertFalse(guest.route("topics",dict(space="team"))["topics"])
        self.assertEqual(self.call("maintenance_run",checked=True,send=True)["processed"],0)
        review = self.call("topics",id=tid)["topics"][0]["review"]
        self.call("topic_decide",id=tid,seq=review["seq"],checked=True,decision="accept")
        self.assertIn("待审意见",str(guest.route("topics",dict(space="team"))))
        self.live[0]["version"] += 1
        self.assertNotIn("待审意见",str(guest.route("topics",dict(space="team"))))
        self.port.send.assert_called_once()

    def test_local_refresh_without_connection(self):
        self.call("observation_start",checked=True)
        tid = self.call("topic_start",question="仪器阈值",checked=True)["id"]
        offline = MemoryHub(self.path,"member")
        result = offline.route("topic_refresh",dict(space="team",id=tid))
        self.assertEqual(result["state"],"refreshed")
        self.assertEqual(self.call("maintenance_run",checked=True,send=True)["processed"],0)
        self.port.send.assert_not_called()
