import json
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from formation.composite_review import review


FIXTURES = Path(__file__).parent / "formation32"


def read(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8-sig"))


class TestCompositeReview(TestCase):
    def setUp(self):
        self.draft = json.loads(read("C01.json")["output"])
        self.records = read("selected.json")

    def test_recorded_draft_and_shared_original(self):
        original = deepcopy((self.draft, self.records))
        result = review(self.draft, self.records)
        rows = result["decisions"]
        self.assertEqual([r["index"] for r in rows if r["status"] == "需改写"], [2, 4, 5])
        self.assertIn("逐字", rows[1]["reason"])
        self.assertIn("必要条件", rows[3]["reason"])
        self.assertIn("峰值", rows[4]["reason"])
        self.assertIn("1.5 m/s", rows[4]["reason"])
        self.assertEqual([r["statement"] for r in rows], [s["陈述"] for s in self.draft["内容"]])
        self.assertEqual((self.draft, self.records), original)
        self.assertEqual(result["source_count"], 1)
        source, = result["sources"]
        self.assertCountEqual(source["locations"], ["P1@1/L8", "P1@1/L9", "P1@1/L10"])
        self.assertCountEqual(source["refs"], ["Q02@1", "Q03@1", "Q16@1"])
        self.assertEqual(source["sentences"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_permission_change_hides_only_dependent_sentences(self):
        baseline = review(self.draft, self.records)["decisions"]
        self.records[1]["可见"] = False
        report = review(self.draft, self.records)
        rows = report["decisions"]
        self.assertEqual(rows[:3], baseline[:3])
        self.assertEqual([r["status"] for r in rows[3:]], ["暂停"] * 3)
        self.assertNotIn("Q03@1", json.dumps(report))
        self.assertNotIn("1.5 m/s", json.dumps(report))
        self.assertEqual(report["sources"][0]["locations"], ["P1@1/L10"])

    def test_changed_version_cannot_silently_replace_citation(self):
        baseline = review(self.draft, self.records)["decisions"]
        self.records[0]["编号"] = "Q02@2"
        rows = review(self.draft, self.records)["decisions"]
        self.assertEqual([r["status"] for r in rows[:3]], ["暂停"] * 3)
        self.assertEqual(rows[3:], baseline[3:])

    def test_exact_quote_and_overstatement_in_unrelated_topic(self):
        records = [{"编号": "A@9", "核过的材料": {"R@2/L15": "本批试样在室内干燥。"}}]
        draft = {"内容": [{"陈述": text, "引用": ["A@9"]} for text in (
            "原文：“本批试样在室内干燥。”", "原文：试样在室外干燥。",
            "只有在室内才会干燥。", "本批试样在室内干燥。", "室内干燥并非必要条件。")]}
        rows = review(draft, records)["decisions"]
        self.assertEqual([r["status"] for r in rows], ["待复核", "需改写", "需改写", "待复核", "待复核"])

    def test_live_reference_checks_precede_language_checks(self):
        for refs in ([], "A@9", ["A"], ["A@9", "missing@1"], ["A@9", {}]):
            draft = {"内容": [{"陈述": "原文：不可展示。", "引用": refs}]}
            report = review(draft, [{"编号": "A@9"}])
            self.assertEqual(report["decisions"][0]["status"], "暂停")
            self.assertNotIn("不可展示", json.dumps(report, ensure_ascii=False))
        self.records[1]["有效"] = False
        self.assertEqual(review(self.draft, self.records)["decisions"][3]["status"], "暂停")

    def test_repeated_message_numbers_do_not_merge_distinct_materials(self):
        records = [{"编号": f"A{i}@1", "出处": [{"消息号": "M1", "摘句": "同意。"}],
                    "核过的材料": {f"报告{i}@1/L1": "核对完成。"}} for i in range(2)]
        draft = {"内容": [{"陈述": "核对完成。", "引用": ["A0@1", "A1@1"]}]}
        self.assertEqual(review(draft, records)["source_count"], 2)
        for record in records:
            record["核过的材料"] = {}
        result = review(draft, records)
        self.assertEqual(result["source_count"], 0)
        self.assertEqual(result["decisions"][0]["status"], "待复核")
        draft["内容"][0]["陈述"] = "原话：同意。"
        self.assertEqual(review(draft, records)["decisions"][0]["status"], "待复核")
        draft["内容"][0]["陈述"] = "原文：同意。"
        self.assertEqual(review(draft, records)["decisions"][0]["status"], "需改写")
