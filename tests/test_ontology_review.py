"""Offline tests for advisory ontology review; regeneration is explicit.

From the prototype root:
    python -B -m unittest tests.test_ontology_review
    python -B -m tests.test_ontology_review --report
"""
import copy
import json
import sys
import unittest
from pathlib import Path

from formation.ontology_review import review

FIXTURES = Path(__file__).resolve().parent / 'formation32'


def fixture():
    def load(file):
        return json.loads((FIXTURES / file).read_text(encoding='utf-8-sig'))
    return (json.loads(load('O01.json')['output']), load('selected.json'),
            json.loads(load('L01.json')['output']))


def simple():
    atom = {'编号': '实验@4', '陈述': '读数与刻度相等。', '核过的材料': {'附件@3/L7': '读数与刻度相等。'}}
    refs = [atom['编号']]
    proposal = {
        '概念': [{'名称': name, '含义': definition, '依据': refs, '上位': ''}
               for name, definition in [('读数', '从仪器读出的数值'), ('刻度', '标记的数值')]],
        '关系': [{'名称': '等于', '起点': '读数', '终点': '刻度', '依据': refs}],
        '说法': [{'主语': '读数', '关系': '等于', '宾语': '刻度', '限定': '', '依据': refs}],
        '别名': [],
    }
    return proposal, [atom], {'对照': []}


class TestOntologyReview(unittest.TestCase):
    def test_archived_proposals_read_only_and_json_safe(self):
        args = fixture()
        before = copy.deepcopy(args)
        report = review(*args)
        self.assertEqual(args, before)
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertEqual(report, review(*args))
        self.assertEqual(report['stats']['by_level']['结构错误'], 0)
        self.assertEqual(report['stats']['suggested_concepts'], 5)
        self.assertEqual(report['stats']['proposal_records'], 3)
        self.assertEqual(report['stats']['aligned_records'], 2)
        cues = [p['item'] for p in report['problems'] if p['rule'] == '实例与类别']
        for name in ('研究员甲', '研究员乙', 'P1', 'DFG 2D-2', 'B批', '新版规程K2'):
            self.assertTrue(any(name in item for item in cues), name)
        rules = report['stats']['by_rule']
        for name in ('相等与比例', '局部别名', '同源提示', '定义与限定', '概念扩充', '依据范围'):
            self.assertIn(name, rules)
        for issue in report['problems']:
            for field in ('item', 'reason', 'action'):
                self.assertIsInstance(issue[field], str)
                self.assertTrue(issue[field].strip())

    def test_plain_equality_and_negated_equality(self):
        p, records, a = simple()
        self.assertFalse(review(p, records, a)['problems'])
        for relation in ('不等于', '按比例换算', '约为'):
            p['关系'][0]['名称'] = p['说法'][0]['关系'] = relation
            p['说法'][0]['限定'] = '测量区间缩为四分之三'
            self.assertNotIn('相等与比例', review(p, records, a)['stats']['by_rule'])

    def test_ratio_in_qualifier_or_cited_statement(self):
        for ratio in ('四分之三', '３ ／ ４', '0.75 倍', '75%'):
            with self.subTest(ratio=ratio):
                p, records, a = simple()
                p['说法'][0]['限定'] = '右侧的' + ratio
                self.assertIn('相等与比例', review(p, records, a)['stats']['by_rule'])
                p['说法'][0]['限定'] = ''
                records[0]['陈述'] = '读数等于刻度的' + ratio
                self.assertIn('相等与比例', review(p, records, a)['stats']['by_rule'])

    def test_class_not_individual(self):
        p, records, a = simple()
        for name in ('复核人', '研究员', '批次', '报告', '原始材料', '工程师', '文献版本'):
            p['概念'].append({'名称': name, '含义': '通用类型', '依据': ['实验@4']})
        self.assertFalse(review(p, records, a)['problems'])
        for name in ('复核人丙', '工程师7', '第十批', '批次Z9', '规程F9', '附件'):
            p['概念'].append({'名称': name, '含义': '记录中的名称', '依据': ['实验@4']})
        self.assertEqual(review(p, records, a)['stats']['by_rule']['实例与类别'], 6)

    def test_invalid_evidence_and_mismatched_endpoints(self):
        p, records, a = simple()
        p['概念'][0]['依据'] = ['实验@5']
        p['关系'][0]['终点'] = '未登记对象'
        p['说法'][0]['主语'] = '刻度'
        p['说法'][0]['依据'] = []
        p['别名'] = [{'原词': '数值', '对应': '无此概念', '依据': ['实验@4']}]
        a['对照'] = [{'编号': '实验@0'}]
        errors = [r for r in review(p, records, a)['problems'] if r['level'] == '结构错误']
        self.assertEqual(len(errors), 6)
        self.assertIn('实验@5', str(errors))
        self.assertIn('未登记对象', str(errors))
        self.assertIn('主语', str(errors))

    def test_undeclared_predicate_and_parent_cycle(self):
        p, records, a = simple()
        p['说法'][0]['关系'] = '采用'
        p['概念'][0]['上位'] = '刻度'
        p['概念'][1]['上位'] = '读数'
        self.assertEqual(review(p, records, a)['stats']['by_level']['结构错误'], 3)

    def test_subtypes_are_allowed_and_literals_need_review(self):
        p, records, a = simple()
        p['概念'].append({'名称': '手动读数', '含义': '手工读取的数值', '上位': '读数', '依据': ['实验@4']})
        p['说法'][0]['主语'] = '手动读数'
        self.assertFalse(review(p, records, a)['problems'])
        p['说法'][0]['宾语'] = '12'
        report = review(p, records, a)
        self.assertEqual(report['stats']['by_rule'], {'端点待核': 1})

    def test_alias_scope_and_concept_list_only(self):
        p, records, a = simple()
        p['别名'] = [{'原词': '指示值', '对应': '读数', '范围': '仪器校验', '依据': ['实验@4']}]
        a['对照'] = [{'编号': '实验@4', '建议': '新增“配重”“校准件”概念。新增“无需复测”的说法。'}]
        result = review(p, records, a)
        self.assertEqual(set(result['suggested_concepts']), {'配重', '校准件'})
        self.assertEqual(result['stats']['by_rule']['局部别名'], 1)
        p['别名'][0]['范围'] = ''
        self.assertIn('别名范围', review(p, records, a)['stats']['by_rule'])

    def test_material_location_is_not_independent_observation(self):
        p, records, a = simple()
        records.append(dict(records[0], 编号='引用@1'))
        p['说法'][0]['依据'] = ['实验@4', '引用@1']
        self.assertIn('同源提示', review(p, records, a)['stats']['by_rule'])
        records[1]['核过的材料'] = {'附件@5/L7': '新版本'}
        self.assertNotIn('同源提示', review(p, records, a)['stats']['by_rule'])

    def test_bad_input_is_reported_not_repaired(self):
        malformed = {'概念': [{'名称': '仪表', '依据': [None]}, None], '关系': {}, '说法': [[]]}
        self.assertGreater(review(malformed, [], {})['stats']['by_level']['结构错误'], 0)
        self.assertGreater(review(None, None, None)['stats']['by_level']['结构错误'], 0)


if __name__ == '__main__':
    if sys.argv[1:] == ['--report']:
        report = review(*fixture())
        (FIXTURES / 'ontology_review.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report['stats'], ensure_ascii=False))
    else:
        unittest.main()
