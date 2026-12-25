from pathlib import Path
import json, tempfile, unittest
from team_memory.team import Team, Originals, Missing, TEMPLATES
from tests.test_evidence import make_project
from team_memory.ontology import REMINDERS

class TestTeam(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=make_project(temp.name)
        self.file=Path(temp.name)/'memory.db'
        self.t=Team(self.file,Originals(self.base))

    def permit(self,id,expected=1):
        self.t.decide(id,expected,'通过',True)
        self.t.decide(id,expected+1,'共享')

    def publish(self,group='concepts',action='add',**args):
        version=self.t.describe()['v']
        result=self.t.change(version,group,action,**args)
        self.t.change(version,group,action,**args,reason='测试',publish=result['signature'])
        return result

    def test_case_replay(self):
        for _ in range(3):self.t.record(example=True)
        for _ in range(2):self.t.record(example=True,retold=True)
        cases=self.t.desk()['cases']
        self.assertEqual(len(cases),1)
        self.assertEqual(len(cases[0]['receipts']),2)
        self.assertEqual(len(cases[0]['methods']),2)
        self.assertEqual(len([i for i in self.t.describe()['nodes'] if i['kind']=='Activity']),1)
        self.assertFalse(self.t.find()['hits'])
        self.assertFalse(self.t.check('B')['items'])
        self.assertEqual(self.t.check('B',speed=1.5)['items'][0]['state'],'pending')
        self.assertNotIn('CL_合成',self.file.read_bytes().decode('utf-8','ignore'))

    def test_scope_and_feedback(self):
        self.t.record(example=True)
        speed,cycle=self.t.desk()['cases'][0]['methods']
        peer=Team(self.file,Originals(self.base,'newcomer'))
        self.assertFalse(peer.check('B',speed=1.5,periods=7)['items'])
        self.t.decide(speed['id'],1,'通过',True)
        self.assertFalse(peer.find()['hits'])
        self.assertEqual(len(self.t.find('速度')['hits']),1)
        with self.assertRaises(ValueError):self.t.decide(speed['id'],1,'共享')
        self.t.decide(speed['id'],2,'共享')
        self.assertEqual(len(peer.find()['hits']),1)
        self.permit(cycle['id'])
        d=peer.check('B',speed='1.5',periods='7')
        self.assertEqual(len(d['items']),2)
        self.assertIn('不符',d['items'][0]['note'])
        self.assertIn('不符',d['items'][1]['note'])
        for leak in ('A-01','R-01','A 批','草稿','0.3000','0.2000'):
            self.assertNotIn(leak,str([d,peer.find()]))
        peer.feedback(speed['id'],3,'避免误用')
        self.assertEqual(self.t.desk()['cases'][0]['methods'][0]['feedback'][0]['total'],1)
        self.t.decide(speed['id'],3,'停用')
        self.assertEqual(peer.find()['hits'][0]['code'],'cycle')
        self.assertEqual(len(peer.find()['hits']),1)
        with self.assertRaises(Missing):peer.feedback(speed['id'],3,'避免误用')
        for route in ('vocab','desk','decide','graph','change','prepare','record','attach'):
            with self.assertRaises(Missing):peer.route(route,{})
        with self.assertRaises(Missing):peer.check('A')
        with self.assertRaises(Missing):Team(self.file,Originals(self.base,'visitor')).route('find',{})

    def test_conditions(self):
        self.t.record(example=True)
        for m in self.t.desk()['cases'][0]['methods']:self.permit(m['id'])
        def states(p,t):return [s['state'] for s in self.t.check('B',p,t)['items']]
        self.assertEqual(states('known','known'),['apply','apply'])
        self.assertEqual(states('uniform','known'),['skip','apply'])
        self.assertEqual(states('known','unknown'),['apply','ask'])
        self.assertEqual(states('unknown','unknown'),['ask'])
        self.assertEqual(states('conflict','independent'),['pause','skip'])
        self.assertEqual(states('known','conflict'),['apply','pause'])
        path=self.base/self.t.extra.record('R-01')['path']
        path.write_text('已变化',encoding='utf-8')
        self.assertFalse(self.t.find()['hits'])
        self.assertFalse(self.t.desk()['cases'][0]['valid'])

    def test_manual(self):
        args=dict(event='T-101',source='T1',issue='能否归因于壁面？',before='已证实',after='假设待验证',reason='缺对照',
            method=dict(title='先核对边界',tags='壁面 研究',action='检查对照',reason='排除混杂',condition='比较通道',stop='无对照暂停'))
        self.t.record(**args)
        self.t.record(**args)
        with self.assertRaises(ValueError):self.t.record(**dict(args,event='T-102'))
        with self.assertRaises(ValueError):self.t.record(**dict(args,after='另一个判断'))
        m=self.t.desk()['cases'][0]['methods'][0]
        with self.assertRaises(ValueError):self.t.decide(m['id'],1,'通过')
        self.t.decide(m['id'],1,'通过',True)
        self.assertEqual(len(self.t.find('壁面')['hits']),1)
        self.assertEqual(self.t.find('归因')['hits'][0]['trace']['event'],'T-101')
        second=dict(args['method'],title='核对数值误差',action='用三组网格做对照')
        self.assertFalse(self.t.extend('T-101',second)['duplicate'])
        self.assertTrue(self.t.extend('T-101',second)['duplicate'])
        self.assertEqual(len(self.t.desk()['cases'][0]['methods']),2)
        self.assertEqual(len(self.t.find('归因')['hits']),1)
        self.t.decide(self.t.desk()['cases'][0]['methods'][1]['id'],1,'通过',True)
        self.assertEqual(len(self.t.find('归因')['hits']),2)
        with self.assertRaises(ValueError):self.t.decide(m['id'],2,'共享')
        self.assertFalse(Team(self.file,Originals(self.base,'newcomer')).find()['hits'])

    def test_duplicates_and_related(self):
        self.publish(label='雷诺数')
        key=self.t.candidates('concepts','Re')['hits'][0]['key']
        with self.assertRaisesRegex(ValueError,'已有'):self.publish(label='Ｒｅ')
        self.publish(action='alias',key=key,label='Re')
        with self.assertRaisesRegex(ValueError,'已收录'):self.publish(action='alias',key=key,label='Re')
        self.publish(label='入口峰值速度',parent='Condition')
        self.assertFalse(self.t.candidates('concepts','入口平均速度')['hits'][0]['same'])
        self.publish(label='入口平均速度',parent='Condition')
        self.assertEqual(len(self.t.describe()['clusters']['concepts']['条件']),3)
        with self.assertRaises(ValueError):self.publish(group='relations',label='基于',left='Argument',right='Material')

    def test_reminder_not_quota(self):
        for i in range(REMINDERS['concepts']-10+1):res=self.publish(label='方向'+str(i))
        self.assertTrue(res['remind'])
        self.assertGreater(len(self.t.describe()['concepts']),REMINDERS['concepts'])
        for i in range(REMINDERS['relations']-12+1):
            res=self.publish(group='relations',label='比较方向'+str(i),left='Method',right='Material')
        self.assertTrue(res['remind'])
        self.assertGreater(len(self.t.describe()['relations']),REMINDERS['relations'])
        for i in range(13):res=self.publish(action='alias',key='Question',label='问题叫法'+str(i))
        self.assertTrue(res['remind'])
        self.assertEqual(len(self.t.describe()['concepts']['Question']['aliases']),13)

    def test_types_history_impact_and_inverse(self):
        self.publish(label='工况卡',parent='Material')
        key=self.t.candidates('concepts','工况卡')['hits'][0]['key']
        self.t.attach(2,'Activity','复核 A','A')
        self.t.attach(2,key,'A 工况','A')
        b,a=[x['id'] for x in self.t.describe()['nodes']]
        with self.assertRaisesRegex(ValueError,'左端'):self.t.attach(2,'uses',a=b,b=a)
        with self.assertRaisesRegex(ValueError,'右端'):self.t.attach(2,'uses',a=a,b=a)
        self.assertIn('上级分类',self.t.attach(2,'uses',a=a,b=b)['checks'][1])
        self.assertFalse(self.t.describe()['edges'])
        self.t.attach(2,'uses',a=a,b=b,confirmed=True)
        with self.assertRaises(ValueError):self.t.attach(2,'uses',a=a,b=b)
        result=self.publish(action='edit',key=key,label='仿真工况卡')
        self.assertEqual((result['nodes'],result['edges']),(1,1))
        self.assertEqual(self.t.describe()['nodes'][0]['term'],'工况卡')
        self.assertEqual(self.t.describe(2)['concepts'][key]['label'],'工况卡')
        self.publish(action='disable',key='Material')
        with self.assertRaises(ValueError):self.t.attach(4,key,'B 工况','B')
        self.publish(action='enable',key='Material')
        self.t.attach(5,key,'B 工况','B')
        self.publish(group='relations',label='查阅工况',left='Activity',right=key)
        rel=self.t.candidates('relations','查阅工况')['hits'][0]['key']
        self.t.attach(6,rel,a=a,b=b,confirmed=True)
        self.assertEqual(len(self.t.describe()['edges']),2)
        self.assertIn('owl:ObjectProperty',json.dumps(self.t.export()))

    def test_review_and_concurrency(self):
        review=self.t.change(1,'concepts','disable',key='Material')
        self.t.attach(1,'Material','公开说明','P1')
        with self.assertRaisesRegex(ValueError,'影响范围'):self.t.change(1,'concepts','disable',key='Material',publish=review['signature'],reason='测试')
        with self.assertRaisesRegex(ValueError,'影响范围'):self.t.change(1,'concepts','add',label='试验',publish=True,reason='测试')
        self.publish(label='研究对象')
        with self.assertRaisesRegex(ValueError,'新版本'):self.t.change(1,'concepts','add',label='别称')

    def test_unclassified_model_proposal(self):
        args=dict(group='concepts',choice='unknown',label='入口速度',source='P1',
                  reason='没有明确是峰值还是平均速度。')
        original=self.t.describe()
        self.assertFalse(self.t.propose(**args)['duplicate'])
        self.assertTrue(self.t.propose(**args)['duplicate'])
        self.assertEqual(len(self.t.proposals()['items']),1)
        self.assertEqual(original,self.t.describe())
        for bad in (dict(choice='new',target='Condition'),dict(target='Method'),dict(choice='alias'),dict(choice='publish'),dict(choice='reuse',target='absent')):
            with self.assertRaises(ValueError):self.t.propose(**dict(args,**bad))
        with self.assertRaises(TypeError):self.t.propose(**dict(args,publish=True))
        with self.assertRaises(Missing):self.t.propose(**dict(args,source='nonexistent'))
        self.assertEqual(original,self.t.describe())
        with self.assertRaises(Missing):Team(self.file,Originals(self.base,'newcomer')).route('propose',args)

    def test_review_new_concept_or_alias(self):
        self.t.propose(group='concepts',choice='new',label='边界条件',source='A',reason='单独核对边界设定。')
        proposal=self.t.proposals()['items'][0]
        self.assertFalse(proposal['target'])
        self.assertEqual(self.t.describe()['v'],1)
        self.publish(label='边界条件',parent='Condition',proposal=proposal['id'])
        self.assertEqual(self.t.describe()['v'],2)
        self.assertFalse(self.t.proposals()['items'])
        self.t.propose(group='concepts',choice='alias',label='原始资料',source='P1',target='Material',reason='同一对象不同叫法')
        item=self.t.proposals()['items'][0]
        self.assertNotIn('aliases',self.t.describe()['concepts']['Material'])
        self.publish(action='alias',key='Material',label='原始资料',proposal=item['id'])
        self.assertEqual(len(self.t.describe()['concepts']),11)
        self.assertIn('原始资料',self.t.describe()['concepts']['Material']['aliases'])

    def test_relation_proposal_and_same_type_limit(self):
        self.t.propose(group='relations',choice='unknown',label='比较',source='T1',reason='两端所指对象没有说清楚')
        p=self.t.proposals()['items'][0]
        self.assertFalse(p['target'])
        self.assertNotIn('比较',[x['label'] for x in self.t.describe()['relations'].values()])
        self.t.resolve(p['id'],1)
        self.assertFalse(self.t.proposals()['items'])
        self.t.attach(1,'Activity','A 的复核','A')
        self.t.attach(1,'Material','B 工况卡','B')
        b,a=[n['id'] for n in self.t.describe()['nodes']]
        for confirm in [False,True]:
            with self.assertRaisesRegex(ValueError,'批次'):
                self.t.attach(1,'uses',a=a,b=b,confirmed=confirm)
        self.assertFalse(self.t.describe()['edges'])
        self.publish(label='跨批比较',parent='Activity',policy='compare')
        key=self.t.candidates('concepts','跨批比较')['hits'][0]['key']
        self.t.attach(2,key,'比较两个批次','A')
        comparison=self.t.describe()['nodes'][0]['id']
        self.t.attach(2,'uses',a=comparison,b=b,confirmed=True)
        self.assertEqual(len(self.t.describe()['edges']),1)
