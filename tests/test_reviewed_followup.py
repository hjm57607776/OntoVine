"""The live answer path, access rechecks and dream handoff must agree."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from team_memory.memory_cycle import Cycle
from team_memory.memory_hub import MemoryHub
from team_memory.dream_history import inspect_answer
from tests.test_memory_recall import row


class ReviewedFollowup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.port = Mock(name="test")
        self.port.name = "test"
        self.hub = MemoryHub(Path(temp.name)/"memory.sqlite3", "member", model_port=self.port)
        self.rows = [row("A", "Bench", "Rotor Alpha was tested at West Bay."),
                     row("B", "Site", "West Bay is in Oslo.")]
        self.args = dict(select=True, interpret=True, limit=1, mode="lexical",
                         question="Which city hosted the test of Rotor Alpha?")
        self.first = [dict(status="answered", selected=[1]),
                      dict(sentences=[dict(text="West Bay", refs=[1])]),
                      dict(verdicts=[dict(i=1, supported=False, gap="missing_link")])]
        self.next = [dict(query="West Bay", keep=[1]),
                     dict(status="answered", selected=[1,2]),
                     dict(sentences=[dict(text="Oslo", refs=[1,2])]),
                     dict(verdicts=[dict(i=1, supported=True)])]

    def test_retry_requires_new_citation_and_only_final_draft_goes_to_dream(self):
        self.port.side_effect = self.first + self.next
        r = self.hub._ask("team", self.args, self.rows)
        self.assertEqual(self.port.call_count, 7)
        self.assertEqual(r["followup"]["state"], "applied")
        self.assertEqual(self.port.call_args_list[3].args[1]["gap"], "missing_link")
        self.assertEqual(r["used_ids"], ["A", "B"])
        self.assertEqual(r["interpretation"]["state"], "shown")
        self.assertIn("Oslo", r["interpretation"]["text"])
        record, = Cycle(self.hub.path, "team")._answers(self.rows)
        self.assertEqual(record["threads"][0]["events"][0]["name"], "memory.interpret_retry")
        self.assertEqual(len(record["dream_input"]["bindings"]), 2)
        self.assertFalse(inspect_answer(record)["changed"])

    def test_rejected_retry_does_not_replace_original_verdict_or_retry_forever(self):
        self.port.side_effect = self.first + self.next[:-1] + [self.first[-1]]
        r = self.hub._ask("team", self.args, self.rows)
        self.assertEqual(r["followup"]["state"], "unverified")
        self.assertEqual(r["used_ids"], ["A"])
        self.assertEqual(r["interpretation"]["state"], "unverified")
        self.assertEqual(self.port.call_count, 7)
        record, = Cycle(self.hub.path, "team")._answers(self.rows)
        self.assertEqual(record["threads"][0]["events"][0]["name"], "memory.interpret")
        self.assertFalse(Cycle(self.hub.path, "team")._answers(self.rows, full=True, shown_only=True))

    def test_explicit_full_history_includes_all_shown_and_only_current_versions(self):
        for _ in range(4):
            self.port.side_effect = self.first + self.next
            self.hub._ask("team", self.args, self.rows)
        cycle = Cycle(self.hub.path, "team")
        self.assertEqual(len(cycle._answers(self.rows, shown_only=True)), 2)
        self.assertEqual(len(cycle._answers(self.rows, full=True, shown_only=True)), 4)
        self.assertFalse(cycle._answers(self.rows[:1], full=True, shown_only=True))
        self.rows[1]["version"] += 1
        self.assertFalse(cycle._answers(self.rows, full=True, shown_only=True))

    def test_explicit_disable_and_revocation_stop_network_use(self):
        self.port.side_effect = self.first
        r = self.hub._ask("team", dict(self.args, followup=False), self.rows)
        self.assertNotIn("followup", r)
        self.assertEqual(self.port.call_count, 3)
        self.port.reset_mock()
        self.port.side_effect = self.first + self.next

        def guard():
            if self.port.call_count >= 4:
                raise PermissionError()

        with self.assertRaises(PermissionError):
            self.hub._ask("team", self.args, self.rows, guard=guard)
        self.assertEqual(self.port.call_count, 4)

    def test_missing_evidence_can_be_filled_without_a_speculative_first_answer(self):
        self.port.side_effect = [dict(status="no_evidence", selected=[])] + self.next
        r = self.hub._ask("team", self.args, self.rows)
        self.assertEqual(self.port.call_count, 5)
        self.assertEqual(r["followup"]["state"], "applied")
        self.assertEqual(r["interpretation"]["state"], "shown")
