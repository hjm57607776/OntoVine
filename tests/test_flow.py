from pathlib import Path
import json, tempfile, unittest
from team_memory.team import Team, Originals, TEMPLATES, Missing
from tests.flow_team import simulate, inspect_batches, fixture
from team_memory.semantics import M, Literal, XSD, RDF, compile_graph, enforce

def publish(t,label,group='concepts',**attrs):
    v=t.describe()['v']
    p=t.change(v,group,'add',label=label,**attrs)
    t.change(v,group,'add',label=label,**attrs,publish=p['signature'],reason='独立测试')
    return t.candidates(group,label)['hits'][0]['key']

def attach(t,k,label,source):
    t.attach(t.describe()['v'],k,label,source)
    return t.describe()['nodes'][0]['id']

def examples(t):
    t.record(example=True)
    batch=publish(t,'工况材料',parent='Material',policy='batch')
    sim=publish(t,'仿真工况',parent=batch,policy='simulation')
    sub=publish(t,'圆柱工况',parent=sim)
    a=attach(t,sub,'教学卡 A','A')
    b=attach(t,sub,'教学卡 B','B')
    same=publish(t,'成对比较','relations',left=batch,right=batch,policy='symmetric')
    within=publish(t,'步骤包含于','relations',left='Activity',right='Activity',policy='transitive')
    x,y,z=[attach(t,'Activity',label,'A') for label in ['检查分母','复核小组','复核全程']]
    v=t.describe()['v']
    for k,left,right in [('uses',x,a),(same,a,b),(within,x,y),(within,y,z)]:
        t.attach(v,k,a=left,b=right,confirmed=True)
    return locals()

