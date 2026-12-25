"""只读、逐调用的范围校验。输入必须来自同一授权快照的 _render 和 Taxonomy.state。"""
from collections import defaultdict
from decimal import Decimal
import re
import unicodedata

from team_memory.memory_application import _rules, _REVERSE, _UNIT
from team_memory.memory_reason_calc import _literal


GUIDE = """scope 只约束本轮引用，不增加证据。concepts、relations 说明类别和方向，不证明实例相同。
uses 按 ref 提示原件的证据用途，以摘句为准。sample 仅是样本，counterexample 能推翻全称命题，二者都不能单独证明通则。
rule 核对规则，condition 核对前提，exception 核对例外，fact 只支持原陈述。inference 保留假设，gap 说明未知。
分步时分别列出用到的引文。对照和缺口不得成为下一步的肯定依据。假设和推导必须在回答中明示，不能写成实测或文献原话。
statements 仅在各自 refs 的对象和 qualifier 内成立，否定不能用作肯定。禁止拼接不同对象或不同工况。
domains 仅列原文与已核限定共同明示的参数范围，换范围内的数值可沿用同一规则，改方法、对象或固定参数的性质仍须另核。未列出不表示没有限制。
分清原件事实、题设和按题设推导。新输入可参与原规则覆盖的计算，不能补成原件实测。相同物理量换单位不等于换对象。
原记录中的观测值和样本背景不要求用户复述。材料未记载某项数据只说明缺该证据，不能把缺项当作已知值，也不能因此否定独立可算的部分。
换对象时原结论只能对照。若新对象定义和通用规则均已明确，分开核对基于新定义的推导，不借用旧对象独有性质。
bindings 只能照抄 aliases 的 term、symbol、ref，局部变量不跨对象，别称还需符合 scope 范围。
apply 时检查所选主张及所挂的全部 conditions，按 ref 一条。required 和 qualified 需 met，exception 需 excluded。
quote 从 question 连续逐字摘录，保留否定。仅写出未触发的例外名称不算排除证据。若同时有限定和例外，两项均须核实。
若该项本身就是步骤正在检验的数值判据可填 context。须用摘句阈值和题设值或计算值按原方向逐端点比较，仅写 refs 不算。
缺条件时填 unknown 和空 quote，改用 clarify 或 contrast。contrast 只读对照，不作计算和适用判断。"""

_FIELDS = {"概念": ("concepts", {"名称": "name", "上位": "parent"}),
           "关系": ("relations", {"名称": "name", "起点": "start", "终点": "end"}),
           "说法": ("statements", {"主语": "subject", "关系": "relation", "宾语": "object",
                                    "限定": "qualifier", "极性": "polarity"})}
_SCOPE_FREE = {"通用", "全局", "不限", "所有场景", "全局通用", "全部场景", "global", "all", "通用场景"}
_EXCEPT = re.compile(r"除外|例外|不适用|不得(?:套用|使用|采用|沿用|应用|代入)|禁止|不能(?:套用|使用|采用|沿用)|失效|作废|无效|不成立|须排除|不包括")
_REQUIRE = re.compile(r"仅(?:在|当|限|适用|对|用于)|只(?:在|限|有|适用|对|用于)|限于|(?<![上下极])限(?=[一-鿿]{2})|前提|必须|需满足|要求满足")
_DENIAL = re.compile(r"不支持|未支持|不能用|不允许|不构成|不代表|并非|没有(?:证明|验证)|未(?:能|经)?验证|未建立|尚无依据")
_CHANGED = re.compile(r"换成|改为另一|换一(?:台|个|种)|换到|另一(?:台|套|款|型号|种|类|条|组|批)|其他型号|不同型号|跨(?:场景|型号|对象)|照搬|外推")
_UNIT_CHANGE = re.compile(rf"(?:单位|(?<![A-Za-z])(?:{_UNIT}))(?:转)?换成(?:{_UNIT})(?=$|[,;。?、]|后|再|时|的)")
_SCALAR = r"[+−-]?(?:\d{1,18}(?:\.\d{1,18})?|\.\d{1,18})"
_INPUT_CHANGE = re.compile(
    rf"(?:初值|初始值|初始点|初始位置|起始值|起点|步长|学习率|输入值|初始温度|初始速度|读数)"
    rf"(?:[a-zA-Zα-ωΑ-Ω]_?0?)?(?:从{_SCALAR})?(?:改|替)?换成{_SCALAR}"
    rf"(?:{_UNIT})?(?=$|[,;。?、]|后|时|则|并|再|且|和|会|能|还|重新|计算)")
