"""The same authorized claim can be reconsidered, never silently replaced."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from team_memory.memory_appeal import reconsider


class IndependentReview(unittest.TestCase):
    def setUp(self):
        self.question = "Where was Alpha tested?"
        self.draft = dict(i=1, text="Bay 3", refs=[7, 2, 5], hidden="private",
                          quotes=["normalized", "normalized", "normalized"], paths=[],
                          sources=[dict(n=7, kind="claim", quote="Run X used Alpha.", owner="private"),
                                   dict(n=2, kind="claim", quote="Run X took place in Bay 3."),
                                   dict(n=5, kind="limit", quote="Only during night tests.")])
        self.chain = [dict(source="Run X", relation="used", target="Alpha", forward=False,
                           refs=[7], ids=["private"]),
                      dict(source="Run X", relation="tested in", target="Bay 3", forward=True, refs=[2])]
        self.yes = dict(steps=[dict(i=1, refs=[7], supported=True), dict(i=2, refs=[2], supported=True)],
                        supported=True, issue=None)
        self.no = dict(self.yes, supported=False,
                       issue=dict(step=0, gap="scope", detail="The answer omits the night condition."))
        self.port = Mock(return_value=Mock(return_value=self.yes))

    def run_case(self, guard=None):
        return reconsider(self.question, self.draft, self.chain, port=self.port, guard=guard)

    def test_independent_immutable_requests_with_minimal_information(self):
        sent = []

        def model(system, payload):
            sent.append((system, deepcopy(payload)))
            payload["sources"].clear()
            payload["chain"][0]["refs"].append(77)
            return json.dumps(self.yes)

        self.port.return_value.side_effect = model
        result = self.run_case()
        self.assertEqual(result["state"], "accepted")
        self.assertEqual([r["stage"] for r in result["reviews"]], ["appeal", "challenge"])
        self.assertEqual([c.args[0] for c in self.port.call_args_list], ["appeal", "challenge"])
        self.assertNotEqual(sent[0][0], sent[1][0])
        for (_, payload), role in zip(sent, ["appeal", "challenge"]):
            self.assertEqual(payload.pop("stage"), role)
            self.assertEqual(set(payload), {"question", "text", "sources", "chain"})
            self.assertNotIn("private", str(payload))
            self.assertNotIn("normalized", str(payload))
            self.assertEqual(payload["sources"][-1]["kind"], "limit")
        self.assertEqual(sent[0][1], sent[1][1])
        self.assertEqual(self.chain[0]["refs"], [7])
        self.assertEqual(len(self.draft["sources"]), 3)

    def test_both_whole_sentence_and_each_step_are_required(self):
        for replies in ([self.no], [self.yes, self.no]):
            self.port.return_value.side_effect = replies
            result = self.run_case()
            self.assertEqual(result["state"], "rejected")
            self.assertEqual(len(result["reviews"]), len(replies))
        no = deepcopy(self.no)
        no["steps"][1]["supported"] = False
        no["issue"].update(step=2, gap="identity", detail="The two tests may use different benches.")
        self.port.return_value.side_effect = [no]
        self.assertEqual(self.run_case()["reviews"][0]["issue"]["step"], 2)

    def test_invalid_or_incomplete_votes_do_not_release_the_draft(self):
        first, second = self.yes["steps"]
        cases = [dict(self.yes, steps=[first]), dict(self.yes, steps=[second, first]),
                 dict(self.yes, supported=1), dict(self.yes, text="new answer"),
                 dict(self.yes, issue=self.no["issue"]), dict(self.no, issue=None),
                 dict(self.no, issue=dict(self.no["issue"], step=2)),
                 dict(self.no, issue=dict(self.no["issue"], detail=" ")),
                 dict(self.no, issue=dict(self.no["issue"], gap="new")),
                 '{"supported":false,' + json.dumps(self.yes)[1:]]
        for changes in (dict(refs=[]), dict(refs=[2]), dict(refs=[7, 7]), dict(refs=[99]),
                        dict(i=True), dict(supported=1), dict(supported=False)):
            cases.append(dict(self.yes, steps=[dict(first, **changes), second]))
        for malformed in cases:
            with self.subTest(vote=malformed):
                self.port.return_value.side_effect = [self.yes, malformed]
                self.assertEqual(self.run_case()["state"], "invalid")

    def test_out_of_scope_and_disconnected_paths_never_leave_the_host(self):
        chain = self.chain
        for path in (chain[:1], [chain[0], dict(chain[1], source="Other run")],
                     [dict(chain[0], refs=[False]), chain[1]], [dict(chain[0], refs=[999]), chain[1]]):
            self.chain = path
            self.assertEqual(self.run_case()["state"], "invalid")
        self.port.assert_not_called()

    def test_access_change_or_unavailable_transport(self):
        guard = Mock(side_effect=[None, PermissionError("revoked")])
        with self.assertRaises(PermissionError):
            self.run_case(guard)
        self.assertEqual(self.port.call_count, 1)
        self.port.return_value.side_effect = PermissionError("revoked")
        with self.assertRaises(PermissionError):
            self.run_case()
        self.port.return_value.side_effect = TimeoutError()
        self.assertEqual(self.run_case()["state"], "invalid")

        class Waiting(BaseException):
            pass

        self.port.return_value.side_effect = Waiting()
        with self.assertRaises(Waiting):
            self.run_case()
