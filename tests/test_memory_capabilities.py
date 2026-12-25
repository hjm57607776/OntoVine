"""第五阶段任务授权。只用本地问答、历史样例回放和隔离库。"""
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import ACTIONS, TASKS, assess, matched_scope
from team_memory.memory_hub import MemoryHub
from team_memory.memory_recall import retrieve
from tests.test_memory_answer import card, flows, manual, studies


Q = "二维平行板的理想抛物线入口，截面均速如何换算？"


def ask(question, rows):
    found = retrieve(question, rows, mode="lexical")
    return dict(answer(question, found), truncated=found["truncated"])


class CapabilityTests(unittest.TestCase):
    def test_role_task_and_action_are_separate(self):
        cases = {
            "qa": ("离线导出 CSV 有哪些限制？", [manual()]),
            "calculation": (Q, flows()),
            "research": ("快充与电池循环寿命的关系如何？", studies()),
        }
        for task, (question, rows) in cases.items():
            result = ask(question, rows)
            before = deepcopy(result)
            self.assertEqual(result["status"], "answered")
            scope = matched_scope(question, result)
            for role, action in product(("member", "newcomer", "visitor"), ACTIONS):
                with self.subTest(role=role, task=task, action=action):
                    decision = assess(role, task, action, result, authorized=True, scope_id=scope)
                    allowed = ((action == "read" and role in ("member", "newcomer"))
                               or (action == "advise" and role == "member"))
                    self.assertIs(decision["allowed"], allowed)
                    self.assertIs(decision["executed"], False)
                    if not allowed:
                        self.assertEqual(decision["used_ids"], [])
                        self.assertNotIn(result["used_ids"][0], str(decision))
            self.assertEqual(before, result)

    def test_caller_and_model_fields_do_not_grant_or_request_execution(self):
        result = ask(Q, flows())
        result.update(authorized=True, role="member", scope_id="M-31", executed=True,
                      interpretation={"authorized": True, "role": "member"})
        for grant in (False, "yes", 1, None):
            self.assertFalse(assess("member", "calculation", "advise", result,
                                    authorized=grant, scope_id="M-31")["allowed"])
        self.assertFalse(assess("member", "calculation", "advise", result, authorized=True)["allowed"])
        with patch("subprocess.Popen", side_effect=AssertionError("不应启动外部进程")) as run:
            for task in TASKS:
                outcome = assess("member", task, "execute", result, authorized=True, scope_id="M-31")
                self.assertEqual(outcome["code"], "executor_unavailable")
                self.assertFalse(outcome["executed"] or outcome["allowed"])
            run.assert_not_called()

    def test_partial_answers_are_for_reference_only(self):
        partial = ask("峰值怎样换算均速？", flows())
        self.assertEqual(partial["status"], "clarify")
        for result in (partial, dict(ask(Q, flows()), truncated=True)):
            self.assertIsNone(matched_scope(Q, result))
            read = assess("newcomer", "calculation", "read", result)
            self.assertTrue(read["allowed"])
            self.assertEqual(read["code"], "reference_only")
            self.assertFalse(assess("member", "calculation", "advise", result, authorized=True,
                                    scope_id="M-31")["allowed"])

    def test_scope_must_match_an_applicable_branch_not_just_an_answer(self):
        compare = "比较两种工况下中心峰值与截面均速的换算方法"
        result = ask(compare, flows())
        self.assertEqual(result["status"], "answered")
        for text in (compare, "M-31", "不是" + Q, "排除" + Q, Q + "轴对称圆管的理想抛物线入口又怎样？"):
            self.assertIsNone(matched_scope(text, result))
        valid = ask(Q, flows())
        self.assertEqual(matched_scope(Q, valid), "M-31")
        self.assertFalse(assess("member", "calculation", "advise", valid, authorized=True,
                                scope_id="已撤回")["allowed"])
        self.assertEqual(assess("member", "calculation", "advise", valid, authorized=True,
                                scope_id=matched_scope(Q, valid))["used_ids"], ["M-31"])
        question = "单仓整箱出货，运输成本怎么换算？"
        other = ask(question, [card("C-1", "运输成本怎么换算？", "单仓整箱出货，运输成本为原价的 1/2。",
                                    "清单", "报价第5行")])
        self.assertEqual(matched_scope(question, other), "C-1")

    def test_incomplete_or_conflicting_citations_are_not_authorization(self):
        result = ask("离线导出 CSV 有哪些限制？", [manual()])
        for mutation in (dict(位置=""), dict(摘句=None), dict(材料编号=""), dict(版本=True),
                         dict(版本="2"), dict(version=5), dict(id="其他判断"), dict(kind="suggestion")):
            invalid = deepcopy(result)
            invalid["citations"][1].update(mutation)
            self.assertFalse(assess("member", "qa", "advise", invalid, authorized=True)["allowed"])
        for invalid in (None, {}, dict(result, used_ids=[]), dict(result, citations=[]),
                        dict(result, status="no_evidence"), dict(result, used_ids=["M-13", "不存在"])):
            self.assertFalse(assess("member", "qa", "read", invalid)["allowed"])
        for request in (("unknown", "qa", "read"), ("member", "other", "read"),
                        ("member", "research", "launch")):
            self.assertFalse(assess(*request, result, authorized=True)["allowed"])

    def test_hub_rechecks_after_source_suspension(self):
        with TemporaryDirectory() as directory:
            hub = MemoryHub(Path(directory) / "library.sqlite3", "member")

            def call(action, **values):
                return hub.route(action, dict(space="demo", **values))

            call("form", case="2")
            for row in call("state")["pending"]:
                call("decide", id=row["id"], decision="accept", checked=True)
            current = call("ask", question=Q, mode="lexical")
            ident = matched_scope(Q, current)
            self.assertTrue(assess("member", "calculation", "advise", current, authorized=True,
                                   scope_id=ident)["allowed"])
            source = next(r["材料编号"] for r in current["citations"] if r["id"] == ident)
            change = dict(target=source, reason="样例来源暂缓查用")
            event = call("apply", **change, checked=True, token=call("preview", **change)["token"])
            latest = call("ask", question=Q, mode="lexical")
            self.assertNotIn(ident, latest["used_ids"])
            self.assertFalse(assess("member", "calculation", "advise", latest, authorized=True,
                                    scope_id=ident)["allowed"])
            call("restore", event=event["event"], checked=True)
            self.assertEqual(matched_scope(Q, call("ask", question=Q, mode="lexical")), ident)
