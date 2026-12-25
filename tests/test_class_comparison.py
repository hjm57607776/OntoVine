"""python -B -m tests.test_class_comparison --report 可重建教学对照。"""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from formation.class_comparison import compare


HERE = Path(__file__).resolve().parent / "formation32"
SPEED = {"编号": "速度", "名称": "速度", "上位": None,
         "定义": {"物理量": "速度"}, "属性": {"数值": "实数", "单位": "速度单位"},
         "关系": {"对应流动": "流动工况"}, "约束": {"量纲": "长度/时间"}}
AREA = {"编号": "面积均速", "名称": "截面平均速度", "上位": "速度",
        "定义": {"空间范围": "截面", "加权方式": "面积"},
        "属性": {"截面面积": "面积值"}, "关系": {"取平均的截面": "几何截面"},
        "约束": {"截面面积": "大于零"}}
MASS = dict(AREA, 编号="质量流量均速", 定义={"空间范围": "截面", "加权方式": "质量流量"},
            约束={"截面面积": "大于零", "总质量流量": "非零"})
PRESSURE = {"编号": "压力", "名称": "压力", "上位": None,
            "定义": {"物理量": "压力"}, "属性": {"数值": "实数", "单位": "压力单位"},
            "关系": {"对应流动": "流动工况"}, "约束": {"量纲": "力/面积"}}
TARGET = {"名称": "截面平均速度", "定义": {"物理量": "速度", "空间范围": "截面", "加权方式": "面积"},
          "属性": {"数值": "实数", "单位": "速度单位", "截面面积": "面积值"},
          "关系": {"对应流动": "流动工况", "取平均的截面": "几何截面"},
          "约束": {"量纲": "长度/时间", "截面面积": "大于零"}}
LIBRARIES = {
    "已有完整类": [SPEED, AREA],
    "仅有速度类": [SPEED],
    "只有压力类": [PRESSURE],
    "仅缺通用单位": [dict(SPEED, 属性={"数值": "实数"}), AREA],
    "同名不同义": [SPEED, MASS],
}
SHARED = {"属性·单位": "速度"}


def run_sample():
    rows = {name: compare(TARGET, classes, stable=True, shared=SHARED)
            for name, classes in LIBRARIES.items()}
    rows["加权方式不明"] = compare(
        dict(TARGET, 定义=dict(TARGET["定义"], 加权方式=None)), LIBRARIES["已有完整类"])
    rows["尚未确认稳定区别"] = compare(TARGET, LIBRARIES["仅有速度类"])
    return rows


class TestClassComparison(unittest.TestCase):
    def test_same_target_across_libraries(self):
        before = deepcopy((LIBRARIES, TARGET))
        rows = run_sample()
        self.assertEqual((LIBRARIES, TARGET), before)
        self.assertEqual(json.loads(json.dumps(rows)), rows)
        self.assertTrue(all(row["仅供讨论"] for row in rows.values()))
        full = rows["已有完整类"]
        self.assertEqual((full["建议"], full["最接近类"], full["缺口"]), ("复用", "面积均速", {}))
        self.assertEqual(full["已覆盖"]["属性·单位"], "速度")
        self.assertEqual(full["已覆盖"]["关系·取平均的截面"], "面积均速")
        parent = rows["仅有速度类"]
        self.assertEqual((parent["建议"], parent["建议上位"]), ("提议子类", "速度"))
        self.assertEqual(set(parent["缺口"]), {"定义·空间范围", "定义·加权方式", "属性·截面面积",
                                                "关系·取平均的截面", "约束·截面面积"})
        other = rows["只有压力类"]
        self.assertEqual(other["建议"], "提议大类")
        self.assertIsNone(other["最接近类"])
        self.assertIn("定义·物理量", other["排除"]["压力"])

    def test_shared_field_vs_new_subclass(self):
        report = run_sample()["仅缺通用单位"]
        self.assertEqual(report["缺口"], {"属性·单位": "速度单位"})
        self.assertEqual((report["建议"], report["建议上位"]), ("补通用属性", "速度"))
        self.assertEqual(report["逢缺就新建"], "提议子类")
        for shared in (None, {"属性·单位": "压力"}):
            self.assertEqual(compare(TARGET, LIBRARIES["仅缺通用单位"], shared=shared)["建议"], "待核")

    def test_uncertain_or_conflicting_meaning(self):
        rows = run_sample()
        for name in ("同名不同义", "加权方式不明", "尚未确认稳定区别"):
            self.assertEqual(rows[name]["建议"], "待核")
            self.assertTrue(rows[name]["待核原因"])
        self.assertEqual(rows["同名不同义"]["排除"]["质量流量均速"]["定义·加权方式"], "质量流量")

    def test_condition_is_not_a_new_type(self):
        for condition in ("二维平行板给定抛物线剖面，均速为峰值的 2/3",
                          "圆管给定轴对称抛物线剖面，均速为峰值的 1/2"):
            proposal = dict(TARGET, 说法限定=condition)
            self.assertEqual(compare(proposal, [AREA, SPEED])["建议"], "复用")

    def test_inheritance_conflict_cycle_and_tie(self):
        for classes in ([AREA], [AREA, dict(SPEED, 上位="面积均速")],
                        [SPEED, dict(AREA, 属性={"单位": "压力单位"})],
                        [SPEED, dict(SPEED, 编号="另一速度")]):
            self.assertEqual(compare(TARGET, classes, stable=True)["建议"], "待核")
        middle = dict(AREA, 编号="截面速度", 定义={"空间范围": "截面"}, 属性={}, 约束={})
        leaf = dict(AREA, 上位="截面速度", 定义={"加权方式": "面积"}, 关系={})
        row = compare(TARGET, [leaf, middle, SPEED])
        self.assertEqual(row["建议"], "复用")
        self.assertEqual(row["已覆盖"]["属性·单位"], "速度")
        self.assertEqual(row["已覆盖"]["关系·取平均的截面"], "截面速度")


if __name__ == "__main__":
    if sys.argv[1:] == ["--report"]:
        records = json.loads((HERE / "selected.json").read_text(encoding="utf-8-sig"))
        prior, = [r for r in records if r["编号"] == "Q03@1"]
        report = {
            "原有经验": {"编号": prior["编号"], "原句": prior["陈述"], "材料": list(prior["核过的材料"])},
            "范围": "平均速度定义按本教学例明确给出。二维入口及 2/3 属于原说法的适用条件和比例，不作为平均速度类的必备定义。",
            "候选类": TARGET, "已有类": LIBRARIES, "通用属性归属假设": SHARED,
            "场景说明": "前五组用同一候选并假定定义区别稳定。加权方式不明时使用完整类库并将候选加权方式留空。最后一组只给速度类，暂不确认区别是否稳定。",
            "实测": run_sample(),
            "局限": "按给定字段逐项相等比较并展开单继承，不理解任意自然语言。已有类为演示库，稳定性与通用属性归属由人指定。补通用属性是讨论分支。未修改或发布本体。",
        }
        (HERE / "class_comparison.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        for label, row in report["实测"].items():
            print(label, row["最接近类"], len(row["已覆盖"]), len(row["缺口"]), row["建议"])
    else:
        unittest.main()
