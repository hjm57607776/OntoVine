"""A versioned vocabulary. A definition id has stable semantics. Every use pins a release."""
import json, sqlite3, secrets, re, unicodedata
from difflib import SequenceMatcher
from contextlib import contextmanager
from team_memory import semantics
from datetime import datetime, timezone
from team_memory.library import field, Missing
from team_memory import term_candidates

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def uid():
    return 'n'+secrets.token_hex(8)

# 初始规模仅供单机演练，仅提醒整理在用定义。历史版本与实例另计。
REMINDERS={'concepts':30,'relations':50}
SYNONYMS=[('雷诺数','re','reynoldsnumber'),('斯特劳哈尔数','斯特罗哈数','st','strouhalnumber'),
          ('运动黏度','运动粘度'),('主张','论断'),('问题','研究问题'),('方法','核对方法'),
          ('材料','来源材料'),('条件','适用条件'),('经验','经验记忆'),('依据','基于')]

def norm(text):
    return re.sub(r'[\s_·\-（）()]+','',unicodedata.normalize('NFKC',text).casefold())

def canonical(text):
    x=norm(text)
    return next((g[0] for g in SYNONYMS if x in g),x)

def phrases(item):
    return [item['label']]+item.get('aliases',[])

def rank(items,label,skip='',*,evidence=()):
    q=canonical(label)
    if not q:raise ValueError('请填写有效的名称。')
    refs=tuple(x for x in evidence if isinstance(x,dict) and isinstance(x.get('text'),str)
               and isinstance(x.get('source'),str) and x['source'].strip() and
               all(x.get(k,True) is True for k in ('visible','active','有效','可见','可读')))
    def score(name):
        token=canonical(name)
        if token==q:return 1
        if token in q or q in token:return .92
        return SequenceMatcher(None,token,q).ratio()
    matches=[]
    for k,item in items.items():
        if k==skip or any(item.get(t,True) is not True for t in ('visible','可见','可读')):continue
        best=max(score(x) for x in phrases(item))
        same=best==1
        hint=None if same else term_candidates.reason(label,phrases(item),refs)
        if best>=.46 or hint:
            row=dict(key=k,label=item['label'],active=item['active'],same=same,score=round(best,2))
            if hint:
                row.update(score=hint[0],basis=hint[1],source=hint[2],weak=True)
            matches.append(row)
    ambiguous=term_candidates.multiple_senses(label) or sum(bool(x.get('weak') or x['same']) and x['active'] for x in matches)>1
    for row in matches:
        if row.get('weak'):row['ambiguous']=ambiguous
    return sorted(matches,key=lambda x:-x['score'])

def available(sc,group,key):
    item=sc[group].get(key,{})
    if not item.get('active'):return False
    try:
        for parent in ([key] if group=='concepts' else [item['left'],item['right']]):
            if any(sc['concepts'][k].get('visible',True) is not True for k in Vocabulary.lineage(sc,parent)):return False
    except (ValueError,KeyError):return False
    return True

def alias_candidates(sc,group,label,*,evidence=()):
    """Only pass a caller-authorized snapshot and supporting excerpts from the same scope."""
    if group not in REMINDERS:raise ValueError('请选择概念或关系。')
    rows=rank(sc[group],field(label,45),evidence=evidence)
    for r in rows:r['usable']=available(sc,group,r['key'])
    return rows

def clusters(sc,group):
    """同上级按子类归组，关系按连接类型归组。近名只供人核对。"""
    families={}
    for k,it in sc[group].items():
        if group=='concepts':
            family=k
            while sc[group][family]['parent']:family=sc[group][family]['parent']
            title=sc['concepts'][family]['label']
        else:title=' → '.join(sc['concepts'][it[x]]['label'] for x in ('left','right'))
        families.setdefault(title,[]).append(k)
    return families

