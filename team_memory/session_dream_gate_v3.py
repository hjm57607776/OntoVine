"""Conservative routing for read-only session dream suggestions.

A reproducible arithmetic discrepancy is a reason for expedited review only.
It neither authenticates the identity of two events nor changes the live answer.
"""
from datetime import date,datetime
from copy import deepcopy
from collections import defaultdict
import calendar,re
_NAMES='zero one two three four five six seven eight nine ten eleven twelve'.split()
_WORD='|'.join(_NAMES)
_MONTH='|'.join(calendar.month_name[1:])
_DURATION=re.compile(r'\b(\d+|'+_WORD+r')\s+(weeks?|days?)\b',re.I)
_STAMP=re.compile(r'\b('+_MONTH+r')\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?|\b(\d{4})[-/](\d\d?)[-/](\d\d?)\b',re.I)
def _bindings(reply,view):
    refs=reply.get('sources')
    if not isinstance(refs,list) or any(type(i)!=int or not 1<=i<=len(view) for i in refs) or len(set(refs))!=len(refs):
        raise PermissionError('复盘建议的出处超出当前授权范围。')
    if reply.get('status') not in ('no_evidence','answered') or bool(refs)!=(reply['status']=='answered'):
        raise ValueError('回答状态和引用不匹配。')
    if not isinstance(reply.get('answer'),str) or not reply['answer'].strip():raise ValueError('缺少待核答复。')
    return set(refs)
def _dates(text,year):
    out=[]
    for m in _STAMP.finditer(text):
        if m[1]:
            if not m[3] and year is None:return []
            y=int(m[3] or year);month=datetime.strptime(m[1],'%B').month;d=int(m[2])
        else:y,month,d=map(int,m.group(4,5,6))
        try:out.append(date(y,month,d))
        except ValueError:return []
    return out
def _equation(text,year):
    matches=list(_DURATION.finditer(text))
    dates=_dates(text,year)
    if not matches or len(dates)<2 or not all(m.end()<=matches[0].start() for m in list(_STAMP.finditer(text))[:2]):return
    if re.search(r'\b(about|roughly|almost|approximately|inclusive|business|working)\b',text[:matches[0].end()],re.I):return
    t=matches[0];amount=int(t[1]) if t[1].isdigit() else _NAMES.index(t[1].lower())
    return dict(days=abs((dates[1]-dates[0]).days),stated=amount*(7 if t[2].lower().startswith('week') else 1),
                start=dates[0].isoformat(),end=dates[1].isoformat())
def arithmetic(view,refs,old,new):
    """Require both endpoints to be traceable. Never use a reporting day on its own."""
    times=defaultdict(set);years=set()
    for i in sorted(refs):
        row=view[i-1];q=row['quote']
        try:d=date.fromisoformat(row['date'][:10].replace('/','-'))
        except (ValueError,TypeError):continue
        years.add(d.year)
        if re.search(r'\b(?:plan|future|will|intend|hope|never|not|didn.t|might|possibly|next)\b|\?',q,re.I):continue
        explicit=_dates(q,d.year)
        if re.search(r'\btoday\b',q,re.I) and not explicit:explicit=[d]
        for anchor in explicit:times[anchor.isoformat()].add(i)
    year=next(iter(years)) if len(years)==1 else None
    a,b=_equation(old,year),_equation(new,year)
    if not a or not b or a['days']==a['stated'] or b['days']!=b['stated'] or b['days']==0:return None
    left,right=times[b['start']],times[b['end']]
    if not left or not right or len(left|right)<2:return None
    return dict(original=a,proposal=b,start_sources=sorted(left),end_sources=sorted(right))
def screen(view,original,candidate):
    """Validate references, classify a suggestion, and return an immutable-by-copy delivery."""
    a=_bindings(original,view);b=_bindings(candidate,view)
    item=dict(delivery=deepcopy(original),candidate=deepcopy(candidate),written=False,proof=None)
    if original['answer']==candidate['answer'] and a==b:
        return dict(item,queue='unchanged' if view else 'skipped')
    if not b:return dict(item,queue='withdrawal')
    if a==b:
        item['proof']=arithmetic(view,b,original['answer'],candidate['answer'])
    return dict(item,queue='calculation' if item['proof'] else 'meaning')
