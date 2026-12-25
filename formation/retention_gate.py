"""复核交接前，检查初稿里有直接引文支持的具体细节。只暂缓，不回填。"""
import re
import unicodedata
from .knowledge_history import personal

_AMOUNT = re.compile(
    r"(?<![\d.])[-+−]?\d+(?:\.\d+)*(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:%|°C|°|MPa|kPa|Pa|kg|mg|g|km|cm|mm|mL|L|ms|m/s|m|Hz|s|h|"
    r"天|秒|分钟|小时|次|项|组|步|份|倍|版|周|月|年)(?![a-zA-Z]))?"
    r"|[一二三四五六七八九十百千万两]+(?:次|组|项|步|小时|分钟|秒|天|周|月|年)")
_BOUNDARY = re.compile(
    r"仅限|不适用|不得|不能|不允许|除非|未验证|尚未|无滑移|非稳态|稳态|层流|湍流|充分发展"
    r"|至少|至多|大于|小于|不低于|不超过|每天|每次|每周|每月|每年|定期|本地"
    r"|\b(?:daily|regular(?:ly)?|hourly|weekly|yearly|monthly|only|unless|except|before|after|without)\b",re.I)
_CORRECTION = re.compile(r"更正|勘误|作废|误写|修订为|改为|原为|错误值|\b(?:corrected|superseded|erratum)\b",re.I)
_STEP = re.compile(r"(?:首先|先|再|接着|然后|最后|第[一二三四五六七八九十\d]+步)[,:，：]?"
                   r"(.{2,24}?)(?=再|然后|接着|最后|[,，。；;、\n]|$)")
_NAME = re.compile(r"(?:仅限|适用于|范围为)([\u4e00-\u9fff]{2,14}?)(?:地区|省|市|区域|工况|模式|环境|设备|用户|记录|版本)")
_IF = re.compile(r"(?:仅当|若|只有|必须在|仅限)([^,。;\n]{2,20}?)(?:条件下|情况下|后才|时才|方可|时[,，])")
_GROUP = re.compile(r"(?:包括|包含|依次为|分别为|输出|采集|记录|需要|提供|采用|如下|[：:])\s*([^。；;\n]{3,150})")
_ORDERED = re.compile(r"(?:^|\n)\s*(?:[-*•]|\d+[、.)])\s*([^\n。；;]{2,28})(?=[\n。；;]|$)")
_BARE = re.compile(r"[\u4e00-\u9fff]{2,16}(?:、[\u4e00-\u9fff]{2,16})+")
_SPACE = re.compile(r"\s+")
# An isolated source heading is provenance, not a measurement. Do not mask
# arbitrary alphanumeric tokens (Re2300, v2.2, or a condition naming a batch).
_SOURCE_LABEL = re.compile(
    r"(?m)^[ \t]*(?:研究笔记|试验记录|实验记录|技术报告|研究报告|技术手册|"
    r"参考文献|文献|资料|材料|原件|文件|文档|论文|报告|笔记|"
    r"(?i:research note|source|document|paper|reference|report))"
    r"[ \t]*(?:编号|号|(?i:id|no\.?))?[ \t]*[:#]?[ \t]*"
    r"(?:(?!(?i:v|ver|rev|re|ma|fr|pr|nu|st|cfl)\d)[A-Za-z]{1,12}[-_]?)?\d+"
    r"(?:[-_][A-Za-z0-9]+)*[ \t]*(?:初稿|草稿|终稿|修订稿|定稿|(?i:draft|final))?"
    r"[ \t]*(?=。|[;:]|\.(?!\d)|$)")


def _normal(text):
    text = unicodedata.normalize('NFKC',text)
    return (text.replace('每日','每天').replace('每星期','每周').replace('每月一次','每月')
            .replace('仅适用于','仅限').replace('仅适用','仅限').replace('只允许','仅限')
            .replace('仅在','仅限').replace('只在','仅限').replace('仅对','仅限')
            .replace('只对','仅限').replace('本机','本地').replace('不高于','不超过'))


