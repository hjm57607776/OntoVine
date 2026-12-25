import unittest
from formation.atom_check import _scope_checks


class SingleRule(unittest.TestCase):
    def check(self, before, included, after='这个判据只适用于室内样品。'):
        msgs = {'X': {'原话':before}, 'Y': {'原话': after}}
        refs = [{'消息号':'Y', '摘句':after}]
        if included:
            refs.insert(0, {'消息号':'X', '摘句':included})
        problems,_ = _scope_checks('该判据只适用于室内样品。',refs,msgs,['X','Y'])
        return problems

    def test_one_cited_predicate(self):
        text = '取样记录为18、20。'
        bound = '检验要求噪声小于 24 分贝。'
        self.assertFalse(self.check('两台设备已校验。'+bound,bound))
        self.assertFalse(self.check(text+bound,bound))
        self.assertTrue(self.check(text+'前者'+bound,'前者'+bound))
        self.assertTrue(self.check('两台设备已校验。'+bound,None))
        self.assertTrue(self.check('两台设备已校验。'+bound,'小于 24 分贝。'))

    def test_two_rules_or_wrong_referent(self):
        for source in ['两台设备要求分别小于 2 和 4。','两台设备要求小于 2，或小于 4。','两套规则，要求小于 2。','两台设备上限小于 2。另一下限大于 0。']:
            self.assertTrue(self.check(source,source))
        source = '两台设备要求小于 24 分贝。'
        self.assertTrue(self.check(source,source,'这个设备已通过。'))
