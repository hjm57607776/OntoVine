"""Label-free optimizations. Store changed branches only and keep parents immutable."""
from benchmarks.raw_flow import *
from benchmarks.raw_recall import eligible,backref
from team_memory.session_organize_v2 import review
from team_memory.session_focus import _GROUP
import copy
def latest(k,cap=2):
    return next((str(j) for j in range(cap,0,-1) if path(k,'atoms'+str(j)).is_file()),'')
def safe_quote(x,items,old):
    """Quarantined paraphrases never gain approval. Retest the raw citation as its own item."""
    notes=[];facts=[]
    by={r['序号']:r['疑点'] for r in old['quarantine'] if isinstance(r,dict) and '序号' in r}
    for i,(n,c) in enumerate(items,1):
        if i in by and by[i] and all(m.startswith('摘句没有覆盖数值') for m in by[i]):
            raw=x['lines'][n-1]['quote']
            if raw!=c:
                notes.append(dict(n=n,held=c,reason=by[i],proposed=raw));c=raw
        if [n,c] not in facts:facts.append([n,c])
    reviewed=review(x,dict(facts=facts),lambda s,p:dict(hold=[],repair=[]))
    return dict(items=facts,**reviewed,notes=notes,window_sha=sha(x))

def restore(k):
    x,a=source(k)
    if not a['quarantine']:return
    updated=safe_quote(x,a['items'],a)
    if updated['checked']==a['checked']:return
    save(k,'windows1',x)
    save(k,'atoms1',dict(**updated,parent=sha(a),raw=a['raw']))

def compose_additions(k):
    base=latest(k,1);x,a=source(k,base)
    ex=get(k,'expansion');assert ex['input_sha']==x['input_sha']
    r=get(k,'reply'+base)['reply']
    q=x['question']
    why=[]
    if r['status']!='answered':why.append('abstention')
    if eligible(q) and (len(a['checked'])<3 or re.search(r'how many|how much|overall|combined|in total|order|all the|how often',q,re.I)):
        why.append('multiple')
    if backref(q) and not any(x['lines'][n-1]['role']=='assistant' for n,c in a['checked']):
        why.append('speaker')
    if re.search(r'\b(?:still|latest|recent|current|now|originally|before|currently|changed|at first)\b',q,re.I):why.append('update')
    novel=[]
    if why and len(a['checked'])<16:
        seen=set()
        for n,c in a['checked']:
            line=x['lines'][n-1]
            seen.add((line['session'],line['turn'],line['start'],line['quote']))
        # Secondary path looks beyond the initial extraction. Retain omitted parts
        # of the very same turn as well as entirely different sessions.
        for it in ex['lines']:
            if any((j,i)==(it['session'],it['turn']) and
                   (it['quote'] in raw or (raw in it['quote'] and len(raw)>=.7*len(it['quote'])))
                   for j,i,o,raw in seen):continue
            if len(it['quote'].strip())<10:continue
            novel.append(dict(**it,n=len(x['lines'])+1+len(novel)))
            if len(novel)==(10 if 'abstention' in why else 6):break
    return dict(why=why,base=base,extra=novel,parent=sha(a),reply_sha=sha(r))

def plan(k):
    if path(k,'plans').exists():return
    restore(k)
    v=latest(k,1)
    if not path(k,'reply'+v).exists():return
    p=compose_additions(k)
    save(k,'plans',p)
    if not p['extra']:save(k,'second',dict(changed=False,raw='',skipped=True,plan_sha=sha(p)))
def show_extra(k):
    p=get(k,'plans');v=p['base'];x,a=source(k,v)
    print(k,x['date'][:10],x['question'],'max additions',16-len(a['checked']))
    for n,c in a['checked']:
        l=x['lines'][n-1];print('=',l['role'][0],l['date'][:10],c.replace('\n',' '))
    for i,l in enumerate(p['extra'],1):print(str(i)+l['role'][0],l['date'][:10],l['quote'].replace('\n',' '))

def more_atoms(k,body):
    p=get(k,'plans');v=p['base'];x,a=source(k,v)
    assert sha(a)==p['parent']
    if body=='-':
        save(k,'second',dict(changed=False,raw=body,skipped=False,plan_sha=sha(p)));return
    xx=copy.deepcopy(x)
    xx['lines'].extend(p['extra'])
    facts=copy.deepcopy(a['checked']);assert len(facts)<16
    for s in body.split('|'):
        for spec in ([s] if ':' in s else s.split(',')):
            t,_,claim=spec.partition(':')
            pos=int(t);assert 1<=pos<=len(p['extra'])
            l=p['extra'][pos-1]
            item=[l['n'],claim.strip() or l['quote']]
            if item not in facts:facts.append(item)
    if len(facts)>16:raise ValueError('too many additions')
    v2=review(xx,dict(facts=facts),lambda s,p:dict(hold=[],repair=[]))
    if v2['quarantine']:
        a2=safe_quote(xx,facts,v2)
    else:a2=dict(items=facts,**v2,notes=[],window_sha=sha(xx))
    if any(z not in a2['checked'] for z in a['checked']):raise ValueError('dropped accepted fact')
    changed=a2['checked']!=a['checked']
    if changed:
        save(k,'windows2',xx);save(k,'atoms2',dict(**a2,raw=body,parent=sha(a)))
    save(k,'second',dict(changed=changed,raw=body,skipped=False,plan_sha=sha(p)))

def process(op,n,size):
    if op=='prepare':
        for k in allkeys([n]):
            if path(k,'atoms').exists():plan(k)
        return
    if op in ('save','step'):
        for line in sys.stdin.read().strip().splitlines():
            if not line.strip():continue
            k,body=line.strip().split('|',1)
            if k not in allkeys([n]):raise KeyError(k)
            try:more_atoms(k,body)
            except Exception as e:print('REJECTED',k,str(e)[:200])
    if op in ('step','next'):
        todo=[k for k in allkeys([n]) if path(k,'plans').exists() and not path(k,'second').exists()]
        print('pending',len(todo))
        for k in todo[:int(size)]:show_extra(k)

if __name__=='__main__':
    sys.stdin.reconfigure(encoding='utf-8-sig')
    process(*sys.argv[1:])
