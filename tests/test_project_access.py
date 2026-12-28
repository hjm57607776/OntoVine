"""Exercise project isolation through the real loopback server and disposable files."""
import base64
from contextlib import contextmanager, redirect_stdout
import hashlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import secrets
import shutil
import sys
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from server import project_server
from team_memory import projects
from team_memory.projects import ProjectStore
from tools import projects as cli


@contextmanager
def running(store, project="west", user="alice"):
    with project_server(store, project, user) as server:
        thread = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=5)


class ProjectAccess(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.store = ProjectStore(self.home)
        self.root = self.store.create("west")
        self.password = secrets.token_urlsafe(20) + "橙"
        self.store.add_user("alice", self.password)
        self.store.grant("west", "alice", "member")

    def request(self, server, endpoint, data=None, *, user="alice", password=None, token=None, origin=None):
        headers = {"Origin": origin if origin is not None else server.url, "Content-Type": "application/json"}
        if user:
            payload = f"{user}:{self.password if password is None else password}"
            headers["Authorization"] = "Basic " + base64.b64encode(payload.encode()).decode()
        if data is not None:
            headers["X-Local-Key"] = server.token if token is None else token
        client = HTTPConnection(server.host, timeout=10)
        try:
            body = json.dumps(data).encode() if data is not None else None
            client.request("POST" if body is not None else "GET", endpoint, body, headers)
            response = client.getresponse()
            raw = response.read().decode()
            if response.status == 401:
                self.assertIn("Basic realm=", response.getheader("WWW-Authenticate"))
            return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw
        finally:
            client.close()

    def test_identity_requires_valid_user_on_every_request(self):
        with running(self.store) as server:
            for kwargs in ({"user": ""}, {"user": "bob"}, {"password": "wrong"}):
                self.assertEqual(self.request(server, "/api/identity", **kwargs)[0], 401)
            self.assertEqual(list((self.root / "data").iterdir()), [])
            with patch.object(projects, "_derive", wraps=projects._derive) as derive:
                status, identity = self.request(server, "/api/identity")
                self.assertEqual((status, identity), (200, {
                    "role": "member", "project": "west", "user": "alice", "token": server.token}))
                self.assertEqual(self.request(server, "/memory", password="wrong")[0], 401)
                self.assertEqual(self.request(server, "/api/sources", {}, user="")[0], 401)
                self.assertEqual(self.request(server, "/api/sources", {}, token="wrong")[0], 403)
                self.assertEqual(self.request(server, "/api/sources", {}, origin="null")[0], 403)
                for key in ("project", "project_user", "project_role", "actor", "user", "role"):
                    fake = {"space": "team", key: "bob"}
                    self.assertEqual(self.request(server, "/api/memory/state", fake)[0], 403)
                status, html = self.request(server, "/memory")
                self.assertEqual(status, 200)
                self.assertIn('name="project" content="west"', html)
                self.assertIn('name="user" content="alice"', html)
                self.assertEqual(derive.call_count, 1)

    def test_projects_are_unseeded_and_independent(self):
        self.store.create("east")
        self.store.grant("east", "alice", "member")
        with running(self.store) as west, running(self.store, "east") as east:
            for server in (west, east):
                for path in ("search", "pages", "sources"):
                    self.assertEqual(self.request(server, "/api/" + path, {})[1]["hits"], [])
                self.assertEqual(self.request(server, "/api/memory/state", {"space":"team"})[1]["visible"], [])
                self.assertEqual(self.request(server, "/api/memory/state", {"space":"demo"})[0], 403)
                self.assertEqual(self.request(server, "/api/memory/cycle", {"space":"team","lab":True})[0], 403)
                self.assertEqual(self.request(server, "/api/team/prepare", {})[0], 403)
                self.assertEqual(self.request(server, "/api/team/record", {"example":True})[0], 403)
                self.assertEqual(self.request(server, "/api/original", {"code":"P1"})[0], 404)
                self.assertEqual(self.request(server, "/api/calculations/state", {})[1]["records"], [])
            status, item = self.request(west, "/api/archive", {
                "name": "交接.txt", "payload": base64.b64encode("西区材料".encode()).decode()})
            self.assertEqual(status, 200)
            code = item["source"]["code"]
            self.assertEqual(self.request(west, "/api/original", {"code": code})[1]["lines"], ["西区材料"])
            self.assertEqual(self.request(east, "/api/original", {"code": code})[0], 404)
            self.assertEqual(self.request(east, "/api/sources", {}, token=west.token)[0], 403)
            self.assertEqual(list((self.store.project_path("east") / "originals").iterdir()), [])
            self.assertEqual(west.memory.path, self.root / "data" / "materials.sqlite3")
            self.assertNotEqual(east.memory.path, west.memory.path)
            self.assertFalse(list((self.root / "data").glob("*demo*")))

    def test_project_grants_refresh_and_revoke_without_reusing_old_session(self):
        self.store.create("east")
        with self.assertRaises(PermissionError):
            self.store.authenticate("east", "alice", self.password)
        with running(self.store) as server:
            self.assertEqual(self.request(server, "/api/identity")[0], 200)
            self.store.revoke("west", "alice")
            self.assertEqual(self.request(server, "/api/identity")[0], 403)
            with self.assertRaises(PermissionError):
                server.memory.authorization_check()
            self.store.grant("west", "alice", "member")
            self.assertEqual(self.request(server, "/api/sources", {})[0], 403)
        with running(self.store) as server:
            self.assertEqual(self.request(server, "/api/identity")[0], 200)
            self.store.grant("west", "alice", "newcomer")
            self.assertEqual(self.request(server, "/memory")[0], 403)
        with running(self.store) as reader:
            self.assertEqual(self.request(reader, "/api/memory/state", {"space":"team"})[1]["member"], False)
            self.assertEqual(self.request(reader, "/api/memory/decide", {"space":"team"})[0], 403)
            self.assertEqual(self.request(reader, "/calculations")[0], 404)
            self.assertEqual(self.request(reader, "/api/calculations/state", {})[0], 403)
            self.assertEqual(self.request(reader, "/api/archive", {})[0], 404)
            self.assertEqual(reader.memory.path, self.root / "data" / "materials.sqlite3")
        self.store.grant("west", "alice", "visitor")
        with running(self.store) as visitor:
            self.assertEqual(self.request(visitor, "/memory")[0], 404)
            self.assertEqual(self.request(visitor, "/api/memory/state", {"space":"team"})[0], 404)
            self.assertEqual(self.request(visitor, "/api/sources", {})[0], 200)

    def test_revocation_during_lookup_blocks_reply(self):
        with running(self.store) as server:
            self.request(server, "/api/identity")
            def lookup():
                self.store.revoke("west", "alice")
                return {"hits": ["敏感正文"]}
            with patch.object(server.lib, "search", side_effect=lookup):
                status, data = self.request(server, "/api/search", {})
            self.assertEqual(status, 403)
            self.assertNotIn("敏感正文", str(data))

    def test_audit_review_records_identity_target_and_decision_without_text(self):
        card = dict(kind="知识", title="保留", topic="目录", tags="设备", rule="审计不应收录这段内容",
                    scope="一期", limits="按原件核对", source="来源不应进入日志")
        with running(self.store) as server:
            status, result = self.request(server, "/api/save", {"data":card})
            self.assertEqual(status, 200)
            code = result["code"]
            decision = {"code": code, "expected":1, "action":"确认"}
            self.assertEqual(self.request(server, "/api/review", decision)[0], 200)
            self.assertEqual(self.request(server, "/api/review", decision)[0], 400)
            self.assertEqual(self.request(server, "/api/memory/state", {"space":"team"})[1]["cases"], [])
            self.assertEqual(self.request(server, "/api/pages", {})[1]["hits"], [])
            with patch.object(server.calculations, "route", return_value={"ok":True}) as route:
                self.request(server, "/api/calculations/approve", {"id":"abc","checked":True})
                self.assertEqual(route.call_args.kwargs["actor"], "alice")
        events = self.store.audit("west")
        reviews = [r for r in events["actions"] if r["action"] == "review"]
        self.assertEqual([r["outcome"] for r in reviews], ["failed", "started", "ok", "started"])
        self.assertEqual(reviews[2]["operation"], reviews[3]["operation"])
        self.assertEqual(reviews[2]["decision"], "确认")
        self.assertEqual(reviews[2]["target"], hashlib.sha256(code.encode()).hexdigest())
        self.assertTrue(all(r["actor"] == "alice" and r["role"] == "member" for r in reviews))
        for fragment in (self.password, card["rule"], card["source"]):
            self.assertNotIn(fragment, str(events))
            self.assertNotIn(fragment.encode(), self.store.registry.read_bytes())

    def test_project_marker_invalid_names_and_exclusive_process_lock(self):
        for name in ("../west", "a/b", "a.b", "D:", "bad ", "WEST", "nul"):
            with self.assertRaises(ValueError):
                self.store.project_path(name)
        with self.assertRaises(ValueError):
            self.store.create("west")
        with running(self.store):
            with self.assertRaises(RuntimeError):
                with self.store.exclusive("west"):
                    self.fail("同一进程不应重复获得独占锁")
            check = """from team_memory.projects import ProjectStore
import sys
try:
    with ProjectStore(sys.argv[1]).exclusive('west'):
        sys.exit('lock not held')
except RuntimeError:
    pass
"""
            subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", check, str(self.home)],
                           cwd=projects.BASE, check=True, timeout=15)
        with self.store.exclusive("west") as path:
            self.assertEqual(path, self.root)
        (self.root / "project.json").write_text('{"format":1,"project":"other"}')
        with self.assertRaises(ValueError):
            self.store.bind("west", "alice")

    def test_cli_password_reset_invalidates_every_session(self):
        old = self.store.authenticate("west", "alice", self.password)
        new = secrets.token_urlsafe(19)
        out = io.StringIO()
        with redirect_stdout(out), patch("getpass.getpass", side_effect=[new, new]):
            cli.main(["--home", str(self.home), "reset-password", "alice"])
        self.assertNotIn(new, out.getvalue())
        with self.assertRaises(PermissionError):
            old.check()
        with self.assertRaises(PermissionError):
            self.store.authenticate("west", "alice", self.password)
        self.store.authenticate("west", "alice", new).check()

    def test_install_restored_is_new_only_and_does_not_import_grants(self):
        target = ProjectStore(self.home / "destination")
        staged = target.home / "projects" / "tmp_extract" / "west"
        shutil.copytree(self.root, staged)
        with target.exclusive("west") as root:
            self.assertEqual(target.install_restored("west", staged), root)
        self.assertTrue(root.is_dir())
        self.assertFalse(staged.exists())
        self.assertEqual(target.audit("west")["administration"][0]["action"], "restore")
        with self.assertRaises(PermissionError):
            target.bind("west", "alice")
        shutil.copytree(self.root, staged)
        with target.exclusive("west"), self.assertRaises(ValueError):
            target.install_restored("west", staged)
        self.assertTrue(staged.is_dir())
        # Losing the directory alone must not reactivate an old registered ID.
        root.rename(target.home / "moved")
        with target.exclusive("west"), self.assertRaises(ValueError):
            target.install_restored("west", staged)
        self.assertTrue(staged.is_dir())
