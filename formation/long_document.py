"""获准的长原件按自然边界分段，段内串行，合并时不再调用模型。

起止均以 Python 字符计，区间含起不含止。只为复核者保留逐段原始返回，
合并视图将局部消息号还原为原件消息号，最终仍须按整份原件核对引用。
"""
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
import re

from .recall_filter import _NOTE, terms


@dataclass
class _Plan:
    pieces: list
    windows: list
    anchors: list
    limit: int


def _split(row, width):
    text = row["原话"]
    start = 0
    while start < len(text):
        end = min(len(text), start + width)
        forced = False
        if end < len(text):
            for separators in ("\n。！？；!?", "，,、 \t"):
                pos = max(text.rfind(s, start + width // 2, end) for s in separators)
                if pos >= 0:
                    end = pos + 1
                    break
            else:
                forced = not (text[end - 1].isspace() or text[end].isspace())
        if text[start:end].strip():
            key = row["消息号"]
            local = key if not start and end == len(text) else f"{key}_p{start}"
            yield {**row, "消息号": local, "原话": text[start:end]}, key, start, forced
        start = end


def _anchors(pieces):
    places = defaultdict(list)
    for i, (row, *_) in enumerate(pieces):
        places[re.sub(r"\s+", "", row["位置"])].append(i)
    # 仅按同一份授权材料中的显式位置带入对读原文，不预设语义关系。
    return [(places[m[1]][-1], indices[0]) for name, indices in places.items()
            if (m := _NOTE.match(name)) and m[1] in places]


def plan_document(source, policy):
    cfg = {"chars": 6000, "rows": 24, "max_windows": 6}
    if policy is not None:
        if not isinstance(policy, dict) or policy.keys() - cfg.keys():
            raise ValueError("未知分段设置")
        cfg.update(policy)
    size, rows, limit = cfg["chars"], cfg["rows"], cfg["max_windows"]
    if (any(type(x) is not int for x in cfg.values()) or size < 24 or rows < 3
            or not 1 <= limit <= 64):
        raise ValueError("原文预算至少 24 字、3 行，每份最多处理 1 至 64 段")
    if "材料编号" not in source.provenance:
        return None
    if len(source.current) <= rows and sum(len(r["原话"]) for r in source.current) <= size:
        return None
    if source.history or any(r["来源类型"] != "原件" for r in source.current):
        raise ValueError("仅对同版原件分段")
    pieces = [piece for r in source.current for piece in _split(r, size // 3)]
    anchors = _anchors(pieces)
    related = defaultdict(set)
    for i, j in anchors:
        related[i].add(j)
        related[j].add(i)
    lengths = [len(piece[0]["原话"]) for piece in pieces]
    windows = []
    start = 0
    while start < len(pieces):
        # 为上下段各留一个原文片段。正文和脚注距离较远时利用剩余空间一同读。
        stop, left = start, max(0, start - 1)
        peers = set()
        while stop < len(pieces):
            peers.update(related.get(stop, ()))
            neighbors = set(range(left, min(stop + 2, len(pieces))))
            trial = peers | neighbors
            if len(trial) > rows or sum(lengths[i] for i in trial) > size:
                if stop == start:
                    # 片段上限是总字数的三分之一，因此本段和相邻两段一定放得下。
                    # 远处注释若未能同读，合并时检查是否需要提示。
                    selected = neighbors
                    stop += 1
                break
            selected = trial
            stop += 1
        windows.append((start, stop, sorted(selected)))
        start = stop
    return _Plan(pieces, windows, anchors, limit)


def _location(piece):
    row, key, start, _ = piece
    return {"消息号": key, "位置": row["位置"], "起": start, "止": start + len(row["原话"])}


def _merge(source, results, stage, inspect):
    """保留各段检查的失败状态。重叠处仅合并相同陈述与同一组引文。"""
    combined = {"候选": [], "待澄清": []}
    seen = set()
    checks = []
    warnings = []
    for mapping, part in results:
        warnings.extend(part[stage].get("完整性警报", []))
        raw = deepcopy(part[stage]["原始返回"])
        for item, check in zip(raw["候选"], part[stage]["逐条"]):
            # 无效候选可能含任意嵌套内容，不对它们做映射或去重。
            if check["处理"] == "待复核":
                refs = item["原话依据"]
                for ref in refs:
                    ref["消息号"] = mapping[ref["消息号"]]
                signature = (item["完整陈述"], tuple(sorted((r["消息号"], r["摘句"]) for r in refs)))
                if signature in seen:
                    continue
                seen.add(signature)
            combined["候选"].append(item)
            checks.append(check)
        # 仅 01 可能漏报此项，此时保留警报，由 03 独立回查。03 的字段和
        # 相关消息号已经逐段严格核验，未通过的整段不进入合并。
        for question in raw.get("待澄清", []):
            question["消息号"] = list(dict.fromkeys(mapping[k] for k in question["消息号"]))
            if question not in combined["待澄清"]:
                combined["待澄清"].append(question)
    # 原件上重校引文与数值。只在局部有唯一位置的引文须重新核查，不能猜偏移。
    merged = inspect(source, {"必要前文": [], "本轮消息": source.current}, combined)
    for old, check in zip(checks, merged["逐条"]):
        if old["处理"] != "待复核":
            check["定位"] = []
            check["处理"] = old["处理"]
            check["疑点"] = list(dict.fromkeys(old["疑点"] + check["疑点"]))
            check["建议追问"] = old["建议追问"]
    merged["分段合并视图"] = True
    if warnings:
        merged["完整性警报"] = warnings
    return merged


def _check_boundaries(plan, result, completed):
    report = result["Q"]
    cited = {loc["消息号"] for c in report["逐条"] if c["处理"] == "待复核"
             for loc in c["定位"]}
    issues = result["需补证"]
    for i, j in plan.anchors:
        body, note = plan.pieces[i], plan.pieces[j]
        if body[1] not in cited and note[1] not in cited:
            continue
        if not any(i in selected and j in selected for selected in completed):
            reason = "正文与对应注释未在同段对读，请核对跨段适用条件"
        elif ((body[1] in cited) != (note[1] in cited)
              and (len(terms(body[0]["原话"]) & terms(note[0]["原话"])) >= 2
                   or re.search(r"仅限|仅适用|除外|不得|限制|不适用", note[0]["原话"]))):
            reason = "正文和同处注释只引用了一方，请核对跨段判断及限制"
        else:
            continue
        issues.append({"分段缺口": True, "消息号": body[1], "注释消息号": note[1], "原因": reason})


def run_sections(question, source, plan, model, single, inspect):
    log = []
    result = {"来源": source.provenance, "需补证": deepcopy(source.gaps), "E": None, "Q": None,
              "允许直接写入": False, "分段": log}
    results, completed = [], []

    def read_window(system, payload):
        # 提取与独立质检均不把局部未见误写为全文缺失。
        scope = ("\n本次仅提供同一份长原件的一段及其获准上下文。只提取此处有原话支持的内容。"
                 "问题中还有别的部分未在本段出现时，不据此向人提问，不声称整份材料没有。"
                 "仅在本段已有陈述存在影响理解的真实歧义时列待澄清。不可猜测其他段。")
        return model(system + scope, payload)

    stopped = False
    for n, (start, stop, selected) in enumerate(plan.windows, 1):
        pieces = plan.pieces
        trace = {"段号": n, "主段": [_location(p) for p in pieces[start:stop]],
                 "联读": [_location(pieces[i]) for i in selected if not start <= i < stop]}
        log.append(trace)
        reason = ""
        if n > plan.limit or stopped:
            reason = "超过单份分段上限，未读取" if n > plan.limit else "前段调用中断，未读取"
        else:
            rows = [pieces[i][0] for i in selected]
            partial = type(source)(source.provenance, [], rows, [])
            try:
                part = single(question, partial, model=read_window)
            except Exception:
                # 供应商错误、内部调用异常均不可写进交接包，也不自行重试。
                stopped = True
                reason = "分段分析调用中断"
            else:
                trace["分析"] = part
                if not part["Q"] or part["Q"]["整份挂起"]:
                    reason = "分段未通过提取或复核检查"
                else:
                    completed.append(set(selected))
                    results.append(({pieces[i][0]["消息号"]: pieces[i][1] for i in selected}, part))
                    if any(p[3] for p in pieces[start:stop]):
                        reason = "原文过长且缺自然断句，请核查强制切分处的语义"
        if reason:
            result["需补证"].append({"分段缺口": True, "段号": n, "原因": reason,
                                  "范围": [trace["主段"][0], trace["主段"][-1]]})
        trace["状态"] = reason or "已复核"
    if results:
        result["E"] = _merge(source, results, "E", inspect)
        result["Q"] = _merge(source, results, "Q", inspect)
        _check_boundaries(plan, result, completed)
    else:
        result["E"] = {"整份挂起": ["没有成功复核的分段"]}
    return result
