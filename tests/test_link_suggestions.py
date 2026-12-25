"""06/07 一轮模拟回放。运行实际交接，不给 04 注入核实关系。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from formation.analyzer import analyze, from_document
from formation.atom_structure import build_atom_candidates
from formation.organizer_compare import compare_memories
from formation.organizer_ontology import propose_ontology
from formation.organizer_links import propose_links
from formation.organizer_composite import compose_memory
from tests.test_analyzer_offline import batch, candidate
from tests.test_organizer_compare import existing


def lines(source, passages):
    material = from_document(source, 1, passages)
    out = batch(*(candidate(t, (f"D{i}", t)) for i, t in enumerate(passages.values(), 1)))
    return build_atom_candidates(analyze("哪些记录可导出？", material, model=Mock(return_value=out)))


def report(*docs, old=()):
    items = compare_memories("这一结论适用到哪里？", docs, existing=old, recall=lambda *_: ["K1"])
    return propose_ontology(items)


def manual(reverse=False):
    doc = [("第3页", "本版本支持本地批量导出。"), ("第3页脚注", "本版本只允许导出已归档的内容。")]
    return report(lines("手册", dict(reversed(doc) if reverse else doc)))


def prop(e="A2", t="A1", role="限制"):
    return {"依据编号": e, "目标编号": t, "关系": role, "理由": "这里有一个适用条件。"}


def suggest(data, *items):
    return propose_links(data, model=Mock(return_value={"知识关联": list(items)}), discover=True)


class SuggestionsTest(unittest.TestCase):
    def test_suggestions_are_separate_and_both_sources_traceable(self):
        data = manual()
        data["对照"][0]["模型建议"] = {"理由": "上游的想法"}
        data["本体提案"] = [{"名称": "一种未经核实的分类"}]
        data["原子"][1]["AI推断"] = {"说明": "分析员的演绎", "处理": "待复核",
                                       "可作证据": False, "依据序号": [1]}
        before = deepcopy(data)
        model = Mock(return_value=json.dumps({"知识关联": [prop()]}))
        r = propose_links(data, discover=True, model=model)
        self.assertEqual(before, data)
        model.assert_called_once()
        p = model.call_args.args[1]
        self.assertEqual(p["对照"], [["A1", "A2"]])
        for value in ("上游的想法", "未经核实的分类", "分析员的演绎", "匹配线索"):
            self.assertNotIn(value, str(p))
        self.assertFalse(r["知识关联"])
        edge, = r["关联提案"]
        self.assertEqual(edge["原话依据"], data["原子"][1]["原话依据"])
        self.assertEqual(edge["目标原话依据"], data["原子"][0]["原话依据"])
        self.assertEqual((edge["目标版本"], edge["依据版本"]), tuple(a["版本"] for a in data["原子"]))
        self.assertEqual(edge["独立依据增量"], 0)
        self.assertFalse(edge["可作证据"])
        arrange = Mock(return_value={"结论顺序": ["A1"], "暂缓": []})
        draft = compose_memory(r, model=arrange)["复合草稿"]
        self.assertNotIn("分析员的演绎", str(arrange.call_args.args))
        row, = draft["结论"]
        detail, = row["限制"]
        self.assertEqual(detail["AI推断"]["说明"], "分析员的演绎")
        self.assertEqual(detail["处理"], "模型建议，待核实")
        self.assertFalse(row["可单独使用"] or draft["允许直接写入"])
        self.assertFalse(compose_memory(r, include_suggestions=False)["复合草稿"]["结论"])

    def test_note_may_precede_body_or_be_an_explanation(self):
        src = lines("磁场算例", {"推导 2 注": "外圈导线更长，电阻也更大。",
                                   "推导 2": "此算例各圈导线的电阻不同。"})
        r = suggest(report(src), prop("A1", "A2", "解释"))
        row, = compose_memory(r)["复合草稿"]["结论"]
        self.assertEqual(row["编号"], "A2")
        child, = row["解释"]
        self.assertEqual((child["编号"], child["展示"]), ("A1", "按需展开"))
        self.assertFalse(child["可作证据"])
        self.assertFalse(row["支持"])

    def test_same_place_does_not_decide_semantics(self):
        doc = lines("手册", {"第4页": "程序支持按列筛选。", "第4页脚注": "打印页脚列出日期。"})
        r = suggest(report(doc), prop(role="无关"))
        self.assertEqual(r["关联提案"], [])
        self.assertEqual(r["待核原话"], [])
        self.assertFalse(compose_memory(r)["复合草稿"]["结论"][0]["限制"])

    def test_unresolved_or_wrong_note_cannot_drop_qualifier(self):
        for reply in ([], [prop(role="待核")], [prop("A1", "A2")], [prop(), prop()],
                      [prop("A99", "A1")], [prop(role="支持")], [prop(role="反驳")],
                      [dict(prop(), 可作证据=True)]):
            with self.subTest(reply=reply):
                r = suggest(manual(), *reply)
                self.assertFalse(r["关联提案"] or r["知识关联"])
                row, = compose_memory(r)["复合草稿"]["结论"]
                self.assertFalse(row["可单独使用"])
                self.assertEqual(row["待核原话"][0]["编号"], "A2")
                self.assertFalse(row["支持"] or row["限制"])

    def test_cannot_redirect_a_specific_note_to_different_source(self):
        doc1 = lines("实验记录", {"表1": "本次取样发现图案有差别。", "表1注": "两组取样时刻不同。"})
        doc2 = lines("补充材料", {"表1": "另一批取样发现图案有差别。"})
        r = suggest(report(doc1, doc2), prop("A2", "A3"))
        self.assertFalse(r["关联提案"])
        a, b = compose_memory(r)["复合草稿"]["结论"]
        self.assertEqual(a["待核原话"][0]["来源"]["材料编号"], "实验记录")
        self.assertFalse(b["限制"])

    def test_suggestion_missing_or_changed_stops_affected_claims(self):
        for action in ("删去", "换关系", "改版本", "改引文"):
            with self.subTest(action=action):
                r = suggest(manual(), prop())
                item = r["关联提案"][0]
                if action == "删去":
                    r["关联提案"].clear()
                elif action == "换关系":
                    item["关系"] = "解释"
                elif action == "改版本":
                    item["目标版本"] = "未核版本"
                else:
                    item["原话依据"][0]["摘句"] = "换掉的原文"
                self.assertFalse(compose_memory(r)["复合草稿"]["结论"])

    def test_old_target_must_still_be_authorized(self):
        old = existing("泵房支持远程读数。")
        new = lines("勘注", {"说明": "泵房远程读数仅开放给内部终端。"})
        data = report(new, old=[old])
        r = suggest(data, prop("A1", "K1"))
        row, = compose_memory(r)["复合草稿"]["结论"]
        self.assertEqual((row["编号"], row["限制"][0]["编号"]), ("K1", "A1"))
        for item, check in ((data, propose_links), (r, compose_memory)):
            item["旧记录"][0]["可读"] = False
            model = Mock()
            with self.assertRaises(ValueError):
                check(item, model=model, **({"discover": True} if item is data else {}))
            model.assert_not_called()

    def test_origin_version_and_ambiguity_before_sending(self):
        for kind in ("错版本", "同一原件不同版", "重复对照", "原话变更"):
            with self.subTest(kind=kind):
                r = manual()
                if kind == "错版本":
                    r["对照"][0]["旧版本"] = "已失效"
                elif kind == "同一原件不同版":
                    r = report(lines("手册", {"第5页": "仅支持手动更新。"}),
                               old=[existing("支持更新。", name="手册", 来源={"材料编号": "手册", "版本": 2})])
                elif kind == "重复对照":
                    r["对照"].append(r["对照"][0])
                else:
                    r["原子"][1]["原话依据"][0]["摘句"] = "替换"
                model = Mock()
                result = propose_links(r, model=model, discover=True)
                model.assert_not_called()
                self.assertFalse(result["关联提案"])
