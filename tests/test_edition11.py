"""仅用内存构造资料，禁用向量通道。运行目录为团队长期记忆原型。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from reflect_bridge.edition11 import Edition11, LIMIT, CONTEXT
from reflect_bridge.edition10 import Edition10, CONTEXT as BASE_CONTEXT


def row(key, doc, text, family="手册", status="published"):
    return dict(id=key, version=1, claim=text, question="", concepts=[], limits=[], explanations=[],
                refs=[{"摘句": text, "材料编号": doc, "位置": "第一段"}],
                metadata=dict(family=family, doc=doc, status=status, issued="2031-01-02",
                              revision="2", supersedes=[]))


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.engine = Edition11(lambda: self.rows)
        self.enterContext(patch("team_memory.retrieval.dense_scores", return_value={}))

    def select(self, query, initial):
        before = deepcopy(self.rows)
        with patch.object(Edition10, "select", return_value=initial):
            results = self.engine.select(query, self.rows)
        self.assertEqual(self.rows, before)
        self.assertTrue(all(any(r is s for s in self.rows) for r in results))
        self.assertLessEqual(len(results), LIMIT)
        return [r["id"] for r in results]

    def test_eight_notices_keep_one_definition_per_document(self):
        notices = [row(f"n{i}", str(i), "仪器手册已发布") for i in range(8)]
        self.rows = notices + [row(f"d{i}", str(i), f"间隔定义为{i}秒") for i in range(8)]
        self.rows += [row(f"extra{i}", "0", f"间隔上限为{i}秒") for i in range(20)]
        ids = self.select("仪器手册", notices)
        self.assertEqual(set(ids[8:]), {f"d{i}" for i in range(8)})

    def test_conflicts_suffixes_and_symbols(self):
        self.rows = [row("n", "a", "F7+ 规则已发布"), row("a1", "a", "F7+ 上限为9"),
                     row("b1", "b", "F7+ 上限为8"), row("c1", "c", "F7 上限为6"),
                     row("d1", "d", "F7+ 上限为3", status="draft"),
                     row("e1", "e", "F7-Pro 上限为2", family="另一产品")]
        self.assertEqual(set(self.select("F7+ 的上限", self.rows[:1])), {"n", "a1", "b1"})
        self.assertIn("e1", self.select("F7+ 与 F7-Pro 的上限", self.rows[:1]))
        for name, other in [("x²", "x2"), ("α′", "α"), ("p₁", "p₂"), ("M4 Pro", "M4")]:
            with self.subTest(name=name):
                self.rows = [row("n", "a", name + " 说明已发布"),
                             row("o", "a", other + "表示比例"), row("t", "a", name + "表示长度")]
                self.assertEqual(self.select(name + "表示什么", self.rows[:1]), ["n", "t"])

    def test_duplicate_conditions_and_provenance(self):
        self.rows = [row(k, "a", "距离上限为3米") for k in ("first", "copy", "limited")]
        self.rows[-1]["limits"] = [{"claim": "仅室内", "refs": []}]
        self.rows.append(row("independent", "b", "距离上限为3米"))
        self.assertEqual(set(self.select("距离上限", self.rows[:2])), {"first", "limited", "independent"})

    def test_no_grouping_without_document(self):
        self.rows = [row("n", "", "使用说明已发布"), row("a", "", "间隔定义为十秒")]
        self.assertEqual(self.select("使用说明", self.rows[:1]), ["n"])

    def test_real_rank_id_and_revoked_supplement(self):
        self.rows = [row("release", "a", "青色仪器手册已发布"), row("detail", "a", "半径定义为九米")]
        self.assertTrue(CONTEXT.startswith(BASE_CONTEXT))
        self.assertEqual(self.engine.select("release", self.rows), self.rows[:1])
        self.assertEqual(len(self.engine.search("青色仪器手册")), 2)
        self.rows.pop()
        with self.assertRaises(PermissionError):
            self.engine.resolve([])

    def test_symbol_only_and_empty(self):
        self.rows = [row("one", "a", "φ′表示偏角"), row("two", "b", "φ表示初值")]
        self.assertEqual(self.select("φ′", []), ["one"])
        self.assertEqual(self.select("无关文本", []), [])


if __name__ == "__main__":
    unittest.main()
