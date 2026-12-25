"""同一条知识换到另一种截面还能用吗？仅做数学演示，直接运行可重建报告。"""
import json
from math import fsum
from pathlib import Path
from unittest import TestCase


HERE = Path(__file__).resolve().parent / "formation32"
PLATES, PIPE = "二维平行板", "轴对称圆管"
PROFILE, PEAK, MEAN = "理想抛物线", "中心峰值", "截面均速"

# 先写出每道题该得到的数值或下一问，判定函数和积分均不读取预期。
CASES = (
    ((PLATES, PROFILE, PEAK, 1.5), 1.0),
    ((PIPE, PROFILE, PEAK, 1.5), 0.75),
    ((PLATES, PROFILE, MEAN, 1.5), 1.5),
    ((None, PROFILE, PEAK, 1.5), "截面是什么形状？"),
    ((PIPE, None, PEAK, 1.5), "速度沿半径怎样分布？"),
    ((PLATES, PROFILE, None, 1.5), "给的是中心峰值还是截面均速？"),
    ((PLATES, PROFILE, PEAK, 2.4), 1.6),
    ((PIPE, PROFILE, PEAK, 2.4), 1.2),
)


def integrate(f, n=64):
    """复合辛普森法。对单位区间上的给定函数取样。"""
    return (f(0) + f(1) + fsum((4 if i % 2 else 2) * f(i / n)
                               for i in range(1, n))) / (3 * n)


def numerical_mean(section, peak):
    if section == PLATES:
        # x 为距一侧板的距离除以板间距，各条带等权。
        return integrate(lambda x: 4 * peak * x * (1 - x))
    if section == PIPE:
        # x 为径向距离除以半径，圆环面积占比为 2x dx。
        return integrate(lambda x: peak * (1 - x * x) * 2 * x)
    raise ValueError("截面不明，不能选积分权重")


def direct(section, profile, meaning, speed):
    if meaning == MEAN:
        return speed
    if meaning != PEAK:
        return "给的是中心峰值还是截面均速？"
    if section == PLATES and profile == PROFILE:
        return speed * 2 / 3
    if section == PIPE and profile == PROFILE:
        return speed / 2
    if section == PIPE:
        return "速度沿半径怎样分布？"
    if section == PLATES:
        return "速度沿板间距怎样分布？"
    return "截面是什么形状？"


# 第二种做法用同样的已知信息，先按定义选择名称，再按名称选公式。
DEFINITIONS = {
    (PLATES, PROFILE): "平行板抛物线剖面",
    (PIPE, PROFILE): "圆管抛物线剖面",
}
FACTORS = {"平行板抛物线剖面": 2 / 3, "圆管抛物线剖面": 1 / 2}


def classified(section, profile, meaning, speed):
    if meaning == MEAN:
        return speed
    if meaning != PEAK:
        return "给的是中心峰值还是截面均速？"
    name = DEFINITIONS.get((section, profile))
    if name:
        return speed * FACTORS[name]
    return {PIPE: "速度沿半径怎样分布？", PLATES: "速度沿板间距怎样分布？"}.get(
        section, "截面是什么形状？")


def run_sample():
    rows = []
    for args, _ in CASES:
        section, profile, meaning, value = args
        row = {"截面": section, "剖面": profile, "输入含义": meaning, "输入值": value,
               "直接核对适用范围": direct(*args), "细分后选规则": classified(*args)}
        if profile == PROFILE:
            row["只看抛物线就乘2/3"] = value * 2 / 3
            if meaning == PEAK and section in (PLATES, PIPE):
                ref = numerical_mean(section, value)
                error = row["只看抛物线就乘2/3"] - ref
                row.update({"数值积分": ref, "误套偏差": error, "相对偏差%": 100 * error / ref})
        rows.append({k: round(v, 8) if isinstance(v, float) else v for k, v in row.items()})
    return rows


class TestExperienceTransfer(TestCase):
    def test_same_peak_different_weights(self):
        self.assertAlmostEqual(numerical_mean(PLATES, 1.5), 1.0)
        self.assertAlmostEqual(numerical_mean(PIPE, 1.5), 0.75)
        self.assertAlmostEqual(numerical_mean(PLATES, 2.4), 1.6)
        self.assertAlmostEqual(numerical_mean(PIPE, 2.4), 1.2)

    def test_unqualified_transfer(self):
        rows = run_sample()
        self.assertEqual(rows[1]["只看抛物线就乘2/3"], 1.0)
        self.assertEqual(rows[1]["误套偏差"], 0.25)
        self.assertAlmostEqual(rows[1]["相对偏差%"], 33.33333333)
        self.assertEqual(rows[2]["只看抛物线就乘2/3"], 1.0)
        for row in rows[2:6]:
            self.assertNotIn("数值积分", row)

    def test_both_methods_against_fixed_answers(self):
        for args, expected in CASES:
            for method in (direct, classified):
                with self.subTest(method=method.__name__, case=args):
                    if isinstance(expected, float):
                        self.assertAlmostEqual(method(*args), expected)
                    else:
                        self.assertEqual(method(*args), expected)


if __name__ == "__main__":
    records = json.loads((HERE / "selected.json").read_text(encoding="utf-8-sig"))
    prior, = [r for r in records if r["编号"] == "Q03@1"]
    report = {
        "问题": "都是抛物线，能沿用上次把中心峰值乘 2/3 的经验吗？",
        "原有经验": {"编号": prior["编号"], "陈述": prior["陈述"], "依据": list(prior["核过的材料"])},
        "演算范围": "所有速度单位为 m/s。圆管只作给定剖面的数学演算，未引用平行板材料作圆管证据。未写入知识库。",
        "积分": "复合辛普森法，单位区间分 64 段。平行板沿板间距积分 4U x(1−x)。圆管沿半径积分 U(1−x²)·2x，2x 为圆环面积权重。U 为中心峰值。",
        "实测": run_sample(),
        "结论": "要带走的是先核对速度含义、截面和剖面，再选换算方法。给的已经是截面均速时直接用。",
        "局限": "本例由程序读取明确条件，两种写法在八个输入上判断一致。未测真实问法、分类准确率或维护成本，不能据此断定值得新增类别。",
    }
    (HERE / "experience_transfer.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
