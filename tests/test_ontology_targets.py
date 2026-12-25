"""05 关系目标范围的离线复核。类表为教学假设，不以同名推断事实。"""
from copy import deepcopy
import unittest

from formation.organizer_ontology import propose_ontology
from tests.test_organizer_ontology import draft, incoming


def category(key, name, parent=None, rules=None):
    return dict(编号=key, 名称=name, 上位=parent, 定义={name: "是"}, 属性={}, 关系=rules or {}, 约束={})


class TargetReviewTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [
            category("device", "仪器"),
            category("thermometer", "测温仪", "device", {"测量": "温度"}),
            category("contact", "接触式测温仪", "thermometer"),
            category("probe", "热电偶", "contact"),
            category("quantity", "物理量"),
            category("temperature", "温度", "quantity"),
            category("surface", "表面温度", "temperature"),
            category("wall", "壁温", "surface"),
            category("speed", "流速", "quantity"),
        ]
        names = {c["编号"]: c["名称"] for c in self.catalog}
        self.plan = draft(*names.values())
        for row, cls in zip(self.plan["概念"], self.catalog):
            row["上位"] = names.get(cls["上位"], "")
        self.plan["关系"] = [dict(名称="测量", 起点="仪器", 终点="物理量", 依据=["A1"])]
        self.plan["说法"] = [dict(主语="热电偶", 关系="测量", 宾语=name, 极性="肯定",
                                 限定="本次校验", 依据=["A1"]) for name in ("壁温", "流速")]
        self.data = incoming("本次校验时，热电偶测量壁温，另一台设备测量流速。", "热电偶测量什么？")

    def audit(self, **options):
        old = deepcopy((self.data, self.plan, self.catalog))
        options.setdefault("classes", self.catalog)
        out = propose_ontology(self.data, model=lambda *_: self.plan, **options)
        self.assertEqual(old, (self.data, self.plan, self.catalog))
        self.assertFalse(out["允许直接写入"])
        return out["本体核验"]

    def test_two_levels_of_inheritance_at_both_ends(self):
        audit = self.audit()
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertEqual([c["原说法"]["宾语"] for c in audit["说法复核"]], ["壁温"])
        held, = audit["隔离项"]
        self.assertEqual((held["类型"], held["原序号"]), ("说法", 2))
        self.assertIn("测温仪", held["原因"])
        self.assertEqual([(c["声明于"], c["要求目标"], c["状态"]) for c in audit["关系目标核对"]],
                         [("thermometer", "温度", "目标在上位链"), ("thermometer", "温度", "待核")])
        self.assertEqual(audit["统计"]["暂缓关系"], 0)

    def test_draft_cannot_reparent_an_object_to_evade_catalog(self):
        self.plan["概念"][-1]["上位"] = "温度"
        self.assertEqual(self.audit()["隔离项"][0]["原提案"]["宾语"], "流速")

    def test_candidate_rules_must_all_hold_even_when_child_is_broader(self):
        for row in self.plan["概念"]:
            if row["名称"] in ("测温仪", "热电偶"):
                target = "温度" if row["名称"] == "测温仪" else "物理量"
                row["要素"] = dict(定义={"用途": "校验"}, 关系={"测量": target}, 属性={}, 约束={})
        audit = self.audit(classes=[])
        self.assertEqual(len(audit["关系目标核对"]), 4)
        held, = audit["隔离项"]
        self.assertEqual(held["原提案"]["宾语"], "流速")
        self.assertIn("测温仪", held["原因"])

    def test_explicit_relation_alias_and_class_id_do_not_bypass_rule(self):
        self.catalog[1]["关系"] = {"测定": "temperature"}
        rel = dict(编号="measure", 名称="测量", 别名=["测定"], 起点="device", 终点="quantity")
        audit = self.audit(relations=[rel])
        self.assertEqual([r["原序号"] for r in audit["隔离项"]], [2])

    def test_distinct_ancestor_limits_survive_aliases_and_draft_shortcuts(self):
        self.catalog[0]["关系"] = {"测定": "物理量"}
        self.catalog[2]["关系"] = {"measure": "表面温度"}
        self.plan["概念"][3]["上位"] = "仪器"
        self.plan["说法"].append(dict(self.plan["说法"][0], 宾语="温度"))
        rel = dict(编号="measure", 名称="测量", 别名=["测定"], 起点="device", 终点="quantity")
        audit = self.audit(relations=[rel])
        self.assertEqual([r["原序号"] for r in audit["隔离项"]], [2, 3])
        checks = [r for r in audit["关系目标核对"] if r["来源"] == "已有类"]
        self.assertEqual(len(checks), 9)
        self.assertEqual([(r["原序号"], r["声明于"]) for r in checks if r["状态"] == "待核"],
                         [(2, "thermometer"), (2, "contact"), (3, "contact")])

    def test_catalog_endpoints_apply_even_without_a_class_rule(self):
        self.catalog[1]["关系"] = {}
        rel = dict(编号="measure", 名称="测定", 别名=["测量"], 起点="thermometer", 终点="temperature")
        self.plan["说法"].append(dict(self.plan["说法"][0], 主语="仪器"))
        audit = self.audit(relations=[rel])
        self.assertEqual([r["原序号"] for r in audit["隔离项"]], [2, 3])
        self.assertIn("终点", audit["隔离项"][0]["原因"])
        self.assertIn("起点", audit["隔离项"][1]["原因"])
        self.assertEqual([r["原说法"]["宾语"] for r in audit["说法复核"]], ["壁温"])

    def test_conflicting_catalog_field_never_silently_overwrites_its_parent(self):
        # 现有单值类表不接受同一字段改值。保留原有的整表暂停，不靠遍历顺序选赢家。
        self.catalog[2]["关系"] = {"测量": "物理量"}
        out = propose_ontology(self.data, classes=self.catalog, model=lambda *_: self.fail("不应调用模型"))
        self.assertEqual(out["本体核验"]["状态"], "暂停")
        self.assertFalse(out["本体提案"])

    def test_draft_rule_cannot_be_satisfied_by_invented_parentage(self):
        self.catalog[1]["关系"] = {}
        self.plan["概念"][1]["要素"] = dict(定义={"用途": "校验"}, 关系={"测量": "温度"}, 属性={}, 约束={})
        self.plan["概念"][-1]["上位"] = "温度"
        audit = self.audit()
        held, = audit["隔离项"]
        self.assertEqual(held["原提案"]["宾语"], "流速")
        self.assertIn("已有", held["原因"])
        self.plan["概念"][3]["上位"] = "仪器"
        audit = self.audit()
        self.assertEqual([r["原序号"] for r in audit["隔离项"]], [2])
        self.assertIn("已有上位链", audit["隔离项"][0]["原因"])

    def test_ambiguous_class_and_relation_aliases_cannot_certify_an_alignment(self):
        for alias in ("热电偶", "温度", "壁温"):
            with self.subTest(alias=alias):
                extra = dict(category("other", "其他含义"), 别名=[alias])
                audit = self.audit(classes=[*self.catalog, extra])
                self.assertFalse(audit["说法复核"])
                self.assertIn("未唯一对齐", audit["隔离项"][0]["原因"])
        self.catalog[1]["关系"] = {}
        rel = dict(编号="measure", 名称="测量", 起点="device", 终点="quantity")
        second = dict(rel, 编号="record", 名称="记录", 别名=["测量"])
        audit = self.audit(relations=[rel, second])
        self.assertFalse(audit["说法复核"])
        self.assertIn("未唯一对齐", audit["隔离项"][0]["原因"])

    def test_unresolved_target_is_held_without_inventing_a_class(self):
        self.catalog[1]["关系"] = {"测量": "未登记的量"}
        audit = self.audit()
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertEqual(len(audit["隔离项"]), 2)
        self.assertIn("未唯一对齐", audit["隔离项"][0]["原因"])
        self.assertEqual(audit["统计"]["名称候选"], len(self.catalog))
        self.assertEqual(audit["统计"]["暂缓关系"], 1)

    def test_unknown_object_cannot_borrow_a_catalog_type_from_draft_or_local_alias(self):
        self.plan["概念"].append(dict(self.plan["概念"][-1], 名称="读数", 上位="温度"))
        self.plan["说法"][1]["宾语"] = "读数"
        self.plan["别名"] = [dict(原词="读数", 对应="壁温", 范围="本次", 依据=["A1"])]
        audit = self.audit()
        held, = audit["隔离项"]
        self.assertIn("未唯一对齐", held["原因"])
        self.assertEqual(held["原序号"], 2)
        self.assertFalse(audit["别名复核"][0]["全局替换"])

    def test_denial_must_match_both_ends_without_reversing_the_meaning(self):
        self.plan["说法"] = [dict(self.plan["说法"][0], 极性="否定")]
        for sentence in ("热电偶测量壁温，另一台仪器未测量流速。",
                         "热电偶测量壁温，热电偶未测量流速。",
                         "风速仪未测量壁温。",
                         "热电偶并非没有测量壁温。",
                         "热电偶未测量壁温。热电偶测量壁温。",
                         "无法证实热电偶未测量壁温。",
                         "热电偶无需测量壁温。"):
            with self.subTest(sentence=sentence):
                self.data = incoming(sentence, "热电偶测量什么？")
                audit = self.audit()
                self.assertFalse(audit["说法复核"])
                self.assertFalse(audit["关系目标核对"])
                self.assertEqual(audit["隔离项"][0]["原提案"]["极性"], "否定")
        self.data = incoming("热电偶测量流速，热电偶并未测量壁温。", "热电偶测量什么？")
        audit = self.audit()
        self.assertEqual(audit["说法复核"][0]["原说法"]["宾语"], "壁温")
        self.assertFalse(audit["关系目标核对"])

    def test_range_does_not_imply_existence_or_invert_negation(self):
        self.data = incoming("热电偶未测量流速。", "热电偶测量什么？")
        self.plan["说法"] = [dict(self.plan["说法"][1], 极性="否定")]
        rel = dict(编号="measure", 名称="测量", 起点="thermometer", 终点="temperature")
        audit = self.audit(relations=[rel])
        self.assertEqual(audit["说法复核"][0]["原说法"]["极性"], "否定")
        self.assertFalse(audit["关系目标核对"])
        self.plan["说法"] = []
        audit = self.audit()
        self.assertFalse(audit["说法复核"])
        self.assertFalse(audit["关系目标核对"])

    def test_duplicate_relations_hold_all_dependents_but_not_unrelated_claims(self):
        self.data = incoming("两组储存温度不同，容量保持率差异未达统计显著。", "两组有何差别？")
        self.plan = draft("组别", "储存温度", "容量保持率", "试验")
        self.plan["关系"] = [dict(名称="具有", 起点="组别", 终点=name, 依据=["A1"])
                             for name in ("储存温度", "容量保持率")]
        self.plan["说法"] = [dict(主语="组别", 关系="具有", 宾语=name, 限定="", 极性=flag, 依据=["A1"])
                             for name, flag in (("储存温度", "肯定"), ("容量保持率", "否定"))]
        other, = incoming("试验乙记录储存温度。")["原子"]
        self.data["原子"].append(dict(other, 编号="A2"))
        self.plan["关系"].append(dict(名称="记录", 起点="试验", 终点="储存温度", 依据=["A2"]))
        self.plan["说法"].append(dict(主语="试验", 关系="记录", 宾语="储存温度", 限定="试验乙",
                                     极性="肯定", 依据=["A2"]))
        audit = self.audit(classes=[])
        self.assertEqual(audit["状态"], "部分暂停")
        self.assertEqual([(r["类型"], r["原序号"]) for r in audit["隔离项"]],
                         [("关系", 1), ("关系", 2), ("说法", 1), ("说法", 2)])
        self.assertTrue(all("重名" in r["原因"] for r in audit["隔离项"]))
        self.assertIn("否定未能直接对应", audit["隔离项"][-1]["原因"])
        self.assertEqual([r["原关系"]["名称"] for r in audit["关系复核"]], ["记录"])
        self.assertEqual([r["原说法"]["依据"] for r in audit["说法复核"]], [["A2"]])

    def test_explicit_identifier_in_scope_matches_denied_subject_only(self):
        self.data = incoming("试验丙没有跟踪至寿命终点。", "试验跟踪情况如何？")
        self.plan = draft("试验", "寿命终点")
        self.plan["关系"] = [dict(名称="跟踪至", 起点="试验", 终点="寿命终点", 依据=["A1"])]
        row = dict(主语="试验", 关系="跟踪至", 宾语="寿命终点", 极性="否定", 依据=["A1"])
        for scope, valid in (("试验丙", True), ("试验丙；没有跟踪至寿命终点。", True),
                             ("试验甲", False), ("", False), ("试验丙、试验乙", False)):
            with self.subTest(scope=scope):
                self.plan["说法"] = [dict(row, 限定=scope)]
                audit = self.audit(classes=[])
                self.assertEqual(bool(audit["说法复核"]), valid)
                self.assertFalse(audit["关系目标核对"])

    def test_context_alone_does_not_supply_the_object_of_a_property(self):
        self.plan = draft("作业", "总分")
        self.plan["关系"] = [dict(名称="具有分值", 起点="作业", 终点="总分", 依据=["A1"])]
        self.plan["说法"] = [dict(主语="作业", 关系="具有分值", 宾语="总分", 限定="计算总分时",
                                 极性="肯定", 依据=["A1"])]
        self.data = incoming("计算总分时，作业越完整，分值越高。", "怎样计算总分？")
        audit = self.audit(classes=[])
        self.assertIn("限定", audit["隔离项"][0]["原因"])
        self.assertEqual(audit["关系复核"][0]["处理"], "暂缓采用")
        self.plan["关系"][0]["名称"] = self.plan["说法"][0]["关系"] = "计入"
        self.data = incoming("计算总分时，作业分值计入总分。", "怎样计算总分？")
        self.assertEqual(self.audit(classes=[])["状态"], "完成")
