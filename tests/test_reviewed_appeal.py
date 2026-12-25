"""Exercise original-citation review through the local workbench."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest

from team_memory.memory_cycle import Cycle
from team_memory.memory_hub import MemoryHub
from tests.test_graph_recall import Trials


class AppealFlow(unittest.TestCase):
    def setUp(self):
        t = Trials()
        t.relation("R1", "排入", "H", "H")
        for k, a, b in (("a", "Pump Alpha", "Loop Grey"), ("b", "Loop Grey", "Tank Gold")):
            t.add(k, "Pipework", f"{a} drains into {b}.", kind="说法", 主语=t.label("H"),
                  关系="排入", 宾语=t.label("H"), 限定=f"主语实例：{a}；宾语实例：{b}", 极性="肯定")
        self.rows, self.graph = t.project()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.calls = []
        self.hub = MemoryHub(Path(tmp.name)/"hub.sqlite3", "member", model_port=self.respond)
        self.args = dict(select=True, interpret=True, limit=6, mode="hybrid",
                         question="Which tank does Pump Alpha drain into?")
        self.fail = ""
        self.gap = dict(gap="missing_link", at=1, missing="需要核查管路是否连续")

    def respond(self, system, data):
        self.calls.append(data)
        if "candidates" in data:
            selected = [x["n"] for x in data["candidates"] if "drains" in x["claim"]]
            return json.dumps(dict(status="answered", selected=selected))
        if "evidence" in data:
            return json.dumps(dict(sentences=[dict(text="Tank Gold", refs=[1,2])]))
        if "draft" in data:
            return json.dumps(dict(verdicts=[dict(i=1, supported=False, **self.gap)]))
        if "followup" in data:
            return json.dumps(dict(query="", keep=[]))
        ok = data["stage"] != self.fail
        steps = [dict(i=s["i"], refs=s["refs"], supported=True) for s in data["chain"]]
        issue = None if ok else dict(step=0, gap="missing_link", detail="缺少直接连接")
        return json.dumps(dict(steps=steps, supported=ok, issue=issue))

    respond.name = "local_fixture"

    def ask(self, guard=None, **kw):
        with patch("team_memory.memory_recall._vectors", return_value={}):
            return self.hub._ask("team", dict(self.args, **kw), self.rows, graph=self.graph, guard=guard)

    def test_two_votes_retain_only_original_text_and_history(self):
        r = self.ask()
        self.assertEqual(r["appeal"]["state"], "accepted")
        self.assertEqual(r["interpretation"]["text"], "Tank Gold[1][2]")
        self.assertNotIn("followup", r)
        self.assertEqual([d["stage"] for d in self.calls[3:]], ["appeal","challenge"])
        replay, = Cycle(self.hub.path,"team")._answers(self.rows,full=True,shown_only=True)
        self.assertEqual(replay["threads"][0]["events"][0]["name"], "memory.interpret")

    def test_disagreement_only_searches_and_preserves_rejection(self):
        self.fail = "challenge"
        r = self.ask()
        self.assertEqual(r["interpretation"]["state"], "unverified")
        self.assertNotIn("text", r["interpretation"])
        self.assertIn("缺少直接连接", self.calls[-1]["gap"])
        self.assertEqual(r["followup"]["state"], "stopped")
        self.assertFalse(Cycle(self.hub.path,"team")._answers(self.rows,full=True,shown_only=True))

    def test_first_refusal_or_disable_bounds_calls(self):
        self.fail = "appeal"
        self.assertEqual(self.ask()["appeal"]["state"], "rejected")
        self.assertEqual(len(self.calls), 5)
        self.calls.clear()
        self.assertNotIn("appeal", self.ask(followup=False))
        self.assertEqual(len(self.calls), 3)

    def test_malformed_or_temporal_objection_never_goes_to_vote(self):
        self.gap["at"] = 9
        self.assertNotIn("appeal", self.ask())
        self.assertEqual(len(self.calls), 3)
        self.gap.update(at=1, gap="scope")
        self.assertNotIn("appeal", self.ask())

    def test_revocation_between_votes(self):
        def guard():
            if len(self.calls) == 4:
                raise PermissionError()
        with self.assertRaises(PermissionError):
            self.ask(guard)
        self.assertEqual(len(self.calls), 4)
