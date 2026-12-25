"""Incremental, reversible consolidation over the already verified team store.

This SQLite sidecar keeps decisions keyed by immutable evidence fingerprints.
A direct Hindsight adapter proposes writes. Only a checked decision may change
the derived presentation. It has no permission to edit the underlying store.
"""
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
import hashlib,json,os,sqlite3,subprocess,sys
from pathlib import Path
from uuid import uuid4

def packed(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def fingerprint(v):
    return hashlib.sha256(packed(v).encode()).hexdigest()

def source_parts(row):
    return [row,*row.get('limits',[]),*row.get('explanations',[])]

def refset(row):
    return list(dict.fromkeys(r['摘句'] for p in source_parts(row) for r in p['refs']))

def issued(row):
    v=(row.get('metadata') or {}).get('issued')
    return date.fromisoformat(v).isoformat() if v else None

def evidence(row,k):
    text=row['claim']
    for line in row.get('limits',[]):text+='\n限制　'+line['claim']
    for line in row.get('explanations',[]):text+='\n解释　'+line['claim']
    out=dict(id=k,text=text,mentioned_at=issued(row),quotes=refset(row),proof_count=1)
    meta=row.get('metadata') or {}
    if meta:out['document']={f:meta[f] for f in ('doc','family','revision','status') if f in meta}
    return out

def invoke(obj):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HINDSIGHT_API_', 'DEEPSEEK_','OPENAI_'))}
    env.update(HINDSIGHT_API_EMBEDDINGS_PROVIDER='tei',HINDSIGHT_API_RERANKER_PROVIDER='rrf',PYTHON_DOTENV_DISABLED='1',OTEL_SDK_DISABLED='true')
    here=Path(__file__).resolve()
    py=os.environ.get('TEAM_HINDSIGHT_PYTHON') or sys.executable
    job=subprocess.run([py,'-B','-X','utf8',str(here.with_name('observation_native.py'))],input=packed(obj).encode(),
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=50,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if job.returncode:raise ValueError('归纳接口没有通过校验。检查本地 Hindsight 1.3.3 和本次判断，原库未变。')
    return json.loads(job.stdout)

def candidates(fresh,old):
    from reflect_bridge.edition11 import Edition11
    matched=Edition11(lambda:old).select(fresh['claim'],old) if old else []
    return matched[:8]

def identity(rows):
    if any(r.get("status","accepted")!="accepted" or any(
            r.get(field,True) is not True for field in ("checked","visible","active","eligible")) for r in rows):
        raise PermissionError("只允许已核且可读的判断进入归纳")
    live={fingerprint(r):r for r in rows}
    if len(live)!=len(rows) or len({r['id'] for r in rows})!=len(rows):raise ValueError('可见记录编号重复')
    if not all(refset(r) for r in rows):raise ValueError('归纳必须有可见出处')
    return live

class Journal:
    def __init__(self,path):
        self.path=Path(path)
    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=6)
        try:
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS entry (seq INTEGER PRIMARY KEY, k TEXT, operation TEXT, detail TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP)')
                db.execute('BEGIN IMMEDIATE')
                yield db
        finally:db.close()
    def reserve(self,rows,*,initialize=False):
        live=identity(rows)
        with self.db() as db:
            exists=db.execute('SELECT 1 FROM entry LIMIT 1').fetchone()
            if not exists:
                if not initialize:raise ValueError('请先登记既有已核判断')
                db.execute("INSERT INTO entry(k,operation,detail) VALUES ('','init','{}')")
            have={x[0] for x in db.execute("SELECT k FROM entry WHERE operation in ('prior','queued')")}
            new=[k for k in live if k not in have]
            db.executemany("INSERT INTO entry(k,operation,detail) VALUES (?,?,'{}')",[(k,'queued' if exists else 'prior') for k in new])
        return len(new)

    @staticmethod
    def _project(db,live):
        known=set();queue={};edges=[];history=[]
        for i,k,op,body,stamp in db.execute('SELECT * FROM entry ORDER BY seq'):
            # Losing a replacement must not quietly revive its predecessor.
            # Keep only the still-readable endpoint and ask for a new check.
            if op=='accept':
                x=json.loads(body)
                if k not in live or not set(x['pool'])<=known:
                    for target in Journal._superseded([(k,x)]) & live.keys():
                        known.discard(target)
                        queue[target]={}
            if k not in live:continue
            x=json.loads(body)
            if op=='prior':known.add(k)
            if op=='queued':queue[k]={}
            if op=='proposal':
                if not set(x['pool'])<=known:
                    queue[k]={}
                    continue
                queue[k]=dict(x,seq=i)
            if op in ('accept','separate'):
                if not set(x['pool'])<=known:
                    queue[k]={}
                    continue
                queue.pop(k,None);known.add(k)
                history.append(dict(at=stamp,decision=op,new=live[k]['id'],effects=x['effects'],previous=[live[o]['id'] for o in x['pool']]))
                if op=='accept':edges.append((k,x))
        # Another proposal may have been reviewed first and replaced a target.
        # Such a proposal needs a new candidate pool, not a permanent queue head.
        retired=Journal._superseded(edges)
        for k,item in queue.items():
            if item and set(item['pool']) & retired:
                queue[k]={}
        # A newly arrived approved record has to be checked even if a write hook failed.
        for k in live:
            if k not in known:queue.setdefault(k,{})
        return known,queue,edges,history

    @staticmethod
    def _superseded(edges):
        return {o for _,x in edges for j,o in enumerate(x['pool'],1)
                if x['effects'].get('O'+str(j)) in ('changes','ends')}

    def backlog(self,rows):
        """Inspect durable and missed work without reserving or approving anything."""
        live=identity(rows)
        with self.db() as db:
            initialized=bool(db.execute("SELECT 1 FROM entry WHERE operation='init'").fetchone())
            _,q,edges,_=self._project(db,live)
            seen={k for k, in db.execute("SELECT DISTINCT k FROM entry WHERE operation IN ('prior','proposal','accept','separate')")}
            revision=db.execute('SELECT max(seq) FROM entry').fetchone()[0]
        ready=[k for k,item in q.items() if not item]
        review={k:item['seq'] for k,item in q.items() if item}
        return dict(initialized=initialized,queued=ready,review=review,revision=revision,
                    dependency=seen.intersection(ready),retired=self._superseded(edges),
                    contested=self._superseded([(k,item) for k,item in q.items() if item]))

    def next(self,reader,model,*,adapter=None,choose=None,key=None):
        # The original manual route and a background worker may coexist.
        # Claim the bank briefly; do not hold any transaction over model I/O.
        token=uuid4().hex
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS inflight(token TEXT PRIMARY KEY,expires INTEGER)")
            db.execute("DELETE FROM inflight WHERE expires<=strftime('%s','now')")
            if db.execute("SELECT 1 FROM inflight").fetchone():return dict(state='busy')
            db.execute("INSERT INTO inflight VALUES(?,strftime('%s','now')+300)",(token,))
        try:
            return self._next(reader,model,adapter,choose,key,token)
        finally:
            with self.db() as db:
                db.execute('DELETE FROM inflight WHERE token=?',(token,))

    def _next(self,reader,model,adapter,choose,key,token):
        adapter=adapter or invoke
        choose=choose or candidates
        live=identity(reader())
        self.reserve(list(live.values()))
        with self.db() as db:
            known,queue,edges,_=self._project(db,live)
            known=known-self._superseded(edges)
            if not queue:return {'state':'clean'}
            if key is not None and key not in queue:return {'state':'skipped'}
            k=key or next((v for v,item in queue.items() if not item),next(iter(queue)))
            if queue[k]:return {'state':'review','seq':queue[k]['seq']}
            check=db.execute('SELECT max(seq) FROM entry').fetchone()
        choices=choose(live[k],[r for v,r in live.items() if v in known])
        prior=[fingerprint(r) for r in choices]
        if len(prior)>8 or not set(prior)<=known or len(prior)!=len(set(prior)):raise PermissionError()
        pool={'O'+str(i+1):evidence(live[o],'O'+str(i+1)) for i,o in enumerate(prior)}
        fact=evidence(live[k],'F1')
        meta=live[k].get('metadata') or {}
        if meta.get('status')=='published':
            fact['explicitly_replaces']=[t for t,target in pool.items()
                if target.get('document',{}).get('doc') in meta.get('supersedes',[])
                and target['document'].get('family')==meta.get('family')]
        request=dict(new=fact,pool=pool)
        prompt=adapter(request)
        def guard(db):
            if (not db.execute("SELECT 1 FROM inflight WHERE token=? AND expires>strftime('%s','now')",(token,)).fetchone()
                    or check!=db.execute('SELECT max(seq) FROM entry').fetchone() or live!=identity(reader())):
                raise PermissionError('生成提示后读取权限或复核结果已变化')
        with self.db() as db:guard(db)
        reply=model(prompt['system'],dict(input=prompt['message']))
        if live!=identity(reader()):raise PermissionError('证据或权限已变化')
        def unique(pairs):
            if len(dict(pairs))!=len(pairs):raise ValueError('回复有重复字段')
            return dict(pairs)
        parsed=adapter(dict(request,reply=json.loads(reply,object_pairs_hook=unique) if isinstance(reply,str) else reply))
        if not set(parsed['effects'])<=pool.keys():raise PermissionError()
        info=dict(pool=prior,**parsed)
        with self.db() as db:
            guard(db)
            seq=db.execute("INSERT INTO entry(k,operation,detail) VALUES (?,'proposal',?)",(k,packed(info))).lastrowid
        return dict(state='review',seq=seq)

    def decide(self,reader,seq,*,checked,decision,authority=False):
        if type(seq)!=int or checked is not True or decision not in ('accept','separate'):raise ValueError('须确认后处理')
        with self.db() as db:
            live=identity(reader())
            _,q,edges,_=self._project(db,live)
            k=next((v for v,item in q.items() if item.get('seq')==seq),None)
            if k is None:raise ValueError('复核单变更或已处理')
            x=q[k]
            if decision=='accept':
                if set(x['pool']) & self._superseded(edges):raise ValueError('候选已发生替代，请重新核对')
                if x['kind']!='lasting':raise ValueError('不能移除已核知识，可选独立保留')
                touching=[v for v in x['effects'].values() if v!='unrelated']
                if 'repeats' in touching and (len(touching)>1 or x['actions'].get('creates')):
                    raise ValueError('新旧只有部分相同，保留独立记录')
                for j,target in enumerate(x['pool'],1):
                    effect=x['effects'].get('O'+str(j))
                    if effect in ('changes','ends'):
                        if authority is not True:raise ValueError('须另核替代或终止依据')
                        old,new=issued(live[target]),issued(live[k])
                        if old and new and new<=old:raise ValueError('同日或更早的资料不自动覆盖，保留并列')
                        later=live[k].get('metadata') or {}
                        earlier=live[target].get('metadata') or {}
                        if later or earlier:
                            if (later.get('status')!='published' or not earlier.get('family')
                                or later.get('family')!=earlier.get('family')
                                or earlier.get('doc') not in later.get('supersedes',[])):
                                raise ValueError('缺少正式的同系列替代依据，保留并列')
            if live!=identity(reader()):raise PermissionError()
            db.execute('INSERT INTO entry(k,operation,detail) VALUES (?,?,?)',(k,decision,packed(x)))
        return decision

    def view(self,rows,*,member=False,_topic_slice=False):
        live=identity(rows)
        with self.db() as db:known,q,edges,events=self._project(db,live)
        # Keep model prose in the review queue. Project verified statements only.
        repeated={};superseded=self._superseded(edges)
        for k,x in edges:
            for j,o in enumerate(x['pool'],1):
                effect=x['effects'].get('O'+str(j))
                if effect=='repeats' and k not in superseded and o not in superseded:repeated.setdefault(k,o)
        members=defaultdict(list)
        def group(k):
            seen=set()
            while k in repeated:
                if k in seen:raise ValueError('证据归组存在循环')
                seen.add(k);k=repeated[k]
            return k
        for k in live:
            if k not in superseded:members[group(k)].append(k)
        def display(k):
            r=live[k]
            return dict(id=r['id'],version=r['version'],text=evidence(r,'')['text'],quotes=refset(r))
        out=dict(fresh=not q,groups=[],review=[],history=events if member else [])
        if _topic_slice:
            # Private to Topics. A pending revision blocks every group it would change,
            # but an unrelated open review should not take down the entire library.
            waiting=set(q)|self._superseded([(k,item) for k,item in q.items() if item])
            waiting.update(x for group in members.values() if waiting.intersection(group) for x in group)
            return dict(pending=sorted(live[k]['id'] for k in waiting if k in live),
                        ready=[(live[k]['id'],[live[i]['id'] for i in items]) for k,items in members.items() if k not in waiting])
        if not q:
            for k,items in members.items():
                out['groups'].append(dict(main=display(k),evidence=[display(v) for v in items],
                    distinct_quotes=len({fingerprint(refset(live[v])) for v in items})))
        else:
            # Never serve an unrefreshed synthesis. The caller may still read live quotations.
            out['raw']=[dict(id=r['id'],quotes=refset(r)) for r in rows]
            if member:
                for k,x in q.items():
                    out['review'].append(dict(new=display(k),prior=[display(o) for o in x.get('pool',[])],proposal=x))
        return out
