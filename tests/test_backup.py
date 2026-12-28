"""Recovery drills always use disposable homes and synthetic records."""
import base64
from contextlib import closing
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from server import project_server
from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals
from team_memory.library import BASE
from team_memory.projects import ProjectStore
from tools import backup


def desk(root):
    return CalculationDesk(root / "data/materials.sqlite3",
                           Originals(root / "originals", manifest=root / "source_manifest.json"))


class Backup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.store = ProjectStore(self.tmp / "old")
        self.root = self.store.create("cfd")
        self.other = ProjectStore(self.tmp / "new")
        self.archive = self.tmp / "drill.zip"

    def create(self):
        return backup.create(self.store, "cfd", self.archive)

    def test_recover_audited_record_with_active_correction_and_no_grant(self):
        pw = secrets.token_urlsafe(24)
        self.store.add_user("alice", pw)
        self.store.grant("cfd", "alice", "member")
        with project_server(self.store, "cfd", "alice") as app:
            app.session.login("alice", pw)
            app.start_project()
            with self.assertRaises(RuntimeError):
                self.create()
            src = Originals(BASE / "examples")

            def upload(code):
                path = src.root / src.record(code)["path"]
                return app.originals.store(path.name, base64.b64encode(path.read_bytes()).decode())["source"]["code"]

            def call(name, **data):
                with app.session.operation(name, data):
                    return app.calculations.route(name, data, actor=app.actor)
            r = call("run", batch="A", reference_code=upload("P1"), card_code=upload("A"), series_code=upload("A-CL"))
            call("approve", id=r["id"], checked=True)
            answer = call("cite", id=r["id"], key="st", question="本批 St 为多少？", checked=True)
            params = dict(target=next(n["id"] for n in r["nodes"] if n["key"] == "time"), reason="时间列有疑点")
            event = call("apply", token=call("preview", **params)["token"], checked=True, **params)["event"]
            before = call("state")
        details = self.create()
        self.assertEqual(details["originals"], 3)
        self.assertGreaterEqual(details["databases"], 3)
        self.assertEqual(details, backup.verify(self.archive))
        with ZipFile(self.archive) as z:
            self.assertNotIn("access.sqlite3", " ".join(z.namelist()))
        self.assertEqual(details, backup.restore(self.other, "cfd", self.archive))
        self.assertEqual(self.store.audit("cfd")["actions"], self.other.audit("cfd")["actions"])
        self.assertEqual([e["action"] for e in self.other.audit("cfd")["administration"]], ["restore"])
        with self.assertRaises(PermissionError):
            self.other.authenticate("cfd", "alice", pw)
        restored = desk(self.other.project_path("cfd"))
        self.assertEqual(restored.route("state", {}), before)
        self.assertIsNone(restored.route("detail", {"id": answer["id"]})["answer"])
        restored.route("restore", dict(event=event, checked=True), actor="bob")
        self.assertEqual(restored.route("detail", {"id": answer["id"]})["answer"], answer["answer"])

    def test_sqlite_snapshot_includes_committed_wal(self):
        p = self.root / "data/materials.sqlite3"
        with closing(sqlite3.connect(p)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE a(x)")
            db.execute("INSERT INTO a VALUES (17)")
            db.commit()
            db.execute("INSERT INTO a VALUES (18)")
            self.create()
        backup.restore(self.other, "cfd", self.archive)
        with closing(sqlite3.connect(self.other.project_path("cfd") / "data" / p.name)) as db:
            self.assertEqual(db.execute("SELECT * FROM a").fetchall(), [(17,)])

    def test_empty_project_no_overwrite_or_relabel(self):
        self.assertEqual(self.create()["files"], 2)
        with self.assertRaises(ValueError):
            self.create()
        with self.assertRaises(ValueError):
            backup.restore(self.other, "misc", self.archive)
        with self.assertRaises(ValueError):
            backup.restore(self.store, "cfd", self.archive)
        backup.restore(self.other, "cfd", self.archive)
        self.assertEqual(desk(self.other.project_path("cfd")).route("state", {})["records"], [])

    def test_damage_or_unexpected_paths_never_installed(self):
        self.create()
        with ZipFile(self.archive) as z:
            items = {n: z.read(n) for n in z.namelist()}
        for name in ["project.json", "../escaped", "data/aux.sqlite3", "data\\bad", "Project.json",
                     "access.sqlite3", "/project.json", "C:/a"]:
            file = self.tmp / "bad.zip"
            with ZipFile(file, "w") as z:
                for key, value in {**items, name: b"x"}.items():
                    z.writestr(key, value)
            with self.assertRaises(ValueError):
                backup.restore(self.other, "cfd", file)
            self.assertFalse(self.other.project_path("cfd").exists())
        self.assertFalse((self.tmp / "escaped").exists())

    def test_bad_database_or_unindexed_source_no_archive(self):
        for filename in ("data/unknown", "data/materials.sqlite3", "originals/secret.txt",
                         "originals/项目原件/" + "a" * 64 + "/数据.csv"):
            dest = self.root / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"invalid file")
            with self.assertRaises((ValueError, sqlite3.Error)):
                self.create()
            self.assertFalse(self.archive.exists())
            dest.unlink()

    def test_truncated_database_must_not_be_normalized_into_empty_snapshot(self):
        (self.root / "data/materials.sqlite3").touch()
        with self.assertRaisesRegex(ValueError, "数据库为空"):
            self.create()
        self.assertFalse(self.archive.exists())

    def test_ledger_missing_tables_is_not_reinitialized_during_verification(self):
        with closing(sqlite3.connect(self.root / "data/materials.calculations.sqlite3")) as db:
            db.execute("CREATE TABLE unrelated(x)")
        with self.assertRaises(sqlite3.Error):
            self.create()
        self.assertFalse(self.archive.exists())

    def test_reject_inside_live_projects_and_orphan_wal(self):
        with self.assertRaises(ValueError):
            backup.create(self.store, "cfd", self.root / "copy.zip")
        (self.root / "data/materials.sqlite3-wal").touch()
        with self.assertRaises(ValueError):
            self.create()
