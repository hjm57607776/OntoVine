"""Conservative preflight for English date citations. Keep clock and text as separate evidence."""
from datetime import datetime
import re,calendar
from copy import deepcopy
from team_memory.session_organize_v2 import review

_ABS=re.compile(r'\bon ('+'|'.join(calendar.month_name[1:])+r') (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?(?![a-z\d])',re.I)
_STOP={'user','assistant','tod','with','from','their','there','were','have','that','this','they','said','just','today','about','what','some','your','been','because','when','them','which'}
def _terms(clause):
    return {s.lower().rstrip('s') for s in re.findall('[A-Za-z]{4,}',clause)}-_STOP
def normalize(line,claim):
    """Never infer occurrence date from message time alone. Return a review hint or None."""
    stamps=list(_ABS.finditer(claim))
    if len(stamps)!=1:return
    hit=stamps[0]
    try:
        stamp=datetime.strptime(line['date'][:10],'%Y/%m/%d').date()
        if (stamp.month!=datetime.strptime(hit[1],'%B').month or stamp.day!=int(hit[2])
            or hit[3] and stamp.year!=int(hit[3])):return
    except (TypeError,ValueError):return
    head=claim[:hit.start()].rstrip()
    role=line['role']
    if role not in ('user','assistant'):return
    if head.lower() in (f'the {role} said',f'the {role} stated',f'the {role} reported'):
        after='in this session';kind='statement_date'
    else:
        quote=line['quote']
        parts=re.split(r'(?<=[.!?;])\s+|\s+(?:but|whereas)\s+',quote,flags=re.I)
        candidates=[p for p in parts if re.search(r'\btoday\b',p,re.I)]
        if len(candidates)!=1:return
        part=candidates[0]
        if re.search(r'\b(?:ago|yesterday|tomorrow|last|did not|didn.t|not|plan|planning|hope|will|might|intend|next)\b|\?',part,re.I):return
        if len(_terms(head)&_terms(part))<2:return
        after='today';kind='explicit_today'
    result=claim[:hit.start()]+after+claim[hit.end():]
    return dict(original=claim,normalized=result,timestamp=line['date'],text_anchor='today' if kind=='explicit_today' else '',
                role=role,kind=kind,matched=hit[0],requires_review=True)
def recheck(x,before):
    rows=[]
    for alert in before['quarantine']:
        if not isinstance(alert,dict) or not alert['疑点'] or not all(t.startswith('摘句没有覆盖数值') for t in alert['疑点']):continue
        n,claim=before['original'][alert['序号']-1]
        hint=normalize(x['lines'][n-1],claim)
        if not hint:continue
        verified=review(x,dict(facts=[[n,hint['normalized']]]),lambda s,p:dict(hold=[],repair=[]))
        rows.append(dict(line=n,**hint,preflight_passed=bool(verified['checked']),written=False))
    return rows
