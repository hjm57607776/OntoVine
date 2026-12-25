"""Compare a stated input with a cited bound. Never evaluate model expressions.

The comparator only judges explicit inequalities. The answering model and an
independent reader still have to check the object, exceptions and consequence.
Neither a question nor a comparison is an approved observation.
"""
from decimal import Decimal, localcontext
from operator import gt, ge, lt, le
import re
import unicodedata


# Equivalent spellings, never implicit scale conversions.
_ALIASES = {
    "帕斯卡":"Pa","帕":"Pa","千帕":"kPa","兆帕":"MPa","吉帕":"GPa",
    "摄氏度":"°C","开尔文":"K","毫秒":"ms","秒":"s","分钟":"min","小时":"h",
    "毫米":"mm","厘米":"cm","米":"m","千米":"km","公里":"km","微米":"μm",
    "千克":"kg","毫克":"mg","克":"g","牛顿":"N","千牛":"kN","焦耳":"J",
    "伏特":"V","毫伏":"mV","安培":"A","毫安":"mA","瓦特":"W","千瓦":"kW",
    "赫兹":"Hz","千赫兹":"kHz","兆赫兹":"MHz","分贝":"dB",
    "米每秒":"m/s","米/秒":"m/s","升每分钟":"L/min","升/分钟":"L/min",
    "千克每秒":"kg/s","千克/秒":"kg/s","升每秒":"L/s","升/秒":"L/s",
    "转每分钟":"rpm","转/分钟":"rpm","转/分":"rpm"
}
def _unit(value):
    return _ALIASES.get(value,value or "")

_UNITS = ("m/s²", "m/s", "mm/s", "km/h", "rad/s", "kg/s", "L/s", "L/min",
          "kPa", "MPa", "Pa", "mbar", "bar", "kHz", "MHz", "Hz", "rpm",
          "°C", "摄氏度", "K", "%", "‰", "°", "dB", "V", "A", "mm", "cm",
          "km", "m", "kg", "mg", "g", "ms", "s", "min", "h", "小时", "分钟",
          "毫秒", "秒", "毫米", "厘米", "米", "次", "个", "天")
