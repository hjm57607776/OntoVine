"""Freeze the entire history projection before releasing any of the test questions."""
from benchmarks.terra66_ingest import *
from itertools import groupby
from collections import Counter,defaultdict
from formation.grounded_scope import compare_profiles,describe
from formation.grounded_threads import diversify,terms,allowed,same,compatible
from team_memory.session_recall import _features,keywords,_assistant
import random,numpy as np
def verify():
    manifest=read(B/'manifest.json')
    for f,sig in (read(B/'ingested.json')['digest']|read(B/'vectors.json')).items():assert sha(B/f)==sig
    rev=read(B/'dream.json')
    assert set(rev)==set(manifest['banks']) and len(rev)==32
    for bank,sig in manifest['banks'].items():
        folder=B/'banks'/bank;info=read(folder/'index.json')
        assert sha(folder/'index.json')==sig and sha(folder/'challenge.json')==info['challenge']
        for name,digest in info['hashes'].items():assert sha(folder/(name+'.jsonl'))==digest
        assert sha(folder/'cycle.json')==rev[bank]['digest'] and not rev[bank]['changed']
    frozen(Z/'frozen.json',{n:sha(B/n) for n in ['ingested.json','manifest.json','vectors.json','dream_votes.json','dream.json','deeper/checked.json','deeper/approved_for_search.json']})
def unlock():
    verify()
    route=read(Z/'route.json')
    lme={x['i']:k for k,x in route.items() if k.startswith('L')}
    items={lme[i]:t['question'] for i,t in enumerate(cases(DATA/SRC['s'])) if i in lme}
    lc=read(OFFICIAL)
    for k,r in route.items():
        if k.startswith('C'):items[k]=lc[r['i']]['qa'][r['j']]['question']
    qs=[dict(key=k,question=q,bank=route[k]['bank']) for k,q in items.items()]
    requested={r['bank'] for r in qs}
    assert len(qs)==66 and set(items)==set(route)
    assert requested=={r['bank'] for r in route.values()} and requested<=set(read(B/'manifest.json')['banks'])
    random.Random(7103).shuffle(qs)
    frozen(Z/'questions.json',qs)
def is_multiple(q):
    return bool(re.search(r'\b(?:techniques|different|various|ways|activities|suggestions|what are|what were|ingredients|methods|processes|options|all|several|both|compare|across|differences|strategies|approaches)\b|有哪些|哪几|分别|各自|比较|都用|都试|对照|汇总|对比|总结|归纳|不同|每次|多次|梳理',q,re.I))
