"""Shared project acceptance with real HTTP requests and disposable accounts."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import secrets
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

from server import project_server, shared_project_server
from team_memory.projects import ProjectStore
from tools import backup


@contextmanager
def online(store, project="trial", **kwargs):
    with shared_project_server(store, project, **kwargs) as server:
        worker = Thread(target=server.serve_forever, args=(.025,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=5)


class Browser:
    def __init__(self, server):
        self.server = server
        self.jar = ""
        self.token = ""

    def request(self, path, data=None, *, origin=None, **headers):
        server = self.server
        args = {"Origin": server.url if origin is None else origin, "Content-Type": "application/json",
                "Cookie": self.jar, "X-Local-Key": self.token, **headers}
        with closing(HTTPConnection(server.host, timeout=12)) as client:
            body = None if data is None else json.dumps(data).encode()
            client.request("GET" if body is None else "POST", path, body, args)
            reply = client.getresponse()
            raw = reply.read().decode()
            if raw and reply.headers.get_content_type() == "application/json":
                raw = json.loads(raw)
            return reply.status, raw, reply.headers

    def login(self, user, password):
        status, data, headers = self.request("/api/login", dict(user=user, password=password))
        if status != 200:
            raise AssertionError(("login", status, data))
        self.token = data["token"]
        self.jar = headers.get("Set-Cookie", "").split(";")[0]
        return headers["Set-Cookie"]

    def call(self, name, **args):
        return self.request("/api/" + name, args)[:2]


class Multiuser(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(self.enterContext(TemporaryDirectory()))
        self.store.create("trial")
        self.accounts = {"lin": secrets.token_urlsafe(20) + "茶", "lu": secrets.token_urlsafe(20)}
        for user, password in self.accounts.items():
            self.store.add_user(user, password)
            self.store.grant("trial", user, "member")

    def open(self, app, user):
        browser = Browser(app)
        browser.login(user, self.accounts[user])
        return browser

    def test_landing_login_csrf_and_replacement(self):
        with online(self.store) as app:
            browser = Browser(app)
            code, _, headers = browser.request("/memory")
            self.assertEqual((code, headers["Location"]), (303, "/login"))
            status, html, _ = browser.request("/login")
            self.assertEqual(status, 200)
            self.assertNotIn("@@", html)
            for name in ("style.css", "login.css", "login.js"):
                self.assertEqual(browser.request("/" + name)[0], 200)
            login = dict(user="lin", password=self.accounts["lin"])
            for kw in ({"origin": "null"}, {"Host": "untrusted.invalid"}):
                self.assertEqual(browser.request("/api/login", login, **kw)[0], 403)
            self.assertEqual(browser.request("/api/login", {**login, "role": "member"})[0], 401)
            self.assertEqual(browser.request("/api/identity")[0], 401)
            self.assertEqual(list((self.store.project_path("trial") / "data").iterdir()), [])
            cookie = browser.login(**login)
            for attr in ("HttpOnly", "SameSite=Lax", "Max-Age=28800", "Path=/"):
                self.assertIn(attr, cookie)
            self.assertNotIn(self.accounts["lin"], cookie)
            self.assertEqual(browser.request("/api/identity")[1]["user"], "lin")
            past = Browser(app)
            past.jar, past.token = browser.jar, browser.token
            browser.login("lu", self.accounts["lu"])
            self.assertNotEqual(past.token, browser.token)
            self.assertEqual(past.call("sources")[0], 401)
            self.assertEqual(browser.request("/api/sources", {}, **{"X-Local-Key": past.token})[0], 403)
            self.assertEqual(browser.request("/api/identity")[1]["user"], "lu")
            self.assertEqual(browser.call("sources", actor="lin")[0], 403)

    def test_simultaneous_actors_edit_and_review_one_card(self):
        card = dict(kind="知识", title="边界", topic="核验", tags="条件", rule="这份内容无需进入审计",
                    scope="本轮", limits="按原件核对", source="内部编号")
        with online(self.store) as app, ThreadPoolExecutor(2) as pool:
            lin, lu = pool.map(lambda u: self.open(app, u), self.accounts)
            self.assertNotEqual(lin.token, lu.token)
            code = lin.call("save", data=card)[1]["code"]
            self.assertEqual(lu.call("read", code=code)[0], 200)
            gate = Barrier(2)

            def review(actor):
                gate.wait(5)
                return actor.call("review", code=code, action="确认", expected=1)[0]

            self.assertEqual(sorted(pool.map(review, [lin, lu])), [200, 400])
            self.assertEqual(lin.call("read", code=code), lu.call("read", code=code))
            audit = self.store.audit("trial")["actions"]
            actions = [e for e in audit if e["action"] == "review" and e["outcome"] != "started"]
            self.assertEqual({e["actor"] for e in actions}, {"lin", "lu"})
            self.assertEqual({e["outcome"] for e in actions}, {"ok", "failed"})
            self.assertNotIn(card["rule"], str(audit))
            for password in self.accounts.values():
                self.assertNotIn(password, str(audit))

    def test_grant_revocation_regrant_and_password_rotation(self):
        with online(self.store) as app:
            lin, lu = (self.open(app, u) for u in self.accounts)
            self.store.revoke("trial", "lin")
            self.store.grant("trial", "lin", "newcomer")
            self.assertEqual(lin.request("/api/identity")[0], 401)
            lin = self.open(app, "lin")
            self.assertEqual(lin.request("/api/identity")[1]["role"], "newcomer")
            self.assertEqual(lin.request("/calculations")[0], 404)
            self.assertEqual(lin.call("calculations/state")[0], 403)
            self.assertEqual(lu.call("calculations/state")[0], 200)
            self.store.add_user("lin", self.accounts["lin"], reset=True)
            self.assertEqual(lin.call("sources")[0], 401)
            self.assertEqual(lu.call("sources")[0], 200)

    def test_same_account_sessions_separate_connections_and_project_lock(self):
        with online(self.store) as app:
            first, second = (self.open(app, "lin") for _ in range(2))
            self.assertNotEqual(first.token, second.token)
            self.assertEqual(first.call("connection", key="sk-" + secrets.token_hex(16))[0], 200)
            self.assertTrue(first.call("inbox")[1]["ready"])
            self.assertFalse(second.call("inbox")[1]["ready"])
            with self.assertRaises(RuntimeError):
                backup.create(self.store, "trial", self.store.home / "copy.zip")
            with self.assertRaises(RuntimeError), project_server(self.store, "trial", "lin"):
                self.fail("second process must not start")
            with self.assertRaises(RuntimeError), shared_project_server(self.store, "trial"):
                self.fail("second listener must not start")
            self.assertEqual(first.call("stop"), (200, dict(ok=True, logout=True)))
            self.assertEqual(first.request("/api/identity")[0], 401)
            self.assertFalse(app.stopping)
            self.assertEqual(second.call("inbox")[0], 200)
        backup.create(self.store, "trial", self.store.home / "copy.zip")

    def test_login_on_two_ports_preserves_cookie_selection(self):
        self.store.create("another")
        self.store.grant("another", "lin", "visitor")
        with online(self.store) as app, online(self.store, "another") as other:
            first, second = self.open(app, "lin"), self.open(other, "lin")
            self.assertNotEqual(first.jar.split("=")[0], second.jar.split("=")[0])
            self.assertNotIn(second.jar, first.jar)
            first.jar = second.jar = first.jar + "; " + second.jar
            self.assertEqual(first.request("/api/identity")[1]["role"], "member")
            self.assertEqual(second.request("/api/identity")[1]["role"], "visitor")
            self.assertEqual(second.call("logout")[0], 200)
            self.assertEqual(first.call("sources")[0], 200)

    def test_basic_api_separate_from_browser(self):
        with online(self.store) as app:
            lin = self.open(app, "lin")
            client = Browser(app)
            basic = "Basic " + b64encode(("lu:" + self.accounts["lu"]).encode()).decode()
            args = {"Authorization": basic}
            self.assertEqual(lin.request("/api/identity", **args)[0], 403)
            identity = client.request("/api/identity", **args)[1]
            self.assertEqual(identity["user"], "lu")
            client.token = identity["token"]
            self.assertEqual(client.request("/api/sources", {}, **args)[0], 200)
            self.assertEqual(client.request("/api/sources", {})[0], 401)
            self.assertEqual(client.request("/api/logout", {}, **args)[0], 200)
            self.assertEqual(client.request("/api/sources", {}, **args)[0], 401)
            self.assertNotEqual(client.request("/api/identity", **args)[1]["token"], client.token)
            self.assertEqual(lin.call("sources")[0], 200)

    def test_logout_during_chat_invalidates_only_that_users_work(self):
        called, resume = Event(), Event()

        def flash(call, history, message, *args, **kwargs):
            if message == "等待本轮":
                called.set()
                self.assertTrue(resume.wait(8))
            return {"answer": "本次答复"}, "offline", {}

        with online(self.store) as app, patch("team_memory.dialogue.flash", side_effect=flash), \
                ThreadPoolExecutor(2) as pool:
            lin, lu = (self.open(app, u) for u in self.accounts)
            for user in (lin, lu):
                self.assertEqual(user.call("connection", key="sk-" + secrets.token_hex(16))[0], 200)
            response = lin.call("talk", message="开启对话")
            self.assertEqual(response[0], 200)
            sid = response[1]["session"]
            self.assertEqual(lu.call("talk", message="无权接续", session=sid)[0], 400)
            request = pool.submit(lin.call, "talk", message="等待本轮", session=sid)
            try:
                self.assertTrue(called.wait(5))
                self.assertEqual(lu.call("talk", message="独立提问")[0], 200)
                self.assertEqual(lin.call("logout")[0], 200)
                self.assertFalse(request.done())
            finally:
                resume.set()
            self.assertEqual(request.result(timeout=6)[0], 403)
            self.assertTrue(lu.call("inbox")[1]["ready"])

    def test_expiry_and_network_boundaries(self):
        for args in (dict(bind="0.0.0.0"), dict(public_host="corp.example.invalid"),
                     dict(bind="localhost"), dict(session_ttl=0),
                     dict(tls_cert="a", tls_key="b", public_host="bad/path")):
            with self.assertRaises(ValueError), shared_project_server(self.store, "trial", **args):
                self.fail("invalid listener")
        with online(self.store, session_ttl=60) as app:
            lin = self.open(app, "lin")
            _, scope = app.pool.browser(app.pool.read_cookie(lin.jar))
            scope.session.expire_after(0)
            self.assertEqual(lin.call("sources")[0], 401)
            with self.assertRaises(PermissionError):
                scope.session.check()

    def test_sweep_stops_expired_workers_but_keeps_other_members_running(self):
        with online(self.store) as app, patch("team_memory.memory_maintenance.Maintenance.run",
                                             return_value={"processed": 0}):
            lin, lu = (self.open(app, user) for user in self.accounts)
            for browser in (lin, lu):
                self.assertEqual(browser.call("connection", key="sk-" + secrets.token_hex(16))[0], 200)
                status, body = browser.call("memory/maintenance_start", space="team", send=True,
                                            checked=True, initialize=True)
                self.assertEqual(status, 200)
                self.assertTrue(body["enabled"])
            a, b = [app.pool.browser(app.pool.read_cookie(browser.jar))[1] for browser in (lin, lu)]
            first, second = (scope.memory.maintenance._thread for scope in (a, b))
            self.assertIsNot(first, second)
            a.session.expire_after(0)
            app.pool._sweep = 0
            app.service_actions()
            first.join(4)
            self.assertFalse(first.is_alive())
            self.assertIsNone(a.dialogue.connection)
            self.assertEqual(lin.call("sources")[0], 401)
            self.assertTrue(second.is_alive())
            self.assertTrue(lu.call("memory/maintenance", space="team")[1]["enabled"])
            self.store.grant("trial", "lu", "visitor")
            app.pool._sweep = 0
            app.service_actions()
            second.join(4)
            self.assertFalse(second.is_alive())
            self.assertIsNone(b.dialogue.connection)
            self.assertEqual(lu.call("sources")[0], 401)
