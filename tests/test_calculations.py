"""真实原件、隔离数据库和重启后的复算记录。仅用合成教学数据。"""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import math
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals
from team_memory.library import BASE


EXAMPLES = BASE / "examples"
EXTENDED = EXAMPLES / "首轮样例" / "08 流体仿真扩展"


def node(record, key):
    return next(n for n in record["nodes"] if n["key"] == key)


def upload(originals, name, data):
    body = base64.b64encode(data).decode("ascii")
    return originals.store(name, body)["source"]["code"]


class Calculations(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "data" / "materials.sqlite3"
        self.orig = Originals(self.root / "originals")
        for rec in self.orig.records():
            dest = self.orig.root / rec["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(EXAMPLES / rec["path"], dest)
        self.desk = CalculationDesk(self.path, self.orig)

    def call(self, action, actor="li", **data):
        return self.desk.route(action, data, actor=actor)

    def approve(self, item):
        return self.call("approve", actor="chen", id=item["id"], checked=True)

    def pause(self, target, reason="请核对采样时间"):
        plan = self.call("preview", target=target, reason=reason)
        return self.call("apply", token=plan["token"], target=target, reason=reason, checked=True)

    def test_record_replays_original_results_and_lineage_after_restart(self):
        record = self.call("run", batch="A")
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["id"], self.call("run", batch="A")["id"])
        self.assertEqual(len(self.call("state")["records"]), 1)
        self.assertEqual([s["code"] for s in record["sources"]], ["P1", "A", "A-CL"])
        self.assertTrue(all(s["valid"] and len(s["sha256"]) == 64 for s in record["sources"]))
        self.assertEqual([p["line"] for p in record["peaks"]], [12, 45, 79, 112, 145, 179, 212])
        calc = self.orig.calculate("A")
        for k in ("frequency", "speed", "re", "st", "periods", "integration", "step", "diameter", "nu"):
            self.assertEqual(record["values"][k], calc[k])
        self.assertEqual(node(record, "time")["refs"], [
            dict(code="A-CL", version=1, first=2, last=222, column="时间_s")])
        self.assertEqual(node(record, "speed")["refs"][0]["first"], 9)
        self.assertEqual(node(record, "st")["depends"], [
            node(record, k)["id"] for k in ("frequency", "diameter", "speed")])
        approved = self.approve(record)
        self.assertEqual((approved["actor"], approved["approved_by"]), ("li", "chen"))
        other = CalculationDesk(self.path, Originals(self.orig.root))
        self.assertEqual(other.route("detail", {"id": record["id"]}), approved)
        self.assertFalse(self.path.exists())
        self.assertNotIn(b"A,4.90,-0.3090170", other.path.read_bytes())

    def test_import_arbitrary_batch_into_empty_project_and_replace_time_series(self):
        manifest = self.root / "source_manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        isolated = Originals(self.root / "new-project", manifest=manifest)
        self.desk = CalculationDesk(self.path, isolated)

        def lines(code):
            return "\n".join(self.orig.current(code)["lines"])
        ref = upload(isolated, "定义.txt", lines("P1").encode())
        card = lines("A").replace("算例 A", "算例 Q29").replace("A升力", "Q29升力")
        csv = lines("A-CL").replace("\nA,", "\nQ29,")
        fields = dict(batch="Q29", reference_code=ref,
                      card_code=upload(isolated, "新工况.txt", card.encode()),
                      series_code=upload(isolated, "新序列.csv", csv.encode()))
        first = self.approve(self.call("run", **fields))
        self.pause(node(first, "time")["id"])
        self.assertEqual(self.call("run", **fields)["status"], "paused")
        # 同卡新时序采用另一批次内人工构造的 2 Hz 稳定信号，不能继承旧的核准或数值。
        raw = csv.splitlines()
        for i in range(1, len(raw)):
            batch, t, _ = raw[i].split(",")
            raw[i] = f"{batch},{t},{math.cos(4 * math.pi * float(t))}"
        fields["series_code"] = upload(isolated, "新序列.csv", "\n".join(raw).encode())
        second = self.call("run", **fields)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((second["status"], second["values"]["frequency"]), ("pending", 2))
        self.assertEqual(self.call("detail", id=first["id"])["status"], "paused")
        self.approve(second)
        # 同卡同字段仍共用暂停状态。
        self.pause(node(second, "diameter")["id"], "直径记录需要复查")
        for record in (first, second):
            self.assertNotIn("re", self.call("detail", id=record["id"])["values"])

    def test_legacy_calculators_and_range_search_observe_corrections(self):
        from server import Server
        from team_memory.library import Library
        from team_memory.research import ranges
        rec = self.approve(self.call("run", batch="A"))
        event = self.pause(node(rec, "time")["id"])["event"]
        with Server(Library(self.path), 0, self.orig) as app:
            for src in app.team.extra.records():
                dest = self.orig.root / src["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(EXAMPLES / src["path"], dest)
            with self.assertRaisesRegex(ValueError, "暂停"):
                app.originals.calculate("A")
            with self.assertRaisesRegex(ValueError, "暂停"):
                app.team.prepare()
            with self.assertRaisesRegex(ValueError, "暂停"):
                app.team.record(example=True)
            self.assertAlmostEqual(app.originals.calculate("B")["st"], 6 / 2.04 * .1)
            freq = ranges(app.originals, "frequency", "Hz", 0)
            self.assertEqual([m["batch"] for m in freq["missing"]], ["A"])
            self.assertEqual([m["batch"] for m in freq["rows"]], ["B"])
            self.assertEqual(ranges(app.originals, "re", "无量纲", 0)["rows"][0]["value"], 100)
            self.call("restore", event=event, checked=True)
            self.assertEqual(app.originals.calculate("A")["frequency"], 3)
            self.assertIn("0.3000", app.team.prepare()["after"])
            self.pause(node(rec, "window")["id"])
            self.assertEqual(ranges(app.originals, "re", "无量纲", 0)["rows"][0]["span"], [])

    def test_extended_valid_signals_and_invalid_inputs(self):
        for batch in ("C", "D", "E", "F", *(f"X{i:02}" for i in range(1, 21))):
            with self.subTest(batch=batch):
                card = EXTENDED / f"{batch}工况卡.txt"
                series = EXTENDED / f"{batch}升力时序.csv"
                data = dict(batch=batch, card_code=upload(self.orig, card.name, card.read_bytes()),
                            series_code=upload(self.orig, series.name, series.read_bytes()))
                if batch.startswith("X"):
                    with self.assertRaises(ValueError):
                        self.call("run", **data)
                else:
                    result = self.call("run", **data)
                    self.assertAlmostEqual(result["values"]["st"],
                                           {"C": .25, "D": .25, "E": .32, "F": .3}[batch])
        self.assertEqual(len(self.call("state")["records"]), 4)

    def test_unsupported_or_incomplete_sources_leave_no_draft(self):
        for request, reason in [
            (dict(batch="A", series_code="A-CL"), "同时选择"),
            (dict(batch="C"), "工况卡"),
            (dict(batch="A", reference_code="P2"), "参考速度|公式"),
            (dict(batch="A", card_code="A", series_code="B-CL"), "时序与工况"),
            (dict(batch="B", card_code="A", series_code="B-CL"), "工况编号"),
            (dict(batch="../A"), "批次"),
            (dict(batch="A", card_code="A-CL", series_code="A"), "工况卡"),
        ]:
            with self.subTest(request=request), self.assertRaisesRegex(ValueError, reason):
                self.call("run", **request)
        self.assertFalse(self.call("state")["records"])

    def test_approved_comparison_inherits_only_the_actual_dependencies(self):
        a = self.call("run", batch="A")
        b = self.approve(self.call("run", batch="B"))
        args = dict(left=a["id"], right=b["id"])
        with self.assertRaisesRegex(ValueError, "核准"):
            self.call("compare", **args)
        self.approve(a)
        with self.assertRaisesRegex(ValueError, "不同"):
            self.call("compare", left=a["id"], right=a["id"])
        c = self.approve(self.call("compare", **args))
        self.assertEqual(c["parents"], [a["id"], b["id"]])
        self.assertAlmostEqual(c["values"]["delta_st"], .3 - 6 / 2.04 * .1)
        delta = node(c, "delta_st")["id"]
        target = node(a, "time")["id"]
        fix = dict(target=target, reason="时间列换算待查")
        plan = self.call("preview", **fix)
        self.assertEqual(plan["paths"][delta],
                         [node(a, k)["id"] for k in ("time", "periods", "frequency", "st")] + [delta])
        self.assertIn(node(a, "diameter")["id"], plan["retained"])
        self.assertIn(node(b, "st")["id"], plan["retained"])
        self.assertEqual(self.call("detail", id=c["id"])["status"], "approved")
        event = self.call("apply", **fix, token=plan["token"], checked=True)
        self.assertEqual(event["paused"], plan["affected"])
        self.assertEqual(self.call("detail", id=b["id"]), b)
        view = self.call("detail", id=a["id"])
        self.assertEqual(view["values"]["re"], 100)
        self.assertNotIn("st", view["values"])
        self.assertIsNone(node(view, "frequency")["value"])
        self.assertEqual(view["peaks"], [])
        self.assertFalse(self.call("detail", id=c["id"])["values"])
        self.assertEqual(self.call("restore", event=event["event"], checked=True)["restored"],
                         plan["affected"])
        self.assertEqual(self.call("detail", id=c["id"]), c)
        self.pause(node(a, "integration")["id"], "仅积分设置待复核")
        self.assertEqual(self.call("detail", id=c["id"]), c)

    def test_cited_value_tracks_source_and_comparison_without_repeating_question(self):
        a = self.approve(self.call("run", batch="A"))
        b = self.approve(self.call("run", batch="B"))
        c = self.approve(self.call("compare", left=a["id"], right=b["id"]))
        q = self.call("cite", id=c["id"], key="delta_st", checked=True, question="差值是 42 吗？")
        freq = self.call("cite", id=a["id"], key="frequency", checked=True, question="升力频率？")
        re = self.call("cite", id=a["id"], key="re", checked=True, question="雷诺数？")
        self.assertIn("3 Hz", freq["answer"])
        self.assertNotIn("差值是 42 吗", q["answer"])
        self.assertEqual((q["kind"], q["status"], q["parents"]), ("citation", "approved", [c["id"]]))
        target = node(a, "time")["id"]
        plan = self.call("preview", target=target, reason="采样时间可疑")
        self.assertEqual(plan["paths"][q["nodes"][0]["id"]][-2:],
                         [node(c, "delta_st")["id"], node(q, "answer")["id"]])
        e1 = self.pause(target)
        e2 = self.pause(node(b, "st")["id"], "第二批另有疑点")
        for item in (q, freq):
            self.assertNotIn(item["answer"], str(self.call("state")))
            view = self.call("detail", id=item["id"])
            self.assertIsNone(view["answer"])
            self.assertIsNone(node(view, "answer")["value"])
            self.assertEqual(view["values"], {})
        self.assertEqual(self.call("detail", id=re["id"]), re)
        self.call("restore", event=e1["event"], checked=True)
        self.assertEqual(self.call("detail", id=freq["id"]), freq)
        self.assertIsNone(self.call("detail", id=q["id"])["answer"])
        self.call("restore", event=e2["event"], checked=True)
        self.assertEqual(self.call("detail", id=q["id"]), q)
        (self.orig.root / self.orig.record("A-CL")["path"]).unlink()
        stale = self.call("detail", id=q["id"])
        self.assertEqual(stale["status"], "stale")
        self.assertNotIn(q["answer"], str(stale))

    def test_no_user_supplied_unreviewed_or_paused_answers(self):
        a = self.call("run", batch="A")
        data = dict(id=a["id"], key="st", question="St？", checked=True)
        with self.assertRaises(ValueError):
            self.call("cite", **data)
        self.approve(a)
        for change in (dict(question=""), dict(checked=1), dict(answer="42"), dict(key="time")):
            with self.assertRaises(ValueError):
                self.call("cite", **(data | change))
        self.pause(node(a, "time")["id"])
        with self.assertRaises(ValueError):
            self.call("cite", **data)
        self.assertEqual(len(self.call("state")["records"]), 1)

    def test_multiple_causes_and_restore_recheck(self):
        r = self.approve(self.call("run", batch="A"))
        target = node(r, "time")["id"]
        a = self.pause(target)
        b = self.pause(target, "时间原点不明")
        c = self.pause(node(r, "diameter")["id"], "直径待查")
        self.assertFalse(self.call("restore", checked=True, event=a["event"])["restored"])
        restored = self.call("restore", checked=True, event=b["event"])["restored"]
        self.assertIn(node(r, "frequency")["id"], restored)
        self.assertNotIn(node(r, "st")["id"], restored)
        self.assertNotIn("st", self.call("detail", id=r["id"])["values"])
        self.call("restore", actor="wang", checked=True, event=c["event"])
        self.assertEqual(self.call("detail", id=r["id"]), r)
        history = self.call("state")["events"]
        self.assertFalse(any(e["active"] for e in history))
        self.assertEqual(history[-1]["restored_by"], "wang")
        with self.assertRaises(ValueError):
            self.call("restore", checked=True, event=c["event"])

    def test_rejects_changed_preview_or_actor_and_unconfirmed_writes(self):
        a = self.call("run", batch="A")
        for checked in (False, 1, "True", None):
            with self.assertRaises(ValueError):
                self.call("approve", id=a["id"], checked=checked)
        self.approve(a)
        fix = dict(target=node(a, "speed")["id"], reason="核对速度定义")
        plan = self.call("preview", **fix)
        data = dict(**fix, token=plan["token"], checked=True)
        for change in (dict(actor="other"), dict(reason="不同理由"), dict(token=""), dict(checked=1)):
            with self.assertRaises(ValueError):
                self.call("apply", **(data | change))
        b = self.approve(self.call("run", batch="B"))
        self.call("compare", left=a["id"], right=b["id"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.call("apply", **data)
        self.assertEqual(self.call("state")["events"], [])

    def test_tampered_or_superseded_original_suppresses_derived_results(self):
        a = self.approve(self.call("run", batch="A"))
        b = self.approve(self.call("run", batch="B"))
        c = self.approve(self.call("compare", left=a["id"], right=b["id"]))
        event = self.pause(node(a, "time")["id"])
        file = self.orig.root / self.orig.record("A-CL")["path"]
        data = file.read_bytes()
        file.write_bytes(data + b"\n")
        stale = self.call("detail", id=a["id"])
        self.assertEqual(stale["status"], "stale")
        self.assertNotIn("st", stale["values"])
        self.assertNotIn("delta_st", self.call("detail", id=c["id"])["values"])
        self.assertEqual(stale["values"]["re"], 100)
        with self.assertRaisesRegex(ValueError, "失效"):
            self.call("restore", event=event["event"], checked=True)
        file.write_bytes(data)
        self.orig.registered["A-CL"]["version"] += 1
        new = self.call("run", batch="A")
        self.assertEqual(new["status"], "pending")
        self.assertNotEqual(new["id"], a["id"])
        self.assertEqual(self.call("detail", id=a["id"])["status"], "stale")
        file.unlink()
        with self.assertRaises(ValueError):
            self.approve(new)
        self.assertEqual(self.call("detail", id=b["id"]), b)

    def test_permissions_unknown_fields_and_project_isolation(self):
        for role in ("newcomer", "visitor"):
            desk = CalculationDesk(self.path, Originals(self.orig.root, role))
            for action in ("state", "detail", "run", "approve", "compare", "preview", "apply", "restore", "cite"):
                with self.assertRaises(PermissionError):
                    desk.route(action, {}, actor="member")
        self.assertFalse(self.desk.path.exists())
        with self.assertRaises(ValueError):
            self.desk.route("run", dict(batch="A", actor="member"))
        self.call("run", batch="A")
        other = CalculationDesk(self.root / "other" / "materials.sqlite3", self.orig)
        self.assertFalse(other.route("state", {})["records"])

    def test_concurrent_approval_and_content_integrity(self):
        r = self.call("run", batch="A")

        def approve(actor):
            try:
                return self.call("approve", id=r["id"], checked=True, actor=actor)["approved_by"]
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            approved = list(filter(None, pool.map(approve, ("li", "wang"))))
        self.assertEqual(approved, [self.call("detail", id=r["id"])["approved_by"]])
        with closing(sqlite3.connect(self.desk.path)) as db, db:
            db.execute("UPDATE calculations SET payload=replace(payload,'0.3','0.4')")
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.call("detail", id=r["id"])
