"""离线回放。python -B -m tests.test_atom_check --report"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

from formation.atom_check import inspect_atom_batch

HERE = Path(__file__).resolve().parent / "formation32"
REPLAY = json.loads((HERE.parent / "fixtures" / "atom_replay.json").read_text("utf8"))
FIXTURE = HERE / "atom_cases.json"
assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == "ed1c0a77045a4694d8711c51f29c54f3458bd4ecf7b72d229845f878347b0741"
LABELS = json.loads(FIXTURE.read_text("utf8"))


def new_samples():
    for i, (name, raw, statement, excerpt, reason, *context) in enumerate(LABELS["新题"], 1):
        msgs = {"必要前文": [], "本轮消息": [{"消息号":"M", "原话":raw, "发言人":"研究员甲"}]}
        refs = [{"消息号":"M", "摘句":excerpt or raw}]
        if context:
            msgs["必要前文"].append({"消息号":"H", "原话":context[0], "发言人":"研究员甲"})
            if len(context) > 1:
                refs.insert(0, {"消息号":"H", "摘句":context[0]})
        output = {"候选":[{"完整陈述":statement, "原话依据":refs}], "待澄清":[]}
        yield f"N{i:02}", name, msgs, output, {"1":reason} if reason else {}


def old_samples():
    yield from deepcopy(REPLAY["samples"])


def baseline(messages, output):
    # 旧检查器的结果按原始输入和回答摘要冻结。修改题目后不能继续沿用旧判定。
    data = json.dumps([messages, output], sort_keys=True, ensure_ascii=False).encode()
    return REPLAY["checks"][hashlib.sha256(data).hexdigest()]


def run(group):
    rows, before, after = [], [], []
    def score(needed, held):
        return {(True,True):"拦住", (True,False):"漏过", (False,True):"误拦", (False,False):"正常送复核"}[needed,held]
    for n, name, messages, output, marks in group:
        ids = {m["消息号"] for m in sum(messages.values(), [])
               if m["发言人"] in {"研究员甲","研究员乙","同事","实验员"}}
        first = baseline(messages, output)
        report = inspect_atom_batch(messages, output, human_ids=ids)
        comparisons = []
        for i, c in enumerate(output["候选"]):
            target = marks.get(str(i+1), "")
            action = report["整份挂起"] or report["逐条"][i]["疑点"]
            before.append(score(bool(target), first))
            after.append(score(bool(target), bool(action)))
            comparisons.append({"候选位置": i+1, "标注":target,"原检查":before[-1],"本次":after[-1]})
        rows.append({"编号":n,"案例":name,"对照":comparisons, "结果":report})
    def total(items):
        return {key:items.count(key) for key in ("拦住","漏过","误拦","正常送复核")}
    return {"题数":len(rows),"候选数":len(after),"原检查":total(before),"本次":total(after),"明细":rows}


class TestAtomCheck(unittest.TestCase):
    def test_hold_only_the_affected_entry(self):
        _, _, messages, output, _ = next(new_samples())
        other = deepcopy(output["候选"][0])
        other["原话依据"][0]["摘句"] = messages["本轮消息"][0]["原话"]
        output["候选"].append(other)
        before = deepcopy((messages, output))
        r = inspect_atom_batch(messages, output, human_ids={"M"})
        self.assertEqual([i["处理"] for i in r["逐条"]], ["挂起","待复核"])
        self.assertEqual(before,(messages,output))
        self.assertFalse(r["允许直接写入"])

    def test_format_and_identity(self):
        _, _, messages, output, _ = next(new_samples())
        for extra in ({"发布":True},{"type":"json_object"}):
            bad = {**output,**extra}
            r = inspect_atom_batch(messages, bad, human_ids={"M"})
            self.assertTrue(r["整份挂起"])
            self.assertEqual(r["原始返回"],bad)
        self.assertEqual(inspect_atom_batch(messages,output,human_ids=set())["逐条"][0]["处理"],"挂起")
        messages["本轮消息"] *= 2
        self.assertTrue(inspect_atom_batch(messages,output,human_ids={"M"})["整份挂起"])

    def test_unknown_never_becomes_a_published_answer(self):
        messages = {"必要前文":[], "本轮消息":[{"消息号":"x","发言人":"人","原话":"你好"}]}
        r = inspect_atom_batch(messages,{"候选":[],"待澄清":[]},human_ids={"x"})
        self.assertEqual(r["逐条"],[])
        self.assertFalse(r["允许直接写入"])

    def test_replay_keeps_known_limitations_visible(self):
        for group, expected in ((old_samples(), (38,37,8,5,0,24)), (new_samples(), (16,16,7,2,0,7))):
            report = run(group)
            self.assertEqual((report["题数"],report["候选数"],*report["本次"].values()),expected)
            self.assertTrue(all(not row["结果"]["允许直接写入"] for row in report["明细"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--report"]:
        result={"口径":LABELS["口径"],"旧题":run(old_samples()),"新增":run(new_samples())}
        for key in ("旧题","新增"):
            print(key,result[key]["原检查"],result[key]["本次"])
            for row in result[key]["明细"]:
                if any(c["本次"] in ("误拦","漏过") for c in row["对照"]):
                    print(row["编号"],row["对照"],[p["疑点"] for p in row["结果"]["逐条"]])
        (HERE/"atom_check.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
    else:
        unittest.main()
