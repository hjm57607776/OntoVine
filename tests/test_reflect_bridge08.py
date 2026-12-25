from unittest import TestCase
from unittest.mock import patch
from tests.test_reason07 import row
from reflect_bridge import TeamRecall


class Provider08(TestCase):
    def setUp(self):
        self.info=row('asset-830','仅支持查阅。')
        self.info['limits']=[row('rev','仅用于甲版。')]
        self.info['explanations']=[row('why','乙版入口另设。')]
        self.visible=[self.info]
        self.provider=TeamRecall(lambda:self.visible)

    def test_bundle_and_revocation(self):
        with patch('reflect_bridge.retrieve',return_value={'hits':[self.info]}) as f:
            a=self.provider.search('规则')[0]
            f.assert_called_with('规则',self.visible,mode='hybrid',limit=8)
        for field in ['context','text']:
            for text in ('仅支持查阅','仅用于甲版','乙版入口另设'):
                self.assertIn(text,a[field])
        self.assertNotIn('asset-830',str(a))
        self.assertEqual(self.provider.resolve([a['id']]),self.visible)
        self.visible=[dict(self.info,version=2)]
        with self.assertRaises(PermissionError):self.provider.resolve([a['id']])
        self.visible=[]
        with self.assertRaises(PermissionError):self.provider.resolve([a['id']])

    def test_deny(self):
        with self.assertRaises(ValueError):self.provider.search(' ')
        with self.assertRaises(KeyError):self.provider.resolve(['outside'])
        with patch('reflect_bridge.retrieve',return_value={'hits':[dict(self.info,id='outside')]}):
            with self.assertRaises(KeyError):self.provider.search('资料')
        with patch('reflect_bridge.retrieve',return_value={'hits':[dict(self.info,version=3)]}):
            with self.assertRaises(ValueError):self.provider.search('资料')
