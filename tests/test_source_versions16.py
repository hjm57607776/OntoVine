import unittest
from formation.source_versions16 import current_view, propose_supersessions

class VersionsTest(unittest.TestCase):
    def test_revision_and_inference(self):
        units = [dict(id='u1', bank='a', text='颜色红。尺寸大。'), dict(id='u2', bank='a', text='颜色蓝。')]
        rows = [dict(id='1', bank='a', seq=1, status='accepted', triple=['物','颜色','红'], claim='颜色红。', refs=[{'位置':'u1','摘句':'颜色红。'}]), dict(id='2', bank='a', seq=2, status='accepted', triple=['物','颜色','蓝'], claim='颜色蓝。', refs=[{'位置':'u2','摘句':'颜色蓝。'}])]
        v = current_view(units, rows, {'1':['2','更新']})
        self.assertEqual([r['id'] for r in v['rows']], ['2'])
        self.assertNotIn('颜色红', v['units'][0]['text'])
        self.assertIn('尺寸大', v['units'][0]['text'])
        self.assertEqual(current_view(units, rows, {}, history=True)['units'], units)
        self.assertEqual(len(propose_supersessions(rows)), 1)
        rows[0]['claim'] = '所有物品都是红色'
        self.assertEqual(current_view(units, rows, {'1':['-','概括错误']})['units'], units)
        self.assertTrue(current_view(units, rows, {'1':['missing','更新']})['invalid'])

if __name__ == '__main__': unittest.main()
