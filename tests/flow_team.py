from pathlib import Path
import csv, json, tempfile, math
from team_memory.evidence import Originals, Missing, PROJECT
from team_memory.team import Team, TEMPLATES
from tests.flow_materials import KEY, MANIFEST, TERMS
from tests.human_review import Review

def fixture(role='member'):
    orig=Originals(PROJECT,role)
    orig.registered.update(json.loads(MANIFEST.read_text('utf-8-sig')))
    return orig

def read_rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.reader(f))[1:]

def inspect_batches():
    orig=fixture('newcomer')
    rows=[]
    for key,title,expect,reason,*truth in read_rows(KEY):
        try:
            d=orig.calculate(key)
            got=[d[x] for x in ('speed','re','frequency','st','periods')]
            ok=expect=='可计算' and all(math.isclose(v,float(x),rel_tol=1e-8) for v,x in zip(got,truth))
            actual=f"U = {d['speed']:g} m/s　Re = {d['re']:g}　{d['periods']} 个周期　f = {d['frequency']:g} Hz　St = {d['st']:.4f}"
        except ValueError as err:
            actual=str(err)
            ok=expect=='暂停' and reason in actual
        rows.append(dict(code=key,title=title,expect=expect,reason=reason,actual=actual,passed=ok,truth=truth))
    return rows

def simulate():
    with tempfile.TemporaryDirectory() as tmp:
        db=Path(tmp)/'team.db'
        analyst=Team(db,fixture())
        reviewer=Team(db,fixture())
        peer=Team(db,fixture('newcomer'))
        draft=analyst.prepare()
        analyst.record(example=True)
        analyst.record(example=True,retold=True)
        reviewer.record(example=True)
        cases=reviewer.desk()['cases']
        assert len(cases)==1 and len(cases[0]['receipts'])==2
        retell=dict(event='组会纪要-12',source='A',issue='圆柱绕流应使用哪个入口速度',before='用最大值',
                    after='采用截面均速',reason='同一复核的口头转述',method=dict(TEMPLATES['speed']))
        related=analyst.record(**retell)
        assert [i['event'] for i in related['needsReview']]==['R-01']
        analyst.record(**retell,disposition='retell/R-01',confirmation=related['confirmation'])
        cases=reviewer.desk()['cases']
        assert len(cases)==1 and len(cases[0]['receipts'])==3
        speed,cycle=cases[0]['methods']
        assert not peer.find()['hits']
        for rule in (speed,cycle):
            reviewer.decide(rule['id'],1,'通过',True)
            reviewer.decide(rule['id'],2,'共享')
        try:peer.orig.read('A')
        except Missing:pass
        else:raise AssertionError('受限材料泄露')
        trial=peer.check('B',speed=1.5,periods=7)['items']
        assert len(trial)==2 and all('不符' in a['note'] for a in trial)
        assert all(s not in str([trial,peer.find()]) for s in ('A-01','R-01','0.3000','0.2000','草稿'))
        result=peer.orig.calculate('B')
        peer.feedback(speed['id'],3,'避免误用')
        checked=peer.check('B',speed=result['speed'],periods=result['periods'])['items']
        assert all('不符' not in a['note'] for a in checked)
        extra=peer.check('C',speed=1,periods=6)['items']
        assert len(extra)==2 and all('不符' in a['note'] for a in extra)
        pause=peer.check('X01',speed=3,periods=5)['items']
        assert [x['state'] for x in pause]==['apply','ask'] and '不符' in pause[0]['note']
        for code,_,decision,_,u,_,_,_,periods in read_rows(KEY):
            items=peer.check(code,speed=u,periods=periods)['items']
            if decision=='可计算':
                assert len(items)==2 and all(x['state']=='apply' and '不符' not in x['note'] for x in items),code
            else:
                assert any(x['state']=='ask' for x in items),code
                assert not any(x['id']==cycle['id'] and x['state']=='apply' for x in items),code
        revised=dict(TEMPLATES['speed'],title='先查入口剖面和定义',condition='只在相同二维入口模型下按定义核对截面平均值。',gate='profile')
        reviewer.revise(speed['id'],3,revised,'明确二维通道的适用边界。')
        assert [r['code'] for r in peer.find()['hits']]==['cycle']
        reviewer.decide(speed['id'],4,'通过',True)
        assert [r['state'] for r in analyst.check('C')['items']]==['review','apply']
        assert len(peer.find()['hits'])==1
        assert reviewer.desk()['cases'][0]['methods'][0]['feedback'][0]['rev']==3
        # Reuse both arms of the existing human-review harness. No simulated person's score is recorded.
        lab=Review(tmp)
        arms=[]
        for mode in ['control','assisted']:
            session=lab.start(mode)
            locked=lab.lock(session['token'],'1.5','7')
            ref=lab.finish(session['token'])['reference']
            arms.append(dict(mode=mode,notes=locked['notes'],ref=ref))
        assert not arms[0]['notes'] and arms[1]['notes']==[x['note'] for x in trial]
        assert arms[0]['ref']==arms[1]['ref']
        terms=[[a,b,label,lab.compare(a,b)['hit']] for a,b,label in read_rows(TERMS)]
        return dict(before=draft['before'],after=draft['after'],arms=arms,terms=terms,
                    duplicate=len(cases),receipts=len(cases[0]['receipts']),
                    extra=[a['note'] for a in extra],pause=[a['note'] for a in pause],
                    history=[dict(rev=r['rev'],status=r['status'],shared=r['shared'],title=r['title'])
                             for r in reviewer.history(speed['id'])['versions']])
if __name__=='__main__':
    results=inspect_batches()
    for r in results:
        if not r['passed']:print(r)
    print(sum(r['passed'] for r in results),'/',len(results))
    run=simulate()
    print(run['arms'],run['terms'])
    assert all(r['passed'] for r in results)
