"""Bounded arithmetic on literals copied from a question or source quotes.

This verifies provenance and arithmetic. The caller still has to check
quantity identity, formula applicability, exceptions and conclusions.
"""
from copy import deepcopy
from decimal import Context, Decimal, DecimalException, Inexact, localcontext
import operator
import re

from team_memory.memory_application import _ALIASES, _UNITS, _either, _unit


GUIDE = """无需计算用 []。计算最多12步，每步 id 为唯一短英文标识。示例
[{"id":"a","op":"absdiff","args":[{"src":"q","text":"-1.2mm"},{"src":"q","text":"0.8mm"}]},{"id":"b","op":"<=","args":["a",{"src":2,"text":"2mm"}]}]
参数只能是前步 id 或含单个数的原文片段，src 为 q（题设）或整数引文编号（仅摘句）。text 逐字复制含正负号、单位的数，重复时带上短上下文定位。公式依据可加 refs:[编号]。禁用自填常数、表达式和结果。
op 可为 abs(单参)，add/sub/mul/div/absdiff/</<=/==/!=/>=/>（双参），repeat_add(初值,每步增量,0至100次)，repeat_mul(初值,每步倍率,0至100次)。加减、绝对差、比较须同单位，乘除优先用无量纲倍数，同单位可相除。比较结果不可再算。
显式换算为单参操作。to_Pa、to_kPa、to_MPa 只接收带压强单位的原值，ratio 只接收百分数、千分数并转为无量纲小数。换算后才能作跨单位比较。不可为没有单位的单个数擅补单位。
取公式常数要保留局部定位符。导数 3(x−4) 中用 "3(" 定位系数。原式 (7−3λ) 中 "(7" 取 7，"3λ" 取正系数 3 配合 sub，"−3λ" 取负系数 −3 配合 add。不能把多数字表达式当单个数，不能拿区间端点代替系数。
同一物理量按顿号列出一组读数且仅末项带单位时，逐个抄原文，末项含单位，程序核定共享单位。科学计数如 4.3×10⁻⁴ 帕秒需抄全。支持密度、速度、长度相乘得到与动力黏度同量纲的结果，公式依据仍须核对。
速率、梯度由 div(量差,时间差或长度差) 计算。支持 m/s、mm/s、km/h、m/s²、Pa/m、kPa/m、MPa/m、K/m、°C/m 等登记组合，乘回同单位分母可得量差，不自动换单位。
first_abs_lt 或 first_abs_le(初始偏差,固定倍率,同单位阈值) 返回从第0步起绝对偏差首次小于或小于等于阈值的步数，上限100步。仅适合每步乘同一倍率的递推。
计数必须保留量词，如“26 条”。不同量词不直接加减。求可行区间时，须从规则推导两端，端点代回原约束再作比较，不可只把阈值和它自身比较。"""

_COMPARE = {"<": operator.lt, "<=": operator.le, "==": operator.eq,
            "!=": operator.ne, ">=": operator.ge, ">": operator.gt}
_ARITY = dict.fromkeys((*_COMPARE, "add", "sub", "mul", "div", "absdiff"), 2)
_PRESSURE = {"Pa": 0, "kPa": 3, "MPa": 6, "GPa": 9}
_ARITY.update(abs=1, repeat_add=3, repeat_mul=3, ratio=1, to_Pa=1, to_kPa=1, to_MPa=1)
_FIRST = {"first_abs_lt": operator.lt, "first_abs_le": operator.le}
_ARITY.update(dict.fromkeys(_FIRST, 3))
_ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,31}")
_RATES = {"m/s": ("m", "s"), "mm/s": ("mm", "s"), "km/h": ("km", "h"),
          "rad/s": ("rad", "s"), "kg/s": ("kg", "s"), "L/s": ("L", "s"),
          "L/min": ("L", "min"), "m/s²": ("m/s", "s"), "s⁻¹": ("m/s", "m"),
          "K/m": ("K", "m"), "°C/m": ("°C", "m"),
          **{f"{u}/{v}": (u, v) for u in _PRESSURE for v in ("m", "s")}}
