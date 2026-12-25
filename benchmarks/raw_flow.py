"""Single-subject, append-only Terra interface for ontology, publication and reading.

Only blind files from the current run are imported. A missing item is unfinished,
never an abstention. Script steps submit explicit batches from the model session.
"""
from benchmarks.raw_source import *
from team_memory.session_organize_v2 import form, release
from team_memory.session_events_v2 import answer
from team_memory.session_calendar_v2 import calendar_hints
from team_memory.session_dream_plus_v2 import run_dream

STATUS=dict(p='past',s='state',f='plan',l='preference',n='denial',a='advice',u='unknown')
def source(k,v=''):
    return get(k,'windows'+v),get(k,'atoms'+v)

def ids(s,count):
    ns=list(range(1,count+1)) if s in ('','*') else [int(z) for z in s.split(',')]
    if not ns or any(j<1 or j>count for j in ns) or len(set(ns))!=len(ns):raise ValueError((s,count))
    return ns

def _field(raw,count):
    token,_,defn=raw.strip().partition('=')
    name,_,ns=token.partition('@')
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,60}',name):raise ValueError(name)
    meaning=defn.strip() or re.sub(r'(?<!^)(?=[A-Z])',' ',name).lower()
    return name,meaning,ids(ns,count)

def decode(body,count):
    """Name@1,2=definition|edge@1|Target@1=definition|ps|Group1,Group2"""
    if not count:
        if body!='-':raise ValueError('empty input')
        return dict(classes=[],relations=[],groups=[])
    f=body.split('|')
    if len(f)>5:raise ValueError(f)
    f+=['']*(5-len(f))
    left,edge,right,states,topic=f
    if len(states)==1:states*=count
    if not states:states='u'*count
    if len(states)!=count or set(states)-set(STATUS):raise ValueError((states,count))
    classes=[];relations=[];groups=[];members=collections.defaultdict(list)
    for spec in (left,right):
        if not spec:continue
        name,meaning,scope=_field(spec,count)
        if any(c[0]==name for c in classes):raise ValueError('duplicate endpoint')
        classes.append([name,meaning,'',[f'A{i}' for i in scope]])
        for i in scope:members[i].append(name)
    if not classes:raise ValueError('missing class')
    if edge:
        name,_,scope=_field(edge,count)
        if len(classes)!=2 or any(len(members[i])!=2 for i in scope):
            raise ValueError('edge lacks supported endpoints')
        relations.append([name,classes[0][0],classes[1][0],[f'A{i}' for i in scope]])
    tags=topic.split(',') if topic else []
    if len(tags)==1:tags*=count
    if tags and len(tags)!=count:raise ValueError('tag count')
    for i,s in enumerate(states,1):
        label=tags[i-1] if tags else '/'.join(members[i])
        groups.append([f'A{i}',label or 'unassigned',STATUS[s]])
    return dict(classes=classes,relations=relations,groups=groups)

def propose(k,body,v=''):
    x,a=source(k,v)
    assert sha(x)==a['window_sha']
    parsed=decode(body,len(a['checked']))
    save(k,'types'+v,dict(raw=body,model=parsed,atoms_sha=sha(a)))

