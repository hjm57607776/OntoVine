"""用事先写好的事实认定回放。python -B -m tests.test_experience_relations --report"""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

from formation.experience_relations import RULES, compare


HERE = Path(__file__).resolve().parent / "formation32"
PLATE = "在 P1 指定的二维抛物线入口范围内，截面平均速度等于入口中心峰值的三分之二。"
INTERVAL = "A 批导出的保存间隔是 0.02 秒。"


def sample(scene, title, old, new, sources, facts, expected):
    def record(data):
        return dict(zip(("版本", "原话", "来源"), data))
    return {"场景": scene, "题名": title, "旧记录": record(old), "新记录": record(new),
            "来源说明": sources, "认定": facts, "预期": expected}


CASES = [
    sample("流体仿真", "换人转述同一次复核",
           ("Q03@1", PLATE, "P1@1/L8–9"),
           ("纪要甲@1", "我转述甲核对 P1 的结果。这里均速是峰值的三分之二，我没有另算。", "复核纪要@1"),
           "纪要里的数字摘自甲读过的 P1 第 9 行。没有其他计算记录。",
           {"问题": "相同", "条件": "可比", "结论": "相同", "依据关系": "已核实同源", "仅转述": True}, "重复转述"),
    sample("理论研究", "用另一种办法核对同一极限",
           ("推导甲@1", "当 x 趋近于零时，sin(x)/x 的极限是 1。", "几何证明@1"),
           ("推导乙@1", "我也得到同一极限值 1，用的是正弦函数的幂级数定义。", "级数证明@1"),
           "甲从单位圆几何定义出发。乙只拿到题目，从幂级数定义另行证明，提交后才看见甲的解答。两份完整证明已分别核过。",
           {"问题": "相同", "条件": "可比", "结论": "相同", "依据关系": "已核实独立",
            "独立性依据": "两份推导采用不同起点，互未引用，已分别核实。"}, "独立验证"),
    sample("理论研究", "把推导过程留给下一位同事",
           ("笔记甲@1", "若等间距记录了七个连续波峰，首尾之间有六个完整周期。", "周期说明@1"),
           ("注释甲@1", "把相邻两个波峰之间标成一段。第一个峰是起点，数到第七个峰，刚好跨过六段。", "周期说明批注@1"),
           "批注画在原来的同一张波形图上，专门解释为什么要减一，没有使用新的采样记录。",
           {"问题": "相同", "条件": "可比", "结论": "相容", "新增内容": "推导"}, "补充知识"),
    sample("知识问答", "探头标定曲线能用到哪里",
           ("用法甲@1", "这支探头可用曲线 C 将电压换成风速。", "探头说明@1"),
           ("用法乙@1", "曲线 C 只在环境温度 15 到 25 ℃ 时有效，超出范围先不要换算。", "标定证书@2"),
           "已核对同一支探头的标定证书。这个温度区间内仍用原曲线，区间外没有标定数据。",
           {"问题": "相同", "条件": "收窄原范围", "结论": "范围内保留"}, "补充限制"),
    sample("流体仿真", "同样是抛物线，换了截面",
           ("Q03@1", PLATE, "P1@1/L8–9"),
           ("积分乙@1", "我算的是圆管的轴对称理想抛物线剖面，截面均速是中心峰值的一半。", "圆管积分@1"),
           "两次都求截面均速。前一例沿平行板间距平均，后一例按圆环面积加权。各自的积分已核实。",
           {"问题": "相同", "条件": "不同", "分支可并存": True}, "不同条件"),
    sample("流体仿真", "同批同段，读数相反",
           ("间隔甲@1", INTERVAL, "甲的记录@1"),
           ("间隔乙@1", "不同意。A 批导出的保存间隔是 0.01 秒。", "乙的记录@1"),
           "两人指同一导出文件的同一时段，都在读保存间隔。两份笔记数值不同，原文件暂时无法调阅。",
           {"问题": "相同", "条件": "可比", "结论": "不相容"}, "结论冲突"),
    sample("知识问答", "回查修订对象和原件",
           ("答复甲@1", "手册 T 第 6 页写着这台仪器显示绝对压。", "答复存档@1"),
           ("复核甲@1", "请改正答复甲@1 的读数口径。手册第 6 页写的是表压，我当时抄错了。", "查验记录@1"),
           "已核对同一版手册 T 第 6 页和同一台仪器。原页清楚写着表压，复核记录已签字。",
           {"问题": "相同", "条件": "可比", "结论": "不相容", "指向旧版": "答复甲@1",
            "旧错已核实": True, "复核依据": "手册 T 同版第 6 页及签字记录"}, "明确纠错"),
    sample("理论研究", "同一批图像，改问裂纹扩展",
           ("首裂甲@1", "本批涂层试样首次开裂比对照组晚。", "图像甲@1"),
           ("扩展甲@1", "我在比较首裂以后裂纹怎样扩展。用连续帧中的裂纹长度变化求扩展速率。", "图像甲@1"),
           "前一项只比较首裂时刻。后一项研究首裂后的扩展速率，另有长度随时间变化的判据，使用同批图像。",
           {"问题": "不同"}, "全新问题"),
    sample("知识问答", "两人同答，计算从哪里来",
           ("问答甲@1", "测段 B 的平均压降是 90 Pa。", "甲的答复@1"),
           ("问答乙@1", "我手里的测段 B 平均压降也是 90 Pa。", "乙的答复@1"),
           "两人说的是同一测段、同一工况。乙没有说数字是重算的还是摘录的，也没有留下底稿。",
           {"问题": "相同", "条件": "可比", "结论": "相同", "依据关系": "未知"}, None),
    sample("流体仿真", "数值不同，批次不明",
           ("间隔甲@1", INTERVAL, "甲的记录@1"),
           ("间隔丙@1", "不同意。我这份导出记录上的保存间隔是 0.01 秒。", "丙的摘录@1"),
           "丙的摘录没有批次、文件名和采样时段，暂时无法确认是否在说 A 批。",
           {"问题": "相同", "条件": "未知", "结论": "不相容"}, None),
    sample("知识问答", "改的是另一版答复",
           ("读数甲@2", "该仪器显示表压。", "答复存档@2"),
           ("复核乙@1", "读数甲@1 抄错了，应改为表压。", "版本通知@1"),
           "本次只能看到读数甲@2。通知明确只针对读数甲@1，找不到该版原话，无法判断两版修订经过。",
           {"问题": "相同", "指向旧版": "读数甲@1", "条件": "未知"}, None),
    sample("理论研究", "它指哪一份",
           ("比较甲@1", "风洞数据和数值解都已列入候选对照材料。", "材料清单@1"),
           ("讨论乙@1", "它先别用于正式对照。", "讨论摘录@1"),
           "讨论中只出现了这两份材料，未指出“它”指哪一份，也没有录到后续说明。",
           {"问题": "相同", "条件": "未知"}, None),
]


