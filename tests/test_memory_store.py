"""真实 08 流程、离线模型替身和独立临时库。没有生产原件或外部请求。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from formation.analyzer import from_document
from formation.lead_workflow import run_compact_workflow
from formation.version_dependencies import review_versions
from team_memory.memory_store import MemoryStore


BODY = "该版本可以离线导出。"
NOTE = "该版本只允许导出本地记录。"


def sources(version=2, body=BODY, note=NOTE, **extra):
    parts = {"表1": body}
    if note:
        parts["表1脚注"] = note
    return {"手册": from_document("手册", version, {**parts, **extra})}


def extract(_, data):
    rows = [dict(完整陈述=m["原话"], 原话依据=[dict(消息号=m["消息号"], 摘句=m["原话"])])
            for m in data["本轮消息"]]
    return dict(候选=rows, 待澄清=[])


def workflow(docs, role="限制", **kwargs):
    def suggest(*_):
        return dict(知识关联=[dict(依据编号="A2", 目标编号="A1", 关系=role, 理由="需要联读。")])

    with patch("team_memory.retrieval.dense_scores", return_value={}):
        return run_compact_workflow("能否离线导出？", docs, analyzer_model=extract,
                                    links_model=suggest if role else None, **kwargs)


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "review.sqlite"
        self.store = MemoryStore(self.path)
        self.docs = sources()
        self.report = workflow(self.docs)

    def _save(self):
        batch = self.store.save_draft(self.report, self.docs)
        item, = self.store.pending(self.docs)
        self.assertEqual(item["batch_id"], batch)
        return item["id"]

    def test_checked_publish_reopens_and_reenters_04(self):
        original = deepcopy(self.report)
        ident = self._save()
        self.assertEqual(original, self.report)
        self.assertFalse(self.store.visible(self.docs))
        self.assertFalse(self.store.existing(self.docs))
        item, = self.store.pending(self.docs)
        self.assertEqual([r["完整陈述"] for r in item["atoms"]], [BODY, NOTE])
        self.assertIn("限制", item["review_notes"][0])
        for checked in (False, 1, "true"):
            with self.assertRaises(ValueError):
                self.store.decide(ident, "accept", self.docs, checked=checked)
        self.assertEqual(self.store.decide(ident, "accept", self.docs, checked=True), "accepted")
        other = MemoryStore(self.path)
        self.assertFalse(other.pending(self.docs))
        row, = other.visible(self.docs)
        self.assertEqual(set(row), {"id", "question", "claim", "refs", "limits",
                                    "explanations", "concepts", "version"})
        self.assertEqual(row["id"], ident)
        self.assertEqual(row["limits"][0]["refs"][0]["摘句"], NOTE)
        records = other.existing(self.docs)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["限制"], [{"编号": records[1]["编号"], "版本": 1}])
        self.assertTrue(all("原件绑定" in r for r in records))
        pool = review_versions(records, self.docs)
        self.assertEqual(pool[ident]["需联读"], [records[1]["编号"]])
        recalled = run_compact_workflow("复查", {}, existing=records, current_sources=self.docs,
                                        recall=lambda *_: [ident], budget=0)
        self.assertEqual({r["完整陈述"] for r in recalled["查阅"]}, {BODY, NOTE})
        self.assertFalse(review_versions(records, {}))
        with self.assertRaises(ValueError):
            other.decide(ident, "reject", self.docs)

    def test_repeated_save_is_idempotent_even_after_rejection(self):
        ident = self._save()
        self.report["轨迹"].append({"状态": "另一次执行"})
        self.assertEqual(self._save(), ident)
        self.assertEqual(self.store.decide(ident, "reject", self.docs), "rejected")
        self.store.save_draft(self.report, self.docs)
        self.assertFalse(self.store.pending(self.docs))
        self.assertFalse(self.store.visible(self.docs))
        with self.assertRaises(ValueError):
            self.store.decide(ident, "accept", self.docs, checked=True)

    def test_current_authorization_version_excerpt_and_note_checked_at_every_step(self):
        ident = self._save()
        stale = [{}, sources(version=3), sources(version="2"), sources(note=None),
                 sources(note=NOTE + "本版除外。"), sources(body=BODY + "已撤回。"),
                 sources(表1表注="新增限制。"), {"别名": self.docs["手册"]}]
        for docs in stale:
            self.assertFalse(self.store.pending(docs))
            with self.assertRaises(PermissionError):
                self.store.decide(ident, "accept", docs, checked=True)
        self.store.decide(ident, "accept", self.docs, checked=True)
        for docs in stale:
            self.assertFalse(self.store.visible(docs))
            self.assertFalse(self.store.existing(docs))
        self.assertTrue(self.store.visible(sources(表2="无关变化。")))
        with self.assertRaises(PermissionError):
            self.store.decide(ident, "reject", {})

    def test_omit_or_change_model_limit_or_offset_fails_atomically(self):
        def tamper(out, case):
            root, = out["复合草稿"]["结论"]
            if case == 0:
                root["限制"].clear()
            if case == 1:
                root["限制"][0]["处理"] = "待复核"
            if case == 2:
                root["限制"][0]["原话依据"][0]["版本"] = True
            if case == 3:
                out["整理报告"]["关联提案"][0]["关系"] = "解释"
            if case == 4:
                out["分析批次"][0]["候选"][0]["原话依据"][0]["起"] += 1
            if case == 5:
                out["分析批次"][0]["需补证"] = [{"分段缺口": True}]
            if case == 6:
                out["整理报告"]["原子"][0]["版本"] = "无效版本"
            if case == 7:
                out["整理报告"]["草稿关系核验"].clear()

        for case in range(8):
            out = deepcopy(self.report)
            tamper(out, case)
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.store.save_draft(out, self.docs)
        with self.assertRaises(ValueError):
            self.store.save_draft(self.report, sources(body="前置条件。" + BODY))
        self.assertFalse(self.store.pending(self.docs))

    def test_independent_decisions_for_one_batch_and_scope(self):
        docs = dict(self.docs, 指南=from_document("指南", 1, {"另一页": "程序可查看订单。"}))
        report = workflow(docs)
        batch = self.store.save_draft(report, docs)
        a, b = self.store.pending(docs)
        self.assertEqual(a["batch_id"], b["batch_id"])
        self.assertEqual(a["batch_id"], batch)
        self.assertNotEqual(a["id"], b["id"])
        first, = self.store.pending(self.docs)
        self.assertNotIn("订单", str(first))
        with self.assertRaises(PermissionError):
            self.store.decide(b["id"], "reject", self.docs)
        self.store.decide(a["id"], "accept", self.docs, checked=True)
        self.store.decide(b["id"], "reject", docs)
        self.assertEqual(len(self.store.visible(docs)), 1)
        self.assertFalse(self.store.visible({"指南": docs["指南"]}))

    def test_unattached_and_uncertain_notes_cannot_be_approved(self):
        for role in (None, "无法确定"):
            with self.subTest(role=role):
                self.store.save_draft(workflow(self.docs, role), self.docs)
                pending = self.store.pending(self.docs)
                self.assertTrue(pending)
                for item in pending:
                    self.assertFalse(item["can_accept"])
                    self.assertTrue(item["blockers"])
                    with self.assertRaises(ValueError):
                        self.store.decide(item["id"], "accept", self.docs, checked=True)
                    self.store.decide(item["id"], "reject", self.docs)

    def test_explanation_is_linked_and_ontology_never_published(self):
        def suggest(*_):
            return dict(概念=[dict(名称="离线导出", 类型="类别", 含义="测试定义", 上位="", 依据=["A1"])],
                        关系=[], 说法=[], 别名=[], 待核=[])

        report = workflow(self.docs, "解释", ontology_model=suggest)
        self.store.save_draft(report, self.docs)
        item, = self.store.pending(self.docs)
        proposal, = item["ontology_proposals"]
        self.assertEqual(proposal["依据"], ["A1"])
        self.assertTrue(proposal["仅供复核"])
        self.store.decide(item["id"], "accept", self.docs, checked=True)
        row, = self.store.visible(self.docs)
        self.assertEqual(row["concepts"], ["离线导出"])
        self.assertFalse(row["limits"])
        self.assertEqual(row["explanations"][0]["claim"], NOTE)
        self.assertNotIn("测试定义", str((row, self.store.existing(self.docs))))

    def test_other_material_and_quote_not_stored_or_returned_out_of_scope(self):
        secret = "原件中的其他记录" * 600
        docs = sources(body=BODY + secret, note=None)
        report = workflow(sources(note=None))
        report["轨迹"].append({"额外字段": secret})
        self.store.save_draft(report, docs)
        with closing(sqlite3.connect(self.path)) as db:
            serialized, = db.execute("SELECT payload FROM batches").fetchone()
        self.assertNotIn("原件中的其他记录", serialized)
        self.assertNotIn("摘句", serialized)
        self.assertNotIn("可读", serialized)
        self.assertFalse(self.store.pending(sources(note=None)))
        self.assertEqual(self.store.pending(docs)[0]["refs"][0]["摘句"], BODY)

    def test_concurrent_decisions_only_one_commits(self):
        ident = self._save()

        def attempt(decision):
            try:
                return self.store.decide(ident, decision, self.docs, checked=True)
            except ValueError:
                return "already"

        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(attempt, ("accept", "reject")))
        self.assertEqual(answers.count("already"), 1)
        self.assertEqual(bool(self.store.visible(self.docs)), "accepted" in answers)
        self.assertFalse(self.store.pending(self.docs))

    def test_cross_document_limit_requires_both_grants_even_when_verified(self):
        main = sources(note=None)
        extra = {"勘注": from_document("勘注", 1, {"附页": NOTE})}
        docs = {**main, **extra}
        report = workflow(docs, None, verify=lambda *_: dict(问题="相同", 条件="收窄原范围", 结论="范围内保留"))
        self.assertEqual(report["简报"]["已核关联数"], 1)
        with self.assertRaises(PermissionError):
            self.store.save_draft(report, main)
        self.store.save_draft(report, docs)
        item, = self.store.pending(docs)
        for partial in (main, extra):
            self.assertFalse(self.store.pending(partial))
            with self.assertRaises(PermissionError):
                self.store.decide(item["id"], "accept", partial, checked=True)
        self.store.decide(item["id"], "accept", docs, checked=True)
        for partial in (main, extra):
            self.assertFalse(self.store.visible(partial))
            self.assertFalse(self.store.existing(partial))
        self.assertEqual(self.store.visible(docs)[0]["limits"][0]["refs"][0]["材料编号"], "勘注")

    def test_multi_source_concept_provenance_filtered_separately(self):
        def suggest(*_):
            return dict(概念=[dict(名称="离线导出", 类型="类别", 含义="联合推导", 上位="", 依据=["A1", "A2"])],
                        关系=[], 说法=[], 别名=[], 待核=[])

        main = sources(note=None)
        docs = dict(main, 指南=from_document("指南", 1, {"另一页": "程序支持离线导出订单。"}))
        report = workflow(docs, None, ontology_model=suggest)
        self.store.save_draft(report, docs)
        first, second = self.store.pending(docs)
        proposal, = first["ontology_proposals"]
        self.assertEqual([r["来源"]["材料编号"] for r in proposal["依据明细"]], ["手册", "指南"])
        first_only, = self.store.pending(main)
        self.assertEqual(first_only["id"], first["id"])
        self.assertNotIn("联合推导", str(first_only))
        self.assertFalse(first_only["ontology_proposals"])
        self.assertNotIn(second["claim"], str(first_only))

    def test_same_excerpt_cannot_silently_rebind_changed_surroundings(self):
        ident = self._save()
        with self.assertRaises(ValueError):
            self.store.save_draft(self.report, sources(body=BODY + "另有限制。"))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM batches").fetchone(), (1,))
        self.assertEqual(self._save(), ident)

    def test_save_rolls_back_when_authorization_changes_during_binding(self):
        from formation.version_dependencies import pin_record

        docs = dict(self.docs)

        def revoke(*args):
            docs.clear()
            return pin_record(*args)

        with patch("team_memory.memory_store.pin_record", side_effect=revoke), self.assertRaises(PermissionError):
            self.store.save_draft(self.report, docs)
        self.assertFalse(self.store.pending(self.docs))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM batches").fetchone(), (0,))

    def test_reviewed_new_limit_supersedes_only_the_target_no_fallback_if_revoked(self):
        main = sources(note=None)
        self.store.save_draft(workflow(main, None), main)
        original, = self.store.pending(main)
        self.store.decide(original["id"], "accept", main, checked=True)
        prior = self.store.existing(main)
        docs = dict(main)
        for label in ("勘注", "另一勘注"):
            fresh = {label: from_document(label, 1, {"更正": NOTE})}
            docs.update(fresh)
            out = workflow(fresh, None, existing=prior, current_sources=docs,
                           recall=lambda *_: [original["id"]],
                           verify=lambda *_: dict(问题="相同", 条件="收窄原范围", 结论="范围内保留"))
            self.store.save_draft(out, docs)
        first, other = self.store.pending(docs)
        self.assertEqual(self.store.visible(docs)[0]["id"], original["id"])
        self.assertIn("修订", str(first["review_notes"]))
        self.store.decide(first["id"], "accept", docs, checked=True)
        self.assertFalse(self.store.pending(docs))
        with self.assertRaises(PermissionError):
            self.store.decide(other["id"], "accept", docs, checked=True)
        row, = self.store.visible(docs)
        self.assertEqual(row["version"], 2)
        self.assertEqual(row["limits"][0]["claim"], NOTE)
        self.assertFalse(self.store.visible(main))
        self.assertFalse(self.store.existing(main))
        self.assertEqual(len(review_versions(self.store.existing(docs), docs)), 2)

    def _revision(self, target, label, claim, role="限制"):
        fresh = {label: from_document(label, 1, {"说明": claim})}
        self.docs.update(fresh)
        facts = (dict(问题="相同", 条件="收窄原范围", 结论="范围内保留") if role == "限制"
                 else dict(问题="相同", 条件="可比", 结论="相容", 新增内容="解释"))
        return workflow(fresh, None, existing=self.store.existing(self.docs), current_sources=self.docs,
                        recall=lambda *_: [target], verify=lambda a, b: facts if a["编号"] == target else {})

    def test_revision_inherits_checked_links_and_history_is_read_only(self):
        first = self._save()
        self.store.decide(first, "accept", self.docs, checked=True)
        explanation = "本功能仅读取本机缓存。"
        limit = "每次导出至多十条记录。"
        ids = [first]
        for label, claim, role in [("原理", explanation, "解释"), ("容量", limit, "限制")]:
            report = self._revision(ids[-1], label, claim, role)
            self.store.save_draft(report, self.docs)
            item, = self.store.pending(self.docs)
            self.assertEqual(sum(e.get("沿用", False) for e in item["relations"]), len(ids))
            self.assertEqual(item["version"], len(ids) + 1)
            self.assertEqual(self.store.visible(self.docs)[0]["id"], ids[-1])
            self.assertFalse(self.store.history(item["id"], self.docs))
            self.store.decide(item["id"], "accept", self.docs, checked=True)
            ids.append(item["id"])
        store = MemoryStore(self.path)
        before = self.path.read_bytes()
        current, = store.visible(self.docs)
        self.assertEqual([e["claim"] for e in current["limits"]], [NOTE, limit])
        self.assertEqual([e["claim"] for e in current["explanations"]], [explanation])
        self.assertEqual(current["explanations"][0]["refs"][0]["材料编号"], "原理")
        old = store.existing(self.docs)
        self.assertEqual(len(review_versions(old, self.docs)[ids[-1]]["需联读"]), 3)
        for ident in ids:
            chain = store.history(ident, self.docs)
            self.assertEqual([r["id"] for r in chain], ids)
            self.assertEqual([r["version"] for r in chain], [1, 2, 3])
            self.assertEqual([r["previous_id"] for r in chain], [None, *ids[:-1]])
            self.assertEqual([r["current"] for r in chain], [False, False, True])
            self.assertEqual([len(r["limits"]) for r in chain], [1, 1, 2])
            self.assertEqual([len(r["explanations"]) for r in chain], [0, 1, 1])
            self.assertTrue(all(r["decided_at"].endswith("Z") for r in chain))
        self.assertEqual(before, self.path.read_bytes())
        for key in self.docs:
            partial = {k: v for k, v in self.docs.items() if k != key}
            self.assertFalse(store.visible(partial))
            self.assertFalse(store.existing(partial))
            self.assertFalse(store.history(first, partial))
            self.assertFalse(store.history(ids[-1], partial))

    def test_revision_checks_previous_links_and_current_access(self):
        first = self._save()
        self.store.decide(first, "accept", self.docs, checked=True)
        report = self._revision(first, "新限制", "仅管理员可以申请。")
        modified = deepcopy(report)
        old = next(a for a in modified["整理报告"]["旧记录"] if a["编号"] == first)
        old.pop("需联读")
        with self.assertRaises(ValueError):
            self.store.save_draft(modified, self.docs)
        self.store.save_draft(report, self.docs)
        item, = self.store.pending(self.docs)
        partial = dict(self.docs, **sources(note=None))
        self.assertFalse(self.store.pending(partial))
        with self.assertRaises(PermissionError):
            self.store.decide(item["id"], "accept", partial, checked=True)
        self.store.decide(item["id"], "reject", self.docs)
        self.assertEqual(self.store.visible(self.docs)[0]["id"], first)
        self.assertFalse(self.store.history(item["id"], self.docs))
        self.assertEqual(len(self.store.history(first, self.docs)), 1)

    def test_reordered_passages_keep_revised_claim_and_original_note(self):
        first = self._save()
        self.store.decide(first, "accept", self.docs, checked=True)
        self.docs = {"手册": from_document("手册", 2, {"表1脚注": NOTE, "表1": BODY})}
        self.store.save_draft(self._revision(first, "新限制", "仅管理员可以申请。"), self.docs)
        revised, = self.store.pending(self.docs)
        self.assertEqual(revised["refs"][0]["消息号"], "D2")
        self.assertEqual(revised["limits"][0]["refs"][0]["消息号"], "D1")
        self.store.decide(revised["id"], "accept", self.docs, checked=True)
        self.assertEqual(len(self.store.history(first, self.docs)), 2)

    def test_taxonomy_requires_approved_owners_for_each_basis_and_tracks_the_current_id(self):
        def suggest(*_):
            return dict(概念=[dict(名称="离线导出", 类型="类别", 含义="导出到本机", 上位="", 依据=["A1", "A2"])],
                        关系=[], 说法=[], 别名=[], 待核=[])

        self.docs = dict(sources(note=None), 指南=from_document("指南", 1, {"另一页": "程序支持离线导出订单。"}))
        batch = self.store.save_draft(workflow(self.docs, None, ontology_model=suggest), self.docs)
        a, b = self.store.pending(self.docs)
        self.assertFalse(self.store.taxonomy_sources(self.docs))
        self.store.decide(a["id"], "accept", self.docs, checked=True)
        self.assertFalse(self.store.taxonomy_sources(self.docs))
        self.store.decide(b["id"], "accept", self.docs, checked=True)
        proposal, = self.store.taxonomy_sources(self.docs)
        self.assertEqual(proposal["batch_id"], batch)
        self.assertEqual(proposal["used_ids"], [a["id"], b["id"]])
        self.assertEqual([e["编号"] for e in proposal["依据明细"]], ["A1", "A2"])
        before = self.docs.copy()
        self.store.save_draft(self._revision(a["id"], "新限制", "仅管理员可以申请。"), self.docs)
        revised, = self.store.pending(self.docs)
        self.store.decide(revised["id"], "accept", self.docs, checked=True)
        result, = self.store.taxonomy_sources(self.docs)
        self.assertEqual(result["依据明细"], proposal["依据明细"])
        self.assertEqual(result["used_ids"], [revised["id"], b["id"]])
        self.assertFalse(self.store.taxonomy_sources(before))
        self.assertFalse(self.store.taxonomy_sources({}))


if __name__ == "__main__":
    unittest.main()
