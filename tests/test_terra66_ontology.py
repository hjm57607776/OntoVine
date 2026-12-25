"""真实临时库回归。既有行为和修复后的企业边界都必须通过。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmarks.terra66_ontology_lab import CURRENT, EXTENDED, Lab, copy_sources, run_lab


class OntologyRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run_lab()
        cls.cases = {r['name']: r for r in cls.report['cases']}

    def test_report_contract(self):
        self.assertEqual(len(self.cases), len(self.report['cases']), '案例名称需唯一')
        self.assertEqual(self.report['total'], len(self.cases))
        self.assertEqual(self.report['passed'], sum(r['ok'] for r in self.cases.values()))
        self.assertEqual(self.report['failed'], sum(not r['ok'] for r in self.cases.values()))
        self.assertEqual(set(self.report['checks']), {CURRENT, EXTENDED})
        self.assertTrue(self.report['limitations'])
        for row in self.cases.values():
            self.assertIs(type(row['ok']), bool)
            self.assertIn(row['scope'], (CURRENT, EXTENDED))
            for key in ('name', 'expected', 'observed'):
                self.assertTrue(row[key].strip())

    def check_scope(self, scope, required):
        cases = {name: row for name, row in self.cases.items() if row['scope'] == scope}
        self.assertFalse(required - cases.keys(), required - cases.keys())
        self.assertEqual(self.report['checks'][scope]['total'], len(cases))
        for name, row in cases.items():
            with self.subTest(name=name):
                self.assertTrue(row['ok'], f"预期{row['expected']}。实测{row['observed']}")

    def test_inference_validation_and_revisions(self):
        self.check_scope(CURRENT, {
            '三级继承', '祖先要求批次', '子类专有属性', 'SHACL · 父类出处缺失',
            'SHACL · 先验证再推理', '传递不倒推', '对称不传递', 'JSON-LD 回读',
            '交集与存在限制', '逆关系与三跳属性链', '案例方法缺条件',
            '自定义关系串批', '对比子类与逆关系', '旧版本写入', '修订自动撤销旧授权',
            '登记别名去重', '术语词表同义词', '原件失效后完整成员撤用', '原件恢复后共享可用',
        })

    def test_both_directions_and_shared_source_invalidation(self):
        self.check_scope(EXTENDED, {
            '反向自定义关系串批', '反向关系同批与对比放行', '原件失效后新成员撤用',
            '原件失效后禁止当前版本推理', '原件失效后禁止历史版本推理',
            '原件失效后禁止当前版本导出', '原件失效后禁止历史版本导出',
        })

    def test_inactive_parent_blocks_child_until_reenabled(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            copy_sources(root)
            lab = Lab(root, 'inactive_parent', [])
            top = lab.change(label='质控文档', parent='Material')
            child = lab.change(label='巡检报告', parent=top)
            lab.node(child, '初版记录', 'A')
            old_version = lab.version
            lab.change(action='disable', key=top)
            with self.assertRaisesRegex(ValueError, '上级概念不可用'):
                lab.node(child, '新增记录', 'B')
            self.assertEqual(len(lab.team.describe()['nodes']), 1)
            self.assertTrue(lab.team.describe(old_version)['concepts'][top]['active'])
            lab.change(action='enable', key=top)
            lab.node(child, '新增记录', 'B')
            self.assertEqual(len(lab.team.describe()['nodes']), 2)


if __name__ == '__main__':
    unittest.main()
