"""Prepare clean records from the released datasets. Read the scope IDs only, no past predictions."""
import os
for e in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):os.environ[e]='1'
import json,hashlib,sys,datetime as dt,re,collections,concurrent.futures as ft
from pathlib import Path
from benchmarks.prepare_lme import DATA,SRC,cases,HOME,read,dump
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P))
from formation.knowledge_history import extract_turn,personal
Z=HOME/'_build'/'knowledge_terra_02'
B=Z/'clean'
OFFICIAL=HOME/'local'/'datasets'/'LoCoMo'/'locomo10.json'
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def enc(x):return json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
def h(x):return hashlib.sha256(enc(x)).hexdigest()
def frozen(path,x):
    if path.exists():
        if read(path)!=x:raise ValueError('already locked '+str(path))
    else:dump(path,x)
def lines(f):
    with f.open('rb') as inp:
        for s in inp:yield json.loads(s)
def newlines(f,items):
    tmp=f.with_suffix('.part')
    with tmp.open('wb') as out:
        for r in items:out.write(enc(r)+b'\n')
    if f.exists():
        if sha(tmp)!=sha(f):raise ValueError('different material')
        tmp.unlink()
    else:tmp.replace(f)
def emit(s):
    wanted={v for v in s if v[0]=='L'}
    official={r['question_id']:f'L{i}' for i,r in enumerate(cases(DATA/SRC['oracle'])) if f'L{i}' in wanted}
    ix={}
    for i,record in enumerate(cases(DATA/SRC['s'])):
        key=official.get(record['question_id'])
        if not key:continue
        b=h(['fresh-v2',i])[:20];ix[key]={'bank':b,'i':i}
        for n,(time,session) in enumerate(zip(record['haystack_dates'],record['haystack_sessions'],strict=True)):
            date=dt.datetime.strptime(time,'%Y/%m/%d (%a) %H:%M').isoformat()
            for j,t in enumerate(session):
                yield dict(bank=b,seq=n,turn=j,date=date,loc=f'{n}.{j}',role=t['role'],text=t['content'])
    for n,x in enumerate(read(OFFICIAL)):
        b=h(['lc-v2',n])[:20]
        for k in s:
            if k.startswith('C'+str(n)+'_'):ix[k]={'bank':b,'i':n,'j':int(k.split('_')[1])}
        history=x['conversation']
        for f,v in history.items():
            if not re.fullmatch(r'session_\d+',f):continue
            date=dt.datetime.strptime(history[f+'_date_time'].replace(' on ',' '),'%I:%M %p %d %B, %Y').isoformat()
            for j,t in enumerate(v):
                txt=t['text']+('\n[image caption] '+t['blip_caption'] if t.get('blip_caption') else '')
                yield dict(bank=b,seq=int(f.split('_')[-1]),turn=j,date=date,loc=t['dia_id'],role=t['speaker'],text=txt)
    assert set(s)==set(ix) and len(ix)==66
    frozen(Z/'route.json',ix)
def ingest():
    B.mkdir(exist_ok=True,parents=True)
    scope=read(Z/'selection.json')
    newlines(B/'history.jsonl',emit(scope))
    n=collections.Counter();banks=set();sessions=set()
    def project():
        for t in lines(B/'history.jsonl'):
            assert set(t)=={'seq','bank','turn','loc','role','text','date'}
            n['turns']+=1;banks.add(t['bank']);sessions.add((t['bank'],t['seq']))
            atoms=list(extract_turn(t))
            assert ''.join(z['text'] for z in atoms)==t['text']
            for atom in atoms:
                n[atom['kind']]+=1
                if atom['kind'] in ['filler','private']:continue
                assert not personal(atom['text'])
                yield atom
    newlines(B/'atoms.jsonl',project())
    assert len(banks)==32 and len(sessions)==1346
    meta=dict(stats=n,sessions=len(sessions),banks=len(banks),sources={'s':sha(DATA/SRC['s']),'locomo':sha(OFFICIAL)},
              digest={name:sha(B/name) for name in ('history.jsonl','atoms.jsonl')})
    frozen(B/'ingested.json',meta)
    print(meta,flush=True)
def pack():
    """Passages for an index are built independently of any future question."""
    from itertools import groupby
    for _,items in groupby(lines(B/'atoms.jsonl'),lambda r:(r['bank'],r['seq'],r['turn'])):
        part=[]
        for x in items:
            if part and (part[-1]['end']!=x['start'] or x['end']-part[0]['start']>470 or
                         personal(''.join(c['text'] for c in part)+x['text'])):
                yield merge(part);part=[]
            part.append(x)
        if part:yield merge(part)
def merge(a):
    return dict(a[0],end=a[-1]['end'],text=''.join(z['text'] for z in a),members=[z['id'] for z in a])
def embed_batch(batch):
    from team_memory.session_semantic import encoder
    return encoder()(batch)
def encode():
    import numpy as np
    assert read(B/'ingested.json')['digest']['atoms.jsonl']==sha(B/'atoms.jsonl')
    newlines(B/'passages.jsonl',pack())
    texts=[r['role']+': '+r['text'].strip() for r in lines(B/'passages.jsonl')]
    uniq=list(dict.fromkeys(texts));lookup={v:i for i,v in enumerate(uniq)}
    print('encoding',len(texts),'passages',len(uniq),'unique',flush=True)
    vec=[]
    with ft.ProcessPoolExecutor(max_workers=7) as pool:
        for i,v in enumerate(pool.map(embed_batch,[uniq[k:k+400] for k in range(0,len(uniq),400)])):
            vec.append(v)
            if i%20==0:print(i,flush=True)
    out=np.vstack(vec)[[lookup[t] for t in texts]]
    assert out.shape==(len(texts),384) and np.allclose(np.linalg.norm(out,axis=1),1,atol=1e-5)
    if (B/'vectors.npy').exists():assert np.array_equal(np.load(B/'vectors.npy'),out)
    else:np.save(B/'vectors.npy',out)
    frozen(B/'vectors.json',{name:sha(B/name) for name in ('passages.jsonl','vectors.npy')})
if __name__=='__main__':
    for action in sys.argv[1:]:{'ingest':ingest,'encode':encode}[action]()