_TARGET_CHANGE = re.compile(r"(?:目标函数|损失函数|目标模型|型号|机型|版本)[^,;。?]{0,20}?(?:改为|改成|变为|换成|改用)")
_DOCUMENT_GAP = re.compile(
    r"(?:本次|这份|该|原始|本|现有|所给)?(?:资料|材料|记录|文档|手册|报告|原文|论文|实验|试验|日志|数据集)"
    r"(?:中|里)?(?:并|尚)?(?:没有|未)(?:提供|记录|记载|列出|给出|报告|收录|介绍|说明|披露|测量|跟踪)"
    r"[一-鿿a-zA-Z]{2,25}。?")
_RESTRICTED = re.compile(
    r"仅|只|须|应当|应该|要求|适用|例外|禁止|不得|不能|不宜|务必|需|条件|前提|阈值|上限|下限|极限|"
    r"高于|低于|超过|小于|大于|至少|至多|不超|不高|不低|范围|限值|[<>≥≤]|若|如果|一旦|则|才可|时[,。]|除外")
_RECORD = re.compile(r"(?:在)?(?:本次|该次|这次|此次|原始|历史|此前的|先前的|上次|本轮|该组|该批|本组|这批|该|本)?"
                     r"(?:试验|实验|样本|测量|观测|测试|记录|仿真|算例|数据|样例|示例|计算|模拟|验证)(?:中|里|内)?[,，:]?")
_MEASURED = re.compile(rf"(?:[一-鿿A-Za-zα-ωΑ-Ω_]{{1,22}}(?:测得|记录为|观测到|实测|算得|读数为|得到|等于|为|取|=))?"
                       rf"{_SCALAR}(?:万|亿|{_UNIT})?")
_NEGATED = re.compile(r"(?:无|非|未|没有|排除|不含|不是|未发生|并非|未出现|不存在|不属于|不满足)$")
_UNRESOLVED = re.compile(r"(?:无法|尚未|未能|不能|难以|没有|不|未)(?:完全)?(?:排除|确认无|确定没有|否认|否定)$")
_MARKER = re.compile(r"(?:试验|实验|设备|模型|方案|样品|机型|产品|工况|对象|系统|版本|装置|批次|通道|探头|传感器|算法)(?:[甲乙丙丁戊己]|[A-Z][A-Za-z0-9-]*|\d+(?:\.\d+)*)(?![A-Za-z0-9_])|(?:[甲乙丙丁戊己]|[A-Z]\d*)[型组类机线]|[Vv]?\d+(?:\.\d+)*版|(?<![A-Za-z0-9_])[A-Z]{1,8}-\d+[A-Za-z]?(?![A-Za-z0-9_])")
_SYMBOL = r"(?<![A-Za-z0-9_α-ωΑ-Ω])[a-zA-Zα-ωΑ-Ω][a-zA-Z0-9_α-ωΑ-Ω]{0,19}(?![a-zA-Z0-9_α-ωΑ-Ω])"
_TERM = r"[一-鿿]{2,20}"
_LEFT = re.compile(rf"({_TERM}?)(?:记作|记为|表示为|符号为|用|取|[（(]|\s+)\s*({_SYMBOL})")
_RIGHT = re.compile(rf"({_SYMBOL})\s*(?:表示|代表|指的是|指|是|为|[（(])\s*({_TERM})")
_ADJACENT = re.compile(rf"({_TERM})({_SYMBOL})(?=[=<>≤≥])")