def initial():
    concepts={}
    for key,label,scope in [
        ('Question','问题','团队要解决或核对的具体问题'),('Method','方法','可重复的检查、推导或实验方法'),
        ('Activity','活动','实际发生的一次运行、复核或讨论'),('Material','材料','有出处与版本的记录或文件'),
        ('Claim','主张','可以独立核实或反驳的说法'),('Condition','条件','判断成立需要满足的前提'),
        ('Argument','论证','依据如何支持或反驳主张'),('Decision','决策','在特定范围内作出的选择或批准'),
        ('Experience','经验','案例、核查策略或规程'),('Collection','记忆集合','组织关联记录的专题或案例集')]:
        concepts[key]=dict(label=label,description=scope,parent='',active=True)
    relations={}
    for key,label,left,right in [
        ('answers','回答','Claim','Question'),('uses','使用材料','Activity','Material'),
        ('applies','采用方法','Activity','Method'),('supports','支持','Argument','Claim'),
        ('basedOn','依据','Argument','Material'),('requires','需要条件','Method','Condition'),
        ('learnedFrom','源自活动','Experience','Activity'),('suggests','提炼方法','Experience','Method'),
        ('addresses','针对问题','Experience','Question'),('reviews','评议方法','Decision','Method'),
        ('includes','收录经验','Collection','Experience'),('documents','记录论证','Experience','Argument')]:
        relations[key]=dict(label=label,description='',left=left,right=right,active=True)
    return dict(concepts=concepts,relations=relations)

