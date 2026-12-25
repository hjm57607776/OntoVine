from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from reflect_bridge.rank09 import rank


def item(code, claim, topic="", source=None):
    return dict(id=code, question=topic, claim=claim, limits=[], explanations=[],
                version=1, refs=[{"材料编号": source or code, "摘句": claim}])


@patch("team_memory.retrieval.dense_scores", side_effect=RuntimeError("离线"))
class Lexical(TestCase):
    def test_scope(self, _):
        rows = [item(str(i), line, "运行参数") for i, line in enumerate([
            "乙项目 R-32 第二版停机降温九分钟", "甲项目 R-320 第二版停机降温九分钟",
            "甲项目 R-32 第十二版停机降温九分钟", "甲项目 R-32 第二版停机降温八分钟"])]
        before = deepcopy(rows)
        self.assertIs(rank("甲项目Ｒ３２ v2 停机降温几分钟", rows, 1)[0], rows[3])
        self.assertEqual(rank("R-3", rows), [])
        self.assertEqual(before, rows)

    def test_terms_notes_and_sibling(self, _):
        a = item("M1", "外调后重新归档", "档案外调")
        a["limits"] = [item("M3", "仅限纸本", source="检查表")]
        a["limits"][0]["refs"][0]["摘句"] = "境外暂停借阅"
        a["concepts"] = ["馆际互借"]
        b = item("M2", "副本留存", "档案外调")
        for q in ("馆际互借", "暂停借阅", "检查表", "仅限纸本"):
            self.assertEqual(rank(q, [b, a]), [a, b])

    def test_routes(self, _):
        a = item("M1", "值班室周日开放")
        b = item("M2", "值班室周日开放到中午")
        c = item("M3", "采购凭证须财务确认")
        found = rank("值班室周日开放吗？采购凭证交给谁？", [a, b, c], 2)
        self.assertIs(found[1], c)

    def test_compare(self, _):
        rows = [item("M1", "首批清洗等待四十分钟", source="新规"),
                item("M2", "首批清洗等待十四分钟", source="旧规")]
        self.assertIs(rank("首批清洗等待14分钟", rows)[0], rows[1])
        self.assertEqual(len(rank("首批清洗新旧规定对比", rows)), 2)

    def test_bounds(self, _):
        a = item("M1", "灯具调试")
        self.assertEqual(rank("天气预报", [a]), [])
        self.assertEqual(rank("灯具", [a], 0), [])
        self.assertEqual(rank(" ", [a]), [])
        self.assertEqual(rank("m1", [a]), [a])
        self.assertEqual(rank("灯具", []), [])


class Semantic(TestCase):
    @patch("team_memory.retrieval.dense_scores", return_value={0: .3, 1: .79})
    def test_paraphrase(self, _):
        rows = [item("M1", "取件时间"), item("M2", "休假申请提交主管")]
        self.assertIs(rank("请假找谁批", rows)[0], rows[1])
