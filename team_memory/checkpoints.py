"""Local resumable work. Only the last unfinished state is kept outside the knowledge stores."""
import getpass, json, sqlite3, math
from contextlib import contextmanager
from team_memory.library import field, Missing
from team_memory.ontology import uid, now

FIELDS=('profile','timing')
INPUTS=('speed','periods')
KINDS=(('known','unknown','uniform','conflict'),('known','unknown','independent','conflict'))
STALE='核对进度已变化，请重新选择并继续这次核对。'
DENIED='没有可继续的核对，请检查批次或当前成员。'

class Checkpoints:
    def __init__(self,team,local_profile):
        self.team=team
        self.file=team.path.with_suffix('.work.sqlite3')
        self.owner=team.impact_key(str(team.orig.root),getpass.getuser(),local_profile,team.role)

    @contextmanager
    def transaction(self):
        if self.team.role not in ('member','newcomer'):raise Missing(DENIED)
        db=sqlite3.connect(self.file,timeout=8)
        try:
            db.row_factory=sqlite3.Row
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute("""CREATE TABLE IF NOT EXISTS unfinished(
                     owner TEXT,id TEXT,batch TEXT,rev INTEGER,name TEXT,stamp TEXT,body TEXT,
                     PRIMARY KEY(owner,id))""")
                yield db
        finally:db.close()

    def batches(self):
        if self.team.role not in ('member','newcomer'):raise Missing(DENIED)
        return self.team.orig.catalog()['batches']

    def listing(self):
        available=self.batches()
        if not self.file.exists():return dict(tasks=[])
        with self.transaction() as db:
            return dict(tasks=[dict(r) for r in db.execute(
                'SELECT id,batch,name,rev,stamp FROM unfinished WHERE owner=? ORDER BY stamp DESC,rowid DESC',
                (self.owner,)) if r['batch'] in available])

    def load(self,db,id,expected):
        row=db.execute('SELECT * FROM unfinished WHERE owner=? AND id=?',(self.owner,id)).fetchone()
        if not row or row['batch'] not in self.batches():raise Missing(DENIED)
        if type(expected)!=int or row['rev']!=expected:raise ValueError(STALE)
        return row

    def originals(self,batch):
        keys=('P1',batch,batch+'-CL')
        hashes={}
        for k in keys:
            try:r=self.team.orig.current(k)['source']
            except Missing:raise
            except ValueError:hashes[k]=None
            else:hashes[k]=self.team.impact_key(r['version'],r['sha256'])
        return hashes

    def verified(self,row,hashes):
        body=json.loads(row['body'])
        reset=[]
        batch=row['batch']
        for k,key in enumerate(('profile','timing')):
            # Sampling evidence only affects timing. The profile depends on P1 and the condition card.
            dependencies=['P1',batch]+([batch+'-CL'] if k else [])
            if any(not hashes[x] or hashes[x]!=body['sources'][x] for x in dependencies):
                body[key]='unknown'
                body[INPUTS[k]]=''
                if key in body['asked']:body['asked'].remove(key)
                reset.append(key)
        return body,reset

    def state(self,row,hashes):
        body,reset=self.verified(row,hashes)
        return dict(id=row['id'],rev=row['rev'],batch=row['batch'],name=row['name'],stamp=row['stamp'],
                    profile=body['profile'],timing=body['timing'],speed=body['speed'],periods=body['periods'],
                    asked=body['asked'],reset=reset,sourceKey=self.team.impact_key(hashes))

    def resume(self,id,expected):
        with self.transaction() as db:
            row=self.load(db,id,expected)
            return self.state(row,self.originals(row['batch']))

    def forget(self,id,expected):
        with self.transaction() as db:
            self.load(db,id,expected)
            db.execute('DELETE FROM unfinished WHERE owner=? AND id=?',(self.owner,id))
            return dict(ok=True)

    def save(self,batch,profile,timing,speed='',periods='',name='',id='',expected=0,sourceKey='',evaluate=False):
        if batch not in self.batches():raise Missing(DENIED)
        if profile not in KINDS[0] or timing not in KINDS[1] or type(evaluate)!=bool:
            raise ValueError('请检查核对条件。')
        name=field(name,45) if name else batch+' 批核对'
        inputs=dict(speed=speed,periods=periods)
        for key,x in inputs.items():
            if x=='':continue
            if type(x) not in (str,int,float) or len(str(x))>32 or not math.isfinite(float(x)) or float(x)<=0:
                raise ValueError('拟用数值应为有限正数。')
            if key=='periods' and not float(x).is_integer():raise ValueError('完整周期请填整数。')
            inputs[key]=str(x)
        with self.transaction() as db:
            hashes=self.originals(batch)
            asked=[]
            if id:
                r=self.load(db,id,expected)
                if r['batch']!=batch:raise ValueError('不同批次请另开一次核对。')
                if sourceKey!=self.team.impact_key(hashes):raise ValueError('原件校验状态有变化，请重新继续核对。')
                previous,_=self.verified(r,hashes)
                asked=[k for k in previous['asked'] if previous[k]==dict(profile=profile,timing=timing)[k]]
            elif type(expected)!=int or expected:raise ValueError(STALE)
            else:id=uid()
            params=dict(batch=batch,profile=profile,timing=timing,asked=asked,**inputs)
            result=self.team.check(**params) if evaluate else {}
            for item in result.get('items',[]):
                if item.get('gap') and item['gap'] not in asked:asked.append(item['gap'])
            stamp=now()
            if hashes!=self.originals(batch):raise ValueError('核对期间原件已变化，请重试。')
            data=json.dumps(dict(params,sources=hashes),ensure_ascii=False)
            db.execute('INSERT OR REPLACE INTO unfinished VALUES(?,?,?,?,?,?,?)',
                       (self.owner,id,batch,expected+1,name,stamp,data))
            r=self.load(db,id,expected+1)
            return dict(result,task=self.state(r,hashes))
