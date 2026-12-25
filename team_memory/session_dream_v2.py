"""已批准会话判断和最终回答的只读复盘。每次调用使用独立的 Lead 目录。

宿主先用 MemoryStore.visible(docs) 定义本轮可读范围，sources 为该快照中的
一基索引。这里没有原始工具导出，只重建本次可见摘录和确实收到的最终回答。
"""
from datetime import date
from hashlib import sha256
import re

from team_memory import dream_history
from team_memory import dream_workflow
from team_memory import memory_dream
from team_memory.session_calendar_v2 import calendar_hints
from team_memory.session_review import _DATE, _as_date, review_answer


def _answer_session(question, answer, selected):
    # 与原梦境绑定器相同，以“类型、陈述”定位。仅在本次已引范围内合并
    # 相同陈述的多个出处，不把两个恰好同名、但未引用的判断混在一起。
    unique, evidence, rows = {}, [], []

    def collect(kind, item, dest):
        key = kind, item["claim"]
        if key not in unique:
            unique[key] = dict(claim=key[1], refs=[])
            dest.append(unique[key])
            evidence.append(dict(n=len(evidence) + 1, kind=kind, claim=key[1]))
        piece = unique[key]
        for ref in item["refs"]:
            if ref not in piece["refs"]:
                piece["refs"].append(ref)
        return piece

    for row in selected:
        main = collect("claim", row, rows)
        for field, kind in (("limits", "limit"), ("explanations", "explanation")):
            group = main.setdefault(field, [])
            for child in row[field]:
                collect(kind, child, group)
    payload = dict(question=question, evidence=evidence)
    # 生成器只返回整段的出处。保留整段一次核对，不编造句子和原子之间的逐条引用。
    line = dict(text=answer, refs=list(range(1, len(evidence) + 1)))
    events = memory_dream._pair("final", "memory.interpret", {"context": payload}, {"sentences": [line]})
    digest = sha256(memory_dream._json([events, rows]).encode()).hexdigest()
    session = memory_dream._reconstructed(digest, "最终回答及本轮引文重建", events)
    session["session"]["status"] = "idle"
    return dream_history.answer_transcript(session, rows)


_ELAPSED = re.compile(
    r"(\d+) (?:calendar )?days? \((\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)\)[.]?", re.I)
_DATE_QUESTION = re.compile(r"\b(?:when did|what (?:was the )?date|which date|what day)\b", re.I)
_VAGUE = re.compile(
    r"\b(?:since|until|before|after|from|around|approximately|about|during|by|or|"
    r"later|earlier|within|if|probably|maybe|might|possibly|ago today)\b", re.I)


def _time_check(question, answer, quotes):
    interval = _ELAPSED.fullmatch(answer.strip())
    if interval:
        try:
            days = abs((date.fromisoformat(interval[2]) - date.fromisoformat(interval[3])).days)
        except ValueError:
            return "回答用来计算间隔的日期不是有效日历日期。"
        if int(interval[1]) != days:
            return f"回答报告 {interval[1]} 天，所列两日相差 {days} 天。请核对起止日期和计数方法。"
    if not _DATE_QUESTION.search(question) or len(quotes) != 1:
        return
    supplied = list(_DATE.finditer(answer.lower()))
    text, base = quotes[0]
    if (len(supplied) != 1 or _DATE.search(text.lower()) or _VAGUE.search(text + " " + answer)
            or len(text) > 240 or re.search(r"[.!?]\s+\w", text)):
        return
    hints = calendar_hints("", "", [dict(id=1, date=base, text=text)])
    if len(hints) != 1 or not hints[0].get("date"):
        return
    try:
        observed = _as_date(supplied[0], "")
    except ValueError:
        return
    h = hints[0]
    if observed.isoformat() != h["date"]:
        return (f"引文中的“{h['phrase']}”按该会话日期落在 {h['date']}，回答给出 {observed}。"
                "请核对是否确为同一事件和同一时间基准。")


_PAST = {
    "go": "went", "buy": "bought", "meet": "met", "run": "ran", "take": "took",
    "fly": "flew", "travel": "travelled|traveled", "move": "moved", "start": "started",
    "visit": "visited", "attend": "attended", "finish": "finished", "complete": "completed",
    "adopt": "adopted", "hike": "hiked", "graduate": "graduated", "join": "joined",
}
_PLAN = re.compile(
    r"\b(?:i|we)(?: (?:plan|hope|intend|want) to|(?:'m|'re| am| are) "
    r"(?:planning|going|hoping|intending) to| will|'ll) (" + "|".join(_PAST) + r")\b")
_UNCERTAIN = re.compile(
    r"\b(?:plan\w*|intend\w*|expect\w*|hope\w*|scheduled|booked|want\w*|might|would|could|"
    r"will|going to|if|maybe|possibly|no|not|never|unclear|unsure|unconfirmed|apparently)\b|n't\b")