def retrieve(q,rows,vec,v,groups,links,held,ablate=''):
    """Context can improve ranking; only verbatim authorized passages may enter the answer packet."""
    profile=describe(q);query=terms(q);words=keywords(q)
    query_terms=set(words);n=max(1,len(query_terms))
    looking=_assistant(q);multi=is_multiple(q)
    if len({r['bank'] for r in rows})>1:raise PermissionError('unauthorized mixture')
    mask=[i for i,r in enumerate(rows) if allowed(r)]
    if not mask:return dict(records=[],conflicts=0,multiple=multi)
    if len(mask)!=len(rows):
        rows=[rows[i] for i in mask];vec=np.asarray(vec)[mask]
    ordered={z['id']:z for z in rows};assert len(ordered)==len(rows)
    docs=[{'turns':[['assistant' if r['role']=='assistant' else 'user',r['role']+': '+r['text']]]} for r in rows]
    feat=_features(q,docs)
    sim=vec@v
    lex=[r['peaks'][0][0] for r in feat]
    top=max(lex) or 1.
    counts=Counter();scores={};status={};titles={}
    for i,r in enumerate(rows):
        k=r['id']
        state=compare_profiles(profile,r['profile'])['status'] if ablate!='scope' else 'unknown'
        status[k]=state
        if state=='conflict':counts['conflict']+=1;continue
        if r['title'] not in titles:titles[r['title']]=set(keywords(r['title']))
        focus=len(query_terms&titles[r['title']])/n
        bonus=0
        if r['bindings'] and k not in held and ablate!='relations':
            shared=terms(r['bindings']) & query
            if shared:bonus=min(.085,.023*len(shared))
        body=r['text']
        cosine=max(0.,(float(sim[i])-.33)/.5)
        score=.51*cosine+.39*lex[i]/top+.105*focus+bonus+.055*(state=='compatible')
        if looking:
            if r['role']=='assistant':score+=.041
            elif r['role']=='user':score*=.8
        if r['kind']=='statement':score+=.013
        if body.strip().endswith('?'):score*=.87
        if r['role'] not in ('user','assistant') and r['role'].casefold() in q.casefold():score+=.021
        scores[k]=score
    if not scores:return dict(records=[],conflicts=counts['conflict'],multiple=multi)
    base=scores.copy();related={}
    if ablate!='lists':
        for k in sorted(base,key=base.get,reverse=True)[:7]:
            r=ordered[k]
            for gid in r['lists']:
                g=groups[gid]
                title_words=set(keywords(g['title']))
                shared=query_terms&title_words
                if not shared or not (multi or len(shared)>=2):continue
                if len(g['panels'])>16:continue
                for j,pid in enumerate(g['panels']):
                    if pid not in base or pid==k:continue
                    candidate=.36*base[pid]+.62*base[k]+min(.09,.04*len(shared))-.002*j
                    if scores[pid]<candidate:scores[pid]=candidate;related[pid]=k
    # Spend the candidate budget on distinct quotations, keeping the best copy.
    ranked=[];seen=set()
    for k in sorted(scores,key=scores.get,reverse=True):
        fingerprint=same(ordered[k])
        if fingerprint in seen:continue
        seen.add(fingerprint)
        ranked.append((scores[k],k))
        if len(ranked)==100:break
    scatter=multi and ablate!='threads'
    picks=diversify(ranked,ordered,links,multiple=scatter)
    assert len(picks)==len(set(picks))<=6
    selected=[]
    for k in picks:
        r=ordered[k]
        assert len(r['text'])<=470 and not personal(r['text']) and r['kind']!='request'
        # Links can predate revocation. Even counts must respect the current scope.
        neighbours={edge['target'] for edge in links.get(k,()) if edge['target'] in scores
                    and ordered[edge['target']]['seq']!=r['seq'] and compatible(r,ordered[edge['target']])}
        selected.append(dict(id=k,loc=r['loc'],start=r['start'],end=r['end'],role=r['role'],date=r['date'],kind=r['kind'],
                             text=r['text'].strip(),score=round(scores[k],5),status=status[k],
                             group=related.get(k),neighbours=len(neighbours),edges=bool(r['bindings']) and k not in held))
    return dict(records=selected,conflicts=counts['conflict'],multiple=scatter)
def run():
    verify()
    questions=read(Z/'questions.json')
    vectors=np.load(B/'vectors.npy',mmap_mode='r')
    qv=embed_batch(['Represent this sentence for searching relevant passages: '+t['question'] for t in questions])
    review=read(B/'dream.json');output={};offset=0
    for bank,items in groupby(lines(B/'passages.jsonl'),lambda r:r['bank']):
        folder=B/'banks'/bank;rs=list(lines(folder/'memory.jsonl'))
        assert [z['id'] for z in rs]==[z['id'] for z in items] and all(z['bank']==bank for z in rs)
        allowed=read(B/'deeper/approved_for_search.json').get(bank,{})
        for r in rs:
            extra=allowed.get(r['id'],[])
            if extra:r['bindings']+=' '+' '.join(t for edge in extra for t in edge[::2])
        vec=vectors[offset:offset+len(rs)];offset+=len(rs)
        links={r['id']:r['neighbours'] for r in lines(folder/'links.jsonl')}
        groups={g['id']:g for g in lines(folder/'lists.jsonl')}
        for i,item in enumerate(questions):
            if item['bank']==bank:
                output[i]=retrieve(item['question'],rs,vec,qv[i],groups,links,set(review[bank]['held']))
    assert offset==len(vectors) and len(output)==66
    ranked=[output[i] for i in range(66)]
    frozen(Z/'matches.json',ranked)
    blind=[dict(question=q['question'],quotes=[t['role']+': '+t['text'] for t in r['records']]) for q,r in zip(questions,ranked,strict=True)]
    for n in range(3):frozen(Z/'read'/f'set{n}.json',blind[n*22:(n+1)*22])
    print('ready',len(blind),'x 6',offset,'passages')
if __name__=='__main__':
    for cmd in sys.argv[1:]:{'unlock':unlock,'run':run,'verify':verify}[cmd]()
