"""Retrieve original passages via two routes: source text, then approved memory/graph links."""
import math
import re
from collections import Counter,defaultdict
import numpy as np
from team_memory.session_recall import keywords,_assistant
from team_memory.memory_graph_recall import expand
from formation.grounded_scope import describe,compare_profiles

class Lexicon:
    def __init__(self,texts):
        self.texts=texts
        self.terms=[Counter(keywords(t)) for t in texts]
        self.lengths=[sum(c.values()) for c in self.terms]
        self.avg=sum(self.lengths)/max(1,len(texts)) or 1
        self.df=Counter(t for c in self.terms for t in c)
        self.idf={t:math.log((len(texts)+1)/(n+.5)) for t,n in self.df.items()}

    def score(self,q):
        terms=list(dict.fromkeys(keywords(q)))
        results=[]
        for bag,n in zip(self.terms,self.lengths):
            val=sum(self.idf.get(t,0)*bag[t]*2.3/(bag[t]+1.3*(.4+.6*n/self.avg)) for t in terms if bag[t])
            results.append(val)
        v=np.array(results,dtype=float)
        return v/max(v.max(initial=0),1.e-8)

def dense(v,x):
    scores=np.maximum(0,v@x-.27)
    return scores/max(scores.max(initial=0),1.e-7)

def top(scores,n):
    return [int(i) for i in np.argsort(-scores,kind='stable')[:n]]

class MemoryReader:
    def __init__(self,bank,units,raw_vectors,memory,atom_vectors):
        if any(x['bank']!=bank for x in units) or any(not r['id'].startswith(bank+'.') for r in memory['rows']):
            raise PermissionError('mixed source banks')
        self.bank=bank
        self.units=units
        self.mem=memory
        self.rows=memory['rows']
        self.by_id={r['id']:r for r in self.rows}
        self.index={u['id']:i for i,u in enumerate(units)}
        self.by_atom={r['id']:i for i,r in enumerate(self.rows)}
        if any(i not in self.index for g in memory['locate'].values() for i in g):raise PermissionError('stale source')
        self.v=raw_vectors
        self.av=atom_vectors
        assert self.v.shape==(len(units),384) and self.av.shape==(len(self.rows),384)
        self.lex=Lexicon([r['text'] for r in units])
        self.alex=Lexicon([r['question']+' '+r['category']+' '+r['claim'] for r in self.rows])
        self.source_selected=set(i for values in memory['selected'].values() for i in values)
        self.atoms=defaultdict(list)
        for k,v in memory['locate'].items():
            for u in v:self.atoms[u].append(k)
        self.sessions=defaultdict(list)
        for i,u in enumerate(units):self.sessions[u['seq']].append(i)
        self.prefix=bank.startswith('B')
    def retrieve(self,q,vector,limit=6):
        raw=self.lex.score(q)*.45+dense(self.v,vector)*.55
        # A document's best passage helps place fragments that omit the subject.
        scoped=np.zeros(len(raw))
        for seq,idx in self.sessions.items():
            scoped[idx]=.75*np.max(raw[idx])+.25*np.mean(sorted(raw[idx],reverse=True)[:3])
        source=.86*raw+.14*scoped
        empty=dict(source=[self.units[i]['id'] for i in top(source,limit)],added=[],paths={})
        if not self.rows:return dict(empty,nograph=empty['source'],ours=empty['source'])
        source+=np.array([.025 if u['id'] in self.source_selected else 0. for u in self.units])
        atoms=.50*dense(self.av,vector)+.50*self.alex.score(q)
        profile=describe(q)
        def allowed(k):
            return compare_profiles(profile,describe(self.by_id[k]['claim']))['status']!='conflict'
        seeds=[self.rows[i]['id'] for i in top(atoms,10) if atoms[i]>.20 and allowed(self.rows[i]['id'])][:5]
        links=expand(q,self.rows,self.mem['graph'],seeds,limit=15,hops=2)
        extra=[k for k in links['added'] if allowed(k)]
        def project(keys):
            boost=np.zeros(len(source))
            for k in keys:
                r=self.by_id[k]
                strength=atoms[self.by_atom[k]]
                for other in self.mem['topics'][r['topic_id']]['members']:
                    if other!=k and not allowed(other):continue
                    value=strength if other==k else .56*strength+.44*atoms[self.by_atom[other]]
                    weight=(.18 if other==k else .10) if k in seeds else (.135 if other==k else .075)
                    for u in self.mem['locate'][other]:
                        i=self.index[u]
                        boost[i]=max(boost[i],value*weight)
            return [self.units[i]['id'] for i in top(source+boost,limit)]
        return dict(empty,ours=project(seeds+extra),nograph=project(seeds),seeds=seeds,
                    expansion=extra,trail={k:v for k,v in links['paths'].items() if k in extra})