def _cues(text):
    text = _SOURCE_LABEL.sub('', _normal(text))
    for m in _AMOUNT.finditer(text):
        yield '数值', _SPACE.sub('',m[0]).replace('−','-')
    for m in _BOUNDARY.finditer(text):
        yield '限定',m[0].casefold()
    for pattern,kind in ((_STEP,'步骤'),(_ORDERED,'条目'),(_NAME,'对象'),(_IF,'条件')):
        for m in pattern.finditer(text):
            value = m[1].strip()
            if value:yield kind,value
    # Treat explicit enumerations as items. Never infer a relation from co-occurrence.
    groups=[m[1] for m in _GROUP.finditer(text)]
    if not groups:
        groups=[m[0] for m in _BARE.finditer(text)]
    for body in groups:
        if '、' not in body and ',' not in body:continue
        if '、' in body:
            body=re.split('[,，]',body)[0]
            items=re.split(r"、|以及|(?:和|及|与|或)(?=[^、]+$)",body)
        else:
            if not re.search(r"[A-Za-z]",body):continue
            items=re.split(r",|\b(?:and|or)\b",body)
        for term in items:
            term=term.strip(' .')
            if len(term) in range(2,29):yield '清单',term


def _supported(stage):
    if not stage or stage.get("整份挂起"):return
    messages={r["消息号"]:r for r in stage["原始消息"]["本轮消息"]}
    for check in stage["逐条"]:
        if check["处理"]!="待复核" or check["疑点"]:continue
        n=check["序号"]
        if not 1<=n<=len(stage["原始返回"]["候选"]):continue
        item=stage['原始返回']['候选'][n-1]
        claim=item["完整陈述"]
        if personal(claim):continue
        spans=[]
        for loc in check['定位']:
            key=loc['消息号']
            if key not in messages:continue
            start,end=loc['起'],loc['止']
            quote=messages[key]['原话'][start:end]
            if quote and not personal(quote):
                spans.append((key,start,end,quote))
        if spans:yield n,claim,spans


def _has(cue,normalized,tokens):
    kind,value=cue
    if kind in ('数值','限定'):return cue in tokens
    return value in normalized


def _neighbors(old,new):
    return any(k==j and a<d and c<b for k,a,b,_ in old for j,c,d,_ in new)


def _steps(text):
    return list(dict.fromkeys(m[1].strip() for m in _STEP.finditer(_normal(text))))


def _bigrams(text):
    text = _SPACE.sub('',_normal(text)).casefold()
    return {text[i:i+2] for i in range(len(text)-1)}


def review_gaps(draft,review):
    """Only source-overlapping clauses can account for a split or combined finding."""
    fresh=list(_supported(review))
    issues=[]
    for n,claim,spans in _supported(draft):
        cues=list(dict.fromkeys(_cues(claim)))
        if not cues:continue
        related=[(m,text) for m,text,other in fresh if _neighbors(spans,other)]
        after=_normal('\n'.join(t for _,t in related))
        present=set(_cues(after))
        missing=[c for c in cues if not _has(c,after,present)]
        # Do not suppose different atomic statements are displayed in a process order.
        ordered=_steps(claim)
        new_order=_steps(after) if len(related)==1 and len(ordered)>1 else []
        reversed_steps=bool(new_order and set(ordered)==set(new_order) and ordered!=new_order)
        if not missing and not reversed_steps:continue
        # Verify against quoted spans, not the entire message or an unrelated footnote.
        support={}
        for key,_,_,quote in spans:
            norm=_normal(quote)
            found=set(_cues(norm))
            if reversed_steps and _steps(norm)==ordered:
                support[('步骤顺序',' → '.join(ordered[:6]))]=key
            for cue in missing:
                if _has(cue,norm,found):
                    support.setdefault(cue,key)
        if not support:continue
        # Do not restore superseded numbers. If there are several equally plausible
        # successors, report the gap without deciding which one is wrong.
        content=_bigrams(claim)
        ranking=sorted(((len(content&_bigrams(t)),m) for m,t in related),reverse=True)
        blocked=[]
        if ranking and ranking[0][0]>=2 and (len(ranking)==1 or ranking[0][0]>ranking[1][0]):
            if not any(_CORRECTION.search(quote) for *_,quote in spans):
                blocked=[ranking[0][1]]
        issues.append({"初稿序号":n,"消息号":next(iter(support.values())),
                       "核对项":[{"类型":kind,"原值":value,"消息号":key} for (kind,value),key in list(support.items())[:16]],
                       "暂缓序号":blocked,"原因":"初稿与直接引文共有的细节在复核后未见，请回查原件，不自动恢复。"})
    return issues