def pin_long_sources(x,a,t):
    """Split overlong verbatim blocks at paragraph boundaries. Never raise
    storage limits or lose the byte-exact reference to the parent excerpt."""
    import copy
    from team_memory.session_organize_v2 import review
    if not any(len(x['lines'][n-1]['quote'].splitlines())>16 for n,_ in a['checked']):
        return x,a,t['model'],[]
    xx=copy.deepcopy(x);model=copy.deepcopy(t['model'])
    facts=[];pins=[];mapping={}
    for j,(n,c) in enumerate(a['checked'],1):
        row=x['lines'][n-1];q=row['quote'];lines=q.splitlines(keepends=True)
        targets=[];mapping[f'A{j}']=targets
        if len(lines)<=16:
            facts.append([n,c]);targets.append(f'A{len(facts)}');continue
        if c==q:
            spans=[];start=0
            while start<len(lines):
                stop=min(start+16,len(lines))
                if stop<len(lines):
                    boundary=[b+1 for b in range(start+4,stop) if not lines[b].strip()]
                    if boundary:stop=boundary[-1]
                spans.append((start,stop))
                start=stop
        else:
            words=set(keywords(c))
            def score(ix):
                txt=''.join(lines[ix:ix+16])
                return (len(words & set(keywords(txt))),sum(w in txt for w in re.findall(r'\b(?:[A-Z] ){3,}[A-Z]\b',c)))
            start=max(range(len(lines)-15),key=score)
            spans=[(start,start+16)]
        for left,right in spans:
            block=''.join(lines[left:right])
            if not block.strip():continue
            shift=len(''.join(lines[:left]))+len(block)-len(block.lstrip())
            piece=block.strip()
            assert q[shift:shift+len(piece)]==piece
            z=dict(row,start=row['start']+shift,quote=piece,n=len(xx['lines'])+1)
            xx['lines'].append(z)
            facts.append([z['n'],piece if c==q else c]);targets.append(f'A{len(facts)}')
            pins.append(dict(original=n,excerpt=z))
    if len(facts)>16:raise ValueError('split exceeds atom budget')
    verified=review(xx,dict(facts=facts),lambda s,p:dict(hold=[],repair=[]))
    assert verified['checked']==facts
    for field in ('classes','relations'):
        for row in model[field]:row[3]=[k for old in row[3] for k in mapping[old]]
    model['groups']=[[new,*old[1:]] for old in model['groups'] for new in mapping[old[0]]]
    return xx,verified,model,pins

def publish(k,v=''):
    if path(k,'pub'+v).exists():return
    x,a=source(k,v);t=get(k,'types'+v)
    assert sha(x)==a['window_sha'] and sha(a)==t['atoms_sha']
    x,a,proposal,pins=pin_long_sources(x,a,t)
    def typed(system,payload):
        # Native candidate numbering must match exactly. Do not reassign an edge
        # to a different claim when an intermediate gate removed an atom.
        expected={f'A{i}':c for i,(_,c) in enumerate(a['checked'],1)}
        for i,dt,role,c in payload['atoms']:
            if expected[i]!=c:raise ValueError('misaligned atom')
        return proposal
    f=form(x,a,typed)
    if f['invalid']:raise ValueError(('invalid proposal',k,f['invalid']))
    pub=release(x,a,f)
    if pub['stats']['error'] and f['report'] and f['report']['简报']['结论数']:
        raise ValueError(('publish failed',k,pub['stats']['error']))
    if pub['rows']:assert pub['stats']['restored_ok'] and pub['stats']['revoked_ok']
    save(k,'pub'+v,dict(**pub,formed=f,types_sha=sha(t),pins=pins))

def cited(body,view):
    if body=='-':return {'operation':'abstain'}
    refs,txt=body.split('|',1)
    return dict(operation='direct',answer=txt.strip(),sources=ids(refs,len(view)))

def propose_answer(k,body,v=''):
    x=get(k,'windows'+v);pub=get(k,'pub'+v)
    req=cited(body,pub['view'])
    reply=answer(x['question'],x['date'],pub['view'],lambda s,p:req)
    if reply['status'] not in ('answered','no_evidence') or (body!='-' and reply['status']!='answered'):
        raise ValueError((k,reply))
    return dict(raw=body,reply=reply,pub_sha=sha(pub))

def respond(k,body,v=''):
    save(k,'reply'+v,propose_answer(k,body,v))

