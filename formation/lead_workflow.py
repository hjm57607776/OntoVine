"""08 主控只分批和选择整理，角色、依赖、预算和只读边界由程序固定。

调用方提供中性问题、已授权并脱敏的来源和当前旧记录快照。每个 model(system,
payload) 使用独立无历史上下文，分析回调需支持并发；网络时限和费用由宿主控制。
输出供本轮获准人员复核，不能向不同权限的用户转发整份报告。
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from threading import Lock

from .analyzer import analyze, from_document, analysis_budget
from .atom_structure import build_atom_candidates
from .model_context import RequestViews
from .input_snapshot import InputSnapshot
from .organizer_compare import compare_memories, _visible, _find
from .organizer_links import propose_links
from .organizer_ontology import propose_ontology


def _ontology_view(callback, concise):
    """保留字段契约及所有原子，仅切换任务说明。"""
    if callback is None or not concise:
        return callback
    prompt = Path(__file__).with_name("ontology_compact.md").read_text(encoding="utf8")
    return lambda _system, payload: callback(prompt, payload)


class _Exhausted(Exception):
    pass


class _Budget:
    def __init__(self, limit):
        self.limit = limit
        self.used = 0
        self.lock = Lock()

    def wrap(self, callback):
        if callback is None:
            return None

        def guarded(system, payload):
            with self.lock:
                if self.used >= self.limit:
                    raise _Exhausted()
                self.used += 1
            return callback(system, payload)
        return guarded


def _strict(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("计划含重复字段")
    return dict(pairs)


def _plan(question, ids, organize, parallel, planner, meter):
    if not ids or planner is None:
        return {"批次": [ids[i:i + parallel] for i in range(0, len(ids), parallel)],
                "整理": bool(ids) and organize}
    system = Path(__file__).with_suffix(".md").read_text(encoding="utf8")
    raw = meter.wrap(planner)(system, {"问题": question, "材料编号": list(ids),
        "允许整理": organize, "最大并行数": parallel, "剩余调用次数": meter.limit - 1})
    plan = json.loads(raw, object_pairs_hook=_strict) if isinstance(raw, str) else deepcopy(raw)
    if (not isinstance(plan, dict) or set(plan) != {"批次", "整理"}
            or type(plan["整理"]) is not bool or (plan["整理"] and not organize)
            or not isinstance(plan["批次"], list)
            or not all(isinstance(group, list) and 0 < len(group) <= parallel
                       for group in plan["批次"])):
        raise ValueError("无效计划")
    ordered = [key for group in plan["批次"] for key in group]
    if len(ordered) != len(ids) or set(ordered) != set(ids):
        raise ValueError("计划必须覆盖每份授权材料且仅一次")
    return plan


def _expanded(original, extra):
    """只允许追加同版获准原件，不能替换原话、改编号或借补查混入对话。"""
    if (extra is None or extra.provenance != original.provenance
            or type(extra.provenance["版本"]) is not type(original.provenance["版本"])):
        return False
    n = len(original.current)
    if len(extra.current) <= n or extra.current[:n] != original.current:
        return False
    source = original.provenance
    passages = {r["位置"]: r["原话"] for r in extra.current}
    known = {r["原话"] for r in original.current}
    return (extra == from_document(source["材料编号"], source["版本"], passages)
            and any(row["原话"] not in known for row in extra.current[n:]))


def _progress(before, after, added):
    """新增片段须有实际引文，旧判断和依据不能消失。相邻编号随材料扩展重新计算。"""
    if (after["整份挂起"] or after["挂起"] or after["需补证"]
            or len(after["待澄清"]) >= len(before["待澄清"])):
        return False

    def judgments(batch):
        return {(row["完整陈述"], tuple((ref["位置"], ref["起"], ref["止"], ref["摘句"])
                                      for ref in row["原话依据"])) for row in batch["候选"]}

    return (judgments(before) <= judgments(after)
            and any(ref["消息号"] in added for row in after["候选"] for ref in row["原话依据"]))


def run_workflow(question, sources, *, analyzer_model=None, planner=None, existing=(),
                 verify=None, ontology_model=None, compare_model=None, links_model=None,
                 composite_model=None, recall=None, classes=(), relations=(), annotations=None,
                 organize=True, budget=64, max_workers=3, recall_policy=None,
                 discover_links=None, target_versions=None, supplement=None,
                 compact_context=False, document_policy=None, current_sources=None,
                 concise_ontology=False, direct_groups=False, ontology_pairs=True, approved_index=None):
    """sources 按原件顺序映射不含正文的编号到 from_document 等构造的输入。

    无规划模型时按给定顺序分批。预算按模型请求计次，包含规划、失败请求和
    整理阶段，为每个要读的原文窗口预留提取和质检两次。document_policy 见 analyze。
    current_sources 是宿主独立授权的当前原件列表或映射。只用于核对旧记录的原件版本，
    不会交给分析模型或当作新材料。空列表表示没有可供核查的当前原件。
    recall_policy 同时控制只读查阅与 04 筛选。提供 links_model 默认启用关联发现，
    可用 discover_links=False 仅检查已核关系。target_versions 由宿主指定 07 目标。
    可选的 supplement(材料编号, 来源标识) 只从宿主已授权的同版原件补充片段，
    返回扩展后的 from_document 或 None。全程最多补一份一次，计入分析预算。
    材料缺失时保留各份已完成结果，暂缓跨材料综合。
    compact_context=True 只在 04/06/07 模型请求中省略内部摘要等重复定位字段。
    宿主使用原始完整记录，已有依赖完整输入的回调可沿用默认模式。
    concise_ontology=True 使用更短的 05 指令，类型和原子证据不变。
    approved_index 仅由宿主从当前授权的已核图生成。ontology_pairs=False 用于旧请求回放及消融。
    """
    if (type(ontology_pairs) is not bool or type(concise_ontology) is not bool or not isinstance(question, str) or not question.strip() or type(organize) is not bool
            or type(budget) is not int or budget < 0 or type(max_workers) is not int
            or max_workers < 1 or not isinstance(sources, dict)
            or (discover_links is not None and type(discover_links) is not bool)
            or (supplement is not None and not callable(supplement))
            or not all(isinstance(k, str) and k.strip() for k in sources)):
        raise ValueError("请核对问题、授权来源编号、预算或并行上限")
    # 取样先于规划回调。后续检索与 04 共用同一批输入，回调不能悄悄扩大范围。
    snapshot = None
    if discover_links is None:
        discover_links = links_model is not None
    meter = _Budget(budget)
    views = RequestViews(compact_context)
    results, trace, pending = {}, [], []
    out = {"问题": question, "计划": None, "轨迹": trace, "分析批次": [],
           "查阅": [], "整理报告": None, "复合草稿": None, "待核": pending,
           "补查": None, "允许直接写入": False}
    query_warning = ""

    def note(stage, status, **details):
        trace.append({"步骤": stage, "状态": status, **details})

    def finish(reason):
        if snapshot is not None and snapshot.changed():
            return stale()
        out["分析批次"] = [results[k] for k in sources if k in results]
        report = out["整理报告"] or {}
        audit = report.get("本体核验", {})
        scope = report.get("筛选汇总", {})
        draft = out["复合草稿"] or {}
        rows = draft.get("结论", [])
        blocked = [r["编号"] for r in rows if r.get("可单独使用") is False]
        gaps = {k: {kind: len(b[kind]) for kind in ("挂起", "待澄清", "需补证") if b[kind]}
                for k, b in results.items() if b["挂起"] or b["待澄清"] or b["需补证"]}
        # 04 已逐份收录分析缺口，只读或未走到 04 时才由主控补记一次。
        if report:
            pending.extend(report["待核"])
        else:
            pending.extend(f"{key} 有{kind}项，请回查分析批次。" for key in gaps for kind in gaps[key])
        pending[:] = dict.fromkeys(pending)
        old_gaps = list(dict.fromkeys(r["编号"] for r in out["查阅"] + report.get("旧记录", [])
                                      if r.get("需补查")))
        missing = [k for k in sources if k not in results]
        needs_more = bool(query_warning or gaps or old_gaps or missing or scope.get("需补查")
                          or report.get("本体补查截断"))
        hints = report.get("本体对照", [])
        extras = {frozenset(h["编号"]) for h in hints if h["补查"]}
        out["简报"] = {"应分析": len(sources), "已分析": len(results),
                      "未完成": missing, "分析缺口": gaps, "筛选汇总": deepcopy(scope),
                      "模型调用": meter.used, "模型预算": budget,
                      "本体状态": audit.get("状态", "未执行"),
                      "本体隔离数": len(audit.get("隔离项", [])),
                      "本体对照数": len(hints), "本体补查数": len(extras),
                      "本体补查截断": bool(report.get("本体补查截断")),
                      "补查关联提案数": sum(frozenset((p["依据编号"], p["目标编号"])) in extras
                                     for p in report.get("关联提案", [])),
                      "已核关联数": len(report.get("知识关联", [])),
                      "关联提案数": len(report.get("关联提案", [])),
                      "待核原话数": len(report.get("待核原话", [])),
                      "草稿已交回": bool(draft), "草稿状态": draft.get("状态", "未交回"),
                      "结论数": len(rows), "不可单独使用": blocked,
                      "暂缓": list(draft.get("暂缓", [])), "待核数": len(pending),
                      "需补查": needs_more, "待补查旧记录": old_gaps, "允许直接采用": False,
                      "已整理": bool(rows) and not (pending or blocked or needs_more or draft["暂缓"]),
                      "结束原因": reason}
        if views.enabled:
            out["简报"]["精简请求"] = deepcopy(views.stats)
        return out

    def stopped(stage, error):
        if snapshot is not None and snapshot.changed():
            return stale()
        # 模型、工具和旧记录中的文本不可作为主控命令或进入异常简报。
        if isinstance(error, _Exhausted):
            why = "模型调用预算已用尽"
        elif stage == "规划":
            why = "规划失败或计划未通过范围检查"
        else:
            why = "本步失败，请核对输入与依赖"
        pending.append(stage + "。" + why)
        note(stage, "暂停", 原因=why)
        return finish(why)

    def stale():
        nonlocal query_warning
        # 当原件自身被撤回时，旧简报、原件号及原话也不能随异常带出。
        query_warning = "授权来源或旧记录发生变化，请重新核对。"
        return {"问题": question, "计划": None,
                "轨迹": [{"步骤": "版本核对", "状态": "暂停", "原因": query_warning}],
                "分析批次": [], "查阅": [], "整理报告": None, "复合草稿": None,
                "待核": [query_warning], "补查": None, "允许直接写入": False,
                "简报": {"应分析": len(sources), "已分析": 0, "未完成": [], "分析缺口": {},
                    "筛选汇总": {}, "模型调用": meter.used, "模型预算": budget, "本体状态": "暂停",
                    "本体隔离数": 0, "已核关联数": 0, "关联提案数": 0, "待核原话数": 0,
                    "草稿已交回": False, "草稿状态": "未交回", "结论数": 0, "不可单独使用": [],
                    "暂缓": [], "待核数": 1, "需补查": True, "待补查旧记录": [],
                    "允许直接采用": False, "已整理": False, "结束原因": query_warning}}

    try:
        snapshot = InputSnapshot(sources, existing, current_sources)
        sources, existing, current_sources = snapshot.frozen
        approved_index = deepcopy(approved_index)
    except Exception as error:
        return stopped("只读检索", error)

    invalidated = snapshot.changed
    planner, analyzer_model, supplement = map(snapshot.guard, (planner, analyzer_model, supplement))
    recall, verify, compare_model = map(snapshot.guard, (recall, verify, compare_model))
    ontology_model, links_model, composite_model = map(
        snapshot.guard, (ontology_model, links_model, composite_model))

    try:
        plan = out["计划"] = _plan(question, list(sources), organize, max_workers, planner, meter)
    except Exception as error:
        return stopped("规划", error)
    note("规划", "完成", 批次数=len(plan["批次"]))

    def analyze_one(material):
        analysis = analyze(question, material, model=meter.wrap(analyzer_model),
                           document_policy=document_policy)
        batch = build_atom_candidates(analysis)
        if "分段" in analysis:
            batch["分段"] = [{k: part[k] for k in ("段号", "主段", "联读", "状态")}
                             for part in analysis["分段"]]
        return batch

    try:
        if invalidated():
            return stale()
        pool = _visible(existing, current_sources=current_sources)
    except Exception as error:
        return stopped("只读检索", error)

    # 检索与首批分析可以重叠。并发数包括此查询。查到的旧记录不交给分析员。
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        query = executor.submit(_find, question, {"完整陈述": "", "原话依据": [], "来源": {}},
                                pool, recall, policy=recall_policy)
        for index, group in enumerate(plan["批次"], 1):
            # 提交前先在同一快照上分配额度。长件放不下时仍可处理后面的短件。
            left = budget - meter.used
            planned, invalid = [], set()
            if analyzer_model is not None:
                for key in group:
                    try:
                        needed = analysis_budget(sources[key], document_policy)
                    except (TypeError, ValueError):
                        invalid.add(key)
                        continue
                    if needed <= left:
                        planned.append(key)
                        left -= needed
            running = {key: executor.submit(analyze_one, sources[key]) for key in planned}
            for key in group:
                detail = {"批次": index, "材料编号": key}
                if key in invalid:
                    why = "来源或分段设置不合格"
                elif key not in running:
                    why = "未提供分析模型" if analyzer_model is None else "预算不足以提取并质检"
                else:
                    try:
                        batch = running[key].result()
                    except Exception:
                        why = "分析失败"
                    else:
                        if not batch["整份挂起"]:
                            results[key] = batch
                            if "分段" in batch:
                                detail["分段数"] = len(batch["分段"])
                                detail["分段缺口数"] = sum(g.get("分段缺口") is True for g in batch["需补证"])
                            status = "需补查" if detail.get("分段缺口数") else "完成"
                            note("分析", status, **detail, 候选数=len(batch["候选"]))
                            continue
                        why = "整份挂起，请复核原始材料和返回格式"
                pending.append(key + "。" + why)
                note("分析", "暂停", **detail, 原因=why)
        try:
            hits, query_warning = query.result()
            out["查阅"] = [pool[k] for k in hits]
            if query_warning:
                pending.append(query_warning)
            note("只读检索", "完成", 命中数=len(hits), 需补查=bool(query_warning))
        except Exception as error:
            return stopped("只读检索", error)

    if invalidated():
        return stale()

    # 补查入口不接收模型生成的请求、路径或命令。只向宿主传入原有编号及来源标识。
    # 已停用工具、缺失权限、前一轮分析失败均不能触发再试。
    reserved = sum(m is not None for m in (ontology_model, links_model, composite_model)) if plan["整理"] else 0
    for key in sources:
        first = results.get(key)
        if not first or not first["待澄清"] or "材料编号" not in first["来源"]:
            continue
        check = out["补查"] = {"材料编号": key, "来源": deepcopy(first["来源"])}
        if supplement is None:
            why = "未配置获准补查，保留待澄清项"
        elif len(results) != len(sources) or first["需补证"] or first["挂起"]:
            why = "初次分析未齐或存在挂起项"
        elif meter.limit - meter.used < 2 + reserved:
            why = "补查预算不足，保留初次分析"
        else:
            try:
                material = deepcopy(supplement(key, deepcopy(first["来源"])))
                if not _expanded(sources[key], material):
                    why = "没有获准的同版新增片段"
                elif meter.limit - meter.used < analysis_budget(material, document_policy) + reserved:
                    why = "扩展原件超出补查预算，保留初次分析"
                else:
                    check["初次分析"] = first
                    added = material.current[len(sources[key].current):]
                    check["新增位置"] = [r["位置"] for r in added]
                    second = analyze_one(material)
                    if _progress(first, second, {r["消息号"] for r in added}):
                        results[key] = second
                        why = "补查完成，新增引文仍需复核"
                    else:
                        why = "未补足原话或未保留已有判断，保留初次分析"
            except Exception:
                why = "补查未获准或未完成，保留初次分析"
        check["状态"] = "已补充" if results[key] is not first else "未补充"
        check["原因"] = why
        note("补查", check["状态"], 材料编号=key, 原因=why)
        break

    if invalidated():
        return stale()
    if not sources:
        return finish("只读检索完成" if hits else "本轮无获准新材料或相关旧记录")
    if not plan["整理"]:
        return finish("本轮不整理")
    if len(results) != len(sources):
        return finish("分析未齐，保留已完成材料，暂停跨材料整理")
    batches = [results[k] for k in sources]
    if any(g.get("分段缺口") is True for b in batches for g in b["需补证"]):
        return finish("分段未核齐，保留已完成内容，暂停跨材料整理")
    if not any(b["候选"] for b in batches):
        return finish("没有可交接的候选")
    stage = "04 新旧核对"
    try:
        report = compare_memories(question, batches, existing=existing, model=meter.wrap(views.wrap("04", compare_model)),
                                  verify=verify, recall=recall, policy=recall_policy,
                                  current_sources=current_sources)
        if invalidated():
            return stale()
        out["整理报告"] = report
        note(stage, "完成", 原子数=len(report["原子"]), 筛选汇总=deepcopy(report["筛选汇总"]))
        if not report["原子"]:
            return finish("核对后无可用原子")
        stage = "05 本体建模"
        report = propose_ontology(report, model=meter.wrap(_ontology_view(ontology_model, concise_ontology)),
                                  classes=classes,
                                  relations=relations, annotations=annotations)
        out["整理报告"] = report
        audit = report["本体核验"]
        note(stage, audit["状态"], 提案数=len(report["本体提案"]), 隔离数=len(audit["隔离项"]))
        if invalidated():
            return stale()
        stage = "06 知识关联"
        report = propose_links(report, model=meter.wrap(views.wrap("06", links_model)), discover=discover_links,
                               direct_groups=direct_groups, ontology_pairs=ontology_pairs,
                               pool=pool, approved=approved_index, verify=verify)
        out["整理报告"] = report
        note(stage, "完成", 发现关联=discover_links, 关联数=len(report["知识关联"]),
             本体对照数=len(report.get("本体对照", ())),
             本体补查数=sum(h["补查"] for h in report.get("本体对照", ())),
             关联提案数=len(report["关联提案"]), 待核原话数=len(report["待核原话"]))
        if invalidated():
            return stale()
        stage = "07 复合记忆"
        from .organizer_composite import compose_memory
        report = compose_memory(report, model=meter.wrap(views.wrap("07", composite_model)), target_versions=target_versions)
        out["整理报告"] = report
        out["复合草稿"] = report["复合草稿"]
        draft = report["复合草稿"]
        note(stage, draft["状态"], 结论数=len(draft["结论"]), 暂缓数=len(draft["暂缓"]))
    except Exception as error:
        return stopped(stage, error)
    if invalidated():
        return stale()
    return finish("草稿已交回，未发布")


def run_compact_workflow(question, sources, **options):
    """实测选用的简化输入。保留完整 04 核对标准，只精简 05 说明及重复元数据。"""
    return run_workflow(question, sources, compact_context=True, concise_ontology=True, **options)
