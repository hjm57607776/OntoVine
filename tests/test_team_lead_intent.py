"""通过团队入口核对主控请求及否决处理。只用临时库和本地回调。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from team_memory.memory_hub import MemoryHub


class TeamLeadIntent(unittest.TestCase):
    def test_form_requests_draft_but_respects_check_only_plan(self):
        calls = []

        def model(system, payload):
            calls.append((system, payload))
            if "材料编号" in payload:
                return {"批次": [payload["材料编号"]], "整理": False}
            msg = payload["本轮消息"][0]
            return {"候选": [{"完整陈述": msg["原话"], "原话依据": [
                {"消息号": msg["消息号"], "摘句": msg["原话"]}]}], "待澄清": []}

        model.name = "offline"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            form = dict(space="team", send=True, question="何时交接？", message="每周一交接。")
            hub = MemoryHub(path, "member", model_port=model)
            with self.assertRaises(PermissionError):
                MemoryHub(path, "newcomer", model_port=model).route("form", form)
            with self.assertRaises(ValueError):
                hub.route("form", dict(form, send=False))
            self.assertFalse(calls)
            with self.assertRaisesRegex(ValueError, "未安排整理"):
                hub.route("form", form)

            (system, lead), extract, review = calls
            self.assertIn("已请求核查材料并整理", system)
            self.assertTrue(lead["允许整理"])
            self.assertEqual(lead["问题"], form["question"])
            self.assertNotIn(form["message"], str(lead))
            for prompt, payload in (extract, review):
                self.assertNotIn("已请求核查材料并整理", prompt)
                self.assertEqual(payload["本次问题"], form["question"])
            state = hub.route("state", {"space": "team"})
            for field in ("pending", "visible", "sources"):
                self.assertEqual(state[field], [])
