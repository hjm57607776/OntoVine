"""Question-focused pages reference live, versioned atoms. Numeric and as-of queries are explicit."""
import json,math,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from team_memory.library import field,Missing,terms,clean
from team_memory.ontology import uid,now,norm
from team_memory import retrieval

METRICS={'re':('Re','无量纲',1),'st':('St','无量纲',1),'frequency':('频率','Hz',1),
         'speed':('入口平均速度','m/s',1),'diameter':('直径','m',1),'nu':('运动黏度','m²/s',1),
         'step':('输出间隔','s',1),'integration':('积分步长','s',1),'periods':('完整周期数','个',1)}
CONVERT={('diameter','mm'):1000,('speed','cm/s'):100,('step','ms'):1000,('integration','ms'):1000}
def ranges(originals,metric,unit,lo='',hi=''):
    if metric not in METRICS:raise ValueError('请指定受支持的物理量。')
    label,base,_=METRICS[metric]
    factor=1 if unit==base else CONVERT.get((metric,unit))
    if not factor:raise ValueError('单位和物理量不一致。')
    def boundary(x):
        if type(x) not in (str,int,float) or not math.isfinite(float(x)):raise ValueError('请输入有效的上下限。')
        return float(x)
    if lo==hi=='':raise ValueError('至少填写一个界限。')
    low=boundary(lo) if lo!='' else -math.inf
    high=boundary(hi) if hi!='' else math.inf
    if low>high:raise ValueError('下限不能大于上限。')
    rows=[];missing=[]
    for k in originals.catalog()['batches']:
        try:raw,span,sources=originals.metric(k,metric)
        except ValueError as e:missing.append(dict(batch=k,why=str(e)));continue
        value=raw*factor
        rows.append(dict(batch=k,value=value,unit=unit,within=low<=value<=high,
                         span=span,sources=[r['code']+' v'+str(r['version']) for r in sources]))
    return dict(label=label,rows=rows,missing=missing)

PAGES=[
 dict(code='W001',version=1,title='为什么同一圆柱绕流基准会算出不同的 St？',topic='圆柱绕流',
      tags='斯特劳哈尔数 参考速度 平均流速 波峰 周期 频率 后处理 分母',
      scope='二维通道抛物线入口，稳定单周期升力窗口。不同剖面需重新确认定义。',
      rule='先统一入口截面平均速度，再用同相峰之间的实际时间间隔求频率。两者都会影响 St。',
      limits='单项接近参考区间不能证明已经收敛。差异也可能与离散误差、边界条件有关。',
      next='先核本批工况、时间单位和统计窗口。口径一致后才比较网格与时间步敏感性。',
      refs=['K001@1','K002@1'],state='教学专题',stamp=''),
 dict(code='W002',version=1,title='数值差异来自网格还是时间步？',topic='数值验证',tags='单元 尺寸 加密 网格收敛 时间离散 空间离散',
      scope='固定物理问题和观测量，比较离散设置。',rule='分开改变网格尺度与时间步，分别核对结果变化。',
      limits='仅有两个接近的结果不能证明已收敛，也不能直接归因为壁面效应。',
      next='整理同一指标的网格和时间步对照。缺对照时保留为待查。',refs=['K003@1'],state='教学专题',stamp='')]
FIELDS=dict(title=110,topic=60,tags=140,scope=260,rule=420,limits=300,next=300)
def textmatch(r,q):
    return ' '.join(str(r.get(k,'')) for k in ('code','title','topic','tags','scope','rule','limits','next'))

def match_pages(pages,q,topic,mode):
    if q:q=field(q,180)
    if topic:topic=field(topic,60)
    visible=[r for r in pages if not topic or r['topic']==topic]
    ranked=[]
    for r in visible:
        text=textmatch(r,q)
        score=len(set(terms(q)) & set(terms(text)))
        if retrieval.exact(q):
            if norm(q)==norm(r['code']):ranked.append((1,r))
        elif not q or score or clean(q) in clean(text):ranked.append((score,r))
    return retrieval.combine(q,visible,[r for _,r in sorted(ranked,key=lambda pair:-pair[0])],'topic',mode)

