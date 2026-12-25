"""04 只读核对。宿主提供同一问题下获准的 02 交接包、受信任的版本与事实核查。

模型只提差异建议。既不改写 02 原子，也不据模型意见更新、淘汰或发布。
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from .recall_filter import select, settings, terms as _terms
from .version_dependencies import _available, _located, _text, _version, review_versions
from .experience_relations import RULES, review_for_reuse


def _atoms(batches, issues, notes):
    atoms = []
    for index, batch in enumerate(batches, 1):
        label = f"材料 {index}"
        if (not _available(batch) or batch.get("允许直接写入") is not False or batch.get("整份挂起") != []
                or not isinstance(batch.get("挂起", []), list)
                or not all(isinstance(c, dict) and type(c.get("序号")) is int for c in batch.get("挂起", []))
                or not isinstance(batch.get("候选"), list)):
            issues.append(f"{label} 未通过整份交接检查。")
            continue
        for key in ("挂起", "待澄清", "需补证"):
            if batch.get(key):
                issues.append(f"{label} 有{key}项，请回查分析员原记录。")
        held = {c.get("序号") for c in batch.get("挂起", [])}
        counts = Counter(c["序号"] for c in batch["候选"]
                         if isinstance(c, dict) and type(c.get("序号")) is int)
        for item in batch["候选"]:
            number = item.get("序号") if isinstance(item, dict) else None
            if (type(number) is not int or number < 1 or counts[number] != 1 or number in held
                    or item.get("处理") != "待复核" or item.get("疑点")
                    or not _located(item, batch.get("来源"))):
                issues.append(f"{label} 有候选状态或出处不完整，未送核对。")
                continue
            row = deepcopy({k: item[k] for k in ("完整陈述", "原话依据")})
            row["来源"] = deepcopy(batch["来源"])
            body = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            row.update(编号=f"A{len(atoms)+1}", 版本="候选:" + sha256(body.encode()).hexdigest(),
                       批次序号=index, 序号=number, 处理="待复核")
            if "AI推断" in item:
                notes[row["编号"]] = item["AI推断"]
            atoms.append(row)
    return atoms


def _visible(existing, current_sources=None):
    """先筛权限及当前版本，再参与检索。只投影宿主获准交接的字段。"""
    return review_versions(existing, current_sources)


def _find(question, atom, pool, recall, policy=None):
    """主控的只读查阅也通过与 04 相同的范围、筛选和降级检查。"""
    matched, scope, notice = select(question, atom, pool, recall, settings(policy))
    if scope["截断数"]:
        notice += f'还有 {scope["截断数"]} 条相近记录未比较，必要时补查。'
    return list(matched), notice


def _attach_notes(atoms, notes):
    """推断只给 07 展开，保持 04 事实版本、原件依据和模型输入独立。"""
    for atom in atoms:
        note = notes.get(atom["编号"])
        if (isinstance(note, dict) and note.get("可作证据") is False
                and note.get("处理") == "待复核" and _text(note.get("说明"))
                and note.get("依据序号") == list(range(1, len(atom["原话依据"])+1))):
            atom["AI推断"] = deepcopy({k: note[k] for k in ("说明", "依据序号", "可作证据", "处理")})


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("重复字段")
    return obj


def _suggest(system, question, old, new, model):
    if model is None:
        return None
    data = {"问题": question, "旧记录": {k:v for k,v in old.items() if k != "需联读"}, "新记录": new}
    raw = model(system, deepcopy(data))
    if isinstance(raw, str):
        try:
            raw = json.loads(raw, object_pairs_hook=_unique)
        except ValueError:
            return {}
    if (not isinstance(raw, dict) or type(raw.get("判定")) is not int
            or not 0 <= raw["判定"] <= len(RULES) or not _text(raw.get("理由"))):
        return {}
    if set(raw) == {"判定", "理由"} and raw["判定"] in (0, 1, 2, 3, 4, 5, 6, 8):
        # 完整保留原答供查看。缺的布尔值不能补成 False，也不能参与认定。
        return deepcopy(raw)
    if set(raw) != {"判定", "理由", "旧错已证实"} or type(raw["旧错已证实"]) is not bool:
        return {}
    return deepcopy(raw)


def _record(row):
    # 旧八类规则将版本作为唯一标识。不同记录即使同为第 1 版也要能互比。
    return {"版本": (row["编号"], row["版本"]), "来源": row["来源"],
            "原话": row["完整陈述"]}


def _judge(old, new, facts, proposal):
    left, right = _record(old), _record(new)
    data = deepcopy(facts)
    if "指向旧版" in data:
        data["指向旧版"] = (old["编号"], data["指向旧版"])
    # 同一输入的另一种算法只检验方法，不增加独立观测。
    if data.get("依据关系") == "已核实独立" and (
            data.get("原数据") == "同批" or data.get("仅转述") or not _text(data.get("独立性依据"))):
        data["依据关系"] = "未知"
    reviewed = review_for_reuse(left, right, data, proposal=proposal)
    pending = reviewed["待核"]
    row = {"旧编号": old["编号"], "旧版本": old["版本"],
           "新编号": new["编号"], "新版本": new["版本"],
           "关系": reviewed["关系"], "待核": pending, "仅建议": True,
           "独立依据增量": 0 if pending else reviewed["独立依据增量"],
           "建议": reviewed["复用建议"] if pending else reviewed["建议"],
           "理由": reviewed["理由"], "旧错已证实": reviewed["旧错已证实"],
           "模型建议": proposal, "模型与核对一致": reviewed["模型与核对一致"]}
    for field in ("问题", "条件", "结论", "依据关系", "原数据"):
        row[field] = data.get(field, "未知")
    for field in ("独立性依据", "复核依据", "新增内容"):
        if _text(data.get(field)):
            row[field] = data[field]
    return row


def compare_memories(question, batches, *, existing=(), model=None, verify=None, recall=None,
                     policy=None, current_sources=None):
    """按同一获准问题核对。输入不变，返回原子、对照、待核与实际召回的旧项。

    existing 的每条旧记录须有 编号、版本、当前版本、可读=True、完整陈述、
    来源及带定位的原话依据。宿主在调用前核对读者、用途、版本和原件授权。
    current_sources 是宿主独立授权的当前 from_document 原件集合。启用后，文档
    旧项须有审核时的 pin_record 绑定。绑定过的条目缺当前原件时始终暂停查阅。
    不从旧记录、对话或候选推定当前授权。
    recall(query, visible) 可注入语义召回，返回旧编号列表，默认走本机混合检索。
    policy 可覆盖关键词/向量各自的 window、普通旧项 limit、同批 batch_limit、
    最低语义分 min_score 与补查窗口 expand。明显指向和已知依赖不占普通名额。
    verify(old, new) 返回已核实的 experience_relations 认定字典，未核时返回 {}。
    同批材料中说明先于被说明的结论时，可返回 方向="反向"，其余字段按调换后的双方填写。
    model(system, payload) 每对至多调用一次，独立无工具上下文。无自动重试。
    """
    if not _text(question):
        raise ValueError("需要本次问题")
    issues, pairs, searches, selected = [], [], [], {}
    cfg = settings(policy)
    notes = {}
    atoms = _atoms(batches, issues, notes)
    pool = _visible(existing, current_sources=current_sources) if atoms else {}
    system = Path(__file__).with_suffix(".md").read_text(encoding="utf-8") if model else ""
    previous = {}
    for new in atoms:
        old_hits, scope, notice = select(question, new, pool, recall, cfg)
        same_batch, local, degraded = select(question, new, previous, None, cfg, batch=True)
        for warning in (notice, degraded):
            if warning and warning not in issues:
                issues.append(warning)
        if scope["截断数"] or local["截断数"]:
            issues.append(f'{new["编号"]} 尚有旧项 {scope["截断数"]} 条、同批 {local["截断数"]} 条'
                          '相近判断未核对，不能推断无其他依据或反例。')
        searches.append({"新编号": new["编号"], "旧编号": list(old_hits), "同批编号": list(same_batch),
                         "旧库范围": scope, "同批范围": local,
                         "说明": notice or ("" if old_hits else "本次获准范围未找到相关旧记录。")})
        selected.update((k, pool[k]) for k in old_hits)
        # 先按来源顺序交接同批记录，方便 06 复核推断方向。
        candidates = [(pool[k], why) for k, why in old_hits.items() if pool[k].get("处理") != "挂起"]
        candidates.extend((previous[k], same_batch[k]) for k in previous if k in same_batch)
        previous[new["编号"]] = new
        for old, clues in candidates:
            facts = verify(deepcopy(old), deepcopy(new)) if verify else {}
            if not isinstance(facts, dict):
                facts = {}
            # 同批材料的出现顺序不决定谁限制谁。只有宿主可以指明方向。
            left, right = old, new
            if facts.get("方向") == "反向" and old["编号"] not in pool:
                left, right = new, old
            elif facts.get("方向", "正向") != "正向":
                facts = {}
            suggestion = _suggest(system, question, left, right, model)
            incomplete = bool(suggestion) and "旧错已证实" not in suggestion
            if incomplete:
                # 保留宿主原始核查结果不动。此对在格式复核前不向下游交接任何关系。
                row = _judge(left, right, {}, None)
                row["模型建议"] = suggestion
                row["建议"] = "模型漏填“旧错已证实”，仅展示原始判定和理由，补齐并复核前暂停采用。"
            else:
                row = _judge(left, right, facts, suggestion)
            row["匹配线索"] = clues
            pairs.append(row)
            if row["待核"]:
                if incomplete:
                    why = row["建议"]
                elif not facts:
                    # 缺少独立核实与已核事实矛盾需要不同的处理，保留 06 查看原文的机会。
                    why = ("模型建议字段无效，请核对返回格式。" if suggestion == {} else
                           "未另行核实，保留双方原件供整理员检查。")
                    row["建议"] = why
                    if suggestion and suggestion["判定"] != 0:
                        row["模型与核对一致"] = None
                else:
                    why = row["建议"] if row["模型与核对一致"] is False else row["理由"]
                issues.append(f"{old['编号']} 与 {new['编号']} 待核。{why}")
    _attach_notes(atoms, notes)
    omitted = sum(r[k]["截断数"] for r in searches for k in ("旧库范围", "同批范围"))
    summary = {"截断数": omitted, "送核对数": len(pairs), "同批原组合数": len(atoms)*(len(atoms)-1)//2,
               "同批送核对数": sum(len(r["同批编号"]) for r in searches), "策略": cfg,
               "需补查": any(r[k]["需补查"] for r in searches for k in ("旧库范围", "同批范围"))}
    return {"问题": question, "原子": atoms, "对照": pairs, "检索": searches, "筛选汇总": summary,
            "旧记录": list(selected.values()), "待核": issues, "允许直接写入": False}
