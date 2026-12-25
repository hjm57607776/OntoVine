"""经验回顾仅做本次查询的原话分栏，测试中不调用外部模型。"""
from copy import deepcopy
import json
import unittest

from team_memory.memory_lessons import build_lessons


def ref(text, doc="试算甲", pos="第 1 次"):
    return dict(材料编号=doc, 版本=2, 位置=pos, 摘句=text, 起=0, 止=len(text))


def select(raw, column, qid="Q1", jid="J1"):
    return dict(判断号=jid, 引文号=qid, 摘句=raw, 栏目=column)


class LessonTests(unittest.TestCase):
    def setUp(self):
        self.first = "试算一将时间步减半后，残差仍然振荡，未达收敛要求。"
        self.second = "试算二改用双精度后，达到同一收敛要求。"
        self.note = "两次均使用二维定常算例。"
        self.why = "团队推测舍入误差是原因，未验证。"
        self.q = "上次残差振荡时试过什么？"
        self.row = dict(id="M1", version=3, claim="两次试算收敛情况不同。",
                        refs=[ref(self.first), ref(self.second, pos="第 2 次")],
                        limits=[dict(claim=self.note, refs=[ref(self.note, pos="工况")])],
                        explanations=[dict(claim=self.why, refs=[ref(self.why, pos="讨论")])],
                        concepts=["未审标签"], question="与本轮无关的原问题", notes="内部审阅意见")

    def test_no_model_keeps_each_source_including_conditions_and_explanation(self):
        result = build_lessons(self.q, [self.row])
        lesson, = result["lessons"]
        self.assertEqual(result["model_status"], "skipped")
        self.assertEqual([r["角色"] for r in lesson["quotes"]], ["主句", "主句", "限制", "解释"])
        self.assertEqual(lesson["conditions"][0]["摘句"], self.note)
        self.assertEqual(lesson["quotes"][1]["位置"], "第 2 次")
        self.assertEqual(lesson["quotes"][1]["版本"], 2)
        self.assertFalse(any(lesson[key] for key in ("worked","failed","tried","uncertain","boundaries")))
        self.assertNotIn("内部审阅意见", str(result))
        self.assertNotIn("未审标签", str(result))

    def test_distinct_trials_keep_positive_negative_and_unknown_separate(self):
        other = "第三次试算暂未得到足以判断是否收敛的结果。"
        row2 = dict(id="M2", version=1, claim=other, refs=[ref(other, "试算乙")])
        rows = [self.row, row2]
        before = deepcopy(rows)

        def model(prompt, payload):
            self.assertIn("不同试验", prompt)
            self.assertEqual(payload["本轮问题"], self.q)
            self.assertEqual(len(payload["判断"]), 2)
            for private in ("内部审阅意见", "未审标签", "与本轮无关", "试算乙"):
                self.assertNotIn(private, str(payload))
            return json.dumps(dict(分栏=[
                select(self.first, "做过什么"),
                select(self.first, "观察到无效"),
                select(self.first, "观察到无效"),
                select(self.second, "观察到有效", "Q2"),
                select(self.note, "条件", "Q3"),
                select(self.note, "适用边界", "Q3"),
                select(other, "结果未定", jid="J2")]))

        result = build_lessons(self.q, rows, model)
        self.assertEqual(before, rows)
        self.assertEqual(result["model_status"], "applied")
        a, b = result["lessons"]
        self.assertEqual([r["摘句"] for r in a["failed"]], [self.first])
        self.assertEqual([r["摘句"] for r in a["worked"]], [self.second])
        self.assertEqual(a["boundaries"], a["conditions"])
        self.assertEqual(len(a["conditions"]), 1)
        self.assertEqual(b["uncertain"][0]["材料编号"], "试算乙")
        self.assertFalse(a["uncertain"] or b["tried"] or b["failed"] or b["worked"])
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_no_partial_adoption_or_selective_quote_and_no_model_invented_fields(self):
        for bad in (select("达收敛要求。", "观察到有效"),
                    select(self.first, "观察到有效", "Q2"),
                    select(self.first, "观察到有效", jid="J2"),
                    select(self.first, "观察到有效"),
                    select(self.why, "观察到有效", "Q4"),
                    select(self.note, "做过什么", "Q3"),
                    dict(select(self.second, "观察到有效", "Q2"), 原因="编造"),
                    select(self.second, "推测", "Q2"), {}, None):
            with self.subTest(bad=bad):
                def model(*_):
                    return dict(分栏=[select(self.first, "观察到无效"), bad])
                result = build_lessons(self.q, [self.row], model)
                self.assertEqual(result["model_status"], "fallback")
                self.assertEqual(result["lessons"], build_lessons(self.q, [self.row])["lessons"])

    def test_invalid_rows_are_never_sent_and_permission_changes_are_not_swallowed(self):
        rows = [dict(self.row, id="hidden", visible=False), dict(self.row, id="draft", status="pending"),
                dict(self.row, id="invalid", refs=[]), self.row, self.row]
        stale = deepcopy(self.row)
        stale["id"] = "stale"
        stale["limits"][0]["refs"][0]["当前版本"] = 3
        rows.append(stale)
        result = build_lessons(self.q, rows, lambda *_: self.fail("空结果不应调用模型"))
        self.assertEqual(result["lessons"], [])

        def revoked(*_):
            raise PermissionError("权限变化")
        with self.assertRaises(PermissionError):
            build_lessons(self.q, [self.row], revoked)

    def test_transport_cannot_modify_evidence_and_errors_fall_back(self):
        def change(_, payload):
            q = payload["判断"][0]["原话"][0]
            q["摘句"] = "图省事编造一句。"
            return dict(分栏=[select(q["摘句"], "做过什么")])

        def timeout(*_):
            raise TimeoutError("连接超时")
        for model in (change, timeout, lambda *_: '{"分栏":[],"分栏":[]}'):
            reply = build_lessons(self.q, [self.row], model)
            self.assertEqual(reply["model_status"], "fallback")
            self.assertEqual(reply["lessons"][0]["quotes"][0]["摘句"], self.first)
