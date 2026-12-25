"""Search only the supplied, already-authorized raw English sessions.

A match is a reading window, not approval of a statement for shared reuse. No
cross-request indexes, labels, corpus identifiers, dates of other users, or writes.
"""
import collections, math, re

_WORD = re.compile(r"[a-z]+|\d+(?:\.\d+)?")
_STOP=set("""a an the i me my mine we our ours us you your yours he she his her them their this that these those who what why which when how where do did does have has had am is are was were be been being of and or if in on from up into about by out as to it its there at so for with during without among any some other all more please just really kind like would will could can should want need looking tell give ask asked know said remember mentioned many much long time day days month months year years week weeks ago last next before after between since most recently recent than then now currently first end again right still got get going also only not chat conversation assistant user help based according provide previous previous previously recommend suggest suggestions recommendations give make made when""".split())
def _stem(w):
    if len(w)>4:
        if w.endswith('ies'):return w[:-3]+'y'
        if w.endswith('ing') and len(w)>5:w=w[:-3]
        elif w.endswith('ed') and len(w)>4:w=w[:-2]
        elif w.endswith('s') and not w.endswith(('ss','is','us')):w=w[:-1]
        if len(w)>3 and w[-1]==w[-2] and w[-1] in 'tpng':w=w[:-1]
        if w.endswith('e') and len(w)>4:w=w[:-1]
    return w
def keywords(text):
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP and len(w)>1 or w.isdigit()]
def _assistant(q):
    return bool(re.search(r"\b(?:you|your|we)\b.{0,45}\b(?:recommend|respond|suggest|advis|giv|gave|sa[iy]|mention|provid|answer|creat|generat|list|wrote|writ|explain|told|share|sent|inform|reply|example|response|talk|discuss|output|include)\w*|\b(?:did|have|were) you\b|\byour (?:last|first|previous)\b",q.lower()))

def _view(q, session):
    result=[]
    for index,(role,text) in enumerate(session['turns']):
        if role not in ('user','assistant') or not isinstance(text,str) or not text.strip():continue
        raw=_WORD.findall(text.lower())
        counts=collections.Counter(_stem(t) for t in raw if t not in _STOP and (len(t)>1 or t.isdigit()))
        hit={k:counts[k] for k in q if k in counts}
        result.append((index,role,len(raw),hit))
    return result

def _features(question,sessions):
    query=list(dict.fromkeys(keywords(question)))
    views=[_view(query,s) for s in sessions]
    df=collections.Counter(k for v in views for k in set().union(*(h.keys() for _,_,_,h in v)))
    count=max(len(sessions),1)
    weights={k:math.log(1+(count-df[k]+.5)/(df[k]+.5)) for k in query}
    rows=[]
    assistant=_assistant(question)
    for j,v in enumerate(views):
        def bm25(h,n,typ):
            avg={'user':55,'assistant':350,'session':1200}[typ]
            return sum(weights[k]*c*2.2/(c+1.2*(.45+.55*n/avg)) for k,c in h.items())
        hits=collections.Counter()
        rolehits={'user':collections.Counter(),'assistant':collections.Counter()}
        size=collections.Counter()
        ranked=[]
        for idx,role,n,h in v:
            score=bm25(h,n,role)
            ranked.append((score,idx,role))
            hits.update(h);rolehits[role].update(h);size[role]+=n
        users=sorted([s for s,_,r in ranked if r=='user'],reverse=True)+[0.,0.]
        assistants=sorted([s for s,_,r in ranked if r=='assistant'],reverse=True)+[0.,0.]
        uniform=bm25(hits,sum(size.values()),'session')
        us=bm25(rolehits['user'],size['user']*4,'session')
        mixed=.40*us+.46*users[0]+.08*users[1]+.06*assistants[0]
        if assistant:mixed=.30*us+.26*users[0]+.32*assistants[0]+.12*uniform
        rows.append(dict(index=j,whole=uniform,role=mixed,peaks=ranked))
    return rows

