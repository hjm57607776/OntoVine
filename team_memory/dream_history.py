"""Recheck a previous AI interpretation against its current, authorized citations.

A review result can flag the AI wording. It can never promote the wording to knowledge.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re

from team_memory.memory_synthesis import VERIFY, _strict


def answer_transcript(snapshot, rows):
    data=deepcopy(snapshot)
    if data.get("session",{}).get("status")!="idle":
        raise PermissionError()
    primary,=[t for t in data["threads"] if t["parent_thread_id"] is None]
    scopes = [e for e in primary["events"] if e.get("type") == "local.interpret_scope"]
    if len(scopes) > 1:
        raise PermissionError("一次回答的核验范围不唯一。")
    writer = "memory.interpret_retry" if scopes and scopes[0].get("retry") is True else "memory.interpret"
    use,=[e for e in primary["events"] if e.get("type")=="agent.tool_use" and e.get("name")==writer]
    result,=[e for e in primary["events"] if e.get("type")=="agent.tool_result"
             and not e.get("is_error") and e.get("tool_use_id")==use["id"]]
    # Only review the chosen writer's output. Exclude planning and earlier drafts.
    primary["events"]=[use,result]
    data["threads"]=[primary]
    pieces={}
    for row in rows:
        for key, group in [("claim",[row]),("limit",row["limits"]),("explanation",row["explanations"])]:
            for piece in group:
                pieces.setdefault((key,piece["claim"]),[]).append(piece["refs"])
    labels=use["input"]["context"]["evidence"]
    bindings=[]
    for number,ref in enumerate(labels,1):
        found=pieces.get((ref["kind"],ref["claim"]),[])
        if ref["n"]!=number or len(found)!=1:
            raise PermissionError("历史回答的原话不可见或位置不唯一。")
        bindings.append([dict(材料编号=r["材料编号"],版本=r["版本"],位置=r["位置"],摘句=r["摘句"])
                         for r in found[0]])
    data["dream_input"]={"kind":"answer","bindings":bindings}
    return data


def unsupported_condition(text, quotes, question=""):
    """新加的适用前提只提示复查。词面差异不能证明专业结论错误。"""
    context = re.sub(r"\s+", "", question + " ".join(quotes))
    triggers = r"是否处于|必须具备|必须满足|需要满足|要求处于|还需满足|前提是|仅当|条件为|推广到|仅适用于|只适用于|不适用于"
    for part in re.split(triggers, re.sub(r"\s+", "", text))[1:]:
        scope = re.split(r"[，。！？、或的且；,?]",part,maxsplit=1)[0]
        if len(scope)<4:
            continue
        if any(all(scope[i+j:i+j+2] not in context for j in range(3))
               for i in range(len(scope)-3)):
            return True
    return False


def inspect_answer(data, *, model=None):
    use,result=data["threads"][0]["events"]
    ctx=use["input"]["context"]
    refs=data["dream_input"]["bindings"]
    content=json.loads(result["content"][0]["text"],object_pairs_hook=_strict)
    lines=content["sentences"]
    if not 1<=len(lines)<=6:
        raise ValueError()
    request=[]
    checks=[]
    key=sha256(data["session"]["id"].encode()).hexdigest()[:12]
    for i,line in enumerate(lines,1):
        indices=line["refs"]
        if not indices or not all(type(n) is int and 1<=n<=len(refs) for n in indices):
            raise ValueError()
        cited=[item for n in indices for item in refs[n-1]]
        request.append(dict(i=i,text=line["text"],quotes=[r["摘句"] for r in cited]))
        checks.append(dict(target=f"answer-{key}-{i}",label="历史 AI 解读 · 第 "+str(i)+" 句",
                       observed=line["text"],expected=None,status="unknown",refs=cited,
                       reason="只核对历史回复，不能将回复作为依据。"))
    report=dict(checks=checks,selected=[c["target"] for c in checks],suggestions=[],
                model_suggestions=[],model_rejected=0,model_status="off",changed=False)
    for c in checks:
        if unsupported_condition(c["observed"], [v["摘句"] for v in c["refs"]], ctx["question"]):
            reason="回答引入了一项在问题和引文中都找不到的适用条件，需复核。"
            c.update(status="review",reason=reason)
            report["suggestions"].append(dict(target=c["target"],reason=reason,proposal="核对这句解读的新增条件。不得据此改写原件。",
                                                refs=c["refs"],origin="local"))
    if not model:
        return report
    try:
        raw=model(VERIFY,{"question":ctx["question"],"draft":request})
        obj=json.loads(raw,object_pairs_hook=_strict) if isinstance(raw,str) else raw
        votes=obj["verdicts"]
        if (set(obj)!={"verdicts"} or len(votes)!=len(lines) or any(
                set(v)!={"i","supported"} or type(v["i"]) is not int or v["i"]!=i or type(v["supported"]) is not bool
                for i,v in enumerate(votes,1))):
            raise ValueError()
    except Exception:
        report["model_status"]="fallback"
        return report
    report["model_status"]="applied"
    for c,v in zip(checks,votes):
        if v["supported"]:
            if c["status"]!="review":
                c.update(status="keep",reason="该句未被本次核对标为越界。")
        else:
            reason="解读可能超出了所引原话。请核对用词与适用范围。"
            c.update(status="review",reason=reason)
            tip=dict(target=c["target"],reason=reason,proposal="仅复核这句解读，原记忆保持不变。",
                     refs=c["refs"],origin="model")
            report["model_suggestions"].append(tip)
            report["suggestions"].append(tip)
    return report
