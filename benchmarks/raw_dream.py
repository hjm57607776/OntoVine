"""Round 3. Timeline, independent Terra verdict, original Lead execution, and non-writing proposals."""
from benchmarks.raw_delta import *
from datetime import datetime
from collections import defaultdict
KINDS={'time','duplicate','missing','scope','state','number','speaker','support','ok','skip'}
def timeline(x,p):
    rows=p['view']
    hints=calendar_hints(x['question'],x['date'],[
        dict(id=i,date=r['date'],text=r['quote']) for i,r in enumerate(rows,1)])
    dates=defaultdict(list)
    for h in hints:
        dates[h['source']].append([h['phrase'],h.get('date') or h['from']+'..'+h['to']])
    out=[]
    for i,r in enumerate(rows,1):
        a=set(keywords(r['quote']))
        related=[]
        for j,earlier in enumerate(rows[:i-1],1):
            b=set(keywords(earlier['quote']))
            if len(a&b)>=3 and len(a&b)>=.42*min(len(a),len(b)):related.append(j)
        out.append(dict(id=i,date=r['date'],quote=r['quote'],role=r['role'],claim=r['claim'],
                        hints=dates[i],similar=related))
    return dict(question=x['question'],date=x['date'],question_hints=dates['question'],
                rows=sorted(out,key=lambda it:(it['date'],it['id'])))
def prepare(k):
    if not path(k,'second').exists():return
    v=latest(k)
    if not path(k,'dream'+v).exists():return
    rev=get(k,'dream'+v)
    a=get(k,'reply'+v);p=get(k,'pub'+v);x=get(k,'windows'+v)
    assert sha(a)==rev['reply_sha'] and a['pub_sha']==sha(p)
    return dict(v=v,deck=timeline(x,p),reply=a['reply'],dream_sha=sha(rev),
                local=rev['report']['answer_review'])
def show_review(k,it):
    a=it['reply'];deck=it['deck']
    print(k,deck['date'][:10],deck['question'],str(deck['question_hints']) if deck['question_hints'] else '')
    for r in deck['rows']:
        fields=[('*' if r['id'] in a['sources'] else '')+str(r['id'])+r['role'][0],r['date'][:10]]
        if r['hints']:fields+=['/'.join(z) for z in r['hints']]
        if r['similar']:fields+=['similar?'+','.join(map(str,r['similar']))]
        if r['claim']!=r['quote']:fields.append(r['claim']+' <- ')
        print(*fields,r['quote'].replace('\n',' '))
    print('Draft:',a['answer'],('check:'+str(it['local'])) if it['local'] else '')

def decide(k,body):
    it=prepare(k);v=it['v'];rows=it['deck']['rows']
    code,_,proposed=body.partition('|')
    reason,_,flags=code.partition('@')
    if reason not in KINDS:raise ValueError('bad reason')
    if (reason=='skip')!= (not rows):raise ValueError('invalid skip')
    if (reason in ('ok','skip'))==bool(proposed):raise ValueError('missing or redundant proposal')
    flagged=ids(flags,len(rows)) if flags else []
    new=propose_answer(k,proposed,v)['reply'] if proposed else it['reply']
    if set(new['sources'])&set(flagged):raise ValueError('flagged source in proposal')
    if set(it['reply']['sources'])&set(flagged) and not proposed:raise ValueError('unsafe unchanged draft')
    save(k,'audit',dict(raw=body,reason=reason,flagged=flagged,review=it,
         candidate=new,changed=new['answer']!=it['reply']['answer'],written=False))
def evaluate(k):
    if path(k,'lead').exists():return
    obj=get(k,'audit');it=obj['review'];v=it['v'];p=get(k,'pub'+v)
    assert sha(prepare(k))==sha(it)
    evidence={}
    for r in it['deck']['rows']:
        evidence.setdefault((r['claim'],r['quote']),set()).add(r['id'])
    calls=[];question=it['deck']['question'];reply=it['reply']
    def adapter(prompt,payload):
        if 'draft' in payload:
            line,=payload['draft']
            assert payload['question']==question and line['text']==reply['answer']
            quotes=[p['view'][n-1]['quote'] for n in reply['sources']]
            assert set(line['quotes'])==set(quotes)
            response={'verdicts':[dict(i=1,supported=obj['reason']=='ok')]}
        else:
            tips=[]
            for item in payload['records']:
                for part in item['evidence']:
                    bound=evidence[item['claim'],part['text']]
                    if bound.intersection(obj['flagged']):
                        tips.append(dict(n=item['n'],kind='support',evidence=[part['n']]))
                        break
            response={'suggestions':tips}
        calls.append(dict(input_sha=sha(payload),response=response))
        return response
    for attempt in range(1,4):
        calls.clear()
        d=run_dream(p['rows'],question,reply,model=adapter)
        w=d['workflow']
        if not p['rows'] and d['skipped']:break
        if (w['organized'] and not w['failures'] and w['inputs_processed']==w['inputs_expected']
               and len(calls)==w['inputs_expected'] and d['model_status']!='fallback'
               and (reply['status']!='answered' or d['answer_checked'])):break
    else:raise ValueError((k,d['model_status'],len(calls),w['inputs_expected'],w['failures']))
    assert not d['changed']
    save(k,'lead',dict(report=d,attempts=attempt,calls=calls,audit_sha=sha(obj)))
def run_jobs():
    jobs=[k for k in allkeys(SIZES) if path(k,'audit').exists() and not path(k,'lead').exists()]
    def one(k):
        try:evaluate(k);return 1
        except Exception as err:print('FAIL',k,str(err)[:200],flush=True);return 0
    with futures.ThreadPoolExecutor(max_workers=6) as pool:
        print('lead',len(jobs),sum(pool.map(one,jobs)),flush=True)
def next_tasks(n,size):
    shown=0
    for k in allkeys([n]):
        if path(k,'audit').exists():continue
        it=prepare(k)
        if it is None:continue
        if not it['deck']['rows']:decide(k,'skip');continue
        show_review(k,it);shown+=1
        if shown>=size:break
    print('shown',shown,'saved',sum(path(k,'audit').exists() for k in allkeys([n])))
def upload(n):
    for ln in sys.stdin.read().strip().splitlines():
        if not ln.strip():continue
        if ln.startswith('ok '):
            commands=[(k,'ok') for k in ln.split()[1:]]
        else:commands=[ln.strip().split('|',1)]
        for k,body in commands:
            if k not in allkeys([n]):raise KeyError(k)
            try:decide(k,body)
            except Exception as e:print('REJECTED',k,str(e)[:90])
if __name__=='__main__':
    sys.stdin.reconfigure(encoding='utf-8-sig')
    if sys.argv[1]=='run':run_jobs()
    else:
        op,n,size=sys.argv[1:]
        if op in ('step','save'):upload(n)
        if op in ('step','next'):next_tasks(n,int(size))
