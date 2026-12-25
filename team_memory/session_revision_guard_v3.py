"""Read-only checks on a proposed English revision. No answers or evaluation labels."""
import re

_COUNT=r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[1-9]\d*)"
_MONTHS=r"january|february|march|april|may|june|july|august|september|october|november|december"
_ONE=re.compile(r"^(?:you|we|i|the user|there)\s+(?:\w+\s+){0,4}("+_COUNT+r")\s+|^("+_COUNT+r")\s+",re.I)
_DENY=re.compile(r"\b(?:no\b.{0,75}?\b(?:supported|documented|verified|confirmed|established|recorded|mentioned|evidence|record)|"
                 r"(?:not|isn.t|wasn.t|cannot|can.t|couldn.t)\s+(?:be\s+)?(?:determine|support|confirm|verify|establish|tell|know)\w*|"
                 r"(?:insufficient|not enough)\s+(?:information|evidence))\b",re.I)
def _words(line):
    ignore={'user','with','date','only','that','this','different','record','from','were','there','have','some','total',
            'supported','mentioned','evidence','recorded','determined','confirmed','your','number','information'}
    return {word.rstrip('s') for word in re.findall(r'[a-z]{4,}',line.lower()) if word not in ignore and not re.fullmatch(_MONTHS,word)}
def _month(s):
    return set(re.findall(r'\b(?:'+_MONTHS+r')\b',s.lower()))
def tension(question,text):
    """Detect a narrow class of claims in tension. Avoid declaring a claim false."""
    if not re.search(r'\b(?:how many|number of|count)\b',question,re.I):return False
    sentences=re.split(r'(?<=[.!?])\s+|\s*(?:;|—|\bbut\b|\bhowever\b)\s*',text,flags=re.I)
    if len(sentences)<2:return False
    first=sentences[0].strip()
    if not _ONE.search(first) or re.search(r'\b(?:may|might|could|possibly|if|perhaps|uncertain)\b',first):return False
    subject=_words(question)&_words(first)
    if not subject:return False
    for tail in sentences[1:]:
        if not _DENY.search(tail):continue
        if re.search(r"\b(?:more|other|another|further|extra|additional|beyond|else|remaining|third|fourth)\b",tail,re.I):continue
        if _month(first) and _month(tail) and not (_month(first)&_month(tail)):continue
        if subject&_words(tail):return True
    return False

def inspect(question,original,original_sources,proposal,sources,visible):
    """An approval remains a separate decision, even on proposals without these issues."""
    if not proposal or proposal.strip()==original.strip():return dict(state='unchanged',notes=[],write=False)
    if not isinstance(sources,list) or not sources or any(type(i) is not int or not 1<=i<=visible for i in sources):
        return dict(state='hold',notes=['修订稿引用缺失或已不在可读范围。'],write=False)
    notes=[]
    if tension(question,proposal):notes.append('同一对象先给出肯定数量，后面又否定了证据。请统一结论并核对时间范围。')
    numeric=re.compile(r'\b(\d+(?:\.\d+)?)\s*(year|month|week|day|hour|minute|km|kg|mile)s?\b',re.I)
    def values(s):
        out={}
        for value,k in numeric.findall(s):out.setdefault(k.lower(),set()).add(value)
        return out
    a,b=values(original),values(proposal)
    def lead(s):
        found=numeric.search(s.split(':',1)[0][:88])
        return (found[1],found[2].lower()) if found else None
    p,q=lead(original),lead(proposal)
    changed=p and q and p[1]==q[1] and p[0]!=q[0]
    if original_sources and (changed or any(a[k].isdisjoint(b[k]) for k in a.keys()&b.keys())):
        notes.append('修订前后同一单位的主要数字有差异，需重新核对起点、终点和计数范围。')
    return dict(state='hold' if notes else 'review',notes=notes,write=False)
