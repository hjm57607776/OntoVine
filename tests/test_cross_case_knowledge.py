"""跨会话检索的自造企业案例。只调用内存检索函数，不读评测材料或加载模型。"""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

import numpy as np

from formation.grounded_scope import describe
from formation.grounded_threads import build, diversify

# 实验模块的线程设置只在导入时生效。
with patch.dict(os.environ):
    from benchmarks.terra66_recall import retrieve


def passage(n, text, *, seq=None, role="user", title="", **extra):
    session = n if seq is None else seq
    return dict(id=f"p{n}", bank="finance", seq=session, turn=n, role=role, title=title,
                text=text, kind="statement", profile=describe(title + "\n" + text),
                loc=f"meeting-{session}/turn-{n}", start=5, end=5 + len(text),
                date=f"2026-03-{session % 28 + 1:02d}", lists=[], bindings="") | extra


def links_for(rows):
    return {row["id"]: row["neighbours"] for row in build(rows)}


def select(rows, scores, links, limit=6):
    ranked = [(s, r["id"]) for s, r in zip(scores, rows, strict=True)]
    return diversify(ranked, {r["id"]: r for r in rows}, links, multiple=True, limit=limit)


def search(q, rows, scores, *, links=None, **options):
    # 单位向量与 [1, 0] 的内积固定为指定分数，只测排序和可见性。
    x = np.asarray(scores, dtype=float)
    vectors = np.column_stack((x, np.sqrt(1 - x * x)))
    return retrieve(q, rows, vectors, np.array([1., 0.]), {},
                    links_for(rows) if links is None else links, set(), **options)


