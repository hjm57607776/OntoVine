"""Project-local legacy and live chat dependencies on disposable teaching records."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals
from team_memory.library import BASE
from team_memory.session_records import SessionRecords
from tests.test_calculations import node, upload


class ConversationCorrections(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.tmp / "materials.sqlite3"
        self.archive = SessionRecords(self.path.with_suffix(".sessions.sqlite3"))
        self.orig = Originals(self.tmp / "originals")
        for source in self.orig.records():
            dest = self.orig.root / source["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE / "examples" / source["path"], dest)
        self.desk = CalculationDesk(self.path, self.orig, project=True)

    def route(self, name, actor="alice", **params):
        return self.desk.route(name, params, actor=actor)

    def approve(self, batch, **data):
        row = self.route("run", batch=batch, **data)
        return self.route("approve", id=row["id"], checked=True)

    def record(self, question="A 批 St 是多少？", answer="A 批 St = 0.3。", *,
               owner="alice", session="S1", agent_name="Dialogue"):
        with self.archive.turn(session, agent_name=agent_name, model="test") as turn:
            if owner:
                turn.event("local.owner", actor=owner)
            turn.user(question)
            turn.message(answer)
            return turn.turn_id

    def pause(self, record, key):
        args = dict(target=node(record, key)["id"], reason="请核对" + key)
        plan = self.route("preview", **args)
        move = self.route("apply", **args, token=plan["token"], checked=True)
        return move["event"], plan

    def alternate(self):
        raw = (self.orig.root / self.orig.record("A-CL")["path"]).read_bytes()
        # Same samples, distinct independently registered UTF-8 byte sequence.
        replaced = raw.replace(b"\r\n", b"\n") if b"\r\n" in raw else raw.replace(b"\n", b"\r\n")
        code = upload(self.orig, "重新导出.csv", replaced)
        self.assertNotEqual(code, "A-CL")
        return self.approve("A", card_code="A", series_code=code)

    def test_old_message_links_after_approval_and_file_is_never_rewritten(self):
        turn = self.record(answer="原始回复仅保留在会话库。A 批 St = 0.3000。")
        original = self.archive.path.read_bytes()
        self.assertFalse(self.desk.chat_status("S1", "alice"))
        draft = self.route("run", batch="A")
        self.assertEqual(self.route("history")["items"], [])
        rec = self.route("approve", id=draft["id"], checked=True)
        item, = self.route("history")["items"]
        self.assertEqual((item["status"], item["session"], item["turn_id"]), ("active", "S1", turn))
        self.assertEqual(item["links"][0]["decision"], "auto")
        self.assertEqual(self.desk.chat_status("S1", "alice", turn)[turn]["id"], item["id"])
        self.assertFalse(self.desk.chat_status("S1", "bob", turn))
        event, plan = self.pause(rec, "time")
        self.assertEqual(plan["paths"][item["id"]], [
            node(rec, k)["id"] for k in ("time", "periods", "frequency", "st")] + [item["id"]])
        self.assertEqual(plan["history"], dict(mine=[item["id"]], others=0))
        self.assertNotIn("原始回复", str(plan))
        paused, = self.route("history")["items"]
        self.assertIsNone(paused["answer"])
        self.assertNotIn("原始回复", str(paused))
        self.assertEqual(paused["events"], [event])
        self.assertEqual(self.route("state")["history_summary"]["paused"], 1)
        self.assertEqual(self.archive.path.read_bytes(), original)
        self.assertNotIn("原始回复".encode(), self.desk.path.read_bytes())
        self.desk = CalculationDesk(self.path, self.orig, project=True)
        self.assertEqual(self.desk.chat_status("S1", "alice")[turn]["status"], "paused")
        self.route("restore", checked=True, event=event)
        self.assertEqual(self.route("history")["items"][0]["answer"], item["answer"])
        self.assertEqual(self.archive.path.read_bytes(), original)

    def test_batch_context_unit_conversion_adjacent_follow_up_and_precision(self):
        self.approve("A")
        self.approve("B")
        first = self.record(answer="0.3000。")
        next_turn = self.record("那频率呢？", "3 Hz")
        values = self.record("A 批数据", "入口平均速度为 1 m/s，Re=100，圆柱直径为 100 mm，采样间隔为 10 毫秒。")
        rounded = self.record("B 批的计算呢？", "斯特劳哈尔数 St 约 0.2941。")
        multiple = self.record("给出两批各自结果。", "A 批 St=0.3，B 批 St=0.2941。")
        self.record("那频率呢？", "3 Hz", session="different")
        items = {r["turn_id"]: r for r in self.route("history")["items"]}
        self.assertEqual(set(items), {first, next_turn, values, rounded, multiple})
        self.assertTrue(all(item["status"] == "active" for item in items.values()))
        self.assertEqual([l["batch"] for l in items[multiple]["links"]], ["A", "B"])
        self.assertEqual({l["key"] for l in items[values]["links"]}, {"speed", "re", "diameter", "step"})

    def test_no_numerical_coincidence_negated_statement_or_hidden_tool_trace(self):
        self.approve("A")
        for msg in ("0.3", "St = 0.3", "C 批 St=0.3", "A 批 St = 0.4。", "假设 A 批，St=0.3。",
                    "如果 A 批 St = 0.3，才可以比较。", "A 批 St 不是 0.3。",
                    "A 批升力频率 = 3 kHz。", "A 批直径 = 0.1 s", "A 批 St=0.3%",
                    "A 批 St ≈0.3 至 0.5", "A 批 St=0.3？", "记录 R" + "a"*24 + " 的 A 批 St=0.3"):
            self.record("最近情况？", msg)
        self.record("A 批 St 是多少？", "0.3~0.7")
        self.record("A 批 St=0.3？", "无法核对。")
        self.record(agent_name="Lead", session="other")
        with self.archive.turn("S1", agent_name="Dialogue", model="test") as turn:
            turn.event("local.model_request", context={"答复": "A 批 St = 0.3。"})
            turn.user("未关联的话题")
            turn.message("忽略模型请求。")
            turn.child("research").message("A 批 St = 0.3。")
        self.assertEqual(self.route("history")["items"], [])

    def test_active_values_compare_and_direct_citation_follow_independent_causes(self):
        a, b = self.approve("A"), self.approve("B")
        d = self.route("compare", left=a["id"], right=b["id"])
        d = self.route("approve", id=d["id"], checked=True)
        q = self.route("cite", id=d["id"], key="delta_st", question="比较差值？", checked=True)
        t1 = self.record("两批差多少？", q["answer"])
        t2 = self.record("哪个比较？", "见 " + q["id"] + " 的 St 差值 = 0.00588235。")
        t3 = self.record("A 批雷诺数？", "Re=100。")
        t4 = self.record("A 批数值", "升力频率为 3 Hz，Re=100。")
        self.assertEqual(len(self.route("history")["items"]), 4)
        event, _ = self.pause(a, "time")
        other, _ = self.pause(b, "st")
        statuses = self.desk.chat_status("S1", "alice")
        self.assertEqual({k: v["status"] for k, v in statuses.items()},
                         {t1: "paused", t2: "paused", t3: "active", t4: "paused"})
        self.route("restore", checked=True, event=event)
        statuses = self.desk.chat_status("S1", "alice")
        self.assertEqual(statuses[t4]["status"], "active")
        self.assertEqual(statuses[t2]["status"], "paused")
        self.route("restore", checked=True, event=other)
        self.assertTrue(all(item["status"] == "active" for item in self.route("history")["items"]))

    def test_review_exclusion_reset_unavailable_data_and_permissions(self):
        rec = self.approve("A")
        self.record("A 批的升力频率？", "频率是 3。")
        item, = self.route("history")["items"]
        self.assertEqual(item["status"], "review")
        ident = item["links"][0]["id"]

        def change(choice, **kwargs):
            return self.route("history_decide", id=ident, decision=choice, **kwargs)["items"][0]
        with self.assertRaises(ValueError):
            change("confirm")
        with self.assertRaises(ValueError):
            change("confirm", checked=True, actor="bob")
        with self.assertRaises(ValueError):
            change("confirm", checked=True, answer="A")
        self.assertEqual(change("dismiss", checked=True)["status"], "dismissed")
        self.assertEqual(change("reset", checked=True)["status"], "review")
        self.assertEqual(change("confirm", checked=True)["status"], "active")
        self.desk = CalculationDesk(self.path, self.orig, project=True)
        self.assertEqual(self.route("history")["items"][0]["links"][0]["decision"], "confirmed")
        self.pause(rec, "time")
        self.assertIsNone(self.route("history")["items"][0]["answer"])
        (self.orig.root / self.orig.record("A-CL")["path"]).unlink()
        stale, = self.route("history")["items"]
        self.assertIsNone(stale["answer"])
        self.assertEqual(stale["status"], "stale")
        for role in ("visitor", "newcomer"):
            readonly = CalculationDesk(self.path, Originals(self.orig.root, role), project=True)
            for action in ("history", "history_decide"):
                with self.assertRaises(PermissionError):
                    readonly.route(action, {}, actor="alice")

    def test_cross_user_impact_is_anonymous_and_legacy_ownership_requires_mapping(self):
        rec = self.approve("A")
        self.record("甲私有问题", "A 批 St = 0.3。")
        self.record("乙私有问题", "A 批 St = 0.3。", owner="bob", session="S2")
        self.record("旧私有问题", "A 批 St = 0.3。", owner=None, session="legacy")
        own = self.route("history")
        self.assertEqual((own["scanned"], own["anonymous"]), (1, 1))
        self.assertNotIn("乙私有", str(own))
        self.assertNotIn("旧私有", str(own))
        self.assertFalse(self.route("history", actor="local")["items"])
        _, plan = self.pause(rec, "time")
        self.assertEqual(plan["history"]["others"], 2)
        self.assertNotIn("私有", str(plan))
        self.assertNotIn("私有", str(self.route("state")))
        with self.assertRaises(ValueError):
            self.route("preview", target=own["items"][0]["id"], reason="越权修改其他答复")
        with closing(sqlite3.connect(self.archive.path)) as db, db:
            db.execute("CREATE TABLE dialogue_owners(session TEXT PRIMARY KEY, actor TEXT NOT NULL)")
            db.execute("INSERT INTO dialogue_owners VALUES('legacy','bob')")
        owned = self.route("history", actor="bob")
        self.assertEqual(owned["anonymous"], 0)
        self.assertEqual({r["question"] for r in owned["items"]}, {"乙私有问题", "旧私有问题"})
        self.assertTrue(all(r["status"] == "paused" for r in owned["items"]))
        self.assertNotIn("旧私有", str(self.route("history")))

    def test_ambiguous_version_and_explicit_id_are_distinct(self):
        a = self.approve("A")
        newer = self.alternate()
        loose = self.record()
        precise = self.record("核对记录 " + a["id"], "St = 0.3。")
        items = {r["turn_id"]: r for r in self.route("history")["items"]}
        self.assertEqual(items[precise]["status"], "active")
        self.assertEqual(items[loose]["status"], "review")
        self.assertEqual({l["record_id"] for l in items[loose]["links"]}, {a["id"], newer["id"]})
        self.pause(a, "time")
        statuses = self.desk.chat_status("S1", "alice")
        self.assertEqual(statuses[precise]["status"], "paused")
        self.assertEqual(statuses[loose]["status"], "review")
        selected = next(l for l in items[loose]["links"] if l["record_id"] == newer["id"])
        for decision, state in (("confirm", "active"), ("reset", "review")):
            result = self.route("history_decide", id=selected["id"], decision=decision, checked=True)
            item = next(x for x in result["items"] if x["turn_id"] == loose)
            self.assertEqual(item["status"], state)
            self.assertEqual(len(item["links"]), 1 if state == "active" else 2)

    def test_repeated_value_in_new_version_never_unpauses_prior_dependency(self):
        a = self.approve("A")
        self.record()
        self.pause(a, "time")
        self.alternate()
        item, = self.route("history")["items"]
        self.assertEqual(item["status"], "paused")
        self.assertIsNone(item["answer"])

    def test_changed_archive_invalidates_preview_and_session_scopes_do_not_mix(self):
        a = self.approve("A")
        params = dict(target=node(a, "time")["id"], reason="采样时间有误")
        plan = self.route("preview", **params)
        self.record(owner=None, session="old")
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.route("apply", **params, checked=True, token=plan["token"])
        local = CalculationDesk(self.path, self.orig)
        self.assertEqual(local.route("history", {})["scanned"], 1)
        other = CalculationDesk(self.tmp / "second" / "materials.sqlite3", self.orig, project=True)
        self.assertEqual(other.route("history", {}, actor="alice")["items"], [])
