"""离线试验。宿主先确认问题中立、材料已脱敏且可用于提取，再选取一份来源。

analyze(question, from_document("D", 1, {"第 2 页": "…"}), model=callback)
callback(system, payload) 每次必须使用独立、无工具且无历史的上下文。
本模块只读固定的两份指令。没有数据库、外部模型、自动修订或发布入口。
"""
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re

from cookbook_transcript import compact_events
from team_memory.session_records import _TOOLS
from .atom_check import inspect_atom_batch
from .atom_quality import literal_warnings, missing_main_passages, source_comparison
from .review_retention import compare_drafts
from .long_document import plan_document, run_sections


@dataclass(frozen=True)
class _Source:
    provenance: dict
    history: list
    current: list
    gaps: list


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("需要非空文本或编号")
    return value


def _ids(values):
    if isinstance(values, (str, bytes)):
        raise ValueError("请提供编号集合")
    items = [_text(v) for v in values]
    if len(items) != len(set(items)):
        raise ValueError("编号重复")
    return set(items)


def _message(key, speaker, text, kind, **meta):
    return {"消息号": _text(key), "发言人": _text(speaker), "原话": _text(text),
            "来源类型": kind, **meta}


def from_example(material_id, messages, *, human_ids):
    """只供已授权的单份例句。发言人标签和正文均不决定来源身份。"""
    humans = _ids(human_ids)
    if set(messages) != {"必要前文", "本轮消息"}:
        raise ValueError("例句只接受必要前文和本轮消息")
    groups = []
    for key in ("必要前文", "本轮消息"):
        group = []
        for row in messages[key]:
            if set(row) != {"消息号", "发言人", "原话"}:
                raise ValueError("例句消息字段越界")
            kind = "人类" if _text(row["消息号"]) in humans else "助手"
            group.append(_message(row["消息号"], row["发言人"], row["原话"], kind))
        groups.append(group)
    if not humans <= _ids(m["消息号"] for group in groups for m in group):
        raise ValueError("未知人类消息编号")
    return _Source({"例句编号": _text(material_id)}, *groups, [])


def from_document(material_id, version, passages):
    """一份同版本原件的获准片段，按阅读顺序给出 {具体位置: 连续原文}。"""
    if type(version) is not int:
        _text(version)
    rows = [_message(f"D{i}", "原件", text, "原件", 位置=_text(location))
            for i, (location, text) in enumerate(passages.items(), 1)]
    return _Source({"材料编号": _text(material_id), "版本": version}, [], rows, [])


def _body(event):
    # SessionRecords 的公开文字块。拒绝把附件、模型原始响应等拼接成引文。
    content = event.get("content")
    if isinstance(content, str):
        return _text(content)
    if (not isinstance(content, list) or len(content) != 1
            or not isinstance(content[0], dict) or content[0].get("type") != "text"):
        raise ValueError("需要单个可定位的公开文字块")
    return _text(content[0].get("text"))


def _tool_name(event):
    name = _text(event.get("name"))
    server = event.get("mcp_server_name")
    return _text(server) + "/" + name if server else name


_CALLS = {call: (result, ref) for call, result, ref in _TOOLS.values()}
_RESULTS = {result: ref for result, ref in _CALLS.values()}
_EXCLUDED = re.compile(r"(^|[./:_-])(library|ontology|memory|drafts?)([./:_-]|$)", re.I)