_QUOTIENT = {pair: rate for rate, pair in _RATES.items()}
_EXTRA = {"％": "%", "℃": "°C", "m/s^2": "m/s²", "倍": "", "升": "L"}
_EXTRA.update({"千克每立方米": "kg/m³", "kg/m^3": "kg/m³", "帕秒": "Pa·s", "Pa s": "Pa·s"})
_PRODUCTS = {("kg/m³", "m"): "kg/m²", ("kg/m³", "m/s"): "kg/(m²·s)",
             ("m", "m/s"): "m²/s", ("kg/m²", "m/s"): "Pa·s",
             ("kg/(m²·s)", "m"): "Pa·s", ("kg/m³", "m²/s"): "Pa·s"}
_COUNTS = {"条", "张", "项", "份", "个", "件", "组", "台", "套"}
_WORDS = _either({*_COUNTS, *_UNITS, *_ALIASES, *_ALIASES.values(), *_EXTRA, *_EXTRA.values(), *_RATES,
                  "rad", "轮", "步", "元", "件", "组", "L"} - {""})
_UNSIGNED = r"(?:[0-9]{1,20}(?:\.[0-9]{1,20})?|\.[0-9]{1,20})"
_SIGNED = r"[+−-]?" + _UNSIGNED
_SUPERSCRIPT = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"
_ASCII = str.maketrans(_SUPERSCRIPT + "−", "0123456789-+-")
_LITERAL = re.compile(
    rf"(?P<number>{_SIGNED})"
    r"(?:(?:[eE]|×10\^)(?P<exp>[+−-]?[0-9]{1,2})|×10(?P<sup>[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,2}))?"
    rf"(?:[ \t]*(?P<unit>{_WORDS}))?"
)

# A deliberately small grammar. A minus next to a standalone value, an ID
# or a numeric range can never lend this exception to another literal.
_LINEAR = re.compile(
    rf"(?P<open>[(（=])\s*(?P<a>{_SIGNED})\s*(?P<sign>[+−-])\s*"
    rf"(?P<b>{_UNSIGNED})(?P<var>[xyzα-ωΑ-Ω])(?=\s*(?:[)），。；,;]|$))"
)
_QUANTITIES = {
    "压差|差压|压力|压强|气压|表压": set(_PRESSURE),
    "长度|位移|距离|厚度|高度|直径|弦长": {"m", "mm", "cm", "km", "μm"},
    "速度|流速": {"m/s", "mm/s", "km/h"},
    "温度|温差": {"°C", "K"},
    "时长|耗时": {"ms", "s", "min", "h"},
}
_READINGS = re.compile(
    rf"(?P<quantity>{'|'.join(_QUANTITIES)})(?:表|计)?(?:的)?(?:读数|测量值|记录值)?"
    r"(?:连续[一二三四五六七八九十0-9]+[次天日轮])?(?:依次|分别|先后)?"
    rf"(?:为|是|读出|测得|显示|[:：])\s*(?P<series>(?:{_SIGNED}\s*、\s*){{1,15}}{_SIGNED})"
    rf"[ \t]*(?P<unit>{_WORDS})(?=\s*(?:[。，；！？,;]|$))"
)


def _local_context(source, pos, text, start, end):
    """Resolve only a whole local construction, keeping its exact provenance."""
    # Avoid matching across records or distant punctuation.
    left, right = max(0, start - 200), min(len(source), end + 200)
    for f in _LINEAR.finditer(source, left, right):
        if f.end() == right < len(source):
            continue
        if not f.start() <= start < f.end():
            continue
        if (start, end) == f.span("a") and (pos <= f.start() or pos + len(text) > f.start("sign")):
            return Decimal(f["a"].translate(_ASCII)), "", f[0]
        if end == f.end("b") and pos + len(text) >= f.end("var"):
            if start == f.start("b") and pos > f.start("sign"):
                return Decimal(f["b"]), "", f[0]
            if start == f.start("sign"):
                return Decimal((f["sign"] + f["b"]).translate(_ASCII)), "", f[0]
    for series in _READINGS.finditer(source, left, right):
        if series.end() == right < len(source):
            continue
        if not series.start("series") <= start < series.end("series"):
            continue
        # Never turn a mixed "temperature and pressure" tuple into pressures.
        prior = source[:series.start()].rstrip()
        if re.search(r"[和与及、或]$|以及$|分别$", prior):
            raise ValueError("多个物理量不能共享列表单位")
        raw = series["unit"]
        unit = _EXTRA.get(raw, _unit(raw))
        if not any(re.fullmatch(name, series["quantity"]) and unit in units
                   for name, units in _QUANTITIES.items()):
            raise ValueError("读数列表量纲与单位不匹配")
        for m in re.finditer(_SIGNED, series["series"]):
            offset = series.start("series")
            if (start, end) == (offset + m.start(), offset + m.end()) and end < series.end("series"):
                return Decimal(m[0].translate(_ASCII)), unit, series[0]
    return None