def replay():
    rows = []
    for case in CASES:
        result = compare(case["旧记录"], case["新记录"], case["认定"])
        rows.append({**case, "结果": result})
    return {"范围": "用给定的结构化认定回放规则，原话和来源说明供人核对。案例为教学演示。",
            "规则": {k: r[0] for k, r in RULES.items()}, "实测": rows,
            "统计": {"总数": len(rows), "已归类": sum(r["结果"]["关系"] is not None for r in rows),
                   "暂存": sum(r["结果"]["关系"] is None for r in rows),
                   "符合预期": sum(r["结果"]["关系"] == r["预期"] for r in rows)},
            "局限": "程序不从原话自动认定同源、独立性、适用条件或纠错。暂存不新增类别。所有动作都是建议，未连接正式库。"}


class TestRelations(unittest.TestCase):
    def test_replay(self):
        before = deepcopy(CASES)
        report = replay()
        self.assertEqual(before, CASES)
        self.assertEqual(report, json.loads(json.dumps(report)))
        self.assertEqual({r["预期"] for r in CASES}, {*RULES, None})
        for row in report["实测"]:
            result = row["结果"]
            self.assertEqual(result["关系"], row["预期"], row["题名"])
            self.assertTrue(result["仅建议"])
            self.assertEqual(result["独立依据增量"], int(row["预期"] == "独立验证"))
            self.assertEqual(result["版本关联"], [row[k]["版本"] for k in ("旧记录", "新记录")])
            self.assertEqual(result["原话"], [row[k]["原话"] for k in ("旧记录", "新记录")])

    def test_different_person_or_file_is_not_independence(self):
        item = next(c for c in CASES if c["预期"] == "独立验证")
        old, new, facts = item["旧记录"], item["新记录"], item["认定"]
        for new_record, decision in (
                (new, dict(facts, 独立性依据="")),
                (dict(new, 来源=old["来源"]), facts),
                (dict(new, 版本="另一人@2"), dict(facts, 依据关系="未核对"))):
            result = compare(old, new_record, decision)
            self.assertIsNone(result["关系"])
            self.assertEqual(result["独立依据增量"], 0)

    def test_conflict_stays_open_even_when_the_relation_is_known(self):
        item = next(c for c in CASES if c["预期"] == "明确纠错")
        old, new, facts = item["旧记录"], item["新记录"], item["认定"]
        for field in ("指向旧版", "旧错已核实", "复核依据"):
            incomplete = {k:v for k,v in facts.items() if k != field}
            decision = compare(old, new, incomplete)
            self.assertEqual(decision["关系"], "结论冲突")
            self.assertTrue(decision["待核"])
        self.assertIsNone(compare(old, new, dict(facts, 指向旧版="早先答复@1"))["关系"])
        self.assertIsNone(compare(old, new, dict(facts, 条件="未知"))["关系"])

    def test_unknowns_and_overlapping_rules_are_not_new_categories(self):
        item = next(c for c in CASES if c["预期"] == "补充知识")
        args = item["旧记录"], item["新记录"], item["认定"]
        overlap = {**RULES, "试验规则": ("模拟处理", "测试重叠", lambda *_: True)}
        self.assertIsNone(compare(*args, rules=overlap)["关系"])
        self.assertIsNone(compare(*args[:2], {})["关系"])
        self.assertEqual(compare(*args)["关系"], "补充知识")
        self.assertEqual(len(RULES), 8)


if __name__ == "__main__":
    if sys.argv[1:] == ["--report"]:
        result = replay()
        (HERE / "experience_relations.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(result["统计"])
    else:
        unittest.main()
