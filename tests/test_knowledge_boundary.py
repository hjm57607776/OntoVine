"""Personal answers and preferences stay in the source, not in team knowledge."""
import unittest

from formation.grounded_threads import allowed
from formation.knowledge_history import extract_turn, personal


class KnowledgeBoundary(unittest.TestCase):
    def project(self, text):
        rows = list(extract_turn(dict(bank="lab", seq=1, turn=0, text=text)))
        self.assertEqual("".join(r["text"] for r in rows), text)
        for r in rows:
            self.assertEqual(text[r["start"]:r["end"]], r["text"])
        return rows

    def test_clause_boundaries_preserve_requirements(self):
        for text, statement in [
            ("我喜欢用六面体网格，但这个算例必须保留棱柱层", "但这个算例必须保留棱柱层"),
            ("我喜欢用六面体网格但这个算例必须保留棱柱层", "但这个算例必须保留棱柱层"),
            ("我喜欢简单回答，规范规定提交三项精度指标", "规范规定提交三项精度指标"),
            ("请简短回答，压力必须为正。", "压力必须为正。"),
            ("请用英文回答。规范要求保留误差。", "规范要求保留误差。"),
            ("Alex prefers concise replies. Version 2.2 requires local files.",
             "Version 2.2 requires local files."),
        ]:
            with self.subTest(text=text):
                rows = self.project(text)
                self.assertEqual(rows[0]["kind"], "private")
                self.assertEqual([(r["kind"], r["text"].strip()) for r in rows if allowed(r)],
                                 [("statement", statement)])

    def test_named_and_conversational_preferences(self):
        for text in ("I am a big fan of abc", "I'm also a huge fan of ABC.",
                     "Alex prefers concise replies.", "She’s a fan of the blue layout.",
                     "Marcus likes short replies.", "我更喜欢简洁的答复。"):
            with self.subTest(text=text):
                self.assertTrue(personal(text))
                self.assertFalse(any(allowed(r) for r in self.project(text)))

    def test_requirements_stand_alone(self):
        for text in ("规范规定提交三项精度指标。", "保存风格由模板规定。",
                     "A big fan is required for cooling.",
                     "The protocol requires three samples.",
                     "The team's preferred material is specified in technical standard 5."):
            with self.subTest(text=text):
                self.assertFalse(personal(text))
                self.assertTrue(all(allowed(r) for r in self.project(text)))

    def test_named_preference_split_over_lines(self):
        rows = self.project("Alex\nprefers concise replies. Standards require three metrics.")
        self.assertEqual([r["kind"] for r in rows], ["private", "private", "statement"])
        self.assertEqual([r["text"].strip() for r in rows if allowed(r)],
                         ["Standards require three metrics."])
