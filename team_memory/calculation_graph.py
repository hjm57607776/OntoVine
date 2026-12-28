"""依据实际输入构造二维 P1 后处理记录。除计算参数与行号外不复制原件。"""
from decimal import DecimalException
from hashlib import sha256
import json
from pathlib import Path
import re

from team_memory.evidence import compute
from team_memory.library import Missing


METHOD = "P1-2D/1"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def stamp(value):
    return sha256(canonical(value).encode()).hexdigest()


def _source(doc, role):
    src = doc["source"]
    return dict(code=src["code"], version=src["version"], sha256=src["sha256"],
                role=role, name=Path(src["path"]).name)


def _read(originals, code, label, ext):
    if not isinstance(code, str) or not code or len(code) > 128:
        raise ValueError(f"请指定{label}的原件编号。")
    try:
        doc = originals.current(code)
    except Missing:
        raise ValueError(f"缺少可访问的{label}，请先登记并选取原件。") from None
    if Path(doc["source"]["path"]).suffix.lower() != ext:
        raise ValueError(f"{label}需要 {ext} 原件。")
    return doc


def calculation(originals, batch, card_code=None, series_code=None, reference_code="P1"):
    if not isinstance(batch, str) or not re.fullmatch("[A-Z][A-Z0-9]{0,63}", batch):
        raise ValueError("批次须以大写字母开头，只含大写字母和数字，最多 64 个字符。")
    if (card_code is None) != (series_code is None):
        raise ValueError("请同时选择本批工况卡和升力时序原件。")
    if card_code is None:
        card_code, series_code = batch, batch + "-CL"
    reference = _read(originals, reference_code, "P1 基准", ".txt")
    card = _read(originals, card_code, "工况卡", ".txt")
    series = _read(originals, series_code, "升力时序", ".csv")
    if card_code == reference_code:
        raise ValueError("P1 只提供公式定义，还需本批工况卡。")
    try:
        result = compute(batch, reference["lines"], card["lines"], series["lines"])
        canonical(result)  # 不允许非有限浮点数进入记录或响应。
    except (DecimalException, OverflowError):
        raise ValueError("参数或时序超出可复算的数值范围。") from None
    sources = [_source(doc, role) for doc, role in zip(
        (reference, card, series), ("reference", "card", "series"))]
    # 一个批次可以有多个修订。即使材料编号相同也不能跨版本替换。
    ident = "R" + stamp([METHOD, batch, sources])[:24]
    nodes = {}

    def ref(i, line, column="", last=None):
        source = sources[i]
        return dict(code=source["code"], version=source["version"],
                    first=line, last=last or line, column=column)

    def add(key, label, unit, formula, deps=(), refs=(), *, value=None):
        # 同一份原件同一字段在不同复算中共用暂停状态。派生量绑定完整输入组合。
        prefix = ident
        if refs and not deps:
            source = next(s for s in sources if s["code"] == refs[0]["code"])
            prefix = "F" + stamp([source["code"], source["version"], source["sha256"]])[:24]
        nodes[key] = dict(id=prefix + "." + key, key=key, label=label, unit=unit, formula=formula,
                          value=result[key] if value is None else value,
                          depends=[nodes[dep]["id"] for dep in deps], refs=list(refs))

    # compute 核对固定模板的行位、列名、采样连续性和周期稳定性。窗口在卡片中须唯一。
    window_line = next(i for i, line in enumerate(card["lines"], 1)
                       if batch + "升力时序.csv 的 " in line)
    last = len(series["lines"])
    add("diameter", "圆柱直径 D", "m", "工况卡直径", refs=[ref(1, 3, "D")])
    add("nu", "运动黏度 ν", "m²/s", "工况卡运动黏度", refs=[ref(1, 3, "ν")])
    add("umax", "入口峰值 Umax", "m/s", "P1 二维抛物线入口", refs=[ref(1, 4, "峰值"), ref(1, 7)])
    add("integration", "时间积分步长", "s", "工况卡积分设置", refs=[ref(1, 5, "时间积分步长")])
    add("step", "采样间隔", "s", "升力系数导出间隔", refs=[ref(1, 5, "导出间隔")])
    add("window", "统计窗口", "s", "工况卡指定窗口，含首尾", refs=[ref(1, window_line), ref(1, 6)],
        value=f"{result['start']}–{result['end']}")
    add("time", "采样时间列", "s", "逐行核对批次与时间列", refs=[ref(2, 2, "时间_s", last)],
        value=f"第 2–{last} 行")
    add("signal", "升力系数列", "", "逐行核对批次与升力列",
        refs=[ref(2, 2, "升力系数_CL_合成", last)], value=f"第 2–{last} 行")
    add("speed", "截面均速", "m/s", "U平均 = 2 × Umax / 3", ["umax"], [ref(0, 9)])
    add("duration", "窗口时长", "s", "结束时刻 − 起始时刻", ["window"])
    add("periods", "完整周期数", "个", "窗口内同相峰数 − 1",
        ["time", "signal", "step", "window"], [ref(0, 10)])
    add("frequency", "升力频率", "Hz", "f = 完整周期数 / 窗口时长", ["periods", "duration"])
    add("re", "雷诺数 Re", "", "Re = U平均 × D / ν", ["speed", "diameter", "nu"], [ref(0, 10)])
    add("st", "斯特劳哈尔数 St", "", "St = f × D / U平均", ["frequency", "diameter", "speed"], [ref(0, 10)])
    return dict(id=ident, kind="run", batch=batch, method=METHOD, sources=sources, parents=[],
                nodes=list(nodes.values()), peaks=result["peaks"])


