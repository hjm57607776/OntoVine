"""Current evidence can explain a cited path, but the path never proves an answer."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

from team_memory.memory_answer import _render
from team_memory.memory_recall import retrieve
from team_memory.memory_synthesis import interpret, RETRIEVABLE_GAPS
from tests.test_graph_recall import Trials


class CitationAudit(unittest.TestCase):
    def setUp(self):
        t = Trials()
        t.relation("L", "连接", "H", "H")
        for ident, a, b in [("private-first", "Unit Alpha", "Line Grey"),
                            ("private-second", "Loop Blue", "Line Grey"),
                            ("private-third", "Loop Blue", "Probe Gold"),
                            ("private-decoy", "Unit South", "Probe Rose")]:
            t.add(ident, "维护档案", f"{a} feeds {b} during commissioning.",
                  kind="说法", 主语=t.label("H"), 关系="连接", 宾语=t.label("H"),
                  限定=f"主语实例：{a}；宾语实例：{b}；调试期", 极性="肯定")
            t.rows[ident]["claim"] = f"{b} is fed by {a}."
        rows, graph = t.project()
        q = "Which probe shares a feeder with the line fed by Unit Alpha during commissioning?"
        with patch("team_memory.memory_recall._vectors", return_value={}):
            self.found = retrieve(q, rows, graph=graph, limit=6)
        by_id = {r["id"]: r for r in self.found["hits"]}
        self.selected = [by_id["private-"+s] for s in ("first", "second", "third")]
        self.found["hits"] = self.selected + [t.rows["private-decoy"]]
        self.q = q
        self.result = dict(status="answered", citations=_render(self.selected, [])[1])
        self.writer = Mock(return_value=dict(sentences=[dict(text="Probe Gold", refs=[3, 1, 2])]))
        self.audit = Mock(return_value=dict(verdicts=[dict(i=1, supported=True)]))

    def run_audit(self):
        return interpret(self.q, self.result, self.writer, verify=self.audit, hits=self.found)

    def test_full_chain_keeps_original_predicate_on_reverse_lookup(self):
        before = deepcopy((self.result, self.found))
        self.assertEqual(self.run_audit(), dict(state="shown", text="Probe Gold[3][1][2]"))
        self.assertEqual(before, (self.result, self.found))
        prompt, payload = self.audit.call_args.args
        self.assertEqual(payload["question"], self.q)
        draft, = payload["draft"]
        self.assertEqual(draft["refs"], [3, 1, 2])
        self.assertEqual(draft["quotes"][0], "Probe Gold is fed by Loop Blue.")
        self.assertEqual(draft["sources"][0],
                         dict(n=3, kind="claim", quote="Loop Blue feeds Probe Gold during commissioning."))
        chain, = draft["paths"]
        self.assertEqual([e["refs"] for e in chain], [[1], [2], [3]])
        self.assertEqual([e["forward"] for e in chain], [True, False, True])
        self.assertEqual((chain[1]["source"], chain[1]["target"]), ("Loop Blue", "Line Grey"))
        self.assertIn("名称相同", prompt)
        self.assertIn("原关系方向不变", prompt)
        self.assertNotIn("private-", json.dumps(payload))
        self.assertNotIn("Probe Rose", json.dumps(payload))
        self.assertNotIn("commissioning", json.dumps(self.writer.call_args.args[1]["evidence"]))

    def test_cannot_lend_an_unquoted_step_to_another_sentence(self):
        self.writer.return_value = dict(sentences=[
            dict(text="Probe Gold", refs=[3]), dict(text="Line Grey", refs=[1, 2])])
        self.audit.return_value = dict(verdicts=[dict(i=1, supported=False, gap="missing_link", needed=True),
                                                dict(i=2, supported=True, needed=False)])
        self.assertEqual(self.run_audit(), dict(state="unverified", gaps=[dict(i=1, reason="missing_link", refs=[3])]))
        first, other = self.audit.call_args.args[1]["draft"]
        self.assertEqual(first["paths"], [])
        self.assertEqual([s["n"] for s in first["sources"]], [3])
        self.assertNotIn("Line Grey", json.dumps(first))
        self.assertNotIn("Probe Gold", json.dumps(other))

    def test_incomplete_revoked_stale_and_duplicate_sources_never_reach_a_model(self):
        base = deepcopy(self.found)
        for change in ("blocked", "version", "source", "duplicate", "quote", "limit", "withdrawn"):
            with self.subTest(change=change):
                self.found = deepcopy(base)
                row = self.found["hits"][1]
                if change == "blocked":
                    row["blocked"] = True
                elif change == "version":
                    row["version"] += 1
                elif change == "source":
                    row["refs"][0]["版本"] += 1
                elif change == "duplicate":
                    self.found["hits"].append(deepcopy(row))
                elif change == "quote":
                    row["refs"][0]["摘句"] += " Unseen update."
                elif change == "limit":
                    row["limits"].append(dict(claim="仅测试用", refs=row["refs"]))
                else:
                    row["refs"][0]["可读"] = False
                self.assertEqual(self.run_audit(), dict(state="unverified"))
        self.writer.assert_not_called()
        self.audit.assert_not_called()

    def test_unbound_or_broken_route_is_not_exposed_even_with_matching_title(self):
        orig = deepcopy(self.found)
        for change in (dict(ids=["private-decoy"]), dict(forward=True),
                       dict(target="Unit South"), dict(limits="unsupported")):
            with self.subTest(change=change):
                self.found = deepcopy(orig)
                self.found["hits"][2]["instance_path"][1].update(**change)
                self.run_audit()
                paths = self.audit.call_args.args[1]["draft"][0]["paths"]
                self.assertTrue(all(len(route) < 3 for route in paths))
                self.assertNotIn("Unit South", json.dumps(paths))

    def test_only_a_checked_negative_verdict_can_open_a_retrieval_gap(self):
        for reason in RETRIEVABLE_GAPS:
            self.audit.return_value = dict(verdicts=[dict(i=1, supported=False, gap=reason)])
            self.assertEqual(self.run_audit(), dict(state="unverified", gaps=[dict(i=1, reason=reason, refs=[3,1,2])]))
        self.audit.return_value = dict(verdicts=[dict(i=1, supported=False)])
        self.assertEqual(self.run_audit()["gaps"][0]["reason"], "unsupported")
        for vote in (dict(i=1, supported=True, gap="scope"),
                     dict(i=1, supported=False, gap="write an arbitrary search"),
                     dict(i=1, supported=False, gap=["identity"]),
                     dict(i=1, supported=False, refs=[100]),
                     dict(i=True, supported=False), dict(i=1, supported=0)):
            self.audit.return_value = dict(verdicts=[vote])
            self.assertEqual(self.run_audit(), dict(state="unverified"))

    def test_an_unsupported_number_does_not_get_a_second_vote(self):
        self.writer.return_value["sentences"][0]["text"] = "Probe Gold at 43 Hz"
        self.assertEqual(self.run_audit(), dict(state="invalid"))
        self.audit.assert_not_called()

    def test_invented_condition_cannot_request_supplemental_evidence(self):
        self.writer.return_value["sentences"][0]["text"] = "Probe Gold 仅适用于高压氧气管道。"
        self.audit.return_value = dict(verdicts=[dict(i=1, supported=False, gap="scope")])
        self.assertEqual(self.run_audit(), dict(state="unverified"))

    def test_source_qualifier_not_in_the_summary_is_visible_even_without_a_path(self):
        for row in self.selected:
            row.pop("instance_path", None)
        self.audit.return_value = dict(verdicts=[dict(i=1, supported=False, gap="scope")])
        self.q = "Which probe is guaranteed for every operating mode?"
        self.assertEqual(self.run_audit()["gaps"][0]["reason"], "scope")
        _, payload = self.audit.call_args.args
        draft, = payload["draft"]
        self.assertFalse(draft["paths"])
        self.assertNotIn("commissioning", "".join(draft["quotes"]))
        self.assertTrue(all("commissioning" in src["quote"] for src in draft["sources"]))


if __name__ == "__main__":
    unittest.main()