DDL="""
CREATE TABLE IF NOT EXISTS vocab(v INTEGER PRIMARY KEY,body TEXT NOT NULL,reason TEXT,stamp TEXT);
CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,kind TEXT,label TEXT,v INTEGER REFERENCES vocab,source TEXT);
CREATE TABLE IF NOT EXISTS edges(id TEXT PRIMARY KEY,kind TEXT,a TEXT REFERENCES nodes,b TEXT REFERENCES nodes,
  v INTEGER REFERENCES vocab,UNIQUE(kind,a,b));
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY REFERENCES nodes,event TEXT UNIQUE,body TEXT,stamp TEXT);
CREATE TABLE IF NOT EXISTS receipts(case_id TEXT REFERENCES cases,origin TEXT,stamp TEXT,PRIMARY KEY(case_id,origin));
CREATE TABLE IF NOT EXISTS methods(id TEXT REFERENCES nodes,rev INTEGER,body TEXT,status TEXT,shared INTEGER,stamp TEXT,
  PRIMARY KEY(id,rev));
CREATE VIEW IF NOT EXISTS latest_method AS SELECT m.* FROM methods m WHERE rev=(SELECT max(rev) FROM methods WHERE id=m.id);
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY,groupname TEXT,choice TEXT,label TEXT,reason TEXT,
 source TEXT,target TEXT,v INTEGER REFERENCES vocab,stamp TEXT,status TEXT,resolved_v INTEGER, UNIQUE(groupname,label,source,choice,reason));
CREATE TABLE IF NOT EXISTS feedback(method TEXT,rev INTEGER,role TEXT,outcome TEXT,stamp TEXT,
  FOREIGN KEY(method,rev) REFERENCES methods(id,rev));
"""
class Vocabulary:
    def __init__(self,path):
        self.path=path
        self.path.parent.mkdir(exist_ok=True,parents=True)
        with self.db(True) as db:
            db.executescript(DDL)
            db.execute('INSERT OR IGNORE INTO vocab VALUES(1,?,?,?)',(json.dumps(initial(),ensure_ascii=False),'首版团队记忆本体',now()))

    @contextmanager
    def db(self,write=False):
        db=sqlite3.connect(self.path,timeout=8)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            if not write:db.execute('PRAGMA query_only=ON')
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
        finally: db.close()

    @staticmethod
    def schema(db,v=None):
        row=db.execute('SELECT * FROM vocab WHERE v=coalesce(?,(SELECT max(v) FROM vocab))',(v,)).fetchone()
        if not row:raise Missing('没有该本体版本')
        return dict(v=row['v'],**json.loads(row['body']))

    @staticmethod
    def lineage(sc,key,active=True):
        result=set()
        while key:
            item=sc['concepts'].get(key)
            if not item or (active and not item['active']) or key in result:
                raise ValueError('该概念或上级概念不可用。')
            result.add(key)
            key=item['parent']
        if not result:raise ValueError('请选择概念。')
        return result

    def candidates(self,group,label):
        if hasattr(self,'member'):self.member()
        if group not in REMINDERS:raise ValueError('请选择概念或关系。')
        with self.db() as db:
            return dict(hits=alias_candidates(self.schema(db),group,label))

    def change(self,expected,group,action,reason='',key='',label='',description='',parent='',left='',right='',publish=False,proposal='',policy=''):
        if hasattr(self,'member'):self.member()
        if group not in ('concepts','relations') or action not in ('add','edit','disable','enable','alias'):
            raise ValueError('请核对变更类型。')
        with self.db(True) as db:
            sc=self.schema(db)
            if sc['v']!=expected:raise ValueError('本体已有新版本，请刷新后重新预览。')
            if policy and action!='add':raise ValueError('新规则需另建定义。')
            if proposal:
                prop=db.execute("SELECT * FROM proposals WHERE id=? AND status='待审'",(proposal,)).fetchone()
                if not prop or prop['groupname']!=group or action not in ('add','alias'):
                    raise ValueError('这份提案已处理或分类不同，请刷新。')
                if norm(label)!=norm(prop['label']):raise ValueError('请核对提案原词。')
                if action=='alias' and prop['target'] and key!=prop['target']:
                    raise ValueError('原提案对应的定义不同，请重新核对。')
                self.verify(dict(refs=[prop['source']]))
            items=sc[group]
            if action=='add':
                if policy and group=='concepts':
                    if policy not in semantics.POLICY or semantics.POLICY[policy] not in self.lineage(sc,parent):
                        raise ValueError('所选规则与上级分类不符，请检查所属大类。')
                    inherited={sc['concepts'][k].get('policy') for k in self.lineage(sc,parent)}
                    if policy in inherited:raise ValueError('已从上级继承该规则。')
                    if policy=='simulation' and 'batch' not in inherited:
                        raise ValueError('请先选择带批次要求的上级工况材料。')
                if policy and group=='relations' and (policy not in semantics.KINDS or left!=right):
                    raise ValueError('对称或传递关系需使用相同的左右端分类。')
                key=uid()
                obj=items[key]=dict(active=True)
                if policy:obj['policy']=policy
                if group=='concepts':
                    if parent:self.lineage(sc,parent)
                    obj['parent']=parent
                else:
                    self.lineage(sc,left)
                    self.lineage(sc,right)
                    obj.update(left=left,right=right)
            elif key not in items:raise ValueError('没有找到这个定义。')
            else:obj=items[key]
            before=json.dumps(obj,sort_keys=True)
            near=[]
            if action in ('add','edit','alias'):
                label=field(label,45)
                near=rank({k:i for k,i in items.items() if k!=key},label)
                if near and near[0]['same']:
                    raise ValueError('已有相同名称或别名「'+near[0]['label']+'」，请复用原项。若含义不同，请加上限定词。')
                if action in ('add','edit') and any(h.get('ambiguous') and h['active'] for h in near):
                    raise ValueError('简称有多种可能含义，请加上领域限定词，或使用限定场景的别名。')
                if action=='alias':
                    if not available(sc,group,key):raise ValueError('停用定义或上级不可补别名。')
                    if term_candidates.multiple_senses(label) or any(h.get('weak') and h['active'] for h in near):
                        raise ValueError('简称可能对应不同含义，请加限定词，或改用限定场景的别名。')
                    if norm(label) in [norm(n) for n in phrases(obj)]:raise ValueError('该名称已收录。')
                    obj.setdefault('aliases',[]).append(label)
                else:
                    if action=='edit' and obj['label']!=label:
                        obj['aliases']=[x for x in obj.get('aliases',[]) if norm(x)!=norm(label)]+[obj['label']]
                    obj.update(label=label,description=field(description,200) if description else '')
            else:
                obj['active']=action=='enable'
            if json.dumps(obj,sort_keys=True)==before:raise ValueError('定义没有变化，无须创建新版本。')
            remind=sum(i['active'] for i in items.values())>=REMINDERS[group] or len(obj.get('aliases',[]))>=12
            if group=='concepts':
                affected={k for k in items if key in self.lineage(sc,k,False)}
                related={k for k,i in sc['relations'].items() if {i['left'],i['right']} & affected}
                if action=='enable':self.lineage(sc,key)
            else:
                affected=set()
                related={key}
                if action=='enable':
                    self.lineage(sc,obj['left'])
                    self.lineage(sc,obj['right'])
            nodes=[dict(n) for n in db.execute('SELECT * FROM nodes') if n['kind'] in affected]
            ids={n['id'] for n in nodes}
            edges=[dict(e) for e in db.execute('SELECT * FROM edges') if e['kind'] in related or {e['a'],e['b']}&ids]
            impact=dict(remind=remind,near=near,nodes=len(nodes),edges=len(edges),examples=list(dict.fromkeys(
                [n['label'] for n in nodes]+[db.execute('SELECT label FROM nodes WHERE id=?',(e['a'],)).fetchone()[0] for e in edges])),
                dependent=sorted([sc['concepts'][k]['label'] for k in affected-{key}]+[sc['relations'][k]['label'] for k in related if k!=key]))
            signature=self.impact_key(expected,group,action,key if action!='add' else '',obj,impact,proposal)
            if publish is not False:
                if publish!=signature:raise ValueError('影响范围已变化，请重新预览。')
                desc={'alias':'补充别名','add':'新增','edit':'更名或澄清','disable':'停用','enable':'启用'}[action]
                sc.pop('v')
                db.execute('INSERT INTO vocab VALUES(?,?,?,?)',(expected+1,json.dumps(sc,ensure_ascii=False),
                    f'{desc}「{obj["label"]}」　'+field(reason,160),now()))
                if proposal:
                    db.execute("UPDATE proposals SET status='已发布',resolved_v=? WHERE id=?",(expected+1,proposal))
            return dict(impact,signature=signature)

    @staticmethod
    def impact_key(*parts):
        import hashlib
        return hashlib.sha256(json.dumps(parts,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

    def add_node(self,db,sc,kind,label,source=''):
        self.lineage(sc,kind)
        key=uid()
        db.execute('INSERT INTO nodes VALUES(?,?,?,?,?)',(key,kind,field(label,300),sc['v'],source))
        return key

    def explain_link(self,db,sc,kind,a,b):
        r=sc['relations'].get(kind)
        if not r or not r['active']:raise ValueError('该关系已停用或不存在。')
        if kind=='suggests' and not semantics.active_relation(sc,'requires'):
            raise ValueError('适用条件关系已停用，不能新增案例提炼的方法。')
        checks=[]
        for side,value,target in [('左端',a,r['left']),('右端',b,r['right'])]:
            rec=db.execute('SELECT kind,label,source FROM nodes WHERE id=?',(value,)).fetchone()
            if not rec:raise ValueError('请选择已有记录。')
            ok=target in self.lineage(sc,rec['kind'])
            actual=sc['concepts'][rec['kind']]['label']
            required=sc['concepts'][target]['label']
            msg=f'{side}需要「{required}」，所选记录属于「{actual}」'
            if not ok:raise ValueError(msg+'，类型不符。')
            checks.append(msg+('，直接符合。' if actual==required else '，上级分类符合。'))
        return checks

    def connect_nodes(self,db,sc,kind,a,b):
        self.explain_link(db,sc,kind,a,b)
        db.execute('INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?)',(uid(),kind,a,b,sc['v']))

    def describe(self,v=None):
        if hasattr(self,'member'):self.member()
        with self.db() as db:return self.snapshot(db,v)

    def snapshot(self,db,v=None):
        sc=self.schema(db,v)
        versions=[dict(row) for row in db.execute('SELECT v,reason,stamp FROM vocab ORDER BY v DESC')]
        schemas={r['v']:json.loads(r['body']) for r in db.execute('SELECT v,body FROM vocab WHERE v<=?',(sc['v'],))}
        for name,group in [('nodes','concepts'),('edges','relations')]:
            sc[name]=[dict(r,term=schemas[r['v']][group][r['kind']]['label']) for r in db.execute(
                f'SELECT * FROM {name} WHERE v<=? ORDER BY rowid DESC',(sc['v'],))]
        sc=semantics.active_projection(sc)
        nodes={n['id']:n for n in sc['nodes']}
        batches=self.orig.batch_keys() if hasattr(self,'orig') else ()
        batches_by_code={**semantics.BATCH,**{code:k for k in batches for code in (k,k+'-CL')}}
        for n in nodes.values():
            batch=batches_by_code.get(n['source'].split(' v')[0])
            if batch:n['caseBatch']=batch
        # Preserve the batch constraint on automatic activities even when the case
        # relation has been retired. Use only the surviving material links.
        inputs={}
        linked=semantics.active_relation(sc,'learnedFrom')
        cases={r['id']:json.loads(r['body']) for r in db.execute('SELECT * FROM cases')} if linked else {}
        for edge in sc['edges']:
            if edge['kind']=='learnedFrom' and edge['a'] in cases:
                refs=cases[edge['a']]['refs']
                inputs[edge['b']]={batches_by_code.get(ptr.split(' v')[0]) for ptr in refs}-{None}
            elif not linked and edge['kind']=='uses' and not nodes[edge['a']]['source']:
                batch=nodes[edge['b']].get('caseBatch')
                if batch:inputs.setdefault(edge['a'],set()).add(batch)
        for activity,batches in inputs.items():
            if len(batches)==1:nodes[activity]['caseBatch']=next(iter(batches))
        methods={r['id']:r for r in db.execute('SELECT * FROM latest_method')}
        for e in sc['edges']:
            a,b=e['a'],e['b']
            if e['kind']=='requires' and a in methods:
                row=methods[a]
                rule=json.loads(row['body'])
                nodes[a].update(label=rule['title'],methodVersion=row['rev'],reviewStatus=row['status'])
                nodes[b].update(label=rule['condition'],methodVersion=row['rev'])
            if e['kind']=='reviews' and b in methods:
                matched=re.search(r' · v(\d+)$',nodes[a]['label'])
                if matched:nodes[a]['reviewVersion']=int(matched[1])
        # Reports describe the review, not the original computation's inputs.
        activities={e['a']:e['b'] for e in sc['edges'] if e['kind']=='learnedFrom'}
        sc['reports']=[]
        for r in db.execute("SELECT case_id,origin FROM receipts WHERE origin LIKE '转述记录 %' ORDER BY rowid"):
            if r['case_id'] not in activities:continue
            try:item=json.loads(r['origin'].split(' ',1)[1])
            except ValueError:continue
            if not isinstance(item,dict) or 'fingerprint' not in item or item.get('v',1)>sc['v']:continue
            sc['reports'].append(dict(id='report'+self.impact_key(r['case_id'],r['origin']),label=item['event'],
                                       source=item['source'],activity=activities[r['case_id']]))
        projected=semantics.active_projection(sc)
        return dict(projected,versions=versions,reminders=REMINDERS,clusters={g:clusters(sc,g) for g in REMINDERS})

    def validate_graph(self,db):
        with semantics.LOCK:
            semantics.enforce(*semantics.compile_graph(self.snapshot(db),self.orig.read))

    def _checked_view(self,v):
        self.member()
        sc=self.describe(v)
        pointers={r['source'] for r in sc['nodes']+sc.get('reports',[]) if r.get('source')}
        if pointers:self.verify(dict(refs=sorted(pointers)))
        return sc

    def reason(self,v=None):
        return semantics.inspect_rules(self._checked_view(v),self.orig.read)

    def export(self,v=None):
        return semantics.export(self._checked_view(v),self.orig.read)
