"""Cross-check the real member workspace, session archive and loopback model transport."""
import base64
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from server import Workspace
from team_memory.chat import route
from team_memory.chat_files import ChatFiles
from team_memory.chat_history import ChatHistory
from team_memory.library import Library
from team_memory.model_service import Call
from tests.test_model_service import completion, loopback

QUESTION = "星航试验的目标温度是多少？"
STATEMENT = "星航试验已核实的目标温度为 55 °C。"


def draft(text, refs=None):
    return dict(claims=[dict(text=text, refs=[1] if refs is None else refs)])


def vote(supported=True):
    return dict(verdicts=[dict(i=1, supported=supported)])


def packet(body):
    data = json.loads(completion())
    data["choices"][0]["message"]["content"] = json.dumps(body)
    return json.dumps(data).encode()


class ChatEvidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Library(Path(temp.name) / "team.sqlite3")
        self.lib.seed()
        self.enterContext(patch.dict(os.environ))
        for name in list(os.environ):
            if name.startswith("ONTOVINE_MODEL_"):
                del os.environ[name]
        self.restart()

    def restart(self):
        app = Workspace(self.lib)
        self.chat = app.dialogue
        self.hub = app.memory
        self.desk = app.calculations

    def upload(self, text=STATEMENT):
        content = base64.b64encode(text.encode()).decode()
        return ChatFiles(self.chat).upload("Private.txt", content)["file"]["id"]

    def propose(self, statement=STATEMENT):
        result = route(self.chat, "ask", {"message":statement})
        route(self.chat, "share", dict(id=result["suggestion"], confirmed=True, topic=QUESTION))
        return self.hub.route("state", dict(space="team"))["pending"][0]["id"]

    def approve(self, batch):
        record = self.desk.route("run", dict(batch=batch))
        return self.desk.route("approve", dict(id=record["id"], checked=True))

    def pause(self, record, key):
        target = next(n["id"] for n in record["nodes"] if n["key"] == key)
        options = dict(target=target, reason="时间列疑点")
        plan = self.desk.route("preview", options)
        return self.desk.route("apply", dict(options, token=plan["token"], checked=True))["event"]

    def detail(self, response):
        turns = ChatHistory(self.chat).route("detail", dict(session=response["session"]))["turns"]
        return next(t for t in turns if t["turn_id"] == response["turn_id"])

    def test_offline_direct_lookup_discussion_and_missing_evidence_do_not_send(self):
        with patch.object(Call, "complete", side_effect=AssertionError("unexpected network")):
            r = self.chat.ask("入口平均速度怎样计算？", use_model=True)
            self.assertEqual((r["model_status"], r["status"]), ("skipped", "answered"))
            self.assertIn("2/3", r["answer"])
            self.assertIn("三维管流", r["answer"])
            self.assertIn("[1]", r["answer"])
            c = r["citations"][0]
            self.assertEqual((c["kind"], c["id"], c["source"], c["version"]), ("teaching", "K001", "P1", 1))
            self.assertEqual(self.chat.check_citations([dict(c, quote="伪造")]), "stale")
            self.lib.review("K001", 1, "停用")
            self.assertIsNone(self.detail(r)["assistant"])
            self.chat.key = "synthetic"
            self.assertEqual(self.chat.ask("你好", use_model=True)["status"], "discussion")
            self.assertEqual(self.chat.ask("聊聊实验设计")["status"], "discussion")
            self.assertEqual(self.chat.ask("入口平均速度怎样计算？", use_model=True)["citations"], [])
            self.assertEqual(self.chat.ask("未登记的设备温度是多少？", use_model=True)["status"], "insufficient")
            self.assertEqual(self.chat.ask("怎样核对网格收敛？")["model_status"], "off")
            self.chat.authorization_check = lambda: True
            self.assertEqual(self.chat.ask("怎样核对网格收敛？")["citations"], [])

    def test_explicit_authorization_and_identity_are_required(self):
        self.chat.key = "synthetic"
        with patch.object(Call, "complete", side_effect=AssertionError("unexpected network")):
            for kwargs in (dict(use_model=1), dict(use_model="true"), dict(attachments={}),
                           dict(attachments=["a", "a"]), dict(session=123)):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    self.chat.ask(QUESTION, **kwargs)
            for message in ("sk-" + "p" * 20, "password=must-hide", "包含 synthetic 密钥"):
                with self.assertRaises(ValueError):
                    self.chat.ask(message)
            r = self.chat.ask("你好")
            self.chat.actor = "another-person"
            with self.assertRaises(ValueError):
                self.chat.ask("继续", session=r["session"])
            self.chat.authorization_check = lambda: False
            with self.assertRaises(PermissionError):
                self.chat.ask(QUESTION)

    def test_team_pending_then_reviewed_generated_verified_and_withdrawn(self):
        url, requests = self.enterContext(loopback())
        os.environ.update(ONTOVINE_MODEL_PROVIDER="local", ONTOVINE_MODEL_URL=url, ONTOVINE_MODEL_NAME="fixture")
        self.restart()
        self.chat.configure("", enable_local=True)
        self.chat.authorization_check = lambda: True
        ident = self.propose()
        self.assertEqual(self.chat.ask(QUESTION, use_model=True)["citations"], [])
        self.assertEqual(requests, [])
        self.hub.route("decide", dict(space="team", id=ident, decision="accept", checked=True))
        prior = self.chat.ask("这条私人内容不得外发")
        self.assertIn(STATEMENT, self.chat.ask(QUESTION)["answer"])
        self.assertEqual(requests, [])
        generated = "星航试验目标温度为 55 °C。"
        with patch("tests.test_model_service.completion", side_effect=[packet(draft(generated)), packet(vote())]):
            result = self.chat.ask(QUESTION, session=prior["session"], use_model=True)
        self.assertEqual(result["answer"], generated + " [1]")
        self.assertEqual(result["model_status"], "applied")
        self.assertEqual(result["usage"]["total_tokens"], 240)
        citation = result["citations"][0]
        self.assertEqual((citation["kind"], citation["id"], citation["quote"]), ("memory", ident, STATEMENT))
        self.assertEqual(self.detail(result)["assistant"], result["answer"])
        self.assertEqual(len(requests), 2)
        raw = json.dumps(requests, ensure_ascii=False)
        for value in (ident, prior["session"], "私人内容", citation["refs"][0]["code"]):
            self.assertNotIn(value, raw)
        self.assertIn(STATEMENT, raw)
        self.assertIn(generated, raw)
        self.hub.route("withdraw", dict(space="team", source=citation["refs"][0]["code"]))
        self.assertEqual(self.chat.check_citations(result["citations"]), "stale")
        self.assertIsNone(self.detail(result)["assistant"])
        self.assertEqual(self.detail(result)["citations"], [])

    def test_calculations_require_approval_and_follow_dependencies_after_restart(self):
        q = "A 批的 St 是多少？"
        self.desk.route("run", dict(batch="A"))
        self.assertFalse(self.chat.ask(q)["citations"])
        record = self.approve("A")
        result = self.chat.ask(q)
        citation = result["citations"][0]
        self.assertEqual((citation["record"], citation["key"], citation["value"]), (record["id"], "st", .3))
        self.assertEqual(result["calculation"]["status"], "active")
        self.restart()
        second = self.chat.ask("那频率呢？", session=result["session"])
        self.assertIn("3 Hz", second["answer"])
        self.assertEqual(second["citations"][0]["key"], "frequency")
        event = self.pause(record, "time")
        self.assertEqual(self.chat.check_citations([citation]), "paused")
        self.assertEqual(self.detail(second)["status"], "paused")
        self.assertFalse(self.chat.ask(q)["citations"])
        self.assertEqual(self.chat.ask("A 批的 Re？")["citations"][0]["value"], 100)
        self.desk.route("restore", dict(event=event, checked=True))
        self.assertEqual(self.detail(second)["assistant"], second["answer"])
        self.assertFalse(self.chat.ask("B 批的 St 是多少？")["citations"])
        self.assertFalse(self.chat.ask("St 是多少？")["citations"])

    def test_dated_and_paused_memory_cannot_reenter_history_or_the_model(self):
        ident = self.propose(STATEMENT + "有效期至 2099-02-12。")
        self.hub.route("decide", dict(space="team", id=ident, decision="accept", checked=True))
        result = self.chat.ask(QUESTION)
        source = result["citations"][0]["refs"][0]["code"]
        options = dict(space="team", target=source, reason="核实记录")
        plan = self.hub.route("preview", options)
        event = self.hub.route("apply", dict(options, token=plan["token"], checked=True))
        self.assertEqual(self.detail(result)["status"], "paused")
        self.hub.route("restore", dict(space="team", event=event["event"], checked=True))
        self.assertEqual(self.detail(result)["assistant"], result["answer"])
        self.chat.key = "synthetic"

        class Later(date):
            @classmethod
            def today(cls):
                return cls(2099, 2, 13)

        with patch("team_memory.memory_maintenance.date", Later), patch.object(Call, "complete") as send:
            self.assertEqual(self.detail(result)["status"], "stale")
            self.assertFalse(self.chat.ask(QUESTION, use_model=True)["citations"])
            send.assert_not_called()

    def test_comparison_needs_separate_approval_and_exact_direction(self):
        left, right = self.approve("A"), self.approve("B")
        comparison = self.desk.route("compare", dict(left=left["id"], right=right["id"]))
        question = "A 批和 B 批的 St 相差多少？"
        self.assertFalse(self.chat.ask(question)["citations"])
        self.desk.route("approve", dict(id=comparison["id"], checked=True))
        result = self.chat.ask(question)
        self.assertEqual(result["citations"][0]["record"], comparison["id"])
        self.assertFalse(self.chat.ask("B − A 的 St 差值")["citations"])
        self.pause(right, "time")
        self.assertIsNone(self.detail(result)["assistant"])
        self.assertEqual(self.chat.ask("A 批的 St 是多少？")["status"], "answered")

    def test_no_new_numbers_units_polarity_or_unverified_claims(self):
        self.chat.key = "synthetic"
        attachment = self.upload("恒温设备仅在启动时保持 55 °C，不得停用风扇。")
        good = "恒温设备仅在启动时保持 55 °C，不得停用风扇。"
        for claim in [draft(good.replace("55", "999")), draft(good.replace("°C", "Hz")),
                      draft(good.replace("°C", "°F")),
                      draft(good.replace("不得", "允许")), draft(good.replace("仅", "")),
                      draft(good + " [2]"), draft(good, [True]), draft(good, [2]),
                      dict(selected=[0]), dict(selected=[1], approval=True)]:
            with self.subTest(draft=claim), patch.object(Call, "complete", return_value=(claim, "fixture", {})) as call:
                r = self.chat.ask("恒温设备温度是多少？", attachments=[attachment], use_model=True)
                self.assertEqual(call.call_count, 1)
                self.assertEqual(r["model_status"], "fallback")
                self.assertEqual(r["answer"], good + " [1]")
                # Turn IDs, digests and timestamps can contain any sequence of digits.
                saved = self.detail(r)
                self.assertEqual(saved["assistant"], good + " [1]")
                self.assertEqual(saved["model_status"], "fallback")
                self.assertNotIn("999", saved["note"])
                citation, = saved["citations"]
                self.assertEqual((citation["number"], citation["statement"], citation["quote"]), (1, good, good))
        for response in (vote(False), vote(1), {"verdicts":[]}, {"approved":True}):
            with self.subTest(review=response), patch.object(Call, "complete", side_effect=[
                    (draft(good), "fixture", {}), (response, "fixture", {})]) as call:
                r = self.chat.ask("恒温设备温度是多少？", attachments=[attachment], use_model=True)
                self.assertEqual((call.call_count, r["model_status"]), (2, "fallback"))

    def test_model_cannot_grant_or_select_unavailable_calculation(self):
        self.approve("A")
        self.chat.key = "synthetic"
        for value in ("A 批的升力频率为 999 Hz。", "A 批的升力频率为 3 kHz。", "B 批的升力频率为 3 Hz。"):
            with self.subTest(value=value), patch.object(Call, "complete", return_value=(draft(value), "fixture", {})):
                result = self.chat.ask("A 批的频率是多少？", use_model=True)
                self.assertEqual(result["model_status"], "fallback")
                self.assertIn("3 Hz", result["answer"])
                self.assertNotIn(value, result["answer"])
        with patch.object(Call, "complete", side_effect=[
                (draft("A 批的升力频率为 3 Hz。"), "fixture", {}), (vote(), "fixture", {})]):
            result = self.chat.ask("A 批的频率是多少？", use_model=True)
            self.assertEqual(result["model_status"], "applied")
            self.assertIn("A 批的升力频率为 3 Hz", result["answer"])
            self.assertEqual(result["calculation"]["status"], "active")

    def test_paused_measurement_in_document_is_not_sent_as_a_new_source(self):
        record = self.approve("A")
        self.pause(record, "time")
        attachment = self.upload("A 批的升力频率为 3 Hz。")
        self.chat.key = "synthetic"
        with patch.object(Call, "complete") as send:
            result = self.chat.ask("A 批的升力频率是多少？", attachments=[attachment], use_model=True)
            self.assertFalse(result["citations"])
            self.assertIn("暂停", result["answer"])
            self.assertNotIn("3 Hz", result["answer"])
            send.assert_not_called()

    def test_attachment_subset_visible_only_in_its_own_turn(self):
        self.chat.key = "synthetic"
        ident = self.upload()
        self.upload("星航试验的未选附件绝不外发。")
        with patch.object(Call, "complete", return_value=({"selected":[1]}, "fixture", {})) as call:
            result = self.chat.ask(QUESTION, attachments=[ident], use_model=True)
            self.assertEqual(result["citations"][0]["kind"], "attachment")
            request = json.dumps(call.call_args.args[1], ensure_ascii=False)
            for hidden in (ident, "Private.txt", "未选附件", result["citations"][0]["ref"]):
                self.assertNotIn(hidden, request)
            followup = self.chat.ask("那它呢？", session=result["session"], use_model=True)
            self.assertIn("重新选择", followup["answer"])
            self.assertEqual(call.call_count, 1)
        forged = deepcopy(result["citations"])
        forged[0]["location"] = "不存在"
        self.assertEqual(self.chat.check_citations(forged), "stale")
        ChatFiles(self.chat).remove(ident)
        self.assertIsNone(self.detail(result)["assistant"])

    def test_revoke_inside_model_call_stops_answer_and_review(self):
        rec = self.approve("A")
        for what in ("file", "connection", "role", "measurement"):
            self.chat.authorization_check = lambda: True
            self.chat.key = "synthetic"
            ident = self.upload()

            def revoke(*args, **kwargs):
                if what == "file":
                    ChatFiles(self.chat).remove(ident)
                elif what == "connection":
                    self.chat.configure("")
                elif what == "role":
                    self.chat.authorization_check = lambda: False
                else:
                    self.pause(rec, "time")
                return draft(STATEMENT), "fixture", {}

            with self.subTest(case=what), patch.object(Call, "complete", side_effect=revoke) as call:
                with self.assertRaises(PermissionError):
                    if what == "measurement":
                        self.chat.ask("A 批的频率是多少？", use_model=True)
                    else:
                        self.chat.ask(QUESTION, attachments=[ident], use_model=True)
                self.assertEqual(call.call_count, 1)
        self.assertFalse(ChatHistory(self.chat).route("list", {})["items"])
