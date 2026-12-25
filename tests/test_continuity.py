"""Replay continuity, two different accounts of a review and genuinely separate checks."""
import base64, json, tempfile, unittest, subprocess,sys
from pathlib import Path
from team_memory.team import Team, Originals,TEMPLATES, Missing
from tests.test_evidence import make_project
from team_memory.semantics import compile_graph, M

def report(t,event='周会摘录-7',summary='未另行求解。复述的是同一通道入口分母的更正。',**overrides):
    fields=dict(event=event,issue='无量纲频率的分母该取中心线速度吗？',before='用入口最大流速，St 为 0.20。',
                after='用截面均速，St 为 0.30。',reason=summary,method=dict(TEMPLATES['speed']),topic='圆柱绕流')
    fields.update(overrides)
    raw=('虚构会议记录　'+event+'\n'+'\n'.join(fields[k] for k in ['issue','before','after','reason'])).encode()
    fields['source']=t.orig.store('讨论记录.txt',base64.b64encode(raw).decode())['source']['code']
    return fields

def approve(t):
    t.record(example=True)
    for m in t.desk()['cases'][0]['methods']:
        t.decide(m['id'],1,'通过',True)
        t.decide(m['id'],2,'共享')

def next_save(t,r,**changes):
    inputs={k:r[k] for k in ('id','batch','profile','timing','speed','periods','name','sourceKey')}
    return t.work.save(**dict(inputs,expected=r['rev'],evaluate=True,**changes))

