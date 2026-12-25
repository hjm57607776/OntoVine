"""Offline contract checks, including cold start, historical prompts and retrieval limits."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from formation.ontology_candidates import select_fragment
from formation.organizer_ontology import propose_ontology
from team_memory.memory_hub import examples, replay, workflow
from tests.test_organizer_ontology import draft, incoming
from tests.test_memory_store import sources, extract


def category(key, label, parent="", **extra):
    return dict(编号=key, 名称=label, 上位=parent, 定义={label: "定义"}, 属性={}, 关系={}, 约束={}, **extra)


def sentence(subject, predicate, target, scope=""):
    plan = draft(subject, target)
    plan["关系"] = [dict(名称=predicate, 含义=predicate + "的定义", 起点=subject, 终点=target, 依据=["A1"])]
    plan["说法"] = [dict(主语=subject, 关系=predicate, 宾语=target, 限定=scope, 极性="肯定", 依据=["A1"])]
    return plan


class FragmentTests(unittest.TestCase):
    def test_cold_start_and_missing_models(self):
        empty = select_fragment("核对", [{"claim": "原子"}], embed=lambda _: self.fail("空库无需编码"))
        self.assertEqual(empty, dict(classes=[], relations=[], matches=[], truncated=False, warnings=[]))
        classes = [category("x", "壁距"), category("y", "首层厚度")]
        def unavailable(_):
            raise OSError("不得回显材料")
        result = select_fragment("哪一个量", [dict(陈述="壁距")], classes, limit=1, embed=unavailable)
        self.assertEqual(result["classes"], [classes[0]])
        self.assertTrue(result["warnings"])
        self.assertNotIn("不得回显材料", str(result))

    def test_symbols_and_explicit_bilingual_aliases_do_not_merge_quantities(self):
        book = [category("wall", "第一层中心壁距", 别名=["wall distance"]),
                category("dy", "首层厚度", 别名=["first layer thickness"]),
                category("y", "y"), category("yp", "无量纲壁面距离", 别名=["y+"])]
        for query, expected in [("测得 y⁺", "yp"), ("Wall distance", "wall"),
                                ("First layer thickness", "dy")]:
            with self.subTest(query=query):
                out = select_fragment("", [dict(claim=query)], book, embed=False, limit=1)
                self.assertEqual([c["编号"] for c in out["classes"]], [expected])
                self.assertIn("别名", out["matches"][0]["线索"])

    def test_shared_scoped_alias_preserves_both_candidates_even_at_one(self):
        classes = [category("k1", "电导率", 限定别名=[dict(原词="K", 范围="甲表")]),
                   category("k2", "渗透率", 限定别名=[dict(原词="K", 范围="乙表")])]
        result = select_fragment("", [dict(claim="查 K")], classes, limit=1, embed=False)
        self.assertEqual(result["classes"], classes)
        self.assertFalse(result["truncated"])
        self.assertTrue(all("同名待辨" in m["线索"] for m in result["matches"]))
        self.assertNotIn("别名", result["classes"][0])

    def test_definition_vector_hits_and_relation_endpoints_include_parents(self):
        classes = [category("noise", "风扇"), category("q", "物理量"), category("w", "壁距", "q"),
                   category("p", "无量纲壁面距离", "q")]
        rel = dict(编号="r", 名称="计算需要", 含义="求取起点时使用终点作为输入", 起点="p", 终点="w")
        def encode(text):
            return [1, 0] if "求取" in text or text == "参数怎么选" else [0, 1]
        result = select_fragment("", [dict(完整陈述="参数怎么选")], classes, [rel], limit=1, embed=encode)
        self.assertEqual(result["matches"][0]["语义相似度"], 1)
        self.assertEqual(result["relations"], [rel])
        self.assertEqual(result["classes"], classes[1:])
        self.assertTrue(result["truncated"])
        result["classes"][0]["定义"].clear()
        self.assertTrue(classes[1]["定义"])

    def test_inherited_relation_constraints_follow_only_declared_targets(self):
        base = category("d", "检测仪")
        base["关系"]["测量"] = "温度"
        target = category("t", "温度")
        target["关系"]["读数来自"] = "检测仪"
        classes = [base, target, category("k", "热电偶", "d"), category("x", "无关传感器", "d")]
        relation = dict(编号="m", 名称="测量", 起点="d", 终点="t")
        result = select_fragment("", [dict(claim="使用热电偶")], classes, [relation], limit=1, embed=False)
        self.assertEqual(result["classes"], classes[:3])
        self.assertEqual(result["relations"], [relation])

    def test_reject_hidden_rows_and_bad_endpoints_before_encoding(self):
        embed = Mock()
        good = category("ok", "可见")
        for classes, rels in [([dict(good, 可见=False)], []), ([good], [dict(编号="r", 名称="关系",
                                                                起点="ok", 终点="lost")])]:
            with self.assertRaises(ValueError):
                select_fragment("检查", [dict(陈述="原子")], classes, rels, embed=embed)
        embed.assert_not_called()


class OrganizerTests(unittest.TestCase):
    def test_04_to_local_05_model_once_and_unfiltered_collision_checks(self):
        classes = [category("metric", "物理量"), category("y", "壁距", "metric")]
        classes.extend(category("x" + str(n), "无关量" + str(n)) for n in range(36))
        data = incoming("壁距用于求解近壁参数。")
        plan = draft("壁距", "首层中心壁距")
        plan["概念"][1]["上位"] = "壁距"
        model = Mock(return_value=plan)
        out = propose_ontology(data, classes=classes, limit=1, embed=False, model=model)
        self.assertEqual(model.call_count, 1)
        payload = model.call_args.args[1]
        self.assertEqual(payload["已有类"], classes[:2])
        self.assertEqual(out["本体核验"]["候选检索"]["已有类数"], 38)
        self.assertTrue(out["本体核验"]["规模提醒"])
        self.assertIn("子类候选", out["本体提案"][1]["建模线索"])
        self.assertFalse(out["允许直接写入"])

    def test_explicit_difference_cannot_become_an_alias(self):
        data = incoming("计算 y⁺ 时，首层厚度不等于首层中心壁距。")
        plan = draft("首层中心壁距", "首层厚度")
        plan["别名"] = [dict(原词="首层厚度", 对应="首层中心壁距", 范围="通用", 依据=["A1"])]
        out = propose_ontology(data, model=Mock(return_value=plan))
        self.assertEqual([r["类型"] for r in out["本体提案"]], ["概念", "概念"])
        self.assertIn("明确区分", out["本体核验"]["隔离项"][0]["原因"])

    def test_relationship_definition_change_or_reversed_endpoint_is_held(self):
        data = incoming("圆管中，流量取决于压差。")
        plan = sentence("流量", "取决于", "压差", "圆管中")
        classes = [category("q", "流量"), category("p", "压差")]
        rel = dict(编号="r", 名称="取决于", 含义="取决于的定义", 起点="q", 终点="p")
        for record, valid in [(rel, True), (dict(rel, 含义="方向不同"), False),
                              (dict(rel, 起点="p", 终点="q"), False)]:
            out = propose_ontology(data, model=Mock(return_value=deepcopy(plan)), classes=classes, relations=[record])
            self.assertEqual(bool(out["本体核验"]["说法复核"]), valid)
            if valid:
                self.assertEqual(out["本体提案"][2]["候选"]["含义"], rel["含义"])
                self.assertEqual(out["本体提案"][3]["候选"]["限定"], "圆管中")
            else:
                self.assertEqual(out["本体核验"]["隔离项"][-1]["类型"], "说法")

    def test_unknown_trial_outcome_is_not_a_positive_improvement(self):
        data = incoming("更换网格后观察收敛性，效果待验证。")
        plan = sentence("更换网格", "改善", "收敛性")
        out = propose_ontology(data, model=Mock(return_value=plan))
        self.assertIn("结果待定", out["本体核验"]["隔离项"][-1]["原因"])
        self.assertFalse(out["本体核验"]["说法复核"])

    def test_archived_examples_still_verify_every_digest(self):
        for case in examples():
            self.assertTrue(replay(case)["简报"]["草稿已交回"])
        changed = deepcopy(examples()[0])
        changed["question"] += "问题有变化"
        with self.assertRaises((KeyError, ValueError)):
            replay(changed)

    def test_live_hub_routes_trials_without_sending_schema_to_extractor(self):
        docs = sources(body="换用网格甲后仍然发散。", note="只在此工况试过网格甲。")
        seen = {}
        def request(slot, system, payload):
            seen[slot] = system, payload
            if slot == "08":
                return dict(批次=[payload["材料编号"]], 整理=True)
            if slot in ("01", "03"):
                return extract(system, payload)
            if slot == "05":
                return draft("网格")
            if slot == "06":
                return dict(知识关联=[])
            return {}
        with patch("team_memory.retrieval.dense_scores", return_value={}):
            workflow("网格甲能解决发散吗", docs, docs, (), request,
                     taxonomy={"classes": [category("g", "网格")]}, direct_groups=True)
        for slot in ("01", "03"):
            self.assertIn("没有结果不能写成失败", seen[slot][0])
            self.assertNotIn("已有类", seen[slot][1])
        self.assertIn("一次有效不能上升", seen["05"][0])
        self.assertIn("不能把先后发生当成因果", seen["06"][0])


if __name__ == "__main__":
    unittest.main()