def _plan_check(question, answer, quotes):
    # 只有全部引文都只指向同一拟议动作，才提示过去式或明确的肯定答复。
    said = answer.casefold().replace("’", "'")
    if not quotes or _UNCERTAIN.search(said) or "?" in said:
        return
    verbs = set()
    for text, _ in quotes:
        text = text.casefold().replace("’", "'")
        plans = list(_PLAN.finditer(text))
        if len(plans) != 1 or re.search(
                r"[.!?;]\s*\w|\b(?:and|but|actually|again|already|previously|finally|did|done|another)\b", text):
            return
        verb = plans[0][1]
        if re.search(r"\b(?:" + _PAST[verb] + r")\b", text):
            return
        verbs.add(verb)
    if len(verbs) == 1:
        verb = next(iter(verbs))
        direct = re.search(r"\b(?:you|we|i) (?:" + _PAST[verb] + r")\b", said)
        yes = re.match(r"yes\b", said) and re.search(r"\bdid (?:i|we) " + verb + r"\b", question, re.I)
        if direct or yes:
            return "所引原话只明确了计划或意愿，回答却表示已完成。请查是否另有实际发生的记录。"


def _local_checks(question, answer, refs, dates):
    quotes = []
    for ref in refs:
        stamp = re.search(r"\b\d{4}[/\-]\d{1,2}[/\-]\d{1,2}\b", ref["位置"])
        base = stamp[0] if stamp else dates.get(_ref_id(ref), "")
        quotes.append((ref["摘句"], base))
    notes = review_answer(question, answer)
    for check in (_time_check, _plan_check):
        reason = check(question, answer, quotes)
        if reason:
            notes.append(reason)
    return notes


def _ref_id(ref):
    return tuple(ref[k] for k in ("材料编号", "版本", "位置", "摘句"))


def _empty():
    return dict(skipped=True, skip_reason="没有获准判断，跳过本轮复盘。", changed=False,
                checks=[], selected=[], suggestions=[], model_status="skipped",
                model_suggestions=[], model_rejected=0, index="", pages={}, evidence_events={},
                workflow=dict(inputs_processed=0, inputs_expected=0, organized=False, failures=[],
                              index_entries=0, changes=[], organizer_error=None),
                answer_sources=[], answer_bindings=[], answer_review=[], answer_suggestions=[],
                answer_checked=False, reconstructed=False)


def run_dream(rows: list, question: str, reply: dict, *, model=None) -> dict:
    """每题一次留档 Lead，按原件重建会话。可选模型遵循原来的 model(system, payload)。

    workflow、index、pages 原样保留。额外的英文检查在汇总后执行，在 checks、
    suggestions 和 answer_review 中标出，不把本机补查计作模型发现或新增一次整理。
    """
    if not rows:
        return _empty()
    # 防止按过滤后的数组下标重新解释旧引用。
    records = [memory_dream._record(row) for row in rows]
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("复盘不能混用同一判断的多个版本。")
    sources = reply.get("sources", [])
    if (not isinstance(sources, list) or any(type(n) is not int or not 1 <= n <= len(rows) for n in sources)
            or len(set(sources)) != len(sources)):
        raise PermissionError("回答的引用不属于本轮授权记录，不能复盘。")
    answer = reply.get("answer")
    answered = reply.get("status") == "answered" and bool(sources)
    if answered and (not isinstance(answer, str) or not answer.strip() or not isinstance(question, str)):
        raise ValueError("问题和回答应为有效文本。")
    transcripts = dream_workflow.batches(records)
    chosen = [records[n-1] for n in sources] if answered else []
    if answered:
        transcripts.append(_answer_session(question, answer, chosen))
    if len(transcripts) > 20:
        raise ValueError("超过一轮 Lead 的 20 份输入上限，请按问题划分授权快照。")
    report = dream_workflow.execute(transcripts, model=model)
    report.update(skipped=False, skip_reason="" if answered else "本次没有带出处的答案，仅复盘已核判断。",
                  answer_checked=False, reconstructed=True,
                  answer_sources=list(sources) if answered else [], answer_review=[], answer_suggestions=[],
                  answer_bindings=[dict(n=n, id=r["id"], version=r["version"]) for n, r in zip(sources, chosen)])
    if not answered:
        return report
    original_ids = {r["id"] for r in records}
    matches = [c for c in report["checks"] if c["target"] not in original_ids
               and c["target"].startswith("answer-") and c["observed"] == answer]
    if len(matches) != 1:
        report["skip_reason"] = "回答分析任务未正常交稿，不能据此判定通过。"
        return report
    check = matches[0]
    dates = {_ref_id(ref): rows[n-1].get("date") for n, r in zip(sources, chosen)
             for ref in memory_dream._refs(r)}
    notes = _local_checks(question, answer, check["refs"], dates)
    if notes:
        check.update(status="review", reason="\n".join([check["reason"], *notes]), local_review=notes)
        report["suggestions"].append(dict(target=check["target"], refs=check["refs"], origin="local",
                                          reason="\n".join(notes),
                                          proposal="回查回答和所引片段，保留原始材料，不自动改判。"))
    tips = [s for s in report["suggestions"] if s["target"] == check["target"]]
    report.update(answer_checked=True, answer_suggestions=tips,
                  answer_review=list(dict.fromkeys(r for tip in tips for r in tip["reason"].splitlines())))
    return report
