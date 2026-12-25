from unittest import TestCase
from tests.test_memory_reason_scope import cite,item,plan
from team_memory.memory_reason_scope import build_scope,check_scope


class Domain08(TestCase):
    def setUp(self):
        self.c=cite(1,'该变换对任意正实数增益成立。')
        self.a=item(self.c,'说法',主语='变换',关系='适用',宾语='输入',限定='对任意正实数增益成立。',极性='肯定')
    def test_scope(self):
        self.assertEqual(build_scope([self.c],[self.a])['domains'],[dict(parameter='增益',domain='正实数',ref=1)])
        for q,ok in [('增益换成0.02。',True),('增益换成0。',False),('增益换成−4。',False),
                     ('增益换成2，型号换成另一种。',False),('型号换成5。',False)]:
            with self.subTest(q=q):
                r=check_scope(q,[self.c],[self.a],plan())
                self.assertEqual(ok,r['ok'],r)
        self.assertFalse(check_scope('增益换成4。',[self.c],[],plan())['ok'])
    def test_excludes_unverified(self):
        for other in [dict(self.a,status='pending'),dict(self.a,candidate=dict(self.a['candidate'],极性='否定')),
                      dict(self.a,candidate=dict(self.a['candidate'],限定='对任意实数增益成立。'))]:
            self.assertFalse(build_scope([self.c],[other]).get('domains'))
    def test_integer(self):
        c=cite(1,'指数为正整数。')
        a=item(c,'说法',主语='运算',关系='要求',宾语='指数',限定='指数为正整数。',极性='肯定')
        self.assertFalse(check_scope('指数取1.25。',[c],[a],plan())['ok'])
        self.assertTrue(check_scope('指数换成2。',[c],[a],plan())['ok'])
        self.assertTrue(check_scope('指数取1.25。',[c],[a],plan(mode='contrast'))['ok'])
