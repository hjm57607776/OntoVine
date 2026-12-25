"""Search frozen unlabelled dialogue banks. No access to reference answers, evidence IDs or prior grades."""
from benchmarks.terra66_ingest import *
from benchmarks.terra66_recall import retrieve,verify
from formation.dialogue_evidence import admissible,windows,select
from formation.grounded_scope import describe,compare_profiles
from reflect_bridge.edition11 import Edition11
from itertools import groupby
from functools import lru_cache
import numpy as np
OUT=Z.parent/'public_knowledge_10'
U=OUT/'windows'

def seal():
    verify()
    for path,d in read(U/'locked.json').items():assert sha(U/path)==d
    sources=read(B/'ingested.json')['sources']
    assert sources=={'s':sha(DATA/SRC['s']),'locomo':sha(OFFICIAL)}
    info={'history':sha(B/'history.jsonl'),'clean':sha(Z/'frozen.json'),'windows':sha(U/'locked.json')}
    counts=collections.Counter(p['bank'] for p in lines(B/'passages.jsonl'))
    assert len(counts)==32
    info.update(banks=counts,inputs=sha(Z/'questions.json'))
    frozen(OUT/'verified_current.json',info)
    p=Index()
    for bank in counts:p.load(bank)
    print('verified',len(counts),sum(counts.values()))

def files(bank):
    return [B/'banks'/bank/(s+'.jsonl') for s in ['memory','lists','links']]+[B/'dream.json',B/'deeper/approved_for_search.json']

