import unittest
from formation.knowledge_links16 import expand_links

def row(i, s, o, **kw):
    return dict(id=i, triple=[s, 'rel', o], category=kw.pop('category', 'general'), question='', claim='', refs=[], **kw)

class LinksTest(unittest.TestCase):
    def test_chain_and_cycle(self):
        rows = [row('a','A','B'), row('b','B','C'), row('c','C','A')]
        result = expand_links(rows, ['a'], limit=3)
        self.assertIn('b', result['added'])
        self.assertNotIn('a', result['added'])
        self.assertIn('c', result['added'])
    def test_chain_path(self):
        rows = [row('a','A','B'), row('b','B','C'), row('c','C','D')]
        self.assertEqual(expand_links(rows, ['a'])['paths']['c'], ['a','b','c'])
    def test_ambiguity_and_boundaries(self):
        rows = [row('a','A','X'), row('b','X','C', category='other'), row('c','X','D', visible=False), row('d','X','E', status='rejected')]
        self.assertEqual(expand_links(rows, ['a'])['added'], [])
        self.assertEqual(expand_links([row('a','A','X'), row('b','X','C')], ['a'], aliases={'X':['X1','X2']})['added'], [])
    def test_types_scope_and_duplicates(self):
        rows = [row('a','A','B', object_type='person', bank='one'), row('b','B','C', subject_type='place', bank='one'), row('c','B','D', subject_type='person', bank='two'), row('d','B','E'), row('d','B','F')]
        self.assertEqual(expand_links(rows, ['a'])['added'], [])
    def test_alias_and_hop_limit(self):
        rows = [row('a','A','Bee'), row('b','B','C'), row('c','C','D')]
        result = expand_links(rows, ['a'], hops=1, aliases={'Bee':'B'})
        self.assertEqual(result['added'], ['b'])
        self.assertEqual(result['paths']['b'], ['a','b'])

if __name__ == '__main__': unittest.main()
