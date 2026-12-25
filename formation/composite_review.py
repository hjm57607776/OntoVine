"""逐句核对复合记忆草稿。结果供复核，不能据此自动发布。"""

import re
from collections import defaultdict


_QUOTE = re.compile(r"(原文|原话|逐字引用)(?:是|为)?\s*[：:]\s*(.*)", re.S)
_NECESSITY = re.compile(r"只有[^。！？]*才|仅当|(?<!不是)(?<!并非)(?<!非)必要条件|必须满足")
_VALUE = re.compile(r"[A-Za-z][A-Za-z_0-9]*\s*[=＝]\s*[-+]?\d+(?:\.\d+)?(?:\s*[a-zA-Z]+(?:/[a-zA-Z]+)?)?")


def _warnings(statement, materials, cited):
    """检查引文和容易扩大适用范围的写法，不能据此证明语义等价。"""
    issues = []
    quote = _QUOTE.search(statement)
    if quote:
        label, excerpt = quote.groups()
        excerpt = excerpt.strip()
        if excerpt.startswith("“") and "”" in excerpt:
            excerpt = excerpt[1:excerpt.index("”")]
        originals = [s["摘句"] for r in cited for s in r.get("出处", []) if s.get("摘句")]
        evidence = {"原文": materials, "原话": originals, "逐字引用": materials + originals}
        if not excerpt or not any(excerpt in text for text in evidence[label]):
            issues.append(f"标作{label}的文字与所引来源无法逐字匹配。请标为转述，或按原件逐字引用。")
    if _NECESSITY.search(statement) and not any(statement in text for text in materials):
        issues.append("把适用范围写成了必要条件。请限定在所引工况内，另核是否有排除其他情形的依据。")
        for match in _VALUE.finditer(statement):
            value = match.group()
            if re.match(r"\s*(?:是|为)[^，。；]{0,8}(?:峰值|最大值)", statement[match.end():]):
                issues.append(f"将峰值 {value} 固定为换算前提。请分开写算例取值与关系成立的条件。")
            else:
                issues.append(f"请核对 {value} 是算例取值还是必要条件。")
    return issues


def review(draft, records):
    """records 为调用者按当前权限和版本提供的快照，可额外以 可见/有效 标记失效项。

    引用必须逐项匹配完整版本号。缺失或歧义时不回传句子及引用，原稿保持原样。
    原件按已核材料摘要归并，无摘要时按原件版本归并。对话转述不增加原件数。
    """
    by_id = defaultdict(list)
    for record in records:
        by_id[record["编号"]].append(record)
    decisions = []
    groups = {}
    for index, row in enumerate(draft["内容"], 1):
        refs = row.get("引用") if isinstance(row, dict) else None
        statement = row.get("陈述") if isinstance(row, dict) else None
        if (not isinstance(statement, str) or not statement.strip()
                or not isinstance(refs, list) or not refs
                or not all(isinstance(ref, str) and re.fullmatch(r"[^@\s]+@\d+", ref)
                           and len(by_id.get(ref, ())) == 1 for ref in refs)):
            decisions.append(dict(index=index, status="暂停", reason="缺少陈述，或引用的原子版本缺失、无效或不唯一。"))
            continue

        refs = list(dict.fromkeys(refs))
        cited = [by_id[ref][0] for ref in refs]
        if any(r.get("可见", True) is not True or r.get("有效", True) is not True for r in cited):
            decisions.append(dict(index=index, status="暂停", reason="当前没有可用的完整引用，需重新核对权限和版本。"))
            continue

        materials = []
        for record in cited:
            for locator, text in record.get("核过的材料", {}).items():
                if not isinstance(text, str) or not text.strip():
                    continue
                materials.append(text)
                source = record.get("材料摘要") or locator.split("/", 1)[0]
                group = groups.setdefault(source, dict(source=source, locations=[], refs=[], sentences=[]))
                for key, value in (("locations", locator), ("refs", record["编号"]), ("sentences", index)):
                    if value not in group[key]:
                        group[key].append(value)

        issues = _warnings(statement, materials, cited)
        if issues:
            reason = "".join(issues)
        elif not materials:
            reason = "缺少核过的原件。仅可核对发言，所述事实仍待查证。"
        else:
            reason = "引用版本可定位。仍须核对原件能否支持整句及其适用范围。"
        decisions.append(dict(index=index, status="需改写" if issues else "待复核",
                              reason=reason, statement=statement, refs=refs))
    return dict(decisions=decisions, source_count=len(groups), sources=list(groups.values()))
