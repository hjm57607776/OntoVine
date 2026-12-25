"""07 同一问题下的待复核草稿。只读 06 的同一权限快照，不写正式库。

条件和结论保留在完整陈述里。附在结论旁的限制、解释、支持和转述
各有自己的版本与原话。排序模型不能重写、删掉或迁移这些原子。
"""
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path

from .composite_review import _warnings
from .organizer_compare import _unique
from .organizer_links import _candidates, _located, _proposal, _same_versions, _signature, _text, propose_links


_FIELDS = ("编号", "版本", "完整陈述", "原话依据", "来源")
_ROLES = ("限制", "解释", "支持", "转述")


def _arrange(model, question, rows):
    data = {"问题": question, "结论": list(rows.values())}
    prompt = Path(__file__).with_suffix(".md").read_text(encoding="utf-8")
    raw = model(prompt, deepcopy(data))
    if isinstance(raw, str):
        try:
            raw = json.loads(raw, object_pairs_hook=_unique)
        except ValueError:
            return None
    if (not isinstance(raw, dict) or set(raw) != {"结论顺序", "暂缓"}
            or not all(isinstance(v, list) and all(_text(k) for k in v) for v in raw.values())):
        return None
    order, hold = raw["结论顺序"], raw["暂缓"]
    if Counter(order + hold) != Counter(rows.keys()):
        return None
    return order, hold


def _entry(record):
    item = {k: deepcopy(record[k]) for k in _FIELDS}
    item["处理"] = "待复核"
    return item


def _suggestions(report, records, stop):
    """只读本次 06 留下的建议。作用、方向、版本、双端引用须完整可查。"""
    candidates = _candidates(report, records, {r["编号"] for r in report["原子"]})
    proposed = defaultdict(list)
    for key in ("关联提案", "待核原话"):
        for item in report.get(key, []):
            if not isinstance(item, dict):
                raise ValueError("关联提案无法读取，请重新核对。")
            proposed[item.get("依据编号"), item.get("目标编号")].append((key, item))
    for e, t, digest in report["草稿关系核验"]:
        items = proposed.pop((e, t), [])
        if e not in records or t not in records:
            raise ValueError("草稿关系缺少对应原子。")
        if len(items) == 1 and frozenset((e, t)) in candidates:
            key, item = items[0]
            role, reason = item.get("关系"), item.get("理由")
            allowed = ("限制", "解释") if key == "关联提案" else ("待核",)
            if (role in allowed and _text(reason) and digest == _signature(item)
                    and item == _proposal(records, e, t, role, reason)):
                yield e, t, "待核原话" if role == "待核" else role
                continue
        for name in (e, t):
            stop(name, "关联提案有缺失或变动，核清原话后再用。")
    if proposed:
        raise ValueError("出现未经核对的额外提案。")


