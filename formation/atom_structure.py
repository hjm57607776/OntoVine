"""把 analyze(...) 的 Q 报告交给复核者。序号只在本批内指向原 Q 候选。

一条记忆讲清一个能单独核对的判断，离开原文也不能变意思。
原样保留陈述和各处依据，不拆句、不合并。逐字定位只能核对出处，
判断能否独立核对、归属和限定是否忠实仍须对照原文。无发布入口。
"""
from copy import deepcopy
from hashlib import sha256
from .retention_gate import review_gaps


def _evidence(item, locations, messages, source, neighbors):
    """沿用 01 的可信定位。起止为原消息内的字符下标，含起不含止。"""
    refs = item["原话依据"]
    if not locations or len(refs) != len(locations):
        return None
    evidence = []
    for ref, loc in zip(refs, locations):
        message = messages.get(loc["消息号"])
        if not message or message["消息号"] != ref["消息号"]:
            return None
        # 前文有自己的轮次，不能用本轮号覆盖。
        origin = {**source, **message}
        if any(origin.get(k) != v for k, v in loc.items() if k not in ("起", "止")):
            return None
        text = message["原话"]
        start, end = loc["起"], loc["止"]
        if not 0 <= start < end <= len(text) or text[start:end] != ref["摘句"]:
            return None
        entry = {**loc, "发言人": message["发言人"], "摘句": ref["摘句"]}
        if loc["消息号"] in neighbors:
            entry["相邻消息号"] = neighbors[loc["消息号"]].copy()
        if "版本" not in source:
            # 会话和例句没有材料版号，只提供该条原话的内容指纹。
            entry["原话SHA256"] = sha256(text.encode("utf-8")).hexdigest()
        evidence.append(entry)
    return evidence


def _neighbors(messages):
    """只标出本次获准原件片段的阅读顺序，不推定脚注指向或相邻片段内容。"""
    ids = [r["消息号"] for r in messages if r["来源类型"] == "原件"]
    return {key: ids[max(0, i-1):i] + ids[i+1:i+2] for i, key in enumerate(ids)}


def build_atom_candidates(analysis):
    """接收 formation.analyzer.analyze 的完整返回，不再请求模型。

    只交接 Q 的待复核项。挂起项按序号回查 Q 原始返回，避免把无效
    摘句或模型越界字段当作依据带往下一步。待澄清问题单列。
    """
    result = {"来源": deepcopy(analysis["来源"]), "需补证": deepcopy(analysis["需补证"]),
              "候选": [], "挂起": [], "待澄清": [], "整份挂起": [], "允许直接写入": False}
    report = analysis["Q"]
    if report is None:
        result["整份挂起"] = deepcopy((analysis["E"] or {}).get("整份挂起") or ["没有 Q 复核结果"])
        return result
    if report["整份挂起"]:
        result["整份挂起"] = deepcopy(report["整份挂起"])
        return result

    output = report["原始返回"]
    checks = report["逐条"]
    if [c["序号"] for c in checks] != list(range(1, len(output["候选"]) + 1)):
        result["整份挂起"].append("Q 候选与逐条检查不对应")
        return result
    result["待澄清"] = deepcopy(output["待澄清"])
    raw = report["原始消息"]
    messages = {m["消息号"]: m for m in raw["必要前文"] + raw["本轮消息"]}
    neighbors = _neighbors(raw["本轮消息"])
    if report.get("删减提醒"):
        result["删减提醒"] = deepcopy(report["删减提醒"])
    gaps = review_gaps(analysis.get("E"), report)
    result["需补证"].extend(gaps)
    held = {i for gap in gaps for i in gap["暂缓序号"]}
    for item, check in zip(output["候选"], checks):
        if check["处理"] != "待复核" or check["疑点"]:
            result["挂起"].append(deepcopy(check))
            continue
        evidence = _evidence(item, check["定位"], messages, result["来源"], neighbors)
        if evidence is None:
            result["挂起"].append({"序号": check["序号"], "处理": "挂起",
                                   "疑点": ["Q 定位与来源或摘句不符"]})
            continue
        if check["序号"] in held:
            result["挂起"].append({"序号": check["序号"], "处理": "挂起",
                                   "疑点": ["复核后疑似删减原件细节，见需补证中的初稿与原话位置。"]})
            continue
        row = {"序号": check["序号"], "处理": "待复核",
               "完整陈述": item["完整陈述"], "原话依据": evidence}
        inference = item.get("AI推断")
        if isinstance(inference, str) and inference.strip():
            # 序号始终指向本条已定位的证据，不允许模型自报来源或核准状态。
            row["AI推断"] = {"说明": inference.strip(), "依据序号": list(range(1, len(evidence)+1)),
                             "可作证据": False, "处理": "待复核"}
        result["候选"].append(row)
    return result
