"""Fresh, question-scoped benchmark intake. This module never reads cached trials."""
import hashlib,json,sys,re,collections,concurrent.futures as futures,os,time
from pathlib import Path
from benchmarks.prepare_lme import HOME,DATA,SRC,read,dump,cases
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from team_memory.memory_recall import retrieve_sessions
from team_memory.session_recall import keywords,_assistant
from team_memory.session_focus import _BACKREF,_GROUP
R=HOME/'_build'/'terra_raw_01'
SIZES={'s':500,'m':500,'oracle':500,'transfer':24}
def sha(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def path(key,folder):
    return R/folder/(key+'.json')
def save(key,folder,data):
    p=path(key,folder)
    if p.exists():
        if sha(data)!=sha(read(p)):raise ValueError('frozen '+str(p))
        return
    dump(p,data)
def get(key,folder):return read(path(key,folder))
def allkeys(names):
    return [n[0]+f'{i:03}' for n in names for i in range(SIZES[n])]
def gen(n):
    if n=='transfer':
        from benchmarks.transfer_events_v2 import build
        yield from build()[0]
    else:
        for q in cases(DATA/SRC[n]):
            yield dict(question=q['question'],date=q['question_date'],sessions=[
                dict(date=date,turns=[[m['role'],m['content']] for m in group])
                for date,group in zip(q['haystack_dates'],q['haystack_sessions'],strict=True)])
def select(key):
    x=get(key,'inputs')
    q=x['question'];sessions=x['sessions']
    ret=retrieve_sessions(q,x['date'],sessions,limit=9,characters=12800)
    fields=set(keywords(q));prior=bool(_BACKREF.search(q) or _assistant(q))
    passages=[];marked=set();candidate=[]
    for rank,loc in enumerate(ret['locations']):
        si=loc['session'];session=sessions[si];dt=session['date']
        turns=session['turns']
        positions=set(loc['turns'])
        if prior:
            for i in list(positions):
                if turns[i][0]=='user' and i+1<len(turns):positions.add(i+1)
        for i in sorted(positions):
            role,body=turns[i]
            if role!='user' and not prior:continue
            if not body.strip():continue
            # Non-overlapping original clauses, with source line and offset preserved.
            spans=[m for m in re.finditer(r'.+?(?:[.!?](?=\s)|(?=\n)|$)',body) if m.group().strip()]
            blocks=[]
            for part in spans:
                a,b=part.span()
                if blocks and b-blocks[-1][0]<=255 and role=='user':blocks[-1][1]=b
                elif blocks and b-blocks[-1][0]<=340 and role=='assistant':blocks[-1][1]=b
                else:blocks.append([a,b])
            for l,h in blocks:
                for a in range(l,h,615):
                    b=min(a+615,h);text=body[a:b].strip()
                    if not text:continue
                    a+=body[a:b].find(text)
                    words=set(keywords(text));hits=fields&words
                    if role=='assistant' and len(blocks)>4 and not hits and any(fields&set(keywords(body[p:t])) for p,t in blocks) and len(blocks)>60:continue
                    if len(text)<14 and not hits:continue
                    base=len(hits)+.15*sum(len(w)>=6 for w in hits)+.4*bool(re.search(r'\d|\b(?:yesterday|last|today|ago|recently)\b',text,re.I))
                    base+=.4*bool(re.search(r"\b(?:I|my|we|our)\b",text))+.45*(role=='assistant' and prior)
                    base+=2.0/(1+rank) if not _GROUP.search(q) else 1.1/(1+rank)
                    if prior and role=='assistant' and rank==0:base+=1.55
                    item=dict(session=si,turn=i,start=a,role=role,date=dt,quote=text)
                    assert body[a:a+len(text)]==text
                    candidate.append((base,rank,item))
    # Spread the reading budget over distinct sessions. All other passages are available on demand.
    seen=collections.Counter()
    focus=[];pending=sorted(candidate,key=lambda z:(-z[0],z[1],z[2]['turn'],z[2]['start']))
    while pending and len(focus)<80:
        best=max(range(len(pending)),key=lambda j:pending[j][0]-(.30 if prior else .74)*seen[pending[j][1]])
        score,j,it=pending.pop(best)
        if (it['role'],it['quote'],it['date']) in marked:continue
        seen[j]+=1
        marked.add((it['role'],it['quote'],it['date']))
        it['n']=len(focus)+1;focus.append(it)
    obj=dict(question=q,date=x['date'],total=len(sessions),lines=focus,locations=ret['locations'],input_sha=sha(x))
    save(key,'windows',obj)
def main(names):
    for n in names:
        tag=R/('origin_'+n+'.json')
        record=Path(__file__).with_name('transfer_events_v2.py') if n=='transfer' else DATA/SRC[n]
        with record.open('rb') as fd:h=hashlib.file_digest(fd,'sha256').hexdigest()
        total=0
        for i,x in enumerate(gen(n)):
            key=n[0]+f'{i:03}';save(key,'inputs',x);total+=len(x['sessions'])
        assert i+1==SIZES[n]
        dump(tag,dict(source=record.name,digest=h,questions=i+1,sessions=total))
        print(n,'imported',total,flush=True)
        tasks=[k for k in allkeys([n]) if not path(k,'windows').exists()]
        with futures.ProcessPoolExecutor(max_workers=5) as pool:
            for i,_ in enumerate(pool.map(select,tasks,chunksize=3),1):
                if i%100==0:print(n,i,flush=True)
if __name__=='__main__':main(sys.argv[1:] or SIZES)