class Flow(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'isolated.sqlite3'
        self.t=Team(self.path,fixture())
        self.peer=Team(self.path,fixture('newcomer'))

    def test_24_independent_flow_inputs(self):
        cases=inspect_batches()
        self.assertEqual((len(cases),sum(r['expect']=='可计算' for r in cases)),(24,4))
        for r in cases:
            with self.subTest(key=r['code']):self.assertTrue(r['passed'],r)
        self.assertNotIn('C',Originals().catalog()['batches'])
        self.assertNotIn('X01',fixture('visitor').catalog()['batches'])

    def test_simulation_and_term_review(self):
        report=simulate()
        self.assertEqual(len(report['terms']),12)
        for a,b,expected,got in report['terms']:
            self.assertEqual(expected=='同义',got=='同名或内置同义',(a,b))
        self.assertEqual([r['rev'] for r in report['history']],[5,4,3,2,1])

    def test_owl_runtime(self):
        t=self.t; ids=examples(t)
        before=t.describe()
        result=t.reason()['facts']
        for row in [['教学卡 A','也属于','材料'],['教学卡 A','也属于','工况材料'],
                    ['教学卡 A','被使用于','检查分母'],['教学卡 B','成对比较','教学卡 A'],
                    ['检查分母','步骤包含于','复核全程'],['按时间列数完整周期','可追溯到材料','A-CL v1'],
                    ['先核对入口速度定义','也属于','带有适用条件的方法']]:
            self.assertIn(row,result)
        self.assertEqual(before,t.describe())
        self.assertFalse(t.find()['hits'])
        self.assertTrue(ids['sub'] in json.dumps(t.export()))
        for name in ('reason','revise','history','graph'):
            with self.assertRaises(Missing):self.peer.route(name,{})

    def test_inherited_constraints_and_rollback(self):
        t=self.t
        batch=publish(t,'工况材料',parent='Material',policy='batch')
        sim=publish(t,'仿真工况',parent=batch,policy='simulation')
        sub=publish(t,'入口工况',parent=sim)
        paper=attach(t,'Material','参考文献','P1')
        with self.assertRaisesRegex(ValueError,'批次'):attach(t,sub,'无批次','P1')
        with self.assertRaisesRegex(ValueError,'运动黏度'):attach(t,sub,'只有时序','A-CL')
        with self.assertRaisesRegex(ValueError,'运动黏度'):attach(t,sub,'运动黏度为零','X12')
        self.assertEqual([x['id'] for x in t.describe()['nodes']],[paper])
        card=attach(t,sub,'C 工况','C')
        g,h=compile_graph(t.describe(),t.orig.read)
        enforce(g,h)
        for p,v in [(M.sourcePointer,None),(M.batch,None),(M.nuSI,None),(M.nuSI,Literal(-1,datatype=XSD.decimal))]:
            trial=g.__class__();trial+=g
            trial.remove((M[card],p,None))
            if v is not None:trial.add((M[card],p,v))
            with self.assertRaises(ValueError):enforce(trial,h)
        g.add((M[card],M.batch,Literal('D',datatype=XSD.string)))
        with self.assertRaises(ValueError):enforce(g,h)

    def test_new_predicate_and_unknown_batch(self):
        t=self.t
        with self.assertRaises(ValueError):publish(t,'误配',parent='Condition',policy='batch')
        with self.assertRaises(ValueError):publish(t,'误配',parent='Material',policy='simulation')
        with self.assertRaises(ValueError):publish(t,'误配','relations',left='Method',right='Condition',policy='transitive')
        k=publish(t,'查阅本批','relations',left='Activity',right='Material')
        a,b,c=[attach(t,'Activity',src,src) for src in ['A','P1','C']]
        m=attach(t,'Material','C 卡','C')
        for x in [a,b]:
            with self.assertRaisesRegex(ValueError,'批次'):t.attach(2,k,a=x,b=m,confirmed=True)
        t.attach(2,k,a=c,b=m,confirmed=True)
        self.assertEqual(len(t.describe()['edges']),1)

    def test_revise_review_and_trace(self):
        t=self.t
        t.record(example=True)
        speed,cycle=t.desk()['cases'][0]['methods']
        method=dict(TEMPLATES['speed'],title='手工入口检查',gate='both',condition='只参考本次工况，检查剖面与时间记录')
        for r in [speed,cycle]:
            t.decide(r['id'],1,'通过',True)
            t.decide(r['id'],2,'共享')
        key=speed['id']
        with self.assertRaises(ValueError):t.revise(key,3,TEMPLATES['speed'],'没变')
        with self.assertRaises(ValueError):t.revise(key,3,TEMPLATES['cycle'],'重复')
        t.revise(key,3,method,'重新限定')
        self.assertEqual([x['code'] for x in self.peer.find()['hits']],['cycle'])
        with self.assertRaises(ValueError):t.revise(key,3,method,'过期')
        with self.assertRaises(Missing):self.peer.feedback(key,3,'没有帮助')
        with self.assertRaises(ValueError):t.decide(key,4,'共享')
        t.decide(key,4,'通过',True)
        self.assertEqual(t.history(key)['versions'][-1]['title'],TEMPLATES['speed']['title'])
        self.assertIn('重新限定',t.history(key)['versions'][0]['changeReason'])
        self.assertIn(method['condition'],[n['label'] for n in t.describe()['nodes']])
        with self.assertRaises(ValueError):t.decide(key,5,'共享')
        self.assertEqual([x['state'] for x in t.check('B')['items']],['review','apply'])
        self.assertEqual(t.check('B','uniform')['items'][0]['state'],'skip')
        self.assertEqual(t.check('B','known','conflict')['items'][0]['state'],'pause')
        self.assertEqual(t.check('B','unknown','conflict')['items'][0]['state'],'pause')

    def test_no_repeat_or_blind_recommendation(self):
        t=self.t
        t.record(example=True)
        t.extend('R-01',dict(TEMPLATES['cycle'],title='检查网格',action='核对离散误差'))
        for r in t.desk()['cases'][0]['methods']:t.decide(r['id'],1,'通过',True)
        self.assertEqual(len(t.find()['hits']),3)
        self.assertEqual(len(t.check('B')['items']),2)
        for asked,expected in [([],['profile']),(['profile'],['timing']),(['profile','timing'],[])]:
            rows=t.check('B','unknown','unknown',asked=asked)['items']
            self.assertEqual([r['gap'] for r in rows if r['state']=='ask'],expected)
            self.assertTrue(all(r['state'] in ('ask','wait') for r in rows))
        with self.assertRaises(ValueError):t.check('B',asked=['other'])
        self.assertEqual(t.check('B','known','known',asked=['profile','timing'])['items'][0]['state'],'apply')

    def test_missing_condition_blocks_reuse(self):
        t=self.t
        t.record(example=True)
        speed,cycle=t.desk()['cases'][0]['methods']
        for rule in [speed,cycle]:
            t.decide(rule['id'],1,'通过',True)
            t.decide(rule['id'],2,'共享')
        with t.db(True) as db:
            db.execute("DELETE FROM edges WHERE a=? AND kind='requires'",(speed['id'],))
        with self.assertRaisesRegex(ValueError,'适用条件'):t.reason()
        self.assertEqual([r['code'] for r in self.peer.find()['hits']],['cycle'])
        self.assertEqual([r['id'] for r in self.peer.check('B')['items']],[cycle['id']])

    def test_reworded_review_or_independent_event(self):
        t=self.t
        t.record(example=True)
        data=dict(event='组会纪要-12',issue='参考量用入口最大值吗',before='取峰值',after='改按通道截面均速',
                  reason='P1 已注明口径',source='A',method=dict(TEMPLATES['speed']),topic='圆柱绕流')
        preview=t.record(**data)
        self.assertEqual([x['event'] for x in preview['needsReview']],['R-01'])
        self.assertEqual(len(t.desk()['cases'][0]['receipts']),1)
        with self.assertRaises(ValueError):
            t.record(**dict(data,reason='替换了说法'),disposition='independent',confirmation=preview['confirmation'])
        self.assertTrue(t.record(**data,disposition='retell/R-01',confirmation=preview['confirmation'])['duplicate'])
        self.assertTrue(t.record(**data)['duplicate'])
        self.assertEqual(len(t.desk()['cases']),1)
        self.assertIn('组会纪要-12',t.desk()['cases'][0]['receipts'][1]['origin'])
        other=dict(data,event='另一次网格核查',issue='网格检查',after='需要单独做网格对照',method=dict(TEMPLATES['speed'],title='网格核查'),topic='数值验证')
        review=t.record(**other)
        t.record(**other,disposition='independent',confirmation=review['confirmation'])
        self.assertEqual(len(t.desk()['cases']),2)
        for c in t.desk()['cases']:
            for method in c['methods']:t.decide(method['id'],1,'通过',True)
        self.assertEqual(len(t.find(topic='圆柱绕流')['hits']),2)
        self.assertEqual([x['title'] for x in t.find(topic='数值验证')['hits']],['网格核查'])
        self.assertFalse(t.find(topic='理论研究')['hits'])