_SYMBOL = {"<":lt, "<=":le, ">":gt, ">=":ge}
_OPS = {
    "<=": ("不大于","不得大于","不高于","不得高于","小于等于","小于或等于",
           "不能超过","不得超过","不超过","至多","低于或等于","等于或低于","≤","<="),
    ">=": ("不小于","不得小于","不低于","不得低于","大于等于","大于或等于",
           "不少于","至少","高于或等于","等于或高于","达到或超过","达到或高于","达到或大于","≥",">="),
    "<": ("严格小于","小于","低于","少于","未达到","<"),
    ">": ("严格大于","大于","高于","超过","超出",">")
}
_OP = {label:op for op,labels in _OPS.items() for label in labels}
def _plain(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC",text.replace("²","^2"))).replace("−","-")

def _either(words):
    return "|".join(re.escape(x) for x in sorted(words,key=len,reverse=True))

_UNIT = _either({_plain(x) for x in (*_UNITS,*_ALIASES,*_ALIASES.values())})
_NUM = r"(?P<number>[+-]?(?:[0-9]{1,20}(?:\.[0-9]{1,20})?|\.[0-9]{1,20}))"
_VALUE = _NUM + r"(?P<unit>" + _UNIT + r")?(?![a-zA-Z0-9./^+*×~～至±%°‰-])"
_RULE = re.compile(r"(?P<op>"+_either(_OP)+r")(?:(?:本|该)?[\u4e00-\u9fff]{0,8}(?:规定|要求|设定)的?)?(?P<pm>±)?"+_VALUE)
_GIVEN = re.compile(r"(?P<link>等于|测得为|测得|为|是|取值|取|达到|=|:)?"+_VALUE)
_ID = re.compile(r"[A-Za-zΑ-Ωα-ω][A-Za-z0-9_Α-Ωα-ω]*")
_EXPR = r"(?:[A-Za-zΑ-Ωα-ω][A-Za-z0-9_Α-Ωα-ω]*|[一-鿿]{2,18})"
_SUBJECT = rf"(?P<subject>\|{_EXPR}\||{_EXPR})"
_LEFT = _NUM.replace("number","start") + rf"(?P<startunit>{_UNIT})?"
_CHAIN = re.compile(
    r"(?<![A-Za-zΑ-Ωα-ω0-9.±=*/+^~-])"+_LEFT+r"(?P<lo><=|>=|[<>≤≥])"
    +_SUBJECT+r"(?P<hi><=|>=|[<>≤≥])"+_VALUE)
_MEMBER = re.compile(
    r"(?P<member>∈|属于|位于|落在|处于|在)(?:区间|范围)?(?P<lo>[\[(])"
    +_LEFT+r"[,、]"+_NUM+r"(?P<lastunit>"+_UNIT+r")?(?P<hi>[\])])(?P<unit>"+_UNIT+r")?")
_REVERSE = {"<":">","<=":">=",">":"<",">=":"<="}
_CLAUSE = re.compile(r"[，,。;；:、!?！？()（）]|假如|假设|假定|如果|若|当|仅当|只要|只有|每当|要求|规定|约定|测得|"
                     r"已知|本次|当前|实际|给定|实测|取值|取|之后|以后|变化后|后的|后|任一点的?|各点的?|以及|且|并且|或|和|的")
_FACT = re.compile(r"按题设|题设(?:中|的)?|按所给|按给定|以题中|假设|若按|按提问|题中给")
_UNCERTAIN = re.compile(r"并非|不(?:是|为|足|到)|未达|近似为|大概|接近|约为?|至少|最多|超过|高于|低于|大于|小于|[><≤≥≈~±=+*/×÷\\^]")
_RANGE = re.compile(r",?(?:到|或|或者|至|、|和|与|以及|还是|[~～±,])(?:另一个|分别|同为|为)?[+-]?[.0-9]")
_AMBIGUOUS = re.compile(r"^(?:数值|条件|阈值|上限|下限|参数|值|读数|本次|样品|记录|设定|题设|假定|假设|结果|合格|算例|工况)$")


def _label(prefix):
    bars = re.search(r"\|([^|]{1,28})\|$",prefix)
    if bars:
        return bars[1],True
    absolute = re.search(r"([\u4e00-\u9fffA-Za-z_α-ωΑ-Ω]{1,20}?)(?:的)?绝对值$",prefix)
    if absolute:
        prefix=prefix.removesuffix("绝对值").removesuffix("的")
    name=_CLAUSE.split(prefix)[-1].strip()
    name=re.sub(r"^(?:当|在|将|设定|设为|设|把|本轮|该项|该次|该|其中|其|示值|任一|检测到|测量|检查|给出的|的)","",name)
    name=name.removesuffix("需").removesuffix("应").removesuffix("须")
    if re.search(r"[\u4e00-\u9fff]",name):
        ident=re.search(r"[A-Za-zΑ-Ωα-ω][A-Za-z0-9_Α-Ωα-ω]*$",name)
        if ident:
            name=ident[0]
        else:
            name=re.split(r"[^一-鿿]",name)[-1]
    return name,bool(absolute)


def _usable(name):
    return bool(_ID.fullmatch(name) or (re.fullmatch(r"[一-鿿]{2,18}",name) and not _AMBIGUOUS.fullmatch(name)))


def _unclear_tail(match,text):
    tail=text[match.end():]
    # An unrecognised unit or a second value cannot be silently dropped.
    return (_RANGE.match(tail) or re.match(r"左右|上下|以上|以下|以内|以外|或更|[<>≤≥]",tail)
            or (not match["unit"] and tail and not re.match(
                r"[,。;!?:)、，]|时|中|且|或|与|和|则|即|才|的|就|下|都|为|是否|能否|可否|会|再|后|要|需|有|应|满足|算|还是|能|可|吗|呢|了",tail)))


def _bounds(first,second):
    """Normalise to a lower bound followed by an upper bound. Reject empty intervals."""
    if first[0].startswith("<"):
        first,second=second,first
    if not first[0].startswith(">") or not second[0].startswith("<"):
        return ()
    if first[1]>second[1] or (first[1]==second[1] and (first[0]==">" or second[0]=="<")):
        return ()
    return first,second


def _intervals(text):
    # Both endpoints belong to the same written condition. Never join nearby facts.
    for m in _CHAIN.finditer(text):
        if _unclear_tail(m,text) or _unit(m["startunit"])!=_unit(m["unit"]):
            continue
        subject=m["subject"]
        name=subject.strip("|")
        sides=_bounds((_REVERSE[_OP[m["lo"]]],Decimal(m["start"])),
                      (_OP[m["hi"]],Decimal(m["number"])))
        if sides and _usable(name):
            yield name,_unit(m["unit"]),name!=subject,sides
    for m in _MEMBER.finditer(text):
        name,absolute=_label(text[:m.start()])
        left=_unit(m["startunit"]) or _unit(m["unit"])
        right=_unit(m["lastunit"]) or _unit(m["unit"])
        if (not _usable(name) or left!=right or m["unit"] and left!=_unit(m["unit"])
                or _unclear_tail(m,text)):
            continue
        sides=_bounds((">=" if m["lo"]=="[" else ">", Decimal(m["start"])),
                      ("<=" if m["hi"]=="]" else "<", Decimal(m["number"])))
        if sides:
            yield name,left,absolute,sides


def _rules(text):
    text=_plain(text)
    yield from _intervals(text)
    rules=list(_RULE.finditer(text))
    consumed=set()
    for i,m in enumerate(rules):
        if i in consumed:
            continue
        prefix=text[:m.start()]
        # A second comparator in a chain must not turn into a standalone bound.
        if re.search(r"并非$|不是$|未$|不能$|不得$|不$|难以$|约$|大约$|[<>≤≥=]$",prefix) or re.search(
                r"[<>≤≥]=?[^,。;!?且和或<>≤≥]{1,32}$",prefix):
            continue
        label,absolute=_label(prefix)
        if not _usable(label) or _unclear_tail(m,text):
            continue
        threshold=m["number"]
        absolute=absolute or bool(m["pm"])
        if absolute and Decimal(threshold)<0:
            continue
        sides=((_OP[m["op"]],Decimal(threshold)),)
        if i+1<len(rules):
            other=rules[i+1]
            join=text[m.end():other.start()]
            connector=re.fullmatch(r",?(且|并且|同时|并|又|或|或者)(.*)",join)
            if connector and (not connector[2] or _label(connector[2])[0]==label):
                consumed.add(i+1)
                if (connector[1] in ("或","或者") or _unclear_tail(other,text)
                        or _unit(other["unit"])!=_unit(m["unit"]) or m["pm"] or other["pm"]):
                    continue
                sides=_bounds(sides[0],(_OP[other["op"]],Decimal(other["number"])))
                if not sides:
                    continue
        yield label,_unit(m["unit"]),absolute,sides


def _values(question):
    question=_plain(question)
    for m in _GIVEN.finditer(question):
        prefix=question[:m.start()]
        if not prefix or (re.search(r"[a-zA-Z0-9./^~-]$",prefix) and not m["link"]):
            continue
        if (re.search(r"[±<>≤≥≈~\d./^=+-]$",prefix)
                or _UNCERTAIN.search(re.split(r"[,。;!?、]|或|和|与|且|还是|以及",prefix)[-1][-6:])
                or _unclear_tail(m,question)):
            continue
        # A final reading may be introduced by a change verb. Do not turn
        # "from A to B" or a negated change into a single stated reading.
        segment=re.split(r"[,。;!?]",prefix)[-1]
        end=re.search(r"(?:逐渐|缓慢)?(?:升至|降至|升到|降到|增至|达到)$",segment)
        if end and not m["link"] and not re.search(r"\d|从|由|不|未|没|将|曾|预计",segment):
            prefix=prefix[:-len(end[0])]
        label,absolute=_label(prefix)
        if (not _usable(label) or (not m["unit"] and not m["link"]) or
                (absolute and Decimal(m["number"])<0)):
            continue
        yield label,_unit(m["unit"]),absolute,Decimal(m["number"])


_PAIR = re.compile(r"分别(?:取值为|测得为?|为|是|取|等于|:)" + _LEFT
                   + r"(?:和|与|及|、)" + _VALUE)
_DIFFERENCE = re.compile(r"(?:绝对差值?|差值?的?绝对值)(?:必须|应当|应|须|需)?")
_MULTIPLE = re.compile(r"和|与|及|或|、|分别|各自|[+*/×÷±~≈<>≤≥]|到|至|不|非|未|无需|无须")


def _metric(prefix):
    # A coordinated list of subjects may stand for two different quantities.
    clause=re.split(r"[,。;!?:]",prefix)[-1]
    clause=re.sub(r"^(?:若|当|如果)?(?:比较|对比|对于|关于|考察|检查|针对|指标为|指标是|对)","",clause)
    # An explicit common noun after two object identifiers is unambiguous.
    clause=re.sub(r"^(?:若|当|如果)?[A-Za-z甲乙丙丁](点|组|处|次)?[和与、]"
                  r"[A-Za-z甲乙丙丁](?:\1)?的","",clause)
    if _MULTIPLE.search(clause) or _UNCERTAIN.search(clause):
        return None
    if "的" in clause and not re.match(r"^(?:若|当|如果|设|已知|要求|规定)?(?:两|二|这两|该两|各)",clause):
        return None  # Do not reduce two different qualified quantities to their shared suffix.
    name,absolute=_label(clause.removesuffix("时"))
    name=re.sub(r"^两(?:个)?(?:点|次|组|处|者|项|套|种|个)(?:之间|间)?","",name)
    if (absolute or not _usable(name) or re.search(r"绝对差|差值|两者|二者",name)
            or name in ("估计值","测量值","实测值","计算值","平均值","变化率","输出值","指标")):
        return None
    return name


def _pair(question):
    text=_plain(question)
    m=_PAIR.search(text)
    if not m or len(re.findall(r"[0-9]+(?:\.[0-9]+)?",text))!=2:
        return None
    unit=_unit(m["unit"])
    if ((m["startunit"] and _unit(m["startunit"])!=unit) or _unclear_tail(m,text)
            or not re.match(r"$|[,。;!?]|时|则|是否|能否|可否|算|吗|呢|能|可以|符合|满足",text[m.end():])):
        return None
    name=_metric(text[:m.start()])
    if not name or (name.startswith("无量纲") and unit):
        return None
    return name,unit,m["start"],m["number"],text[:m.end()]


def _difference_bound(text):
    text=_plain(text)
    markers=list(_DIFFERENCE.finditer(text))
    if len(markers)!=1:
        return None
    marker=markers[0]
    m=_RULE.match(text,marker.end())
    if (not m or m["pm"] or Decimal(m["number"])<0 or _unclear_tail(m,text)
            or _RULE.search(text,m.end()) or re.match(r"每|平方|立方|·|或",text[m.end():])):
        return None
    prefix=text[:marker.start()].removesuffix("的").removesuffix("之间")
    context,_,clause=re.split(r"[。;!?]",prefix)[-1].rpartition(",")
    if re.fullmatch(r"(?:若|当|如果|要求|规定)?(?:其|(?:两者|二者)间?)?",clause):
        # Only a directly adjacent topic may supply an omitted subject.
        name=_metric(context) if context else ""
        if name is None:
            return None
    else:
        name=_metric(prefix)
        if not name:
            return None
    return name,_unit(m["unit"]),_OP[m["op"]],Decimal(m["number"])


def _difference_steps(pair,citations):
    name,unit,left,right,source=pair
    bounds={}
    for c in citations:
        if c.get("kind") not in ("claim","limit") or not c.get("摘句"):
            continue
        claim=_difference_bound(c["claim"])
        quote=_difference_bound(c["摘句"])
        if not claim or not quote or name not in (claim[0],quote[0]):
            continue
        if (claim[0] not in ("",name) or quote[0] not in ("",name)
                or claim[1:]!=quote[1:] or claim[1]!=unit):
            return []
        bounds.setdefault(claim[2:],[]).append(c["n"])
    if len(bounds)!=1:
        return []
    (op,threshold),refs=next(iter(bounds.items()))
    # Each literal permits 20 integer and 20 fractional digits, plus a carry.
    with localcontext() as ctx:
        ctx.prec=41
        value=(Decimal(left)-Decimal(right)).copy_abs()
    given=format(value,"f")
    return [dict(quantity=name+"绝对差",given=given,unit=unit,absolute=True,
                 operator=op,threshold=format(threshold,"f"),
                 satisfied=_SYMBOL[op](value,threshold),refs=refs,
                 operation="absolute_difference",source=source,
                 inputs=[dict(value=v,unit=unit,source="question") for v in (left,right)],
                 expression=f"|{left}{unit} - ({right}{unit})| = {given}{unit}")]


def comparisons(question,citations):
    """Require the same comparison in both a reviewed statement and an original quote."""
    pair=_pair(question)
    if pair:
        return _difference_steps(pair,citations)
    inputs={}
    for name,unit,absolute,x in _values(question):
        inputs.setdefault(name,set()).add((unit,absolute,x))
    if not inputs:
        return []
    by_name={}
    for c in citations:
        if c.get("kind") not in ("claim","limit") or not c.get("摘句"):
            continue
        for rule in set(_rules(c["claim"])) & set(_rules(c["摘句"])):
            name=rule[0]
            if name in inputs:
                by_name.setdefault(name,{}).setdefault(rule,[]).append(c["n"])
    matched=[]
    for name,rules in by_name.items():
        if len(inputs[name])!=1 or len(rules)!=1:
            continue
        (label,unit,absolute,sides),refs=next(iter(rules.items()))
        input_unit,magnitude,value=next(iter(inputs[name]))
        if unit!=input_unit or (magnitude and not absolute):
            continue
        x=value.copy_abs() if absolute else value
        for op,n in sides:
            matched.append(dict(quantity=label,given=format(value,'f'),unit=unit,
                                absolute=absolute,operator=op,threshold=format(n,'f'),
                                satisfied=_SYMBOL[op](x,n),refs=refs))
    return matched


def cited_inputs(text,refs,steps):
    """Only the exact signed value with its unit, marked as a premise, can supplement quotes."""
    normalized=_plain(text)
    if not _FACT.search(normalized):
        return []
    selected=[]
    for step in steps:
        if not set(step["refs"]).intersection(refs):
            continue
        if step.get("operation")=="absolute_difference":
            formula=re.escape(_plain(step["expression"]))
            if (normalized.startswith("按题设") and set(step["refs"])<=set(refs)
                    and re.search(formula+r"(?![0-9.A-Za-z%°‰/×^])",normalized)):
                selected.append(step)
            continue
        if any(_unit(m["unit"])==step["unit"]
               and Decimal(m["number"])==Decimal(step["given"])
               and (m.start()==0 or normalized[m.start()-1] not in "0123456789.-+±")
               for m in re.finditer(_VALUE,normalized)):
            selected.append(step)
    return selected