def _literal(arg, sources, resolved=None, operand=None):
    if not isinstance(arg, dict) or arg.keys() != {"src", "text"}:
        raise ValueError("参数必须是原文字面量或前步 id")
    src, text = arg["src"], arg["text"]
    if src != "q" and (type(src) is not int or src not in sources):
        raise ValueError("数字来源无效")
    source = sources[src]
    if not isinstance(text, str) or not 1 <= len(text) <= 100:
        raise ValueError("原文片段长度无效")
    pos = source.find(text)
    matches = list(_LITERAL.finditer(text))
    if pos < 0 or source.find(text, pos + 1) >= 0 or len(matches) != 1:
        raise ValueError("须唯一定位含单个数字的原文片段")
    match = matches[0]
    start, end = pos + match.start(), pos + match.end()
    # Check the original neighbours, not just the substring chosen by the plan.
    before, after = source[:start].rstrip(), source[end:].lstrip()
    whole = _LITERAL.match(source, start)
    refs = [] if src == "q" else [src]
    if whole.end() == end:
        local = _local_context(source, pos, text, start, end)
        if local:
            value, unit, excerpt = local
            if resolved is not None:
                resolved.append(dict(operand=operand, value=format(value, "f"), unit=unit, excerpt=excerpt))
            return value, unit, refs
    # A count classifier may be followed by its noun. Never discard the
    # classifier, a following ratio/scale, or the sign and digits of the count.
    counted = match["unit"] in _COUNTS and re.match(r"[\u4e00-\u9fff]", after)
    if (whole.end() != end
            or re.search(r"[A-Za-z0-9_./^+−±~～—×-]$|[0-9],$|第$", before)
            or re.match(r"[A-Za-z0-9_/^+−±~～—%％°‰⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺·-]|×10|[.,][0-9]|每|平方|立方|至[0-9]", after)
            or not counted and re.match(r"[\u4e00-\u9fff]", after) and not re.match(
                r"时|中|且|或|与|及|和|则|即|才|的|就|下|都|为|是|能|可|会|再|后|要|需|有|应|"
                r"交替|轮流|依次|循环|相间|重复|作为|出发|开始|起算|满足|算|还|吗|呢|了|并|用|求|比|大于|小于|等于|加|减|乘|除|触发|报警|以内|以上|以下", after)):
        raise ValueError("数字、符号或单位边界不完整")
    raw = match["unit"] or ""
    unit = _EXTRA.get(raw, _unit(raw))
    value = Decimal(match["number"].translate(_ASCII))
    exponent = match["exp"] or match["sup"]
    if exponent:
        value = value.scaleb(int(exponent.translate(_ASCII)))
    return value, unit, refs


def _product(x, u, y, v):
    # A percentage times a quantity is a scale factor, 5% of 10mm = 0.5mm.
    if not u or not v:
        return x * y, u or v
    for rate, factor in ((u, v), (v, u)):
        if rate in ("%", "‰"):
            return x * y / (100 if rate == "%" else 1000), factor
        if rate in _RATES and _RATES[rate][1] == factor:
            return x * y, _RATES[rate][0]
        if (rate, factor) in _PRODUCTS:
            return x * y, _PRODUCTS[rate, factor]
    raise ValueError("不支持此单位相乘")


