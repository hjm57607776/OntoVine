"""Exercise global class review through the same graph projection as the workbench."""
from copy import deepcopy
import json
import unittest

from team_memory.memory_graph import build_graph
from team_memory.memory_induction import induce, validate
from tests.test_memory_graph import judgment


class GlobalReview(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        self.catalog = dict(classes=[], relations=[], active=[], pending=[], paused=[])
        self.names = {}
        self.concept("C", "直管", "中心线笔直的导流构件")
        self.concept("P", "管道", "输送介质的管状构件")
        self.concept("W", "工况", "操作状态")
        self.fact("a", "C", "件甲", "低温")
        self.fact("b", "P", "件甲", "高温")

    def approve(self, kind, key, claim, **data):
        row = self.rows[key] = judgment(key, claim)
        self.catalog["active"].append(dict(id=key, kind=kind, candidate=dict(依据=["A"], **data),
            used_ids=[key], evidence=[dict(编号="A", 版本=1, 来源=dict(材料编号=key, 版本=1),
                                           原话依据=deepcopy(row["refs"]))]))

    def concept(self, ident, name, desc):
        self.names[ident] = name
        self.catalog["classes"].append(dict(编号=ident, 名称=name, 含义=desc, 上位="", 别名=[]))
        self.approve("概念", ident, desc, 名称=name, 含义=desc, 上位="")

    def fact(self, key, class_id, name, condition, polarity="肯定"):
        rel_id, label = "rel"+class_id, self.names[class_id]+"经受"
        if rel_id not in self.rows:
            self.catalog["relations"].append(dict(编号=rel_id, 名称=label, 起点=class_id, 终点="W"))
            self.approve("关系", rel_id, label+"工况", 名称=label, 起点=self.names[class_id], 终点="工况")
        self.approve("说法", key, f"{self.names[class_id]}{name}经受{condition}。",
                     主语=self.names[class_id], 关系=label, 宾语="工况", 极性=polarity,
                     限定=f"主语实例：{name}；宾语实例：{condition}")

    def graph(self):
        return build_graph(list(self.rows.values()), self.catalog)

    def reply(self, prompt, payload):
        if payload["stage"] == "discover":
            return {"pairs": []}
        codes = {x["name"]: x["id"] for x in payload["classes"]}
        decisions = []
        for x in payload["pairs"]:
            decisions.append(dict(id=x["id"], decision="subclass", child=codes["直管"],
                parent=codes["管道"], edges=x["edges"], reason="待审的定义方向。"))
        return dict(decisions=decisions)

    def test_repeated_name_bridges_batches_once_with_auditable_pairs(self):
        self.fact("c", "P", "件甲", "升温")
        self.fact("d", "P", "件乙", "高温")
        graph = self.graph()
        before = deepcopy((graph, self.catalog))
        local = induce(graph, self.catalog)
        self.assertEqual(local["state"], "unreviewed")
        self.assertFalse(local["proposals"])
        pair, = local["candidates"]
        self.assertEqual(pair["count"], 1)
        self.assertEqual(len(pair["shared"][0]["right"]), 2)
        calls = []

        def model(system, payload):
            calls.append(deepcopy(payload))
            return json.dumps(self.reply(system, payload))
        outcome = induce(graph, self.catalog, model)
        prop, = outcome["proposals"]
        self.assertEqual((prop["child"], prop["parent"]), ("C", "P"))
        self.assertTrue({"a", "d"}.issubset(prop["used_ids"]))
        self.assertEqual(prop["used_ids"], prop["assertion_ids"])
        self.assertEqual([p["stage"] for p in calls], ["discover", "induce"])
        self.assertNotIn("件甲", str(calls[0]))
        self.assertIn("直管件甲经受低温", str(calls[1]))
        self.assertIn("管道件乙经受高温", str(calls[1]))
        self.assertTrue(validate(graph, self.catalog, outcome))
        self.assertEqual(before, (graph, self.catalog))

    def test_private_or_expired_anchors_are_not_shared(self):
        for key in ("可读", "有效", "可见"):
            self.rows["a"]["refs"][0][key] = False
            self.catalog["pending"] = [{"id": "secret", "value": "绝密说明"}]
            graph = self.graph()
            calls = []

            def model(system, payload):
                calls.append(str(payload))
                return self.reply(system, payload)
            outcome = induce(graph, self.catalog, model)
            self.assertNotIn("绝密说明", str(calls))
            self.assertNotIn("直管件甲", str(calls))
            self.assertFalse(any(p["shared"] for p in outcome["candidates"]))
            self.rows["a"]["refs"][0].pop(key)

    def test_model_can_nominate_without_shared_names(self):
        self.rows.pop("b")
        self.fact("c", "P", "件乙", "高温")
        self.catalog["classes"][0]["含义"] = "中心线笔直的导流部件"
        self.catalog["active"][0]["candidate"]["含义"] = self.catalog["classes"][0]["含义"]

        def model(system, payload):
            if payload["stage"] == "discover":
                ids = [x["id"] for x in payload["classes"] if x["name"] in ("直管", "管道")]
                return {"pairs": [ids]}
            return self.reply(system, payload)
        graph = self.graph()
        result = induce(graph, self.catalog, model)
        self.assertEqual(result["candidates"][0]["count"], 0)
        self.assertEqual(result["candidates"][0]["signals"], ["model"])
        self.assertEqual(result["proposals"][0]["used_ids"], ["a", "c"])
        self.assertTrue(validate(graph, self.catalog, result))

    def test_single_class_at_end_of_catalog_still_gets_reviewed(self):
        for i in range(30):
            self.concept("T"+str(i), f"V{i}", f"N{i}")
        seen = set()

        def model(prompt, page):
            if page["stage"] == "discover":
                seen.update(x["id"] for x in page["classes"])
                return {"pairs": [[c["id"] for c in page["classes"][-2:]]]}
            return {"decisions": [dict(id=p["id"], decision="uncertain", child="", parent="",
                                       edges=[], reason="需复核") for p in page["pairs"]]}
        graph = self.graph()
        result = induce(graph, self.catalog, model)
        self.assertTrue(result["partitioned"])
        self.assertEqual(len(seen), 33)
        self.assertTrue(validate(graph, self.catalog, result))

    def test_no_model_can_publish_from_one_sided_or_negative_evidence(self):
        self.fact("n", "P", "件乙", "常温", "否定")
        graph = self.graph()
        outcome = induce(graph, self.catalog, self.reply)
        self.assertIn("否定", outcome["blocked"][0]["reason"])

        def model(system, payload):
            reply = self.reply(system, payload)
            if payload["stage"] == "induce":
                reply["decisions"][0]["edges"] = ["E1"]
            return reply
        outcome = induce(graph, self.catalog, model)
        self.assertFalse(outcome["proposals"])
        self.assertTrue(outcome["blocked"])
        self.assertTrue(validate(graph, self.catalog, outcome))

    def test_unrelated_edges_cannot_substitute_for_shared_witness(self):
        self.fact("c", "C", "件乙", "超低温")
        self.fact("d", "P", "件丙", "超高温")

        def model(system, payload):
            ans = self.reply(system, payload)
            if payload["stage"] == "induce":
                ans["decisions"][0]["edges"] = [e["id"] for e in payload["evidence"] if "件甲" not in e["limits"]]
            return ans
        outcome = induce(self.graph(), self.catalog, model)
        self.assertFalse(outcome["proposals"])
        self.assertIn("同名", outcome["blocked"][0]["reason"])

    def test_role_homonym_and_unresolved_stay_unpublished(self):
        for choice in ("role", "homonym", "overlap", "same", "uncertain", "unrelated"):
            def model(system, payload):
                ans = self.reply(system, payload)
                if payload["stage"] == "induce":
                    ans["decisions"][0].update(decision=choice, child="", parent="")
                return ans
            outcome = induce(self.graph(), self.catalog, model)
            self.assertFalse(outcome["proposals"])
            self.assertEqual(outcome["decisions"][0]["decision"], choice)

    def test_changed_permissions_and_stale_results(self):
        graph = self.graph()
        outcome = induce(graph, self.catalog, self.reply)
        stale = deepcopy(graph)
        stale["edges"][0]["limits"] = "非原话依据"
        with self.assertRaises(ValueError):
            induce(stale, self.catalog, self.reply)
        forged = deepcopy(outcome)
        forged["proposals"][0]["used_ids"].append("extra")
        with self.assertRaises(ValueError):
            validate(graph, self.catalog, forged)
        self.rows["a"]["version"] += 1
        with self.assertRaises(ValueError):
            validate(self.graph(), self.catalog, outcome)
        revoked = []

        def model(system, payload):
            revoked.append(True)
            return self.reply(system, payload)

        def guard():
            if revoked:
                raise PermissionError()
        with self.assertRaises(PermissionError):
            induce(graph, self.catalog, model, guard=guard)
        self.assertEqual(len(revoked), 1)

    def test_conflicting_structural_constraints_block_suggestion(self):
        for a in self.catalog["active"]:
            if a["id"] in ("C", "P"):
                c = a["candidate"]
                c["要素"] = dict(定义={c["名称"]: c["含义"]}, 属性={}, 关系={}, 约束={"压差": a["id"]})
        outcome = induce(self.graph(), self.catalog, self.reply)
        self.assertFalse(outcome["proposals"])
        self.assertIn("冲突", outcome["blocked"][0]["reason"])

    def test_cycle_and_alternative_parents_are_not_partially_promoted(self):
        self.concept("D", "导流器", "引导介质的装置")
        self.fact("d", "D", "件甲", "恒温")
        for chain in ({"直管": "管道", "管道": "导流器", "导流器": "直管"}, {}):
            def model(system, payload):
                if payload["stage"] == "discover":
                    return {"pairs": []}
                ids = {x["id"]: x["name"] for x in payload["classes"]}
                rows = []
                for p in payload["pairs"]:
                    a, b = p["left"], p["right"]
                    if chain.get(ids[b]) == ids[a] or (not chain and ids[b] == "直管"):
                        a, b = b, a
                    rows.append(dict(id=p["id"], decision="subclass", child=a, parent=b,
                                     edges=p["edges"], reason="审议方向"))
                return dict(decisions=rows)
            outcome = induce(self.graph(), self.catalog, model)
            self.assertEqual(len(outcome["blocked"]), 3 if chain else 2)
            self.assertFalse(any(d["child"] == "C" for d in outcome["proposals"]))

    def test_malformed_coverage_scope_direction_or_citations_are_rejected(self):
        graph = self.graph()
        for field, value in (("edges", ["E9"]), ("edges", ["E1", "E1"]), ("child", "C99"),
                             ("reason", ""), ("id", "P5"), ("decision", "approve")):
            def model(system, payload):
                reply = self.reply(system, payload)
                if payload["stage"] == "induce":
                    reply["decisions"][0][field] = value
                return reply
            with self.assertRaises(ValueError):
                induce(graph, self.catalog, model)
        for bad in ('{"pairs":[],"pairs":[]}', {"pairs": [["C1", "C1"]]}, {"pairs": [["C1", "C99"]]}):
            with self.assertRaises(ValueError):
                induce(graph, self.catalog, lambda s, p: bad)


if __name__ == "__main__":
    unittest.main()
