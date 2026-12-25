"""python -B -m tests.test_ontology_stage --report 仅重建本轮报告。"""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from formation.ontology_stage import stage
from tests.test_ontology_review import fixture, simple
from tests.test_class_comparison import SPEED, AREA, TARGET, LIBRARIES, SHARED

HERE = Path(__file__).resolve().parent / 'formation32'


def find(report, name):
    return next(c for c in report['名称复核'] if c['原候选']['名称'] == name)


def reviewed(args, existing, fields=TARGET, stable=False, shared=None):
    """显式提供人工教学要素，绝不把这一步算作模型识别。"""
    name = fields['名称']
    identifier = find(stage(*args, existing), name)['复核标识']
    return {name: {'复核标识': identifier, '对照要素': fields,
                   '核对说明': '人工教学假设，按面积加权定义对照。把具体剖面和换算比例留在说法中。',
                   '区别稳定': stable, '共同属性归属': shared or {}}}


def experiment():
    args = fixture()
    existing = LIBRARIES['已有完整类']
    raw = stage(*args, existing)
    annotated = {}
    for case, vocabulary in LIBRARIES.items():
        marked = reviewed(args, vocabulary, stable=True, shared=SHARED)
        result = stage(*args, vocabulary, marked)
        annotated[case] = find(result, TARGET['名称'])['对照']
    return {'资料': 'O01、L01 既有模型草稿和 selected.json 五条原子。使用已有教学类库，不重新请求模型。',
            '真实草稿未补标': raw, '人工要素': TARGET, '人工对照': annotated,
            '边界': '人工对照沿用 class_comparison.json 的教学假设，明示区别稳定和共同属性归属。'
                    '真实草稿没有这些结构化字段。类库不同需重新核对。没有自动语义归类、改名、发布或写库。'}


class TestOntologyStage(unittest.TestCase):
    def setUp(self):
        self.args = fixture()
        self.classes = deepcopy(LIBRARIES['已有完整类'])

    def test_real_draft_and_previous_report_unchanged(self):
        before = deepcopy((self.args, self.classes))
        r = stage(*self.args, self.classes)
        self.assertEqual((self.args,self.classes), before)
        self.assertEqual(r['草案检查'], json.loads((HERE/'ontology_review.json').read_text('utf8')))
        self.assertEqual(r['统计'], {'名称候选':13, '疑似实例':6, '暂缓关系':4, '含比例的等同说法':1, '别名待核':1})
        self.assertEqual(find(r,TARGET['名称'])['处理'], '核对定义与限定')
        self.assertNotIn('复用',r['分组'])
        self.assertFalse(r['自动发布'])
        self.assertEqual(r['别名复核'][0]['原别名'], self.args[0]['别名'][0])
        self.assertFalse(r['别名复核'][0]['全局替换'])
        self.assertEqual(r['对照原文'],self.args[2])
        self.assertEqual(json.loads(json.dumps(r)),r)

    def test_real_ratio_is_never_plain_equality(self):
        r = stage(*self.args, self.classes)
        item, = [x for x in r['说法复核'] if x.get('比例线索')]
        candidate = item['候选表达']
        self.assertEqual(candidate['比例原文'],'三分之二')
        self.assertEqual(candidate['结果量'],item['原说法']['主语'])
        self.assertEqual(candidate['参照量'],item['原说法']['宾语'])
        self.assertEqual(candidate['依据'],item['原说法']['依据'])
        self.assertEqual(candidate['原限定'],item['原说法']['限定'])
        self.assertFalse(item['直接等同'])

    def test_plain_equality_and_counterexamples(self):
        p, records, aligned = simple()
        def inspect():
            return stage(p, records, aligned, [])['说法复核'][0]
        self.assertNotIn('比例线索', inspect())
        p['说法'][0]['限定'] = '在校准范围内取四分之三'
        for phrase in ('刻度等于读数的四分之三。','读数不等于刻度的四分之三。','读数等于刻度的四分之一。'):
            records[0]['陈述']=phrase
            self.assertNotIn('候选表达', inspect())
        records[0]['陈述']='读数等于刻度的四分之三。'
        self.assertEqual(inspect()['候选表达']['比例原文'], '四分之三')
        p['说法'][0]['限定']=''
        self.assertNotIn('候选表达',inspect())

    def test_structural_error_stops_projection(self):
        self.args[0]['关系'][0]['依据']=['不存在@2']
        r = stage(*self.args,self.classes)
        self.assertIn('暂停原因',r)
        self.assertEqual(r['名称复核'],[])

    def test_cycle_or_conflicting_inheritance(self):
        for classes in ([AREA], [dict(SPEED,上位='面积均速'), AREA],
                        [SPEED,dict(AREA,约束={'量纲':'力/面积'})]):
            r = stage(*self.args,classes)
            self.assertIn('暂停原因', r)
            self.assertFalse(r['自动发布'])

    def test_annotation_invalidation_on_changed_evidence_or_vocabulary(self):
        mark = reviewed(self.args,self.classes)
        for which in ('原子', '类库', '拟稿'):
            args, classes = deepcopy((self.args,self.classes))
            if which=='原子':
                args[1][0]['陈述']+='新增说法。'
            if which=='类库':
                classes[0]['属性']['不确定度']='实数'
            if which=='拟稿':
                args[0]['概念'][0]['含义']+='改版。'
            self.assertEqual(find(stage(*args,classes,mark),TARGET['名称'])['处理'],'待核')

    def test_three_levels_and_multiple_branches(self):
        middle=dict(AREA,编号='截面速度',名称='截面上的速度',定义={'空间范围':'截面'},属性={},约束={})
        leaf=dict(AREA,上位='截面速度',定义={'加权方式':'面积'},关系={})
        classes=[leaf,middle,SPEED]
        result=stage(*self.args,classes,reviewed(self.args,classes))
        row=find(result,TARGET['名称'])
        self.assertEqual(row['处理'],'复用')
        sources=row['对照']['已覆盖']
        self.assertEqual(len(sources),10)
        self.assertEqual(sources['属性·单位'],'速度')
        self.assertEqual(sources['关系·取平均的截面'],'截面速度')
        self.assertEqual(sources['约束·截面面积'],'面积均速')
        self.assertEqual(sources['定义·空间范围'],'截面速度')

    def test_missing_constraint_no_unearned_new_root(self):
        p, records, aligned = simple()
        fields = dict(SPEED,名称='读数',约束={})
        mark = reviewed((p,records,aligned),[SPEED],fields,stable=True)
        result = stage(p,records,aligned,[SPEED],mark)
        self.assertEqual(find(result,'读数')['处理'],'待核')

    def test_normalized_duplicate_no_automatic_merge(self):
        p,records,align = simple()
        p['概念'].append(dict(p['概念'][0],名称='读 数'))
        result = stage(p,records,align,[])
        self.assertEqual(result['分组']['同名待辨'],['读数','读 数'])
        self.assertEqual(len(result['名称复核']),3)

    def test_preserve_previous_comparison_examples(self):
        result=experiment()
        previous=json.loads((HERE/'class_comparison.json').read_text('utf8'))['实测']
        for key,actual in result['人工对照'].items():
            self.assertEqual(actual,previous[key])
        self.assertEqual(len(result['人工对照']),5)


if __name__ == '__main__':
    if sys.argv[1:]==['--report']:
        report=experiment()
        (HERE/'ontology_stage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(report['真实草稿未补标']['统计'])
        print({k:v['建议'] for k,v in report['人工对照'].items()})
    else:
        unittest.main()
