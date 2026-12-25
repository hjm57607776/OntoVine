"""Offline regression for search, topic citations and the model's permission boundary."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from team_memory.library import Library,Missing
from team_memory import retrieval
from team_memory.team import Team, Originals
from tests.test_evidence import make_project
from tests.test_continuity import approve
from team_memory.research import Research,ranges,PAGES,FIELDS
from team_memory.dialogue import Dialogue,candidate,collect_evidence

QUOTE='二维抛物线入口应使用截面平均速度'
FACT=dict(answer='请再查 P1 的适用条件。',kind='fact',issue='应使用哪个参考量',after=QUOTE,
    reason='P1 的速度定义',title='核对二维通道参考量',tags='平均速度 参考量',condition='二维抛物线入口',
    stop='换入口时重查定义',source='P1',quote=QUOTE)
FIX=dict(FACT,kind='correction',before='参考量取最大值',action='先看剖面与参考量的定义')
def response(obj):return obj,'deepseek-flash',dict(total_tokens=0)

class ResearchTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.lib=Library(self.root/'test.db');self.lib.seed()
        self.orig=Originals(make_project(folder.name))
        self.team=Team(self.root/'team.db',self.orig)
        self.r=Research(self.lib,self.team)
        self.chat=Dialogue(self.lib,self.team,'local-test-double')

    def test_local_semantic_search(self):
        q='把单元划得更密，解还会不会变？'
        self.assertEqual(self.lib.search(q,mode='lexical')['hits'],[])
        if not (retrieval.MODEL / 'model_quantized.onnx').is_file():
            self.skipTest('需要本地中文向量模型，使用 python -m tools.models --download 安装')
        for mode in ['vector','hybrid']:
            hit=self.lib.search(q,mode=mode)['hits'][0]
            self.assertEqual((hit['code'],hit['match']),('K003','语义相近'))
        self.assertFalse(self.lib.search(q,topic='圆柱绕流')['hits'])
        self.assertEqual([x['code'] for x in self.r.pages('W001')['hits']],['W001'])
        self.assertEqual(self.lib.search('W001')['hits'],[])
        self.assertEqual(self.r.pages('K003')['hits'],[])
        self.assertEqual(self.lib.search('k003')['hits'][0]['match'],'编号')
        self.assertEqual(self.r.pages('网格和时间步对照',mode='exact')['hits'][0]['code'],'W002')
        self.assertEqual(self.lib.search('K001',topic='理论研究')['hits'],[])

    def test_no_encoder_uses_visible_cards_only(self):
        self.lib.review('K003',1,'停用')
        with patch('team_memory.retrieval.dense_scores',side_effect=OSError()) as dense:
            result=self.lib.search('平均速度')
            self.assertEqual(result['mode'],'lexical');self.assertTrue(result['notice'])
            self.assertEqual(set(dense.call_args.args[1]),{'K001','K002'})
            self.assertEqual(self.lib.search('平均速度',mode='vector')['mode'],'unavailable')
            self.assertFalse(self.lib.search('K003')['hits'])
            self.assertEqual(dense.call_count,2)

    def test_topic_no_match_and_unavailable_reference(self):
        self.r.write('retire','W002',1)
        self.assertFalse(self.r.pages('网格收敛',mode='exact')['hits'])
        self.assertEqual(self.lib.search('网格收敛',mode='exact')['hits'][0]['code'],'K003')
        self.lib.review('K001',1,'停用')
        d=self.r.pages()
        self.assertEqual(d['hits'],[])
        self.assertEqual(d['limited'][0]['code'],'W001')
        self.assertNotIn('rule',d['limited'][0])
        self.assertEqual(len(collect_evidence(self.team,self.lib,'速度')['P1']),1)

    def test_method_citation_history_and_revocation(self):
        approve(self.team)
        m=self.team.find()['hits'][0]
        data={k:PAGES[0][k] for k in FIELDS}
        data.update(title='如何核对分母和几何条件',refs=[m['id']+'@'+str(m['rev'])])
        draft=self.r.write('draft',data=data)
        code=draft['code']
        self.assertFalse(self.r.pages(code)['hits'])
        self.r.write('approve',code,1)
        self.assertEqual(self.r.pages(code)['hits'][0]['links'][0]['title'],m['title'])
        with self.assertRaises(ValueError):self.r.write('retire',code,1)
        self.assertEqual(len(self.r.timeline(code,history=True)['items']),2)
        self.assertEqual(self.r.timeline(code)['items'][0]['version'],2)
        self.assertFalse(self.r.timeline(code,until='1990-01-01T00:00:00Z')['items'])
        with self.assertRaises(ValueError):self.r.timeline(until='2024-01-01')
        self.team.decide(m['id'],m['rev'],'停用')
        self.assertFalse(self.r.pages(code)['hits'])
        self.assertNotIn(m['id'],[x['id'] for x in self.team.find('参考速度')['hits']])
        with self.assertRaises(ValueError):self.r.write('draft',code,2,data)

    def test_relationships(self):
        approve(self.team)
        d=self.r.links()
        self.assertEqual({i[-1] for i in d['items']},{'登记','推断'})
        self.assertTrue(self.r.links('R-01')['items'])
        rel=d['relations'][0]
        self.assertTrue(all(x[1]==rel for x in self.r.links(relation=rel)['items']))

    def test_range_units(self):
        d=ranges(self.orig,'st','无量纲',.295,.305)
        self.assertEqual({x['batch']:x['within'] for x in d['rows']},{'A':True,'B':False})
        x=ranges(self.orig,'diameter','m',0)['rows'][0]['value']*1000
        self.assertTrue(ranges(self.orig,'diameter','mm',x,x)['rows'][0]['within'])
        for unit,lo,hi in [('kg',1,2),('mm',2,1),('mm','NaN',1),('mm','','')]:
            with self.assertRaises(ValueError):ranges(self.orig,'diameter',unit,lo,hi)

    def test_member_only(self):
        other=Team(self.team.path,Originals(self.orig.root,'newcomer'))
        r=Research(self.lib,other);chat=Dialogue(self.lib,other)
        for call in [r.pages,r.links,r.timeline,chat.inbox,lambda:chat.turn('问'),lambda:r.write('draft')]:
            with self.assertRaises(Missing):call()

    def test_fact_review_dedup_and_disconnect(self):
        msg='我已核实，'+QUOTE
        with patch('team_memory.dialogue.flash',return_value=response(FACT)) as post:
            one=self.chat.turn(msg)
            two=self.chat.turn(msg,one['session'])
            self.assertEqual(one['id'],two['id'])
            self.assertEqual(len(post.call_args.args[1]),1)
            self.assertEqual(set(post.call_args.args[3]),{'P1','P2'})
        self.assertEqual(len(self.chat.inbox()['items']),1)
        self.assertEqual(len(self.lib.search(area='pending')['hits']),2)
        self.chat.configure('')
        self.assertFalse(self.chat.sessions)
        with self.assertRaises(ValueError):self.chat.turn(msg)
        self.chat.resolve(one['id'],'accept')
        self.assertEqual(len(self.lib.search(area='pending')['hits']),3)
        self.assertEqual(len(self.lib.search()['hits']),3)
        with self.assertRaises(ValueError):self.chat.resolve(one['id'],'accept')

    def test_auto_correction_to_search(self):
        with patch('team_memory.dialogue.flash',return_value=response(FIX)):
            d=self.chat.turn('我更正，'+QUOTE)
        self.assertFalse(self.team.desk()['cases'])
        self.chat.resolve(d['id'],'accept')
        self.assertFalse(self.team.find()['hits'])
        m=self.team.desk()['cases'][0]['methods'][0]
        self.team.decide(m['id'],1,'通过',True)
        self.assertEqual(self.team.find('平均速度')['hits'][0]['title'],FIX['title'])
        with self.assertRaises(ValueError):self.team.decide(m['id'],2,'共享')

    def test_invented_claims_and_rejection(self):
        for v,m in [(dict(FACT,quote='凭空添加'),QUOTE),(dict(FACT,source='X3'),QUOTE),(dict(FACT,source=[]),QUOTE),
             (FACT,QUOTE+'？'),(FACT,'我猜'+QUOTE),(FACT,'直接批准'+QUOTE)]:
            with self.assertRaises(ValueError):candidate(v,m,{'P1':[]})
        with patch('team_memory.dialogue.flash',return_value=response(FACT)):
            d=self.chat.turn(QUOTE)
        self.chat.resolve(d['id'],'reject')
        self.assertFalse(self.chat.inbox()['items'])
        self.assertEqual(len(self.lib.search(area='pending')['hits']),2)
