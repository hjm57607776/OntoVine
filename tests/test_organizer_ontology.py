"""05 的离线交接与复核。手写模型返回和教学定义不代表实际语义判断准确率。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document
from formation.atom_structure import build_atom_candidates
from formation.organizer_compare import compare_memories
from formation.organizer_ontology import propose_ontology
from tests.test_analyzer_offline import batch, candidate
from tests.test_class_comparison import LIBRARIES, SHARED, TARGET, SPEED, AREA


def incoming(text="本例按面积加权求截面平均速度。", question="截面平均速度怎样定义？"):
    doc = from_document("教学材料", 2, {"说明": text})
    response = batch(candidate(text, ("D1", text)))
    analysis = analyze(question, doc, model=Mock(side_effect=[response, response]))
    result = compare_memories(question, [build_atom_candidates(analysis)])
    assert len(result["原子"]) == 1
    return result


def draft(*names):
    return {"概念": [dict(名称=name, 含义="教学定义中的" + name, 上位="", 依据=["A1"]) for name in names],
            "关系": [], "说法": [], "别名": [], "待核": []}


def annotation(proposal, fields):
    return {"复核标识": proposal["复核标识"], "对照要素": fields,
            "核对说明": "教学假设。核对定义与条件后再给建议。", "区别稳定": True, "共同属性归属": SHARED}


class OrganizerOntologyTests(unittest.TestCase):
    def test_real_04_to_05_cold_start_and_context_isolation(self):
        data = incoming("本次试验跟踪的是前一百次循环。", "本次试验跟踪了多久？")
        data["旧记录"] = [{"原话": "不应出现在建模消息中"}]
        data["待核"] = ["保留前序核验提示"]
        old = deepcopy(data)
        model = Mock(return_value=json.dumps(draft("试验")))
        out = propose_ontology(data, model=model)
        self.assertEqual(data, old)
        self.assertFalse(out["允许直接写入"])
        self.assertEqual(out["待核"][0], data["待核"][0])
        item, = out["本体提案"]
        self.assertEqual((item["建议"], item["依据"]), ("首版概念草案", ["A1"]))
        self.assertEqual(out["原子"][0]["原话依据"][0]["版本"], 2)
        self.assertEqual(model.call_count, 1)
        system, payload = model.call_args.args
        self.assertIn("本体建模", system)
        self.assertEqual(set(payload), {"问题", "原子", "已有类", "已有关系"})
        self.assertNotIn("不应出现在", str(payload))

    def test_five_libraries_and_stale_annotation(self):
        data = incoming()
        proposal = draft("截面平均速度")
        proposal["概念"][0]["要素"] = {k: v for k, v in TARGET.items() if k != "名称"}
        model = Mock(return_value=proposal)
        for library, action in zip(("已有完整类", "仅有速度类", "只有压力类", "仅缺通用单位", "同名不同义"),
                                   ("复用", "提议子类", "提议大类", "补通用属性", "待核")):
            with self.subTest(library=library):
                args = dict(model=model, classes=LIBRARIES[library])
                first, = propose_ontology(data, **args)["本体提案"]
                self.assertNotIn(first["建议"], ("提议子类", "提议大类", "复用"))
                if library == "已有完整类":
                    self.assertEqual(first["模型字段预比"]["已覆盖"]["属性·单位"], "速度")
                marks = {"截面平均速度": annotation(first, TARGET)}
                second, = propose_ontology(data, annotations=marks, **args)["本体提案"]
                self.assertEqual(second["建议"], action)
                changed = deepcopy(data)
                changed["原子"][0]["版本"] = "已换版"
                stale, = propose_ontology(changed, annotations=marks, **args)["本体提案"]
                self.assertEqual(stale["建议"], "待核")

    def test_approved_parent_endpoint_accepts_only_subtype_in_right_direction(self):
        data = incoming("截面平均速度对应流动工况。")
        flow = dict(编号="工况", 名称="流动工况", 定义={"对象": "流动"}, 属性={}, 关系={}, 约束={})
        proposal = draft("截面平均速度", "流动工况")
        proposal["关系"] = [dict(名称="对应流动", 起点="截面平均速度", 终点="流动工况", 依据=["A1"])]
        model = Mock(return_value=proposal)
        for start, end, expected in [("速度", "工况", "端点符合"), ("工况", "速度", "不符")]:
            relation = dict(编号="R", 名称="对应流动", 起点=start, 终点=end)
            args = dict(model=model, classes=[SPEED, AREA, flow], relations=[relation])
            first = propose_ontology(data, **args)["本体提案"]
            self.assertIn("端点归类待核", first[-1]["建议"])
            marks = {fields["名称"]: annotation(item, fields) for item, fields in zip(first, [TARGET, flow])}
            out = propose_ontology(data, annotations=marks, **args)
            self.assertIn(expected, out["本体提案"][-1]["建议"])
            self.assertEqual(out["本体核验"]["已有分组"]["concepts"]["速度"], ["速度", "面积均速"])

    def test_alias_candidates_and_size_do_not_force_merger_or_rejection(self):
        source = incoming("本文说的断面均速按面积加权。")
        proposal = draft("断面均速")
        proposal["别名"] = [dict(原词="截面均速", 对应="断面均速", 范围="本文", 依据=["A1"])]
        library = [SPEED, dict(AREA, 别名=["断面均速"])]
        library.extend(dict(SPEED, 编号=f"C{i}", 名称=f"试验量{i}") for i in range(29))
        out = propose_ontology(source, classes=library, model=Mock(return_value=proposal))
        concept, alias = out["本体提案"]
        self.assertTrue(out["本体核验"]["规模提醒"])
        self.assertEqual(concept["建议"], "同名或别名待辨")
        self.assertEqual(concept["近名"][0]["key"], "面积均速")
        self.assertFalse(alias["全局替换"])
        paired = propose_ontology(incoming("本表把运动黏度也写成运动粘度。"),
                                  model=Mock(return_value=draft("运动黏度", "运动粘度")))
        self.assertEqual([p["建议"] for p in paired["本体提案"]], ["同批近名待辨"] * 2)

    def test_ratio_does_not_create_equality(self):
        data = incoming("平行板条件下，均速等于峰值的三分之二。")
        proposal = draft("均速", "峰值")
        proposal["关系"] = [dict(名称="等于", 起点="均速", 终点="峰值", 依据=["A1"])]
        proposal["说法"] = [dict(主语="均速", 关系="等于", 宾语="峰值", 限定="平行板条件下，三分之二", 依据=["A1"])]
        out = propose_ontology(data, model=Mock(return_value=proposal))
        self.assertEqual(out["本体提案"][2]["建议"], "暂缓采用")
        self.assertFalse(out["本体核验"]["说法复核"][0]["直接等同"])

    def test_unsafe_or_incomplete_draft_is_held(self):
        data = incoming()
        for change in ({"依据": ["A999"]}, {"上位": "速度"}, {"区别稳定": True}):
            invalid = draft("速度")
            invalid["概念"][0].update(change)
            result = propose_ontology(data, model=Mock(return_value=invalid))
            self.assertEqual(result["本体提案"], [])
            self.assertTrue(result["待核"])
        model = Mock()
        propose_ontology(data, model=model, classes=[dict(SPEED, 上位="速度")])
        propose_ontology(data, model=model, classes=[SPEED, dict(AREA, 约束={"量纲": "质量"})])
        propose_ontology(dict(data, 原子=[]), model=model)
        data["原子"][0]["原话依据"][0]["版本"] = 9
        propose_ontology(data, model=model)
        model.assert_not_called()
        self.assertTrue(propose_ontology(data)["待核"])
