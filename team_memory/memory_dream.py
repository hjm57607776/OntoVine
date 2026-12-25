"""4.2 只读复查。没有写库、批准、修订、调度或外部模型客户端。

样例只读指定的四份原件。通用入口只接收宿主本次批准可见的判断快照。
每次运行只返回建议，调用者应在展示或交接前复查权限和版本是否变化。
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re

from team_memory.evidence import Originals, compute


_NUM = r"([0-9]+(?:\.[0-9]+)?)"
_REF = ("材料编号", "版本", "位置", "摘句")
_KINDS = {"value": "数值或单位", "scope": "适用范围", "polarity": "肯定或否定", "support": "引文支持程度"}


def _cite(doc, line):
    source = doc["source"]
    return dict(材料编号=source["code"], 版本=source["version"],
                位置=f"第 {line} 行", 摘句=doc["lines"][line-1])


def _find(doc, pattern):
    matches = [(m, _cite(doc, i)) for i, text in enumerate(doc["lines"], 1)
               for m in re.finditer(pattern, text)]
    if len(matches) != 1:
        raise ValueError("没有唯一的原文定位。")
    return matches[0]


def _number(doc, pattern):
    found, ref = _find(doc, pattern)
    value = Decimal(found[1])
    if value <= 0:
        raise ValueError("参数应为正数。")
    return value, ref


def _speed(paper, card):
    # 解析本轮材料给出的系数，不以基准参考区间反推输入。
    ratio, definition = _find(paper, r"U平均[＝=]\s*" + _NUM + r"\s*Umax\s*/\s*" + _NUM)
    _, formula = _find(paper, r"St[＝=]\s*f\s*D\s*/\s*U平均")
    peak, inlet = _number(card, r"P1 的二维抛物线形式，峰值\s*" + _NUM + r"\s*m/s")
    _, choice = _find(card, "按 P1 速度定义")
    if "二维抛物线" not in definition["摘句"] or "均匀入口" in inlet["摘句"]:
        raise ValueError("剖面不匹配。")
    a, b = Decimal(ratio[1]), Decimal(ratio[2])
    if min(a, b) <= 0:
        raise ValueError("系数无效。")
    return peak*a/b, [definition, inlet, choice, formula], f"U平均 = {peak} × {a} / {b}", dict(umax=float(peak))


def _frequency(paper, card, series, batch):
    _, method = _find(paper, r"升力系数最大值作为一个周期的起点")
    step, interval = _number(card, r"升力系数每\s*" + _NUM + r"\s*s 导出")
    window, bounds = _find(card, r"(\w+)升力时序\.csv 的\s*" + _NUM + r" 至 " + _NUM + r" s（含首尾）")
    lo, hi = Decimal(window[2]), Decimal(window[3])
    if (window[1] != batch or hi <= lo or "约定该段为稳定周期窗口" not in bounds["摘句"]
            or series["lines"][:1] != ["算例,时间_s,升力系数_CL_合成"]):
        raise ValueError("时序、单位或窗口不匹配。")
    points = []
    for n, text in enumerate(series["lines"][1:], 2):
        name, time, lift = text.split(",")
        t, y = Decimal(time), Decimal(lift)
        if (name != batch or not all(v.is_finite() and abs(v.adjusted()) <= 300 for v in (t, y))
                or points and t - points[-1][0] != step):
            raise ValueError("时间列不连续或与工况不符。")
        points.append((t, y, n))
    peaks = [i for i, (t, y, _) in enumerate(points)
             if 0 < i < len(points)-1 and lo <= t <= hi and points[i-1][1] < y > points[i+1][1]]
    if len(peaks) < 3 or points[peaks[0]][0] != lo or points[peaks[-1]][0] != hi:
        raise ValueError("无法核实完整周期。")
    gaps, ranges = [], []
    for a, b in zip(peaks, peaks[1:]):
        gaps.append(points[b][0] - points[a][0])
        lift = [p[1] for p in points[a:b+1]]
        ranges.append(max(lift) - min(lift))
    # 沿用教学模板的单频稳定性检查，不据此推断求解收敛。
    if max(gaps)-min(gaps) > step or max(ranges)-min(ranges) > max(ranges)*Decimal("0.1"):
        raise ValueError("需先核实稳定窗口。")
    periods = len(peaks)-1
    refs = [method, interval, bounds, _cite(series, 1)] + [_cite(series, points[i][2]) for i in peaks]
    details = dict(start=str(lo), end=str(hi), periods=periods, step=float(step),
                   peaks=[dict(line=points[i][2], time=str(points[i][0])) for i in peaks])
    return periods/(hi-lo), refs, f"f = {periods} 个完整周期 / ({hi} − {lo}) s", details


def _derived(paper, values):
    _, formula = _find(paper, r"St[＝=]\s*f\s*D\s*/\s*U平均")
    u, f, d = (values[k][0] for k in ("speed", "frequency", "diameter"))
    refs = [formula]
    for key in ("speed", "frequency", "diameter"):
        for ref in values[key][1]:
            if ref not in refs:
                refs.append(ref)
    return f*d/u, refs, f"St = {f:g} × {d:g} / {u:g}", {}


def _same(observed, expected):
    # 仅按草稿实际保留的小数位核对，不以文献范围代替相等判定。
    scale = observed.as_tuple().exponent
    tolerance = Decimal("0.5").scaleb(scale) if scale < 0 else Decimal(0)
    return abs(observed - expected) <= tolerance


def _locations(refs):
    return "、".join(dict.fromkeys(f"{r['材料编号']} v{r['版本']} {r['位置']}" for r in refs))


def _suggestion(check, reason, proposal, origin="local"):
    return dict(target=check["target"], reason=reason, proposal=proposal, refs=check["refs"], origin=origin)


def review_calculation(paper, card, series, draft, *, model=None):
    """复查同一合成教学模板。各参数按句式定位，允许草稿改行及输入值变动。"""
    batch = card["source"]["code"]
    if (not re.fullmatch(r"[A-Z][A-Z0-9]*", batch) or paper["source"]["code"] != "P1"
            or series["source"]["code"] != batch+"-CL" or not draft["source"]["code"].startswith(batch+"-")
            or not any(line.startswith("教学算例 "+batch+"　") for line in card["lines"])):
        raise ValueError("请提供同批工况、时序、草稿和基准依据。")
    values, observations, checks, calculation = {}, {}, {}, {}
    definitions = {
        "speed": ("参考速度", "m/s", r"参考速度\s*[＝=]?\s*"+_NUM+r"\s*m/s", lambda: _speed(paper, card)),
        "frequency": ("升力频率", "Hz", r"频率(?:按|为|[＝=])?\s*"+_NUM+r"\s*Hz",
                      lambda: _frequency(paper, card, series, batch)),
        "diameter": ("圆柱直径", "m", r"(?<![A-Za-z])D[＝=]\s*"+_NUM+r"\s*m(?!/)",
                     lambda: (*_number(card, r"圆柱 D[＝=]"+_NUM+r"\s*m，"), "工况卡直径", {})),
        "st": ("St", "", r"St[＝=]\s*"+_NUM, lambda: _derived(paper, values)),
    }
    for key, (label, unit, pattern, evaluate) in definitions.items():
        target = batch + ".draft_" + {"diameter":"D", "st":"St"}.get(key, key)
        item = checks[key] = dict(target=target, label=label, status="unknown", observed=None,
                                  expected=None, unit=unit, refs=[], reason="草稿缺少唯一可读的该项数值。")
        try:
            observed, ref = _number(draft, pattern)
            observations[key] = observed
            item.update(observed=float(observed), refs=[ref])
        except (ValueError, InvalidOperation):
            pass
        try:
            value, refs, formula, details = evaluate()
            if isinstance(refs, dict):
                refs = [refs]
            values[key] = value, refs
            calculation.update({key: float(value)}, **details)
        except (ValueError, KeyError, ArithmeticError):
            item["reason"] = "缺少匹配的定义、参数或有效时间窗口，暂不判断。"
            continue
        if key not in observations:
            continue
        status = "keep" if _same(observed, value) else "review"
        result = f"{formula} = {value:g} {unit}".rstrip()
        explanation = ""
        if key == "speed" and status == "review" and float(observed) == details["umax"]:
            explanation = "草稿的参考速度与入口峰值相同，P1 的分母采用截面平均速度。"
        item.update(status=status, expected=float(value), recalculation=result, refs=[ref, *refs],
                    reason=f"{explanation}{result}。依据见 {_locations([ref, *refs])}。")
    # 由草稿自身输入能重现的下游差异合并到根因，不把它记作独立的算术错误。
    roots = [k for k in checks if checks[k]["status"] == "review"]
    if "st" in roots and len(roots) > 1 and observations.keys() == checks.keys():
        f, d, u = (observations[k] for k in ("frequency", "diameter", "speed"))
        if _same(observations["st"], f*d/u):
            roots.remove("st")
            checks["st"]["depends_on"] = [checks[k]["target"] for k in roots]
    suggestions = []
    for key in roots:
        c = checks[key]
        text = f"建议复核{c['label']}，按原件将 {c['observed']:g} 改为 {c['expected']:g} {c['unit']}".rstrip()+"。"
        if c["target"] in checks["st"].get("depends_on", []):
            text += f"同步复算 St，当前复算值为 {calculation['st']:g}。"
            c = dict(c, refs=c["refs"] + [r for r in checks["st"]["refs"] if r not in c["refs"]])
        suggestions.append(_suggestion(c, c["reason"], text))
    return _report(list(checks.values()), suggestions, model, calculation=calculation)


def _sample_docs(role):
    archive = Originals(role=role)
    drafts = Originals(role=role, manifest=Path(__file__).resolve().parents[1] / "case_sources.json")
    return archive.current("P1"), archive.current("A"), archive.current("A-CL"), drafts.current("A-01")


def review_sample(*, model=None, role="member"):
    """不扫描项目目录。只通过原件注册表核验四个指定文件的权限、版本和摘要。"""
    return review_calculation(*_sample_docs(role), model=model)


_WIDE = re.compile("一律|必然|所有|全部|任何|总是|均可|始终")
_LIMIT = re.compile("仅|限于|限本|只有|除外|条件下|前提|除非")
_NEG = re.compile("不(?!同|仅)|未|没有|并非|禁止")


def _numbers(text):
    return {Decimal(v) for v in re.findall(r"[+-]?\d+(?:\.\d+)?", text)}


def _flag(item):
    text = item["claim"]
    quotes = [r["摘句"] for r in item["refs"]]
    body = "\n".join(quotes)
    if _numbers(text) - _numbers(body):
        return "value"
    if _WIDE.search(text) and _LIMIT.search(body) and not _WIDE.search(body):
        return "scope"
    compact = lambda s: re.sub(r"[\s，。；.]", "", s)
    if all(
            bool(_NEG.search(text)) != bool(_NEG.search(q))
            and compact(_NEG.sub("", text)) == compact(_NEG.sub("", q)) for q in quotes):
        return "polarity"
    return None


def _current(row):
    if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip()
            or type(row.get("version")) is not int or row["version"] <= 0
            or row.get("当前版本", row["version"]) != row["version"]
            or row.get("有效", True) is not True or row.get("可见", True) is not True
            or not all(isinstance(row.get(k), list) for k in ("limits", "explanations"))):
        return False
    def valid(ref):
        return (isinstance(ref, dict) and ref.get("可读", True) is True
                and all(isinstance(ref.get(k), str) and ref[k].strip() for k in ("材料编号","摘句","位置"))
                and (type(ref.get("版本")) is int and ref["版本"] > 0
                     or isinstance(ref.get("版本"), str) and ref["版本"].strip()))
    return all(isinstance(x, dict) and x.get("status", "accepted") == "accepted"
               and x.get("可读", True) is True and isinstance(x.get("claim"), str) and x["claim"].strip()
               and isinstance(x.get("refs"), list) and x["refs"] and all(map(valid, x["refs"]))
               for x in (row, *row["limits"], *row["explanations"]))


def review_memories(rows, *, feedback=None, reviewed=None, limit=5, model=None):
    """一次周期任务。reviewed[id] 为上次复查的轮次，越小越早。未查优先。

    相同轮次内先查有负反馈、数值或广泛断言的项，再查新版。反馈只用于排序。
    调用方按当前版本提供计数与轮次，不得将权限外或其他版本的反馈混进来。
    """
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError("单次复查数量应在 0 到 20 之间。")
    feedback, reviewed = feedback or {}, reviewed or {}
    def priority(row):
        ident = row["id"]
        votes = feedback.get(ident, {})
        risk = sum(weight*min(max(0, votes.get(name, 0)), 10)
                   for name, weight in (("incorrect", 5), ("scope", 3), ("missing", 2)))
        risk += int(bool(_numbers(row["claim"]) or _WIDE.search(row["claim"])))
        return reviewed.get(ident, -1), -risk, -row["version"], ident
    pool = [row for row in rows if _current(row)]
    if len({r["id"] for r in pool}) != len(pool):
        raise ValueError("复查只能使用每条判断的一个当前版本。")
    selected = sorted(pool, key=priority)[:limit]
    chosen = deepcopy(selected)
    checks, suggestions = [], []
    for row in chosen:
        entries = [row, *row["limits"], *row["explanations"]]
        refs = [{k:r[k] for k in _REF} for item in entries for r in item["refs"]]
        claim = "\n".join([row["claim"], *("限制　"+x["claim"] for x in row["limits"]),
                          *("解释　"+x["claim"] for x in row["explanations"])])
        item = dict(target=row["id"], version=row["version"], label=row.get("question", "判断"),
                    status="checked", observed=claim, expected=None,
                    reason="本地规则未发现明确差异，语义和适用性仍须人工核对。", refs=refs)
        flags = list(dict.fromkeys(kind for entry in entries if (kind := _flag(entry))))
        if flags:
            issue = "、".join(_KINDS[kind] for kind in flags)
            item.update(status="review", reason=f"请对照原话核查{issue}。依据见 {_locations(refs)}。")
            suggestions.append(_suggestion(item, item["reason"], "请保留限制并逐条核对原文，确认差异后再提出修订。"))
        checks.append(item)
    result = _report(checks, suggestions, model, remaining=len(pool)-len(chosen))
    if selected != chosen:
        raise PermissionError("复查过程中记录发生变化，请重新取得当前可见版本。")
    return result


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("模型输出有重复字段。")
    return obj


def _inspect(checks, model):
    records = []
    for n, c in enumerate(checks, 1):
        sample = "recalculation" in c
        claim = f"{c['label']} {c['observed']:g} {c['unit']}" if sample else c["observed"]
        refs = c["refs"][1:] if sample else c["refs"]
        records.append(dict(n=n, claim=claim, recalculation=c.get("recalculation", ""),
                            evidence=[dict(n=i, text=x["摘句"]) for i, x in enumerate(refs, 1)]))
    prompt = Path(__file__).with_name("memory-dream-prompt.md").read_text(encoding="utf-8")
    raw = model(prompt, {"records":deepcopy(records)})
    if isinstance(raw, str):
        raw = json.loads(raw, object_pairs_hook=_unique)
    if (not isinstance(raw, dict) or set(raw) != {"suggestions"} or not isinstance(raw["suggestions"], list)
            or len(raw["suggestions"]) > len(records)):
        raise ValueError("模型建议无效。")
    seen, proposed, rejected = set(), [], 0
    for row in raw["suggestions"]:
        if not isinstance(row, dict) or set(row) != {"n","kind","evidence"}:
            raise ValueError("无效的建议字段。")
        n, kind, cited = row["n"], row["kind"], row["evidence"]
        if (type(n) is not int or not 1 <= n <= len(records) or n in seen or kind not in _KINDS
                or not isinstance(cited, list) or not cited
                or not all(type(i) is int and 1 <= i <= len(records[n-1]["evidence"]) for i in cited)
                or len(set(cited)) != len(cited)):
            raise ValueError("建议无法定位。")
        seen.add(n)
        check = checks[n-1]
        if check["status"] == "keep":
            rejected += 1
            continue
        refs = check["refs"][1:] if "recalculation" in check else check["refs"]
        reason = f"模型建议核对{_KINDS[kind]}。依据见 {_locations([refs[i-1] for i in cited])}。"
        proposed.append(_suggestion(check, reason, "仅供复查。核清原话与限定后，再决定是否修订。", "model"))
    return proposed, rejected


def _report(checks, suggestions, model, **extra):
    selected = [c["target"] for c in checks]
    result = dict(checks=checks, selected=selected, suggestions=suggestions, changed=False,
                  model_status="off", model_suggestions=[], model_rejected=0, **extra)
    if model is None:
        return result
    eligible = [c for c in checks if c["status"] != "unknown"]
    if not eligible:
        result["model_status"] = "skipped"
        return result
    try:
        proposed, rejected = _inspect(eligible, model)
    except Exception:
        result["model_status"] = "fallback"
        return result
    result.update(model_status="applied", model_suggestions=proposed, model_rejected=rejected)
    if "calculation" not in result:
        local = {s["target"] for s in suggestions}
        for p in proposed:
            if p["target"] not in local:
                c = next(c for c in checks if c["target"] == p["target"])
                c.update(status="review", reason=p["reason"])
                suggestions.append(p)
    return result


# 仅封装单份 Cookbook 会话。目录挂载、授权和任务分派由宿主完成。
def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _blocks(text):
    return [dict(type="text", text=text)]


def _event_text(event):
    content = event.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list) and len(content) == 1 and content[0].get("type") == "text":
        return content[0].get("text", "")
    return ""


def _pair(key, name, args, result):
    return [dict(type="agent.tool_use", id=key, name=name, input=args),
            dict(type="agent.tool_result", id=key+"-out", tool_use_id=key,
                 is_error=False, content=_blocks(_json(result)))]


def _reconstructed(ident, title, events):
    name = "本地资料重建"
    return dict(log_format="managed_agents_export", session=dict(id=ident, title=title),
                note="根据获准材料在本机重建的输入，未声称这是历史会话实录。",
                agent=dict(name=name), threads=[dict(id="primary", agent_name=name,
                    parent_thread_id=None, events=events)])


def sample_transcript(*, role="member"):
    """用四份原件和一次真实的本机工具运行重建会话。此时未做草稿差异判断。"""
    *originals, draft = _sample_docs(role)
    def identity(doc):
        return {k:doc["source"][k] for k in ("code", "version", "sha256")}
    docs = [dict(source=identity(doc), lines=doc["lines"]) for doc in originals]
    events = [dict(type="user.message", id="draft", source=identity(draft),
                   content=_blocks("\n".join(draft["lines"])))]
    events += _pair("documents", "originals.current", {"sources":[d["source"] for d in docs]}, docs)
    # compute 只读 P1、工况和时序，不接触草稿。保留实际工具返回，不预填差异或建议。
    raw = compute("A", *(d["lines"] for d in docs))
    events += _pair("calculation", "evidence.compute", {"batch":"A", "documents":"documents-out"}, raw)
    return dict(_reconstructed("A-01", "A 批早期草稿与本机复算", events), dream_input={"kind":"sample"})


_TRACE = ("消息号", "起", "止", "来源类型", "调用号", "工具名", "状态")


def _record(row):
    if not _current(row):
        raise PermissionError("只接收当前获准、出处齐全的正式判断。")
    def atom(item):
        return dict(claim=item["claim"], refs=[{k:r[k] for k in (*_REF, *_TRACE) if k in r}
                                               for r in item["refs"]])
    return dict(id=row["id"], version=row["version"], question=row.get("question", "判断"), **atom(row),
                limits=[atom(x) for x in row["limits"]], explanations=[atom(x) for x in row["explanations"]])


def _refs(row):
    return [ref for item in (row, *row["limits"], *row["explanations"]) for ref in item["refs"]]


def _events(export):
    if (export.get("log_format") != "managed_agents_export" or not export.get("session", {}).get("id")
            or not isinstance(export.get("threads"), list)):
        raise ValueError("请提供一份完整的会话导出。")
    roots = [t for t in export["threads"] if t.get("parent_thread_id") is None]
    if len(roots) != 1 or not isinstance(roots[0].get("events"), list):
        raise ValueError("需要且只需要一个主线程。")
    return roots[0]["events"]


def record_transcript(row, *, original=None):
    """同一会话可附 1 至 20 条当前判断。调用方须先将已授权快照与来源编号绑定。

    原始导出完整保留，不补写对话。只有缺少历史导出时才用明确标记的摘录重建。
    """
    rows = [_record(x) for x in (row if isinstance(row, (list, tuple)) else [row])]
    if not 1 <= len(rows) <= 20 or len({x["id"] for x in rows}) != len(rows):
        raise ValueError("一份会话需要 1 至 20 条互不重复的当前判断。")
    if original is not None:
        _events(original)
        if "dream_input" in original:
            raise ValueError("请使用本轮获准的原始会话。")
        data = deepcopy(original)
    else:
        # 没有历史调用证据时只陈列摘录，不补造历史工具事件或成员对话。
        events = [dict(type="agent.message", id=f"excerpt-{i}", content=_blocks(_json(r)))
                  for i, r in enumerate((ref for x in rows for ref in _refs(x)), 1)]
        data = _reconstructed(rows[0]["id"], "正式判断的材料摘录", events)
    data["dream_input"] = dict(kind="records", original=original is not None, records=deepcopy(rows))
    return data


def _continuous(ref, text):
    if not isinstance(text, str):
        return False
    if "起" in ref or "止" in ref:
        a, b = ref.get("起"), ref.get("止")
        return type(a) is int and type(b) is int and 0 <= a < b <= len(text) and text[a:b] == ref["摘句"]
    return ref["摘句"] in text


def _source_result(ref, result, events):
    """仅读取宿主原件工具返回。必须有同轮、同编号的调用，位置和版本均须对应。"""
    if result.get("type") != "agent.tool_result" or result.get("is_error") is not False:
        return False
    calls = [e for e in events if e.get("id") == result.get("tool_use_id")
             and e.get("type") == "agent.tool_use" and e.get("name") in ("originals.current","originals.read")
             and e.get("turn_id") == result.get("turn_id")]
    if len(calls) != 1 or events.index(calls[0]) >= events.index(result):
        return False
    try:
        payload = json.loads(_event_text(result), object_pairs_hook=_unique)
        args = calls[0]["input"]
        for doc in payload if isinstance(payload, list) else [payload]:
            source = doc["source"]
            if not any(item.get("code") == source["code"] and item.get("version", source["version"]) == source["version"]
                       for item in args.get("sources", [args])):
                continue
            location = re.fullmatch(r"第\s*(\d+)\s*行", ref["位置"])
            if (location and source["code"] == ref["材料编号"] and source["version"] == ref["版本"]
                    and 1 <= int(location[1]) <= len(doc["lines"])
                    and _continuous(ref, doc["lines"][int(location[1])-1])):
                return True
    except (ValueError, AttributeError, KeyError, TypeError, IndexError):
        return False
    return False


def _matches(ref, events, session):
    """只认成员原话、原件工具或 01 收到的本轮原件。模型回复、提示和旧上下文均不可作证。"""
    code = ref["材料编号"]
    for event in events:
        if event.get("type") == "user.message":
            text = _event_text(event)
            if not text:
                continue
            if code.startswith("对话-"):
                index = "对话-" + sha256(_json([text, session]).encode()).hexdigest()[:20]
                if code != index or ref["版本"] != 1:
                    continue
                for n, line in enumerate(text.splitlines(), 1):
                    if ref["位置"] == f"成员原话 · 第 {n} 行" and _continuous(ref, line):
                        return event["id"]
            elif ref.get("来源类型") == "人类" and ref.get("消息号") == event.get("id") and _continuous(ref, text):
                return event["id"]
        if not code.startswith("对话-") and _source_result(ref, event, events):
            return event["id"]
        if (code.startswith("对话-") or event.get("type") != "agent.tool_use"
                or event.get("name") != "memory.01"):
            continue
        context = event.get("input", {}).get("context", {})
        messages = context.get("本轮消息", []) if isinstance(context, dict) else context
        if not isinstance(messages, list):
            continue
        for m in messages:
            if (isinstance(m, dict) and m.get("来源类型") == "原件"
                    and m.get("位置") == ref["位置"] and m.get("材料编号", code) == code
                    and m.get("版本", ref["版本"]) == ref["版本"]
                    and ("消息号" not in ref or m.get("消息号") == ref["消息号"])
                    and _continuous(ref, m.get("原话"))):
                return event["id"]
    return None


def _read_sample(events, model):
    try:
        message, load, result, call, output = events
        docs = json.loads(_event_text(result), object_pairs_hook=_unique)
        if ([d["source"]["code"] for d in docs] != ["P1", "A", "A-CL"]
                or message["type"] != "user.message" or message["source"]["code"] != "A-01"
                or [load, result] != _pair("documents", "originals.current",
                                           {"sources":[d["source"] for d in docs]}, docs)):
            raise ValueError
        raw = compute("A", *(d["lines"] for d in docs))
        if [call, output] != _pair("calculation", "evidence.compute", {"batch":"A","documents":"documents-out"}, raw):
            raise ValueError
        draft = dict(source=message["source"], lines=_event_text(message).splitlines())
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
        raise ValueError("无法复现本份会话的工具调用与结果。") from exc
    return review_calculation(*docs, draft, model=model)


def analyze_transcript(transcript, *, model=None):
    """一次只处理一份输入，不打开其他会话或原件。模型只接收核到出处的本份材料。"""
    data = deepcopy(transcript)
    events = _events(data)
    info = data["dream_input"]
    if info.get("kind") == "sample":
        return _read_sample(events, model)
    if info.get("kind") != "records" or type(info.get("original")) is not bool:
        raise ValueError("未知的会话输入。")
    rows = [_record(r) for r in info["records"]]
    if not 1 <= len(rows) <= 20 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("请在一份会话内核对互不重复的当前判断。")
    session = data["session"]["id"]
    matched, unknown, trace = [], [], {}
    for row in rows:
        if info["original"]:
            found = [_matches(ref, events, session) for ref in _refs(row)]
        else:
            found = [next((e["id"] for e in events if e.get("type") == "agent.message"
                           and _event_text(e) == _json(ref)), None) for ref in _refs(row)]
        if all(found):
            matched.append(row)
            trace[row["id"]] = list(dict.fromkeys(found))
        else:
            unknown.append(dict(target=row["id"], version=row["version"], label="判断", status="unknown",
                                observed=None, expected=None, refs=[], reason="会话中无法逐段核实原话及来源，暂停判断。"))
    report = review_memories(matched, limit=len(rows), model=model)
    report["checks"].extend(unknown)
    report["selected"].extend(c["target"] for c in unknown)
    report["evidence_events"] = trace
    return report
