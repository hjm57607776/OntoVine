"""Work through real graph projection and induction. Model replies are test fixtures."""
from copy import deepcopy
import json
import unittest

from team_memory.memory_graph import build_graph
from team_memory.memory_induction import induce
from team_memory.ontology_dream import review, validate


class Archive:
    def __init__(self, *, old=False, duplicate=False, conflict=False):
        self.rows = []
        self.catalog = dict(active=[], classes=[], relations=[])
        for key, name, desc in [("P", "导流件", "改变流向的零件"),
                                ("C", "圆形导流件", "改变流向的零件" if duplicate else "圆截面导流件"),
                                ("R", "试验台", "检验设备")]:
            parent = "P" if key == "C" and old else ""
            fields = dict(定义={name: desc}, 属性={}, 关系={}, 约束={})
            if key in ("P", "C") and conflict:
                fields["约束"] = {"相态": "液态" if key == "P" else "气态"}
            self.catalog["classes"].append(dict(编号=key, 名称=name, 含义=desc, 上位=parent, **fields))
            self.add(key, "概念", name + "定义为" + desc + "。", 名称=name, 含义=desc,
                     上位="导流件" if parent else "", 要素=fields)
        self.link("P", "导流件", "安装于", "甲", "一号台")
        self.link("C", "圆形导流件", "试用于", "甲", "二号台")

    def add(self, key, kind, text, **attrs):
        ref = dict(材料编号=key, 版本=1, 位置="记录" + key, 摘句=text)
        self.rows.append(dict(id=key, version=1, refs=[ref], claim=text))
        self.catalog["active"].append(
            dict(id=key, kind=kind, used_ids=[key], candidate=dict(依据=["A1"], **attrs),
                 evidence=[dict(编号="A1", 版本=1, 来源=dict(材料编号=key, 版本=1),
                                原话依据=[deepcopy(ref)])]))

    def link(self, key, name, relation, subject, obj, *, negative=False):
        if not any(r["名称"] == relation for r in self.catalog["relations"]):
            self.catalog["relations"].append(dict(编号="R"+key, 名称=relation, 起点=key, 终点="R"))
            self.add("R"+key, "关系", name+relation+"试验台。", 名称=relation, 起点=name, 终点="试验台")
        self.add("A"+str(len(self.rows)), "说法", name+subject+("未" if negative else "")+relation+obj+"。",
                 主语=name, 关系=relation, 宾语="试验台", 极性="否定" if negative else "肯定",
                 限定=f"主语实例：{subject}；宾语实例：{obj}")

    def run(self, decision="subclass"):
        def proposer(system, data):
            if data["stage"] == "discover":
                return dict(pairs=[])
            names = {r["name"]: r["id"] for r in data["classes"]}
            votes = []
            for pair in data["pairs"]:
                positive = [r["id"] for r in data["evidence"]
                            if r["id"] in pair["edges"] and r["polarity"] == "肯定"]
                votes.append(dict(id=pair["id"], decision=decision,
                                  child=names["圆形导流件"] if decision == "subclass" else "",
                                  parent=names["导流件"] if decision == "subclass" else "",
                                  edges=positive[:2], reason="上游模型私有意见"))
            return dict(decisions=votes)
        graph = build_graph(self.rows, self.catalog)
        return graph, self.catalog, induce(graph, self.catalog, proposer)


def ballot(verdict="supported", refs=(1, 2)):
    return dict(reviews=[dict(n=1, verdict=verdict, refs=list(refs), reason="两端定义与原文核对。")])


