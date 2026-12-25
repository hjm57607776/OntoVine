"""Support for conversational knowledge. Adjacent quotes remain attributed separately."""
from collections import defaultdict,Counter
import re
from .grounded_threads import allowed
from .grounded_scope import compare_profiles
from .knowledge_history import personal
from team_memory.session_recall import keywords,_features
_SUGGEST=re.compile(r"(?:^|[.!?。！？]\s*)(?:how about|what about|why (?:don't|not)|have you (?:tried|considered|thought about)|could (?:we|you) (?:try|use)|would (?:it|you) help|要不要|可否考虑|试试|不妨|何不)",re.I)
_REFER=re.compile(r"\b(?:it|that|this|those|them|these|its|they|both|such|one|he|she)\b|这个|它|这一|这种",re.I)
def useful_suggestion(text):
    return not personal(text) and bool(_SUGGEST.search(text.strip()))
def admissible(p):
    return allowed(dict(p,kind='suggestion')) if p.get('kind')=='request' and useful_suggestion(p['text']) else allowed(p)
def windows(rows,profile,cap=470):
    if len({r['bank'] for r in rows})>1:raise PermissionError('mixed authority')
    safe=defaultdict(list)
    for i,r in enumerate(rows):
        if not admissible(r) or compare_profiles(profile,r['profile'])['status']=='conflict':continue
        safe[r['seq']].append(i)
    def passage(i):return rows[i]['role']+': '+rows[i]['text'].strip()
    for seq,ids in safe.items():
        for j,i in enumerate(ids):
            batch=[i];width=len(passage(i))
            yield [i],passage(i)
            for l in ids[j+1:j+3]:
                last=rows[batch[-1]]
                if rows[l]['turn']>last['turn']+1:break
                if rows[l]['turn']==last['turn'] and rows[l]['start']!=last['end']:break
                if width+len(passage(l))+1>cap:break
                if any(compare_profiles(rows[k]['profile'],rows[l]['profile'])['status']=='conflict' for k in batch):break
                batch.append(l);width+=len(passage(l))+1
                yield list(batch),'\n'.join(map(passage,batch))
def select(q,profile,rows,windows,doc_vec,query_v,solo_scores,*,limit=6):
    if len({r['bank'] for r in rows})>1:raise PermissionError('mixed authority')
    query=set(keywords(q));role_terms={t.lower() for t in re.findall(r"\b[A-Z][a-z]+\b",q)}
    lexical=_features(q,[{'turns':[['user',text]]} for ids,text in windows])
    high=max((f['whole'] for f in lexical),default=1.) or 1.
    prim=max(solo_scores.values(),default=1) or 1
    sim=doc_vec@query_v
    pool=[]
    for j,(ids,text) in enumerate(windows):
        if not ids or any(not admissible(rows[i]) for i in ids):continue
        if any(compare_profiles(profile,rows[i]['profile'])['status']=='conflict' for i in ids):continue
        individual=max((solo_scores.get(rows[i]['id'],0) for i in ids),default=0.)
        dense=max(0,(float(sim[j])-.33)/.5);sparse=lexical[j]['whole']/high
        sc=.53*dense+.31*sparse+.16*individual/prim
        matches=[len(set(keywords(rows[i]['text']))&query) for i in ids]
        answer=any('?' not in rows[i]['text'] or useful_suggestion(rows[i]['text']) for i in ids)
        if answer and len(ids)>1:
            if '?' in rows[ids[0]]['text'] or _REFER.search(rows[ids[-1]]['text']):sc+=.05
            if len(ids)==3:sc+=.023
        if any(useful_suggestion(rows[i]['text']) for i in ids):sc+=.03
        if not answer:sc*=.86
        if any(rows[i]['role'].casefold() in role_terms for i in ids):sc+=.012
        pool.append((sc,ids,text))
    pool.sort(key=lambda z:-z[0])
    chosen=[];seen=set();freq=Counter()
    while pool and len(chosen)<limit:
        pos=max(range(len(pool)),key=lambda k:pool[k][0]-.033*freq[rows[pool[k][1][0]]['seq']])
        score,ids,text=pool.pop(pos)
        if set(ids)&seen:continue
        if len(ids)==1:
            # A high-ranking single answer may still need its antecedent and follow-up.
            compatible=[(s,nn,t) for s,nn,t in pool if ids[0] in nn and not seen.intersection(nn) and len(nn)>1 and s>=score-.135]
            if compatible:score,ids,text=max(compatible,key=lambda z:z[0]+.02*len(z[1]))
        seen.update(ids);freq[rows[ids[0]]['seq']]+=1
        chosen.append(dict(text=text,score=round(score,5),sources=[{f:rows[i][f] for f in ('id','role','text','loc','start','end','seq','turn')} for i in ids]))
    return chosen
