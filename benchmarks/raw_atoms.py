"""Blind, append-only input bridge. The selected quotations come from this run's raw files."""
from benchmarks.raw_source import *
from team_memory.session_organize_v2 import review
from team_memory.session_day_v3 import normalize
def display(k,more=False):
    x=get(k,'windows')
    q=x['question'];print('\n'+k,x['date'][:10],q)
    top=12 if _multi(q) else 8
    limit=3100 if _multi(q) else 1990
    if more:top=80;limit=22000
    count=0
    for row in x['lines'][:top]:
        if count>limit:break
        txt=row['quote'].replace('\n',' ')
        print(str(row['n'])+row['role'][0],row['date'][:10],txt)
        count+=len(txt)
def _multi(q):
    return re.search(r'how many|overall|in total|how much|which|list |events|earlier|first|how long|have passed|in order',q,re.I)
def consume(k,body,tag='atoms'):
    x=get(k,'windows')
    facts=[];transform=[]
    for entry in body.split('|'):
        if entry=='-':continue
        for v in ([entry] if ':' in entry else entry.split(',')):
            n,_,claim=v.strip().partition(':');n=int(n)
            assert 1<=n<=len(x['lines']),(k,n)
            l=x['lines'][n-1]
            text=claim.strip() if claim.strip() else l['quote']
            hint=normalize(l,text)
            if hint:transform.append(hint);text=hint['normalized']
            if [n,text] not in facts:facts.append([n,text])
    assert len(facts)<=16
    verified=review(x,dict(facts=facts),lambda s,p:dict(hold=[],repair=[]))
    save(k,tag,dict(raw=body,items=facts,normalizations=transform,**verified,window_sha=sha(x)))
def waiting(n,folder='atoms',after='windows'):
    return [k for k in allkeys([n]) if not path(k,folder).exists() and path(k,after).exists()]
def upload(n):
    data=sys.stdin.read().strip()
    for line in data.splitlines():
        if not line.strip():continue
        k,body=line.strip().split('|',1)
        assert k in allkeys([n])
        consume(k,body)
def batch(n,size):
    todo=waiting(n)
    print('ready',len(todo),'saved',len(list((R/'atoms').glob(n[0]+'*.json'))))
    for k in todo[:int(size)]:display(k)
if __name__=='__main__':
    sys.stdin.reconfigure(encoding='utf-8-sig')
    op,n,*args=sys.argv[1:]
    if op=='more':
        for k in n.split(','):display(k,True)
    else:
        assert n in SIZES
        if op in ('save','step'):upload(n)
        if op in ('next','step'):batch(n,args[0] if args else 8)