def _plain(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _valid(obj):
    return (isinstance(obj, dict) and not obj.get("blockers") and not obj.get("隔离")
            and not obj.get("isolated") and obj.get("status", "accepted") == "accepted"
            and all(obj.get(k, True) is True for k in ("可见", "有效", "可读", "current")))


def _pointer(row):
    fields = ("材料编号", "版本", "位置", "摘句")
    if _valid(row) and all(isinstance(row.get(k), str) and row[k].strip()
                           for k in ("材料编号", "位置", "摘句")):
        version = row.get("版本")
        if type(version) is int and version > 0 or isinstance(version, str) and version.strip():
            return tuple(row[k] for k in fields)


def _index(citations):
    found = {}
    for c in citations:
        if (not _pointer(c) or type(c.get("n")) is not int or c["n"] <= 0 or c["n"] in found
                or not isinstance(c.get("id"), str) or not c["id"]
                or not isinstance(c.get("claim"), str) or not c["claim"].strip()
                or c.get("kind") not in ("claim", "limit", "explanation")):
            return {}
        found[c["n"]] = c
    return found


def _grounded(index, active):
    # 每一块原话必须在本次引文中完整出现，且覆盖当前全部主句。
    pointers = defaultdict(list)
    for n, c in index.items():
        pointers[_pointer(c)].append((n, c["id"]))
    for item in active or ():
        if not _valid(item) or "暂缓采用" in item.get("suggestion", ""):
            continue
        owners, blocks, row = item.get("used_ids"), item.get("evidence"), item.get("candidate")
        if not owners or not blocks or not isinstance(row, dict):
            continue
        included, covered = set(), set()
        for block in blocks:
            if not _valid(block) or not block.get("原话依据"):
                break
            for quote in block["原话依据"]:
                matches = [(n, owner) for n, owner in pointers.get(_pointer(quote), ()) if owner in owners]
                if not matches:
                    break
                for n, owner in matches:
                    included.add(n)
                    covered.add(owner)
            else:
                continue
            break
        else:
            if covered == set(owners) and set(row.get("依据", [])) == {b.get("编号") for b in blocks}:
                yield item["kind"], row, sorted(included)


def _pairs(text):
    text = unicodedata.normalize("NFKC", text)
    for pattern in (_LEFT, _RIGHT, _ADJACENT):
        for a, b in pattern.findall(text):
            term, symbol = (b, a) if pattern is _RIGHT else (a, b)
            term = re.split(r"的|其中|并且|以及|且|即|设|把|令|用|若|当|在|采用|取", term)[-1]
            # Juxtaposition is weak evidence. A clause or model identifier is not a quantity.
            explicit = re.search(re.escape(term)+r"(?:记为|记作|符号为|表示为)\s*"+re.escape(symbol),text)
            if (symbol.endswith("_") or not explicit and (re.search(r"\d",symbol)
                    or re.search(r"因为|所以|满足|达到|到达|更新|代入|得到|则有|用于|可得|变为|因此|根据|等于",term))):
                continue
            if len(term) >= 2 and not re.search(r"并非|不是|不表示|未定义|不代表|记为|记作|表示为|符号为", term):
                yield term, symbol


def _background(c):
    """Exempt only plain source metadata. Never promote a missing record into evidence."""
    claim, quote = _plain(c["claim"]), _plain(c["摘句"])
    if any(r.search(s) for r in (_RESTRICTED, _EXCEPT, _REQUIRE, _DENIAL)
           for s in (claim, quote)):
        return ""
    if _DOCUMENT_GAP.fullmatch(claim):
        if _DOCUMENT_GAP.fullmatch(quote):
            return "gap"
        # One explicit subject can govern a list of missing fields in the same sentence.
        stem = re.match(r"^(.{1,12}?)(?:没有|未)", quote)
        if stem:
            parts = re.split(r"[,、](?:也|并且|且)?",quote.rstrip("。"))
            clauses = [parts[0]]+[stem[1]+x for x in parts[1:]]
            if (len(parts)>1 and all(_DOCUMENT_GAP.fullmatch(t) for t in clauses)
                    and claim.rstrip("。") in clauses):
                return "gap"
    prefix = _RECORD.match(claim)
    if (c["kind"] != "limit" and prefix and claim.rstrip("。") in quote and
            _MEASURED.fullmatch(claim[prefix.end():].rstrip("。"))):
        return "observed"
    return ""


def _restated(c, text):
    """Only omit a redundant fact. A number contained in an applicability rule is not enough."""
    text = text.rstrip("。")
    claim, quote = _plain(c["claim"]), _plain(c["摘句"])
    if any(r.search(t) for r in (_EXCEPT, _REQUIRE, _RESTRICTED, _DENIAL, _MARKER)
           for t in (text, claim, quote)):
        return False
    if not text or text not in claim or text not in quote:
        return False
    if _background(c) == "observed" and text == claim.rstrip("。"):
        return True
    return bool(_MEASURED.fullmatch(text) and
                (claim.rstrip("。") == text or re.search(r"测得|实测|记录|算得|观测|读数", claim)))


def _condition(c):
    claim = _plain(c["claim"])
    if _background(c):
        return
    if c["kind"]=="limit" and re.match(r"^(若|当|一旦|如果|遇到)",claim) and re.search(r"需先|应先|先行|先停|立即|不能只|暂停|优先",claim):
        return "exception"
    if _EXCEPT.search(claim):
        return "exception"
    if c["kind"] == "limit" or _REQUIRE.search(claim):
        return "required"
    if (re.search(r"^(?:当|若|如果|在).{2,45}?(?:时|下|则|,)", claim)
            or re.search(r"^[^,。;]{2,40}(?:时|条件下|工况下|模式下),", claim)):
        return "qualified"


_SAMPLE = re.compile(r"实测|测得|观测到|试算|本次(?:试验|实验|测量|记录|仿真)|历史(?:记录|样本)|该(?:试验|算例)|个例|单个样本")
_HYPOTHESIS = re.compile(r"假设|假定|猜测|推测|推断|按题设|据此推算|暂定|尚待验证")
_COUNTER = re.compile(r"反例|反证样本|不能据此推广|不具代表性")
_RULE = re.compile(r"公式|定义为|规定|定律|判据|阈值|上限|下限|若.{1,60}则|对于任意|对所有|[a-zA-Zα-ωΑ-Ω]\s*[=<>≤≥]")
_GENERAL = re.compile(r"证明(?:所有|任意|每个|总是|一定|必然|普遍|恒)|推(?:出|广至)(?:所有|任意|每个)|建立通则|证明.*(?:均成立|都成立|普遍成立|恒成立)")
_FORMAL = re.compile(r"定义|公式|关系式|实数|变量|记为|记作|满足|判据|倍|之和|之差|平方|大于|小于|等于|[=<>≤≥≠+*/^²³−×÷]|" + _SYMBOL)


def _role(c):
    """Presentation hint only. A paraphrase must not promote a sample to a law."""
    quote = _plain(c["摘句"])
    background = _background(c)
    if background == "gap" or _DOCUMENT_GAP.fullmatch(quote):
        return "gap"
    if _COUNTER.search(quote):
        return "counterexample"
    if _HYPOTHESIS.search(quote) or _HYPOTHESIS.search(c["claim"]):
        return "inference"
    if background == "observed" or _SAMPLE.search(quote):
        return "sample"
    if _condition(c) == "exception":
        return "exception"
    if c["kind"] == "limit":
        return "condition"
    if _RULE.search(quote):
        return "rule"
    return "condition" if _condition(c) else "fact"


_PARAM = r"(?:初始值|初值|起始值|输入值|步长|倍率|系数|增益|采样间距|间距|指数|参数)"
_DOMAIN = r"(?:非零实数|非负实数|正实数|实数|正整数|整数)"
_DOMAIN_FORMS = (re.compile(rf"任意(?P<domain>{_DOMAIN})(?P<param>{_PARAM})"),
                 re.compile(rf"(?P<param>{_PARAM})(?:为|取)(?:任意)?(?P<domain>{_DOMAIN})(?=$|[,.。;、])"))
_GIVEN = re.compile(rf"(?P<param>{_PARAM})(?:从{_SCALAR})?(?:换成|改为|变为|取|为|=)(?P<number>{_SCALAR})(?=$|[,。;?、]|后|时|则|并|再|且|会)")


def _domains(text):
    pairs=set()
    for clause in re.split(r"[,。;]",_plain(text)):
        if re.search(r"并非|不能|不适用|不允许|不取|未证明|不保证|不可|并不|不对|未核|否定|假如|假设|[?？]",clause):
            continue
        for pattern in _DOMAIN_FORMS:
            pairs.update((m["param"],m["domain"]) for m in pattern.finditer(clause))
    return pairs


def _domain_check(q,scope,selected):
    """Only an explicit substitution into an equally explicit, quoted domain."""
    for d in scope.get("domains",[]):
        if d["ref"] not in selected:continue
        for m in _GIVEN.finditer(q):
            if m["param"]!=d["parameter"]:continue
            v=Decimal(m["number"].replace("−","-"))
            domain=d["domain"]
            if ((domain.endswith("整数") and v!=v.to_integral_value())
                    or (domain.startswith("非零") and not v)
                    or (domain.startswith("正") and v<=0)
                    or (domain.startswith("非负") and v<0)):
                yield f"引文 {d['ref']} 的{d['parameter']}须为{domain}，不能直接代入该值。"


def build_scope(citations, active):
    """投影仅含当次引用序号和白名单字段，绝不向模型转交审议条目、原始编号。"""
    index = _index(citations)
    scope = dict(concepts=[], relations=[], statements=[], aliases=[], conditions=[], uses=[])
    conditions = {}
    for n, c in index.items():
        scope["uses"].append(dict(ref=n, role=_role(c)))
        if kind := _condition(c):
            conditions[n] = dict(ref=n, type=kind, text=c["claim"])
        # The reviewed sentence may put the term and symbol in different
        # places. Both must still be present, with an explicit local pairing in the quote.
        pairs = {(term,symbol) for term,symbol in _pairs(c["摘句"])
                 if term in c["claim"] and symbol in re.findall(_SYMBOL,c["claim"])}
        pairs.update(set(_pairs(c["claim"])) & set(_pairs(c["摘句"])))
        for term, symbol in sorted(pairs):
            scope["aliases"].append(dict(term=term, symbol=symbol, ref=n, scope="本条"))
    for kind, row, refs in _grounded(index, active):
        if kind == "别名" and all(row.get(k) for k in ("原词", "对应", "范围")):
            for n in refs:
                scope["aliases"].append(dict(term=row["对应"], symbol=row["原词"], ref=n, scope=row["范围"]))
        if kind not in _FIELDS:
            continue
        target, fields = _FIELDS[kind]
        if any(not isinstance(row.get(k, ""), str) or not row.get(k) and k != "上位" for k in fields):
            continue
        if kind == "说法":
            if row["极性"] not in ("肯定", "否定"):
                continue
            for n in refs:
                if row["极性"]=="肯定" and index[n]["kind"]=="claim":
                    shared=_domains(row["限定"]) & _domains(index[n]["摘句"])
                    for param,domain in sorted(shared):
                        scope.setdefault("domains",[]).append(dict(ref=n,parameter=param,domain=domain))
                # Some approved qualifiers restate the fact (formula or
                # measured result). They are not extra premises to be repeated by the user.
                text=_plain(row["限定"])
                if (index[n]["kind"] == "claim" and text not in _SCOPE_FREE
                        and not _restated(index[n], text)
                        and (re.fullmatch(r"[一-鿿A-Za-z0-9.°%‰/-]{2,24}",text)
                             or re.match(r"^(?:在|当|若|仅|只|条件为|工况为)",text))):
                    conditions.setdefault(n, dict(ref=n, type="qualified", text=row["限定"]))
        scope[target].append(dict(refs=refs, **{key: row.get(k, "") for k, key in fields.items()}))
    scope["conditions"] = list(conditions.values())
    return scope


def _uses(plan):
    selected = set(plan["refs"])
    for step in plan.get("steps", []):
        selected.update(step.get("refs", []))
        for arg in step.get("args", []):
            if isinstance(arg, dict) and arg.get("src") != "q":
                selected.add(arg["src"])
    return selected


def _check_bindings(question, bindings, scope, selected):
    seen = {}
    for b in bindings:
        ref, term, symbol = b["ref"], b["term"], b["symbol"]
        allowed = [a for a in scope["aliases"] if (a["ref"], a["term"], a["symbol"]) == (ref, term, symbol)]
        reviewed = [a for a in allowed if a["scope"] != "本条"]
        if (type(ref) is not int or ref not in selected or not allowed
                or reviewed and not any(a["scope"] in _SCOPE_FREE or _plain(a["scope"]) in question for a in reviewed)):
            yield "变量别称缺少当前引用内的明确定义或超出核准范围。"
        if seen.setdefault(symbol, term) != term:
            yield "同一变量绑定了不同含义。"


def _comparisons(question, steps, index):
    """Only a literal actually consumed as a bound counts. refs describes provenance, not operands."""
    sources = {"q": question, **{n: c["摘句"] for n, c in index.items()}}
    operands = {}
    for step in steps:
        values = []
        for arg in step.get("args", []):
            if isinstance(arg, str):
                values.append(operands.get(arg, (None, False)))
                continue
            try:
                value, unit, refs = _literal(arg, sources)
            except ValueError:
                values.append((None, False))
            else:
                values.append(((refs[0], unit, value) if refs else None, not refs))
        op = step["op"]
        if op in _REVERSE and len(values) == 2:
            for (bound, _), (_, from_q), direction in (
                    (values[1], values[0], op), (values[0], values[1], _REVERSE[op])):
                if bound and from_q:
                    yield (*bound, direction)
        # A conversion carries the original bound. Arbitrary arithmetic does not.
        if "id" in step:
            if op in ("to_Pa", "to_kPa", "to_MPa", "ratio") and len(values) == 1:
                operands[step["id"]] = values[0]
            else:
                operands[step["id"]] = None, any(v[1] for v in values)


def _tested_condition(c, cond, compared):
    text, n = _plain(c["claim"]), c["n"]
    if (cond["type"] not in ("required", "qualified") or cond["text"] != c["claim"]
            or _REQUIRE.search(text) or _EXCEPT.search(text)):
        return False
    # A bound in the consequent does not discharge an earlier operating condition.
    rules = set(_rules(c["claim"]))
    if (not rules or not rules.issubset(set(_rules(c["摘句"])))
            or not any(_rules(re.split(r"[,;。]", text)[0]))):
        return False
    return all((n, unit, value, op) in compared
               for _, unit, _, sides in rules for op, value in sides)


def _affirmed(text, phrase):
    for m in re.finditer(re.escape(phrase), text):
        prefix = text[max(0, m.start()-12):m.start()]
        if not _NEGATED.search(prefix) or _UNRESOLVED.search(prefix):
            return True
    return False


_OBSERVED_VALUE = re.compile(rf"(?<![0-9.]){_SCALAR}(?:{_UNIT})(?![A-Za-z0-9/])")
_PAST = re.compile(r"原(?:来|始|有|先|试验|实验|模型|记录|算例|工况|数据|报告)|上次|之前|当时|此前|过往|会上|历史")
_PRESCRIPTIVE = re.compile(r"变更|调至|应|需|须|要保持|保持在|设定为|前提|不得|必须|不能|才|若|如果|条件|要求|限于|仅|禁止|允许|时[,。]|范围|则|不应|适用|方可")


def _record_input(question, c, plan):
    """A historic measurement can be used as an operand, never as a waiver of a limit."""
    if c['kind'] != 'limit' or not _PAST.search(question):
        return False
    claim,quote=_plain(c["claim"]),_plain(c["摘句"])
    if (not re.search(r"试验|实验|样本|观测|仿真|算例|原记录|实测",claim)
            or any(p.search(t) for p in (_EXCEPT,_DENIAL,_RESTRICTED,_PRESCRIPTIVE,_MARKER)
                   for t in (quote,claim))):
        return False
    values=set(_OBSERVED_VALUE.findall(quote)) & set(_OBSERVED_VALUE.findall(claim))
    if not values:return False
    return any(isinstance(arg,dict) and arg.get("src")==c['n'] and
               bool(values.intersection(_OBSERVED_VALUE.findall(_plain(arg.get("text","")))))
               for step in plan.get("steps",[]) for arg in step.get("args",[]))


def _record_summary(question, text, c, index, relevant):
    """Check a qualified measurement against its signed source group, not user repetition."""
    if c["kind"]!="claim" or not _PAST.search(question):return False
    claim=_plain(c["claim"])
    if any(p.search(t) for p in (_EXCEPT,_DENIAL,_RESTRICTED,_PRESCRIPTIVE,_MARKER)
           for t in (text,claim)):return False
    values=_OBSERVED_VALUE.findall(text)
    if len(values)!=1 or not text.endswith(values[0]) or not re.search(r"(?:测得|实测|为|读数|记录|是|得)"+re.escape(values[0]),claim):
        return False
    group=[_plain(index[n]["摘句"]) for n in relevant
           if index[n]["id"]==c["id"] and index[n]["kind"]=="claim"]
    if any(p.search(t) for p in (_EXCEPT,_DENIAL,_RESTRICTED,_PRESCRIPTIVE) for t in group):
        return False
    # The physical quantity must be named next to the value in all three representations.
    label=text[:-len(values[0])][-2:]
    # Keep every named character of the qualifier in order, including the object.
    symbols=iter(claim)
    return (len(label)==2 and label in claim and all(ch in symbols for ch in text) and
            any(re.search(re.escape(label)+r"(?:为|是|测得|记录为|实测为)?"+re.escape(values[0]),s) for s in group))


def _conditions(question, plan, scope, index, relevant):
    checks = {}
    for check in plan.get("conditions", []):
        n, state, quote = check["ref"], check["state"], check["quote"]
        if (type(n) is not int or n not in index or n in checks or not isinstance(quote, str)
                or state not in ("met", "excluded", "unknown", "context") or quote not in question
                or state in ("met", "excluded") and not quote.strip()):
            yield "条件缺少题设逐字摘录、引用无效或标注重复。"
        checks[n] = check
    if plan["mode"] != "apply":
        return
    compared = set(_comparisons(question, plan.get("steps", []), index)) if any(
        c.get("state") == "context" for c in checks.values()) else set()
    for cond in scope["conditions"]:
        n, kind = cond["ref"], cond["type"]
        if n not in relevant:
            continue
        check = checks.get(n, {})
        state = check.get("state")
        if state == "context" and kind == "required" and _record_input(question,index[n],plan):
            continue
        if state == "context" and _tested_condition(index[n], cond, compared):
            continue
        if state != ("excluded" if kind == "exception" else "met"):
            yield f"引文 {n} 的例外尚未排除或必要条件未核实。"
            continue
        q, quote, text = map(_plain, (question, check["quote"], cond["text"]))
        if not quote or (state == "met" and re.search(r"(?:非|不满足|并非|不是|未达到|不含)" + re.escape(quote), q)):
            yield f"引文 {n} 的条件摘录省略了否定或缺少内容。"
        required = re.search(r"(?:仅限于?|只限于?|仅适用于|只适用于|仅在|限于)([^,;。]{2,25})", text)
        if required and state in ("met", "excluded"):
            name = re.split(r"时|才|适用|有效|可用|使用", required[1])[0].rstrip("。")
            # A single sentence may express both an inclusion and an exclusion.
            # Multi-part conditions also need the independent semantic review.
            if (re.fullmatch(r"[一-鿿A-Za-z0-9.-]{2,18}", name)
                    and (state == "met" or not re.search(r"和|且|与|或|及|以及", name))
                    and (name not in quote or re.search(r"(?:并非|非|未|不是|不含|不属于|不满足)" + re.escape(name), q))):
                yield f"引文 {n} 的必要条件与题设不符。"
        head = re.split(r"[,;。]", text)[0]
        if kind == "qualified" and not _record_summary(q,text,index[n],index,relevant):
            head = re.sub(r"^(?:当|若|在|如果)|(?:时|条件下|工况下)$", "", head)
            if re.fullmatch(r"[一-鿿A-Za-z0-9.°%‰/-]{2,24}", head) and head not in quote and head not in q:
                yield f"引文 {n} 的限定对象或工况没有在题设中核实。"
        if kind == "exception":
            exclusion=re.search(r"不适用于?([^。;,]+)",text)
            if exclusion and (_affirmed(q, exclusion[1]) or _affirmed(quote, exclusion[1])):
                yield f"题设包含引文 {n} 明确排除的对象。"
            trigger = re.split(r"时|则|,|不适用|不得|除外|禁止|失效|无效", text)[0].lstrip("当若在").removeprefix("如果")
            if (len(trigger) >= 2 and not (exclusion and required and _REQUIRE.search(trigger))
                    and (_affirmed(q, trigger) or _affirmed(quote, trigger))):
                yield f"题设触及引文 {n} 的例外，不能套用。"


def _applicable(question, scope, index, selected, relevant):
    q = _plain(question)
    yield from _domain_check(q,scope,selected)
    changes = _INPUT_CHANGE.sub("", _UNIT_CHANGE.sub("", q))
    for d in scope.get("domains",[]):
        if d["ref"] in selected:
            changes=_GIVEN.sub(lambda m:"" if m["param"]==d["parameter"] else m[0],changes)
    if _TARGET_CHANGE.search(changes) or _CHANGED.search(changes):
        yield "对象变化需要单独依据，当前只可对照。"
    markers = set(_MARKER.findall(q))
    owners = {index[n]["id"]: set() for n in relevant if index[n]["kind"] == "claim"}
    negative = {n for st in scope["statements"] if st["polarity"] == "否定" for n in st["refs"]}
    for n in relevant:
        c = index[n]
        if c["id"] not in owners:
            yield "限制和解释不能单独作为主张。"
            continue
        if c["kind"] == "claim":
            owners[c["id"]].update(_MARKER.findall(_plain(c["claim"])))
            if _DENIAL.search(c["claim"]) or _background(c) == "gap":
                yield "否定或未核实的主张不能作为肯定应用依据。"
        if c["kind"] == "limit" and n not in negative:
            for clause in re.split(r"[,;。]|但是|但", _plain(c["claim"])):
                if not (_EXCEPT.search(clause) or _DENIAL.search(clause) or re.search(r"排除|除外|不含|不适合", clause)):
                    owners[c["id"]].update(_MARKER.findall(clause))
    named = [v for v in owners.values() if v]
    if any(not v <= markers for v in named) or named and not set.intersection(*named):
        yield "所引判断的对象、版本或条件与题设不一致。"
    if markers and not markers <= set().union(*named):
        yield "所问对象或版本缺少同一对象的已核主张。"
    qualified = defaultdict(set)
    for st in scope["statements"]:
        if not relevant.intersection(st["refs"]):
            continue
        if st["polarity"] == "否定" and any(index[n]["kind"] == "claim" for n in st["refs"]):
            yield "已核说法为否定，不能据此正向应用。"
        if any(index[n]["kind"] == "claim" for n in st["refs"]):
            key = st["subject"], st["relation"], st["object"]
            qualified[key].add(_plain(st["qualifier"]))
        if st["subject"] != st["object"] and _plain(st["object"] + st["relation"] + st["subject"]) in q:
            yield "题设反转了已核关系方向。"
    if any(len(values) > 1 for values in qualified.values()):
        yield "同一关系的不同限定不能合成一项应用。"
    for rel in scope["relations"]:
        if (selected.intersection(rel["refs"]) and rel["start"] != rel["end"]
                and _plain(rel["end"] + rel["name"] + rel["start"]) in q):
            yield "题设与获准关系的起点、终点相反。"


def _step_scope(refs, index, scope):
    """Inspect the premises of a single derivation, including transitively used quotes."""
    qualified = defaultdict(set)
    for st in scope["statements"]:
        if refs.intersection(st["refs"]):
            key = st["subject"], st["relation"], st["object"]
            qualified[key].add((_plain(st["qualifier"]), st["polarity"]))
    if any(len(values) > 1 for values in qualified.values()):
        yield "同一步合用了同一说法的不同限定或极性，请拆开对照。"
    owners = defaultdict(set)
    for n in refs:
        c = index[n]
        if _background(c) == "gap" or _DOCUMENT_GAP.fullmatch(_plain(c["摘句"])):
            yield f"引文 {n} 只说明资料缺失，不能作为推导前提。"
        if c["kind"] == "claim":
            owners[c["id"]].update(_MARKER.findall(_plain(c["claim"])))
    named = [v for v in owners.values() if v]
    if named and not set.intersection(*named):
        yield "同一步合用了对象或版本互不一致的主张，请分开核对。"


def _derivations(plan, index, scope):
    """Rebuild the support of each step. A prior goal alone supplies no evidence."""
    prior, allowed, context = [], set(plan["refs"]), set()
    goals = plan.get("goals", [])
    for i, step in enumerate(plan.get("route", []), 1):
        via, depends = step["via"], step["depends"]
        if (via not in ("quote", "deduce", "compute", "contrast", "gap")
                or not all(type(d) is int and 0 < d < i for d in depends)
                or not all(type(n) is int and n in allowed for n in step["refs"])):
            yield f"第 {i} 步的依据或依赖无效。"
            return
        support = set(step["refs"])
        for d in depends:
            support.update(prior[d-1])
        if via in ("contrast", "gap") or context.intersection(depends):
            context.add(i)
        if via in ("deduce", "compute"):
            if i in context:
                yield f"第 {i} 步不能把对照或缺口当作已知前提。"
            yield from _step_scope(support, index, scope)
            g = step["goal"]
            if type(g) is not int or not 1 <= g <= len(goals):
                yield f"第 {i} 步未对应有效目标。"
                return
            goal = _plain(goals[g-1])
            if (_GENERAL.search(goal) and not re.search(r"是否|能否|不能|无法|反驳|否定|反例|不成立", goal)
                    and support and all(_role(index[n]) in ("sample", "counterexample", "inference")
                                        for n in support)):
                yield f"第 {i} 步仅有样本、反例或假设，缺少推广到通则的独立依据。"
        prior.append(support)
    for proof in plan.get("proofs", []):
        if not all(type(n) is int and n in allowed for n in proof["refs"]):
            yield "符号推导超出计划内引文。"
            return
        refs = set(proof["refs"])
        yield from _step_scope(refs, index, scope)
        if not any(index[n]["kind"] != "explanation" and _FORMAL.search(index[n]["摘句"])
                   and _role(index[n]) not in ("gap", "counterexample", "sample") for n in refs):
            yield "符号推导缺少原件中的变量定义、公式或关系，不能仅凭样本或解释证明。"


def check_scope(question, citations, active, plan):
    """在计算之前重建约束。数值运算及最终自然语言蕴涵另行验证。"""
    try:
        index = _index(citations)
        selected = _uses(plan)
        mode = plan["mode"]
        if (mode not in ("apply", "explain", "contrast", "clarify", "missing")
                or not all(type(n) is int and n in index for n in selected)
                or mode == "apply" and not selected or mode != "apply" and plan.get("steps")):
            return dict(ok=False, reasons=["引用无效、缺少主张或只读模式包含计算。"])
        scope = build_scope(citations, active)
        owners = {index[n]["id"] for n in selected}
        relevant = {n for n, c in index.items() if c["id"] in owners}
        reasons = list(_check_bindings(_plain(question), plan.get("bindings", []), scope, selected))
        reasons.extend(_derivations(plan, index, scope))
        reasons.extend(_conditions(question, plan, scope, index, relevant))
        if mode == "apply":
            if any(_background(index[n]) == "gap" for n in _uses(dict(refs=[], steps=plan.get("steps", [])))):
                reasons.append("未记载的事项不能作为计算依据。")
            reasons.extend(_applicable(question, scope, index, selected, relevant))
        return dict(ok=not reasons, reasons=list(dict.fromkeys(reasons)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return dict(ok=False, reasons=["无法核对引用或计划结构。"])
