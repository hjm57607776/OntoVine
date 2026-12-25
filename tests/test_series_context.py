"""A fully cited trend describes a sequence, not a free choice of one of its elements."""
import unittest
from formation.atom_check import _scope_checks

class SeriesReference(unittest.TestCase):
    def reasons(self,first,second,cite=True):
        msgs={'m1':{'原话':first},'m2':{'原话':second}}
        refs=[{'消息号':'m2','摘句':second}]
        if cite:refs.insert(0,{'消息号':'m1','摘句':first})
        return _scope_checks('该观察仅针对给定试验。',refs,msgs,['m1','m2'])[0]
    def test_one_history(self):
        first='初始值为3、步长为0.2。试验依次得到 8、4、2，逐步下降。'
        self.assertFalse(self.reasons(first,'这个趋势只在本次试验出现。'))
        self.assertTrue(self.reasons(first,'这个趋势只在本次试验出现。',False))
        self.assertTrue(self.reasons(first,'这个值不用。'))
    def test_separate_entities(self):
        for first in ['甲、乙试样每轮依次得到 3、4、5。','分别测得 8、4、2，误差每步减少。',
                      '两组实测依次为 8、4、2。','一轮得到 1、2、3，另一轮依次得到 4、5、6。']:
            with self.subTest(first=first):
                self.assertTrue(self.reasons(first,'这个趋势不能外推。'))
