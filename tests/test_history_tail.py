import unittest
from formation.knowledge_history import extract_turn

class KnowledgeTail(unittest.TestCase):
    def test_tail(self):
        for prefix,dash,personal in [('Use paper, a ruler, non-slip tape',' - ','they love it all!'),
                                     ('选材包括铜、钢、铝','——','我喜欢铝'),
                                     ('Read the notes, methods, limitations',' – ','I prefer detailed replies.')]:
            text=prefix+dash+personal
            pieces=list(extract_turn(dict(bank='a',seq=1,turn=2,text=text)))
            self.assertEqual(''.join(x['text'] for x in pieces),text)
            selected=''.join(x['text'] for x in pieces if x['kind'] not in ('private','filler'))
            self.assertEqual(selected.strip().rstrip('—').strip(),prefix)
            self.assertTrue(any(x['kind']=='private' for x in pieces))
    def test_no_partial_profile(self):
        keep=lambda t:''.join(x['text'] for x in extract_turn(dict(bank='a',seq=1,turn=2,text=t)) if x['kind']!='private')
        self.assertNotIn('favorites',keep('Yes, they are still my favorites - I love them.'))
        self.assertNotIn('purchase',keep('First, adjust this, then record it. Nice purchase - I love it.'))
        for text in ('They love hide-and-seek - especially outside','我喜欢手册——尤其是附录'):
            self.assertTrue(all(x['kind']=='private' for x in extract_turn(dict(bank='a',seq=1,turn=2,text=text))))
