from team_memory.session_dream_gate_v3 import screen
import unittest

def reply(text,sources):
    return dict(answer=text,sources=sources,status='answered' if sources else 'no_evidence')
class Gate(unittest.TestCase):
    def setUp(self):
        self.v=[dict(quote='The test began today.',date='2024/02/28'),dict(quote='It ended today.',date='2024/03/06')]
        self.a=reply('February 27 to March 6 was one week.',[1,2])
        self.b=reply('February 28 to March 6 was one week.',[1,2])
    def test_leap_day_discrepancy(self):
        z=screen(self.v,self.a,self.b)
        self.assertEqual(z['queue'],'calculation')
        self.assertEqual(z['proof']['original']['days'],8)
        self.assertEqual(z['proof']['proposal']['days'],7)
        self.assertFalse(z['written'])
        self.assertEqual(z['delivery'],self.a)
        z['candidate']['sources'].clear()
        self.assertEqual(self.b['sources'],[1,2])
    def test_not_inferred_from_report_date(self):
        for q in ['The test began.', 'I plan to start today.', 'Did the test start today?']:
            self.v[0]['quote']=q
            self.assertEqual(screen(self.v,self.a,self.b)['queue'],'meaning')
    def test_changed_references_need_review(self):
        self.b['sources']=[1]
        self.assertEqual(screen(self.v,self.a,self.b)['queue'],'meaning')
    def test_no_unauthorized_refs(self):
        for rr in [[0],[True],[3],[1,1]]:
            self.b['sources']=rr
            with self.assertRaises(PermissionError):screen(self.v,self.a,self.b)
    def test_withdrawal_is_not_applied(self):
        z=screen(self.v,self.a,reply('Insufficient information.',[]))
        self.assertEqual(z['queue'],'withdrawal')
        self.assertEqual(z['delivery'],self.a)
    def test_no_review_if_empty(self):
        a=reply('Unknown',[])
        self.assertEqual(screen([],a,a)['queue'],'skipped')
    def test_rounding_and_invalid_dates(self):
        a=reply('April 31 to May 7 is seven days.',[1,2])
        self.assertIsNone(screen(self.v,a,self.b)['proof'])
        a=reply('February 27 to March 6 was about one week.',[1,2])
        self.assertIsNone(screen(self.v,a,self.b)['proof'])
if __name__=='__main__':unittest.main()
