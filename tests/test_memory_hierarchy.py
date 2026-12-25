"""Full stage / approve / apply / revoke with deterministic model stand-ins."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from formation.organizer_ontology import _catalog
from team_memory import memory_induction, ontology_dream
from team_memory.memory_cycle import ActiveDefinitions
from team_memory.memory_graph import build_graph
from team_memory.memory_taxonomy import Taxonomy, _id


class Sources:
    """Expose only the requested records, like the authorized store adapter."""

    def __init__(self):
        self.definitions, self.rows = [], {}

    def add(self, name, text, kind, **fields):
        ref = dict(材料编号=name, 位置="正文", 版本=1, 摘句=text)
        row = dict(id="M"+name, version=1, claim=text, refs=[ref], limits=[], explanations=[])
        self.rows[row["id"]] = row
        item = dict(batch_id="B"+name, 类型=kind, 隔离=False, 建议="待复核",
                    候选=dict(依据=["A1"], **fields), used_ids=[row["id"]],
                    依据明细=[dict(编号="A1", 版本=1, 来源=dict(材料编号=name, 版本=1), 原话依据=[ref])])
        self.definitions.append(item)
        return _id(item)

    def visible(self, docs):
        return [deepcopy(r) for k, r in self.rows.items() if k in docs]

    def taxonomy_sources(self, docs):
        return [deepcopy(p) for p in self.definitions if set(p["used_ids"]) <= docs]


def induce(_, payload):
    if payload["stage"] == "discover":
        return dict(pairs=[])
    ids = {c["name"]: c["id"] for c in payload["classes"]}
    result = []
    for pair in payload["pairs"]:
        d = dict(id=pair["id"], decision="unrelated", child="", parent="", reason="无从属", edges=[])
        if {pair["left"], pair["right"]} == {ids.get("压力传感器"), ids.get("传感器")}:
            witness = pair["shared"][0]
            d.update(decision="subclass", child=ids["压力传感器"], parent=ids["传感器"],
                     reason="按被测量类型细分。", edges=witness["left"] + witness["right"])
        result.append(d)
    return dict(decisions=result)


def dream(_, payload):
    return dict(reviews=[dict(n=c["n"], verdict="supported", refs=[1, 2],
                              reason="已确认定义和同一部件在两份装配记录中的用途。")
                         for c in payload["cases"]])


class HierarchyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tax = Taxonomy(Path(temp.name) / "taxonomy.sqlite3")
        self.store = Sources()
        self.child = self.store.add("child", "测压的传感器。", "概念",
                                    名称="压力传感器", 含义="测压的传感器", 上位="")
        self.parent = self.store.add("parent", "感知被测量的元件。", "概念",
                                     名称="传感器", 含义="感知被测量的元件", 上位="",
                                     要素=dict(定义={"传感器":"测量元件"}, 属性={"编码":"文本"}, 约束={}, 关系={}))
        bench = self.store.add("device", "试验设备。", "概念", 名称="平台", 含义="试验设备", 上位="")
        a = self.store.add("left", "压力传感器装配在平台上。", "关系",
                           名称="安装于", 起点="压力传感器", 终点="平台")
        b = self.store.add("right", "传感器可以部署到平台。", "关系",
                           名称="部署于", 起点="传感器", 终点="平台")
        x = self.store.add("X", "P20 安装于 X1。", "说法", 主语="压力传感器", 关系="安装于",
                           宾语="平台", 限定="主语实例：P20；宾语实例：X1", 极性="肯定")
        y = self.store.add("Y", "P20 部署于 X1。", "说法", 主语="传感器", 关系="部署于",
                           宾语="平台", 限定="主语实例：P20；宾语实例：X1", 极性="肯定")
        self.witness = y
        for ident in [self.child, self.parent, bench, a, b, x, y]:
            self.tax.decide(self.store, self.docs, ident, "accept", checked=True)

    @property
    def docs(self):
        return set(self.store.rows)

    def reports(self, model=dream):
        catalog = self.tax.state(self.store, self.docs)
        graph = build_graph(self.store.visible(self.docs), catalog)
        result = memory_induction.induce(graph, catalog, induce)
        return result, ontology_dream.review(graph, catalog, result, model)

    def stage(self):
        result, report = self.reports()
        self.assertEqual(self.tax.stage_hierarchy(self.store, self.docs, result, report), 1)
        self.assertEqual(self.tax.stage_hierarchy(self.store, self.docs, result, report), 0)
        row, = self.tax.hierarchy(self.store, self.docs)["pending"]
        return row

    def parent_of(self, store=None, docs=None):
        view = self.tax.context(store or self.store, self.docs if docs is None else docs)
        return next(c["上位"] for c in view["classes"] if c["编号"] == self.child)

    def approve(self):
        row = self.stage()
        status = self.tax.decide_hierarchy(self.store, self.docs, row["id"], "accept", checked=True)
        self.assertEqual(status, "accepted")
        return row["id"]

    def test_no_automatic_promotion_or_free_text_in_the_audit_database(self):
        row = self.stage()
        self.assertEqual(self.parent_of(), "")
        self.assertEqual(row["child_label"], "压力传感器")
        self.assertEqual(len(row["evidence"]), 2)
        self.assertEqual(row["used_ids"], ["MX", "MY"])
        with self.tax._connect() as db:
            data = str(json.loads(db.execute("SELECT manifest FROM hierarchies").fetchone()[0]))
            for token in ("P20", "装配记录", "测压的传感器", "按被测量类型"):
                self.assertNotIn(token, data)
        for checked in (False, 1, "yes"):
            with self.assertRaises(ValueError):
                self.tax.decide_hierarchy(self.store, self.docs, row["id"], "accept", checked=checked)
        with self.assertRaises(PermissionError):
            self.tax.decide(self.store, self.docs, row["id"], "accept", checked=True)
        with self.assertRaises(PermissionError):
            self.tax.decide_hierarchy(self.store, self.docs, self.child, "accept", checked=True)
        self.assertEqual(self.tax.decide_hierarchy(self.store, self.docs, row["id"], "reject"), "rejected")
        self.assertFalse(self.tax.hierarchy(self.store, self.docs)["pending"])
        self.assertEqual(self.parent_of(), "")

    def test_apply_reopen_recheck_and_retire(self):
        ident = self.approve()
        self.tax = Taxonomy(self.tax.path)
        self.assertEqual(self.parent_of(), self.parent)
        catalog = self.tax.state(self.store, self.docs)
        child = next(c for c in catalog["active"] if c["id"] == self.child)
        self.assertEqual(child["candidate"]["上位"], "")  # Original 05 is untouched.
        _, expanded = _catalog(catalog["classes"], catalog["relations"])
        self.assertEqual(expanded[self.child][0]["属性·编码"], "文本")
        graph = build_graph(self.store.visible(self.docs), catalog)
        n = next(n for n in graph["nodes"] if n["id"] == self.child)
        self.assertEqual(n["hierarchy"]["id"], ident)
        self.assertIn(self.parent, n["lineage"])
        self.assertEqual(len(graph["edges"]), 2)
        result, report = self.reports()
        self.assertEqual(report["reviews"][0]["origin"], "existing")
        self.assertEqual(report["reviews"][0]["id"], ident)
        self.assertEqual(report["reviews"][0]["decision"], "retain")
        self.assertEqual(self.tax.stage_hierarchy(self.store, self.docs, result, report), 0)
        self.assertEqual(self.tax.decide_hierarchy(self.store, self.docs, ident, "retire"), "retired")
        self.assertEqual(self.parent_of(), "")
        self.assertFalse(self.tax.hierarchy(self.store, self.docs)["active"])

    def test_downstream_statement_requires_the_independent_approval(self):
        ident = self.approve()
        new = self.store.add("new", "P22 部署于 X1。", "说法", 主语="压力传感器", 关系="部署于",
                             宾语="平台", 限定="主语实例：P22；宾语实例：X1", 极性="肯定")
        self.tax.decide(self.store, self.docs, new, "accept", checked=True)
        def statements():
            view = self.tax.state(self.store, self.docs)
            return [e["ids"][0] for e in build_graph(self.store.visible(self.docs), view)["edges"]]
        self.assertIn("Mnew", statements())
        self.tax.decide_hierarchy(self.store, self.docs, ident, "retire")
        self.assertNotIn("Mnew", statements())
        self.assertEqual([p["id"] for p in self.tax.state(self.store, self.docs)["paused"]], [new])
        reopened = self.approve()
        self.assertNotEqual(ident, reopened)
        self.assertNotIn("Mnew", statements())

    def test_related_update_requires_fresh_review_even_for_the_same_witnesses(self):
        stale = self.stage()
        additional = self.store.add("changed", "P25 未安装于 X2。", "说法",
                                    主语="压力传感器", 关系="安装于", 宾语="平台",
                                    限定="主语实例：P25；宾语实例：X2", 极性="否定")
        self.tax.decide(self.store, self.docs, additional, "accept", checked=True)
        self.assertFalse(self.tax.hierarchy(self.store, self.docs)["pending"])
        with self.assertRaises(PermissionError):
            self.tax.decide_hierarchy(self.store, self.docs, stale["id"], "accept", checked=True)
        fresh = self.stage()
        self.assertNotEqual(fresh["id"], stale["id"])
        self.assertEqual(fresh["edges"], stale["edges"])
        self.tax.decide_hierarchy(self.store, self.docs, fresh["id"], "accept", checked=True)
        self.assertEqual(self.parent_of(), self.parent)

    def test_unrelated_new_class_does_not_churn_the_queue(self):
        row = self.stage()
        extra = self.store.add("other", "几何尺寸。", "概念", 名称="尺寸", 含义="几何尺寸", 上位="")
        self.tax.decide(self.store, self.docs, extra, "accept", checked=True)
        self.assertEqual(self.tax.hierarchy(self.store, self.docs)["pending"][0]["id"], row["id"])

    def test_stale_report_dream_rejection_or_forged_evidence(self):
        result, report = self.reports(model=None)
        self.assertEqual(self.tax.stage_hierarchy(self.store, self.docs, result, report), 0)
        result, report = self.reports()
        forged = deepcopy(report)
        forged["proposals"][0]["edges"] = ["fake"]
        with self.assertRaises(ValueError):
            self.tax.stage_hierarchy(self.store, self.docs, result, forged)
        self.store.rows["MY"]["version"] = 2
        with self.assertRaises(PermissionError):
            self.tax.stage_hierarchy(self.store, self.docs, result, report)
        self.assertFalse(self.tax.hierarchy(self.store, self.docs)["pending"])

    def test_source_withdrawal_filtered_revisions_and_stale_graph(self):
        ident = self.approve()
        old = self.tax.state(self.store, self.docs)
        limited = self.docs - {"MY"}
        restricted = ActiveDefinitions(self.store, limited)
        for store, docs in ((self.store, limited), (restricted, self.docs)):
            self.assertEqual(self.parent_of(store, docs), "")
            self.assertFalse(any(self.tax.hierarchy(store, docs).values()))
            with self.assertRaises(PermissionError):
                self.tax.decide_hierarchy(store, docs, ident, "retire")
        graph = build_graph(self.store.visible(limited), old)
        node = next(n for n in graph["nodes"] if n["id"] == self.child)
        self.assertEqual(node["parent"], "")
        self.assertNotIn(ident, str(graph))
        self.assertNotIn("MY", str(graph))
        self.assertEqual(self.parent_of(), self.parent)
        self.tax.decide(self.store, self.docs, self.witness, "retire")
        self.assertEqual(self.parent_of(), "")

    def test_second_source_read_prevents_acceptance_after_change(self):
        row = self.stage()
        original = self.store.visible
        def changing(docs):
            self.store.visible = lambda d: original(d - {"MY"})
            return original(docs)
        self.store.visible = changing
        with self.assertRaises(PermissionError):
            self.tax.decide_hierarchy(self.store, self.docs, row["id"], "accept", checked=True)
        self.store.visible = original
        self.assertEqual(self.parent_of(), "")
        self.assertEqual(len(self.tax.hierarchy(self.store, self.docs)["pending"]), 1)

    def test_concurrent_double_review(self):
        row = self.stage()
        def accept(_):
            try:
                return self.tax.decide_hierarchy(self.store, self.docs, row["id"], "accept", checked=True)
            except PermissionError:
                return "changed"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(accept, [0,1]), ["accepted", "changed"])


if __name__ == "__main__":
    unittest.main()
