"""已核本体和原件的离线投影。边界样本使用与生产相同的状态字典。"""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from team_memory.memory_graph import build_graph, row_fingerprint
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy
from tests.test_memory_store import workflow, sources, NOTE


def part(key, claim, pos="正文"):
    return dict(claim=claim, refs=[dict(材料编号=key, 位置=pos, 版本=1, 摘句=claim)])


def judgment(key, claim, guard=None):
    return dict(id=key, version=1, **part(key, claim), explanations=[],
                limits=[] if not guard else [part(key, guard, "脚注")])


class MemoryGraphTests(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        self.tax = dict(classes=[], relations=[], active=[], pending=[], paused=[])
        self.concept("P", "网格参数")
        self.concept("C", "首层厚度", "P")
        self.concept("W", "壁面分辨率")
        self.tax["relations"].append(dict(编号="R", 名称="影响", 起点="P", 终点="W"))
        self.approve("R", "关系", "网格参数影响壁面分辨率。", 名称="影响", 起点="网格参数", 终点="壁面分辨率")

    def approve(self, key, kind, claim, guard=None, **candidate):
        row = self.rows[key] = judgment(key, claim, guard)
        item = dict(id=key, kind=kind, candidate=dict(依据=["A1"], **candidate), used_ids=[key],
                    evidence=[dict(编号="A1", 版本="候选:草稿指纹", 来源=dict(材料编号=key, 版本=1),
                                   原话依据=deepcopy(row["refs"]))])
        self.tax["active"].append(item)
        return item

    def concept(self, key, label, parent=""):
        parent_name = next((c["名称"] for c in self.tax["classes"] if c["编号"] == parent), "")
        self.tax["classes"].append(dict(编号=key, 名称=label, 上位=parent, 含义=label+"定义", 别名=[]))
        self.approve(key, "概念", label+"定义", 名称=label, 上位=parent_name, 含义=label+"定义")

    def statement(self, key, *, polarity="肯定", qualifier="圆管", guard=None, reverse=False):
        src, dst = ("壁面分辨率", "首层厚度") if reverse else ("首层厚度", "壁面分辨率")
        text = qualifier+"中"+src+("不" if polarity == "否定" else "")+"影响"+dst+"。"
        return self.approve(key, "说法", text, guard, 主语=src, 宾语=dst, 关系="影响",
                            极性=polarity, 限定=qualifier)

    def graph(self):
        return build_graph(list(self.rows.values()), self.tax)

    def test_inherited_type_and_direction_are_checked_without_generating_extra_facts(self):
        self.statement("A")
        self.statement("B", reverse=True)
        self.statement("X", polarity="不明")
        self.rows["A"]["explanations"].append(part("A", "这是另一处解释。", "注释"))
        before = deepcopy((self.rows, self.tax))
        graph = self.graph()
        self.assertEqual(before, (self.rows, self.tax))
        self.assertEqual(json.loads(json.dumps(graph)), graph)
        edge, = graph["edges"]
        self.assertEqual((edge["source"], edge["target"], edge["ids"]), ("C", "W", ["A"]))
        self.assertEqual(graph["statements"]["A"]["explanations"][0]["refs"][0]["位置"], "注释")
        self.assertEqual(graph["fingerprints"]["A"], row_fingerprint(self.rows["A"]))
        self.rows["A"]["explanations"][0]["claim"] += "补充"
        self.assertNotEqual(graph["fingerprints"]["A"], self.graph()["fingerprints"]["A"])
        del self.rows["P"]
        self.assertFalse(self.graph()["edges"])
        self.assertEqual([n["id"] for n in self.graph()["nodes"]], ["W"])

    def test_duplicate_assertions_keep_separate_evidence_qualifiers_polarity_and_guard(self):
        for key in ("A", "B"):
            self.statement(key)
        self.statement("C1", guard="只在稳态下验证。")
        self.statement("D", qualifier="平行板")
        self.statement("E", polarity="否定")
        graph = self.graph()
        self.assertEqual(len(graph["edges"]), 4)
        edge, = [e for e in graph["edges"] if e["ids"] == ["A", "B"]]
        self.assertEqual([a["evidence"][0]["refs"][0]["材料编号"] for a in edge["assertions"]], ["A", "B"])
        self.assertTrue(any("稳态" in e["limits"] for e in graph["edges"]))
        self.assertTrue(any(e["polarity"] == "否定" for e in graph["edges"]))
        del self.rows["A"]
        same, = [e for e in self.graph()["edges"] if e["id"] == edge["id"]]
        self.assertEqual(same["ids"], ["B"])
        self.assertEqual(len(same["assertions"]), 1)

    def test_unapproved_unreadable_stale_or_unanchored_cannot_supply_a_fact(self):
        for key in ("pending", "paused"):
            self.statement(key)
            self.tax[key].append(self.tax["active"].pop())
        for key in ("blocked", "old", "quote", "owner", "missing", "hidden", "guard"):
            self.statement(key, guard="试算条件")
        self.rows["blocked"]["status"] = "pending"
        self.rows["old"]["refs"][0]["版本"] += 1
        self.rows["quote"]["refs"][0]["位置"] = "新位置"
        self.tax["active"][-4]["used_ids"].append("另一份未授权原件")
        self.rows["missing"]["refs"] = []
        self.rows["hidden"]["refs"][0]["可见"] = False
        self.rows["guard"]["limits"][0]["refs"][0]["有效"] = False
        self.assertFalse(self.graph()["edges"])
        self.assertNotIn("另一份未授权原件", str(self.graph()))
        self.assertNotIn("blocked", self.graph()["bindings"])
        self.assertFalse(build_graph([], self.tax)["nodes"])

    def test_approved_global_and_local_aliases_do_not_create_facts_from_mentions(self):
        self.approve("A", "别名", "第一层高度也称首层厚度。", 原词="第一层高度", 对应="首层厚度", 范围="通用")
        self.approve("B", "别名", "本次试算简称为厚度项。", 原词="厚度项", 对应="首层厚度", 范围="本次试算")
        node = self.tax["classes"][1]
        node.update(别名=["第一层高度", "未审别名"], 限定别名=[dict(原词="厚度项", 范围="本次试算")])
        self.rows["new"] = judgment("new", "第一层高度与壁面分辨率都尚未敲定。")
        self.rows["local"] = dict(judgment("local", "厚度项和未审别名。"), concepts=["首层厚度"])
        graph = self.graph()
        child = next(n for n in graph["nodes"] if n["id"] == "C")
        self.assertEqual(child["aliases"], ["第一层高度"])
        self.assertEqual(child["scoped_aliases"][0]["scope"], "本次试算")
        self.assertNotIn("未审别名", str(child))
        self.assertEqual(graph["bindings"]["new"], ["C", "W"])
        self.assertTrue(all(r["kind"] == "mention" for r in graph["binding_details"]["new"]))
        self.assertFalse(graph["bindings"]["local"])
        self.assertFalse(graph["edges"])
        self.approve("Z", "别名", "冲突的解释", 原词="第一层高度", 对应="壁面分辨率", 范围="通用")
        self.tax["classes"][2]["别名"].append("第一层高度")
        self.assertEqual(self.graph()["bindings"]["new"], ["W"])

    def test_real_approved_judgment_and_its_footnote(self):
        def model(*_):
            return dict(
                概念=[dict(名称="版本", 含义="产品的版本。", 类型="类别", 上位="", 依据=["A1"]),
                      dict(名称="离线导出", 含义="离线导出。", 类型="类别", 上位="", 依据=["A1","A2"])],
                关系=[dict(名称="允许", 起点="版本", 终点="离线导出", 依据=["A1"])],
                说法=[dict(主语="版本", 关系="允许", 宾语="离线导出", 限定="本地记录", 极性="肯定", 依据=["A1","A2"])],
                别名=[], 待核=[])
        with TemporaryDirectory() as temp:
            store = MemoryStore(Path(temp)/"m.db")
            tax = Taxonomy(Path(temp)/"t.db")
            docs = sources()
            store.save_draft(workflow(docs, ontology_model=model), docs)
            store.decide(store.pending(docs)[0]["id"], "accept", docs, checked=True)
            self.assertFalse(build_graph(store.visible(docs), tax.state(store, docs))["nodes"])
            for _ in range(4):
                item = tax.state(store, docs)["pending"][0]
                tax.decide(store, docs, item["id"], "accept", checked=True)
            view = tax.state(store, docs)
            edge, = build_graph(store.visible(docs), view)["edges"]
            self.assertIn(NOTE, edge["limits"])
            self.assertEqual(edge["assertions"][0]["evidence"][1]["refs"][0]["位置"], "表1脚注")
            self.assertFalse(build_graph(store.visible(sources(version=3)), view)["nodes"])
            self.assertFalse(build_graph(store.visible({}), view)["nodes"])
