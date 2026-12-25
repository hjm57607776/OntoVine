"""合成的只读复盘。实际运行留档 Lead 与本机整理员，不调用网络服务。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from team_memory.memory_store import MemoryStore
from team_memory.session_dream_v2 import run_dream
from tests.test_memory_store import sources, workflow


def _row(n, text, stamp="2024/03/01"):
    ref = dict(材料编号=f"R{n}", 版本=1, 位置=stamp + " user", 摘句=text)
    return dict(id=f"atom{n}", version=1, question="A trip", claim=text, refs=[ref],
                limits=[], explanations=[])


def _reply(text, *ids):
    return dict(answer=text, status="answered", sources=list(ids), ignored="untrusted-extra")


class SessionDream(unittest.TestCase):
    def test_real_store_and_approved_only(self):
        docs = sources()
        with TemporaryDirectory() as temp:
            store = MemoryStore(Path(temp) / "approved.sqlite3")
            store.save_draft(workflow(docs), docs)
            item, = store.pending(docs)
            self.assertTrue(run_dream(store.visible(docs), "Anything?", {})["skipped"])
            store.decide(item["id"], "accept", docs, checked=True)
            rows = store.visible(docs)
            frozen = deepcopy(rows)
            result = run_dream(rows, "Can I export?", _reply("Only local records.", 1))
            self.assertTrue(result["reconstructed"])
            self.assertTrue(result["answer_checked"])
            self.assertEqual(result["workflow"]["inputs_processed"], 2)
            self.assertTrue(result["workflow"]["organized"])
            self.assertTrue(result["index"])
            self.assertFalse(result["changed"])
            self.assertEqual(len(result["checks"][-1]["refs"]), 2)
            self.assertEqual(rows, frozen)
            self.assertEqual(store.visible(docs), frozen)

    def test_duplicate_text_distinct_cited_positions(self):
        rows = [_row(i, "I visited the garden.") for i in range(1, 4)]
        result = run_dream(rows, "Where did I go?", _reply("You visited the garden.", 3, 1))
        self.assertEqual(result["workflow"]["inputs_processed"], 4)
        self.assertEqual([r["id"] for r in result["answer_bindings"]], ["atom3", "atom1"])
        self.assertEqual([r["材料编号"] for r in result["checks"][-1]["refs"]], ["R3", "R1"])
        self.assertNotIn("untrusted-extra", str(result))

    def test_independent_checks_for_order_sum_and_days(self):
        for text, marker in [
            ("The tour on March 6, 2024 was before the show on March 2, 2024.", "日历"),
            ("The total is 9 (3 + 4).", "相加"),
            ("4 days (2024-02-28 to 2024-03-01).", "相差"),
        ]:
            with self.subTest(text=text):
                out = run_dream([_row(1, "I took the tour.")], "What did I do?", _reply(text, 1))
                self.assertIn(marker, out["answer_review"][0])
                self.assertEqual(out["checks"][-1]["status"], "review")
                self.assertEqual(out["checks"][-1]["observed"], text)
                self.assertEqual(out["answer_suggestions"][0]["origin"], "local")
                self.assertFalse(out["changed"])

    def test_dates_use_the_cited_session_not_last_session(self):
        rows = [_row(1, "Yesterday I visited Paris."), _row(2, "Yesterday I visited London.", "2024/03/04")]
        q = "When did I visit Paris?"
        result = run_dream(rows, q, _reply("March 3, 2024.", 1))
        self.assertIn("2024-02-29", result["answer_review"][0])
        rows[0]["date"] = "2024/03/01 (Fri) 18:00"
        rows[0]["refs"][0]["位置"] = "first turn"
        self.assertFalse(run_dream(rows, q, _reply("February 29, 2024.", 1))["answer_review"])
        self.assertFalse(run_dream(rows, q, _reply("March 3, 2024.", 1, 2))["answer_review"])

    def test_parallel_scopes_and_plans(self):
        q = "Did I attend the fair?"
        pending = [_row(1, "I plan to attend the fair.")]
        done = [_row(1, "I attended the fair.")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(lambda r: run_dream(r, q, _reply("Yes, you attended the fair.", 1)),
                                     [pending, done])
        self.assertIn("计划", first["answer_review"][0])
        self.assertFalse(second["answer_review"])
        self.assertNotIn("I plan", str(second))
        self.assertFalse(run_dream(pending, q, _reply("You were planning to attend.", 1))["answer_review"])
        self.assertFalse(run_dream(pending + [_row(2, "I attended the fair.")], q,
                                   _reply("You attended the fair.", 1, 2))["answer_review"])

    def test_rejections_and_absent_evidence(self):
        with patch("team_memory.dream_workflow.execute") as execute:
            self.assertTrue(run_dream([], "Where?", _reply("Here.", 1))["skipped"])
            for ids in ([True], [2], [0], [1, 1]):
                with self.assertRaises(PermissionError):
                    run_dream([_row(1, "Town")], "Where?", _reply("Here.", *ids))
            with self.assertRaises(PermissionError):
                run_dream([dict(_row(1, "Town"), 可读=False)], "Where?", _reply("Here.", 1))
            execute.assert_not_called()
        result = run_dream([_row(1, "Town")], "Where?", dict(status="no_evidence", sources=[]))
        self.assertFalse(result["answer_checked"])
        self.assertEqual(result["workflow"]["inputs_processed"], 1)
        self.assertEqual(result["answer_suggestions"], [])

    def test_answer_verifier_receives_only_cited_quotes(self):
        calls = []

        def review(system, payload):
            if "draft" in payload:
                calls.append(payload)
                return {"verdicts": [{"i": 1, "supported": False}]}
            return {"suggestions": []}

        out = run_dream([_row(1, "I stayed in Rome."), _row(2, "I visited a pier.")],
                        "Where did I stay?", _reply("You stayed in Oslo.", 1), model=review)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["draft"][0]["quotes"], ["I stayed in Rome."])
        self.assertEqual(out["answer_suggestions"][0]["origin"], "model")
        self.assertTrue(out["answer_review"])