def _run(op, args):
    x, u, _ = args[0]
    if op.startswith("to_"):
        target = op[3:]
        if u not in _PRESSURE:
            raise ValueError("换算需有明确的压强单位")
        return x.scaleb(_PRESSURE[u] - _PRESSURE[target]), target
    if op == "ratio":
        if u not in ("%", "‰"):
            raise ValueError("比例换算需有百分号或千分号")
        return x.scaleb(-2 if u == "%" else -3), ""
    if op == "abs":
        return x.copy_abs(), u
    y, v, _ = args[1]
    if op == "mul":
        return _product(x, u, y, v)
    if op == "div":
        if not y:
            raise ValueError("除数为零")
        if not v or u == v:
            return x / y, "" if v else u
        if (u, v) in _QUOTIENT:
            return x / y, _QUOTIENT[u, v]
        if v in ("%", "‰"):
            return x * (100 if v == "%" else 1000) / y, u
        raise ValueError("不支持此单位相除")
    if op == "repeat_mul" or op in _FIRST:
        if v not in ("", "%", "‰"):
            raise ValueError("倍率必须是无量纲数或百分比、千分比")
        y /= {"": 1, "%": 100, "‰": 1000}[v]
        if op in _FIRST:
            threshold, unit, _ = args[2]
            if unit != u or threshold < 0:
                raise ValueError("绝对偏差阈值须非负且与初值单位相同")
            for i in range(101):
                if _FIRST[op](x.copy_abs(), threshold):
                    return Decimal(i), "步"
                if i < 100:
                    x *= y
            raise ValueError("前100步内尚未达到阈值")
    elif u != v:
        raise ValueError("单位不一致")
    if op in _COMPARE:
        return _COMPARE[op](x, y), ""
    if op == "add":
        return x + y, u
    if op == "sub":
        return x - y, u
    if op == "absdiff":
        return (x - y).copy_abs(), u
    count, unit, _ = args[2]
    if unit not in ("", "次", "步", "轮") or not 0 <= count <= 100 or count != int(count):
        raise ValueError("重复次数须为0到100的整数")
    for _ in range(int(count)):
        x = x + y if op == "repeat_add" else x * y
    return x, u


def _execute(sources, steps):
    results, known = [], {}
    for step in steps:
        if not isinstance(step, dict) or step.keys() - {"id", "op", "args", "refs"}:
            raise ValueError("步骤格式错误")
        name, op, args = step.get("id"), step.get("op"), step.get("args")
        if not isinstance(name, str) or not _ID.fullmatch(name) or name in known:
            raise ValueError("步骤 id 错误或重复")
        if (not isinstance(op, str) or op not in _ARITY
                or not isinstance(args, list) or len(args) != _ARITY[op]):
            raise ValueError("操作名或参数数量无效")
        extra = step.get("refs", [])
        if (not isinstance(extra, list) or len(extra) > len(sources) - 1
                or any(type(n) is not int or n not in sources for n in extra)):
            raise ValueError("公式引用编号无效")
        refs, values, resolved = set(extra), [], []
        for index, arg in enumerate(args, 1):
            if isinstance(arg, str):
                if arg not in known or isinstance(known[arg][0], bool):
                    raise ValueError("仅可引用前一步数值结果")
                item = known[arg]
            else:
                item = _literal(arg, sources, resolved, index)
            values.append(item)
            refs.update(item[2])
        value, unit = _run(op, values)
        known[name] = value, unit, sorted(refs)
        rendered = value if isinstance(value, bool) else format(value, "f")
        results.append(dict(id=name, op=op, args=deepcopy(args), value=rendered, unit=unit, refs=known[name][2]))
        if resolved:
            results[-1]["resolved"] = resolved
    return results


def calculate(question, citations, steps):
    """Return an auditable JSON trace or raise ValueError for the entire plan."""
    if not isinstance(steps, list) or len(steps) > 12:
        raise ValueError("计算计划须为至多12步的数组")
    if not steps:
        return []
    if not isinstance(question, str) or not isinstance(citations, list):
        raise ValueError("题设或引文格式错误")
    sources = {"q": question}
    for citation in citations:
        if not isinstance(citation, dict):
            raise ValueError("引文格式错误")
        n, quote = citation.get("n"), citation.get("摘句")
        if type(n) is not int or n < 1 or n in sources:
            raise ValueError("引文编号错误或重复")
        if isinstance(quote, str) and quote.strip():
            sources[n] = quote
    # Never round a non-terminating quotient and then compare it as exact.
    with localcontext(Context(prec=80, Emin=-96, Emax=96)) as ctx:
        ctx.traps[Inexact] = True
        try:
            return _execute(sources, steps)
        except DecimalException as exc:
            raise ValueError("结果越界或无法精确表示") from exc
