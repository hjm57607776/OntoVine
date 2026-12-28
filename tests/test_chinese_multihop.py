"""中文与中英混合提问的受控图路径，使用本机检索和替代选材器。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from team_memory.memory_answer import answer
from team_memory.memory_followup import followup
from team_memory.memory_recall import retrieve
from team_memory.memory_synthesis import interpret
from tests.test_graph_recall import Trials


def select(*ids):
    return Mock(return_value=dict(status="answered" if ids else "no_evidence", selected=list(ids)))


class ChineseMultiHop(unittest.TestCase):
    question = "青山泵站最终通向哪个出口？"

    def setUp(self):
        # 只固定向量排序。仍经由真实的已核图、路径、专题分组与查阅代码。
        self.enterContext(patch("team_memory.memory_recall._vectors", return_value={}))
        self.store = Trials()
        self.store.relation("L", "连接", "H", "H")
        self.link("a", "青山泵站", "东风接头")
        self.link("b", "东风接头", "红星管道")
        self.link("c", "红星管道", "北溪出口")
        self.link("z", "大河泵站", "青林出口")

    def link(self, key, a, b, polarity="肯定"):
        s = self.store
        s.add(key, "管线记录", f"{a}{'不' if polarity == '否定' else ''}连接至{b}。",
              kind="说法", 主语=s.label("H"), 宾语=s.label("H"), 关系="连接",
              限定=f"主语实例：{a}；宾语实例：{b}", 极性=polarity)

    def page(self, question=None, limit=6):
        rows, graph = self.store.project()
        return retrieve(question or self.question, rows, graph=graph, limit=limit)

    def test_bridge_and_last_hop_reach_selection_and_audit_without_unrelated_branch(self):
        page = self.page()
        self.assertIn("z", [r["id"] for r in page["hits"]])
        before = deepcopy(page)
        model = select(1, 2, 3)
        result = answer(self.question, page, model=model)
        self.assertEqual([c["claim"] for c in model.call_args.args[1]["candidates"]],
                         [self.store.rows[k]["claim"] for k in "abc"])
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["used_ids"], ["a", "b", "c"])
        self.assertEqual(page, before)
        writer = Mock(return_value=dict(sentences=[dict(text="北溪出口", refs=[1, 2, 3])]))
        audit = Mock(return_value=dict(verdicts=[dict(i=1, supported=True)]))
        result = interpret(self.question, result, writer, verify=audit, hits=page)
        self.assertEqual(result["state"], "shown")
        self.assertEqual(len(audit.call_args.args[1]["draft"][0]["paths"][0]), 3)

    def test_unrelated_graph_does_not_suppress_direct_answers(self):
        self.store.add("leader", "负责人", "青山泵站的负责人是张三。")
        self.store.add("city", "位置", "青山泵站位于南京市。")
        for q, key in [("青山泵站的负责人是谁？", "leader"), ("青山泵站位于哪个城市？", "city")]:
            with self.subTest(question=q):
                def direct(system, payload):
                    chosen = [h["n"] for h in payload["candidates"]
                              if h["claim"] == self.store.rows[key]["claim"]]
                    return dict(status="answered" if chosen else "no_evidence", selected=chosen)
                result = answer(q, self.page(q), model=direct)
                self.assertEqual(result["used_ids"], [key])

    def test_empty_page_and_single_hop_keep_regular_selection(self):
        model = select()
        self.assertEqual(answer(self.question, {}, model=model)["status"], "no_evidence")
        model.assert_not_called()
        page = self.page(limit=1)
        self.assertEqual(answer(self.question, page, model=select(1))["status"], "clarify")

    def test_truncated_bridge_is_not_itself_the_requested_endpoint(self):
        page = self.page(limit=2)
        result = answer(self.question, page, model=select(1, 2))
        self.assertEqual(result["status"], "clarify")
        self.assertTrue(result["truncated"])
        page = self.page(limit=3)
        result = answer(self.question, page, model=select(1, 2, 3))
        self.assertEqual(result["status"], "answered")
        self.assertTrue(result["truncated"])

    def test_truncated_chain_cannot_use_single_fact_exception_for_where(self):
        question = "青山泵站的下游出口在哪里？"
        for limit, status in [(2, "clarify"), (3, "answered")]:
            with self.subTest(limit=limit):
                page = self.page(question, limit=limit)
                self.assertTrue(page["truncated"])
                result = answer(question, page, model=select(*range(1, limit + 1)))
                self.assertEqual(result["status"], status)

    def test_mixed_language_and_reverse_lookup(self):
        self.link("u", "Rotor Alpha", "Junction Blue")
        self.link("v", "Junction Blue", "Outlet Gamma")
        for q, keys in [("Rotor Alpha 最终通向哪个出口？", ["u", "v"]),
                        ("Outlet Gamma 上游是哪个转子？", ["v", "u"])]:
            with self.subTest(q=q):
                page = self.page(q)
                result = answer(q, page, model=select(1, 2))
                self.assertEqual(result["used_ids"], keys)
                self.assertEqual(result["citations"][0]["摘句"], self.store.rows[keys[0]]["claim"])

    def test_model_identifier_does_not_bypass_units_or_versions(self):
        self.link("u", "Rotor-32", "Junction Blue")
        self.link("v", "Junction Blue", "Outlet Gamma")
        q = "Rotor-32 通向哪个出口？"
        self.assertEqual(answer(q, self.page(q), model=select(1, 2))["used_ids"], ["u", "v"])
        for q in ("Rotor-32 在 12 Hz 时通向哪个出口？", "Rotor-32 在第 3 版通向哪个出口？"):
            model = select(1, 2)
            self.assertNotEqual(answer(q, self.page(q), model=model)["status"], "answered")
            self.assertNotIn("Outlet Gamma", str(model.call_args))

    def test_missing_bridge_or_start_cannot_be_selected_as_a_complete_answer(self):
        for choice in ((3,), (1, 3), (2, 3)):
            result = answer(self.question, self.page(), model=select(*choice))
            self.assertEqual(result["status"], "no_evidence")
            self.assertFalse(result["citations"])

    def test_stale_or_missing_bridge_cannot_lend_its_endpoint(self):
        for change in ("missing", "unreadable", "stale", "quote", "reversed"):
            with self.subTest(change=change):
                page = self.page()
                hits = {h["id"]: h for h in page["hits"]}
                if change == "missing":
                    page["hits"].remove(hits["b"])
                elif change == "unreadable":
                    hits["b"]["refs"][0]["可读"] = False
                elif change == "stale":
                    hits["b"]["refs"][0]["当前版本"] = 2
                elif change == "quote":
                    hits["b"]["refs"][0]["摘句"] = "这段原话没有对应端点。"
                else:
                    hits["c"]["instance_path"][1]["forward"] = False
                model = select()
                answer(self.question, page, model=model)
                self.assertNotIn("北溪出口", str(model.call_args))

    def test_negative_sibling_is_not_a_bridge_and_must_be_compared(self):
        self.link("negative", "东风接头", "新河管道", polarity="否定")
        self.link("beyond", "新河管道", "西湖出口")
        model = select(1, 2, 3)
        result = answer(self.question, self.page(), model=model)
        self.assertIn("不连接至新河管道", str(model.call_args))
        self.assertNotIn("西湖出口", str(model.call_args))
        self.assertEqual(result["status"], "clarify")

    def test_hard_conditions_and_local_fallback_do_not_widen(self):
        for prefix in ("最新版本的", "不经东风接头的", "在 3 MPa 时", "仅限工况甲时", "2026年"):
            q = prefix + self.question
            model = select()
            answer(q, self.page(q), model=model)
            self.assertNotIn("东风接头连接至红星管道", str(model.call_args))
        page = self.page()
        plain = answer(self.question, page)
        fallback = answer(self.question, page, model=Mock(side_effect=ValueError()))
        self.assertEqual(fallback["model_status"], "fallback")
        self.assertEqual(fallback["used_ids"], plain["used_ids"])
        self.assertNotIn("b", plain["used_ids"])

    def test_supplement_can_extend_but_not_skip_an_anchored_path(self):
        rows, graph = self.store.project()
        page = self.page(limit=2)
        first = answer(self.question, page, model=select())
        for chosen, state in [((1, 2, 3), "applied"), ((1, 3), "unresolved")]:
            result, _, trace = followup(
                self.question, first, page, rows, graph=graph, limit=2, choose=select(*chosen),
                plan=Mock(return_value=dict(query="红星管道", keep=[1, 2])))
            self.assertEqual(trace["state"], state)
            if state == "applied":
                self.assertEqual(result["used_ids"], ["a", "b", "c"])
