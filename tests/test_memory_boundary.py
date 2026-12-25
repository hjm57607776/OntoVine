"""Deterministic contract tests. No model test, benchmark answer or external call."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import assess
from team_memory.memory_cycle import Cycle
from team_memory.dream_history import inspect_answer
from team_memory.memory_hub import MemoryHub, examples
from team_memory.memory_recall import retrieve
from team_memory.memory_synthesis import interpret
from team_memory.memory_transfer import boundary_allowed
from tests.test_memory_answer import atom, card, manual, studies


TOPIC = "光纤应变测量的重复性"
Q = "短样本上的重复性，能推广到不同长度的光纤应变测量吗？"


def record():
    row = card("private-key", TOPIC, "短光纤的应变测量在恒温时具有重复性。", "日志", "第 2 行")
    row["limits"] = [atom("试验未比较不同长度的光纤。", "日志", "第 3 行")]
    return row


def chosen(question=Q, rows=None, **kw):
    data = retrieve(question, rows or [record()], mode="lexical", **kw)
    return answer(question, data, model=lambda *_: dict(status="boundary", selected=[1]))


def draft():
    return {"sentences":[
        dict(text="恒温试验只测了短光纤的应变重复性，未比较不同长度。",refs=[1,2]),
        dict(text="现有结果不足以判断不同长度下的应变重复性。",refs=[1,2]),
        dict(text="还需不同长度下的重复性对照。",refs=[2]),
    ]}


def good(*_):
    return dict(verdicts=[dict(i=i,supported=True) for i in (1,2,3)])


class Transfer(unittest.TestCase):
    def test_labels_only_after_verified_and_reference_only(self):
        a=chosen()
        self.assertTrue(a["boundary"])
        self.assertTrue(all(msg in a["answer"] for msg in a["notices"]))
        self.assertEqual(a["status"],"clarify")
        self.assertEqual(len(a["citations"]),2)
        self.assertIn("未比较",a["answer"])
        self.assertEqual(assess("member","research","read",a)["code"],"reference_only")
        for task in ("calculation","research","qa"):
            self.assertFalse(assess("member",task,"advise",a,authorized=True,scope_id="private-key")["allowed"])
        prev=deepcopy(a)
        def generate(prompt,request):
            self.assertNotIn("private-key",str(request))
            self.assertEqual([e["group"] for e in request["evidence"]],[1,1])
            return json.dumps(draft())
        def check(prompt,request):
            self.assertNotIn("private-key",str(request))
            self.assertIn("试验未比较",request["draft"][1]["quotes"][1])
            self.assertEqual(len(request["evidence"]),2)
            return good()
        r=interpret(Q,a,generate,verify=check)
        self.assertEqual(r["state"],"shown")
        self.assertEqual([s.split("　")[0] for s in r["text"].splitlines()],["原件范围","AI 推断","还缺什么"])
        self.assertEqual(a,prev)

    def test_no_value_guessing_event_or_topic_only_support(self):
        for q in ("试验能否告诉我光纤测量的具体数值？","不同长度的光纤重复性是百分之几？",
                  "能否用这个试验说明公交车节能？","光纤应变测量需要多少秒？"):
            with self.subTest(q=q):
                self.assertFalse(boundary_allowed(q,[record()]))
                self.assertEqual(chosen(q)["status"],"no_evidence")
        self.assertFalse(boundary_allowed(Q,[record(),manual()]))
        self.assertEqual(chosen("试验甲中快充组会导致自燃吗？",studies())["status"],"no_evidence")

    def test_missing_limit_or_no_candidate_and_ordinary_abstention(self):
        hit=record()
        hit["limits"][0]["可读"]=False
        self.assertEqual(chosen(rows=[hit])["status"],"no_evidence")
        rows=retrieve(Q,[record()],mode="lexical")
        for status in ("boundary","no_evidence"):
            r=answer(Q,rows,model=lambda *_:dict(status=status,selected=[]))
            self.assertEqual((r["status"],r["used_ids"]),("no_evidence",[]))
            self.assertNotIn("boundary",r)

    def test_can_compare_a_different_subject_but_only_for_the_shared_quantity(self):
        a=card("x","结构研究","梁弯曲的位移误差在测点上减小。","原件","第 1 页")
        a["limits"]=[atom("本次试验未检查全局最大误差。","原件","脚注")]
        q="换一根梁，各测点的位移误差减小，能否推出全局最大误差也减小？"
        self.assertTrue(chosen(q,[a])["boundary"])
        self.assertFalse(boundary_allowed("能不能证明收敛问题中复核合格？",[a]))

    def test_reject_malformed_votes_new_numbers_and_assertions(self):
        a=chosen()
        for field,value in [("text","足以证明长光纤也有重复性。"),("text","不能排除温度高于４０℃。"),
                            ("text","不能据此推广到完全未见的暗室环境。"),("refs",[True]),("refs",[1,1]),("refs",[3])]:
            altered=draft()
            altered["sentences"][1][field]=value
            with self.subTest(field=field,value=value):
                self.assertNotIn("text",interpret(Q,a,lambda *_:altered,verify=good))
        for bad in (False,1,None):
            votes=good()
            votes["verdicts"][1]["supported"]=bad
            self.assertEqual(interpret(Q,a,lambda *_:draft(),verify=lambda *_:votes)["state"],"unverified")
        self.assertEqual(interpret(Q,a,lambda *_:draft())["state"],"skipped")
        self.assertNotIn("text",interpret(Q,a,lambda *_:draft(),verify=Mock(side_effect=RuntimeError("private"))))

    def test_partial_result_or_no_evidence_never_produces_a_transfer(self):
        rows=[record(),dict(record(),id="other")]
        a=chosen(rows=rows,limit=1)
        self.assertTrue(a["truncated"])
        model=Mock()
        self.assertEqual(interpret(Q,a,model,verify=good)["state"],"skipped")
        model.assert_not_called()
        self.assertIn("条数已达上限",a["answer"])
        self.assertTrue(any("条数已达上限" in m for m in a["notices"]))

    def test_no_argument_from_silence_about_a_whole_document(self):
        a=chosen()
        for text in ("不能据此断定，因为整份报告并没有给出长度。",
                     "不能据此推断，因为研究者从未比较精度。"):
            trial=draft()
            trial["sentences"][1]["text"]=text
            verifier=Mock(return_value=good())
            out=interpret(Q,a,lambda *_:trial,verify=verifier)
            self.assertEqual(out,dict(state="unverified"))
            verifier.assert_not_called()
        trial=draft()
        trial["sentences"][1]["text"]="引文说的是短光纤，单凭它不足以判断所问不同长度下的应变重复性。"
        self.assertEqual(interpret(Q,a,lambda *_:trial,verify=good)["state"],"shown")

    def test_same_owner_duplicate_sources_are_returned_without_borrowing_others(self):
        row=record()
        row["refs"].append(dict(row["refs"][0],位置="附录"))
        rows=[row,dict(record(),id="other-id")]
        a=chosen(rows=rows)
        source=[c["n"] for c in a["citations"] if c["id"]==row["id"]]
        other=[c["n"] for c in a["citations"] if c["id"]!=row["id"]]
        trial=draft()
        for line in trial["sentences"]:
            line["refs"]=[source[0] if n==1 else source[2] for n in line["refs"]]
        def verify(system,payload):
            self.assertEqual([r["role"] for r in payload["draft"]],["原件范围","AI 推断","还缺什么"])
            self.assertEqual(payload["draft"][0]["refs"],source)
            self.assertEqual(len(payload["draft"][0]["quotes"]),2)
            self.assertEqual(len(payload["evidence"]),5)
            return good()
        out=interpret(Q,a,lambda *_:trial,verify=verify)
        self.assertEqual(out["state"],"shown")
        self.assertIn("".join(f"[{n}]" for n in source),out["text"])
        for n in other:self.assertNotIn(f"[{n}]",out["text"])

    def test_reasoned_rejection_does_not_retry_or_leak(self):
        a=chosen()
        votes=good()
        votes["verdicts"][1].update(supported=False,reason="拒绝原因仅留在审查记录中")
        generate=Mock(return_value=draft())
        verify=Mock(return_value=votes)
        self.assertEqual(interpret(Q,a,generate,verify=verify),dict(state="unverified"))
        generate.assert_called_once()
        verify.assert_called_once()
        self.assertTrue(a["citations"])
        self.assertNotIn("拒绝原因",a["answer"])


class OfflinePort:
    """Recorded manual for setup, fixed transport responses only for API contract checks."""
    name="test-fixture"
    def __init__(self,case):
        self.formation=iter(case["calls"].values())

    def __call__(self,system,payload):
        if "candidates" in payload:
            return json.dumps(dict(status="boundary",selected=[1]))
        if "draft" in payload:
            return json.dumps(good())
        if "evidence" in payload:
            return json.dumps(dict(sentences=[
                dict(text="产品 2.2 版离线导出 CSV 限本地已有记录。",refs=[1,2]),
                dict(text="不能据此断定别的软件也支持离线导出 CSV。",refs=[1,2]),
                dict(text="还需另一软件对导出的说明。",refs=[1]),
            ]))
        raw=next(self.formation)
        if "材料编号" in payload and "批次" in raw:
            return json.dumps({"批次":[payload["材料编号"]],"整理":True})
        return raw


class Host(unittest.TestCase):
    def test_real_ask_approval_raw_logging_and_withdrawal(self):
        sample=examples()[2]
        with TemporaryDirectory() as td:
            h=MemoryHub(Path(td)/"memory.sqlite3","member",allow_guidance=True,model_port=OfflinePort(sample))
            def do(action="state",**v):
                return h.route(action,dict(space="team",**v))
            msg="\n".join(sample["documents"]["产品手册"].values())
            do("form",send=True,question=sample["question"],message=msg)
            do("decide",id=do()["pending"][0]["id"],decision="accept",checked=True)
            before=do()["visible"]
            q=dict(question="能否把离线导出 CSV 的结论推广到别的软件？",task="qa",select=True,
                   interpret=True,track=True,mode="lexical")
            a=do("ask",**q)
            self.assertEqual(a["status"],"clarify")
            self.assertEqual(a["interpretation"]["state"],"shown")
            self.assertFalse(a["permissions"]["advise"]["allowed"])
            self.assertEqual(before,do()["visible"])
            self.assertFalse(do()["pending"])
            cycle=Cycle(h.path,"team")
            history,=cycle._answers(before)
            replay=inspect_answer(history)
            self.assertFalse(replay["changed"])
            self.assertEqual(len(replay["checks"]),3)
            self.assertTrue(all(x["refs"] for x in replay["checks"]))
            self.assertFalse(any("别的软件" in r["摘句"] for x in replay["checks"] for r in x["refs"]))
            do("withdraw",source=a["citations"][0]["材料编号"])
            self.assertFalse(cycle._answers(do()["visible"]))
            b=do("ask",**q)
            self.assertEqual((b["status"],b["citations"]),("no_evidence",[]))
