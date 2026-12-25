import unittest
from team_memory.memory_reason_scope import build_scope,check_scope

def ref(text,n=1,kind='claim',quote=None):
    return dict(n=n,id='z',version=1,材料编号='原件',位置='行',版本=1,摘句=quote or text,claim=text,kind=kind)

class LocalNames(unittest.TestCase):
    def test_not_a_term(self):
        c=ref("因为 p 变化，第一步就会到达 y=2，设备牌号 A4。")
        self.assertFalse(build_scope([c],[])['aliases'])
    def test_local_declaration(self):
        c=ref("固定步长需满足 0<α<1。",quote="取固定步长 α，要求 0<α<1。")
        self.assertEqual(build_scope([c],[])['aliases'],[dict(term='固定步长',symbol='α',ref=1,scope='本条')])
        self.assertFalse(build_scope([dict(c,摘句='条件是 0<α<1。')],[])['aliases'])
    def test_embedded_exclusion(self):
        cs=[ref('达到5时通过。'),ref('仅适用于普通车间，不适用于无尘车间。',2,'limit')]
        p=dict(mode='apply',refs=[1,2],steps=[],conditions=[dict(ref=2,state='excluded',quote='无尘车间')])
        self.assertFalse(check_scope("无尘车间",cs,[],p)['ok'])
