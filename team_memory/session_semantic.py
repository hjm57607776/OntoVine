"""Optional English BGE reranking of only local authorized evidence windows."""
from pathlib import Path
from functools import lru_cache
import hashlib,sys
from team_memory import retrieval
from team_memory.session_recall import _assistant
ROOT=retrieval.ROOT/'bge-en'
FILES={'tokenizer.json':'d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66',
       'model_quantized.onnx':'6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4'}

@lru_cache(maxsize=1)
def encoder():
    for key,sha in FILES.items():
        if hashlib.sha256((ROOT/key).read_bytes()).hexdigest()!=sha:
            raise ValueError("英文向量模型校验失败")
    vector = retrieval.ROOT / 'vector'
    if sys.prefix == sys.base_prefix and vector.is_dir() and str(vector) not in sys.path:
        sys.path.insert(0, str(vector))
    import numpy as np,onnxruntime as ort
    from tokenizers import Tokenizer
    tok=Tokenizer.from_file(str(ROOT/'tokenizer.json')).compile()
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=1
    model=ort.InferenceSession(str(ROOT/'model_quantized.onnx'),sess_options=opts,providers=['CPUExecutionProvider'])
    def encode(texts):
        arr=[tok.encode(t[:1500]).ids for t in texts]
        vec=[None]*len(arr)
        order=sorted(range(len(arr)),key=lambda i:len(arr[i]))
        for offset in range(0,len(arr),10):
            keys=order[offset:offset+10]
            length=min(140,max(len(arr[k]) for k in keys))
            data=np.zeros((len(keys),length),dtype='int64')
            for j,k in enumerate(keys):
                ids=arr[k]
                data[j,:min(len(ids),length)]=ids if len(ids)<=length else ids[:length-1]+ids[-1:]
            inputs={'input_ids':data,'attention_mask':(data!=0).astype('int64'),'token_type_ids':np.zeros_like(data)}
            feats=model.run(None,inputs)[0][:,0,:]
            feats=feats/np.linalg.norm(feats,axis=1,keepdims=True)
            for j,k in enumerate(keys):vec[k]=feats[j]
        return np.stack(vec)
    return encode

def rerank(question,sessions,rows):
    """Combine relative sparse weights with cosine similarity, no absolute acceptance cutoff."""
    top=sorted(rows,key=lambda r:-r['role'])[:16]
    ids=[];texts=['Represent this sentence for searching relevant passages: '+question]
    looking=_assistant(question)
    for r in top:
        raw=sessions[r['index']]['turns']
        weighted=sorted(r['peaks'],key=lambda x:-x[0])
        which=[n for s,n,role in weighted if role=='user'][:2]
        if looking:which.extend([n for s,n,role in weighted if role=='assistant'][:1])
        for i in which:
            ids.append((r['index'],i));texts.append(raw[i][1])
    result=encoder()(texts)
    sims=dict(zip(ids,(result[1:]@result[0]).tolist()))
    scale=max((r['role'] for r in rows),default=0.) or 1.
    base=max((r['whole'] for r in rows),default=0.) or 1.
    for r in rows:
        cos={i:sims[r['index'],i] for _,i,_ in r['peaks'] if (r['index'],i) in sims}
        r['sims']=cos
        lexical=.76*r['role']/scale+.24*r['whole']/base
        r['semantic']=.50*lexical+.50*max(0.,(max(cos.values(),default=0.)-.33)/.5)
