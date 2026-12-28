"""第三阶段。知识卡与团队经验共用查询入口，原件按需校验，审核与披露是两次决定。"""
import json, math, re
from team_memory import origins, retrieval
from team_memory import semantics
from team_memory.library import BASE, Missing, field, clean, terms
from team_memory.evidence import Originals, reference_speed
from team_memory.checkpoints import Checkpoints
from team_memory.ontology import Vocabulary, now, uid, norm, phrases, available, alias_candidates

TEMPLATES={
 'speed':dict(title='先核对入口速度定义',tags='雷诺数 Re St 参考速度 平均速度 峰值 入口剖面 圆柱绕流',
    condition='正在按二维通道基准比较，且入口为对应的抛物线剖面。',
    action='对照本批工况与 P1 第 8–10 行。用截面平均速度作分母，先区分平均值与峰值。',
    reason='这两个速度代表不同的量，误用会直接改变 Re 和 St。',
    stop='剖面或基准变了，重新核定义。定义未知或冲突时暂停换算。'),
 'cycle':dict(title='按时间列数完整周期',tags='频率 St 周期 采样 升力 时间轴 输出间隔 圆柱绕流',
    condition='从本批稳定单周期升力信号估计频率，时间单位与窗口已核对。',
    action='用相邻同相峰之间的间隔数除以首尾峰时间差。两端均为峰时，完整周期数比峰数少一。',
    reason='把峰数当周期数会高估频率。时间间隔取自输出记录。',
    stop='时间轴未核实、窗口不稳定或有多频成分时暂停。已有独立测频时先核对其来源。')}
ERR='此操作不在当前权限内。'

def pack(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True)

def evaluate(code,profile,timing):
    if code=='speed':
        return {'known':('apply','已核对本批二维抛物线入口。'),
                'uniform':('skip','均匀入口不套用抛物线换算。'),
                'unknown':('ask','本次入口采用什么速度剖面？'),
                'conflict':('pause','入口说明相互矛盾，请核实定义后再换算。')}[profile]
    if code=='cycle':
        return {'known':('apply','按本批输出时间和稳定窗口核对。'),
                'independent':('skip','已有独立测频，先核对其适用窗口。'),
                'unknown':('ask','能否提供可确认输出时刻的独立记录？'),
                'conflict':('pause','时标记录冲突，暂停频率与 St 判断。')}[timing]
    return ('manual','请先对照这条经验的适用条件。')

