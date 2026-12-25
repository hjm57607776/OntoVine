import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from team_memory.memory_hub import MemoryHub
from team_memory.memory_observations import Journal
from team_memory.memory_recall import retrieve
from team_memory.memory_store import MemoryStore


def row(key, claim, quote):
    return dict(id=key, version=1, question="标准工况", claim=claim, limits=[], explanations=[],
                refs=[{"材料编号":"doc-"+key, "版本":1, "位置":"1", "摘句":quote}])


class ObservationReadTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hub = MemoryHub(Path(folder.name)/"team.db", "member", allow_guidance=True)
        self.live = [row("a", "旧版判断", "原文阈值为 2")]
        visible = patch.object(MemoryStore, "visible", side_effect=lambda docs:self.live.copy())
        visible.start()
        self.addCleanup(visible.stop)
        self.journal = Journal(self.hub.path.with_suffix(".team-observations.sqlite3"))
        self.journal.reserve(self.live, initialize=True)

    def ask(self, question, **kwargs):
        args = dict(space="team", question=question, organized=True, mode="exact")
        return self.hub.route("ask", {**args, **kwargs})

    def propose(self, effect):
        def adapter(request):
            if "reply" not in request:
                return dict(system="rules", message="input")
            return dict(actions=dict(creates=[]), effects=dict(O1=effect), kind="lasting")
        return self.journal.next(lambda:self.live, lambda *args:"{}", adapter=adapter,
                                 choose=lambda fresh,prior:prior)["seq"]

    def accept(self, seq):
        self.journal.decide(lambda:self.live, seq, decision="accept", checked=True, authority=True)

    def test_only_current_main_and_its_used_sources(self):
        self.live.append(row("b", "新版判断", "原文阈值为 3"))
        self.accept(self.propose("changes"))
        self.live.append(row("c", "另一出处", "另据记录为 3"))
        self.accept(self.propose("repeats"))
        result = self.ask("b")
        self.assertTrue(result["fresh"])
        self.assertEqual(result["used_ids"], ["b"])
        self.assertNotIn("旧版判断", str(result))
        self.assertEqual(result["additional_sources"],
                         [dict(main_id="b", id="c", version=1, refs=self.live[2]["refs"])])
        for key in ("a", "c"):
            self.assertFalse(self.ask(key)["matches"])
            self.assertFalse(self.ask(key)["additional_sources"])
            self.assertEqual(self.ask(key, organized=False)["used_ids"], [key])
        with patch.object(MemoryStore, "history", return_value=[self.live[0]]):
            history = self.hub.route("history", dict(space="team", id="a"))
            self.assertEqual(history["versions"], [self.live[0]])

    def test_waiting_only_matching_quotes_no_model_or_advice(self):
        self.live.append(row("b", "不得输出的归纳", "原文阈值为 2"))
        self.live[1]["refs"].append({"材料编号":"doc-b","版本":1,"位置":"2","摘句":"无关内容"})
        with patch.object(self.hub, "_ask", side_effect=AssertionError):
            result = self.ask("原文阈值", select=True, reason=True, interpret=True, task="calculation")
        self.assertEqual(result["status"], "pending_review")
        self.assertFalse(result["fresh"])
        self.assertIn("待复核", result["answer"])
        self.assertEqual([r["quote"] for r in result["raw"]], ["原文阈值为 2"])
        self.assertEqual([s["id"] for s in result["raw"][0]["sources"]], ["a","b"])
        self.assertFalse(result["used_ids"] or result["citations"])
        for text in ("旧版判断", "不得输出的归纳", "无关内容"):
            self.assertNotIn(text, str(result))
        for op in ("advise", "execute"):
            self.assertFalse(result["permissions"][op]["allowed"])
        self.assertFalse(self.ask("不得输出的归纳")["raw"])
        self.live.pop(0)
        self.assertNotIn("doc-a", str(self.ask("原文阈值")))

    def test_review_during_search_even_if_still_pending(self):
        self.live.append(row("b", "乙", "第二份"))
        seq = self.propose("repeats")
        self.live.append(row("c", "丙", "第三份"))
        def review(*args, **kwargs):
            self.accept(seq)
            return retrieve(*args, **kwargs)
        with patch("team_memory.memory_hub.retrieve", side_effect=review), self.assertRaises(PermissionError):
            self.ask("原文阈值")
        self.assertFalse(self.journal.view(self.live)["fresh"])

    def test_revoke_during_search(self):
        def revoke(*args, **kwargs):
            self.live.clear()
            return retrieve(*args, **kwargs)
        with patch("team_memory.memory_hub.retrieve", side_effect=revoke), patch.object(self.hub, "_connected", return_value=True), \
                patch.object(self.hub, "_send") as send, self.assertRaises(PermissionError):
            self.ask("a", select=True)
        send.assert_not_called()

    def test_demo_cannot_read_team_projection(self):
        with self.assertRaises(PermissionError):
            self.ask("a", space="demo")
