"""对已核对的单项新旧记录给出建议。原话仅供回查，程序不从句子推断条件。"""
from copy import deepcopy


def _verified_fix(old, new, facts):
    evidence = facts.get("复核依据")
    return (facts.get("指向旧版") == old["版本"] and facts.get("旧错已核实") is True
            and isinstance(evidence, str) and bool(evidence.strip()) and facts.get("结论") == "不相容")


def _independent(old, new, facts):
    return (facts.get("依据关系") == "已核实独立" and bool(facts.get("独立性依据"))
            and old.get("来源") and new.get("来源") and old["来源"] != new["来源"])


# 每项为建议、理由和判定函数。增加规则时可另传扩展表，重叠时不按顺序抢先决定。
RULES = {
    "重复转述": ("保留两处出处，归回原记录，不增加独立依据。", "条件和结论相同，已查明转述来自同一次核对。",
             lambda a, b, f: f.get("条件") == "可比" and f.get("结论") == "相同"
             and f.get("依据关系") == "已核实同源" and f.get("仅转述") is True),
    "独立验证": ("在同一结论下另列独立依据，保留各自的核验过程。", "条件可比，结论一致，已给出独立核验的依据。",
             lambda a, b, f: f.get("条件") == "可比" and f.get("结论") == "相同" and _independent(a, b, f)),
    "补充知识": ("将推导或方法附在原结论旁，保留各自的出处。", "新内容解释原结论或补充核对方法，没有改变结论范围。",
             lambda a, b, f: f.get("条件") == "可比" and f.get("结论") in ("相容", "相同")
             and f.get("新增内容") in ("推导", "核对方法", "解释", "操作步骤")),
    "补充限制": ("建议更新适用范围，并复查超出范围的旧用法。", "新增的是适用边界，原判断在保留范围内仍成立。",
             lambda a, b, f: f.get("条件") in ("收窄原范围", "更新边界") and f.get("结论") == "范围内保留"),
    "不同条件": ("同一问题下分情况说明，使用前核对本次条件。", "两条记录适用的情形不同，可以分别成立。",
             lambda a, b, f: f.get("条件") == "不同" and f.get("分支可并存") is True),
    "结论冲突": ("并列保留双方说法，争议部分暂停采用，等待复核。", "条件可比但结论不相容，尚不能认定哪一条出错。",
             lambda a, b, f: f.get("条件") == "可比" and f.get("结论") == "不相容" and not _verified_fix(a,b,f)),
    "明确纠错": ("建议修订所指旧版，保留旧说法、依据与修订经过。", "已经核实旧错，且明确指向本次比较的旧版本。",
             lambda a, b, f: f.get("条件") == "可比" and _verified_fix(a,b,f)),
    "全新问题": ("建议独立建立复合记忆，必要时关联原问题。", "新旧记录回答不同问题，不能只因用词相近就并入。",
             lambda a, b, f: f.get("问题") == "不同"),
}


def compare(old, new, facts, *, rules=None):
    """每次比较一个已拆分的判断。未决时不并入，不改动旧版，不产生写入或发布权限。"""
    rules = RULES if rules is None else rules
    result = {"关系": None, "建议": "先独立保留新记录及出处，待核后再决定如何关联。",
              "理由": "已给信息不足以唯一归类。", "版本关联": [old.get("版本"), new.get("版本")],
              "独立依据增量": 0, "待核": True, "仅建议": True,
              "原话": [deepcopy(old.get("原话")), deepcopy(new.get("原话"))]}
    if not all(row.get(k) for row in (old, new) for k in ("版本", "原话", "来源")):
        result["理由"] = "缺少版本、原话或出处。"
        return result
    if old["版本"] == new["版本"] or facts.get("指向旧版", old["版本"]) != old["版本"]:
        result["理由"] = "版本重复或纠正指向另一版本，须先找回目标原文。"
        return result
    if facts.get("问题") not in ("相同", "不同"):
        result["理由"] = "还不能确定是否在回答同一问题。"
        return result
    if facts.get("问题") == "不同" and "指向旧版" in facts:
        result["理由"] = "问题不同，却同时指向旧版纠错，需要核实。"
        return result
    if facts.get("仅转述") is True and facts.get("新增内容"):
        result["理由"] = "同时声称仅转述和新增内容，须对照原话核实差别。"
        return result
    hits = [name for name, (_, _, match) in rules.items()
            if (name == "全新问题") == (facts["问题"] == "不同") and match(old, new, facts)]
    if len(hits) != 1:
        if hits:
            result["理由"] = "同时符合多条规则，请先拆开判断。"
        elif facts.get("条件") == "未知":
            result["理由"] = "尚未确认条件能否比较。"
        elif facts.get("结论") == "相同":
            result["理由"] = "结论相同，尚不能判定是转述还是独立验证。"
        return result
    name = hits[0]
    action, reason, _ = rules[name]
    result.update(关系=name, 建议=action, 理由=reason, 独立依据增量=int(name == "独立验证"), 待核=name == "结论冲突")
    return result


def review_for_reuse(old, new, facts, *, proposal=None):
    """只读复核。facts 是另行核对过的判断，模型输出不能补充事实或授权修改。"""
    result = compare(old, new, facts)
    relation = result["关系"]
    confirmed = relation == "明确纠错" and _verified_fix(old, new, facts)
    guidance = {
        None: "独立保留，先查关系所缺的线索。",
        "结论冲突": "并列原话，暂停采用争议结论，不裁定谁错。",
        "明确纠错": "保留旧版，提交更正建议，复核后才可使用修正版。",
        "补充知识": "保留新增解释或步骤，单独核对其内容，不增加独立依据。",
        "重复转述": "保留转述出处，不增加独立依据。",
    }.get(relation, "按已有核验范围整理，复用前另查适用条件。")
    consistent = None
    if proposal is not None:
        labels = (None, *RULES.keys())
        code = proposal.get("判定") if isinstance(proposal, dict) else None
        consistent = (type(code) is int and 0 <= code < len(labels)
                      and labels[code] == relation and proposal.get("旧错已证实") is confirmed
                      and isinstance(proposal.get("理由"), str) and bool(proposal["理由"].strip()))
        if not consistent:
            guidance = "模型与核对结果不一致或返回不完整，保留双方原话，暂停合并并交人复核。"
    return {**result, "关系可判": relation is not None, "旧错已证实": confirmed,
            "模型与核对一致": consistent, "复用建议": guidance, "待核": result["待核"] or consistent is False}
