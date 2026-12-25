"""质检的只读辅助。对照项只记录出处，不能据此计算语义覆盖率。"""
import re
from .recall_filter import note_of, terms


_NEGATIVE = re.compile(r"并没有|没有|并未|尚未|未曾|未|不曾|并不|不(?=支持|允许|适用|具备|包含|提供|需要|存在)")
_ORDINAL = re.compile(r"^第[一二三四五六七八九十百零〇两0-9]+[台组项份批种个篇套]")
_NON_SIGNIFICANT = re.compile(
    r"(?:未达(?:到)?|未见|未发现|未观察到|无|没有|不具(?:有)?|不)(?:统计(?:学)?上?的?)?显著"
    r"|差异无统计学?意义")
_EQUALITY = re.compile(r"相等|完全(?:相同|一致)|无差异|没有(?:任何)?差异|毫无差别|等效")
_QUALIFIED = re.compile(r"不代表|并非|不等于|不相等|未必|不足|无法|不能|未能|不意味着|尚无|尚未|不一定|假设|可能|是否")
_INFERENCE = re.compile(r"[。；，,]\s*(?:因此|所以|可见|由此可知|这意味着|这说明)")


def _compact(text):
    return re.sub(r"\s+", "", text).rstrip("。")


def _meaning_warning(item, rows):
    """检查证据强度的明显变化。只有经过定位的引文能触发预警。"""
    claim = _compact(item["完整陈述"])
    quotes = [_compact(ref["摘句"]) for ref in item["原话依据"]]
    for ref, quote in zip(item["原话依据"], quotes):
        text = rows[ref["消息号"]]["原话"]
        before = text[:text.index(ref["摘句"])].rstrip()
        if before.endswith(("没有", "并未", "尚未", "未曾", "未", "不")) and claim == quote:
            return "摘句紧接否定词却未引用否定，需核对原意"
    if claim in quotes:
        return ""
    if (any(_NON_SIGNIFICANT.search(q) for q in quotes)
            and _EQUALITY.search(claim) and not _QUALIFIED.search(claim)):
        return "未达显著不能推出相等或等效，请核对断言强度"
    tail = _INFERENCE.search(claim)
    if tail and claim[:tail.start()] in quotes and not any(claim[tail.end():] in q for q in quotes):
        return "陈述在原话后追加了推论，请分离 AI 推断或补引原作者的判断"
    for quote in quotes:
        for match in _NEGATIVE.finditer(quote):
            left, right = quote[:match.start()], quote[match.end():]
            if right and any(claim == left + word + right for word in ("已经", "已", "")):
                return "摘句的否定被移除或改成肯定，需核对原意"
    return ""


def literal_warnings(item, rows, eligible):
    """提示复查字面上缺少依据的改写，不替模型改文或确定语义。"""
    issue = _meaning_warning(item, rows)
    if issue:
        return [issue]
    refs = item["原话依据"]
    if len(refs) != 1:
        return []
    ref = refs[0]
    quote = ref["摘句"].strip().rstrip("。")
    claim = item["完整陈述"].strip().rstrip("。")
    # 如“第二台已经移走”被写成“乙设备已移走”，对应关系只在另一处。
    ordinal = _ORDINAL.match(quote)
    if ordinal and ordinal[0] not in claim:
        binding = re.compile(ordinal[0] + r"(?:为|是|指的是|指)\s*([^，。！？；、\n]+)")
        for key in eligible:
            for name in binding.findall(rows[key]["原话"]):
                if name.strip() and name.strip() in claim and name.strip() not in quote:
                    return ["用名称替换了序号，缺少二者对应关系的引文"]
    return []


def source_comparison(draft, review, direct):
    """按本轮直接来源列出有效定位，序号各自在 E 或 Q 内计数。

    未引可能因为无关，已引也可能只覆盖了部分内容。挂起项不算待复核项。
    """
    if review["整份挂起"]:
        return []
    rows = {m["消息号"]: {"消息号": m["消息号"], "初稿待复核": [], "初稿挂起或待澄清": [],
                         "复核稿待复核": [], "复核稿挂起或待澄清": [], "澄清问题": []}
            for m in review["原始消息"]["本轮消息"] if m["来源类型"] in direct}
    for report, stage in ((draft, "初稿"), (review, "复核稿")):
        for check in report["逐条"]:
            field = stage + ("待复核" if check["处理"] == "待复核" else "挂起或待澄清")
            for key in {loc["消息号"] for loc in check["定位"]} & rows.keys():
                rows[key][field].append(check["序号"])
    for n, question in enumerate(review["原始返回"]["待澄清"], 1):
        for key in set(question["消息号"]) & rows.keys():
            rows[key]["澄清问题"].append(n)
    return list(rows.values())


def missing_main_passages(review, source):
    """只提示同一获准原件内值得回看的位置，不补写候选或认定语义关联。"""
    if "材料编号" not in source or review["整份挂起"]:
        return []
    rows = review["原始消息"]["本轮消息"]
    cited = {item["消息号"] for item in review["原件对照"] if item["复核稿待复核"]}
    addressed = {item["消息号"] for item in review["原件对照"]
                 if item["复核稿挂起或待澄清"] or item["澄清问题"]} | cited

    def position(row):
        return {"来源": source, "原话依据": [{"位置": row["位置"]}]}

    gaps = []
    for i, note in enumerate(rows):
        if note["消息号"] not in cited:
            continue
        for body in rows[max(i - 1, 0):i] + rows[i + 1:i + 2]:
            # 相邻、位置锚点和文字呼应同时成立才提醒。不同页或只共享
            # 一个常用词的相邻段落不足以触发，阈值不用于筛选候选。
            if (body["消息号"] in addressed or not note_of(position(note), position(body))
                    or len(terms(note["原话"]) & terms(body["原话"])) < 2):
                continue
            gaps.append({"消息号": body["消息号"], "注释消息号": note["消息号"],
                         "原因": "复核稿引用了注释，未引用同处正文。请核对正文是否另有可独立修订的判断。"})
            addressed.add(body["消息号"])
    return gaps