def _clip(text, n, target):
    if len(text)<=n:return text
    # Keep a contiguous quotation around the most question terms.
    pattern=re.compile('|'.join(re.escape(k) for k in sorted(target,key=len,reverse=True) if len(k)>2),re.I) if any(len(k)>2 for k in target) else None
    starts={0,len(text)-n}
    if pattern:
        starts.update(max(0,min(len(text)-n,m.start()-n//3)) for m in list(pattern.finditer(text))[:60])
    start=max(sorted(starts),key=lambda i:len(set(keywords(text[i:i+n]))&target))
    return ('…' if start else '')+text[start:start+n]+('…' if start+n<len(text) else '')

_EVENT=re.compile(r"\b(?:I|we|my|our)\b.{0,36}\b(?:had|got|was|went|bought|paid|started|took|made|finished|already|used|since|attended|spent|visited|recently|\w+ed)\b",re.I)
_DETAIL=re.compile(r"\b(?:today|yesterday|tomorrow|ago|last|this week|on \w+day|just|since|before|after)\b|[$£€]?\d+",re.I)

def window(question,session,features,cap):
    target=set(keywords(question))
    turns=session['turns']
    looking=_assistant(question)
    scored=[]
    refine='sims' in features
    peak=max((s for s,i,r in features['peaks']),default=0.) or 1.
    for score,idx,role in features['peaks']:
        priority=score if role=='user' else score*(1.10 if looking else .19)
        if looking and role=='assistant':
            prev=next((s for s,i,r in features['peaks'] if r=='user' and i==idx-1),0.)
            priority+=prev*.65
        if refine:
            if not looking and role=='assistant':continue
            text=turns[idx][1]
            priority=priority/peak
            if role=='user':
                priority+=.32*bool(_EVENT.search(text))+.20*bool(_DETAIL.search(text))
                priority+=.28*max(0.,(features['sims'].get(idx,0.)-.42)/.38)
            if looking and role=='assistant':priority+=.24
        scored.append((priority,idx,role))
    scored.sort(key=lambda t:(-t[0],t[1]))
    kept=[]; used=0
    for score,i,role in scored:
        if cap-used<70:break
        if kept and score==0 and role=='assistant':continue
        room=cap-used-len(role)-6
        if not looking and role=='assistant':room=min(240,room)
        text=_clip(turns[i][1],room,target)
        line=role+': '+text
        kept.append((i,line)); used+=len(line)+3
    if not kept:return '',[]
    ordered=sorted(kept)
    return '\n'.join(line for _,line in ordered),[i for i,_ in ordered]

def search(question,sessions,*,method='role',limit=5,characters=5900,prior=None,rerank=None):
    """Return local positions, zero-based trace locations and bounded reading windows."""
    if type(limit)!=int or not 1<=limit<=100 or type(characters)!=int or characters<250*limit:raise ValueError("invalid reading budget")
    if method not in ('whole','role','legacy','semantic'):raise ValueError("unknown session ranker")
    if method=='legacy':
        if not isinstance(prior,list) or len(prior)!=len(set(prior)) or any(type(i)!=int or i<0 or i>=len(sessions) for i in prior):
            raise ValueError("invalid prior")
        order=prior
        rows=dict(zip(order,_features(question,[sessions[i] for i in order])))
    else:
        rows=_features(question,sessions)
        if method=='semantic':
            if rerank is None:raise ValueError('semantic ranker not loaded')
            rerank(question,sessions,rows)
        order=sorted(range(len(rows)),key=lambda i:-rows[i][method])
    excerpts=[];locations=[]
    for rank,idx in enumerate(order[:limit]):
        cap=int(characters*(limit+1-rank)/(limit*(limit+3)/2))
        if method=="semantic":cap=int(characters*(1.2-.4*rank/max(1,limit-1))/limit)
        text,positions=window(question,sessions[idx],rows[idx],cap)
        if not text:continue
        excerpts.append(dict(id=len(excerpts)+1,date=sessions[idx]['date'],text=text))
        locations.append(dict(session=idx,turns=positions))
    return dict(ranking=order[:max(limit,10)],excerpts=excerpts,locations=locations)