def _build(report, pending, target_versions, include_suggestions):
    # 重新核对当前快照、关联方向与版本。只能收紧 06 的结果，不能恢复模型漏掉的限制。
    check = propose_links(report)
    prior = {r["编号"]: r for r in report.get("旧记录", [])}
    records = {**prior, **{r["编号"]: r for r in report["原子"]}}
    allowed = {r["编号"] for r in report["原子"]}
    if not isinstance(target_versions, dict) or any(
            key not in prior or type(version) is not type(prior[key]["版本"])
            or version != prior[key]["版本"] for key, version in target_versions.items()):
        raise ValueError("请重新核实本次目标旧记录的编号、权限和版本。")
    # 不能因为检索偶然命中另一个问题就扣下本题材料。只有宿主明确指定的
    # 旧目标和本轮原子能标出需要另题整理的判断，不由模型自行指定目标。
    anchors = allowed | set(target_versions)
    held = set(report["关联待核"]) | set(check["关联待核"])
    attached = set()
    groups = defaultdict(list)

    def stop(key, reason):
        if key not in held:
            pending.append(f"{key} 暂缓。{reason}")
            held.add(key)

    for name, rec in records.items():
        if not _located(rec):
            stop(name, "出处或定位不完整。")
            continue
        quotes = rec["原话依据"]
        issues = _warnings(rec["完整陈述"], [r["摘句"] for r in quotes], [{"出处": quotes}])
        if issues:
            stop(name, "".join(issues))

    def attach(e, t, role):
        attached.add(e)
        allowed.add(t)
        groups[t].append((e, role))

    for pair in report["对照"]:
        e, t = pair["新编号"], pair["旧编号"]
        kind = pair["关系"]
        if e not in records or t not in records:
            raise ValueError("对照中的编号未在同一快照内取得。")
        if not _same_versions(pair, records[e], records[t]):
            raise ValueError("对照后版本发生变化，请重新核对。")
        if kind == "全新问题" or pair.get("问题") == "不同":
            if t in anchors:
                stop(e, "另一个问题需单独整理。")
        elif kind == "重复转述":
            if (pair["待核"] is False and pair["依据关系"] == "已核实同源"
                    and pair["条件"] == "可比" and pair["结论"] == "相同"):
                attach(e, t, "转述")
            else:
                stop(e, "转述依据尚未核实。")
        elif kind == "不同条件" and pair["待核"] is False:
            allowed.add(t)
        elif kind in ("补充知识", "补充限制", "独立验证"):
            # 即使 06 拒绝了关联，补充材料也不能越过自己的目标独立当作答案。
            attached.add(e)
        # 同源性未知等未决对照不连接也不推断支持。单项观察仍可分别供复核。

    proposed = defaultdict(list)
    for link in report["知识关联"]:
        proposed[link["依据编号"], link["目标编号"]].append(link)
    for link in check["知识关联"]:
        e, t, role = link["依据编号"], link["目标编号"], link["关系"]
        if role == "反驳":
            continue  # 冲突或更正双方已在关联待核中，不能替团队改判。
        items = proposed.pop((e, t), [])
        if len(items) != 1 or any(items[0].get(k) != v for k, v in link.items() if k != "理由"):
            stop(t, "缺少已核关联，或版本、作用与原话不一致。")
            continue
        attach(e, t, role)
    for e, t in proposed:
        if e not in held or t not in held:
            stop(t, "出现额外关联，不能据此改写草稿。")

    suggested = set()
    if report.get("发现关联") is True:
        for e, t, role in _suggestions(report, records, stop):
            if include_suggestions:
                suggested.add((e, t))
                attach(e, t, role)
            elif role in ("限制", "待核原话"):
                stop(t, "草稿未展示待核限制，不单独采用该判断。")
                stop(e, "暂缓单独采用待核注释。")

    rows = {}
    for name, rec in records.items():
        if name not in allowed or name in attached or name in held:
            continue
        row = _entry(rec)
        row.update({r: [] for r in _ROLES})
        for e, role in groups[name]:
            # A qualifier of a qualifier is safe to show only when every nested
            # condition has its own signed, direct link to the same conclusion.
            # Never infer a link, propagate a chain or turn a proposal into support.
            nested = groups.get(e, ())
            covered = (role == "限制" and (e, name) in suggested and all(
                side == "限制" and leaf not in held and not groups.get(leaf)
                and (leaf, e) in suggested and (leaf, name) in suggested
                and (leaf, "限制") in groups[name]
                for leaf, side in nested))
            if e in held or (nested and not covered):
                # 不把另有条件的证据平铺为无条件支持，也不把限制沿链传递到其他结论。
                stop(name, "所附证据待核或带有下一层关联，需核清范围。")
                break
            child = _entry(records[e])
            child["独立依据增量"] = int(role == "支持")
            if (e, name) in suggested:
                child["处理"] = "原话待核" if role == "待核原话" else "模型建议，待核实"
                child["可作证据"] = False
                child["展示"] = "按需展开" if role == "解释" else "随主句展示"
                if role != "解释":
                    row["可单独使用"] = False
            row.setdefault(role, []).append(child)
        if name not in held:
            rows[name] = row
    shown = set(rows) | {e for name in rows for e, role in groups[name]}
    for key in sorted(attached - shown):
        stop(key, "关联目标未形成可复核的结论，保留原记录。")
    return rows, held


def _display_notes(rows, atoms):
    """排序结束才附上分析员的推断。它不能进入关系判断或成为原话。"""
    notes = {a["编号"]: a.get("AI推断") for a in atoms}
    for root in rows:
        children = [item for key in (*_ROLES, "待核原话") for item in root.get(key, [])]
        for row in [root, *children]:
            note = notes.get(row["编号"])
            if not isinstance(note, dict) or note.get("可作证据") is not False:
                continue
            indices = list(range(1, len(row["原话依据"]) + 1))
            if (_text(note.get("说明")) and note.get("处理") == "待复核"
                    and note.get("依据序号") == indices):
                row["AI推断"] = {"说明": note["说明"], "依据序号": indices,
                              "可作证据": False, "处理": "待复核"}


def compose_memory(link_report, *, model=None, target_versions=None, include_suggestions=None):
    """输入为 propose_links 输出，保留原报告。无模型时按来源顺序组织原句。

    model(system, payload) 仅可排序或提出暂缓，返回字典或 JSON 字符串。
    target_versions 由宿主按 {旧记录编号: 目标版本} 指定。未指定时，
    所有旧检索命中仅供核对，与它们不同题不能直接证明某条新原子跑题。
    未决本体提案与普通核对疑点沿用上游待核清单，不作为新依据。
    include_suggestions 默认沿用 06 的发现模式，仅在待复核草稿中展示建议。
    显式关闭时，未核限制和它所限定的主句均暂缓使用。
    """
    if not all(isinstance(link_report.get(k), list) for k in
               ("原子", "对照", "知识关联", "关联待核", "待核")):
        raise ValueError("需要完整的 06 关联报告。")
    out = deepcopy(link_report)
    pending = out["待核"]
    rows, held = _build(out, pending, {} if target_versions is None else target_versions,
                        include_suggestions is None or include_suggestions is True)
    order = list(rows)
    if model is not None and rows:
        plan = _arrange(model, out["问题"], rows)
        if plan is None:
            pending.append("复合草稿的返回格式或结论编号不符，暂停该次整理。")
            held.update(order)
            order = []
        else:
            order, extra = plan
            held.update(extra)
            pending.extend(f"{key} 整理员建议暂缓，需复核原话及适用条件。" for key in extra)
    status = "待复核" if order else ("暂缓" if held or pending else "无可整理内容")
    out["复合草稿"] = {"问题": out["问题"], "结论": [rows[k] for k in order],
                    "暂缓": sorted(held), "状态": status, "允许直接写入": False}
    _display_notes(out["复合草稿"]["结论"], out["原子"])
    return out
