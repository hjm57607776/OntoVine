"""Exact, bounded algebra checks. No code or user-supplied formula strings are executed."""
from collections import Counter
from copy import deepcopy
from decimal import Context, Inexact, localcontext, DecimalException
from fractions import Fraction
import re

from team_memory.memory_reason_calc import _literal, _LITERAL, _WORDS, calculate


GUIDE = """可选 proofs 是独立于 steps 的代数验算数组，最多6项。只核实无量纲实数的恒等变形或对所有实数成立的比较。不能代替数值代入、前提和语义审核，不能从若干例子证明普遍结论。无需要填 []。
每项恰含 op、left、right、refs。op 为 identity、==、<、<=、>、>=。refs 必须列本次计划中所用原件编号。表达式可以是 ["add",式,式]、["sub",式,式]、["mul",式,式]、["div",式,非零常数式] 或 ["neg",式]。叶子为数学常数整数 0 和 1、已验算的无量纲数值步骤 id 字符串，或 {"src":编号或"q","text":"逐字数字片段或原式单个变量"}。变量可带单个下标如 x_n，同一变量始终用同一出处。不能借用单位、自由造数或写字符串公式。
例如仅当引文2原有实数 z 时，可核实 {"op":">=","left":["mul",{"src":2,"text":"z"},{"src":2,"text":"z"}],"right":0,"refs":[2]}。不支持需额外假定变量符号的断言。"""
_OPS = {"identity": "=", "==": "=", "<=": "≤", ">=": "≥", "<": "<", ">": ">"}
_SIGNS = {"add": "+", "sub": "−", "mul": "×", "div": "/"}
_LETTER = r"A-Za-zα-ωΑ-Ω"
_EDGE = _LETTER + r"0-9_₀-₉"
_SYMBOL = re.compile(rf"[{_LETTER}](?:_[{_LETTER}0-9]|[₀-₉])?")


def _need(ok, message="代数核验格式、来源或预算不符合要求"):
    if not ok:
        raise ValueError(message)


# A monomial is a sorted tuple of variable names. The empty tuple denotes 1.
def _put(p, key, value):
    if not value:
        p.pop(key, None)
        return
    _need(len(key) <= 8 and value.numerator.bit_length() <= 1024
          and value.denominator.bit_length() <= 1024, "次数或有理数超出验算预算")
    p[key] = value
    _need(len(p) <= 64, "展开项过多")


def _constant(number):
    p = {}
    _put(p, (), Fraction(number))
    return p


def _combine(op, a, b):
    if op == "div":
        _need(set(b) == {()}, "只能除以确定非零的常数")
        op, b = "mul", _constant(1 / b[()])
    if op == "mul":
        out = {}
        for x, u in a.items():
            for y, v in b.items():
                key = tuple(sorted(x + y))
                _put(out, key, out.get(key, 0) + u * v)
        return out
    out = a.copy()
    for key, value in b.items():
        _put(out, key, out.get(key, 0) + (value if op == "add" else -value))
    return out


def _check(op, a, b):
    p = _combine("sub", b, a) if op in ("<", "<=") else _combine("sub", a, b)
    if op in ("identity", "=="):
        _need(not p, "两边展开后不恒等")
        return "多项式系数逐项相同"
    strict = op in ("<", ">")
    # A sufficient certificate over R. Never infer a sign from sampled values.
    if all(v > 0 and all(n % 2 == 0 for n in Counter(k).values()) for k, v in p.items()):
        _need(not strict or () in p, "不能证明严格不等式")
        return "有理数比较" if not any(p) else "非负偶次项求和"
    variables = {x for term in p for x in term}
    _need(len(variables) == 1 and max(map(len, p)) == 2, "无法无条件证明不等式")
    x, = variables
    a, b, c = p.get((x, x), 0), p.get((x,), 0), p.get((), 0)
    _need(a > 0 and (4*a*c > b*b if strict else 4*a*c >= b*b), "二次式最小值不满足要求")
    return "一元二次式配方"


def _variable(symbol, source):
    _need(not re.fullmatch(_WORDS, symbol) and symbol != "π", "不可将单位或圆周率当作自由变量")
    pattern = rf"(?<![{_EDGE}]){re.escape(symbol)}(?![{_EDGE}])"
    occurrences = list(re.finditer(pattern, source))
    _need(occurrences, "引文中没有该独立变量")
    for m in occurrences:
        after = source[m.end():].lstrip()
        if after.startswith(("=", "为", "取")):
            bound = _LITERAL.match(after[1:].lstrip())
            _need(not bound or not bound["unit"], "带单位的量请使用受控计算步骤")
    return {(symbol,): Fraction(1)}


