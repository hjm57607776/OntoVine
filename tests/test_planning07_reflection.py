from unittest import TestCase
from unittest.mock import Mock
from team_memory.memory_planning import compose, propose, check_partial, DraftIssue, ReviewIssue


def line(t, refs=(1, 2)):
    return dict(text=t, refs=list(refs), primary=True)


class ReflectAnswer(TestCase):
    def setUp(self):
        self.q = "有效区间是什么？如何更新？"
        self.c = [dict(id="h", version=1, n=i, claim=s, 摘句=s, kind=k) for i, (k,s) in enumerate([
            ("claim", "区间为 [−3, 8]，更新 y_{n+1}=y_n−0.25。"),
            ("limit", "仅对红色组件有效。")], 1)]
        self.plan = dict(mode="explain", refs=[1,2], steps=[], goals=["有效区间","更新"], conditions=[], bindings=[])
        self.data = self.q, self.c, {}, self.plan, []
        self.one = line("红色组件的区间为 [-3,8]。")
        self.two = line("每次减去0.25。")
        self.votes = [dict(i=1, supported=True), dict(i=2, supported=False)]
        self.verdict = dict(complete=False, applicable=True, verdicts=self.votes, standalone=[1])
        self.checked = dict(independent=True, safe=True, verdicts=self.votes[:1])

    def review(self, first=None, verdict=None, allow=True):
        return compose(*self.data, Mock(return_value=dict(sentences=[first or self.one, self.two])),
                       Mock(return_value=verdict or self.verdict), allow_partial=allow)

    def test_lookups(self):
        call = lambda v, ok=True: propose(self.q,self.c,{},Mock(return_value=v),allow_lookup=ok)
        self.assertEqual(call(dict(lookup=" 组件的更新式 ")), dict(lookup="组件的更新式"))
        for bad in ["a","a\nb","z"*141,None,"ab\u2028cd","ad\r"]:
            with self.assertRaises(ValueError):
                call(dict(lookup=bad))
        with self.assertRaises(ValueError):
            call(dict(lookup="资料",mode="explain"))
        with self.assertRaises(ValueError):
            call(dict(lookup="资料"),False)

    def test_interval_and_binary_minus(self):
        votes = [dict(i=i, supported=True) for i in (1,2)]
        a = self.review(verdict=dict(complete=True, applicable=True, verdicts=votes))
        self.assertIn("[-3,8]", a["text"])
        self.assertIn("0.25", a["text"])

    def test_bracket_or_signed_value(self):
        for item in ("[1]","[-3,8)","[8,-3]","[8]","【3】","［2］","3","−0.25","− 0.25","0.25e2"):
            with self.subTest(item=item), self.assertRaises(DraftIssue) as err:
                self.review(first=line(item))
            self.assertEqual(err.exception.line, 1)

    def test_first_pass_can_never_publish_subset(self):
        with self.assertRaises(ReviewIssue) as err:
            self.review()
        sub = err.exception.partial
        self.assertEqual(sub, dict(sentences=[self.one]))
        judge = Mock(return_value=self.checked)
        result = check_partial(*self.data, sub, judge)
        self.assertIn("尚未通过", result["text"])
        self.assertNotIn("每次减去", str(judge.call_args.args[1]))
        self.assertNotIn("每次减去", result["text"])
        with self.assertRaises(ValueError):
            self.review(allow=False)

    def test_no_partial_approval_without_complete_second_review(self):
        for v in (dict(safe=False),dict(independent=False),dict(verdicts=[]),dict(safe=1),
                  dict(verdicts=[dict(i=1,supported=False)])):
            with self.assertRaises(ValueError):
                check_partial(*self.data, dict(sentences=[self.one]), Mock(return_value=dict(self.checked,**v)))

    def test_unsupported_candidate_order_and_missing_limits(self):
        for seq in ([2], [1,1], [True], [0], [4]):
            with self.assertRaises(ValueError):
                self.review(verdict=dict(self.verdict,standalone=seq))
        for t in (line("区间为 [-3,8]。", [1]), line("建议立即启动。"),dict(self.one,primary=False)):
            judge=Mock(return_value=self.checked)
            with self.assertRaises(ValueError):
                check_partial(*self.data, dict(sentences=[t]), judge)
            judge.assert_not_called()

    def test_recompute_and_duplicate_review_guard(self):
        with self.assertRaises(ValueError):
            check_partial(*self.data[:-1],[dict(value=999)],dict(sentences=[self.one]),Mock(return_value=self.checked))
        with self.assertRaises(ValueError):
            self.review(verdict=dict(self.verdict,verdicts=self.votes[:1]*2))