class Continuity(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'demo.team.sqlite3'
        self.files=make_project(tmp.name)
        self.t=Team(self.path,Originals(self.files))
        approve(self.t)

    def peer(self,role='newcomer',profile='default'):
        return Team(self.path,Originals(self.files,role),profile)

    def test_other_process_resume(self):
        t=self.peer()
        first=t.work.save('B','unknown','unknown',speed='1.5',periods='7',evaluate=True,name='核对窗口')
        r=first['task']
        self.assertEqual(r['asked'],['profile'])
        script="""from team_memory.team import Team,Originals
import sys,json
from pathlib import Path
t=Team(Path(sys.argv[1]),Originals(Path(sys.argv[2]),'newcomer'))
r=t.work.resume(sys.argv[3],1)
print(json.dumps(r))"""
        result=subprocess.run([sys.executable,'-B','-c',script,str(self.path),str(self.files),r['id']],
                              cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
        saved=json.loads(result.stdout)
        self.assertEqual(saved,r)
        second=next_save(self.peer(),saved)
        self.assertEqual([x['state'] for x in second['items']],['wait','ask'])
        third=next_save(self.peer(),second['task'])
        self.assertEqual([x['state'] for x in third['items']],['wait','wait'])
        fixed=next_save(self.peer(),third['task'],profile='known',timing='known')
        self.assertEqual(fixed['task']['asked'],[])
        self.assertTrue(all('不符' in x['note'] for x in fixed['items']))
        for token in ['R-01','A-01','CL_合成','分母','升力系数']:
            self.assertNotIn(token.encode(),t.work.file.read_bytes())

    def test_roles_profiles_concurrency_and_end(self):
        t=self.peer()
        a=t.work.save('B','uniform','known')['task']
        b=t.work.save('B','known','independent')['task']
        self.assertEqual(len(t.work.listing()['tasks']),2)
        for other in [self.t,self.peer(profile='另一个本机成员')]:
            self.assertFalse(other.work.listing()['tasks'])
            for op in ('resume','forgetTask'):
                with self.assertRaises(Missing):other.route(op,dict(id=a['id'],expected=1))
        with self.assertRaises(Missing):self.peer('visitor').route('tasks',{})
        with self.assertRaises(Missing):t.work.save('A','known','known')
        self.assertEqual(next_save(t,a)['items'][0]['state'],'skip')
        with self.assertRaisesRegex(ValueError,'进度已变化'):next_save(t,a)
        with self.assertRaises(ValueError):t.work.forget(a['id'],1)
        self.assertEqual(t.work.resume(b['id'],1)['timing'],'independent')
        t.work.forget(a['id'],2)
        with self.assertRaises(Missing):t.work.resume(a['id'],2)
        self.assertEqual(len(t.find()['hits']),2)
        self.assertEqual(len(self.t.desk()['cases']),1)

    def test_source_revision_and_integrity(self):
        t=self.peer()
        a=t.work.save('B','known','known',1,6)['task']
        t.orig.registered['B-CL']['version']=2
        with self.assertRaisesRegex(ValueError,'原件校验'):next_save(t,a)
        changed=t.work.resume(a['id'],1)
        self.assertEqual((changed['profile'],changed['timing'],changed['periods'],changed['reset']),('known','unknown','',['timing']))
        t=self.peer()
        path=self.files/t.orig.record('B-CL')['path']
        path.write_text('文件已变动',encoding='utf8')
        self.assertEqual(t.work.resume(a['id'],1)['reset'],['timing'])
        card=self.files/t.orig.record('B')['path']
        card.write_text('工况已变动',encoding='utf8')
        x=t.work.resume(a['id'],1)
        self.assertEqual((x['reset'],x['speed']),(['profile','timing'],''))
        with self.assertRaises(ValueError):next_save(t,x)
        t.orig.registered['B']['permission']='member'
        self.assertFalse(t.work.listing()['tasks'])
        with self.assertRaises(Missing):t.work.resume(a['id'],1)

    def test_method_withdrawal_and_validation(self):
        t=self.peer()
        a=t.work.save('B','known','known',1.5,7,evaluate=True)['task']
        speed,cycle=self.t.desk()['cases'][0]['methods']
        self.t.decide(speed['id'],3,'取消共享')
        restored=self.peer().work.resume(a['id'],1)
        self.assertNotIn('items',restored)
        self.assertEqual([x['id'] for x in next_save(t,restored)['items']],[cycle['id']])
        for args in [dict(speed='NaN'),dict(periods='2.5'),dict(speed=-1),dict(periods=False)]:
            with self.assertRaises(ValueError):t.work.save('B','known','unknown',**args)
        member=self.t.work.save('A','known','known')['task']
        with self.assertRaises(ValueError):next_save(self.t,member,batch='B')

    def test_different_sources_no_extra_evidence(self):
        t=self.t
        args=report(t)
        preview=t.record(**args)
        item=preview['needsReview'][0]
        self.assertFalse(item['refs'])
        self.assertIn('St 改判前后的两个值一致',item['signals'])
        self.assertTrue(item['mergeable'])
        choice=dict(disposition='retell/R-01',confirmation=preview['confirmation'])
        with self.assertRaises(ValueError):t.record(**args,**choice)
        self.assertTrue(t.record(**args,**choice,note='复核人核实为组会转述')['duplicate'])
        self.assertTrue(t.record(**args)['duplicate'])
        cases=t.desk()['cases']
        self.assertEqual((len(cases),len(cases[0]['methods']),len(cases[0]['receipts'])),(1,2,2))
        self.assertNotIn(args['source'],str(cases[0]['refs']))
        self.assertNotIn(args['event'],str(self.peer().find()))
        sc=t.describe();g,h=compile_graph(sc,t.orig.read)
        report_uri=M[sc['reports'][0]['id']]
        self.assertTrue(list(g.objects(report_uri,M.reportsOn)))
        self.assertFalse(list(g.subjects(M.uses,report_uri)))
        self.assertFalse(list(g.subjects(M.basedOn,report_uri)))
        self.assertIn(['复核 · R-01','另有同源转述',args['event']],t.reason()['facts'])

    def test_review_queue_isolated_and_resolved(self):
        t=self.t
        args=report(t)
        preview=t.record(**args)
        self.assertTrue(t.record(**args,disposition='defer',confirmation=preview['confirmation'])['deferred'])
        with self.assertRaises(Missing):self.peer().route('waiting',{})
        self.assertNotIn(args['event'],str(t.export()))
        self.assertNotIn(args['event'],str(t.desk()))
        t=self.peer('member')
        r=t.waiting()['items'][0]
        req=dict(**r['request'],slot=r['slot'])
        check=t.record(**req)
        with self.assertRaises(ValueError):t.record(**dict(req,before='改变判断'))
        self.assertTrue(t.record(**req,confirmation=check['confirmation'],disposition='retell/R-01',note='组内核实是转述')['duplicate'])
        self.assertFalse(t.waiting()['items'])
        with self.assertRaises(ValueError):t.record(**req)

    def test_conflict_and_separate_review(self):
        t=self.t
        args=report(t,'新复核',context={'batch':'B'})
        hit=t.record(**args)
        self.assertIn('批次不同',hit['needsReview'][0]['conflicts'])
        with self.assertRaises(ValueError):t.record(**args,disposition='retell/R-01',note='强行合并',confirmation=hit['confirmation'])
        self.assertFalse(t.record(**args,disposition='independent',note='对方独立复核了另一批',confirmation=hit['confirmation'])['duplicate'])
        self.assertTrue(t.record(**args)['duplicate'])
        self.assertEqual(len(t.desk()['cases']),2)
        self.assertEqual(len(t.find()['hits']),2)

    def test_same_method_not_same_event_and_metadata(self):
        t=self.t
        data=dict(issue='尾流网格细化需要补测吗',before='已经收敛',after='尚未证实',
                  context=dict(group='流体一组',day='2026-12-15',window='5至7秒'))
        args=report(t,'另案一',**data)
        self.assertFalse(t.record(**args)['duplicate'])
        clue=report(t,'另案二',issue='网格研究讨论',before='认可',after='需进一步判断',context=data['context'])
        hit=t.record(**clue)
        self.assertEqual([c['event'] for c in hit['needsReview']],['另案一'])
        with self.assertRaises(ValueError):t.record(**dict(clue,context=dict(day='not a date')))
        with self.assertRaises(ValueError):t.record(**dict(clue,context=dict(group='另一组')),disposition='independent',note='有更新',confirmation=hit['confirmation'])
        with self.assertRaises(ValueError):t.record(**dict(clue,source='B',context=dict(batch='A')))

    def test_inconclusive_and_stale_evidence(self):
        t=self.t
        args=report(t,'来源不足',issue='归因是否可靠',before='尚可',after='缺材料')
        self.assertTrue(t.record(**args,hold=True)['deferred'])
        r=t.waiting()['items'][0]
        self.assertEqual(t.record(**r['request'],slot=r['slot'])['needsReview'],[])
        path=self.files/t.orig.record(args['source'])['path']
        path.write_text('新版本',encoding='utf-8')
        with self.assertRaises(ValueError):t.record(**r['request'],slot=r['slot'])
        self.assertEqual(len(t.waiting()['items']),1)
