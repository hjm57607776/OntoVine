"""三份虚构样本的已审视图替身。只用本地关键词和回调，不读取真实库或联网。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_recall import retrieve


def atom(claim, source, position):
    return dict(claim=claim, refs=[dict(材料编号=source, 版本=2, 位置=position, 摘句=claim)])


def card(key, question, claim, source, position):
    return dict(id=key, version=4, question=question, **atom(claim, source, position),
                concepts=[], limits=[], explanations=[])


def manual():
    row = card("M-13", "离线导出功能有哪些限制？", "产品 2.2 版支持离线导出 CSV。", "产品手册", "第 3 页")
    row["limits"].append(atom("产品 2.2 版离线导出 CSV 限本地已有记录。", "产品手册", "第 3 页脚注"))
    return row


def studies():
    topic = "快充与电池循环寿命的关系如何？"
    a = card("M-21", topic, "在试验甲中，快充组比对照组更早达到预设容量阈值。", "甲", "第 4 页表 1")
    b = card("M-22", topic, "试验乙也观察到快充组更早达到同一预设容量阈值。", "乙", "第 5 页表 3")
    b["limits"].append(atom("试验乙的两组在试验前的储存温度不同。", "乙", "第 5 页表 3 表注"))
    c = card("M-23", topic, "试验丙在恒温下，前 100 次循环中两组容量保持率差异未达统计显著。", "丙", "第 6 页表 2")
    c["limits"].append(atom("试验丙没有跟踪至寿命终点。", "丙", "第 6 页表 2 表注"))
    return [a, b, c]


def flows():
    topic = "给定理想抛物线剖面，中心峰值怎样换算为截面均速？"
    a = card("M-31", topic, "二维平行板的理想抛物线入口，截面均速为中心峰值的 2/3。", "平行板", "推导 1")
    b = card("M-32", topic, "轴对称圆管的理想抛物线入口，截面均速为中心峰值的 1/2。", "圆管", "推导 2")
    b["explanations"].append(atom("轴对称圆管求截面均速时，越靠外的等宽圆环面积越大，权重也越大。",
                                  "圆管", "推导 2 注"))
    return [a, b]


class Evidence(unittest.TestCase):
    def test_quote_for_each_sentence_and_attached_footnote(self):
        q = "断了网能把全部记录弄成 CSV 吗？"
        r = answer(q, retrieve(q, [manual()], mode="lexical"))
        self.assertEqual(r["status"], "answered")
        self.assertEqual(r["used_ids"], ["M-13"])
        self.assertIn("限本地已有记录。[2]", r["answer"])
        self.assertIn("不能", r["answer"])
        for n, c in enumerate(r["citations"], 1):
            self.assertIn(c["claim"] + f"[{n}]", r["answer"])
            self.assertEqual((c["n"], c["id"], c["version"], c["版本"]), (n, "M-13", 4, 2))
            self.assertEqual(c["材料编号"], "产品手册")
        self.assertEqual(r["citations"][1]["位置"], "第 3 页脚注")
        self.assertEqual(r["citations"][1]["摘句"], manual()["limits"][0]["claim"])

    def test_separate_quotes_for_one_claim_and_independent_result(self):
        row = manual()
        row["refs"].append(dict(材料编号="修订", 版本="v2b", 位置="附录", 摘句="离线支持 CSV。"))
        r = answer("离线导出", [row])
        self.assertIn("[1][2]", r["answer"])
        self.assertEqual([x["kind"] for x in r["citations"]], ["claim", "claim", "limit"])
        self.assertEqual(r["citations"][1]["版本"], "v2b")
        r["citations"][1]["位置"] = "已改"
        self.assertEqual(row["refs"][1]["位置"], "附录")

    def test_observations_and_negative_result_are_not_merged(self):
        r = answer("论文能证明快充一定会让电池寿命缩短吗？", studies())
        self.assertEqual(r["status"], "answered")
        self.assertEqual([c["材料编号"] for c in r["citations"]], ["甲", "乙", "乙", "丙", "丙"])
        for phrase in ("不能", "储存温度不同", "前 100 次循环", "未达统计显著", "没有跟踪至寿命终点"):
            self.assertIn(phrase, r["answer"])
        self.assertNotIn("没有差异", r["answer"])

    def test_two_factors_ambiguous_if_geometry_or_profile_unknown(self):
        for q in ("哪一个能把中心峰值折成均速？", "轴对称圆管入口如何换算？",
                  "非轴对称圆管的理想抛物线入口怎么算？", "不是轴对称圆管的理想抛物线入口，怎么算？"):
            with self.subTest(q=q):
                r = answer(q, flows())
                self.assertEqual(r["status"], "clarify")
                self.assertIn("二维平行板", r["answer"])
                self.assertIn("轴对称圆管", r["answer"])
                self.assertIn("仅供对照", r["answer"])
                self.assertEqual(r["citations"][-1]["kind"], "explanation")

    def test_explicit_conditions_first_and_comparison_keeps_both(self):
        r = answer("轴对称圆管，理想抛物线入口，截面均速怎么算？", flows())
        self.assertEqual((r["status"], r["used_ids"]), ("answered", ["M-32", "M-31"]))
        self.assertLess(r["answer"].index("1/2"), r["answer"].index("2/3"))
        self.assertEqual(r["citations"][1]["位置"], "推导 2 注")
        comparison = answer("不同工况下，中心峰值分别怎样换算？", flows())
        self.assertEqual(comparison["status"], "answered")
        self.assertEqual(len(comparison["used_ids"]), 2)

    def test_identifier_lookup_does_not_assume_a_new_calculation(self):
        q = "m-32"
        r = answer(q, retrieve(q, flows(), mode="lexical"))
        self.assertEqual((r["status"], r["used_ids"]), ("answered", ["M-32"]))
        self.assertNotIn("平行板", r["answer"])

    def test_empty_or_unrelated_questions_do_not_invoke_model(self):
        choose = Mock()
        self.assertEqual(answer("  ", [manual()], model=choose)["status"], "clarify")
        for q, rows in (("班车如何预约？", [manual()]), ("CSV", []), ("具体电压是多少？", studies())):
            r = answer(q, rows, model=choose)
            self.assertEqual((r["status"], r["used_ids"], r["citations"]), ("no_evidence", [], []))
        choose.assert_not_called()

    def test_neighbor_missing_the_requested_attribute_cannot_answer(self):
        for q in ("能导出 Excel 吗？", "3.0 版能导出 CSV 吗？", "离线导出 CSV 有多快？",
                  "版本3.5的离线导出范围？", "离线导出多少钱？"):
            with self.subTest(q=q):
                hit = dict(manual(), match="语义·主句", matched_parts=[q.rstrip("？")])
                self.assertEqual(answer(q, [hit])["status"], "no_evidence")

    def test_title_and_semantic_neighbor_do_not_supply_an_event(self):
        q = "快充会不会引起自燃"
        row = dict(studies()[0], question=q, concepts=["自燃"], direct=True,
                   match="语义·题名", matched_parts=[q])
        choose = Mock()
        self.assertEqual(answer(q, [row], model=choose)["status"], "no_evidence")
        self.assertEqual(answer("电池会起火吗？", studies(), model=choose)["status"], "no_evidence")
        choose.assert_not_called()

    def test_an_indirect_peer_cannot_answer_without_the_direct_hit(self):
        q = "快充试验"
        a, b, c = studies()
        peers = [dict(row, direct=False, match="同题对照", matched_parts=[q]) for row in (b, c)]
        self.assertEqual(answer(q, peers)["status"], "no_evidence")
        self.assertEqual(len(answer(q, [dict(a, direct=True), *peers])["used_ids"]), 3)

    def test_nonstandard_question_uses_local_semantic_hit(self):
        q = "断网了能把表格弄出来吗"
        row = dict(manual(), match="语义·限制", direct=True, matched_parts=[q])
        r = answer(q, [row])
        self.assertEqual(r["status"], "answered")
        self.assertIn("本地已有记录", r["answer"])
        self.assertEqual(answer("另一件事", [row])["status"], "no_evidence")

    def test_pending_and_broken_source_cannot_be_used(self):
        choose = Mock()
        for field in ("材料编号", "位置", "摘句", "版本"):
            hit = manual()
            del hit["limits"][0]["refs"][0][field]
            self.assertEqual(answer("离线导出", [hit], model=choose)["status"], "no_evidence")
        for field in (dict(status="pending"), dict(可读=False), dict(limits=None),
                      dict(version=True), dict(refs=[])):
            self.assertEqual(answer("离线导出", [dict(manual(), **field)], model=choose)["status"],
                             "no_evidence")
        choose.assert_not_called()

    def test_repeated_id_never_blends_versions(self):
        row = manual()
        self.assertEqual(len(answer("CSV", [row, deepcopy(row)])["citations"]), 2)
        self.assertEqual(answer("CSV", [row, dict(row, version=9)])["status"], "no_evidence")

    def test_multiple_questions_answered_or_partial(self):
        q = "电池快充与寿命有什么关系？另一个问题，离线导出 CSV 有什么限制？"
        hits = retrieve(q, [manual(), *studies()], mode="lexical")
        r = answer(q, hits)
        self.assertEqual(r["status"], "answered")
        self.assertEqual(len(r["citations"]), 7)
        self.assertEqual({*r["used_ids"]}, {"M-13", "M-21", "M-22", "M-23"})
        for row in (retrieve(q, [manual()], mode="lexical"),
                    retrieve(q, [manual(), *studies()], mode="lexical", limit=2)):
            partial = answer(q, row)
            self.assertEqual(partial["status"], "clarify")
            self.assertIn("部分依据", partial["answer"])
            self.assertIn("本地已有记录", partial["answer"])


class Selection(unittest.TestCase):
    def test_callback_cannot_rewrite_or_drop_limit_or_access_metadata(self):
        row = manual()
        row.update(secret="绝不返回", review_notes=["权限组"], match="内部解释")
        row["refs"][0]["批注"] = "保密"
        before = deepcopy(row)
        def choose(system, payload):
            self.assertIn("selected", system)
            self.assertEqual(set(payload), {"question", "candidates"})
            candidate = payload["candidates"][0]
            self.assertEqual(set(candidate), {"n", "question", "claim", "limits", "explanations"})
            self.assertNotRegex(str(payload), "绝不返回|权限组|内部解释|保密|M-13|产品手册")
            candidate["limits"].clear()
            candidate["claim"] = "允许任意范围。"
            return {"status": "answered", "selected": [1]}
        r = answer("CSV", [row], model=choose)
        self.assertEqual(r["model_status"], "applied")
        self.assertEqual(row, before)
        self.assertNotRegex(str(r), "允许任意|绝不返回|权限组|内部解释|保密")
        self.assertIn("限本地已有记录", r["answer"])

    def test_reorder_but_restore_same_question_counterexamples(self):
        rows = studies()
        rows[2]["question"] = "快充 与电池循环寿命的关系如何?"
        choose = Mock(return_value='{"status":"answered","selected":[2]}')
        r = answer("快充试验", rows, model=choose)
        self.assertEqual(r["used_ids"], ["M-22", "M-21", "M-23"])
        self.assertEqual(len(r["citations"]), 5)
        self.assertIn("未达统计显著", r["answer"])
        self.assertEqual(choose.call_count, 1)

    def test_callback_cannot_resolve_missing_conditions_or_missing_part(self):
        choose = Mock(return_value={"status": "answered", "selected": [1]})
        r = answer("中心峰值怎样换算？", flows(), model=choose)
        self.assertEqual((r["status"], len(r["used_ids"])), ("clarify", 2))
        r = answer("电池循环寿命？离线导出？", [*studies(), manual()], model=choose)
        self.assertEqual(r["status"], "clarify")
        self.assertNotIn("M-13", r["used_ids"])

    def test_model_can_defer_or_abstain_without_free_text(self):
        for status in ("clarify", "no_evidence"):
            choose = Mock(return_value={"status": status, "selected": []})
            r = answer("CSV", [manual()], model=choose)
            self.assertEqual((r["status"], r["citations"], r["used_ids"]), (status, [], []))
            self.assertNotIn("产品手册", str(r))

    def test_malformed_reply_not_echoed_and_falls_back_to_local_statements(self):
        for response in ({"status": "answered", "selected": [1], "answer": "伪造回复"},
                         '{"status":"answered","selected":[8],"selected":[1]}',
                         {"status": "no_evidence", "selected": [1]},
                         *({"status": "answered", "selected": x} for x in
                           ([True], [0], [-1], [2], [1.0], ["M-13"], [1, 1], [], None))):
            r = answer("CSV", [manual()], model=Mock(return_value=response))
            self.assertEqual(r["model_status"], "fallback")
            self.assertNotIn("伪造回复", str(r))
            self.assertIn("限本地已有记录", r["answer"])

    def test_callback_error_text_is_private(self):
        r = answer("CSV", [manual()], model=Mock(side_effect=RuntimeError("私有地址与密钥")))
        self.assertEqual(r["model_status"], "fallback")
        self.assertNotIn("私有", str(r))
        self.assertEqual(r["answer"], answer("CSV", [manual()])["answer"])
