"""Post-freeze only. Blind semantic ballots are keyed by (family, response text).
Never feed titles, target locations, answers or grading to the inference modules.
"""
from benchmarks.raw_delta import *
from benchmarks.prepare_lme import split
import random,math
NAMES=['s','m','oracle','transfer']
CATS=['single-session-user','single-session-assistant','single-session-preference','knowledge-update','temporal-reasoning','multi-session']
STEPS=['first','source','search','dream','guard']
REFERENCE=[[95.7,100,97.1],[94.6,98.2,96.4],[66.7,86.7,80.0],[84.6,92.3,94.9],[79.7,85.7,91.0],[79.7,81.2,87.2]]
def snapshots(k):
    au=get(k,'audit');lead=get(k,'lead')
    assert lead['audit_sha']==sha(au)
    rev=au['review'];v=latest(k)
    assert rev['v']==v and rev['dream_sha']==sha(get(k,'dream'+v))
    assert not lead['report']['changed'] and lead['report']['workflow']['inputs_expected']==len(lead['calls'])
    assert not lead['report']['workflow']['failures'] and lead['report']['model_status'] in ('applied','skipped')
    answers=[]
    for branch in ('',latest(k,1),v):
        inp=get(k,'windows'+branch);a=get(k,'atoms'+branch);t=get(k,'types'+branch)
        p=get(k,'pub'+branch);r=get(k,'reply'+branch);d=get(k,'dream'+branch)
        assert (a['window_sha'],t['atoms_sha'],p['types_sha'],r['pub_sha'],d['reply_sha'])==(sha(inp),sha(a),sha(t),sha(p),sha(r))
        assert not d['report']['changed']
        if p['rows']:
            assert p['stats']['revoked_ok'] and p['stats']['restored_ok']
            assert d['report']['workflow']['organized'] and not d['report']['workflow']['failures']
            assert d['report']['workflow']['inputs_expected']==d['report']['workflow']['inputs_processed']
            assert d['report']['answer_checked']==(r['reply']['status']=='answered')
        else:assert d['report']['skipped']
        assert propose_answer(k,r['raw'],branch)['reply']==r['reply']
        answers.append(r['reply'])
    assert answers[-1]==rev['reply'] and not au['written']
    answers.append(au['candidate'])
    for a in answers:
        assert a['status'] in ('answered','no_evidence')
        assert bool(a['sources'])==(a['status']=='answered')
    return dict(pred=[a['answer'] for a in answers],status=[a['status'] for a in answers],
                reason=au['reason'],source=path(k,'atoms1').exists(),supplement=v=='2',
                refs=[a['sources'] for a in answers],trace_sha=sha(lead))
def freeze():
    keys=allkeys(NAMES)
    missing=[k for k in keys if not path(k,'lead').exists()]
    if missing:raise ValueError(('not finished',len(missing),missing[:10]))
    results={k:snapshots(k) for k in keys}
    if path('ot','checkpoints').exists():assert get('ot','checkpoints')['digest']==sha({k:results[k] for k in allkeys(['oracle','transfer'])})
    save('lock','marks',dict(results=results,digest=sha(results)))
def labels():
    lock=get('lock','marks')
    assert sha(lock['results'])==lock['digest']
    dev=split();out={}
    for n in NAMES[:-1]:
        origin=read(R/('origin_'+n+'.json'))
        with (DATA/SRC[n]).open('rb') as fd:assert hashlib.file_digest(fd,'sha256').hexdigest()==origin['digest']
        for i,t in enumerate(cases(DATA/SRC[n])):
            k=n[0]+f'{i:03}';qid=t['question_id']
            wanted=[j for j,s in enumerate(t['haystack_session_ids']) if s in t['answer_session_ids']]
            assert len(wanted)==len(t['answer_session_ids'])
            w=get(k,'windows')
            assert w['question']==t['question']
            raw=dict(question=t['question'],date=t['question_date'],sessions=[
                dict(date=dt,turns=[[m['role'],m['content']] for m in group])
                for dt,group in zip(t['haystack_dates'],t['haystack_sessions'],strict=True)])
            assert sha(raw)==w['input_sha']==sha(get(k,'inputs'))
            for row in w['lines']+get(k,'expansion')['lines']:
                origin_row=raw['sessions'][row['session']]
                role,body=origin_row['turns'][row['turn']]
                assert role==row['role'] and origin_row['date']==row['date']
                assert body[row['start']:row['start']+len(row['quote'])]==row['quote']
            out[k]=dict(qid=qid,kind=t['question_type'],question=t['question'],answer=str(t['answer']),
                        targets=wanted,abstain='_abs' in qid,split='dev' if qid in dev else 'test')
    from benchmarks.transfer_events_v2 import build
    for i,l in enumerate(build()[1]):out['t'+f'{i:03}']=dict(**l,split='extra',qid='extra'+str(i))
    for a in 'mo':assert {l['qid'] for k,l in out.items() if k[0]=='s'}=={l['qid'] for k,l in out.items() if k[0]==a}
    save('gold','marks',out)
def norm(text):
    return re.sub(r'\s+',' ',text.casefold()).strip(' .!?\t\n')
def auto(k,g,answer,status):
    if k.startswith('t'):
        from benchmarks.transfer_events_v2 import score
        return score(int(k[1:]),answer),'fixture'
    if status=='no_evidence':return g['abstain'],'declined'
    if not g['abstain'] and norm(answer)==norm(g['answer']):return True,'exact'
    return None,'semantic'