def _sources(*records):
    sources = []
    for record in records:
        for src in record["sources"]:
            raw = {k: v for k, v in src.items() if k != "valid"}
            if raw not in sources:
                sources.append(raw)
    return sources


def comparison(left, right):
    if left["id"] == right["id"]:
        raise ValueError("请选择两份不同的复算记录。")
    if any(r["kind"] != "run" or r["method"] != METHOD or r["status"] != "approved"
           for r in (left, right)):
        raise ValueError("只能对比两份已核准且当前有效的同方法复算记录。")
    parents = [left["id"], right["id"]]
    ident = "D" + stamp([METHOD, parents])[:24]
    batch = left["batch"] + " − " + right["batch"]
    node = dict(id=ident + ".delta_st", key="delta_st", label="St 差值", unit="",
                formula="左侧 St − 右侧 St", depends=[p + ".st" for p in parents], refs=[],
                value=left["values"]["st"] - right["values"]["st"])
    return dict(id=ident, batch=batch, kind="comparison", method=METHOD, parents=parents,
                sources=_sources(left, right), nodes=[node], peaks=[])


_CITABLE = {"speed", "frequency", "re", "st", "periods", "duration", "diameter", "nu",
            "umax", "integration", "step", "delta_st"}


def citation(parent, key, question, actor):
    """只按获准节点生成数值陈述，不解释或确认提问中的任何前提。"""
    if (parent["kind"] not in ("run", "comparison") or parent["status"] != "approved"
            or key not in _CITABLE or key not in parent["values"]):
        raise ValueError("只能引用已核准、有效的复算或对比记录中的可用数值。")
    origin = next(n for n in parent["nodes"] if n["key"] == key)
    ident = "Q" + stamp([parent["id"], key, question, actor])[:24]
    raw = origin["value"]
    value = format(raw, ".12g") if isinstance(raw, float) else str(raw)
    unit = " " + origin["unit"] if origin["unit"] else ""
    text = f"{parent['batch']} · {origin['label']} = {value}{unit}（记录 {parent['id']}）"
    node = dict(id=ident + ".answer", key="answer", label="已引用答复", unit="",
                formula="引用已核数值", depends=[origin["id"]], refs=[], value=text)
    return dict(id=ident, batch=parent["batch"], kind="citation", method=parent["method"],
                question=question, citation_key=key, parents=[parent["id"]],
                sources=_sources(parent), nodes=[node], peaks=[])