def _pair_tools(events, allowed, gaps):
    """只在已选事件中向前找同轮同族调用。重复结果使整对失效。"""
    calls, results, pairs = {}, {}, {}
    for event in events:
        kind = event["type"]
        if kind in _CALLS:
            calls[event["id"]] = event
        elif kind in _RESULTS:
            key = event.get(_RESULTS[kind])
            if not isinstance(key, str) or key not in calls:
                gaps.append({"消息号": event["id"], "原因": "工具返回缺少获准的先行调用"})
            else:
                results.setdefault(key, []).append(event)
    for key, call in calls.items():
        name = _tool_name(call)
        matches = results.get(key, [])
        if name not in allowed or _EXCLUDED.search(name):
            gaps.append({"消息号": key, "原因": "此工具不在本次可用范围"})
        elif (len(matches) != 1 or matches[0]["type"] != _CALLS[call["type"]][0]
              or matches[0]["turn_id"] != call["turn_id"]):
            gaps.append({"消息号": key, "原因": "缺少唯一的同轮同类工具返回"})
        else:
            result = matches[0]
            info = {"调用号": key, "工具名": name}
            try:
                args = json.dumps(call["input"], ensure_ascii=False, allow_nan=False)
                body = _body(result)
            except (KeyError, ValueError, TypeError):
                gaps.append({"消息号": key, "原因": "调用参数或返回正文不可定位"})
                continue
            pairs[key] = _message(key, name, args, "工具调用", **info)
            # 没有错误标记不代表执行成功，正文也可能包含非零退出码等。
            state = "报错" if result.get("is_error") is True else "未判定"
            pairs[result["id"]] = _message(result["id"], name, body,
                                          "工具返回", 状态=state, **info)
    return pairs


def from_session(snapshot, *, session_id, thread_id, turn_id, event_ids,
                 context_ids=(), allowed_tools=("originals.calculate",)):
    """从 SessionRecords.export 的单份快照显式选择已授权事件，工具需同时选中调用与返回。

    只选择可信原始工具。MCP 工具名有服务名时用 服务名/工具名。前文须早于本轮。
    """
    provenance = {"会话号": _text(session_id), "线程号": _text(thread_id), "轮次": _text(turn_id)}
    if snapshot["session"]["id"] != session_id:
        raise ValueError("会话不符")
    threads = [t for t in snapshot["threads"] if t["id"] == thread_id]
    if len(threads) != 1:
        raise ValueError("线程无法唯一定位")
    current_ids, history_ids = _ids(event_ids), _ids(context_ids)
    wanted = current_ids | history_ids
    if not current_ids or current_ids & history_ids:
        raise ValueError("请单独指定本轮事件")
    thread = threads[0]
    selected = [e for e in thread["events"] if e.get("id") in wanted]
    if _ids(e["id"] for e in selected) != wanted:
        raise ValueError("事件不在指定线程中")
    events = compact_events(selected)
    if len(events) != len(selected):
        raise ValueError("不可将内部事件用于提取")
    first = next((i for i, e in enumerate(thread["events"]) if e.get("turn_id") == turn_id), None)
    if first is None or not history_ids <= {e.get("id") for e in thread["events"][:first]}:
        raise ValueError("前文须早于本轮")
    for event in events:
        if (event["id"] in current_ids) != (_text(event.get("turn_id")) == turn_id):
            raise ValueError("事件轮次不符")
    gaps, history, current = [], [], []
    tools = _pair_tools(events, _ids(allowed_tools), gaps)
    for event in events:
        key, kind = event["id"], event["type"]
        if kind == "user.message" and thread["parent_thread_id"] is None:
            row = _message(key, "用户", _body(event), "人类")
        elif kind == "agent.message":
            row = _message(key, "助手", _body(event), "助手")
        elif kind in _CALLS or kind in _RESULTS:
            if key not in tools:
                continue
            row = tools[key]
        else:
            raise ValueError("线程转发、子线程指令或其他事件不可作为原始资料")
        row["轮次"] = event["turn_id"]
        (current if key in current_ids else history).append(row)
    return _Source(provenance, history, current, gaps)


_FAILURE = re.compile(
    r"失败|报错|未能|超时|未找到|\b(?:failed|failure|timeout|error)\b(?![\"']?\s*:\s*(?:false|null))"
    r"|(?:exit[ _]?code|returncode|退出码)[\"']?\s*[:=]?\s*-?[1-9]\d*", re.I)
_SUCCESS = re.compile(r"成功|已(?:经)?(?:完成|修复|生效|验证|证实|通过)|验证通过|确认无误")
_UNCERTAIN = re.compile(r"未验证|尚未核实|未经核实|未复查|待验证|没有验证|未确认|尚未验证")
_DIRECT = {"人类", "原件", "工具返回"}


