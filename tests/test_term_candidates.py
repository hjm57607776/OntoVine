"""Isolated vocabularies and explicit source views. No shared evaluation data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from copy import deepcopy

from team_memory.ontology import alias_candidates, rank
from team_memory.team import Team, Missing, Originals
from tests.test_evidence import make_project
from tests.test_memory_taxonomy import concept, alias
from team_memory.memory_taxonomy import Taxonomy, scoped_matches

def items(*names):
    return {k:dict(label=k,active=True,parent='') for k in names}

class Terms(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp=Path(t.name)
        self.v=Team(self.tmp/'vocab.sqlite',Originals(make_project(t.name)))

    def change(self,action='add',**kw):
        req=dict(expected=self.v.describe()['v'],action=action,group='concepts',reason='已核原件',**kw)
        draft=self.v.change(**req)
        self.v.change(**req,publish=draft['signature'])
        return draft

    def test_two_domains_keep_both_and_no_global_alias(self):
        self.change(label='物料清单')
        self.change(label='字节序标记')
        before=self.v.describe()
        rows=self.v.candidates('concepts','ＢＯＭ')['hits']
        self.assertEqual({r['label'] for r in rows},{'物料清单','字节序标记'})
        self.assertTrue(all(r['weak'] and r['ambiguous'] and not r['same'] and r['source'] for r in rows))
        with self.assertRaisesRegex(ValueError,'不同含义'):
            self.change('alias',key=rows[0]['key'],label='BOM')
        with self.assertRaisesRegex(ValueError,'限定词'):
            self.change(label='BOM')
        self.assertEqual(before,self.v.describe())
        self.change(label='BOM 生成器')
        self.assertEqual(self.v.describe()['v'],before['v']+1)

    def test_source_spans_same_code_two_expansions(self):
        sc=dict(concepts=items('转子设计参数','初始装配调整','第三项','第四项'))
        refs=[dict(source='A v1 · L1',text='转子设计参数（Rotor Design Parameters），简称为 XYZ。'),
              dict(source='A v1 · L2',text='XYZ 是初始装配调整（Initial Assembly Adjustment）的缩写。'),
              dict(source='A v1 · L3',text='第三项与 XYZ 一起出现。'),
              dict(source='A v1 · L4',text='第四项（XYZ）',visible=False)]
        hits=alias_candidates(sc,'concepts','XYZ',evidence=refs)
        self.assertEqual([r['source'] for r in hits],['A v1 · L1','A v1 · L2'])
        self.assertTrue(all(r['ambiguous'] and not r['same'] for r in hits))
        self.assertFalse(alias_candidates(sc,'concepts','XYZ'))
        self.assertEqual(alias_candidates(sc,'concepts','XYZ',evidence=[dict(refs[0],active=False)]),[])

    def test_names_arent_synonyms_until_confirmed(self):
        self.change(label='有限体积法')
        row=self.v.candidates('concepts','F.V.M.')['hits'][0]
        self.assertTrue(row['weak'])
        key=row['key']
        request=dict(expected=2,group='concepts',action='alias',key=key,label='FVM',reason='已核含义')
        self.v.change(**request)
        self.assertFalse(self.v.candidates('concepts','FVM')['hits'][0]['same'])
        self.change('alias',key=key,label='FVM')
        self.assertTrue(self.v.candidates('concepts','FVM')['hits'][0]['same'])
        self.assertNotIn('aliases',self.v.describe(2)['concepts'][key])

    def test_generic_initials_and_reversed_direction(self):
        for a,b in [('任意术语','QXR'),('ABC','Alpha beta cell'),('Cloud Quality Check','CQC'),
                    ('DNS','域名系统'),('DNS','直接数值模拟'),('FEM','有限元法'),('PDE','偏微分方程'),
                    ('API','应用程序编程接口'),('SOP','标准操作规程'),('2FA','双因素认证')]:
            with self.subTest(term=a):
                rows=rank(items(b),a)
                if a=='任意术语':self.assertFalse(rows)
                else:self.assertTrue(rows[0]['weak'] and not rows[0]['same'])

    def test_disabled_parent_cannot_be_aliased(self):
        self.change(label='有限体积法',parent='Method')
        self.change('disable',key='Method')
        row=self.v.candidates('concepts','FVM')['hits'][0]
        self.assertFalse(row['usable'])
        with self.assertRaisesRegex(ValueError,'停用'):
            self.change('alias',key=row['key'],label='FVM')

    def test_outsider_cannot_open_candidates(self):
        for role in ('visitor','newcomer'):
            root=make_project(str(self.tmp/role))
            t=Team(self.tmp/'vocab.sqlite',Originals(root,role))
            with self.assertRaises(Missing):t.candidates('concepts','CFD')
            with self.assertRaises(Missing):t.route('similar',dict(group='concepts',label='CFD'))
            with self.assertRaises(Missing):t.change(1,'concepts','add',label='CFD')

class TaxonomyAliases(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.tx=Taxonomy(Path(t.name)/'main.db')
        self.rows=[]
    def taxonomy_sources(self,docs):
        return deepcopy(self.rows) if docs else []
    def state(self):
        return self.tx.state(self,True)
    def add(self,x,accept=True):
        self.rows.append(x)
        row=self.state()['pending'][-1]
        if accept:
            self.assertTrue(row['can_accept'],row['blockers'])
            self.tx.decide(self,True,row['id'],'accept',checked=True)
        return row
    def test_mixed_scope_approval_and_retire(self):
        self.add(concept('物料清单'));self.add(concept('字节序标记'))
        pending=self.add(concept('BOM'),False)
        self.assertFalse(pending['can_accept'])
        self.assertTrue(self.add(concept('BOM 文件格式'),False)['can_accept'])
        self.assertEqual(len(pending['matches']),2)
        self.assertTrue(any('多种含义' in x for x in pending['warnings']))
        self.assertFalse(self.add(alias('BOM','物料清单'),False)['can_accept'])
        row=self.add(alias('BOM','物料清单','仅本厂制造'))
        self.add(alias('BOM','字节序标记','文件编码'))
        a,b=self.state()['classes']
        self.assertFalse(a['别名'] or b['别名'])
        self.assertEqual(a['限定别名'][0]['范围'],'仅本厂制造')
        self.assertEqual(b['限定别名'][0]['范围'],'文件编码')
        self.assertFalse(self.tx.context(self,False)['classes'])
        self.tx.decide(self,True,row['id'],'retire')
        self.assertNotIn('限定别名',self.state()['classes'][0])
    def test_approved_source_marks_without_persisting_text(self):
        self.add(concept('转子设计参数'));self.add(concept('初始装配调整'))
        p=concept('XYZ');refs=p['依据明细'][0]['原话依据']
        refs[0].update(摘句='转子设计参数（Rotor Design Parameters）简称为 XYZ。')
        refs.append(dict(refs[0],位置='表 2',摘句='XYZ 是初始装配调整（Initial Assembly Adjustment）的缩写。'))
        row=self.add(p,False)
        self.assertEqual(len(row['matches']),2)
        self.assertTrue(all(x['ambiguous'] for x in row['matches']))
        self.assertNotIn('Rotor',str(row['matches']))
        with self.assertRaises(ValueError):self.tx.decide(self,True,row['id'],'accept')
        self.assertEqual(len(self.tx.context(self,True)['classes']),2)
        self.assertFalse(self.tx.state(self,False)['pending'])

    def test_two_scopes_one_class_only_current_approved(self):
        self.add(concept('分析量'))
        first=self.add(alias('XYZ','分析量','限压力脉动指标'))
        other=alias('XYZ','分析量','限速度波动指标')
        other['依据明细'][0]['原话依据'][0].update(材料编号='另一份原件',版本=3,位置='表 5')
        second=self.add(other,False)
        self.assertEqual(len(scoped_matches(self.state(),'xyz')),1)
        self.tx.decide(self,True,second['id'],'accept',checked=True)
        view=self.state()
        rows=scoped_matches(view,'ＸＹＺ')
        self.assertEqual([x['scope'] for x in rows],['限压力脉动指标','限速度波动指标'])
        self.assertTrue(all(x['ambiguous'] and x['label']=='分析量' for x in rows))
        self.assertEqual(rows[1]['source'],'另一份原件 v3 · 表 5')
        self.assertNotIn('已核对原话',str(rows))
        self.assertFalse(view['classes'][0]['别名'])
        self.assertFalse(scoped_matches(self.tx.state(self,False),'XYZ'))
        self.tx.decide(self,True,first['id'],'retire')
        survivor,=scoped_matches(self.state(),'XYZ')
        self.assertFalse(survivor['ambiguous'])
        self.assertEqual(survivor['scope'],'限速度波动指标')

    def test_no_global_or_paused_or_unreadable_lookup(self):
        base=self.add(concept('分析量'))
        self.add(alias('整体参数','分析量'))
        self.add(alias('XYZ','分析量','仅在本文'))
        view=self.state()
        self.assertFalse(scoped_matches(view,'整体参数'))
        self.assertFalse(scoped_matches(view,'  '))
        self.assertFalse(scoped_matches(view,'XY'))
        view['active'][-1]['evidence'][0]['原话依据'][0]['可读']=False
        self.assertFalse(scoped_matches(view,'XYZ'))
        self.tx.decide(self,True,base['id'],'retire')
        self.assertTrue(self.state()['paused'])
        self.assertFalse(scoped_matches(self.state(),'XYZ'))
