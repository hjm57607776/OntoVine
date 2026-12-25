"""Offline wiring tests. Model doubles exercise permissions and grouping, not model quality."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from formation.analyzer import from_document
from formation.lead_workflow import run_compact_workflow
from formation.ontology_pairs import approved_index
from formation.organizer_compare import compare_memories, _visible
from formation.organizer_composite import compose_memory
from formation.organizer_links import propose_links
from formation.organizer_ontology import propose_ontology
from team_memory.memory_graph import build_graph
from team_memory.memory_hub import documents, examples, replay, MemoryHub
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy
from tests.test_graph_recall import Trials
from tests.test_memory_store import extract
from tests.test_organizer_compare import existing, handoff
from tests.test_organizer_ontology import draft


def proposal(*_):
    d = draft("圆管截面平均速度")
    d["概念"][0].update(依据=["A1", "A2"], 含义="圆管横断面内的面积加权均值")
    return d


def suggestion(e="A2", t="A1", role="解释"):
    return dict(知识关联=[dict(依据编号=e, 目标编号=t, 关系=role, 理由="针对主句的说明，须核原文。")])


class OntologyPairs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "memory.db")
        self.tax = Taxonomy(Path(tmp.name) / "catalog.db")
        self.docs = {
            "技术笔记": from_document("技术笔记", 1, {"方法": "圆管流速按截面积加权求平均。"}),
            "理论推导": from_document("理论推导", 1, {"推导": "半径越大，等宽环带占比越高。"}),
        }
        self.enterContext(patch("team_memory.retrieval.dense_scores", return_value={}))

    def flow(self, link, **options):
        return run_compact_workflow("如何计算平均值？", self.docs, analyzer_model=extract,
                                    ontology_model=proposal, links_model=link, **options)

    def test_05_to_06_to_07_and_database_without_text_overlap(self):
        model = Mock(return_value=suggestion())
        baseline = self.flow(model, ontology_pairs=False)
        model.assert_not_called()
        self.assertEqual(len(baseline["复合草稿"]["结论"]), 2)
        out = self.flow(model)
        model.assert_called_once()
        self.assertEqual(out["整理报告"]["对照"], [])
        self.assertEqual(out["简报"]["本体补查数"], 1)
        self.assertEqual(out["简报"]["补查关联提案数"], 1)
        self.assertEqual(out["简报"]["已核关联数"], 0)
        context = model.call_args.args[1]
        self.assertEqual(context["对照"], [["A1", "A2"]])
        self.assertEqual(context["本体线索"][0]["共同概念"], ["圆管截面平均速度"])
        self.assertNotIn("圆管横断面内的面积加权均值", str(context))
        root, = out["复合草稿"]["结论"]
        why, = root["解释"]
        self.assertFalse(why["可作证据"])
        self.assertEqual(why["独立依据增量"], 0)
        self.store.save_draft(out, self.docs)
        self.assertFalse(self.store.visible(self.docs))
        item, = self.store.pending(self.docs)
        self.assertEqual(item["explanations"][0]["refs"][0]["材料编号"], "理论推导")
        self.store.decide(item["id"], "accept", self.docs, checked=True)
        self.assertEqual(len(self.store.visible(self.docs)), 1)
        self.assertFalse(self.store.visible({"技术笔记": self.docs["技术笔记"]}))

    def test_only_comparison_permission_never_automatic_merge(self):
        for role in ("无关", "待核", "支持", "反驳"):
            out = self.flow(Mock(return_value=suggestion(role=role)))
            self.assertEqual(len(out["复合草稿"]["结论"]), 2)
            self.assertFalse(out["整理报告"]["关联提案"])
        for options in (dict(verify=lambda *_: {"条件": "不同"}),
                        dict(recall_policy={"batch_limit": 0}), dict(discover_links=False)):
            no = Mock()
            self.flow(no, **options)
            no.assert_not_called()

    def test_team_route_supplies_extra_pair_to_06_and_only_the_group_to_07(self):
        calls = {}

        class Offline:
            name = "offline-contract-test"

            def __call__(self, system, data):
                if "允许整理" in data:
                    return dict(批次=[data["材料编号"]], 整理=True)
                if "本轮消息" in data:
                    return extract(system, data)
                if "新记录" in data:
                    return dict(旧错已证实=False, 判定=8, 理由="待核对。")
                if "已有类" in data:
                    result = proposal()
                    result["概念"][0]["依据"] = ["A1", "A6"]
                    return result
                if "对照" in data:
                    calls["06"] = data
                    return suggestion("A6", "A1")
                calls["07"] = data
                return dict(结论顺序=[r["编号"] for r in data["结论"]], 暂缓=[])

        h = MemoryHub(self.store.path.with_name("hub.sqlite"), "member", model_port=Offline())
        message = "圆管流速按截面积加权求平均。\n曲线采样保存于本机。\n水温固定为二十度。\n气体物性需要换算。\n试验按三组重复。\n半径越大，等宽环带占比越高。"
        summary = h.route("form", dict(space="team", message=message, question="如何做换算？", send=True))
        self.assertEqual((summary["extra_pairs"], summary["extra_links"]), (1, 1))
        self.assertIn(["A1", "A6"], calls["06"]["对照"])
        self.assertEqual(calls["06"]["本体线索"][0]["编号"], ["A1", "A6"])
        self.assertEqual(set(calls["07"]), {"问题", "结论"})
        self.assertEqual(calls["07"]["结论"][0]["解释"][0]["编号"], "A6")
        state = h.route("state", {"space": "team"})
        self.assertEqual(len(state["pending"]), 5)
        self.assertFalse(state["visible"])
        row, = [p for p in state["pending"] if p["explanations"]]
        self.assertEqual(row["explanations"][0]["refs"][0]["位置"], "成员原话 · 第 6 行")

    def test_cannot_override_reviewed_pair_or_rebind_after_05(self):
        r = self.flow(Mock(return_value=suggestion()))["整理报告"]
        for key in ("本体提案", "本体对照", "原子"):
            copy = deepcopy(r)
            copy[key].clear()
            with self.assertRaises(ValueError):
                compose_memory(copy)
        for value in ("不同", "不相容"):
            copy = deepcopy(r)
            a, b = copy["原子"]
            copy["对照"] = [dict(新编号="A1", 旧编号="A2", 新版本=a["版本"], 旧版本=b["版本"],
                                 条件=value, 结论=value, 关系=None, 待核=True)]
            no = Mock()
            propose_links(copy, model=no, discover=True)
            no.assert_not_called()
        r["本体提案"][0]["候选"]["名称"] = "替换了内容"
        never = Mock()
        propose_links(r, model=never, discover=True)
        never.assert_not_called()

    def test_three_archived_scenarios_withhold_original_model_suggestions(self):
        # No stored 06 response is replayed against a new request. Only test
        # whether the selector can recover the pair IDs, not prediction quality.
        totals = {}
        for case in examples():
            report = replay(case)["整理报告"]
            wanted = {frozenset((x["依据编号"], x["目标编号"])) for x in report["关联提案"]}
            original = propose_links(report, discover=True)
            self.assertFalse(any(h["补查"] for h in original["本体对照"]))
            if case["id"] == "2":
                hit = next(h for h in original["本体对照"] if h["共同关系"])
                self.assertEqual(hit["共同关系"][0], ["截面均速", "截面均速为中心峰值的比例", "中心峰值"])
            report["对照"] = [x for x in report["对照"]
                            if frozenset((x["新编号"], x["旧编号"])) not in wanted]
            report["关联提案"] = []
            for enabled in (False, True):
                result = propose_links(report, discover=True, ontology_pairs=enabled)
                found = {frozenset(h["编号"]) for h in result.get("本体对照", []) if h["补查"]}
                self.assertFalse(result["知识关联"], "candidate selection cannot approve an edge")
                if not enabled:
                    self.assertFalse(found, "the control arm must not use ontology hints")
            self.assertFalse(found - wanted, "A table note must stay with its own body")
            totals[case["id"]] = len(wanted), len(found)
        self.assertEqual(totals, {"1": (2, 1), "2": (1, 1), "3": (1, 1)})

    def test_real_approved_graph_old_target_inherits_previous_limits(self):
        case = next(c for c in examples() if c["id"] == "3")
        docs = documents(case)
        self.store.save_draft(replay(case), docs)
        old, = self.store.pending(docs)
        self.store.decide(old["id"], "accept", docs, checked=True)
        selected = next(x for x in self.tax.state(self.store, docs)["pending"]
                        if x["candidate"].get("名称") == "离线导出")
        self.tax.decide(self.store, docs, selected["id"], "accept", checked=True)
        new = {"补遗": from_document("补遗", 1, {"正文": "断网时另存文件须管理员授权。"})}
        old_rows = self.store.existing(docs)
        def run(link, visible, **opts):
            view = self.tax.state(self.store, docs)
            return run_compact_workflow(
                "断网怎么办？", new, existing=old_rows, current_sources={**docs, **new},
                recall=lambda *_: [], analyzer_model=extract, ontology_model=lambda *_: draft("离线导出"),
                links_model=link, approved_index=approved_index(build_graph(visible, view)),
                classes=view["classes"], relations=view["relations"], **opts)
        visible = self.store.visible(docs)
        no = Mock()
        run(no, visible, ontology_pairs=False)
        run(no, [])
        run(no, visible, recall_policy={"limit": 0})
        no.assert_not_called()
        reverse = run(Mock(return_value=suggestion(old["id"], "A1")), visible)
        self.assertFalse(reverse["整理报告"]["关联提案"])
        model = Mock(return_value=suggestion("A1", old["id"], "限制"))
        out = run(model, visible)
        model.assert_called_once()
        self.assertEqual(len(model.call_args.args[1]["旧记录"]), 2)
        self.assertEqual(out["简报"]["本体补查数"], 1)
        combined = {**docs, **new}
        self.store.save_draft(out, combined)
        pending, = self.store.pending(combined)
        self.assertEqual(len(pending["limits"]), 2)
        self.assertEqual(len(self.store.visible(combined)[0]["limits"]), 1)
        self.store.decide(pending["id"], "accept", combined, checked=True)
        self.assertEqual(len(self.store.visible(combined)[0]["limits"]), 2)
        self.assertFalse(self.store.visible(new))

    def test_one_reviewed_hop_without_a_shared_concept(self):
        trials = Trials()
        trials.trial("甲", "减小首层网格高度后误差降低。")
        _, graph = trials.project()
        pool = _visible([existing("实验中确实做过调整。", "甲")])
        before = compare_memories("如何减小误差？", [
            handoff("测量", "壁面切向力超差。"), handoff("试算", "调整边界层第一排单元尺寸。")])
        ontology = draft("剪切应力偏差", "首层网格高度")
        ontology["概念"][1]["依据"] = ["A2"]
        r = propose_ontology(before, model=lambda *_: ontology)
        def lookup(g, old):
            out = propose_links(r, discover=True, pool=old, approved=approved_index(g))
            return [h["关联路径"] for h in out.get("本体对照", []) if set(h["编号"]) == {"A1", "A2"}]
        self.assertEqual(lookup(graph, pool), [[["剪切应力偏差", "排查时试调", "首层网格高度"]]])
        self.assertFalse(lookup(graph, {}))
        self.assertFalse(lookup(graph, _visible([existing("过期记录", "甲", version=2)])))
        graph["edges"][0]["polarity"] = "否定"
        self.assertFalse(lookup(graph, pool))

    def test_capacity_is_bounded_and_no_unconfirmed_links_are_invented(self):
        many = [handoff(str(i), f"这是一项观察{i}。") for i in range(16)]
        comparison = compare_memories("哪些观察？", many, policy={"batch_limit": 1})
        comparison["对照"] = []
        p = draft("同一观察项")
        p["概念"][0]["依据"] = [a["编号"] for a in comparison["原子"]]
        r = propose_ontology(comparison, model=lambda *_: p)
        first = propose_links(r, discover=True)
        self.assertTrue(first["本体补查截断"])
        self.assertLessEqual(len(first["本体对照"]), 8)
        self.assertEqual(first["本体对照"], propose_links(r, discover=True)["本体对照"])
        self.assertFalse(first["知识关联"] or first["关联提案"])
