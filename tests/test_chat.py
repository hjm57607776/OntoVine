"""End-to-end project permissions, consent and private shortlist behavior."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch

from team_memory.chat import Suggestions, classify, route
from tests import test_project_access as access
from tests.test_multiuser import Browser, online

FACT = "星航试验已核实的目标温度为 55 °C。"
TOPIC = "星航试验的目标温度是多少？"


class ChatBoundary(unittest.TestCase):
    setUp = access.ProjectAccess.setUp
    request = access.ProjectAccess.request

    def colleague(self, role="member"):
        self.store.add_user("bob", self.password)
        self.store.grant("west", "bob", role)

    def test_entry_and_chat_requests_require_the_right_role_and_origin(self):
        self.colleague("newcomer")
        with online(self.store, "west") as app:
            a, b = Browser(app), Browser(app)
            a.login("alice", self.password)
            b.login("bob", self.password)
            self.assertIn('id="composer"', a.request("/")[1])
            self.assertEqual(a.request("/library")[0], 200)
            self.assertNotIn('id="composer"', b.request("/")[1])
            self.assertEqual(b.request("/chat.js")[0], 404)
            for op in ("list", "suggestions", "files/list", "ask"):
                path = "/api/chat/" + op
                self.assertEqual(b.request(path, {})[0], 404)
                self.assertEqual(a.request(path, {}, **{"X-Local-Key":"bad"})[0], 403)
                self.assertEqual(a.request(path, {}, origin="null")[0], 403)
                self.assertEqual(a.request(path, {"actor":"bob"})[0], 403)
            self.assertEqual(a.request("/api/chat/ask", {})[0], 400)
            self.assertEqual(a.request("/api/chat/ask", {"message":"x" * 20000})[0], 400)
            payload = {"name":"field.txt", "content":b64encode(("观测\n" * 3000).encode()).decode()}
            self.assertEqual(a.request("/api/chat/files/upload", payload)[0], 200)

    def test_capture_only_user_message_private_until_explicit_consent(self):
        self.colleague()
        with online(self.store, "west") as app:
            a, b = Browser(app), Browser(app)
            a.login("alice", self.password)
            b.login("bob", self.password)
            def call(server, action, **data):
                return server.call("chat/" + action, **data)
            status, answer = call(a, "ask", message=FACT)
            self.assertEqual(status, 200)
            sid = answer["suggestion"]
            self.assertTrue(sid)
            self.assertEqual(call(b, "suggestions")[1]["items"], [])
            self.assertEqual(call(b, "share", id=sid, confirmed=True)[0], 400)
            self.assertEqual(call(a, "share", id=sid, confirmed=1)[0], 400)
            self.assertEqual(call(a, "share", id=sid, confirmed=True, text="forged")[0], 400)
            self.assertEqual(b.call("memory/state", space="team")[1]["pending"], [])
            self.assertIsNone(call(a, "ask", message=FACT)[1]["suggestion"])
            self.assertEqual(call(a, "suggestions")[1]["items"][0]["text"], FACT)
            self.assertEqual(call(a, "share", id=sid, topic=TOPIC, confirmed=True)[1]["status"], "pending")
            self.assertEqual(call(a, "share", id=sid, confirmed=True)[0], 400)
            self.assertEqual(call(a, "suggestions")[1]["items"], [])
            self.assertEqual(call(b, "ask", message=TOPIC)[1]["citations"], [])
            row, = b.call("memory/state", space="team")[1]["pending"]
            self.assertEqual(row["claim"], FACT)
            self.assertEqual(b.call("memory/decide", space="team", id=row["id"], decision="accept", checked=True)[0], 200)
            hit, = call(b, "ask", message=TOPIC)[1]["citations"]
            self.assertEqual(hit["quote"], FACT)

    def test_no_implicit_consent_or_credentials(self):
        for rejected in ("星航试验是否已验证？", "未验证这次方法是否适用", "实测密码不能这样写",
                         "实测发现数值可能有误", "请记下这个\n另一段内容", "不要记住这个更正"):
            self.assertIsNone(classify(rejected))
        self.assertEqual(classify("更正，星航的温度应改为 55 °C。"), "更正")
        self.assertEqual(classify("降温时需要先关泵再关阀。"), "操作方法")

    def test_shortlist_survives_restart_and_batch_reads(self):
        with access.running(self.store) as a:
            self.request(a, "/")
            for i in range(5):
                route(a.dialogue, "ask", {"message":FACT+str(i)})
            with closing(sqlite3.connect(Suggestions(a.dialogue).path)) as db:
                self.assertNotIn(FACT, str(db.execute("SELECT * FROM suggestions").fetchall()))
        with access.running(self.store) as a:
            self.request(a, "/")
            with patch("team_memory.chat_history.ChatHistory.route", side_effect=AssertionError):
                cards = route(a.dialogue, "suggestions", {})["items"]
            self.assertEqual(len(cards), 5)
            route(a.dialogue, "dismiss", {"id":cards[0]["id"]})
            self.assertEqual(len(route(a.dialogue, "suggestions", {})["items"]), 4)
            self.assertFalse(a.memory._sources("team"))

    def test_simultaneous_share_releases_only_one_copy(self):
        with access.running(self.store) as a:
            self.request(a, "/")
            sid = route(a.dialogue, "ask", {"message":FACT})["suggestion"]
            def share(_):
                try:
                    return route(a.dialogue, "share", dict(id=sid, topic=TOPIC, confirmed=True))["status"]
                except ValueError:
                    return "duplicate"
            with ThreadPoolExecutor(2) as pool:
                self.assertCountEqual(list(pool.map(share, range(2))), ["pending", "duplicate"])
            self.assertEqual(len(a.memory._sources("team")), 1)
