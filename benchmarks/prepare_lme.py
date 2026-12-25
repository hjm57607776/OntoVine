"""Split the three local releases by shared question. Only this step unpacks answer labels."""
import collections, hashlib, json, re, sys, time
from pathlib import Path
HOME=Path(__file__).resolve().parents[1]
DATA=HOME/'local'/'datasets'/'LongMemEval'
OUT=HOME/'_build'/'longmem_rsi'
SRC={'oracle':'longmemeval_oracle.json','s':'longmemeval_s_cleaned.json','m':'longmemeval_m_cleaned.json'}
def dump(f,obj):
    f.parent.mkdir(parents=True, exist_ok=True)
    temp=f.with_suffix('.new')
    temp.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    temp.replace(f)
def read(f):
    return json.loads(f.read_bytes())
def cases(path):
    import mmap
    with path.open('rb') as file, mmap.mmap(file.fileno(),0,access=mmap.ACCESS_READ) as mm:
        starts=[m.start() for m in re.finditer(rb'(?m)^    \{\r?$',mm)]
        assert len(starts)==500
        for i,pos in enumerate(starts):
            data=mm[pos:starts[i+1] if i<499 else len(mm)].strip()
            yield json.loads(data.removesuffix(b']').rstrip().removesuffix(b','))
def split():
    # Variants can share evidence even when IDs differ. Keep connected components together.
    import random
    links={}
    def root(k):
        while k!=links.setdefault(k,k):
            k=links[k]
        return k
    first={}; labels={}
    for x in cases(DATA/SRC['oracle']):
        k=x['question_id']
        labels[k]='abstention' if '_abs' in k else x['question_type']
        for s in x['haystack_sessions']:
            sig=tuple((a['role'],a['content']) for a in s)
            links[root(k)]=root(first.setdefault(sig,k))
        links[root(k)]=root(k.removesuffix('_abs'))
    components=collections.defaultdict(list)
    for k in labels:components[root(k)].append(k)
    pool=list(components.values())
    rng=random.Random(81051)
    target=collections.Counter(labels.values())
    for _ in range(100000):
        rng.shuffle(pool); dev=set()
        for items in pool:
            if len(dev)+len(items)<=100:dev.update(items)
            if len(dev)==100:break
        counts=collections.Counter(labels[k] for k in dev)
        if counts['abstention']==6 and all(abs(counts[k]-n/5)<2 for k,n in target.items()):
            return dev
    raise RuntimeError("No feasible group split")
def unpack(name,dev):
    t=time.time()
    meta=[]; records=[]; h=hashlib.sha256()
    path=DATA/SRC[name]
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):h.update(block)
    for i,x in enumerate(cases(path)):
        ids=x['haystack_session_ids']
        qid=x['question_id']
        sessions=x['haystack_sessions']
        target=x['answer_session_ids']
        idx=[j for j,k in enumerate(ids) if k in target]
        assert len(idx)==len(target) and len(set(target))==len(target), (qid,idx,target)
        human=[j for j in idx if any(z.get('has_answer') and z['role']=='user' for z in sessions[j])]
        item=dict(question=x['question'],date=x['question_date'],
                  sessions=[{'date':date,'turns':[[z['role'],z['content']] for z in s]}
                            for date,s in zip(x['haystack_dates'],sessions,strict=True)])
        dump(OUT/'inputs'/name/f'{i:03}.json',item)
        meta.append(dict(seq=i,qid=qid,n=len(ids),split='dev' if qid in dev else 'test'))
        records.append(dict(seq=i,qid=qid,question=x['question'],answer=x['answer'],kind=x['question_type'],
                            abstain='_abs' in qid,targets=idx,human=human))
        if i%100==99:print(name,i+1,round(time.time()-t,1),flush=True)
    assert len({x['qid'] for x in meta})==500
    dump(OUT/'labels'/f'{name}.json',records)
    dump(OUT/f'{name}.json',dict(name=name,sha256=h.hexdigest(),data=meta))
if __name__=='__main__':
    dev=split()
    print('dev',len(dev),flush=True)
    for name in (sys.argv[1:] or SRC):unpack(name,dev)
