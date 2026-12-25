from unittest import TestCase
from unittest.mock import patch
from tests.test_reason07 import row
from reflect_bridge.edition09 import Edition09

def sample(key):
    x=row(key,"手册未给出直径。")
    x['metadata']=dict(family="仪器",doc=key,revision="A",issued="2026-02-10",supersedes=[],status="published")
    return x

class Test09(TestCase):
    def setUp(self):
        self.items=[sample('Old'),sample('New')]
        self.items[1]['metadata'].update(supersedes=['Old'],issued='2026-03-10')
        self.p=Edition09(lambda:self.items)
    def lookup(self):
        with patch.object(self.p,'select',return_value=self.items[:1]):
            return self.p.search('直径')[0]
    def test_qualifier_change(self):
        f=self.lookup()
        self.assertIn("明示缺项",f['context'])
        self.assertIn("历史版本",f['context'])
        self.assertEqual(self.p.resolve([f['id']]),self.items[:1])
        self.items.pop()
        with self.assertRaises(PermissionError):self.p.resolve([f['id']])
    def test_stale_uncited(self):
        self.lookup()
        self.items[0]['claim']='已经变更'
        with self.assertRaises(PermissionError):self.p.resolve([])
    def test_visibility(self):
        self.items.pop()
        f=self.lookup()
        self.assertNotIn("New",f['context'])
        with self.assertRaises(KeyError):self.p.resolve(['forged'])