def ballots():
    gold=get('gold','marks');preds=get('lock','marks')['results']
    packages={};lookups={}
    for part in ('dev','test'):
        group=collections.defaultdict(dict)
        for k,g in gold.items():
            if g['split']!=part:continue
            for i,(a,s) in enumerate(zip(preds[k]['pred'],preds[k]['status'])):
                v,m=auto(k,g,a,s)
                if v is not None:continue
                key=(g['qid'],g['question'],g['answer'],g['kind'],g['abstain'])
                group[key].setdefault(a,[]).append([k,i])
        queue=[];rng=random.Random(19736)
        for (qid,q,y,cat,abstain),items in group.items():
            choices=sorted(items,key=lambda a:sha([qid,a]))
            rng.shuffle(choices)
            queue.append(dict(q=q,ref=y,kind='abstain' if abstain else cat,answers=choices))
            for j,a in enumerate(choices):lookups[f'{part}{len(queue)-1}{chr(j+97)}']=items[a]
        packages[part]=queue
    save('ballots','marks',dict(packages=packages,keys=lookups))
    print({t:(len(q),sum(len(a['answers']) for a in q)) for t,q in packages.items()})
def batch(part,first,last,short=False):
    if part=='test' and not path('policy','marks').exists():raise ValueError('freeze policy on dev first')
    queue=get('ballots','marks')['packages'][part]
    for i in range(first,min(len(queue),last)):
        item=queue[i]
        lab={'temporal-reasoning':'T','knowledge-update':'U','single-session-preference':'P','abstain':'X'}.get(item['kind'],'')
        q=item['q']
        if short and len(q)>78 and lab!='P':q=q[:36]+'…'+q[-40:]
        print(str(i)+lab,q,'=>',item['ref'],'/'.join(chr(j+97)+')'+a.replace('\n',' ') for j,a in enumerate(item['answers'])))
def mark(part,start,end,reject):
    if part=='test':assert path('policy','marks').exists()
    queue=get('ballots','marks')['packages'][part]
    assert end<=len(queue)
    votes={}
    for i in range(start,end):
        for j in range(len(queue[i]['answers'])):votes[str(i)+chr(97+j)]=True
    for code in reject.split():
        m=re.fullmatch(r'(\d+)([a-z]*)',code);idx=int(m[1])
        assert start<=idx<end
        for letter in m[2] or ''.join(chr(j+97) for j in range(len(queue[idx]['answers']))):
            key=str(idx)+letter;assert votes[key],key
            votes[key]=False
    for item in range(start,end):
        save(part+str(item),'votes',dict(packet_sha=sha(queue[item]),votes={k:v for k,v in votes.items() if k[:-1]==str(item)}))
    print('reviewed',len(votes),'no',list(votes.values()).count(False))
def rated(parts):
    data=get('ballots','marks');gold=get('gold','marks');preds=get('lock','marks')['results']
    rated={}
    for k,g in gold.items():
        if g['split'] not in parts:continue
        p=preds[k]
        row=[auto(k,g,a,s) for a,s in zip(p['pred'],p['status'])]
        rated[k]=dict(**g,**p,hits=[t[0] for t in row],methods=[t[1] for t in row])
    for part in parts:
        for i,p in enumerate(data['packages'].get(part,[])):
            response=get(part+str(i),'votes');assert response['packet_sha']==sha(p)
            for key,v in response['votes'].items():
                for k,step in data['keys'][part+key]:
                    assert rated[k]['hits'][step] is None
                    rated[k]['hits'][step]=v
    for r in rated.values():assert None not in r['hits']
    return rated

# Small predeclared family. No reference text, test labels or case identifiers are
# features. Use one global policy from S development for all variants.
RULES=['all','supported','no_retraction','cautious','no_dream','source_only','initial']
def choice(rule,r):
    if rule=='initial':return 0
    if rule=='source_only':return 1
    if rule=='no_dream':return 2
    if rule=='all':return 3
    if r['status'][3]=='no_evidence' and r['status'][2]=='answered':return 2
    if rule=='no_retraction':return 3
    if r['status'][3]=='answered' and r['status'][2]=='no_evidence' and len(r['refs'][3])<2:return 2
    if rule=='supported':return 3
    return 3 if r['reason'] in ('time','duplicate','number','speaker','state') else 2
def tune():
    dev=[r for k,r in rated(['dev']).items() if k[0]=='s'];assert len(dev)==100
    scores={a:sum(r['hits'][choice(a,r)] for r in dev) for a in RULES}
    best=max(scores,key=scores.get)
    save('policy','marks',dict(scores=scores,rule=best));print(scores,best)
def finish():
    allrows=rated(['dev','test','extra']);policy=get('policy','marks')
    for k,r in allrows.items():
        pos=choice(policy['rule'],r);r['adopt']=pos
        for name in ('pred','status','hits','methods','refs'):r[name].append(r[name][pos])
    save('rated','marks',allrows)
    for n in NAMES:
        rows=[r for k,r in allrows.items() if k[0]==n[0]]
        print(n,len(rows),[sum(r['hits'][j] for r in rows) for j in range(5)])
if __name__=='__main__':
    mode,*args=sys.argv[1:]
    if mode=='batch':batch(args[0],int(args[1]),int(args[2]),len(args)>3)
    elif mode=='mark':mark(args[0],int(args[1]),int(args[2]),' '.join(args[3:]))
    else:
        for job in mode.split(','):
            {'freeze':freeze,'labels':labels,'ballots':ballots,'tune':tune,'finish':finish}[job]()
