import unittest
from team_memory.session_day_v3 import normalize
class DayEvidence(unittest.TestCase):
    claim='The user purchased two solar panels on February 29, 2024.'
    line=dict(role='user',date='2024/02/29 (Thu) 08:00',quote='I bought two solar panels today.')
    def test_explicit(self):
        x=normalize(self.line,self.claim)
        self.assertEqual(x['normalized'],'The user purchased two solar panels today.')
        self.assertEqual(x['kind'],'explicit_today')
    def test_wrong_timestamp(self):
        self.assertIsNone(normalize(self.line,self.claim.replace('2024','2023')))
        self.assertIsNone(normalize(self.line,self.claim.replace('29','28')))
    def test_no_borrowing(self):
        for quote in ('I bought solar panels. I saw a friend today.', 'I will buy solar panels today.',
                      'I bought two solar panels yesterday, not today.', 'I purchased solar panels.'):
            self.assertIsNone(normalize(dict(self.line,quote=quote),self.claim))
    def test_report_not_occurrence(self):
        c='The user said on February 29 that the order was in progress.'
        self.assertEqual(normalize(self.line,c)['kind'],'statement_date')
        self.assertIsNone(normalize(dict(self.line,role='assistant'),c))
