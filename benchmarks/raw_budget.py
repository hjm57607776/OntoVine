"""Matched-character ablation. No model calls. Session hit is not correctness."""
from benchmarks.raw_source import *
from itertools import zip_longest
BUDGET=[1500,3000,6000]
POLICIES=['initial','secondary','alternating','spread']
def ranked(a,b,mode):
    if mode=='initial':return a
    if mode=='secondary':return b
    union=[z for pair in zip_longest(a,b) for z in pair if z is not None]
    if mode=='alternating':return union
    if mode!='spread':raise ValueError(mode)
    grouped=collections.defaultdict(list)
    for l in union:grouped[l['session']].append(l)
    return [z for row in zip_longest(*grouped.values()) for z in row if z is not None]
def pack(rows,budget):
    chosen=[];seen=collections.defaultdict(list);used=0
    for l in rows:
        loc=(l['session'],l['turn']);i=l['start'];n=len(l['quote'])
        if n+used>budget:continue
        if any((min(i+n,b)-max(i,a))>=.60*min(b-a,n) for a,b in seen[loc]):continue
        seen[loc].append((i,i+n))
        chosen.append(l['session']);used+=n
    return dict(sessions=list(dict.fromkeys(chosen)),used=used,items=len(chosen))
def candidates(k):
    w=get(k,'windows');e=get(k,'expansion')
    assert w['input_sha']==e['input_sha']
    result={}
    for rule in POLICIES:
        r=ranked(w['lines'],e['lines'],rule)
        result[rule]=[pack(r,b) for b in BUDGET]
    return result
def prepare():
    data={k:candidates(k) for k in allkeys(['s','m'])}
    save('fixed','budget',dict(digest=sha(data),data=data,budget=BUDGET))
def stats():
    # Read target IDs only after every prediction and the selection policy are frozen.
    get('policy','marks');gold=get('gold','marks')
    artifact=get('fixed','budget');data=artifact['data']
    assert sha(data)==artifact['digest']
    result={}
    for key in ['sdev','stest','mtest']:
        target={k:set(g['targets']) for k,g in gold.items() if k.startswith(key[0]) and g['split']==key[1:] and not g['abstain'] and g['targets']}
        result[key]=dict(n=len(target),rows={})
        for p in POLICIES:
            scores=[]
            for j,b in enumerate(BUDGET):
                vals={k:data[k][p][j] for k in target}
                flags={k:target[k]<=set(v['sessions']) for k,v in vals.items()}
                baseline={k:target[k]<=set(data[k]['initial'][j]['sessions']) for k in target}
                assert all(0<=v['used']<=b for v in vals.values())
                scores.append(dict(hits=sum(flags.values()),mean=round(sum(v['used'] for v in vals.values())/len(vals)),
                             gain=sum(not baseline[k] and flags[k] for k in flags),
                             loss=sum(baseline[k] and not flags[k] for k in flags)))
            result[key]['rows'][p]=scores
    winners=[max(POLICIES,key=lambda p:result['sdev']['rows'][p][j]['hits']) for j in range(len(BUDGET))]
    table=dict(winners=winners,stats=result,budgets=BUDGET)
    save('table','budget',table)
    for j,b in enumerate(BUDGET):
        print(b,winners[j],[(key,z['rows']['initial'][j]['hits'],z['rows'][winners[j]][j]['hits'],z['n']) for key,z in result.items()])
if __name__=='__main__':
    {'prepare':prepare,'stats':stats}[sys.argv[1]]()
