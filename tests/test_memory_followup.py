"""Only synthetic records. The model chooses the pivot, never database IDs."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from team_memory.memory_answer import answer
from team_memory.memory_followup import followup
from team_memory.memory_recall import retrieve
from tests.test_memory_recall import row, statement
from tests.test_graph_recall import Trials


def pick(*indices):
    return Mock(return_value=dict(status="answered" if indices else "no_evidence",
                                  selected=list(indices)))


class FollowupTest(unittest.TestCase):
    def setUp(self):
        self.q = "Which city hosted the test of Rotor Alpha?"
        self.first = row("a", "Bench Alpha", "Rotor Alpha was tested at West Bay.")
        self.next = row("b", "Plant", "West Bay is in Oslo.")
        self.rows = [self.first, self.next]
        self.found = retrieve(self.q, self.rows, mode="lexical", limit=1)
        self.no = answer(self.q, self.found, model=pick())
        self.plan = Mock(return_value=dict(query="West Bay", keep=[1]))
        self.choose = pick(1, 2)

    def try_again(self, **kw):
        args = dict(plan=self.plan, choose=self.choose, limit=1)
        args.update(kw)
        return followup(self.q, self.no, self.found, self.rows, **args)

    def test_reopen_from_evidence_and_keep_both_complete_sources(self):
        before = deepcopy((self.rows, self.found, self.no))
        result, found, trace = self.try_again()
        self.assertEqual((trace["state"], trace["added"]), ("applied", 1))
        self.assertEqual(result["used_ids"], ["a", "b"])
        self.assertEqual([r["摘句"] for r in result["citations"]],
                         [self.first["claim"], self.next["claim"]])
        self.assertEqual(self.choose.call_args.args[1]["question"], self.q)
        self.assertEqual(len(self.plan.call_args.args[1]["followup"]), 1)
        self.assertEqual(before, (self.rows, self.found, self.no))
        self.assertTrue(found["supplemented"])
        self.assertFalse(found["hits"][1]["direct"])

    def test_nonprogress_and_invalid_queries_never_send_a_second_selection(self):
        for reply in [dict(query="", keep=[]), dict(query=self.q, keep=[1]),
                      dict(query="Unseen Hill", keep=[1]), dict(query="West Bay", keep=[True]),
                      dict(query="West Bay", keep=[1, 1]), dict(query="West Bay", keep=[9]),
                      '{"query":"West Bay","query":"Rotor","keep":[]}', dict(query="West Bay", keep=[], id="x")]:
            with self.subTest(reply=reply):
                self.assertIn(self.try_again(plan=Mock(return_value=reply))[2]["state"], ("stopped", "invalid"))
        self.rows = [self.first, dict(self.first, id="copy")]
        self.assertEqual(self.try_again()[2]["state"], "no_new")
        self.choose.assert_not_called()

    def test_answered_requires_a_gap_and_never_silently_drops_existing_evidence(self):
        self.no = answer(self.q, self.found, model=pick(1))
        self.assertEqual(self.try_again()[2]["state"], "skipped")
        self.plan.assert_not_called()
        self.plan.return_value = dict(query="West Bay", keep=[])
        for select in (pick(1), pick(2), pick(), pick(42)):
            result, found, trace = self.try_again(gap="Need the site's city", choose=select)
            self.assertIs(result, self.no)
            self.assertIs(found, self.found)
            self.assertEqual(trace["state"], "unresolved")
        result, found, trace = self.try_again(gap="Need the site's city")
        self.assertEqual(trace["trigger"], "verification")
        self.assertEqual(result["used_ids"], ["a", "b"])
        self.assertEqual(self.plan.call_args.args[1]["selected"], [1])
        retry = followup(self.q, result, found, self.rows, gap="Another gap", plan=self.plan, choose=self.choose)
        self.assertEqual(retry[2]["state"], "skipped")

    def test_permission_and_version_checks_apply_even_to_nested_evidence(self):
        for overrides in [dict(active=False), dict(status="pending"), dict(retired=True),
                          dict(refs=[dict(self.next["refs"][0], 当前版本=7)]),
                          dict(limits=[dict(statement("private"), 可读=False)])]:
            self.rows = [self.first, dict(self.next, **overrides)]
            self.assertEqual(self.try_again()[2]["state"], "no_new")
        self.choose.assert_not_called()
        self.plan.reset_mock()
        self.first["version"] += 1
        self.assertEqual(self.try_again()[2]["state"], "stale")
        self.plan.assert_not_called()

    def test_explicit_scope_conflict_cannot_serve_as_new_evidence(self):
        self.first["claim"] += " v2.1"
        self.first["refs"][0]["摘句"] = self.first["claim"]
        self.next["claim"] += " v3.0"
        self.next["refs"][0]["摘句"] = self.next["claim"]
        self.found = retrieve(self.q, self.rows, mode="lexical", limit=1)
        self.assertEqual(self.try_again()[2]["state"], "no_new")
        self.choose.assert_not_called()

    def test_guard_revocation_and_model_permission_failures_propagate(self):
        with self.assertRaises(PermissionError):
            self.try_again(guard=Mock(side_effect=[None, PermissionError()]))
        self.choose.assert_not_called()
        with self.assertRaises(PermissionError):
            self.try_again(choose=Mock(side_effect=PermissionError()))

    def test_preserve_first_page_and_hard_cap_supplement(self):
        self.rows += [row(f"n{i}", f"West Bay lab {i}", f"West Bay trial {i}.") for i in range(10)]
        _, _, trace = self.try_again(limit=16)
        self.assertEqual(trace["added"], 6)
        self.assertEqual(len(self.choose.call_args.args[1]["candidates"]), 7)

    def test_reach_fifth_step_and_reject_stale_missing_or_negative_bridges(self):
        store = Trials()
        store.relation("L", "通往", "H", "H")
        names = ["Rotor Alpha", "Junction Blue", "Channel Gold", "Outlet Gamma",
                 "Valve North", "Tower Green"]
        for i, (a, b) in enumerate(zip(names, names[1:])):
            store.add(str(i), "设备记录", f"{a} feeds {b}.", kind="说法",
                      主语=store.label("H"), 宾语=store.label("H"), 关系="通往",
                      限定=f"主语实例：{a}；宾语实例：{b}", 极性="肯定")
        self.q = "Which tower does Rotor Alpha feed?"
        self.rows, graph = store.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            self.found = retrieve(self.q, self.rows, graph=graph, limit=4)
            self.no = answer(self.q, self.found, model=pick())
            self.plan.return_value = dict(query="Valve North", keep=[1, 4])
            self.choose = pick(1, 2, 3, 4, 5)
            result, merged, trace = self.try_again(limit=4, graph=graph)
            self.assertEqual(trace["state"], "applied")
            self.assertEqual(result["used_ids"], list("01234"))
            self.assertTrue(merged["hits"][-1]["instance_path"])
            self.assertEqual(self.try_again(limit=4, graph=graph, choose=pick(1, 4, 5))[2]["state"],
                             "unresolved")
            neg = deepcopy(graph)
            neg["edges"][2]["polarity"] = "否定"
            self.assertEqual(self.try_again(limit=4, graph=neg)[2]["state"], "unresolved")
            store.rows["4"]["version"] += 1
            self.assertEqual(self.try_again(limit=4, graph=graph)[2]["state"], "stale")


if __name__ == "__main__":
    unittest.main()