class CrossCaseKnowledgeTests(unittest.TestCase):
    def test_revoked_neighbour_cannot_influence_the_reading_window(self):
        rows = [passage(1, "飞鹰发票发布要求经理审批。"), passage(2, "飞鹰发票发布要求存档收据。")]
        old_links = links_for(rows)
        self.assertEqual(old_links["p1"][0]["target"], "p2")
        for flag in (dict(visible=False), dict(active=False), dict(eligible=False),
                     dict(kind="hold"), dict(kind="request"), dict(kind="private"),
                     dict(kind="filler"), dict(title="I prefer BlueFalcon."),
                     dict(text="我更喜欢用表格展示飞鹰发票发布要求。")):
            with self.subTest(flag=flag):
                changed = [rows[0], rows[1] | flag]
                self.assertEqual(links_for(changed), {})
                self.assertEqual(select(changed, [.8, .79], old_links), ["p1"])
                result = search("飞鹰发票发布有哪些要求？", changed, [.7, .9], links=old_links)
                self.assertEqual([r["id"] for r in result["records"]], ["p1"])
                self.assertEqual(result["records"][0]["neighbours"], 0)
                self.assertFalse(search("发票发布", changed[1:], [.9])["records"])

    def test_no_cross_bank_or_out_of_pool_expansion(self):
        a = passage(1, "Falcon invoices require an audit.")
        b = passage(2, "Falcon invoices require receipts.", bank="sales")
        self.assertEqual(links_for([a, b]), {})
        with self.assertRaises(PermissionError):
            search("Compare invoice requirements", [a, b], [.8, .7])
        ranked = [(1., a["id"])]
        self.assertEqual(diversify(ranked, {"p1": a, "p2": b}, {"p1": [{"target": "p2"}]},
                                   multiple=True), ["p1"])

    def test_clones_and_distinct_attributions(self):
        base = passage(1, "Falcon archival limit is 10 MB.")
        copy = passage(2, "Falcon   archival limit is 10 MB.")
        self.assertEqual(links_for([base, copy]), {})
        self.assertEqual(select([base, copy], [.99, .98], {}), ["p1"])
        for other in (passage(3, "Falcon archival limit is 10 Mb."),
                      passage(3, base["text"], role="auditor"),
                      passage(3, base["text"], title="Project Orion"),
                      passage(3, base["text"], origin="independent-audit")):
            with self.subTest(other=other["id"], role=other["role"], text=other["text"]):
                self.assertEqual(select([base, other], [.99, .98], {}), ["p1", "p3"])

    def test_structured_origin_keeps_distinct_sources_and_ignores_key_order(self):
        text = "飞鹰发票发布要求经理审批。"
        a = passage(1, text, origin={"file": "流程", "pages": [3, 4]})
        b = passage(2, text, origin={"pages": [3, 4], "file": "流程"})
        b["profile"] = dict(reversed(b["profile"].items()))
        c = passage(3, text, origin={"file": "审计", "pages": [3, 4]})
        self.assertEqual(select([a, b, c], [.82, .81, .8], {}), ["p1", "p3"])

    def test_incompatible_rules_never_create_or_reactivate_a_boost(self):
        for first, second in (("项目甲，版本1，归档发布窗口在周一。", "项目甲，版本2，归档发布窗口在周三。"),
                              ("For batch X7, archive receipts weekly.", "For batch X8, archive receipts monthly.")):
            with self.subTest(first=first):
                a, b = passage(1, first), passage(2, second)
                self.assertEqual(links_for([a, b]), {})
                c = passage(3, "A separate memo records the approval.")
                stale = {"p1": [{"target": "p2", "session": 2}]}
                self.assertEqual(select([a, c, b], [1., .82, .8], stale, limit=2), ["p1", "p3"])
                result = search(first, [a, b], [.65, .91], links=stale)
                self.assertEqual(result["conflicts"], 1)
                self.assertEqual([r["id"] for r in result["records"]], ["p1"])
                self.assertEqual(result["records"][0]["neighbours"], 0)
                self.assertEqual(search(first, [b], [.91])["records"], [])

    def test_navigation_preserves_quotes_and_speakers_without_inventing_a_rule(self):
        rows = [passage(1, "Falcon receipt audit requires an invoice.", role="auditor"),
                passage(2, "Falcon receipt audit may require a signature.", role="assistant")]
        before = deepcopy(rows)
        links = links_for(rows)
        self.assertIn("p1", links)
        result = search("What are the Falcon receipt audit requirements?", rows, [.8, .79], links=links)
        self.assertEqual(rows, before)
        by_id = {r["id"]: r for r in rows}
        self.assertEqual({r["id"] for r in result["records"]}, set(by_id))
        for record in result["records"]:
            for field in ("text", "role", "date", "loc", "start", "end"):
                self.assertEqual(record[field], by_id[record["id"]][field])
            self.assertEqual(record["status"], "unknown")
            self.assertFalse(record["edges"])

    def test_multiple_topics_across_sessions_in_both_languages(self):
        english = [f"Falcon invoice release requires audit sample {i}." for i in range(1, 7)]
        english += ["Falcon invoice release requires manager approval.", "Falcon invoice release requires archived receipt."]
        chinese = [f"飞鹰发票发布要求审核样本 {i}。" for i in range(1, 7)]
        chinese += ["飞鹰发票发布要求经理审批。", "飞鹰发票发布要求存档收据。"]
        scores = [.81, .807, .803, .798, .795, .792, .779, .774]
        for q, texts in (("What are all Falcon invoice release requirements?", english),
                         ("飞鹰发票发布有哪些要求？", chinese)):
            for role in ("auditor", "user", "assistant"):
                with self.subTest(query=q, role=role):
                    rows = [passage(i, text, seq=max(1, i - 4), role=role) for i, text in enumerate(texts)]
                    initial = search(q, rows, scores, ablate="threads")
                    result = search(q, rows, scores)
                    self.assertEqual([r["id"] for r in initial["records"]], [f"p{i}" for i in range(6)])
                    self.assertTrue(result["multiple"])
                    self.assertEqual(len(result["records"]), 6)
                    self.assertTrue({"p6", "p7"} <= {r["id"] for r in result["records"]})

    def test_single_detail_does_not_request_session_spread(self):
        for q in ("Who approved the Falcon invoice?", "谁批准了飞鹰发票？"):
            result = search(q, [passage(1, "Falcon invoice approved by Sarah.")], [.8])
            self.assertFalse(result["multiple"])

    def test_copies_do_not_exhaust_the_candidate_budget(self):
        rows = [passage(i, "飞鹰发票发布要求审核样本。") for i in range(101)]
        rows += [passage(101, "飞鹰发票发布要求经理审批。"), passage(102, "飞鹰发票发布要求存档收据。")]
        result = search("飞鹰发票发布有哪些要求？", rows, [.81 - i * .0002 for i in range(len(rows))])
        self.assertEqual({r["id"] for r in result["records"]}, {"p0", "p101", "p102"})


if __name__ == "__main__":
    unittest.main()