class Team(Vocabulary):
    def __init__(self,path,originals,local_profile='default'):
        super().__init__(path)
        self.orig=originals
        self.role=originals.role
        self.work=Checkpoints(self,local_profile)
        self.extra=Originals(originals.root,self.role,BASE/'case_sources.json')

    def member(self):
        if self.role!='member':raise Missing(ERR)

    def route(self,name,data):
        if self.role=='visitor':raise Missing(ERR)
        allowed={'find':self.find,'check':self.check,'feedback':self.feedback,
                 'tasks':self.work.listing,'resume':self.work.resume,'saveTask':self.work.save,'forgetTask':self.work.forget}
        if self.role=='member':
            allowed.update(vocab=self.describe,change=self.change,similar=self.candidates,
                           propose=self.propose,proposals=self.proposals,resolve=self.resolve,
                           reason=self.reason,graph=self.export,attach=self.attach,prepare=self.prepare,
                           record=self.record,waiting=self.waiting,desk=self.desk,decide=self.decide,extend=self.extend,revise=self.revise,history=self.history)
        if name not in allowed:raise Missing(ERR)
        return allowed[name](**data)

    def propose(self,group,choice,label,reason,source,target=''):
        """Sole receiver of future model output. No mutations of the published vocabulary."""
        self.member()
        if group not in ('concepts','relations') or choice not in ('new','alias','reuse','unknown'):
            raise ValueError('请提供有效的提案类型。')
        label=field(label,45)
        reason=field(reason,240)
        rec=self.orig.read(source)['source']
        ptr=source+' v'+str(rec['version'])
        with self.db(True) as db:
            sc=self.schema(db)
            if choice in ('reuse','alias'):
                if not available(sc,group,target):raise ValueError('请提供可核对的现有定义，或选择暂无法判断。')
            elif target:raise ValueError('建议新增或暂无法判断时，不得绑定现有定义。')
            for r in db.execute("SELECT * FROM proposals WHERE groupname=? AND source=? AND status='待审'",(group,ptr)):
                if norm(r['label'])==norm(label):
                    return dict(duplicate=True,id=r['id'])
            key=uid()
            row=db.execute("INSERT OR IGNORE INTO proposals VALUES(?,?,?,?,?,?,?,?,?,'待审',NULL)",
                           (key,group,choice,label,reason,ptr,target,sc['v'],now()))
            return dict(duplicate=not row.rowcount)

    def proposals(self):
        self.member()
        with self.db() as db:
            sc=self.schema(db)
            return dict(items=[dict(r,near=alias_candidates(sc,r['groupname'],r['label'])) for r in
                    db.execute("SELECT * FROM proposals WHERE status='待审' ORDER BY rowid DESC")])

    def resolve(self,id,expected,target=''):
        self.member()
        with self.db(True) as db:
            sc=self.schema(db)
            row=db.execute("SELECT * FROM proposals WHERE id=? AND status='待审'",(id,)).fetchone()
            if not row or sc['v']!=expected:raise ValueError('提案或定义发生变化，请刷新。')
            if target:
                self.verify(dict(refs=[row['source']]))
                if not available(sc,row['groupname'],target):raise ValueError('该定义不可用。')
                if row['target'] and row['target']!=target:raise ValueError('目标与原提案不同，请重新核对。')
            db.execute('UPDATE proposals SET status=?,resolved_v=?,target=? WHERE id=?',
                       ('采用已有' if target else '不采纳',expected,target,id))
        return dict(ok=True)

    def attach(self,expected,kind,label='',source='',a='',b='',confirmed=False):
        self.member()
        with self.db(True) as db:
            sc=self.schema(db)
            if sc['v']!=expected:raise ValueError('定义已更新，请刷新。')
            if a or b:
                checks=self.explain_link(db,sc,kind,a,b)
                if db.execute('SELECT 1 FROM edges WHERE kind=? AND a=? AND b=?',(kind,a,b)).fetchone():
                    raise ValueError('这条关系已经登记，无须重复添加。')
                if db.execute('SELECT 1 FROM nodes WHERE (id=? OR id=?) AND source=?',(a,b,'')).fetchone():
                    raise ValueError('案例自动生成的记录由原复核流程维护。请选择有原件出处的记录。')
                pointers=[n[0] for n in db.execute('SELECT source FROM nodes WHERE id=? OR id=?',(a,b))]
                self.verify(dict(refs=pointers))
                db.execute('SAVEPOINT proposed_edge')
                self.connect_nodes(db,sc,kind,a,b)
                self.validate_graph(db)
                if confirmed is not True:
                    db.execute('ROLLBACK TO proposed_edge')
                    return dict(checks=checks)
            else:
                rec=self.orig.read(source)['source']
                ptr=f'{source} v{rec["version"]}'
                label=field(label,200)
                if db.execute('SELECT 1 FROM nodes WHERE source=? AND label=? AND kind=?',(ptr,label,kind)).fetchone():
                    raise ValueError('这份材料已登记同一记录。')
                self.add_node(db,sc,kind,label,ptr)
                self.validate_graph(db)
        return {'ok':True}

    def prepare(self):
        self.member()
        draft=self.extra.read('A-01')
        review=self.extra.read('R-01')
        actual=self.orig.calculate('A')
        old=re.search(r'参考速度 ([0-9.]+) m/s，得到 St＝([0-9.]+)',draft['lines'][2])
        if not old or 'R-01' not in review['lines'][0] or '入口中心峰值' not in review['lines'][1]:
            raise ValueError('样例依据无法核对。')
        speed,oldst=map(float,old.groups())
        if speed!=actual['umax'] or not math.isclose(actual['frequency']*actual['diameter']/speed,oldst):
            raise ValueError('原记录口径不一致。')
        return dict(draft=draft['lines'],review=review['lines'],issue='同一基准下，计算 St 该用哪个入口速度？',
            before=f'草稿使用入口峰值 {speed:g} m/s，得到 St = {oldst:.4f}。',
            after=f'改用入口平均速度 {actual["speed"]:g} m/s，St = {actual["st"]:.4f}。',
            reason='同一升力信号，修改的是参考速度。周期检查是预防误用的附加方法。现有依据不足以决定重跑。',
            refs=[r['code']+' v'+str(r['version']) for r in [draft['source'],review['source'],*actual['sources']]],
            methods=TEMPLATES)

    def verify(self,body):
        for ptr in body['refs']:
            code,version=ptr.rsplit(' v',1)
            (self.extra if code in self.extra.registered else self.orig).read(code,int(version))

    def _shared_intact(self, evidence):
        """Validate sealed teaching-case dependencies without exposing private records."""
        from team_memory.evidence import checked_path, MAX_BYTES
        from hashlib import sha256
        try:
            refs=json.loads(evidence)['refs']
            if not refs:return False
            for ptr in refs:
                code,version=ptr.rsplit(' v',1)
                source=self.extra if code in self.extra.registered else self.orig
                rec=source.registered[code]
                if str(rec['version'])!=version:return False
                file=checked_path(source.root,'首轮样例/'+rec['path'])
                with file.open('rb') as f:
                    if sha256(f.read(MAX_BYTES+1)).hexdigest()!=rec['sha256']:return False
            return True
        except (OSError,KeyError,AttributeError,ValueError,TypeError):
            return False

    def waiting(self):
        self.member()
        with self.db() as db:
            return dict(items=[dict(request=origins.restore(r['payload']),slot=r['id'],stamp=r['stamp']) for r in origins.waiting(db)])

    def record(self,example=False,retold=False,source='',event='',issue='',before='',after='',reason='',method=None,topic='',disposition='',confirmation='',context=None,hold=False,slot='',note=''):
        self.member()
        if example is True:
            preview=self.prepare()
            body={k:preview[k] for k in ('issue','before','after','reason','refs')}
            event='R-01'
            rules=TEMPLATES
        else:
            if retold:raise ValueError('请登记独立来源。')
            rec=self.orig.read(source)['source']
            event=field(event,55)
            if event.startswith('转述记录 '):raise ValueError('该编号前缀为来源登记保留。')
            if norm(event).startswith('r01'):raise ValueError('该编号为教学样例保留。')
            body=dict(issue=field(issue,120),before=field(before,200),after=field(after,200),
                      reason=field(reason,240),refs=[source+' v'+str(rec['version'])])
            if topic:body['topic']=field(topic,60)
            meta=origins.context(context)
            if meta:body['context']=meta
            origins.metadata(body,self.orig.batch_keys())
            method=self.clean_method(method)
            rules={'manual':method}
        with self.db(True) as db:
            if not norm(event):raise ValueError('请填写有实际内容的复核编号。')
            existing=db.execute('SELECT * FROM cases ORDER BY rowid').fetchall()
            fingerprint=self.impact_key(body,rules)
            waiting=next((r for r in origins.waiting(db) if r['event']==norm(event)),None)
            if slot and (not waiting or waiting['id']!=slot or example):raise ValueError('待核项已变化，请重新打开。')
            if waiting and (not slot or waiting['fingerprint']!=fingerprint):
                raise ValueError('该编号已暂存，请从来源待核区重新核对材料和版本。')
            def resolved():
                if waiting:db.execute('DELETE FROM origin_queue WHERE id=?',(slot,))
            for rec in db.execute("SELECT origin FROM receipts WHERE origin LIKE '转述记录 %'"):
                try:prior=json.loads(rec['origin'].split(' ',1)[1])
                except ValueError:continue
                if isinstance(prior,dict) and norm(prior.get('event',''))==norm(event):
                    if prior.get('fingerprint')!=fingerprint:raise ValueError('原转述编号已用，内容不同，请先核对。')
                    return dict(duplicate=True)
            prev=next((c for c in existing if norm(c['event'])==norm(event)),None)
            if prev:
                if not example and not any(json.loads(r['body'])==dict(method,code='manual') for r in self.rows(db) if r['event']==prev['event']):
                    raise ValueError('同一编号下的方法有变化，请先核对原记录。')
                if {k:v for k,v in json.loads(prev['body']).items() if k!='originReview'}!=body:raise ValueError('同一复核编号的内容不同，请核对来源，已保留原记录。')
                if retold:
                    db.execute('INSERT OR IGNORE INTO receipts VALUES(?,?,?)',(prev['id'],'R-01-转述 · 同一复核意见第 4 行',now()))
                return dict(duplicate=True)
            if retold:raise ValueError('先登记复核原件。')
            overlaps=[]
            for c in existing:
                prior=json.loads(c['body'])
                if all(prior.get(k)==body.get(k) for k in ('issue','before','after','reason','refs')):
                    raise ValueError('相同依据和改判已经登记，请先核对是否来自同一次复核。')
                if example:continue
                hit=origins.clues(body,prior,self.orig.batch_keys())
                if hit:
                    overlaps.append(dict(event=c['event'],issue=prior['issue'],before=prior['before'],
                                         after=prior['after'],sources=prior['refs'],**hit))
            if not example and (overlaps or disposition or hold or slot):
                signature=self.impact_key(event,fingerprint,overlaps,slot)
                if hold is True and not disposition and not slot:disposition='defer'
                if not disposition:return dict(needsReview=overlaps,confirmation=signature)
                if not (hold is True and disposition=='defer') and confirmation!=signature:
                    raise ValueError('记录或相关案例已变化，请重新预览。')
                if disposition=='defer':
                    if waiting:return dict(deferred=True)
                    db.execute("""CREATE TABLE IF NOT EXISTS origin_queue (
                        id TEXT PRIMARY KEY,event TEXT UNIQUE,fingerprint TEXT,payload TEXT,stamp TEXT)""")
                    db.execute("INSERT INTO origin_queue VALUES (?,?,?,?,?)",
                        (uid(),norm(event),fingerprint,pack(dict(event=event,body=body,method=method)),now()))
                    return dict(deferred=True)
                if disposition!='independent':
                    match=next((c for c in existing if 'retell/'+c['event']==disposition),None)
                    hit=next((r for r in overlaps if match and r['event']==match['event']),None)
                    if not hit or not hit['mergeable']:raise ValueError('未找到可确认的同源候选，或来源线索存在冲突。')
                    self.verify(json.loads(match['body']))
                    review=field(note,180) if note or not hit['refs'] else '已核对共同原件版本'
                    origin='转述记录 '+pack(dict(event=event,source=body['refs'][0],fingerprint=fingerprint,
                        signals=hit['signals'],review=review,context=body.get('context',{}),v=self.schema(db)['v']))
                    db.execute('INSERT INTO receipts VALUES(?,?,?)',(match['id'],origin,now()))
                    self.validate_graph(db)
                    resolved()
                    return dict(duplicate=True)
                if not overlaps and not waiting:raise ValueError('没有待核对的候选。')
                body['originReview']=dict(events=[h['event'] for h in overlaps],
                    reason=field(note,180) if note or not any(h['refs'] for h in overlaps) else '已核实发生了单独复核')
                resolved()
            sc=self.schema(db)
            def node(k,t,src=''):return self.add_node(db,sc,k,t,src)
            def link(k,x,y):self.connect_nodes(db,sc,k,x,y)
            case=node('Experience','纠错案例 · '+event)
            db.execute('INSERT INTO cases VALUES(?,?,?,?)',(case,event,pack(body),now()))
            db.execute('INSERT INTO receipts VALUES(?,?,?)',(case,event,now()))
            q=node('Question',body['issue'])
            act=node('Activity','复核 · '+event)
            link('learnedFrom',case,act)
            link('addresses',case,q)
            claim=node('Claim',body['after'])
            link('answers',claim,q)
            arg=node('Argument',body['reason'])
            link('supports',arg,claim)
            link('documents',case,arg)
            for ref in body['refs']:
                mat=node('Material',ref,ref)
                link('uses',act,mat)
                link('basedOn',arg,mat)
            for key,rule in rules.items():
                self.new_method(db,sc,case,rule,key)
            self.validate_graph(db)
        return dict(duplicate=False)

    @staticmethod
    def clean_method(method):
        if not isinstance(method,dict) or method.keys()-{'gate'}!=TEMPLATES['speed'].keys():raise ValueError('请补齐核对方法。')
        gate=method.get('gate','')
        if gate not in ('','profile','timing','both'):raise ValueError('请选择支持的适用条件。')
        rule={k:field(method[k],100 if k=='title' else 210) for k in TEMPLATES['speed']}
        if gate:rule['gate']=gate
        return rule

    def new_method(self,db,sc,case,rule,key):
        if not self._method_path(sc):raise ValueError('方法的来源或条件关系已停用。')
        mid=self.add_node(db,sc,'Method',rule['title'])
        self.connect_nodes(db,sc,'suggests',case,mid)
        cond=self.add_node(db,sc,'Condition',rule['condition'])
        self.connect_nodes(db,sc,'requires',mid,cond)
        db.execute('INSERT INTO methods VALUES(?,?,?,?,?,?)',(mid,1,pack(dict(rule,code=key)),'待复核',0,now()))

    def extend(self,event,method):
        self.member()
        rule=self.clean_method(method)
        with self.db(True) as db:
            case=db.execute('SELECT * FROM cases WHERE event=?',(event,)).fetchone()
            if not case:raise Missing('请核对案例编号。')
            self.verify(json.loads(case['body']))
            for item in self.rows(db):
                if item['event']!=event:continue
                old=json.loads(item['body'])
                if all(old.get(k)==v for k,v in rule.items()) and old.get("gate")==rule.get("gate"):return dict(duplicate=True)
                if norm(old['title'])==norm(rule['title']) or (old['condition'],old['action'])==(rule['condition'],rule['action']):
                    raise ValueError('已有同名或同一条件下的相同做法，请先检查现有方法。')
            self.new_method(db,self.schema(db),case['id'],rule,'manual')
            self.validate_graph(db)
        return dict(duplicate=False)

    @staticmethod
    def rows(db):
        return db.execute("""SELECT m.*,c.event,c.body AS evidence FROM latest_method m
          JOIN edges e ON e.kind='suggests' AND e.b=m.id JOIN cases c ON c.id=e.a ORDER BY e.rowid""").fetchall()

    def desk(self):
        self.member()
        with self.db() as db:
            cases=[]
            rows=self.rows(db)
            for c in db.execute('SELECT * FROM cases ORDER BY rowid DESC'):
                body=json.loads(c['body'])
                try:self.verify(body);valid=True
                except ValueError:valid=False
                methods=[]
                for r in rows:
                    if r['event']!=c['event']:continue
                    rule=json.loads(r['body'])
                    feedback=[dict(x) for x in db.execute('SELECT rev,outcome,count(*) AS total FROM feedback WHERE method=? GROUP BY rev,outcome',(r['id'],))]
                    methods.append(dict(rule,id=r['id'],rev=r['rev'],status=r['status'],shared=r['shared'],feedback=feedback))
                refs=[dict(x) for x in db.execute('SELECT origin,stamp FROM receipts WHERE case_id=? ORDER BY rowid',(c['id'],))]
                for r in refs:
                    if r['origin'].startswith('转述记录 '):
                        try:
                            item=json.loads(r['origin'].split(' ',1)[1])
                            r['origin']=item['event']+' · 同源转述 · '+item['source']
                            r['review']=item.get('review','')
                            r['signals']=item.get('signals',[])
                        except (KeyError,TypeError,ValueError):pass
                cases.append(dict(body,event=c['event'],valid=valid,receipts=refs,methods=methods))
        return dict(cases=cases)

    def history(self,id):
        self.member()
        with self.db() as db:
            versions=[dict(json.loads(r['body']),rev=r['rev'],status=r['status'],shared=r['shared'],stamp=r['stamp'])
                      for r in db.execute('SELECT * FROM methods WHERE id=? ORDER BY rev DESC',(id,))]
            if not versions:raise Missing(ERR)
            return dict(versions=versions)

    def revise(self,id,expected,method,reason):
        self.member()
        rule=self.clean_method(method)
        with self.db(True) as db:
            rows=self.rows(db)
            row=next((r for r in rows if r['id']==id),None)
            if not row or row['rev']!=expected:raise ValueError('经验版本已变化，请重新查看。')
            if row['status']=='已停用':raise ValueError('停用的方法需先重新提请。')
            self.verify(json.loads(row['evidence']))
            for r in rows:
                if r['event']!=row['event']:continue
                old=json.loads(r['body'])
                if r['id']==id:
                    if all(old[k]==rule[k] for k in TEMPLATES['speed']) and old.get('gate')==rule.get('gate'):
                        raise ValueError('方法没有变化。')
                elif norm(old['title'])==norm(rule['title']) or (old['condition'],old['action'])==(rule['condition'],rule['action']):
                    raise ValueError('同一案例已存在同名或同条件同做法的方法。')
            sc=self.schema(db)
            for cls in ['Method','Condition','Experience']:self.lineage(sc,cls)
            if not self._method_path(sc):raise ValueError('方法关联已停用。')
            rev=expected+1
            rule.update(code='manual',changeReason=field(reason,210))
            db.execute('INSERT INTO methods VALUES(?,?,?,?,?,?)',(id,rev,pack(rule),'待复核',0,now()))
            did=self.add_node(db,sc,'Decision',f'本机演练 · 修订送审 · {rule["title"]} · v{rev}')
            self.connect_nodes(db,sc,'reviews',did,id)
            self.validate_graph(db)
        return dict(rev=rev)

    def decide(self,id,expected,action,checked=False):
        self.member()
        with self.db(True) as db:
            row=next((r for r in self.rows(db) if r['id']==id),None)
            if not row or expected!=row['rev']:raise ValueError('经验版本已变化，请重新查看。')
            rule=json.loads(row['body'])
            code=rule['code']
            status,shared=row['status'],row['shared']
            if action=='通过' and status=='待复核':
                if checked is not True:raise ValueError('请先核对正例、例外和材料不足的情况。')
                self.verify(json.loads(row['evidence']))
                if code in TEMPLATES:
                    negative=('uniform','known') if code=='speed' else ('known','independent')
                    if [evaluate(code,*x)[0] for x in [('known','known'),negative,('unknown','unknown')]]!=['apply','skip','ask']:
                        raise ValueError('适用条件检查未通过。')
                status='本机已核'
            elif action=='共享' and status=='本机已核' and code in TEMPLATES and not shared:
                self.verify(json.loads(row['evidence']))
                if rule!=dict(TEMPLATES[code],code=code):raise ValueError('内容变化，不能共享。')
                shared=1
            elif action=='取消共享' and shared:shared=0
            elif action=='停用' and status!='已停用':status,shared='已停用',0
            elif action=='重新提请' and status=='已停用':status='待复核'
            else:raise ValueError('当前状态不支持这个操作。')
            sc=self.schema(db)
            if action in ('通过','共享','重新提请'):
                self.lineage(sc,'Method')
                if not self._method_path(sc):raise ValueError('方法的来源或条件关系已停用。')
            db.execute('INSERT INTO methods VALUES(?,?,?,?,?,?)',(id,expected+1,row['body'],status,shared,now()))
            if action in ('停用','取消共享') and (not sc['concepts']['Decision']['active'] or not sc['relations']['reviews']['active'] or not sc['concepts']['Method']['active']):
                return dict(ok=True)
            did=self.add_node(db,sc,'Decision',f'本机演练 · {action} · {rule["title"]} · v{expected+1}')
            self.connect_nodes(db,sc,'reviews',did,id)
            if action not in ('停用','取消共享'):self.validate_graph(db)
        return dict(ok=True)

    @staticmethod
    def _method_path(sc):
        return all(semantics.active_relation(sc,k) for k in ('suggests','requires','learnedFrom','uses'))

    def visible(self,db,pending=False):
        if self.role=='visitor':return
        sc=self.schema(db)
        # Methods depend on both their explicit conditions and their recorded source path.
        if not self._method_path(sc):return
        # Fail closed when the method has lost its explicit, active condition.
        conditional={r['a'] for r in db.execute("""SELECT e.a FROM edges e JOIN nodes n ON n.id=e.b
            WHERE e.kind='requires' AND n.kind='Condition' GROUP BY e.a HAVING count(*)=1""")}
        for row in self.rows(db):
            if row['id'] not in conditional:continue
            if row['status']=='本机已核' and not semantics.active_relation(sc,'reviews'):continue
            if row['status']!='本机已核' and not (pending and self.role=='member' and row['status']=='待复核'):continue
            rule=json.loads(row['body'])
            if self.role=='newcomer':
                key=rule['code']
                if not row['shared'] or key not in TEMPLATES or rule!=dict(TEMPLATES[key],code=key):continue
                try:self.orig.read('P1')
                except ValueError:continue
                if not self._shared_intact(row['evidence']):continue
            else:
                try:self.verify(json.loads(row['evidence']))
                except ValueError:continue
            rule.pop('changeReason',None)
            item=dict(rule,id=row['id'],rev=row['rev'],status=row['status'])
            if self.role=='member':
                body=json.loads(row['evidence'])
                item['topic']='圆柱绕流' if row['event']=='R-01' else body.get('topic','')
                item['trace']=dict(event=row['event'],issue=body['issue'],after=body['after'],reason=body['reason'],refs=body['refs'])
            elif rule['code'] in TEMPLATES:item['topic']='圆柱绕流'
            yield item

    def find(self,q='',topic='',mode='hybrid'):
        if topic:topic=field(topic,60)
        if not isinstance(q,str) or len(q)>180:raise ValueError('请核对查询。')
        with self.db() as db:
            keys=set(terms(q))
            sc=self.schema(db)
            for group in ('concepts','relations'):
                for it in sc[group].values():
                    if it['active'] and norm(q) in [norm(x) for x in phrases(it)]:
                        keys.update(terms(' '.join(phrases(it))))
            hits=[];eligible=[]
            for r in self.visible(db):
                if topic and topic!=r.get('topic'):continue
                eligible.append(r)
                if retrieval.exact(q):
                    if norm(q)==norm(r.get('trace',{}).get('event','')):hits.append((1,r))
                    continue
                text=' '.join(r[k] for k in TEMPLATES['speed'])+' '+r.get('topic','')
                if 'trace' in r:text+=' '+r['trace']['issue']+' '+r['trace']['event']
                common=set(terms(text)) & keys
                score=len(common)
                if not (common-{'如何','怎样','是否','什么','时候','可以','能否','区分','检查','需要','先查'}):score=0
                if not q or score or clean(q) in clean(text):hits.append((score,r))
            return retrieval.combine(q,eligible,[r for _,r in sorted(hits,key=lambda x:-x[0])],'method',mode)

    def check(self,batch,profile='known',timing='known',speed='',periods='',asked=None):
        if batch not in self.orig.catalog()['batches']:raise Missing(ERR)
        if profile not in ('known','uniform','unknown','conflict') or timing not in ('known','independent','unknown','conflict'):
            raise ValueError('条件不在核对范围。')
        if asked is None:asked=[]
        if not isinstance(asked,list) or any(k not in ('profile','timing') for k in asked):
            raise ValueError('请核对已询问的条件。')
        for x in (speed,periods):
            if x!='' and (isinstance(x,bool) or not math.isfinite(float(x)) or float(x)<=0):
                raise ValueError('请填写有效的正数。')
        ref=self.orig.current('P1')['lines']
        card=self.orig.current(batch)['lines']
        target=None
        if profile=='known':
            try:
                if 'speed' in self.orig.paused_fields(batch):
                    profile='unknown'
                else:
                    target=float(reference_speed(batch,ref,card))
            except ValueError:profile='unknown'
        actual=None
        if timing=='known':
            try:actual=dict(periods=self.orig.metric(batch,'periods')[0])
            except ValueError:timing='unknown'
        result=[]
        seen=set(asked)
        with self.db() as db:
            for rule in self.visible(db,True):
                code=rule['code']
                if code in TEMPLATES:
                    checks=[code]
                elif rule['status']=='本机已核':
                    checks={'profile':['speed'],'timing':['cycle'],'both':['speed','cycle']}.get(rule.get('gate'),[])
                    if not checks:continue
                else:continue
                decisions=[(*evaluate(c,profile,timing),'profile' if c=='speed' else 'timing') for c in checks]
                state,reason,key=min(decisions,key=lambda t:('pause','skip','ask','apply').index(t[0]))
                if rule['status']=='待复核':
                    if state=='apply' and code=='speed' and speed!='' and not math.isclose(float(speed),target):
                        result.append(dict(state='pending',note='待复核提示　所填速度是中心峰值还是截面平均值？请查本批工况与 P1。'))
                    continue
                if state=='ask':
                    if key in seen:
                        state,reason='wait',('入口剖面' if key=='profile' else '输出时间')+'仍未确认，暂缓这项建议。'
                    elif any(x['state']=='ask' for x in result):continue
                    else:seen.add(key)
                if state=='apply':
                    reason=rule['action']
                    if code=='manual':
                        state='review'
                        reason='请人工核实其余条件　'+rule['condition']+' 核实后可参考　'+reason+' 停止条件　'+rule['stop']
                    if code=='speed' and speed!='':
                        reason+=' 输入已符合本批定义。' if math.isclose(float(speed),target) else ' 所填速度与本批截面平均速度不符，请核对分母。'
                    if code=='cycle' and periods!='' and actual:
                        reason+=' 完整周期数一致。' if float(periods)==actual['periods'] else ' 所填周期数与本批峰间隔数不符。'
                item=dict(state=state,note=reason,title=rule['title'],id=rule['id'],rev=rule['rev'])
                if state=='ask':item['gap']=key
                result.append(item)
        return dict(items=result)

    def feedback(self,id,rev,outcome):
        if outcome not in ('避免误用','没有帮助','条件不符'):raise ValueError('请选择反馈。')
        with self.db(True) as db:
            if not any(r['id']==id and r['rev']==rev for r in self.visible(db)):raise Missing(ERR)
            db.execute('INSERT INTO feedback VALUES(?,?,?,?,?)',(id,rev,self.role,outcome,now()))
        return dict(ok=True)
