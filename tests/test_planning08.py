"""Only synthetic unit cases. No external evaluation material or model call."""
from unittest import TestCase
from unittest.mock import Mock

from team_memory.memory_planning import check_partial, compose, propose, DraftIssue


class Planning08(TestCase):
    def setUp(self):
        self.q = "写出信号记号，判断实数平方的符号。"
        self.c = [dict(n=i, id=f"s{i}", version=1, kind="claim", claim=t, 摘句=t)
                  for i, t in enumerate(["信号记为 x_{n+1}。", "无量纲的实数 z 可以取任意值。"], 1)]
        z = dict(src=2, text="z")
        self.proof = dict(op=">=", left=["mul", z, z], right=0, refs=[2])
        self.route = [dict(goal=1, via="quote", refs=[1], depends=[]),
                      dict(goal=2, via="quote", refs=[2], depends=[]),
                      dict(goal=2, via="deduce", refs=[], depends=[2])]
        self.plan = dict(mode="explain", goals=["信号记号", "平方符号"], steps=[], bindings=[],
                         conditions=[], refs=[1, 2], route=self.route, proofs=[self.proof])
        self.lines = [dict(text="信号为 xₙ₊₁。", refs=[1], primary=True),
                      dict(text="由此推出，(z×z) ≥ 0。", refs=[2], primary=True)]
        self.writer = Mock(return_value=dict(sentences=self.lines))
        self.votes = [dict(i=i, supported=True) for i in [1, 2]]
        self.reader = Mock(return_value=dict(verdicts=self.votes, applicable=True, complete=True))

    def propose(self, **kw):
        return propose(self.q, self.c, {}, Mock(return_value=dict(self.plan, **kw)))

    def compose(self):
        return compose(self.q, self.c, {}, self.plan, [], self.writer, self.reader)

    def test_legacy_and_replay(self):
        self.assertEqual(self.propose(), self.plan)
        legacy = {k:v for k,v in self.plan.items() if k not in ("route","proofs")}
        self.assertEqual(propose(self.q,self.c,{},Mock(return_value=legacy)), legacy)
        self.assertIn("≥ 0", self.compose()["text"])
        for model in (self.writer, self.reader):
            payload = model.call_args.args[1]
            self.assertEqual(payload["route"], self.route)
            self.assertTrue(payload["verified_proofs"][0]["value"])
        self.assertNotIn("plan", self.reader.call_args.args[1])

    def test_coverage_dependencies_and_evidence(self):
        first, second, last = self.route
        for route in ([second, dict(last,depends=[1])], [first,second], [first]*25,
                      [first,second,dict(last,depends=[1])],
                      [first,second,dict(last,depends=[3])],
                      [first,second,dict(last,depends=[True])],
                      [first,second,dict(last,refs=[3])],
                      [first,second,dict(last,via="compute")],
                      [first,second,dict(last,goal=False)],
                      [first,dict(second,refs=[1]),dict(last,depends=[2])]):
            with self.subTest(route=route), self.assertRaises(ValueError):
                self.propose(route=route)
        for other in (dict(results=[]), dict(proofs=[dict(self.proof,value=True)]),
                      dict(proofs=[dict(self.proof,refs=[3])]), dict(proofs=[self.proof]*7)):
            with self.subTest(other=other), self.assertRaises(ValueError):
                self.propose(**other)

    def test_calculations_need_evidence_path(self):
        self.c[0]["摘句"] = "阈值为6。"
        self.q = "给定值为4。"
        step = dict(id="a", op="<", args=[dict(src="q", text="4"), dict(src=1, text="6")])
        fields = dict(mode="apply", steps=[step], proofs=[])
        self.route[2].update(via="compute")
        with self.assertRaises(ValueError):
            self.propose(**fields)
        self.route[2].update(depends=[1,2])
        self.assertEqual(self.propose(**fields)["steps"], [step])

    def test_reject_false_proof_before_writing(self):
        self.proof["op"] = ">"
        with self.assertRaises(ValueError):
            self.compose()
        self.writer.assert_not_called()

    def test_formula_and_index_are_not_data(self):
        for i, text in ((0,"信号为 x_{n+9}。"), (0,"读数为1。"), (1,"值为0。"),
                        (1,"由此推出，(z×z) ≥ 0，实测为0。"), (1,"由此推出，(z×z) ≥ 0℃。"),
                        (1,"由此推出，(z×z) ≥ 1。"), (0,"由此推出，(z×z) ≥ 0。")):
            old = self.lines[i]["text"]
            self.lines[i]["text"] = text
            with self.subTest(text=text), self.assertRaises(DraftIssue):
                self.compose()
            self.lines[i]["text"] = old
        self.reader.assert_not_called()

    def test_partial_requires_fresh_proof(self):
        judge = Mock(return_value=dict(verdicts=self.votes[0:1], independent=True, safe=True))
        args = self.q,self.c,{},self.plan,[],dict(sentences=self.lines[1:]),judge
        check_partial(*args)
        self.assertTrue(judge.call_args.args[1]["verified_proofs"][0]["value"])
        self.proof["op"] = ">"
        with self.assertRaises(ValueError):
            check_partial(*args)
        self.assertEqual(judge.call_count,1)
