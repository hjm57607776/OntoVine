"""Attributed excerpts from a read-only English history, across topic and time."""
import re
from datetime import datetime
from team_memory.session_recall import _assistant,_features,_EVENT,_DETAIL,_clip,keywords

_BACKREF=re.compile(r"\b(?:previous|prior|our last|earlier|past) (?:chat|session|conversation|discussion)|"
                    r"\byou (?:wrote|suggested|recommended|provided|gave|shared|listed|mentioned|sent|said|told)|"
                    r"\b(?:remind me|did you|you previously)\b",re.I)
_GROUP=re.compile(r"\b(how many|how much|total|most|least|first|all|order|earlier|latest|long|more|longer|since|ago|between|before|after|which of|altogether|combined)\b",re.I)
_QUANT=re.compile(r"[$£€¥]?\d+(?:[.,]\d+)?|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|dozen|hundred)\b",re.I)
_REL=re.compile(r"\b(?:yesterday|today|tonight|last|ago|recently|this past|past|on \w+day|just|since|before|after|in (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))\b",re.I)
def _date(text):
    try:return datetime.strptime(text[:10],'%Y/%m/%d').date()
    except (TypeError,ValueError):return None

def _calendar_days(question):
    m=re.search(r"\b(a couple of|a few|a|one|two|three|four|five|six|seven|eight|nine|ten|\d+) (day|month|week|year)s? ago\b",question.lower())
    if not m:return None
    n= int(m[1]) if m[1].isdigit() else ('','one','two','three','four','five','six','seven','eight','nine','ten').index(m[1]) if m[1] not in ('a','a few','a couple of') else {'a':1,'a few':3,'a couple of':2}[m[1]]
    return n*{'day':1,'month':30,'week':7,'year':365}[m[2]]

def _excerpt(q, session, row, cap, prior):
    terms=set(keywords(q))
    turns=session['turns']
    ranked=[]
    peak=max((s for s,i,r in row['peaks']),default=0.) or 1.
    overview=bool(_GROUP.search(q))
    for s,i,role in row['peaks']:
        line=turns[i][1]
        if prior:
            prev=next((v for v,k,r in row['peaks'] if k==i-1 and r=='user'),0.)
            score=(s+.4*prev)/peak+.45*(role=='assistant')
            ranked.append((score,i,line));continue
        if role!='user':continue
        evidence=.32*bool(_EVENT.search(line))+.14*bool(_REL.search(line))
        if overview:evidence+=.33*bool(_QUANT.search(line))
        cosine=row['sims'].get(i,0.)
        score=s/peak+evidence+.45*max(0.,cosine-.40)
        ranked.append((score,i,line))
    if not ranked:ranked=[(s,i,turns[i][1]) for s,i,role in row['peaks']]
    kept=[];used=0
    for score,i,line in sorted(ranked,key=lambda part:(-part[0],part[1])):
        if cap-used<85:break
        n=cap-used-22
        if prior and turns[i][0]=='assistant':n=min(n,max(740,int(cap*.64)))
        elif prior:n=min(n,385)
        text=_clip(line,n,terms)
        value=turns[i][0]+': '+text
        kept.append((i,value));used+=len(value)+4
    kept.sort()
    return '\n'.join(t for i,t in kept),[i for i,t in kept]

def retrieve(question,question_date,sessions,*,limit=7,characters=8150,semantic=True):
    """Input is caller-authorized and carries only date and role/content pairs."""
    if type(limit)!=int or not 1<=limit<=50 or type(characters)!=int or characters<250*limit:
        raise ValueError('invalid reading budget')
    if not question.strip():raise ValueError("empty question")
    rows=_features(question,sessions)
    if semantic and rows:
        from team_memory.session_semantic import rerank
        rerank(question,sessions,rows)
    else:
        for r in rows:r['sims']={}
    prior=bool(_BACKREF.search(question) or _assistant(question) and not re.search(r'(?i)(?:any|some) suggestions|would you|could you recommend|do you have any',question))
    aggregate=bool(_GROUP.search(question))
    scale=max((r['role'] for r in rows),default=1.) or 1.
    base=max((r['whole'] for r in rows),default=1.) or 1.
    today=_date(question_date)
    offset=_calendar_days(question)
    for r in rows:
        cos=max(0.,(max(r['sims'].values(),default=0.)-.33)/.5)
        alpha=(.08 if prior else .30) if semantic else 0.
        beta=.6 if prior else .25
        relevance=(1.-alpha)*((1.-beta)*r['role']/scale+beta*r['whole']/base)+alpha*cos
        date=_date(sessions[r['index']]['date'])
        if offset and today and date:
            gap=abs((today-date).days-offset)
            relevance+=.18*max(0.,1-gap/max(3.,.5*offset))
        r['score']=relevance
    order=sorted(range(len(rows)),key=lambda i:-rows[i]['score'])
    n=min(limit,len(order),3 if prior else limit if aggregate else 5)
    weights=[(.68,.23,.09)[i] if prior else (1-.45*i/max(n-1,1)) for i in range(n)]
    excerpts=[];locations=[]
    for k,j in enumerate(order[:n]):
        cap=int(characters*weights[k]/sum(weights))
        session=sessions[j]
        text,positions=_excerpt(question,session,rows[j],cap,prior)
        if not text:continue
        date=_date(session['date'])
        stamp=session['date']
        if today and date and aggregate:
            gap=(today-date).days
            stamp+=f' [session date is {abs(gap)} days {"before" if gap>=0 else "after"} question date]'
        excerpts.append(dict(id=len(excerpts)+1,date=stamp,text=text))
        locations.append(dict(session=j,turns=positions))
    return dict(ranking=order[:max(10,limit)],locations=locations,excerpts=excerpts)
