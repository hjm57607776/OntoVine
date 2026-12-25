"""python -B -m tests.test_prepare_experience --report 输出隔离库演练结果。"""
import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from formation.prepare_experience import lookup, prepare
from tests.test_experience_transfer import CASES, MEAN, PEAK, PIPE, PLATES, PROFILE, numerical_mean


HERE = Path(__file__).resolve().parent / "formation32"
TOPIC = {
    "编号": "峰值换算均速", "问法": ["入口峰值怎么换成均速？", "这次截面平均速度是多少？"],
    "输入": PEAK, "目标": MEAN, "单位": "m/s", "演示已审": True,
    "问口径": "给的是中心峰值还是截面均速？", "问截面": "截面是什么形状？",
    "问剖面": {PIPE: "速度沿半径怎样分布？", PLATES: "速度沿板间距怎样分布？"},
}


def reviewed_inputs():
    atoms = json.loads((HERE / "selected.json").read_text(encoding="utf-8-sig"))
    plate, = [a for a in atoms if a["编号"] == "Q03@1"]
    refs = plate["核过的材料"]
    common = {"问题": TOPIC["编号"], "剖面": PROFILE, "演示已审": True}
    return [
        dict(common, 截面=PLATES, 比例=[2, 3], 来源版本="P1@1", 依据性质="原文",
             核对位置={"记录": plate["编号"], "位置": {k: refs[k] for k in ("P1@1/L8", "P1@1/L9")}}),
        dict(common, 截面=PIPE, 比例=[1, 2], 来源版本="圆管积分@1", 依据性质="给定剖面的数学演算",
             核对位置={"文件": "tests/test_experience_transfer.py", "函数": "numerical_mean",
                       "公式": "x 为归一化半径，在 0 到 1 上积分 U(1−x²)·2x，得到 U/2。"}),
    ]


def ask(db, number, reader="甲", phrase=None):
    (section, profile, meaning, value), _ = CASES[number - 1]
    return lookup(db, reader, phrase or TOPIC["问法"][0], meaning=meaning, section=section,
                  profile=profile, value=value)


def counts(db):
    return dict(zip(("问题", "分支", "来源"), db.execute(
        "SELECT (SELECT COUNT(*) FROM lesson),(SELECT COUNT(*) FROM route),"
        "(SELECT COUNT(*) FROM source_state)").fetchone()))


def replay():
    items = reviewed_inputs()
    with TemporaryDirectory() as temp:
        path = Path(temp) / "demo.sqlite"
        with closing(sqlite3.connect(path)) as writer:
            prepare(writer, TOPIC, items)
            before = counts(writer)
            initial = ask(writer, 1)
            prepare(writer, TOPIC, [*items, dict(items[0], 转述人="丙")])
            after = counts(writer)
            with writer:
                writer.execute("UPDATE source_state SET active=1")
                writer.executemany("INSERT INTO access VALUES(?,?)",
                                   [(who, item["来源版本"]) for who in ("甲", "乙") for item in items])
        # 断开整理连接，查询端重开只读连接。没有向查询传入原始记录或换算公式。
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
            runs = []
            for i, ((section, profile, meaning, value), _) in enumerate(CASES, 1):
                runs.append({"输入": [section, profile, meaning, value], "返回": ask(reader, i)})
            alternate = ask(reader, 2, "乙", TOPIC["问法"][1])
            unknown = ask(reader, 2, "未获准读者")
            with closing(sqlite3.connect(path)) as admin:
                with admin:
                    admin.execute("DELETE FROM access WHERE reader=? AND source_id=?",
                                  ("乙", items[1]["来源版本"]))
                limited = {"乙查圆管": ask(reader, 2, "乙"), "乙查平行板": ask(reader, 1, "乙"),
                           "甲查圆管": ask(reader, 2)}
                with admin:
                    admin.execute("UPDATE source_state SET active=0 WHERE id=?", (items[0]["来源版本"],))
                withdrawn = {"甲查平行板": ask(reader, 1), "甲查圆管": ask(reader, 2),
                             "乙查平行板": ask(reader, 1, "乙")}
            writes = reader.total_changes
            final = counts(reader)
    return {"预先整理": TOPIC, "已审分支": items, "初次": before, "追加同源转述": after,
            "授权前": initial, "只读重开": runs, "乙换问法查圆管": alternate, "未获准读者": unknown,
            "撤销乙的圆管权限": limited, "随后撤回平行板依据": withdrawn,
            "查询端写入数": writes, "最终": final,
            "范围": "演示用结构化输入。两个已登记问法共用一个问题。只读已整理分支，代入当前值，单位 m/s。未测任意问法识别或自动审核。临时库用后删除，未接正式库。"}


class TestPrepareExperience(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = replay()

    def test_persisted_once_and_reused(self):
        for key in ("初次", "追加同源转述", "最终"):
            self.assertEqual(self.report[key], {"问题": 1, "分支": 2, "来源": 2})
        self.assertEqual(self.report["查询端写入数"], 0)
        self.assertEqual(self.report["乙换问法查圆管"], self.report["只读重开"][1]["返回"])

    def test_reopened_answers_against_independent_examples(self):
        for row, (args, expected) in zip(self.report["只读重开"], CASES, strict=True):
            result = row["返回"]
            with self.subTest(args=args):
                if isinstance(expected, str):
                    self.assertEqual(result, {"动作": "追问", "提示": expected})
                elif args[2] == MEAN:
                    self.assertEqual(result, {"动作": "保留原值", "均速": expected})
                else:
                    self.assertAlmostEqual(result["均速"], expected)
                    self.assertAlmostEqual(result["均速"], numerical_mean(args[0], args[3]))
                    if args[0] == PLATES:
                        self.assertIn("P1@1/L9", result["核对位置"]["位置"])
                    else:
                        self.assertIn("数学演算", result["依据性质"])
                        self.assertNotIn("P1", str(result))

    def test_live_permission_and_withdrawal(self):
        blocked = {"动作": "暂停", "提示": "没有可用的换算依据。"}
        self.assertEqual(self.report["授权前"], blocked)
        self.assertEqual(self.report["未获准读者"], blocked)
        limit = self.report["撤销乙的圆管权限"]
        self.assertEqual(limit["乙查圆管"], blocked)
        self.assertEqual(limit["乙查平行板"]["均速"], 1.0)
        self.assertEqual(limit["甲查圆管"]["均速"], 0.75)
        gone = self.report["随后撤回平行板依据"]
        self.assertEqual(gone["甲查平行板"], blocked)
        self.assertEqual(gone["乙查平行板"], blocked)
        self.assertEqual(gone["甲查圆管"]["均速"], 0.75)

    def test_no_implicit_approval_or_overwrite(self):
        items = reviewed_inputs()
        with closing(sqlite3.connect(":memory:")) as db:
            prepare(db, TOPIC, items)
            for change in ({"演示已审": False}, {"比例": [1, 3]}, {"来源版本": ""}):
                with self.assertRaises(ValueError):
                    prepare(db, TOPIC, [*items, dict(items[0], **change)])
            self.assertEqual(counts(db), {"问题": 1, "分支": 2, "来源": 2})
            self.assertEqual(ask(db, 1, phrase="未登记问法")["动作"], "暂停")


if __name__ == "__main__":
    if sys.argv[1:] == ["--report"]:
        result = replay()
        (HERE / "prepared_experience.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(result["最终"], [row["返回"].get("均速", row["返回"]["动作"]) for row in result["只读重开"]])
    else:
        unittest.main()
