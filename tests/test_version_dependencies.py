"""跨版本核对仅用虚构原文、内存快照和离线回调。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from formation.analyzer import from_document
from formation.lead_workflow import run_workflow
from formation.organizer_compare import _located, _visible, compare_memories
from formation.version_dependencies import pin_record, review_versions
from tests.test_lead_improvements import extract
from tests.test_organizer_compare import existing, handoff


BODY = "允许导出。"
NOTE = "只限已归档内容。"


def doc(body=BODY, *, version=1, **extra):
    return from_document("手册", version, {"表1": body, **extra})


def old(**changes):
    return existing(BODY, name="手册", **changes)


def compare(rows, sources, **options):
    return compare_memories("查阅条件", [handoff("新版说明", "请核实适用范围。")],
                            existing=rows, current_sources=sources, **options)


class SourceBinding(unittest.TestCase):
    def test_quoted_passage_and_additional_positions_are_independent(self):
        raw = old()
        text = "当前允许导出。"
        source = doc(text, 表1脚注=NOTE, 附录="限制范围。", 表2="无关。")
        original = deepcopy((raw, source))
        row = pin_record(raw, source, ["附录"])
        self.assertEqual((raw, source), original)
        self.assertEqual(set(row["原件绑定"]["引文"]), {"表1"})
        self.assertEqual(set(row["原件绑定"]["附注"]), {"表1脚注", "附录"})
        self.assertNotIn(NOTE, str(row))
        model = Mock(return_value={})
        current = doc(text, 表1脚注=NOTE, 附录="限制范围。", 表2="与引文无关的改动。")
        out = compare([row], {"原件": current}, recall=lambda *_: ["K1"], model=model)
        model.assert_called_once()
        self.assertFalse(out["筛选汇总"]["需补查"])
        for marker in (NOTE, "限制范围。", "原件绑定", "无关的改动"):
            self.assertNotIn(marker, str((model.call_args, out)))

    def test_changed_or_unavailable_source_is_never_recalled(self):
        row = pin_record(old(), doc())
        for sources in (None, [], [doc(), doc()], [doc(version=2)], [doc(version="1")],
                        [doc(), doc(version=2)], [doc("不允许导出。")],
                        [from_document("别的手册", 1, {"表1": BODY})]):
            with self.subTest(sources=sources):
                model, recall, verify = Mock(), Mock(), Mock()
                out = compare([row], sources, model=model, recall=recall, verify=verify)
                for callback in (model, recall, verify):
                    callback.assert_not_called()
                self.assertTrue(out["筛选汇总"]["需补查"])
                self.assertEqual(out["旧记录"], [])
                for marker in ("手册", "K1", BODY):
                    self.assertNotIn(marker, str(out))

    def test_legacy_lookup_does_not_establish_a_historical_binding(self):
        self.assertIn("K1", _visible([old()]))
        for sources in ([], [doc()], [doc("不允许导出。")]):
            model = Mock(return_value={})
            out = compare([old()], sources, recall=lambda *_: ["K1"], model=model)
            model.assert_not_called()
            self.assertTrue(out["筛选汇总"]["需补查"])

    def test_changed_added_removed_and_explicit_notes_hold_only_the_main_claim(self):
        before = pin_record(old(), doc(表1脚注=NOTE, 附录="旧范围。"), ["附录"])
        for current in [doc(表1脚注="新要求。", 附录="旧范围。"), doc(附录="旧范围。"),
                        doc(表1脚注=NOTE), doc(表1脚注=NOTE, 附录="新要求。"),
                        doc(表1脚注=NOTE, 附录="旧范围。", **{"表 1 脚注（六）": "新要求。"})]:
            with self.subTest(current=current):
                model, verify = Mock(return_value={}), Mock(return_value={})
                out = compare([before], [current], model=model, verify=verify, recall=lambda *_: ["K1"])
                model.assert_not_called()
                verify.assert_not_called()
                self.assertTrue(out["筛选汇总"]["需补查"])
                self.assertNotIn("新要求。", str(out))
                held = _visible([before], [current])["K1"]
                self.assertTrue(held["需补查"])
                self.assertEqual(held["处理"], "挂起")
                self.assertEqual(held["完整陈述"], BODY)

    def test_binding_detects_modified_or_deleted_evidence(self):
        before = pin_record(old(), doc(附录=NOTE), ["附录"])
        for field in ("引文", "附注"):
            changed = deepcopy(before)
            changed["原件绑定"][field].clear()
            self.assertFalse(_visible([changed], [doc()]))
        for changed in [dict(before, 完整陈述="未经核实的结论。"), dict(before, 编号="K9"),
                        dict(before, 原件绑定=None), dict(before, 版本=2, 当前版本=2)]:
            self.assertFalse(_visible([changed], [doc(附录=NOTE)]))

    def test_offsets_strict_versions_and_unique_quotes(self):
        twice = doc(BODY + BODY)
        with self.assertRaises(ValueError):
            pin_record(old(), twice)
        ref = dict(位置="表1", 摘句=BODY, 起=len(BODY), 止=2*len(BODY))
        pinned = pin_record(old(原话依据=[ref]), twice)
        self.assertIn("K1", _visible([pinned], [twice]))
        for changes in (dict(起=True), dict(起=1), dict(止=2.0), dict(版本=True),
                        dict(版本=1.0), dict(来源类型="助手"), dict(摘句=" ")):
            with self.assertRaises(ValueError):
                pin_record(old(原话依据=[{**ref, **changes}]), twice)
        with self.assertRaises(ValueError):
            pin_record(old(), doc(), ["没有授权的位置"])
        with self.assertRaises(ValueError):
            pin_record(old(), doc(), "表1")

    def test_permission_and_location_checks_also_cover_nested_fields(self):
        for bad in (dict(可读=False), dict(有效=False), dict(可见=False), dict(版本=True),
                    dict(版本=1.0), dict(原话="不得转发"), dict(来源类型="助手")):
            row = old(原话依据=[dict(位置="表1", 摘句=BODY, **bad)])
            self.assertFalse(_located(row, row["来源"]))
            self.assertFalse(_visible([row]))
        for flag in ("可读", "可见", "有效"):
            row = dict(pin_record(old(), doc()), **{flag: False})
            self.assertFalse(review_versions([row], [doc()]))
            self.assertFalse(_visible([row], [doc()]).version_gap)
            packet = handoff("报告", BODY)
            packet["候选"][0][flag] = False
            self.assertFalse(compare_memories("问题", [packet])["原子"])

    def test_forged_sources_and_duplicate_authorized_records_cannot_be_selected(self):
        source = doc()
        row = pin_record(old(), source)
        self.assertFalse(_visible([row, row], [source]))
        self.assertTrue(_visible([row, row], [source]).version_gap)
        self.assertIn("K1", _visible([row, dict(row, 可读=False)], [source]))
        forged = deepcopy(source)
        forged.current[0]["来源类型"] = "助手"
        for bad in (forged, row, source.provenance, None):
            with self.assertRaises(ValueError):
                _visible([row], [bad])

    def test_separate_note_depends_on_its_explicitly_paired_original_paragraph(self):
        position = "表 1 脚注（六）"
        row = old(完整陈述=NOTE, 原话依据=[dict(位置=position, 摘句=NOTE)])
        source = doc(**{position: NOTE, "表2": "无关正文。"})
        item = pin_record(row, source)
        self.assertFalse(_visible([item], [doc(**{position: NOTE})]).version_gap)
        for changed in [doc("不" + BODY, **{position: NOTE}),
                        from_document("手册", 1, {position: NOTE, "表2": BODY})]:
            recall, model = Mock(return_value=["K1"]), Mock(return_value={})
            out = compare_memories("查看 K1", [handoff("补充", "核实适用范围。")],
                                   existing=[item], current_sources=[changed], recall=recall, model=model)
            self.assertEqual(out["旧记录"][0]["处理"], "挂起")
            self.assertTrue(out["筛选汇总"]["需补查"])
            self.assertNotIn(BODY, str(out))
            model.assert_not_called()
            recall.assert_not_called()

    def test_multi_quote_snapshot_pairs_only_explicit_positions_and_keeps_order_local(self):
        other = "另一个范围。"
        row = old(原话依据=[dict(位置="表1", 摘句=BODY), dict(位置="表2", 摘句=other)])
        source = doc(表2=other, 表2表注="需联网。", 表1脚注=NOTE, 表3脚注="无关资料。")
        item = pin_record(row, source)
        self.assertEqual(set(item["原件绑定"]["附注"]), {"表2表注", "表1脚注"})
        reordered = doc(表1脚注=NOTE, 表2表注="需联网。", 表2=other)
        self.assertFalse(_visible([item], [reordered]).version_gap)
        changed = doc(表2=other, 表2表注="无需联网。", 表1脚注=NOTE)
        self.assertTrue(_visible([item], [changed])["K1"]["需补查"])

    def test_document_reference_metadata_cannot_carry_unapproved_passages(self):
        for changes in (dict(消息号="额外原文"), dict(相邻消息号=["不得转发"]),
                        dict(相邻消息号=[["伪造"]]), dict(消息号="D2")):
            with self.subTest(changes=changes):
                row = old(原话依据=[dict(位置="表1", 摘句=BODY, **changes)])
                with self.assertRaises(ValueError):
                    pin_record(row, doc())
        source = from_document("手册", 1, {"前言": "前言。", "表1": BODY})
        ref = dict(位置="表1", 摘句=BODY, 消息号="D2", 相邻消息号=["D1"])
        item = pin_record(old(原话依据=[ref]), source)
        # 原件的当前授权片段可以少于审核时，消息号只在原始输入内部有效。
        self.assertIn("K1", _visible([item], [doc()]))

    def test_malformed_or_outdated_handoff_does_not_expose_batch_text(self):
        for changes in (dict(版本=1, 当前版本=True), dict(序号=[]), dict(可读=False)):
            packet = handoff("册", BODY)
            packet["候选"][0].update(changes)
            result = compare_memories("问题", [packet])
            self.assertNotIn(BODY, str(result))
            self.assertTrue(result["待核"])


def ref(key, version=1):
    return {"编号": key, "版本": version}


def chain():
    records, sources = [], []
    for key, wording, refs in [("K1", BODY, []), ("K3", "汇编的操作说明。", [ref("K1")]),
                               ("K4", "依汇编编写的流程。", [ref("K3")]),
                               ("K9", "独立的说明。", [])]:
        name = "册" + key
        extras = {"表1脚注": NOTE} if key == "K1" else {}
        source = from_document(name, 1, {"表1": wording, **extras})
        sources.append(source)
        records.append(pin_record(existing(wording, key, name, 依赖=refs), source))
    return records, sources


class DependencyReview(unittest.TestCase):
    def test_upstream_changes_propagate_without_reverse_contagion(self):
        rows, sources = chain()
        baseline = deepcopy((rows, sources))
        for change in ("新文档版", "新记录版", "撤权", "撤回", "缺原件", "正文变化", "旧记录版"):
            with self.subTest(change=change):
                records, documents = deepcopy(baseline)
                if change == "新文档版":
                    documents[0] = from_document("册K1", 2, {"表1": BODY, "表1脚注": NOTE})
                elif change == "新记录版":
                    records[0] = pin_record(dict(records[0], 版本=2, 当前版本=2), documents[0])
                elif change == "撤权":
                    records[0]["可读"] = False
                elif change == "撤回":
                    records[0]["有效"] = False
                elif change == "正文变化":
                    documents[0] = from_document("册K1", 1, {"表1": "不" + BODY, "表1脚注": NOTE})
                elif change == "旧记录版":
                    records[0]["当前版本"] = 2
                else:
                    del documents[0]
                pool = _visible(reversed(records), iter(documents))
                self.assertEqual({key for key, row in pool.items() if row.get("需补查")}, {"K3", "K4"})
                self.assertEqual({key for key, row in pool.items() if row.get("处理") == "挂起"}, {"K3", "K4"})
                if change == "新记录版":
                    self.assertEqual(pool["K1"]["版本"], 2)
                    self.assertNotIn("需联读", pool["K1"])
                else:
                    self.assertNotIn("K1", str(pool))
        rows[2]["需补查"] = True
        pool = _visible(rows, sources)
        self.assertEqual([k for k, row in pool.items() if row.get("需补查")], ["K4"])
        self.assertEqual(set(pool["K3"]["需联读"]), {"K1", "K4"})
        self.assertFalse(any(row.get("需补查") for row in _visible(*baseline).values()))

    def test_held_notes_and_direct_dependents_do_not_reach_either_semantic_route(self):
        rows, sources = chain()
        sources[0] = from_document("册K1", 1, {"表1": BODY, "表1脚注": "已变更的限制。"})
        pool = _visible(rows, sources)
        self.assertEqual({k for k, r in pool.items() if r.get("需补查")}, {"K1", "K3", "K4"})
        recall = Mock(return_value=["K1", "K3", "K4", "K9"])
        model, verify = Mock(return_value={}), Mock(return_value={})
        out = compare(rows, sources, recall=recall, model=model, verify=verify)
        self.assertTrue(out["筛选汇总"]["需补查"])
        self.assertEqual([r["编号"] for r in recall.call_args.args[1]], ["K9"])
        self.assertEqual([r["旧编号"] for r in out["对照"]], ["K9"])
        with patch("team_memory.retrieval.dense_scores", return_value={"K9": 0.95}) as dense:
            compare(rows, sources, model=model, verify=verify)
        self.assertEqual(set(dense.call_args.args[1]), {"K9"})
        for cb in (recall, dense, verify, model):
            for private in (BODY, NOTE, "已变更的限制。", "汇编"):
                self.assertNotIn(private, str(cb.call_args_list))

    def test_removed_and_replaced_dependencies_cannot_bypass_review(self):
        rows, sources = chain()
        for replacement in ([], [ref("K9")], [ref("K1", True)], None):
            changed = deepcopy(rows)
            changed[1]["依赖"] = replacement
            reviewed = _visible(changed, sources)
            self.assertNotIn("K3", reviewed)
            self.assertTrue(reviewed["K4"]["需补查"])
            self.assertNotIn("需联读", reviewed["K9"])

    def test_malformed_refs_unresolved_versions_and_self_links_stay_local(self):
        for invalid in (None, "K2", [None], [ref("K1")], [ref("K2", True)],
                        [ref("K2", 1.0)], [ref("K2", "1")], [{"编号": ["K2"]}],
                        [dict(ref("K2"), 可读=False)]):
            with self.subTest(invalid=invalid):
                pool = _visible([old(依赖=invalid), old(key="K2")])
                self.assertEqual(pool["K1"]["处理"], "挂起")
                self.assertNotIn("需联读", pool["K2"])
                self.assertNotIn("需补查", pool["K2"])

    def test_cycle_and_its_dependents_hold_but_external_basis_stays_usable(self):
        rows = [old(依赖=[ref("K2"), ref("K9")]), old(key="K2", 更正=[ref("K1")]),
                old(key="K3", 依赖=[ref("K2")]), old(key="K9")]
        baseline = deepcopy(rows)
        for records in (rows, list(reversed(rows))):
            pool = _visible(records)
            self.assertEqual({k for k, r in pool.items() if r.get("处理") == "挂起"}, {"K1", "K2", "K3"})
            self.assertNotIn("需补查", pool["K9"])
            self.assertEqual(pool["K1"]["需联读"].count("K2"), 1)
        self.assertEqual(rows, baseline)

    def test_diamond_and_long_graph_use_distinct_edges_and_no_recursion(self):
        rows = [old(), old(key="K2", 依赖=[ref("K1")]*2, 限制=[ref("K1")]),
                old(key="K3", 依赖=[ref("K1")]), old(key="K4", 依赖=[ref("K2"), ref("K3")])]
        rows += [old(key=f"K{i}", 依赖=[ref(f"K{i-1}")]) for i in range(5, 1101)]
        pool = _visible(rows)
        self.assertEqual(len(pool), 1100)
        self.assertFalse(any(r.get("需补查") for r in pool.values()))
        rows[0]["可读"] = False
        held = _visible(reversed(rows))
        self.assertEqual(sum(r.get("处理") == "挂起" for r in held.values()), 1099)

    def test_main_workflow_checks_current_sources_before_read_and_organize(self):
        rows, sources = chain()
        original = deepcopy((rows, sources))
        recall = Mock(return_value=["K1", "K3", "K4", "K9"])
        analyzer = Mock(side_effect=extract)
        model = Mock(return_value={})
        links = Mock(return_value={"知识关联": []})
        compose = Mock(return_value={"结论顺序": ["A1"], "暂缓": []})
        out = run_workflow("核查 K4", {"新": from_document("补充材料", 1, {"摘要": "核对范围。"})},
                           existing=rows, current_sources=iter(sources[1:]), recall=recall,
                           analyzer_model=analyzer, compare_model=model, links_model=links,
                           composite_model=compose, target_versions={"K4": 1}, compact_context=True)
        self.assertTrue(out["简报"]["需补查"])
        self.assertEqual(set(out["简报"]["待补查旧记录"]), {"K3", "K4"})
        self.assertFalse(out["简报"]["已整理"])
        self.assertEqual([r["旧编号"] for r in out["整理报告"]["对照"]], ["K9"])
        self.assertNotIn("K1", str(out))
        for cb in (recall, analyzer, model, links, compose):
            self.assertTrue(cb.called)
            for marker in (BODY, "汇编", NOTE):
                self.assertNotIn(marker, str(cb.call_args_list))
        self.assertEqual((rows, sources), original)