class Research:
    def __init__(self,lib,team,*,samples=PAGES):
        self.lib=lib;self.team=team
        self.samples=samples
        self.path=lib.path.with_suffix('.wiki.sqlite3')

    def references(self):
        self.team.member()
        values={}
        for r in self.lib.search()['hits']:
            key=r['code']+'@'+str(r['version'])
            values[key]=dict(key=key,code=r['code'],version=r['version'],title=r['title'],kind=r['kind'],text=r['rule'],
                             scope=r['scope'],limits=r['limits'],source=r['source'])
        for r in self.team.find()['hits']:
            key=r['id']+'@'+str(r['rev'])
            values[key]=dict(key=key,code=r['id'],version=r['rev'],title=r['title'],kind='复核方法',
                text=r['action'],scope=r['condition'],limits=r['stop'],source=r['trace']['event']+'　'+'、'.join(r['trace']['refs']))
        return values

    def stored(self,db=None):
        if db is None:
            if not self.path.exists():return []
            db=sqlite3.connect(self.path,timeout=6)
            try:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='wiki'").fetchone():return []
                return self.stored(db)
            finally:db.close()
        return [dict(json.loads(body),code=code,version=v,state=state,stamp=stamp) for code,v,state,stamp,body in
                db.execute('SELECT code,v,state,stamp,body FROM wiki ORDER BY rowid')]

    def pages(self,q='',topic='',mode='hybrid',manage=False):
        self.team.member()
        index=self.references()
        byid={r['code']:r for r in [*self.samples,*self.stored()]}
        pages=[];limited=[]
        for r in byid.values():
            outdated=[k for k in r['refs'] if k not in index]
            view=dict(r,links=[index[k] for k in r['refs'] if k in index],outdated=outdated)
            if manage:pages.append(view)
            elif r['state'] in ('教学专题','本机已核'):
                if outdated:
                    if (not topic or r['topic']==topic) and (not q or set(terms(q))&set(terms(textmatch(r,q)))):
                        limited.append(dict(code=r['code'],title=r['title'],reason='引用版本已经变化，暂停使用正文。'))
                else:pages.append(view)
        if manage:return dict(hits=pages,atoms=list(index.values()))
        return dict(match_pages(pages,q,topic,mode),limited=limited)

    def write(self,action,code='',expected=0,data=None):
        self.team.member()
        if action not in ('draft','approve','retire'):raise ValueError('请核对专题操作。')
        db=sqlite3.connect(self.path,timeout=8)
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE IF NOT EXISTS wiki(code TEXT,v INTEGER,state TEXT,stamp TEXT,body TEXT,PRIMARY KEY(code,v))')
                items={r['code']:r for r in [*self.samples,*self.stored(db)]}
                prior=items.get(code)
                if (code and not prior) or (prior and prior['version']!=expected) or (not code and expected!=0):
                    raise ValueError('专题已经变化，请重新打开。')
                if action=='draft':
                    if not isinstance(data,dict) or set(data)!=set(FIELDS)|{'refs'}:raise ValueError('请填写完整的专题。')
                    obj={k:field(data[k],n) for k,n in FIELDS.items()}
                    if any(norm(r['title'])==norm(obj['title']) and k!=code for k,r in items.items()):
                        raise ValueError('已有同名问题专题。')
                    if not isinstance(data['refs'],list) or not all(isinstance(x,str) for x in data['refs']):raise ValueError('请核对引用。')
                    obj['refs']=list(dict.fromkeys(data['refs']))
                    state='草稿'
                else:
                    if not prior or (action=='approve' and prior['state']!='草稿') or prior['state']=='已停用':
                        raise ValueError('当前专题状态不支持此操作。')
                    obj={k:prior[k] for k in [*FIELDS,'refs']}
                    state='本机已核' if action=='approve' else '已停用'
                if action!='retire':
                    eligible=self.references()
                    if any(k not in eligible for k in obj['refs']):raise ValueError('引用已变化，请重新选择。')
                    if action=='approve' and not obj['refs']:raise ValueError('请先引用至少一条有效依据。')
                if not code:code='W'+str(max([int(k[1:]) for k in items]+[0])+1).zfill(3)
                db.execute('INSERT INTO wiki VALUES(?,?,?,?,?)',(code,expected+1,state,now(),json.dumps(obj,ensure_ascii=False)))
                return dict(code=code,version=expected+1,state=state)
        finally:db.close()

    def timeline(self,q='',until='',history=False):
        self.team.member()
        if q:q=field(q,120)
        try:
            limit=datetime.fromisoformat(until) if until else datetime.max.replace(tzinfo=timezone.utc)
            if not limit.tzinfo:raise ValueError()
        except ValueError:raise ValueError('截止时间请包含时区。') from None
        rows=[]
        with self.lib.connect() as db:
            for r in db.execute('SELECT c.code,v.* FROM versions v JOIN cards c ON c.id=v.card ORDER BY v.id'):
                rows.append(dict(kind='知识卡',code=r['code'],title=r['title'],version=r['version'],state=r['state'],
                                 stamp=r['saved'],detail=r['rule'],source=r['source']))
        with self.team.db() as db:
            for r in db.execute("""SELECT m.*,c.event FROM methods m JOIN edges e ON e.b=m.id
                                  AND e.kind='suggests' JOIN cases c ON c.id=e.a ORDER BY m.rowid"""):
                m=json.loads(r['body'])
                rows.append(dict(kind='方法',code=r['id'],title=m['title'],version=r['rev'],state=r['status'],
                          stamp=r['stamp'],detail=m['action']+'　'+m['condition']+'　停止条件　'+m['stop'],source=r['event']))
            for r in db.execute('SELECT * FROM vocab ORDER BY v'):
                rows.append(dict(kind='本体',code='OWL',title='团队本体',version=r['v'],state='已发布',
                                 stamp=r['stamp'],detail=r['reason'],source='概念与关系'))
        for r in self.stored():
            rows.append(dict(kind='专题',code=r['code'],title=r['title'],version=r['version'],state=r['state'],
                             stamp=r['stamp'],detail=r['rule'],source='、'.join(r['refs'])))
        latest={r['code']:r for r in rows}
        applicable=[r for r in rows if datetime.fromisoformat(r['stamp'])<=limit]
        targets={r['code'] for r in applicable if not q or clean(q) in clean(' '.join([r[k] for k in ('code','title','detail','source')]))}
        if not history:applicable=list({r['code']:r for r in applicable}.values())
        return dict(items=sorted([dict(r,latest=latest[r['code']]['version'],current=latest[r['code']]['state'])
             for r in applicable if r['code'] in targets],key=lambda x:(x['stamp'],x['version']),reverse=True))

    def links(self,q='',relation=''):
        self.team.member()
        if q:q=field(q,150)
        sc=self.team._checked_view(None)
        labels={r['id']:r['label'] for r in sc['nodes']}
        rows=[[labels[e['a']],e['term'],labels[e['b']],'登记'] for e in sc['edges']]
        rows.extend([[r['label'],'转述了',labels[r['activity']],'登记'] for r in sc['reports']])
        from team_memory import semantics
        for fact in semantics.inspect_rules(sc,self.team.orig.read)['facts']:rows.append([*fact,'推断'])
        fields=sorted({r[1] for r in rows})
        return dict(relations=fields,items=[r for r in rows if (not relation or relation==r[1]) and
                    (not q or clean(q) in clean(' '.join(r[:3])))])
