"""A second, independent reading path. No labels, names of test categories or score files.

Rank whole turns and question subclauses, then diversify at the session level.
Always retain original text offsets. A retrieved item is never itself a fact.
"""
from benchmarks.raw_source import *
from team_memory.session_recall import _features,_assistant,_EVENT
from team_memory.session_focus import _BACKREF,_GROUP,_QUANT,_REL
from team_memory.session_semantic import encoder
import math

def parts(question):
    hints=re.findall(r"['“\"]([^'”\"]{15,})['”\"]",question)
    fragments=re.split(r"\b(?:between|versus|than|before|after|and|or|since|compared to)\b|[;:]",question,flags=re.I)
    parts=[question]
    for part in hints+fragments:
        if len(set(keywords(part)))>=2 and part not in parts:parts.append(part)
    return parts[:5]
def backref(question):
    return bool(_BACKREF.search(question) or _assistant(question) or
       re.search(r'\b(?:article|according to|the text|response|as per|we discussed|remind|passage|your list|report you|the provided)\b',question,re.I))
def eligible(q):
    return bool(_GROUP.search(q) or re.search(r"how often|which|how old|order|number of|what date|when did|what.*(?:originally|previously)",q,re.I))
def individual(b,keys):
    words=set(keywords(b))
    return len(words&keys)/max(1,len(keys))
def passage(text,q,words,budget):
    if len(text)<=budget:return 0,text
    scores=[]
    for m in re.finditer(r'.+?(?:[.!?](?=\s)|(?=\n)|$)',text):
        if not m[0].strip():continue
        for pos in range(m.start(),m.end(),budget):
            block=text[pos:min(pos+budget,m.end())]
            val=individual(block,words)+.10*bool(_QUANT.search(block))+.07*bool(_REL.search(block))
            scores.append((val,-pos,min(m.end(),pos+budget)))
    if not scores:return 0,text[:budget]
    _,offset,end=max(scores);pos=-offset
    start=max(0,min(len(text)-budget,pos-min(130,(budget-(end-pos))//2)))
    if start and ' ' in text[start:min(pos,start+20)]:start=text.find(' ',start)+1
    return start,text[start:start+budget]
def second(k):
    x=get(k,'inputs');q=x['question'];history=x['sessions']
    auth=get(k,'windows')['input_sha'];assert sha(x)==auth
    prior=backref(q);aggregate=eligible(q);qs=parts(q)
    terms=[set(keywords(z)) for z in qs]
    candidates={};allrows=_features(q,history)
    # Mix whole-conversation and speaker-sensitive ranks; preserve individual
    # branches of a comparison even if their wording is rare in the question.
    pool=set()
    for key,n in [('role',22),('whole',13)]:
        pool.update(it['index'] for it in sorted(allrows,key=lambda row:-row[key])[:n])
    for j in sorted(pool):
        turns=history[j]['turns']
        score_by={i:v for v,i,role in allrows[j]['peaks']}
        for i,(role,text) in enumerate(turns):
            if role=='assistant' and not prior:continue
            if not text.strip():continue
            words=set(keywords(text))
            s=score_by.get(i,0.)
            cov=[len(f&words)/max(len(f),1) for f in terms]
            neighbor=score_by.get(i-1,0.) if role=='assistant' else 0.
            value=s+.36*neighbor+.6*max(cov)
            value+=.23*bool(_EVENT.search(text))+.24*(aggregate and bool(_QUANT.search(text)))
            candidates[j,i]=dict(score=value,coverage=cov,session=j,turn=i,role=role)
    take=set()
    for j in sorted(pool):
        best=sorted([t for t in candidates if t[0]==j],key=lambda t:-candidates[t]['score'])
        take.update(best[:(3 if prior or aggregate else 2)])
    for i in range(len(qs)):
        take.update(sorted(candidates,key=lambda t:(-candidates[t]['coverage'][i],-candidates[t]['score']))[:7])
    order=sorted(take)
    if not order:
        save(k,'expansion',dict(lines=[],input_sha=auth,queries=qs));return
    reprs=[]
    for j,i in order:
        row=candidates[j,i];body=history[j]['turns'][i][1]
        start,b=passage(body,q,terms[0],590 if row['role']=='assistant' else 420)
        row.update(start=start,quote=b,date=history[j]['date'])
        reprs.append(b)
    z=encoder()(['Represent this sentence for searching relevant passages: '+p for p in qs]+reprs)
    sims=z[len(qs):]@z[:len(qs)].T
    rrf=collections.Counter()
    def vote(weights,scale):
        for rank,j in enumerate(sorted(range(len(order)),key=lambda j:-weights[j])):
            rrf[order[j]]+=scale/(9+rank)
    vote([candidates[t]['score'] for t in order],.7)
    for n in range(len(qs)):
        vote(sims[:,n],1 if n==0 else .72)
        vote([candidates[t]['coverage'][n]+.002*candidates[t]['score'] for t in order],.48 if n==0 else .31)
    seen=collections.Counter();result=[]
    while rrf and len(result)<30:
        t=max(rrf,key=lambda t:rrf[t]/(1+(.11 if prior else .28)*seen[t[0]]))
        j,i=t;row=candidates[t]
        score=rrf.pop(t);seen[j]+=1
        result.append({a:row[a] for a in ('session','turn','role','quote','start','date')})
    save(k,'expansion',dict(lines=result,queries=qs,input_sha=auth))

def main(names):
    todo=[k for k in allkeys(names) if not path(k,'expansion').exists()]
    with futures.ProcessPoolExecutor(max_workers=5) as pool:
        for i,_ in enumerate(pool.map(second,todo,chunksize=3),1):
            if i%100==0:print('expanded',i,flush=True)
if __name__=='__main__':main(sys.argv[1:] or SIZES)