class TestOntologyDream(unittest.TestCase):
    def test_independent_review_replays_without_disclosing_prompt_or_unrelated_material(self):
        inputs = Archive().run()
        inputs[1]["pending"] = [{"含义": "不可读记录"}]
        before = deepcopy(inputs)

        def judge(system, payload):
            case, = payload["cases"]
            self.assertEqual(case["child"]["label"], "圆形导流件")
            self.assertEqual(case["parent"]["label"], "导流件")
            self.assertNotIn("上游模型私有意见", str(payload))
            self.assertNotIn("不可读记录", str(payload))
            self.assertTrue(all(f["quotes"] for f in case["facts"]))
            payload.clear()
            return json.dumps(ballot())

        result = review(*inputs, judge)
        self.assertEqual(inputs, before)
        self.assertEqual(result["state"], "ready")
        row, = result["proposals"]
        self.assertEqual((row["child"], row["parent"], row["decision"]), ("C", "P", "propose"))
        self.assertEqual(set(row["edges"]), set(inputs[2]["proposals"][0]["edges"]))
        self.assertTrue(validate(*inputs, json.loads(json.dumps(result))))
        for attr in ("snapshot", "proposals", "reviews", "ballots"):
            invalid = deepcopy(result)
            invalid[attr] = []
            with self.assertRaises(ValueError):
                validate(*inputs, invalid)
        invalid = deepcopy(result)
        invalid["reviews"][0]["edges"].pop()
        with self.assertRaises(ValueError):
            validate(*inputs, invalid)
        inputs[0]["edges"][0]["limits"] = "另一工况"
        with self.assertRaises(ValueError):
            validate(*inputs, result)

    def test_counterexample_cannot_be_turned_into_positive_evidence(self):
        archive = Archive()
        archive.link("C", "圆形导流件", "试用于", "乙", "三号台", negative=True)
        inputs = archive.run()

        def judge(system, payload):
            sample, = payload["cases"]
            negative = next(f for f in sample["facts"] if f["polarity"] == "否定")
            self.assertIn("乙未试用于", str(negative["quotes"]))
            return ballot(refs=(1, 2, negative["n"]))

        result = review(*inputs, judge)
        self.assertEqual(result["reviews"][0]["decision"], "hold")
        self.assertFalse(result["proposals"])

    def test_opposites_in_exact_scope_hold_despite_model_support(self):
        archive = Archive()
        archive.link("C", "圆形导流件", "试用于", "甲", "二号台", negative=True)
        result = review(*archive.run(), lambda *_: ballot())
        self.assertFalse(result["proposals"])
        self.assertIn("相反极性", str(result["reviews"][0]["issues"]))

    def test_homonyms_roles_reversal_and_gaps_are_not_hierarchy_changes(self):
        inputs = Archive().run()
        for verdict in ("role", "homonym", "overlap", "reverse", "duplicate", "conflict", "uncertain"):
            with self.subTest(verdict=verdict):
                result = review(*inputs, lambda *_: ballot(verdict))
                self.assertEqual(result["reviews"][0]["decision"], "hold" if verdict == "uncertain" else "reject")
                self.assertFalse(result["proposals"])
        bare = review(*inputs, lambda *_: ballot(refs=[1]))
        self.assertEqual(bare["reviews"][0]["decision"], "hold")

    def test_existing_links_are_audited_even_without_new_candidates(self):
        inputs = Archive(old=True).run()
        self.assertFalse(inputs[2]["proposals"])
        for verdict, decision in (("supported", "retain"), ("role", "revise"), ("uncertain", "hold")):
            result = review(*inputs, lambda *_: ballot(verdict))
            row, = result["reviews"]
            self.assertEqual((row["origin"], row["decision"]), ("existing", decision))
            self.assertFalse(result["proposals"])
            self.assertTrue(validate(*inputs, result))
            self.assertEqual(inputs[1]["classes"][1]["上位"], "P")

    def test_duplicate_definitions_and_blocked_candidates_stay_visible(self):
        duplicated = review(*Archive(duplicate=True).run(), lambda *_: ballot())
        self.assertFalse(duplicated["proposals"])
        self.assertEqual(duplicated["findings"][0]["kind"], "definition")
        inputs = Archive(conflict=True).run()
        result = review(*inputs, lambda *_: self.fail("受阻候选不得提交"))
        self.assertEqual(result["findings"][0]["kind"], "blocked")
        self.assertEqual(result["state"], "empty")
        self.assertFalse(result["proposals"])

    def test_two_distinct_instances_cannot_stand_in_for_the_shared_one(self):
        archive = Archive()
        archive.link("C", "圆形导流件", "试用于", "乙", "三号台")
        inputs = archive.run()

        def mismatch(system, payload):
            case, = payload["cases"]
            refs = [f["n"] for f in case["facts"]
                    if f["subject"] == "导流件" or "乙" in f["condition"]]
            return ballot(refs=refs)

        result = review(*inputs, mismatch)
        self.assertEqual(result["reviews"][0]["decision"], "hold")
        self.assertIn("同名实例", str(result["reviews"][0]["issues"]))

    def test_bounded_batch_and_global_case_numbers(self):
        archive = Archive(old=True)
        for i in range(4):
            name, key = "试制件" + str(i), "item" + str(i)
            archive.catalog["classes"].append(dict(编号=key, 名称=name, 上位="P", 含义=name+"定义"))
            archive.add(key, "概念", name+"定义", 名称=name, 上位="导流件", 含义=name+"定义")
        graph = build_graph(archive.rows, archive.catalog)
        inputs = graph, archive.catalog, induce(graph, archive.catalog)
        pages = []

        def judge(system, payload):
            pages.append([case["n"] for case in payload["cases"]])
            return dict(reviews=[dict(n=n, verdict="uncertain", refs=[], reason="需补充定义。")
                                 for n in pages[-1]])

        result = review(*inputs, judge)
        self.assertEqual(pages, [[1, 2, 3, 4], [5]])
        self.assertEqual(len(result["reviews"]), 5)
        self.assertTrue(validate(*inputs, result))

    def test_no_guess_after_missing_duplicate_or_out_of_scope_votes(self):
        inputs = Archive().run()
        self.assertEqual(review(*inputs)["state"], "unreviewed")
        for bad in (None, ballot("accept"), dict(reviews=[]), ballot(refs=[True, 2]),
                    ballot(refs=[1, 1]), ballot(refs=[1, 3]),
                    dict(reviews=ballot()["reviews"]*2), '{"reviews":[],"reviews":[]}'):
            with self.subTest(bad=bad):
                result = review(*inputs, lambda *_: bad)
                self.assertFalse(result["proposals"])
                self.assertEqual(result["state"], "unreviewed")
                self.assertTrue(validate(*inputs, result))

    def test_reevaluate_permission_after_model_returns(self):
        inputs = Archive().run()
        active = [True]

        def guard():
            if not active[0]:
                raise PermissionError()

        def after(system, payload):
            active[0] = False
            return ballot()

        with self.assertRaises(PermissionError):
            review(*inputs, after, guard=guard)

    def test_changed_projection_and_invalid_induction_stop_before_first_request(self):
        for mutate in ("graph", "induction"):
            inputs = Archive().run()
            if mutate == "graph":
                inputs[0]["statements"]["C"]["refs"][0]["有效"] = False
            else:
                inputs[2]["proposals"][0]["parent"] = "R"
            calls = []
            with self.assertRaises(ValueError):
                review(*inputs, lambda *args: calls.append(args))
            self.assertFalse(calls)


if __name__ == "__main__":
    unittest.main()
