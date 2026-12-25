"""图召回离线验证。材料均为合成，包含独立提问、来源、已核关系与干扰项。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from team_memory.memory_graph import build_graph
from team_memory.memory_graph_recall import expand, rrf
from team_memory.memory_recall import retrieve


class Trials:
    """Reproduce the output schema of a reviewed taxonomy and a visible store."""
    def __init__(self):
        self.rows = {}
        self.taxonomy = dict(classes=[], relations=[], active=[])
        for code, label in (("D", "剪切应力偏差"), ("H", "首层网格高度"),
                            ("R", "计算用时"), ("M", "网格设置")):
            parent = "M" if code == "H" else ""
            self.taxonomy["classes"].append(dict(编号=code, 名称=label, 上位=parent, 含义=label+"的定义"))
            self.add(code, "术语说明"+code, label+"的定义", kind="概念", 名称=label,
                     上位="网格设置" if parent else "", 含义=label+"的定义")
        self.relation("P", "排查时试调", "D", "H")
        self.relation("T", "计时考察", "R", "H")

    def relation(self, key, name, start, end):
        self.taxonomy["relations"].append(dict(编号=key, 名称=name, 起点=start, 终点=end))
        self.add(key, "术语说明"+key, name+"的定义", kind="关系", 名称=name,
                 起点=self.label(start), 终点=self.label(end))

    def label(self, key):
        return next(c["名称"] for c in self.taxonomy["classes"] if c["编号"] == key)

    def add(self, key, question, claim, *, kind=None, condition="", **body):
        ref = dict(材料编号="会话"+key, 版本=1, 位置="试验正文", 摘句=claim)
        limits = [dict(claim=condition, refs=[dict(ref, 位置="试验范围", 摘句=condition)])] if condition else []
        self.rows[key] = dict(id=key, claim=claim, question=question, version=1, refs=[ref],
                              limits=limits, explanations=[])
        if kind:
            self.taxonomy["active"].append(dict(id=key, kind=kind, candidate=dict(依据=["a"], **body),
                used_ids=[key], evidence=[dict(编号="a", 版本=1, 来源=dict(材料编号="会话"+key, 版本=1),
                                            原话依据=[deepcopy(ref)])]))

    def trial(self, key, claim, *, batch="F8", side="D", polarity="肯定", guard=""):
        # These claims report the outcome of a past intervention. A failed
        # intervention can still be a positive assertion that it was tried.
        self.add(key, "第"+key+"次试算记录", claim, kind="说法", 主语=self.label(side),
                 关系="排查时试调" if side == "D" else "计时考察", 宾语=self.label("H"),
                 极性=polarity, 限定="批次 "+batch, condition=guard)

    def project(self):
        rows = list(self.rows.values())
        return rows, build_graph(rows, self.taxonomy)


class TrialRetrieval(unittest.TestCase):
    question = "批次 F8，剪切应力偏差怎么查？"

    def setUp(self):
        self.source = t = Trials()
        t.trial("甲", "减小首层网格高度，摩阻相对误差从 9% 降至 4%。", guard="贴壁解析方案。")
        t.trial("乙", "减小首层网格高度，摩阻相对误差仍为 10%，未改善。", guard="使用壁面函数。")
        t.trial("丙", "减小首层网格高度，摩阻相对误差从 3% 降至 1%。", batch="F9")
        t.trial("丁", "调整首层网格高度，单步耗时增加。", side="R")
        t.add("旁", "机房用电", "网格设置检查后，记录耗电量。")

    def test_authorized_backlinks_without_composing_an_answer(self):
        rows, graph = self.source.project()
        before = deepcopy((rows, graph))
        result = expand(self.question, rows, graph, ["D"], limit=6)
        self.assertEqual(result["ids"][:3], ["D", "甲", "乙"])
        self.assertFalse(set(result["ids"]) & {"丙", "丁", "旁", "R"})
        for key, guard in (("甲", "贴壁解析"), ("乙", "壁面函数")):
            path = result["paths"][key][0]
            self.assertIn("批次 F8", path)
            self.assertIn(guard, path)
            self.assertIn("排查时试调", path)
            self.assertIn("依据 " + key, path)
            self.assertIn("会话"+key, graph["statements"][key]["refs"][0]["材料编号"])
        self.assertNotIn("claim", result)
        self.assertEqual(before, (rows, graph))
        self.assertEqual(result, json.loads(json.dumps(result)))

    def test_host_graph_ablation_identical_query_no_external_model(self):
        rows, graph = self.source.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            off = retrieve(self.question, rows, limit=5)
            on = retrieve(self.question, rows, limit=5, graph=graph)
        self.assertEqual([r["id"] for r in off["hits"]], ["D"])
        self.assertEqual([r["id"] for r in on["hits"]][:3], ["D", "甲", "乙"])
        self.assertFalse({r["id"] for r in on["hits"]} & {"丙", "丁", "旁", "R"})
        for hit in on["hits"]:
            if hit["id"] in {"甲", "乙"}:
                self.assertFalse(hit["direct"])
                self.assertTrue(hit["via_graph"])
                self.assertEqual(hit["refs"], self.source.rows[hit["id"]]["refs"])
                self.assertEqual(hit["limits"], self.source.rows[hit["id"]]["limits"])

    def test_stale_support_even_when_not_the_result(self):
        rows, graph = self.source.project()
        for change in ("撤回", "版本", "同版改句", "限制失效", "新增"):
            pool = {r["id"]: r for r in deepcopy(rows)}
            if change == "撤回":
                del pool["P"]
            elif change == "版本":
                pool["H"]["version"] += 1
            elif change == "同版改句":
                pool["甲"]["claim"] += "修正"
            elif change == "限制失效":
                pool["乙"]["limits"][0]["refs"][0]["有效"] = False
            else:
                pool["新增"] = dict(pool["P"], id="新增")
            with self.subTest(change):
                self.assertEqual(expand(self.question, list(pool.values()), graph, ["D"]),
                                 dict(ids=["D"], paths={}, added=[], truncated=False))

    def test_negative_relation_cannot_be_used_as_a_positive_or_a_seed(self):
        self.source.trial("戊", "未尝试改变首层网格高度。", polarity="否定", guard="试验取消。")
        rows, graph = self.source.project()
        self.assertNotIn("戊", expand(self.question, rows, graph, [])["ids"])
        self.assertEqual(expand("那次做过吗", rows, graph, ["戊"])["ids"], ["戊"])

    def test_corrected_permission_rebuild_removes_only_the_revoked_record(self):
        del self.source.rows["乙"]
        rows, graph = self.source.project()
        result = expand(self.question, rows, graph, ["D"])
        self.assertIn("甲", result["ids"])
        self.assertNotIn("乙", json.dumps(result, ensure_ascii=False))

    def test_trial_is_not_its_own_second_witness_for_other_topics(self):
        rows, graph = self.source.project()
        result = expand(self.question, rows, graph, ["甲"])
        self.assertIn("乙", result["ids"])
        self.assertFalse(set(result["ids"]) & {"丙", "丁", "旁", "R"})

class BoundedTraversal(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=k, question="", claim="记录" + k) for k in
                     ("direct", "noise", "e1", "e2", "e3", "answer", "sibling")]
        self.graph = dict(nodes=[
            dict(id="p", label="检验方法"),
            dict(id="x", label="弯管取样", aliases=["BEND"], parent="p",
                 scoped_aliases=[dict(term="XT", scope="车间甲")]),
            dict(id="y", label="测量截面"),
            dict(id="z", label="法向通量"),
            dict(id="other", label="其他方法", parent="p")],
            edges=[dict(id="xy", source="x", target="y", relation="选用", polarity="肯定",
                        limits="v2.1", ids=["e1"]),
                   dict(id="yz", source="y", target="z", relation="统计", polarity="肯定",
                        limits="v2.1", ids=["e2"])],
            bindings=dict(direct=["x"], noise=["other"], answer=["z"],
                          e1=["x", "y"], e2=["y", "z"], sibling=["p"]))

    def result(self, question="弯管取样", seeds=(), **kwargs):
        return expand(question, self.rows, self.graph, seeds, **kwargs)

    def test_two_hop_route_from_plain_language_hit(self):
        q = "这个弯度下在哪儿取数据"
        self.assertEqual(self.result(q)["ids"], [])
        a = self.result(q, ["direct", "noise"])
        self.assertEqual(a["ids"], ["direct", "e1", "noise", "e2", "answer"])
        self.assertNotIn("answer", self.result(q, ["direct"], hops=1)["ids"])
        path, = a["paths"]["answer"]
        self.assertIn("弯管取样", path)
        self.assertIn("测量截面", path)
        self.assertIn("法向通量", path)
        self.assertIn("v2.1", path)
        self.assertNotIn("其他方法", path)
        self.assertNotIn("sibling", a["ids"])

    def test_reverse_path_keeps_original_direction(self):
        a = self.result("法向通量")
        self.assertIn("direct", a["ids"])
        self.assertIn("←选用", a["paths"]["direct"][0])
        self.assertNotIn("选用→", a["paths"]["direct"][0])

    def test_only_verified_unambiguous_terms_inside_scope(self):
        self.assertIn("answer", self.result("ＢＥＮＤ")["ids"])
        self.assertNotIn("answer", self.result("BENDER")["ids"])
        self.assertNotIn("answer", self.result("XT")["ids"])
        self.assertIn("answer", self.result("车间甲使用 XT")["ids"])
        self.graph["nodes"][-1]["aliases"] = ["BEND"]
        self.assertNotIn("answer", self.result("BEND")["ids"])

    def test_negative_pending_or_unknown_endpoint_edges_cannot_be_bridges(self):
        for change in (dict(polarity="否定"), dict(polarity="待核"), dict(ids=["撤回"]),
                       dict(ids=[]), dict(source="未确认")):
            with self.subTest(change):
                graph = deepcopy(self.graph)
                graph["edges"][1].update(change)
                self.assertNotIn("answer", expand("弯管取样", self.rows, graph, [])["ids"])

    def test_versions_checked_against_question_and_previous_edges(self):
        self.assertNotIn("e1", self.result("v3.0 的弯管取样")["ids"])
        self.graph["edges"][1]["limits"] = "v3.0"
        a = self.result()
        self.assertIn("e1", a["ids"])
        self.assertNotIn("e2", a["ids"])
        self.assertNotIn("answer", a["ids"])

    def test_incompatible_batch_on_last_claim(self):
        self.graph["edges"][1]["limits"] = "批次 C8"
        next(r for r in self.rows if r["id"] == "answer")["claim"] = "批次 C9 采用反向取值"
        self.assertNotIn("answer", self.result()["ids"])

    def test_same_predicate_positive_and_negative_requires_review(self):
        self.graph["edges"].append(dict(self.graph["edges"][1], id="contra", ids=["e3"], polarity="否定"))
        a = self.result()
        self.assertNotIn("answer", a["ids"])
        self.assertNotIn("e2", a["ids"])
        self.assertNotIn("e3", a["ids"])

    def test_categories_and_frequent_mentions_do_not_bridge(self):
        self.assertEqual(self.result("检验方法")["ids"], [])
        for i in range(100):
            k = f"other{i}"
            self.rows.append(dict(id=k, claim="高频文本"))
            self.graph["bindings"][k] = ["x"]
        a = self.result()
        self.assertTrue(a["truncated"])
        self.assertFalse(any(k.startswith("other") for k in a["ids"]))
        self.assertIn("answer", a["ids"])

    def test_cycles_caps_and_order(self):
        self.graph["edges"].append(dict(id="zx", source="z", target="x", relation="参照",
                                        polarity="肯定", limits="", ids=["e3"]))
        a = self.result(seeds=["noise", "noise", "撤回", "direct"], limit=3, hops=20)
        self.assertEqual(a["ids"][0], "noise")
        self.assertEqual(len(set(a["ids"])), 3)
        self.assertTrue(a["truncated"])
        self.assertEqual(self.result(limit=0)["ids"], [])
        self.assertEqual(self.result(seeds=["noise", "direct"], hops=0)["ids"], ["noise", "direct"])
        self.assertEqual(self.result("未命中", ["sibling", "direct"])["ids"], ["sibling", "direct"])
        self.assertEqual(self.result(seeds=["direct"], limit=1)["added"], [])

    def test_graphiti_rrf(self):
        keys, scores = rrf([["a", "b", "c"], ["b", "d"]])
        self.assertEqual(keys, ["b", "a", "d", "c"])
        self.assertEqual(scores, [1.5, 1.0, .5, 1/3])

    def test_path_prefers_source_title_to_long_id(self):
        seed, evidence = "M" + "1"*32, "M" + "2"*32
        self.rows += [dict(id=seed, question="如何取样", claim="说明"), dict(id=evidence, claim="实测")]
        self.graph["bindings"][seed] = ["x"]
        self.graph["edges"][0]["ids"] = [evidence]
        result = self.result("弯度数据怎么取", [seed])
        path = result["paths"][evidence][0]
        self.assertIn("如何取样", path)
        self.assertIn("完整依据见下", path)
        self.assertNotIn(seed, path)
        self.assertNotIn(evidence, path)


if __name__ == "__main__":
    unittest.main()
