"""Python 标准库客户端连接临时项目。无需在线服务或真实凭据。"""
from base64 import b64encode
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from server import Library, Server, project_server
from team_memory import memory_hub
from team_memory.evidence import Originals
from team_memory.library import BASE
from team_memory.projects import ProjectStore

SDK = BASE / "sdk" / "python"
with patch.object(sys, "path", [str(SDK), *sys.path]):
    from ontovine import Client, OntoVineError


@contextmanager
def serving(server):
    thread = Thread(target=server.serve_forever, args=(.03,), daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=5)


@contextmanager
def workspace(role="member"):
    with TemporaryDirectory() as folder:
        store = ProjectStore(folder)
        password = secrets.token_urlsafe(20) + "山:川"
        store.create("lab")
        store.add_user("reader", password)
        store.grant("lab", "reader", role)
        with project_server(store, "lab", "reader", port=0) as server, serving(server):
            args = dict(port=server.server_port, project="lab", user="reader", password=password)
            yield store, server, args


def seed(server):
    """通过受信本机宿主准备原件与两份已核记录。SDK 无写入工具。"""
    demo = Originals(BASE / "examples")
    codes = {}
    for field, code in (("reference_code", "P1"), ("card_code", "A"), ("series_code", "A-CL")):
        path = demo.root / demo.record(code)["path"]
        item = server.originals.store(path.name, b64encode(path.read_bytes()).decode("ascii"))
        codes[field] = item["source"]["code"]
    route = server.calculations.route
    draft = route("run", {"batch": "A", **codes})
    record = route("approve", dict(id=draft["id"], checked=True))
    citation = route("cite", dict(id=draft["id"], key="st", question="St 是多少？", checked=True))
    return codes, record, citation


class SDK(unittest.TestCase):
    def test_credential_errors_mismatch_and_revocation_fail_closed(self):
        with workspace() as (store, server, args):
            for change in (dict(password="incorrect"), dict(project="other"), dict(user="other")):
                with self.assertRaises(OntoVineError) as error:
                    Client(**(args | change))
                self.assertNotIn(args["password"], str(error.exception))
                self.assertNotIn(server.token, str(error.exception))
            client = Client(**args)
            self.assertEqual(client.calculations()["records"], [])
            store.revoke("lab", "reader")
            with self.assertRaises(OntoVineError):
                client.calculations()
            store.grant("lab", "reader", "member")
            with self.assertRaises(OntoVineError):
                client.ask("查看原回答")

    def test_demo_and_untrusted_endpoint_rejected(self):
        with TemporaryDirectory() as temp:
            lib = Library(Path(temp) / "library.sqlite3")
            with Server(lib, 0) as demo, serving(demo):
                args = dict(port=demo.server_port, user="local", project="lab", password=secrets.token_hex(20))
                with self.assertRaises(OntoVineError):
                    Client(**args)
                for port in [0, 65536, True, "8080", "https://invalid.example"]:
                    with self.assertRaises(ValueError):
                        Client(**(args | dict(port=port)))
                with self.assertRaises(TypeError):
                    Client(**args, host="invalid.example")

    def test_only_approved_results_and_citations_reach_client(self):
        with workspace() as (_, server, args):
            client = Client(**args)
            codes, record, citation = seed(server)
            self.assertEqual(client.calculations(limit=1)["records"][0]["answer"], citation["answer"])
            self.assertTrue(client.calculations(limit=1)["truncated"])
            self.assertEqual(client.calculation(record["id"])["values"]["st"], .3)
            events = server.calculations.route
            pause = dict(target=next(n["id"] for n in record["nodes"] if n["key"] == "time"), reason="复核")
            token = events("preview", pause)["token"]
            event = events("apply", dict(pause, checked=True, token=token))
            for value in (record, citation):
                with self.assertRaises(OntoVineError):
                    client.calculation(value["id"])
            self.assertFalse(client.calculations()["records"])
            events("restore", dict(event=event["event"], checked=True))
            self.assertEqual(client.calculation(citation["id"])["answer"], citation["answer"])
            src = server.originals.record(codes["series_code"])
            (server.originals.root / src["path"]).unlink()
            self.assertFalse(client.calculations()["records"])
            with self.assertRaises(OntoVineError):
                client.calculation(citation["id"])

    def test_line_ranges_and_no_pending_results(self):
        with workspace() as (_, server, args):
            env = {"ONTOVINE_" + k.upper(): str(v) for k, v in args.items()}
            with patch.dict(os.environ, env):
                client = Client.from_env()
            codes, _, _ = seed(server)
            code = codes["card_code"]
            lines = server.originals.current(code)["lines"]
            result = client.excerpt(code, version=1, first=3, last=4)
            self.assertEqual(result["lines"], lines[2:4])
            self.assertNotIn("path", result)
            for args2 in [(code, 2, 1, 3), (code, 1, 1, 9), (code, 1, True, 4), (code, 1, 4, 3),
                          (code, 1, 1, 101), ("../file", 1, 1, 1)]:
                with self.assertRaises((ValueError, OntoVineError)):
                    client.excerpt(*args2)
            new = ("\n".join(lines) + "\n来源补记").encode("utf-8")
            codes["card_code"] = server.originals.store("修订.txt", b64encode(new).decode())["source"]["code"]
            draft = server.calculations.route("run", dict(batch="A", **codes))
            self.assertNotIn(draft["id"], str(client.calculations()))
            with self.assertRaises(OntoVineError):
                client.calculation(draft["id"])

    def test_ask_only_current_reviewed_team_rows_without_model_or_tracking(self):
        with workspace() as (_, server, args):
            client = Client(**args)
            h = server.memory
            case = memory_hub.examples()[1]
            docs = memory_hub.documents(case)
            bank = h._store("team")
            bank.save_draft(memory_hub.replay(case), docs)
            question = "轴对称圆管的理想抛物线入口，截面均速为中心峰值的多少？"
            with patch.object(h, "_sources", return_value=docs), patch.object(h, "_send") as send, \
                    patch.object(h, "_feedback") as tracking:
                self.assertEqual(client.ask(question)["status"], "no_evidence")
                for row in bank.pending(docs):
                    bank.decide(row["id"], "accept", docs, checked=True)
                result = client.ask(question)
                self.assertEqual(result["status"], "answered")
                self.assertIn("1/2", result["answer"])
                self.assertTrue(result["citations"])
                self.assertNotIn("matches", result)
                send.assert_not_called()
                tracking.assert_not_called()
            self.assertEqual(client.ask(question)["status"], "no_evidence")

    def test_roles_do_not_gain_project_capabilities(self):
        for role in ("newcomer", "visitor"):
            with self.subTest(role=role), workspace(role) as (_, server, args):
                client = Client(**args)
                with self.assertRaises(OntoVineError):
                    client.calculations()
                if role == "visitor":
                    with self.assertRaises(OntoVineError):
                        client.ask("项目资料")
                else:
                    self.assertEqual(client.ask("项目资料")["status"], "no_evidence")
