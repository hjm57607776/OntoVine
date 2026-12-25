"""只用本地编写的发言检查结构、原文引用及权限边界。"""
from copy import deepcopy
import unittest

from formation.grounded_lists import groups


def _rows(*parts):
    result = []
    start = 0
    for n, text in enumerate(parts):
        text += "\n"
        result.append(dict(id=f"r{n}", bank="studio", seq=5, turn=2, role="user",
                           text=text, date="2026-03-20", loc=f"L{n + 1}",
                           start=start, end=start + len(text)))
        start += len(text)
    return result


class GroundedListsTest(unittest.TestCase):
    def check_sections(self, rows, *expected):
        original = deepcopy(rows)
        found = groups(rows)
        self.assertEqual(rows, original)
        self.assertEqual([g["members"] for g in found],
                         [[rows[i]["id"] for i in indices] for indices in expected])
        for group in found:
            self.assertTrue(group["title"].strip())
            self.assertIn(group["anchor"], group["members"])
        return found

    def test_long_ordered_list_no_top_k_and_same_text_different_ids(self):
        rows = _rows("本段为测试说明。", "配件：",
                     *(f"{n}. 备用卡扣" for n in range(1, 151)), "这句是另一个话题。")
        self.check_sections(rows, range(1, 152))

    def test_heading_levels_and_local_limits(self):
        rows = _rows("# North", "Only for registered members.", "## Morning", "- Sketch",
                     "- Stencil", "Note: Bring gloves.", "## Evening", "1. Screen", "2. Print",
                     "# South", "## Morning", "- Paint")
        found = self.check_sections(rows, range(6), [0, 1, 6, 7, 8], [9, 10, 11])
        self.assertEqual([g["title"] for g in found],
                         ["North / Morning", "North / Evening", "South / Morning"])
        self.assertEqual(found[1]["anchor"], "r6")

    def test_nested_items_including_continuation_and_ordinary_parent(self):
        rows = _rows("包", "- 工具", "  - 刀", "    包一层布。", "  - 尺",
                     "- 纸", "此后是另一件事。")
        self.check_sections(rows, range(6))

    def test_parallel_numbered_objects_with_distinct_lists(self):
        rows = _rows("1. **Amber**", "   Parts:", "   - Case", "   - Clip", "   Steps:",
                     "   1. Open", "   2. Fit", "2. **Indigo**", "   Parts:", "   - Lens")
        self.check_sections(rows, [0, 1, 2, 3], [0, 4, 5, 6], [7, 8, 9])

    def test_unnumbered_short_titles_and_bracketed_numbering(self):
        rows = _rows("甲", "工具：", "（一）台灯", "（二）画板", "流程：", "1、装夹", "2、调整",
                     "乙", "工具：", "• 剪刀", "• 直尺")
        self.check_sections(rows, range(4), [0, 4, 5, 6], range(7, 11))

    def test_parallel_bulleted_objects(self):
        rows = _rows("- **甲：**", "  * 南", "  * 北", "- **乙：**", "  * 东", "  * 西")
        self.check_sections(rows, range(3), range(3, 6))

    def test_separate_conditions_do_not_inherit_each_other(self):
        rows = _rows("【甲】", "如果下雨，", "- 室内写生", "如果晴天，", "- 野外写生",
                     "【乙】", "仅限周末：", "- 布置展品")
        self.check_sections(rows, [0, 1, 2], [0, 3, 4], [5, 6, 7])

    def test_unheaded_lists_and_numbering_restart(self):
        rows = _rows("- A", "- B", "1. C", "2. D", "1. E", "2. F", "* G", "* H")
        self.check_sections(rows, [0, 1], [2, 3], [4, 5], [6, 7])

    def test_continuous_numbered_list_with_blank_lines(self):
        rows = _rows("### Kit", "1. Paper\n", "2. Ink\n", "3. Stamp\n")
        self.check_sections(rows, range(4))

    def test_colon_and_unmarked_short_lines(self):
        rows = _rows("纸张：", "牛皮纸", "宣纸", "卡纸", "这次继续试验。")
        self.check_sections(rows, range(4))
        rows = _rows("A", "Parts:", "case", "clips", "Steps:", "pick", "place",
                     "B", "Parts:", "lid", "cover")
        self.check_sections(rows, range(4), [0, 4, 5, 6], range(7, 11))

    def test_neighboring_headings_same_style_or_changed_punctuation(self):
        rows = _rows("**甲**", "**颜色**", "- 蓝", "- 黄", "**尺寸**", "- 小",
                     "**乙**", "**颜色**", "- 红")
        self.check_sections(rows, range(4), [0, 4, 5], [6, 7, 8])
        self.check_sections(_rows("A", "- one", "- two", "B:", "- three"),
                            [0, 1, 2], [3, 4])

    def test_marked_subsections_keep_parent_and_end_on_peer(self):
        rows = _rows("**甲**", "- 色彩：", "  - 红", "  - 绿", "- 尺寸：", "  - 小",
                     "**乙**", "- 色彩：", "  - 蓝")
        self.check_sections(rows, [0, 1, 2, 3], [0, 4, 5], [6, 7, 8])

    def test_real_splitter_keeps_long_item_fragments_and_omits_private_text(self):
        from formation.knowledge_history import extract_turn
        text = ("### Red\n- Clip. " + "Careful adjustment. " * 40 +
                "\n- Latch\nI prefer blue.\n### Blue\n1. Cover\n2. Cap")
        rows = [r for r in extract_turn(dict(_rows("")[0], text=text))
                if r["kind"] not in ("filler", "private")]
        self.assertGreater(len(rows), 6)
        self.assertFalse(any("prefer" in r["text"] for r in rows))
        split = next(i for i, r in enumerate(rows) if r["text"].startswith("### Blue"))
        self.check_sections(rows, range(split), range(split, len(rows)))

    def test_prose_singleton_empty_and_code_are_not_lists(self):
        for rows in ([], _rows("今天开会。", "甲在场。", "乙在场。"),
                     _rows("### Heading", "A sentence.", "More prose."),
                     _rows("- only entry"), _rows("~~~", "- not", "- data", "~~~")):
            with self.subTest(rows=rows):
                self.check_sections(rows)

    def test_scope_and_ambiguous_id_fail_closed(self):
        for field, value in (("bank", "outside"), ("seq", 6), ("turn", 3),
                             ("role", "assistant"), ("id", "r0")):
            with self.subTest(field=field):
                rows = _rows("**A**", "- blue", "- red")
                rows[2][field] = value
                self.check_sections(rows)


if __name__ == "__main__":
    unittest.main()
