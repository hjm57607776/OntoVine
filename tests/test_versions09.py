"""合成文档快照，无存储及模型依赖。"""
import unittest
from copy import deepcopy

from reflect_bridge.versions09 import annotations


def row(doc, day=1, refs=(), status="published", family="热泵", key=None):
    return {"id": key or doc, "version": 99, "claim": "不应写入提示的正文",
            "metadata": {"family": family, "doc": doc, "issued": f"2025-03-{day:02}",
                         "revision": f"r{day}", "supersedes": list(refs), "status": status}}


class VersionNotes(unittest.TestCase):
    def test_history_chain_preserves_every_row(self):
        rows = [row("A"), row("B", 2, ["A"]), row("C", 3, ["B"]), row("A", key="A2")]
        before = deepcopy(rows)
        notes = annotations(iter(rows))
        self.assertEqual(rows, before)
        self.assertEqual(notes, annotations(reversed(rows)))
        self.assertEqual(set(notes), {"A", "B", "C", "A2"})
        self.assertEqual(notes["A"], notes["A2"])
        for phrase in ("历史版本", "r1", "2025-03-01", "已被B", "2025-03-02"):
            self.assertIn(phrase, notes["A"])
        self.assertIn("明确替代A", notes["B"])
        self.assertIn("已被C", notes["B"])
        self.assertNotIn("历史版本", notes["C"])
        self.assertNotIn("99", str(notes))
        self.assertNotIn("正文", str(notes))

    def test_later_publication_does_not_win(self):
        for note in annotations([row("A"), row("B", 8)]).values():
            self.assertIn("冲突则未定", note)
            self.assertNotIn("历史版本", note)

    def test_fork_and_explicit_resolution(self):
        rows = [row("A"), row("B", 2, ["A"]), row("C", 4, ["A"])]
        notes = annotations(rows)
        self.assertIn("历史版本", notes["A"])
        self.assertIn("与C并列", notes["B"])
        self.assertIn("与B并列", notes["C"])
        merged = annotations(rows + [row("D", 5, ["C", "B"])])
        self.assertNotIn("并列", merged["D"])
        self.assertIn("明确替代B、C", merged["D"])

    def test_non_publications_cannot_supersede(self):
        notes = annotations([row("A"), row("B", 2, ["A"], "draft"),
                             row("C", 3, ["A"], "withdrawn")])
        self.assertEqual(notes["A"], annotations([row("A")])["A"])
        self.assertIn("草稿", notes["B"])
        self.assertIn("撤回", notes["C"])

    def test_hidden_targets_and_other_families_cannot_change_result(self):
        visible = row("B", 2, ["private", "A"])
        self.assertIn("已被B", annotations([row("A"), visible])["A"])
        notes = annotations([visible, row("A", family="压缩机")])
        self.assertEqual(notes["B"], annotations([row("B", 2)])["B"])
        self.assertEqual(notes["A"], annotations([row("A", family="压缩机")])["A"])
        self.assertNotIn("private", str(notes))

    def test_inconsistent_metadata_and_cycles_stay_unresolved(self):
        for rows in ([row("A", 3), row("B", 1, ["A"])],
                     [row("A", 1, ["B"]), row("B", 1, ["A"])],
                     [row("A", 1, ["A"])],
                     [row("A"), row("A", 2, key="A2")]):
            with self.subTest(rows=rows):
                for note in annotations(rows).values():
                    self.assertIn("未定", note)
                    self.assertNotIn("历史版本", note)

    def test_missing_metadata_and_incomplete_identity(self):
        self.assertEqual(annotations([]), {})
        self.assertEqual(annotations([{"id": 3}]), {3: ""})
        notes = annotations([row("A", family=""), row("B", 2, ["A"], family="")])
        self.assertNotIn("替代", str(notes))
