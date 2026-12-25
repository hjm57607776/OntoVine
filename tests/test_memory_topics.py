"""同一个整理任务可以含多个问题。条件和冲突值仍跟随各自的问题。"""
from copy import deepcopy
import unittest

from team_memory.memory_issue_titles import reviewed_topics
from team_memory.memory_recall import retrieve
from tests import test_memory_graph as fixtures


class ReviewedTopicsTest(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = fixtures.MemoryGraphTests()
        fixture.setUp()
        for key, mesh, target in [("A", "Mesh-A", "Zone1"), ("B", "Mesh-B", "Zone2"),
                                  ("C1", "Mesh-A", "Zone3")]:
            fixture.approve(key, "说法", f"{mesh} 影响 {target} 的分辨率。",
                            "只在稳态下核过。" if key == "A" else None,
                            主语="网格参数", 关系="影响", 宾语="壁面分辨率", 极性="肯定",
                            限定=f"主语实例：{mesh}；宾语实例：{target}")
        self.pool = fixture.rows
        for row in self.pool.values():
            row["question"] = "请整理三份计算报告"
        self.graph = fixture.graph()

    def test_task_does_not_merge_independent_questions_or_split_competing_values(self):
        before = deepcopy(self.pool)
        self.assertEqual(reviewed_topics(self.pool, self.graph),
                         {"A": "Mesh-A · 影响", "B": "Mesh-B · 影响", "C1": "Mesh-A · 影响"})
        result = retrieve("Mesh-A", self.pool.values(), mode="lexical", limit=6, graph=self.graph)
        hits = {row["id"]: row for row in result["hits"]}
        self.assertEqual(hits["A"]["question"], hits["C1"]["question"])
        self.assertEqual(hits["A"]["source_question"], "请整理三份计算报告")
        self.assertEqual(hits["A"]["limits"], before["A"]["limits"])
        self.assertEqual(self.pool, before)

    def test_no_derived_title_from_stale_or_incomplete_snapshot(self):
        self.assertEqual(reviewed_topics(self.pool, None), {})
        stale = deepcopy(self.pool)
        stale["A"]["limits"][0]["claim"] = "限非稳态"
        self.assertEqual(reviewed_topics(stale, self.graph), {})
        del self.pool["A"]
        self.assertEqual(reviewed_topics(self.pool, self.graph), {})

    def test_do_not_guess_from_title_or_alter_a_single_task(self):
        self.pool["B"]["question"] = "另一个课题"
        self.assertEqual(reviewed_topics(self.pool, self.fixture.graph()), {})
        self.pool["B"]["question"] = self.pool["A"]["question"]
        self.fixture.tax["active"] = [r for r in self.fixture.tax["active"] if r["id"] != "B"]
        self.assertEqual(reviewed_topics(self.pool, self.fixture.graph()), {})

    def test_truncation_of_competing_values_is_distinct_from_other_subjects(self):
        result = retrieve("Mesh-A", self.pool.values(), mode="lexical", limit=1, graph=self.graph)
        self.assertTrue(result["hits"][0]["topic_truncated"])
        other = retrieve("Mesh-B", self.pool.values(), mode="lexical", limit=1, graph=self.graph)
        self.assertFalse(other["hits"][0].get("topic_truncated"))