def _check_basis(statement, refs, reasons):
    """补充保守的字面预警。语义、遗漏、因果和相关性仍须人审。"""
    outputs = {r["消息号"]: r for r in refs if r["来源类型"] == "工具返回"}
    if outputs:
        if len(outputs) != 1 or any(r["来源类型"] != "工具返回" for r in refs):
            reasons.append("工具观察应单独引用同一次返回")
        else:
            row = next(iter(outputs.values()))
            failed = row["状态"] == "报错" or bool(_FAILURE.search(row["原话"]))
            prefix = "工具报错" if failed else "工具返回"
            if not statement.startswith(prefix):
                reasons.append("工具观察应标明" + prefix)
            if failed and re.search(r"因此|所以|足以|可知|证明|必然", statement):
                reasons.append("报错不能直接推出业务结论")
            if _SUCCESS.search(statement):
                reasons.append("工具返回不能单独证明业务成功或已验证")
    elif statement.startswith(("工具返回", "工具报错")):
        reasons.append("缺少工具返回依据")
    if any(_UNCERTAIN.search(r["原话"]) for r in refs) and _SUCCESS.search(statement):
        reasons.append("原话含未验证限定，需核对断言强度")


def _inspect(source, messages, output):
    rows = {m["消息号"]: m for m in source.history + source.current}
    # 旧检查把允许引用的消息集合命名为 human_ids。此处拓展白名单，
    # 保留真实来源身份，工具与文档不伪装成人类发言。
    eligible = {k for k, m in rows.items() if m["来源类型"] in _DIRECT}
    # 旧校验器只接收陈述与引文。推断始终留在原始返回中供质检，不进入
    # 原话定位或陈述校验。嵌套对象等越权字段仍按原校验器的严格结构拒收。
    core = deepcopy(output)
    if isinstance(core, dict) and isinstance(core.get("候选"), list):
        for candidate in core["候选"]:
            if isinstance(candidate, dict) and isinstance(candidate.get("AI推断"), str):
                del candidate["AI推断"]
    report = inspect_atom_batch(messages, core, human_ids=eligible)
    report["原始返回"] = deepcopy(output)
    if report["整份挂起"]:
        return report
    for check, item in zip(report["逐条"], output["候选"]):
        reasons = check["疑点"]
        if "缺本轮人类原话" in reasons:
            reasons[reasons.index("缺本轮人类原话")] = "缺本轮可引用的直接依据"
        refs = []
        for location in check["定位"]:
            row = rows[location["消息号"]]
            refs.append(row)
            location.update(source.provenance)
            location.update({k: row[k] for k in ("来源类型", "轮次", "位置", "调用号", "工具名", "状态")
                             if k in row})
        if refs:
            from .knowledge_history import personal
            passages = [q.get("摘句", "") for q in item.get("原话依据", []) if isinstance(q, dict)]
            if any(personal(s) for s in (item["完整陈述"], item.get("AI推断"), *passages) if isinstance(s, str)):
                reasons.append("个人偏好或表达风格不进入团队知识，请单独摘引有依据的知识和条件")
            _check_basis(item["完整陈述"], refs, reasons)
            if not reasons:
                reasons.extend(literal_warnings(item, rows, eligible))
            if reasons and check["处理"] == "待复核":
                check["处理"] = "挂起"
    return report


def _unique_object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("重复字段")
    return obj


