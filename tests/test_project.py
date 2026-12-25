"""Repository-level checks using disposable data and the actual HTTP entry point."""
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import tempfile
from threading import Thread
import unittest

from server import Server, Library, Originals


class WorkbenchTest(unittest.TestCase):
    def test_fluid_demo_isolated_from_team(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Library(Path(tmp) / "new.sqlite3")
            library.seed()
            with Server(library, 0, Originals()) as server:
                worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                worker.start()
                try:
                    self.exercise(server)
                finally:
                    server.shutdown()
                    worker.join(timeout=5)

    def exercise(self, server):
        def request(method, path, data=None, token=""):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=30)
            headers = {"Origin": server.url, "Content-Type": "application/json", "X-Local-Key": token}
            try:
                body = json.dumps(data).encode() if data is not None else None
                connection.request(method, path, body, headers)
                response = connection.getresponse()
                return response.status, response.read().decode("utf-8")
            finally:
                connection.close()

        status, html = request("GET", "/memory")
        self.assertEqual(status, 200)
        key = re.search(r'name="local-key" content="([0-9a-f]+)"', html).group(1)
        self.assertEqual(request("POST", "/api/memory/state", {"space": "demo"})[0], 403)

        def call(action, space="demo", **params):
            status, body = request("POST", "/api/memory/" + action, dict(space=space, **params), key)
            self.assertEqual(status, 200, body[:200])
            return json.loads(body)

        self.assertEqual(len(call("state")["cases"]), 3)
        self.assertEqual(call("form", case="2")["proposed"], 2)
        state = call("state")
        self.assertFalse(state["visible"])
        self.assertEqual(len(state["pending"]), 2)
        for draft in state["pending"]:
            self.assertTrue(draft["can_accept"])
            self.assertEqual(call("decide", id=draft["id"], decision="accept", checked=True)["status"], "accepted")
        vague = call("ask", question="给定理想抛物线剖面，中心峰值怎样换算为截面均速？", mode="lexical")
        self.assertEqual(vague["status"], "clarify")
        answer = call("ask", question="轴对称圆管的理想抛物线入口，截面均速为中心峰值的多少？", mode="lexical")
        self.assertEqual(answer["status"], "answered")
        self.assertIn("1/2", answer["answer"].splitlines()[0])
        self.assertGreaterEqual(len(answer["citations"]), 2)
        for key_name in ("visible", "pending"):
            self.assertFalse(call("state", space="team")[key_name])
