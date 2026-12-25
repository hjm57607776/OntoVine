"""Offline checks for the subclass thought experiment. --report writes only the trial fixture."""
import json
import sys
import unittest
from pathlib import Path

from formation.subclass_trial import (
    BASE, ADAPT, DUAL, ANGLE, YES, NO, HOLD, run_trial, filter_fields, direct_rules, inheritance,
)


class SubclassTrial(unittest.TestCase):
    def setUp(self):
        self.report = run_trial()
        self.cases = {r['算例']:r for r in self.report['算例']}

    def test_same_manual_expectations(self):
        self.assertEqual(len(self.cases), 10)
        for name, row in self.cases.items():
            with self.subTest(name=name):
                self.assertEqual(row['字段筛选'], row['预期范围'])
                self.assertEqual(row['直接规则'], row['预期检查'])
                self.assertEqual(row['继承检查'], row['预期检查'])
                self.assertTrue(row['符合预期'])

    def test_pseudo_time_is_not_physical_time(self):
        pseudo = self.cases['稳态加速']
        self.assertEqual(pseudo['子类成员'][BASE], NO)
        self.assertEqual(pseudo['子类成员'][ADAPT], NO)
        self.assertEqual(pseudo['反例_只看有无步长'], YES)
        self.assertEqual(set(pseudo['直接规则'].values()), {NO})

    def test_changing_angle_changes_only_selection(self):
        record = self.cases['固定步长']['输入']
        changed = dict(record, **{'攻角（度）': 8})
        self.assertNotEqual(filter_fields(record)[ANGLE], filter_fields(changed)[ANGLE])
        self.assertEqual(direct_rules(record), direct_rules(changed))
        self.assertEqual(inheritance(record), inheritance(changed))

    def test_step_unknown_keeps_parent(self):
        row = self.cases['物理步长配置缺失']
        self.assertEqual(row['子类成员'], {BASE:YES, ADAPT:HOLD, DUAL:NO})
        self.assertEqual(list(row['继承检查'].values()).count(YES), 2)
        self.assertEqual(row['反例_只看有无步长'], NO)

    def test_legacy_and_conflict_do_not_force_membership(self):
        for name in ('旧表只留下步长', '旧表未注明时间轴', '目标与推进记录冲突'):
            self.assertEqual(set(self.cases[name]['继承检查'].values()), {HOLD})
        self.assertEqual(set(filter_fields({}).values()), {HOLD})

    def test_overlapping_subclasses_share_checks_once(self):
        row = self.cases['双时间推进']
        self.assertEqual(row['子类成员'], {BASE:YES, ADAPT:YES, DUAL:YES})
        self.assertEqual(len(row['继承检查']), 4)
        self.assertEqual(set(row['继承检查'].values()), {YES})

    def test_deliberately_bad_shortcut(self):
        score = self.report['统计']['反例_只看有无步长']
        self.assertEqual((score['错纳'],score['漏纳']), (1,1))
        self.assertEqual((score['未知误纳'],score['未知误排']), (2,1))


if __name__ == '__main__':
    if sys.argv[1:] == ['--report']:
        report = run_trial()
        path = Path(__file__).resolve().parent / 'formation32' / 'subclass_trial.json'
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report['统计'], ensure_ascii=False))
    else:
        unittest.main()