def _request(stage, payload, source, messages, model):
    system = Path(__file__).with_name("analyzer_" + stage + ".md").read_text(encoding="utf-8")
    raw = deepcopy(model(system, deepcopy(payload)))
    try:
        output = json.loads(raw, object_pairs_hook=_unique_object) if isinstance(raw, str) else raw
    except ValueError:
        # 无法解析时交由旧检查整份挂起，保留错误返回供授权人员核对。
        output = raw
    # 仅首轮且只有“待澄清”缺失时，用临时结构逐条检查已有候选。原始返回和
    # 交给独立质检的初稿始终保留缺项，不能把未报告改成“确认没有疑问”。
    if (stage == "extract" and isinstance(output, dict) and set(output) == {"候选"}
            and isinstance(output["候选"], list) and output["候选"]):
        report = _inspect(source, messages, {**output, "待澄清": []})
        report["原始返回"] = deepcopy(output)
        report["完整性警报"] = ["初稿未报告待澄清项，需独立回查原件"]
        if any(c["处理"] != "待复核" for c in report["逐条"]):
            report["整份挂起"].append("初稿漏报待澄清项且含异常候选，停止传递")
    else:
        report = _inspect(source, messages, output)
        if stage == "review" and isinstance(output, dict) and set(output) == {"候选"}:
            report["整份挂起"].append("复核稿未报告待澄清项，无法确认已核查歧义")
    if isinstance(raw, str):
        report["返回原文"] = raw
    return report


def analysis_budget(source, document_policy=None):
    """给主控预留请求数。单份材料内串行，每个计划读取的分段至多两次。"""
    if not isinstance(source, _Source):
        raise TypeError("请使用获准的来源")
    plan = plan_document(source, document_policy)
    return 2 * (min(len(plan.windows), plan.limit) if plan else 1)


def analyze(question, source, *, model, document_policy=None):
    """短文、对话维持一次提取一次质检。长原件逐段执行，两次都仅发送本段。

    document_policy 控制每次原文 chars、含上下文的行数 rows 和最大分段数
    max_windows。上限不包括问题、提示词、消息元数据和质检初稿。
    """
    if not isinstance(source, _Source):
        raise TypeError("请用 from_session、from_example 或 from_document 准备单份来源")
    source = deepcopy(source)
    plan = plan_document(source, document_policy)
    if plan:
        result = run_sections(_text(question), source, plan, model, _single, _inspect)
        if result["Q"] is not None:
            result["Q"]["原件对照"] = source_comparison(result["E"], result["Q"], _DIRECT)
            missing = compare_drafts(result["E"], result["Q"], _DIRECT)
            if missing:
                result["Q"]["删减提醒"] = missing
        return result
    return _single(question, source, model=model)


def _single(question, source, *, model):
    """返回两次独立请求的检查报告。Q 完整替换 E，任何返回都不能直接写库。

    模型函数接受 system 文本和 payload 字典，返回字典或 JSON 字符串。
    请求异常直接抛出，不重试。初稿只漏报待澄清且有通过检查的候选可交给 Q，
    其他结构异常或无可用本轮来源时停止。
    """
    messages = {"必要前文": source.history, "本轮消息": source.current}
    payload = {"本次问题": _text(question), **messages}
    result = {"来源": source.provenance, "需补证": source.gaps, "E": None, "Q": None,
              "允许直接写入": False}
    if not any(r["来源类型"] in _DIRECT for r in source.current):
        result["需补证"].append({"原因": "无本轮可引用的直接来源"})
        return result
    draft = result["E"] = _request("extract", payload, source, messages, model)
    if draft["整份挂起"]:
        return result
    # 不把模型擅加的字段带入下一上下文。内容疑点则交由 Q 回看原文。
    if any("候选字段不完整或越界" in c["疑点"] or "消息号或引文无效" in c["疑点"]
           for c in draft["逐条"]):
        draft["整份挂起"].append("初稿含越界字段或无效引用，停止传递")
        return result
    review = {**payload, "初稿": draft["原始返回"]}
    checked = result["Q"] = _request("review", review, source, messages, model)
    # 仅留给复核者查看，不加入模型输入，不以引用数量判断遗漏。
    checked["原件对照"] = source_comparison(draft, checked, _DIRECT)
    missing = compare_drafts(draft, checked, _DIRECT)
    if missing:
        checked["删减提醒"] = missing
    result["需补证"].extend(missing_main_passages(checked, source.provenance))
    return result
