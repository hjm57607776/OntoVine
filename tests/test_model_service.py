"""Model configuration, metering and consent. No external service or API key."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from team_memory.dialogue import Dialogue
from team_memory.memory_hub import MemoryHub
from team_memory.model_service import ModelConfig


def completion(*, model="fixture", usage=True, answer="演练回复"):
    packet = dict(model=model, choices=[dict(finish_reason="stop", message=dict(
        content=json.dumps(dict(answer=answer, kind="none"), ensure_ascii=False)))])
    if usage:
        packet["usage"] = dict(prompt_tokens=100, completion_tokens=20, total_tokens=120)
    return json.dumps(packet).encode()


@contextmanager
def loopback(*, redirect=False):
    calls = []

    class Local(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            calls.append((self.path, self.headers.get("Authorization"),
                          json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            if redirect:
                self.send_response(302)
                self.send_header("Location", "/redirected")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(completion())

        def do_GET(self):
            calls.append(("redirected", None, {}))
            self.send_error(404)

    with ThreadingHTTPServer(("127.0.0.1", 0), Local) as server:
        worker = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions", calls
        finally:
            server.shutdown()
            worker.join(timeout=3)


class ModelServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "lib.db"
        self.enterContext(patch.dict(os.environ))
        for name in list(os.environ):
            if name.startswith("ONTOVINE_"):
                del os.environ[name]

    def setup_model(self, provider, url, **kw):
        os.environ.update(ONTOVINE_MODEL_PROVIDER=provider, ONTOVINE_MODEL_URL=url,
                          ONTOVINE_MODEL_NAME="fixture")
        auth = kw.get("authorization_check", lambda: None)
        dialogue = Dialogue(Mock(path=self.path), Mock(), authorization_check=auth)
        return dialogue, MemoryHub(self.path, "member", dialogue, authorization_check=auth)

    def test_local_requires_explicit_activation_ignores_proxies_and_has_no_key(self):
        os.environ.update(HTTP_PROXY="http://127.0.0.1:1", NO_PROXY="",
                          ONTOVINE_INPUT_PRICE_PER_MILLION="2", ONTOVINE_OUTPUT_PRICE_PER_MILLION="6")
        with loopback() as (url, calls):
            dialogue, hub = self.setup_model("local", url)
            self.assertFalse(hub.model_status()["connected"])
            with self.assertRaises(ValueError):
                dialogue.turn("尚未批准")
            with self.assertRaises(ValueError):
                dialogue.configure("private-token", enable_local=True)
            with self.assertRaises(TypeError):
                dialogue.configure("", url=url)
            self.assertEqual(calls, [])
            self.assertTrue(dialogue.configure("", enable_local=True)["ready"])
            self.assertTrue(hub.model_status()["connected"])
            self.assertEqual(dialogue.turn("试验内容")["answer"], "演练回复")
            record = Mock()
            hub._send(record, "系统说明", {"question": "轨迹"}, stage="select")
            record.usage.assert_called_once_with(dict(prompt_tokens=100, completion_tokens=20,
                                                      total_tokens=120))
            self.assertEqual(len(calls), 2)
            for path, key, body in calls:
                self.assertEqual((path, key, body["model"]), ("/v1/chat/completions", None, "fixture"))
                self.assertNotIn("thinking", body)
            self.assertFalse(json.loads(calls[0][2]["messages"][1]["content"])["材料"])
            status = hub.route("model_status", {"space": "team"})
            summary = status["metrics"]["total"]
            self.assertEqual((summary["calls"], summary["attempts"], summary["total_tokens"]), (2, 2, 240))
            self.assertAlmostEqual(summary["estimated_cost"], 0.00064)
            self.assertEqual(set(status["metrics"]["stages"]), {"select", "dialogue"})
            self.assertGreater(summary["elapsed_ms"], 0)
            self.assertFalse(dialogue.configure("")["ready"])
            with self.assertRaises(PermissionError):
                hub._send(record, "不得发送", {})
            self.assertEqual(len(calls), 2)
            self.assertNotIn("试验内容", json.dumps(status, ensure_ascii=False))

    def test_compatible_https_usage_optional_retry_and_project_isolation(self):
        dialogue, hub = self.setup_model("compatible", "https://fixture.invalid/v1/chat/completions")
        with self.assertRaises(ValueError):
            dialogue.configure("", enable_local=True)
        dialogue.configure("opaque-fake-key")
        with patch("urllib.request.build_opener") as opener:
            request = opener.return_value.open
            request.return_value.__enter__.return_value.read.side_effect = [
                b"not-json", completion(usage=False)]
            self.assertEqual(dialogue.turn("离线测试")["usage"], {})
            outgoing = request.call_args.args[0]
            self.assertEqual(outgoing.full_url, os.environ["ONTOVINE_MODEL_URL"])
            self.assertEqual(outgoing.get_header("Authorization"), "Bearer opaque-fake-key")
            self.assertNotIn("thinking", json.loads(outgoing.data))
        metrics = hub.model_status()["metrics"]
        totals = metrics["total"]
        self.assertEqual((totals["calls"], totals["attempts"], totals["retries"], totals["failures"]),
                         (1, 2, 1, 0))
        self.assertEqual(metrics["errors"], {"invalid_response": 1})
        self.assertIsNone(totals["estimated_cost"])
        self.assertNotIn("opaque-fake-key", repr(metrics))
        self.assertNotIn("opaque-fake-key", repr(dialogue.connection))
        other = MemoryHub(self.path.with_name("other.db"), "member")
        self.assertEqual(other.model_status()["metrics"]["total"]["calls"], 0)
        self.assertEqual(MemoryHub(self.path, "member").model_status()["metrics"], metrics)
        with self.assertRaises(PermissionError):
            MemoryHub(self.path, "newcomer").route("model_status", {"space": "team"})

    def test_remote_errors_have_no_reply_or_key_and_never_retry_uncertain_sends(self):
        dialogue, hub = self.setup_model("compatible", "https://fixture.invalid/v1/chat/completions")
        dialogue.configure("opaque-key")
        with patch("urllib.request.build_opener") as opener:
            request = opener.return_value.open
            request.side_effect = [TimeoutError("sensitive"), HTTPError("url", 429, "sensitive", {}, None)]
            for _ in range(2):
                with self.assertRaises(ValueError) as ex:
                    dialogue.turn("核对")
                self.assertNotIn("sensitive", str(ex.exception))
            request.side_effect = None
            request.return_value.__enter__.return_value.read.return_value = completion(model="other")
            with self.assertRaises(ValueError):
                dialogue.turn("核对")
            self.assertEqual(request.call_count, 3)
        metrics = hub.model_status()["metrics"]
        self.assertEqual(metrics["errors"], dict(timeout=1, rate_limit=1, model_mismatch=1))
        self.assertEqual(metrics["total"]["failures"], 3)
        self.assertNotIn("sensitive", repr(metrics))

    def test_redirect_does_not_forward_the_request(self):
        with loopback(redirect=True) as (url, calls):
            dialogue, hub = self.setup_model("local", url)
            dialogue.configure("", enable_local=True)
            with self.assertRaises(ValueError):
                dialogue.turn("演练")
            self.assertEqual(len(calls), 1)
            self.assertEqual(hub.model_status()["metrics"]["errors"], {"http_3xx": 1})

    def test_invalid_config_never_falls_back_to_a_remote_destination(self):
        self.assertEqual(ModelConfig.from_env().provider, "deepseek")
        for provider, url in [
            ("local", "http://fixture.invalid/v1/chat/completions"),
            ("local", "http://user:password@127.0.0.1/chat/completions"),
            ("compatible", "http://fixture.invalid/v1/chat/completions"),
            ("compatible", "https://fixture.invalid/v1/chat/completions?key=secret"),
            ("compatible", ""), ("typo", ""), ("deepseek", "https://fixture.invalid/chat/completions"),
        ]:
            with self.subTest(provider=provider, url=url), self.assertRaises(ValueError):
                self.setup_model(provider, url)

    def test_revoked_project_cannot_send_or_store_dialogue(self):
        enabled = True
        dialogue, hub = self.setup_model("compatible", "https://fixture.invalid/v1/chat/completions",
                                         authorization_check=lambda: enabled)
        dialogue.configure("private-test-key")
        def revoke(*_):
            nonlocal enabled
            enabled = False
            return completion()
        with patch("urllib.request.build_opener") as opener:
            request = opener.return_value.open
            request.return_value.__enter__.return_value.read.side_effect = revoke
            with self.assertRaises(PermissionError):
                dialogue.turn("已撤权")
            with self.assertRaises(PermissionError):
                hub.model_status()
            with self.assertRaises(PermissionError):
                dialogue.turn("不可重发")
            self.assertFalse(dialogue.sessions)
            self.assertEqual(request.call_count, 1)
