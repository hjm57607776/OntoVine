"""Offline BGE semantic recall. Inputs are projections of currently visible records only."""
import hashlib,re,sys,threading
from collections import OrderedDict
from pathlib import Path
from functools import lru_cache

ROOT=Path(__file__).resolve().parents[1]/'.runtime'
MODEL=ROOT/'bge'
DIGEST={'model_quantized.onnx':'15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc',
        'tokenizer.json':'48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26'}
LOCK=threading.RLock()
CACHE=OrderedDict()
INSTRUCTION='为这个句子生成表示以用于检索相关文章：'
MODES=('hybrid','lexical','vector','exact')
def exact(q):
    return re.fullmatch(r'(?:[KEW]\d+|[A-Z][A-Z0-9]*[-_]\d+)',q.strip(),re.I) is not None

@lru_cache(maxsize=1)
def encoder():
    vector = ROOT / 'vector'
    if sys.prefix == sys.base_prefix and vector.is_dir() and str(vector) not in sys.path:
        sys.path.insert(0, str(vector))
    import numpy as np,onnxruntime as ort
    from tokenizers import Tokenizer
    for name,digest in DIGEST.items():
        if hashlib.sha256((MODEL/name).read_bytes()).hexdigest()!=digest:raise ValueError('模型文件校验失败')
    tok=Tokenizer.from_file(str(MODEL/'tokenizer.json')).compile()
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=2
    model=ort.InferenceSession(str(MODEL/'model_quantized.onnx'),sess_options=opts,providers=['CPUExecutionProvider'])
    def encode(text):
        rec=tok.encode(text)
        # Long entries are split before encoding, the query fits in a single window.
        chunks=[rec.ids[i:i+510] for i in range(1,len(rec.ids)-1,510)]
        vectors=[]
        for chunk in chunks:
            ids=[rec.ids[0],*chunk,rec.ids[-1]]
            data=dict(input_ids=ids,attention_mask=[1]*len(ids),token_type_ids=[0]*len(ids))
            inputs={n.name:np.array([data[n.name]],dtype=np.int64) for n in model.get_inputs()}
            features=model.run(None,inputs)[0]
            v=features[0,0,:] if features.ndim==3 else features[0]
            vectors.append(v/np.linalg.norm(v))
        if not vectors:raise ValueError('没有可编码的正文')
        return np.stack(vectors)
    return encode

def dense_scores(q,pool,category):
    # No persistent copies of the text, inputs, queries, raw series or indexes.
    with LOCK:
        encode=encoder()
        query=encode(INSTRUCTION+q)[0]
        scores={}
        for ident,record in pool.items():
            fields=('title','topic','tags','rule','scope','limits') if category in ('card','topic') else ('title','tags','condition','action','reason','stop')
            text=' '.join(record[k] for k in fields)
            if category=='topic':text+=' '+record['next']
            if 'trace' in record:text+=' '+record['trace']['issue']
            sig=hashlib.sha256(text.encode('utf8')).digest()
            key=(category,ident,record.get('version',record.get('rev')),sig)
            if key not in CACHE:
                CACHE[key]=encode(text)
                if len(CACHE)>2000:CACHE.popitem(last=False)
            else:CACHE.move_to_end(key)
            scores[ident]=float((CACHE[key]@query).max())
        return scores

def combine(q,eligible,hits,category,mode):
    if mode not in MODES:raise ValueError('请选择检索方式。')
    if not q:return dict(hits=hits,mode='list')
    if mode=='exact' and not exact(q):
        phrase=q.casefold()
        def literal(r):
            parts=[x for k,x in r.items() if k in ('title','tags','condition','action','reason','stop','rule','scope','limits','topic','next')]
            if 'trace' in r:parts.append(r['trace']['issue'])
            return any(isinstance(x,str) and phrase in x.casefold() for x in parts)
        return dict(hits=[dict(x,match='原句') for x in eligible if literal(x)],mode='exact')
    if exact(q):return dict(hits=[dict(r,match='编号') for r in hits],mode='exact')
    def lexical(reason=''):
        return dict(hits=[dict(r,match='关键词') for r in hits],mode='lexical',notice=reason)
    if mode=='lexical':return lexical()
    if not eligible:return dict(hits=[],mode=mode)
    ident='code' if category in ('card','topic') else 'id'
    pool={r[ident]:r for r in eligible}
    try:scores=dense_scores(q,pool,category)
    except Exception:
        if mode=='vector':return dict(hits=[],mode='unavailable',notice='本机向量检索未就绪。可切回关键词或混合检索。')
        return lexical('本机向量检索未就绪，本次仅使用关键词。')
    # Teaching corpus parameters. A distant nearest neighbour need not be returned.
    floor=.50 if len(q.strip())<=3 else (.455 if category=='method' else .42)
    minimum=max(floor,max(scores.values())-.055)
    semantic=[k for k in sorted(scores,key=scores.get,reverse=True) if scores[k]>=minimum]
    vrank={k:i for i,k in enumerate(semantic,1)}
    lrank={} if mode=='vector' else {r[ident]:i for i,r in enumerate(hits,1)}
    ids=list(dict.fromkeys([*lrank,*vrank]))
    def order(k):
        rrf=sum(1/(60+r[k]) for r in (lrank,vrank) if k in r)
        return (-rrf,-int(k in vrank and scores[k]>=.52),lrank.get(k,10**9),-scores[k])
    combined=[]
    for k in sorted(ids,key=order):
        label='关键词和语义' if k in vrank and k in lrank else ('语义相近' if k in vrank else '关键词')
        combined.append(dict(pool[k],match=label))
    return dict(hits=combined,mode=mode)