class Index:
    def __init__(self):
        counts=read(OUT/'verified_current.json')['banks']
        self.offsets={};n=0
        for bank,items in groupby(lines(B/'passages.jsonl'),lambda x:x['bank']):
            ids=[m['id'] for m in items]
            assert bank not in self.offsets and len(ids)==counts[bank]
            self.offsets[bank]=(n,ids);n+=len(ids)
        self.vec=np.load(B/'vectors.npy',mmap_mode='r')
        self.dv=np.load(U/'doc.npy',mmap_mode='r')
        self.access=read(U/'positions.json')
        assert n==len(self.vec)
        self.hist={(r['bank'],r['loc']):r for r in lines(B/'history.jsonl')}
        assert len(self.hist)==16612

    @lru_cache(maxsize=3)
    def load(self,bank):
        offset,ids=self.offsets[bank];folder=B/'banks'/bank
        desc=read(folder/'index.json')
        paths=files(bank)
        initial=[sha(p) for p in paths]
        assert initial[:3]==[desc['hashes'][p.stem] for p in paths[:3]]
        assert sha(folder/'index.json')==read(B/'manifest.json')['banks'][bank]
        assert initial[3:]==[read(Z/'frozen.json')[str(p.relative_to(B)).replace(chr(92),'/')] for p in paths[3:]]
        rs=list(lines(paths[0]))
        assert [r['id'] for r in rs]==ids and all(r['bank']==bank for r in rs)
        groups={g['id']:g for g in lines(paths[1])}
        links={r['id']:r['neighbours'] for r in lines(paths[2])}
        held=set(read(paths[3])[bank]['held'])
        edges=read(paths[4]).get(bank,{})
        for r in rs:
            ext=edges.get(r['id'],[])
            if ext:r['bindings']+=' '+' '.join(t for edge in ext for t in edge[::2])
        v=self.vec[offset:offset+len(rs)]
        ws=dv=None
        if bank in self.access:
            ws=list(windows(rs,describe('')))
            assert [w[0] for w in ws]==self.access[bank]['ids']
            start=self.access[bank]['start'];dv=self.dv[start:start+len(ws)]
        return rs,v,groups,links,held,ws,dv,initial

    def reader(self,bank,question):
        rs,v,groups,links,held,ws,dv,initial=self.load(bank)
        byid={r['id']:r for r in rs}
        orig=describe(question)
        def permitted(r):
            return (r['bank']==bank and admissible(r) and
                    compare_profiles(orig,r['profile'])['status']!='conflict')
        def collect(q):
            query_v=embed_batch(['Represent this sentence for searching relevant passages: '+q])[0]
            hits=retrieve(q,rs,v,query_v,groups,links,held)['records']
            if ws is None:return [[r['id']] for r in hits]
            return [[s['id'] for s in w['sources']] for w in select(q,describe(q),rs,ws,dv,query_v,{p['id']:p['score'] for p in hits})]
        def card(keys,review=None):
            group=[byid[i] for i in keys]
            if not group or not all(map(permitted,group)):return None
            if len({r['seq'] for r in group})!=1:raise PermissionError('cross-session splice')
            signature=keys
            if review is not None:
                from formation.dialogue_completion import complete_group
                updated=complete_group(group,self.hist,rs,permitted,indexed=review)
                if updated!=group:
                    signature=[keys,[(r['end'],r.get('continuation'),r['text']) for r in updated]]
                    group=updated
            refs=[];text=[]
            for r in group:
                row=self.hist[bank,r['loc']]
                if row['role']!=r['role'] or row['text'][r['start']:r['end']].strip()!=r['text'].strip():
                    raise PermissionError('source drift')
                text.append(f"[{r['loc']}] {r['role']}: "+r['text'].strip())
                refs.append(dict(材料编号=str(r['seq']),位置=r['loc'],摘句=r['text'].strip(),起点=r['start'],终点=r['end']))
            return dict(id=bank+'-'+h(signature),claim='\n'.join(text),version=1,limits=[],explanations=[],refs=refs,question='',keys=keys)
        pool={};allread={};original=collect(question)
        def visible():
            if initial!=[sha(p) for p in files(bank)]:raise PermissionError('bank changed')
            return [card(x) for x in pool.values()]
        class Dialogue(Edition11):
            def select(self,q,rows):
                ordered={r['id']:r for r in rows}
                seeds=[ordered[k] for k in pinned]
                return (seeds+[r for r in super().select(question,rows) if r['id'] not in pinned])[:16]
            @staticmethod
            def fact(r):
                f=Edition11.fact(r)
                f['context']='Conversation '+r['refs'][0]['材料编号']+' · '+byid[r['keys'][0]]['date']
                return f
        pinned=[]
        engine=Dialogue(visible)
        def search(q):
            extra=collect(q) if q.strip()!=question.strip() else []
            pinned.clear()
            seen=set()
            for ids in original+extra:
                row=card(ids)
                if row is None or set(ids)<=seen:continue
                pool[row['id']]=ids
                pinned.append(row['id']);seen.update(ids)
            # Only expand from the same original speaker turn or explicitly grouped list.
            if ws is None:
                starts=[byid[i] for i in sorted(seen)]
                wanted={(r['seq'],r['turn']) for r in starts}
                listids={a for r in starts for a in r['lists']}
                for r in rs:
                    if r['id'] in seen or not ((r['seq'],r['turn']) in wanted or listids.intersection(r['lists'])):continue
                    if len(pool)>=56:break
                    c=card([r['id']])
                    if c is not None:pool[c['id']]=c['keys']
            facts=engine.search(q)
            for f in facts:
                group=engine.readset[f['id']]
                allread[f['id']]=dict(locs=[x['位置'] for x in group['refs']],id=group['id'],keys=group['keys'])
            return facts
        reviewed={}
        def reread(scope,query,cards,edition):
            if scope!=bank or query!=question or edition not in ('r1','r2'):
                raise PermissionError('different reader scope')
            ids=[f['id'] for f in cards]
            if len(ids)>16 or len(ids)!=len(set(ids)) or not set(ids)<=engine.readset.keys():
                raise PermissionError('invalid read set')
            groups=engine.resolve(ids)
            review={} if edition=='r1' else {'seen':frozenset(k for g in groups for k in g['keys'])}
            result=[]
            for f,g in zip(cards,groups):
                if f['text']!=g['claim']:raise PermissionError('changed quote')
                checked=card(g['keys'],review)
                if checked==g:
                    result.append(f)
                    continue
                fact=Dialogue.fact(checked)
                reviewed[fact['id']]=(g['keys'],review,checked)
                allread[fact['id']]=dict(locs=[x['位置'] for x in checked['refs']],id=checked['id'],
                                         keys=g['keys'],refs=checked['refs'])
                result.append(fact)
            return result
        search.reread=reread
        def resolve(ids):
            engine.resolve([i for i in ids if i not in reviewed])
            for keys,review,expected in reviewed.values():
                if card(keys,review)!=expected:raise PermissionError('re-read source changed')
            return {'used':[allread[i] for i in ids],'read':allread}
        return search,resolve

if __name__=='__main__':
    if sys.argv[1]=='seal':seal()
    else:
        index=Index()
        for line in sys.stdin.buffer:
            x=json.loads(line)
            if 'start' in x:
                search,resolve=index.reader(x['start'],x['q']);out=True
            elif 'search' in x:out=search(x['search'])
            else:out=resolve(x['ids'])
            print(enc(out).decode('utf8'),flush=True)
