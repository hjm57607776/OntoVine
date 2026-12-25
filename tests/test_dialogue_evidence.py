import unittest
from formation.dialogue_evidence import useful_suggestion,windows,admissible
from formation.knowledge_history import extract_turn
from formation.grounded_scope import describe
class DialogueEvidence(unittest.TestCase):
    @staticmethod
    def item(i,text,bank='lab',**kw):
        return dict(id=str(i),turn=i,bank=bank,seq=3,role='researcher',text=text,
            kind='request' if text.endswith('?') else 'statement',profile=describe(text),**kw)
    def test_indirect_suggestion(self):
        self.assertTrue(admissible(self.item(1,'How about taking more measurements?')))
        self.assertTrue(useful_suggestion('要不要在壁面多加一层网格？'))
        self.assertFalse(admissible(self.item(1,'What is the threshold?')))
        self.assertFalse(admissible(self.item(1,'How about using my favorite style?')))
    def test_privacy_across_lines(self):
        raw='She \nloves casual replies. The method only applies to a closed interval.'
        t=list(extract_turn(self.item(1,raw)))
        self.assertEqual(''.join(i['text'] for i in t),raw)
        self.assertEqual(sum(i['kind']=='private' for i in t),2)
        self.assertIn('closed interval',t[-1]['text'])
        self.assertEqual(t[-1]['kind'],'statement')
    def test_provenance_count_and_length(self):
        inputs=[self.item(i,t) for i,t in enumerate(['The kit is designed for rails.','It has two variants.','Check both ends.','The cable is 10 m long.'])]
        pairs=list(windows(inputs,describe('')))
        self.assertTrue(any(ids==[0,1] for ids,t in pairs))
        self.assertTrue(all(len(ids)<=3 and len(t)<=470 for ids,t in pairs))
    def test_no_gap_bridge(self):
        seq=[self.item(0,'The kit is designed for rails.'),self.item(1,'Not visible.',visible=False),self.item(2,'The kit runs here.')]
        self.assertTrue(all(len(i)==1 for i,_ in windows(seq,describe(''))))
    def test_cross_access_is_rejected(self):
        with self.assertRaises(PermissionError):list(windows([self.item(0,'report'),self.item(1,'a',bank='other')],describe('')))
    def test_versions(self):
        r=[self.item(0,'Version 3.4 requires a patch.'),self.item(1,'Version 5.0 supports export.')]
        self.assertFalse(any(len(i)>1 for i,_ in windows(r,describe(''))))
