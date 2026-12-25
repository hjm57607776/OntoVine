"""离线回调测试。只用本文件构造的材料，不向模型发送请求。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from team_memory.memory_planning import propose, compose
from team_memory.memory_reason_calc import calculate
from team_memory.memory_reason_scope import build_scope, check_scope


def record(n, kind, text):
    return dict(n=n, id="内部编号", version=1, kind=kind, claim=text, 摘句=text,
                位置="内部位置", 材料编号="内部原件", 版本=2)


def plan(mode="explain", **fields):
    return {**dict(mode=mode, goals=["核对触发条件"], refs=[1, 2], steps=[],
                   bindings=[], conditions=[]), **fields}


def line(text, refs=(1, 2), primary=True):
    return dict(text=text, refs=list(refs), primary=primary)


def passed(n=1):
    return dict(complete=True, applicable=True,
                verdicts=[dict(i=i+1, supported=True) for i in range(n)])


class Planning(unittest.TestCase):
    def setUp(self):
        self.q = "蓝色探头的温差为4℃，是否报警？"
        self.c = [record(1, "claim", "温差达到4℃时报警。"),
                  record(2, "limit", "仅适用于蓝色探头。"),
                  record(3, "explanation", "蓝色探头用于观测。")]
        self.scope = build_scope(self.c, [])
        self.step = dict(id="a", op=">=", args=[dict(src="q", text="4℃"), dict(src=1, text="4℃")])
        self.p = plan("apply", steps=[self.step],
                      conditions=[dict(ref=2, state="met", quote="蓝色探头")])
        self.results = calculate(self.q, self.c, self.p["steps"])
        self.good = line("按题设，蓝色探头的温差为4℃，达到门槛，触发报警。")

    def run_draft(self, lines, vote=None, *, p=None, q=None, results=None):
        return compose(q or self.q, self.c, self.scope, p or self.p,
                       self.results if results is None else results,
                       Mock(return_value=dict(sentences=lines)),
                       Mock(return_value=passed(len(lines)) if vote is None else vote))

    def test_apply_equal_endpoint_and_independent_review(self):
        model = Mock(return_value=json.dumps(self.p))
        p = propose(self.q, self.c, self.scope, model)
        self.assertEqual(p, self.p)
        self.assertTrue(check_scope(self.q, self.c, [], p)["ok"])
        self.assertIs(self.results[0]["value"], True)
        payload = model.call_args.args[1]
        self.assertNotIn("内部", str(payload))
        self.assertEqual({e["group"] for e in payload["evidence"]}, {1})
        writer = Mock(return_value=json.dumps(dict(sentences=[self.good])))
        reader = Mock(return_value=json.dumps(passed()))
        out = compose(self.q, self.c, self.scope, p, self.results, writer, reader)
        self.assertEqual(out, dict(text=self.good["text"] + "[1][2]", details=""))
        audit = reader.call_args.args[1]
        self.assertNotIn("plan", audit)
        self.assertEqual(audit["evidence"], payload["evidence"])
        self.assertEqual(audit["results"], self.results)

    def test_explain_multiple_goals_and_details(self):
        p = plan(refs=[1, 2, 3], goals=["何时报警", "适用于哪种探头"])
        result = self.run_draft([line("温差达到4℃时报警，仅适用于蓝色探头。"),
                                 line("蓝色探头用于观测。", [3], False)],
                                p=p, q="何时报警？适用于哪种探头？", results=[])
        self.assertNotIn("观测", result["text"])
        self.assertEqual(result["details"], "蓝色探头用于观测。[3]")

    def test_contrast_clarify_and_missing(self):
        for mode, q, text in [
            ("contrast", "能否从蓝色探头推广到所有探头？",
             "判据仅适用于蓝色探头，缺少其他探头的对应依据，不能推广。"),
            ("clarify", "我的探头会报警吗？", "门槛为温差达到4℃，请确认是否为蓝色探头及当前温差？")
        ]:
            self.assertIn(text, self.run_draft([line(text)], p=plan(mode), q=q, results=[])["text"])
            with self.assertRaises(ValueError):
                self.run_draft([line("直接使用。")], p=plan(mode), q=q, results=[])
        missing = plan("missing", refs=[], goals=[])
        p = propose("是否有黑色探头？", [], {}, Mock(return_value=missing))
        writer = Mock()
        with self.assertRaises(ValueError):
            compose(self.q, [], {}, p, [], writer, Mock())
        writer.assert_not_called()

    def test_plan_rejects_missing_limits_spoofing_and_code(self):
        invalid = [
            plan(refs=[1]), plan(refs=[True, 2]), plan(refs=[1, 2, 2]),
            plan("apply"), plan(steps=[self.step]), plan("missing"),
            plan(rationale="不要回传"), plan(bindings=[dict(ref=3, term="温差", symbol="T")]),
            plan(conditions=[dict(ref=2, state="met", quote="红色探头")]),
            '{"mode":"apply","mode":"explain"}',
        ]
        for step in (dict(self.step, op="exec"), dict(self.step, value=True),
                     dict(self.step, refs=[3]), dict(self.step, args=["a", "a"]),
                     dict(self.step, args=[dict(src=3, text="4℃"), dict(src="q", text="4℃")])):
            invalid.append(dict(self.p, steps=[step]))
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                propose(self.q, self.c, self.scope, Mock(return_value=bad))

    def test_draft_rejects_bad_numbers_hidden_limit_and_forged_results(self):
        for lines in ([line("按题设报警。[2]")], [line("按题设温差为5℃。")],
                      [line("按题设触发报警。", [1]), line("仅限蓝色探头。", [2], False)],
                      [line("按题设报警。", [1, 2, 3])], [line("触发报警。")]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                self.run_draft(lines)
        with self.assertRaises(ValueError):
            self.run_draft([self.good], results=[dict(self.results[0], value=False)])

    def test_failed_or_malformed_review_withholds_everything(self):
        for vote in (dict(passed(), complete=False), dict(passed(), applicable=False),
                     passed(0), passed(2), dict(passed(), verdicts=[dict(i=True, supported=True)]),
                     dict(passed(), verdicts=[dict(i=1, supported=False)]), dict(passed(), notes="多余")):
            with self.subTest(vote=vote), self.assertRaises(ValueError):
                self.run_draft([self.good], vote)

    def test_no_error_leak_or_payload_mutation(self):
        original = deepcopy(self.c)
        def broken(system, payload):
            payload["evidence"].clear()
            raise RuntimeError("内部诊断")
        with self.assertRaises(ValueError) as ctx:
            propose(self.q, self.c, self.scope, broken)
        self.assertNotIn("内部诊断", str(ctx.exception))
        self.assertEqual(original, self.c)
