"""按人工给定的定义要素和字段逐项对照，只返回建议，不写库。"""

PARTS = ("定义", "属性", "关系", "约束")


def _features(concept):
    """关系的值是目标类型。属性的值是类型。定义、约束采用约定的枚举值。"""
    items = {}
    for part in PARTS:
        fields = concept.get(part)
        if not isinstance(fields, dict) or (part == "定义" and not fields):
            raise ValueError(f"请补全{part}")
        for field, value in fields.items():
            if not all(isinstance(x, str) and x.strip() for x in (field, value)):
                raise ValueError(f"{part}中的{field}尚未明确")
            items[f"{part}·{field}"] = value
    return items


def _expand(classes):
    """单继承。沿链补齐字段并保留各字段最早的声明位置。"""
    index, expanded = {}, {}
    for c in classes:
        key = c["编号"]
        if not key or key in index:
            raise ValueError("已有类编号为空或重复")
        index[key] = c

    def visit(key, path):
        if key in path or key not in index:
            raise ValueError(f"上位链循环或找不到类 {key}")
        if key in expanded:
            return expanded[key]
        c = index[key]
        parent = c.get("上位")
        data, origins = {}, {}
        if parent:
            base, sources = visit(parent, path + [key])
            data.update(base)
            origins.update(sources)
        for field, value in _features(c).items():
            if field in data and data[field] != value:
                raise ValueError(f"{key} 的{field}与上位类冲突")
            data[field] = value
            origins.setdefault(field, key)
        expanded[key] = data, origins
        return data, origins

    for key in index:
        visit(key, [])
    return index, expanded


def compare(candidate, classes, *, stable=False, shared=None):
    """stable 表示有明确依据把定义差别视为稳定区别。shared 由人标明通用属性的归属。"""
    result = {"最接近类": None, "已覆盖": {}, "缺口": {}, "排除": {},
              "建议": "待核", "逢缺就新建": "待核", "理由": "", "待核原因": "",
              "建议上位": None, "仅供讨论": True}

    def hold(reason):
        result["待核原因"] = reason
        return result

    try:
        need = _features(candidate)
        index, expanded = _expand(classes)
    except (KeyError, ValueError) as exc:
        return hold(str(exc))

    matches, conflicts = [], []
    for key, (fields, origins) in expanded.items():
        # 属性和关系可以多声明。定义或强制约束更窄时不能当作通用父类。
        bad = [field for field, value in fields.items()
               if (field in need and value != need[field]) or
               (field.startswith(("定义·", "约束·")) and field not in need)]
        if bad:
            result["排除"][key] = {f: fields[f] for f in bad}
            if index[key]["名称"] == candidate["名称"]:
                conflicts.append(key)
            continue
        covered = {f: origins[f] for f in need if f in fields}
        matches.append(((sum(f.startswith("定义·") for f in covered), len(covered)), key, covered))

    result["缺口"] = need.copy()
    if matches:
        rank = max(m[0] for m in matches)
        best = [m for m in matches if m[0] == rank]
        if len(best) > 1:
            return hold("多个已有类同样接近，请对照定义核实 " + "、".join(m[1] for m in best))
        _, closest, covered = best[0]
        result.update(最接近类=closest, 已覆盖=covered,
                      缺口={f: v for f, v in need.items() if f not in covered})
    if conflicts:
        return hold("同名但含义或要求不同，请区分 " + "、".join(conflicts))

    gap = result["缺口"]
    if not gap:
        result.update(建议="复用", 逢缺就新建="复用", 理由="定义相符，连同继承项已能表达全部要求。")
    elif not matches:
        if not stable:
            return hold("尚未确认这是稳定的一类知识。")
        result.update(建议="提议大类", 逢缺就新建="提议大类", 理由="没有可继承的已有定义，先讨论能涵盖该知识的上位概念。")
    else:
        result["逢缺就新建"] = "提议子类"
        owner = shared or {}
        if all(f.startswith("属性·") and f in owner for f in gap):
            # 仅允许把属性建议给该类或它的实际祖先。
            lineage = set()
            key = closest
            while key:
                lineage.add(key)
                key = index[key].get("上位")
            targets = {owner[f] for f in gap}
            if len(targets) != 1 or not targets <= lineage:
                return hold("通用属性的归属未对齐上位链。")
            result.update(建议="补通用属性", 建议上位=next(iter(targets)),
                          理由="只缺共同属性，先讨论由上位类统一补充，避免为此重复建类。")
        elif stable and any(f.startswith("定义·") for f in gap):
            result.update(建议="提议子类", 建议上位=closest,
                          理由="满足已有定义和约束，另有已确认的稳定定义差别。")
        else:
            return hold("字段不足或差别尚未确认，不能仅凭缺项判断需要新类。")
    return result