def _steps(question, citations, results):
    _need(isinstance(results, list) and len(results) <= 12)
    steps = []
    for x in results:
        _need(isinstance(x, dict))
        steps.append({k: x[k] for k in ("id", "op", "args", "refs") if k in x})
    fresh = calculate(question, citations, steps)
    _need(results == fresh, "代数验算引用了不一致的计算结果")
    return {x["id"]: x for x in fresh}


def _verify_one(item, sources, allowed, values):
    _need(isinstance(item, dict) and item.keys() == {"op","left","right","refs"})
    op, refs = item["op"], item["refs"]
    _need(isinstance(op, str) and op in _OPS and isinstance(refs, list)
          and 0 < len(refs) <= len(allowed)
          and all(type(n) is int and n in allowed for n in refs) and len(set(refs)) == len(refs))
    symbols = {}
    nodes = inputs = 0

    def visit(expr, depth=0):
        nonlocal nodes, inputs
        nodes += 1
        _need(depth <= 10 and nodes <= 96, "表达式过大")
        if type(expr) is int:
            _need(expr in (0, 1), "除0和1外，数字必须附出处")
            return _constant(expr), str(expr)
        if isinstance(expr, list):
            _need(len(expr) in (2, 3) and isinstance(expr[0], str))
            name = expr[0]
            if name == "neg":
                _need(len(expr) == 2)
                x, left = visit(expr[1], depth+1)
                return _combine("sub", {}, x), "(−" + left + ")"
            _need(name in _SIGNS and len(expr) == 3)
            x, left = visit(expr[1], depth+1)
            y, right = visit(expr[2], depth+1)
            return _combine(name, x, y), "(" + left + _SIGNS[name] + right + ")"
        inputs += 1
        if isinstance(expr, str):
            _need(expr in values, "未知步骤或不允许的字符串公式")
            step = values[expr]
            _need(isinstance(step["value"], str) and not step["unit"]
                  and set(step["refs"]) <= set(refs), "只能引用带齐出处的无量纲数值")
            return _constant(step["value"]), step["value"]
        _need(isinstance(expr, dict) and expr.keys() == {"src", "text"})
        src, text = expr["src"], expr["text"]
        _need((src == "q" or type(src) is int and src in refs)
              and isinstance(text, str) and 0 < len(text) <= 100)
        if _SYMBOL.fullmatch(text):
            _need(symbols.setdefault(text,src) == src, "同名变量跨来源，请先核定含义")
            return _variable(text, sources[src]), text
        number, unit, _ = _literal(expr, sources)
        _need(not unit, "代数验算不允许混入带单位数量")
        return _constant(number), format(number, "f")

    left, lhs = visit(item["left"])
    right, rhs = visit(item["right"])
    _need(inputs, "验算至少需要一项原文输入或已核算量")
    method = _check(op, left, right)
    return dict(**deepcopy(item), value=True, kind="algebra", method=method,
                formula=lhs + " " + _OPS[op] + " " + rhs)


def verify(question, citations, proofs, results, refs):
    """All-or-nothing algebra checks. The caller still checks semantic entailment and scope."""
    _need(isinstance(proofs, list) and len(proofs) <= 6)
    if not proofs:
        return []
    _need(isinstance(question, str) and isinstance(citations, list)
          and isinstance(refs, (list, set, tuple, frozenset)))
    sources = {"q": question}
    for citation in citations:
        _need(isinstance(citation, dict))
        n, text = citation.get("n"), citation.get("摘句")
        _need(type(n) is int and n > 0 and n not in sources and isinstance(text, str) and text.strip())
        sources[n] = text
    _need(all(type(n) is int and n in sources for n in refs))
    try:
        with localcontext(Context(prec=80, Emin=-96, Emax=96)) as ctx:
            ctx.traps[Inexact] = True
            values = _steps(question, citations, results)
            return [_verify_one(item, sources, set(refs), values) for item in proofs]
    except DecimalException as exc:
        raise ValueError("数字超出精确计算范围") from exc
