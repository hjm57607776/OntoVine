"""Offline, source-bound import of model annotations. Only sandbox drafts, never live approvals."""
from collections import defaultdict
import re
from .organizer_composite import compose_memory
from team_memory.memory_graph import build_graph
from team_memory.memory_dream import review_memories
from team_memory.ontology import norm

def package(rows):
    topics=defaultdict(list)
    for r in rows:topics[r['topic_id']].append(r)
    result={}
    for i,g in topics.items():
        rep=dict(问题=g[0]['question'],原子=[as_atom(r) for r in g],允许直接写入=False,对照=[],待核=[],知识关联=[],关联待核=[])
        out=compose_memory(rep)
        d=out['复合草稿']
        result[i]=dict(title=rep['问题'],members=[r['编号'] for r in d['结论']],held=d['暂缓'],notes=out['待核'])
        assert set(result[i]['members']+d['暂缓'])=={r['id'] for r in g}
    return result

def as_atom(r):
    ref=r['refs'][0]
    return dict(编号=r['id'],版本=r['version'],完整陈述=r['claim'],来源=dict(材料编号=ref['材料编号'],版本=ref['版本']),原话依据=r['refs'])

def ontology(rows):
    """Topic hierarchy and subject navigation. An object's text is a value, never a subclass.
    Distinguish 'topic discusses subject' from the source assertion about that subject.
    """
    catalog=dict(active=[],classes=[],relations=[])
    nodes={};assertions=[]
    def fact(k,what,r,candidate):
        catalog['active'].append(dict(id=k,kind=what,candidate=dict(candidate,依据=[r['id']]),used_ids=[r['id']],evidence=[as_atom(r)]))
    def concept(name,r,parent='',kind='topic'):
        label=norm(name)
        if label in nodes:return nodes[label]
        ident='c'+str(len(nodes)+1)
        d=dict(名称=name,含义=f"{kind} • {name}",上位=parent[1] if parent else '',类型='类别')
        fact(ident,'概念',r,d)
        catalog['classes'].append(dict(d,编号=ident,上位=parent[0] if parent else '',别名=[]))
        nodes[label]=(ident,name)
        return ident,name
    if rows:
        tbase=concept('Knowledge topics',rows[0],kind='index')
        sbase=concept('Subjects discussed',rows[0],kind='index')
        rel=dict(名称='discusses',起点=tbase[1],终点=sbase[1])
        fact('p1','关系',rows[0],rel)
        catalog['relations'].append(dict(rel,编号='p1',起点=tbase[0],终点=sbase[0]))
    groups={}
    for r in rows:
        groups[r['id']]=concept(r['category'],r,tbase,'domain')
    for r in rows:
        topic=concept(r['question'],r,groups[r['id']],'topic')
        if not r.get('triple'):continue
        s,p,o=r['triple']
        focus=concept(s,r,sbase,'focus')
        assertions.append(dict(id=r['id'],topic=topic[0],subject=focus[0],property=p,value=o,loc=r['refs'][0]['位置']))
        if topic!=focus and focus[0] not in {v[0] for v in groups.values()}:
            fact('e'+r['id'],'说法',r,dict(主语=topic[1],关系='discusses',宾语=focus[1],限定=r['id'],极性='肯定'))
    projection=build_graph(rows,catalog)
    projection['facts']=assertions
    assert len(projection['statements'])==len(rows)
    return projection

def dream(rows):
    reviews=[]
    for i in range(0,len(rows),20):
        out=review_memories(rows[i:i+20],limit=20)
        reviews.extend(dict(id=c['target'],check=c['status'],reason=c['reason']) for c in out['checks'])
    assert len(reviews)==len(rows)
    return reviews