def dream(k,v=''):
    if path(k,'dream'+v).exists():return
    p=get(k,'pub'+v);a=get(k,'reply'+v)
    assert a['pub_sha']==sha(p)
    q=get(k,'windows'+v)['question']
    for i in range(3):
        d=run_dream(p['rows'],q,a['reply'])
        w=d['workflow']
        if d['skipped'] or (w['organized'] and not w['failures'] and
                w['inputs_processed']==w['inputs_expected'] and
                (a['reply']['status']!='answered' or d['answer_checked'])):break
    else:raise ValueError(('incomplete Lead',k,w.get('organizer_error')))
    assert not d['changed']
    save(k,'dream'+v,dict(report=d,reply_sha=sha(a),attempts=i+1))

def show(k,stage,v='',expanded=False):
    x=get(k,'windows'+v)
    print(k,x['date'][:10],x['question'])
    if stage=='types':
        a=get(k,'atoms'+v)
        for j,(n,c) in enumerate(a['checked'],1):
            l=x['lines'][n-1]
            print(f"{j}{l['role'][0]}",l['date'][:10],c.replace('\n',' '))
        return
    pub=get(k,'pub'+v);tax=pub['taxonomy']
    names={o['编号']:o['名称'] for o in tax.get('classes',[])}
    for e in tax.get('relations',[]):print(names[e['起点']],e['名称'],names[e['终点']])
    for i,r in enumerate(pub['view'],1):
        print(str(i)+r['role'][0],r['date'][:10],r['status'],r['group'],r['claim'].replace('\n',' '))
        if expanded and r['claim']!=r['quote']:print('>',r['quote'].replace('\n',' '))
    if stage!='reply':
        for h in calendar_hints(x['question'],x['date'],[dict(id=j,date=r['date'],text=r['quote']) for j,r in enumerate(pub['view'],1)]):
            if h.get('date'):print('calendar',h.get('phrase'),h['date'])

def folders(stage,v):
    return {'types':'atoms','reply':'pub','pub':'types','dream':'reply'}[stage]+v
def pending(stage,n,v=''):
    previous=folders(stage,v)
    return [k for k in allkeys([n]) if not path(k,stage+v).exists() and path(k,previous).exists()]
def batch(stage,n,size,v=''):
    todo=pending(stage,n,v);count=0
    for k in todo:
        if stage=='types' and not get(k,'atoms'+v)['checked']:propose(k,'-',v);continue
        if stage=='reply' and not get(k,'pub'+v)['view']:respond(k,'-',v);continue
        if count<size:show(k,stage,v);count+=1
    print('shown',count,'saved',sum(path(k,stage+v).exists() for k in allkeys([n])))
def ingest(stage,n,v=''):
    for ln in sys.stdin.read().strip().splitlines():
        if not ln.strip():continue
        k,body=ln.strip().split('|',1)
        if k not in allkeys([n]):raise KeyError(k)
        try:
            (propose if stage=='types' else respond)(k,body.strip(),v)
        except Exception as err:print('REJECTED',k,str(err)[:160],flush=True)

def jobs(stage,names,v='',workers=5):
    todo=[k for name in names for k in pending(stage,name,v)]
    def job(k):
        try:
            (publish if stage=='pub' else dream)(k,v)
        except Exception as e:
            print('ERROR',stage,k,str(e)[:300],flush=True);return 0
        return 1
    if todo:
        with futures.ThreadPoolExecutor(max_workers=workers) as pool:
            ok=sum(pool.map(job,todo))
        print(stage,len(todo),ok,flush=True)
        return ok
    return 0

if __name__=='__main__':
    sys.stdin.reconfigure(encoding='utf-8-sig')
    op,stage,n,*args=sys.argv[1:]
    suffix=os.environ.get('FRESH_SUFFIX','')
    assert suffix in ('','1','2')
    if op=='run':jobs(stage,SIZES if n=='all' else [n],suffix)
    elif op=='more':
        for k in n.split(','):show(k,stage,suffix,True)
    else:
        assert stage in ('types','reply') and n in SIZES
        if op in ('save','step'):ingest(stage,n,suffix)
        if op in ('next','step'):batch(stage,n,int(args[0]) if args else 18,suffix)
