"""Topic neighbours are navigation hints only. They never become evidence or causal statements."""
from collections import defaultdict,Counter
from math import log
import json
import re
from team_memory.session_recall import keywords
from .knowledge_history import personal
_GENERIC=set('great sound really work interest exciting nice thing helpful love ask friend effect problem answer question way make good lot thanks working conversation'.split())
def terms(s):
    ascii_t=set(k for k in keywords(s) if len(k)>2 and k not in _GENERIC and not k.isnumeric())
    zh={seg[i:i+2] for seg in re.findall(r'[一-鿿]+',s) for i in range(len(seg)-1)}
    return ascii_t|zh
def allowed(r):
    return (r.get('eligible',True) is True and r.get('active',True) is True and r.get('visible',True) is True
            and r.get('kind') not in ('private','filler','request','hold') and not personal(r['text']) and not personal(r.get('title') or ''))
def same(r):
    # Explicit sources and scope profiles may be nested JSON with reordered keys.
    context=json.dumps([r.get('origin'),r.get('profile',{})],sort_keys=True,ensure_ascii=False)
    return (' '.join(r['text'].split()),r.get('role'),r.get('title'),context)
def compatible(a,b):
    from .grounded_scope import compare_profiles,describe
    x=a.get('profile') or describe(a['text'])
    y=b.get('profile') or describe(b['text'])
    return all(compare_profiles(q,s)['status']!='conflict' for q,s in ((x,y),(y,x)))
def build(passages, *, max_links=4):
    """Link distinct authorized sessions with two fairly specific terms, retaining distinct origins."""
    if not 1<=max_links<=16:raise ValueError('link budget')
    banks=defaultdict(list)
    for r in passages:
        if allowed(r):
            banks[r['bank']].append(r)
    for bank,items in banks.items():
        if len({r['id'] for r in items})!=len(items):raise ValueError('duplicate passage')
        index=defaultdict(list);words={};observed={}
        for i,r in enumerate(items):
            observed[i]=terms(r['text'])
            words[i]=observed[i]|terms(r.get('title',''))
            for t in words[i]:index[t].append(i)
        size=len(items)
        for i,row in enumerate(items):
            scores=Counter()
            for term in sorted(words[i]):
                posting=index[term]
                if not 2<=len(posting)<=max(6,min(42,size*.07)):continue
                weight=log((size+1)/len(posting))
                for j in posting:
                    other=items[j]
                    if i!=j and other['seq']!=row['seq'] and ' '.join(other['text'].split())!=' '.join(row['text'].split()):
                        scores[j]+=weight
            chosen=[];seen=set()
            for j,_ in scores.most_common():
                other=items[j];common=words[i]&words[j]
                if len(common)<2 or not observed[i]&observed[j] or other['seq'] in seen:continue
                if not any(len(index[t])<=max(4,min(28,size*.04)) for t in observed[i]&observed[j]):continue
                if not compatible(row,other):continue
                chosen.append(dict(target=other['id'],session=other['seq'],shared=sorted(common,key=lambda k:(len(index[k]),k))[:5]))
                seen.add(other['seq'])
                if len(chosen)>=max_links:break
            if chosen:yield dict(bank=bank,id=row['id'],neighbours=chosen)
def diversify(ranked,by_id,links,*,multiple,limit=6):
    """Score candidates independently; a linked source still needs support from the query."""
    if not ranked:return []
    if len({by_id[k]['bank'] for _,k in ranked})!=1:raise PermissionError('cross-bank retrieval')
    ranked=[(s,k) for s,k in ranked if allowed(by_id[k])]
    if not ranked:return []
    high=ranked[0][0];pool=dict((k,float(s)) for s,k in ranked)
    if multiple:
        for _,k in ranked[:5]:
            for edge in links.get(k,()):
                dest=edge['target']
                if (dest in pool and pool[dest]>=high*.58 and compatible(by_id[k],by_id[dest])
                        and ' '.join(by_id[k]['text'].split())!=' '.join(by_id[dest]['text'].split())):
                    pool[dest]=min(pool[dest]+.045,dict((key,s) for s,key in ranked)[dest]+.06)
    picked=[];sessions=Counter();taken=set()
    while pool and len(picked)<limit:
        def priority(k):
            r=by_id[k]
            spread=.075*min(2,sessions[r['seq']]) if multiple else 0
            return pool[k]-spread
        k=max(pool,key=priority);del pool[k]
        r=by_id[k];fingerprint=same(r)
        if fingerprint in taken:continue
        taken.add(fingerprint);picked.append(k);sessions[r['seq']]+=1
    return picked
