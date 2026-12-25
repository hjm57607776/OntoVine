"""Advisory audit of source-grounded details lost between two drafts."""
import re
from .knowledge_history import personal

_ANCHORS=re.compile(
    r"(?<![a-zA-Z0-9_.])(?:[vV]?\d+(?:[.:/-]\d+)*(?:%|[eE][+-]?\d+|℃|次|个|组|秒|天|倍|步|项|周|月|年)?)(?!\d|\.\d)"
    r"|(?:[0-9]+(?:[.][0-9]+)?(?:%|℃|次|个|组|秒|天|倍|步|项|周|月|年))"
    r"|[A-Za-z_]+(?:[0-9]+[A-Za-z0-9_]*)+(?:\.\d+)*"
    r"|\b[A-Z]{2,}(?:_[A-Z]+)*\b"
    r"|\b[A-Z][a-z]{3,}\b"
    r"|\b(?:daily|regular(?:ly)?|hourly|weekly|yearly|monthly|only|unless|except|before|after|without)\b"
    r"|仅限|仅对|不得|不适用|除非|至少|至多|每天|每次|每周|每月|无滑移|层流|湍流|稳态|充分发展")
_IGNORE=set('this that when each both from suggested must input data such other some consider onlyif unknown please these their using have what according include assistant original however advice suggested should beforementioned'.split())

def lost_details(source,before,after):
    """Return literal signals only. Never approve a draft or block a legitimate correction."""
    if not source or not before or any(personal(v) for v in (source,before,after)):return []
    def cues(text):
        return {m[0].casefold():m[0] for m in _ANCHORS.finditer(text)
                if m[0].casefold() not in _IGNORE}
    old=cues(before);present=cues(after)
    in_source=cues(source)
    return [old[k] for k in old if k in in_source and k not in present][:12]

def compare_drafts(draft,review,direct):
    if draft['整份挂起'] or review['整份挂起']:return []
    def claims(stage,k):
        out=[]
        for c in stage['逐条']:
            if c['处理']!='待复核' or not any(v['消息号']==k for v in c['定位']):continue
            candidates=stage['原始返回']['候选']
            if not 1<=c['序号']<=len(candidates):continue
            out.append(candidates[c['序号']-1]['完整陈述'])
        return '\n'.join(out)
    out=[]
    for row in review['原始消息']['本轮消息']:
        if row['来源类型'] not in direct:continue
        key=row['消息号']
        gone=lost_details(row['原话'],claims(draft,key),claims(review,key))
        if gone:out.append({'消息号':key,'复核后未见':gone,'用途':'对照原件确认是否合理删减，不自动恢复。'})
    return out
