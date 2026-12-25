from unittest import TestCase
from reflect_bridge.edition10 import replace_index,coverage_prompt

def row(i,doc):return dict(id=i,metadata=dict(doc=doc,revision=1))
class SupplementTests(TestCase):
    def test_replacement_scope(self):
        a,b,c=row(1,'A'),row(2,'B'),row(3,'A')
        self.assertEqual(replace_index([a,b],[c],['A']),[b,c])
        for x,y,z in (([b],[c],['A']),([a],[],['A']),([a],[c],[])):
            with self.assertRaises(PermissionError):replace_index(x,y,z)
        c['metadata']['revision']=2
        with self.assertRaises(PermissionError):replace_index([a,b],[c],['A'])
    def test_prompt(self):
        self.assertIn('标题和对应正文',coverage_prompt('分析员'))
        self.assertEqual('归档',coverage_prompt('归档'))
