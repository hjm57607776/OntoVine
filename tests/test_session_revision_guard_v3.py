from team_memory.session_revision_guard_v3 import inspect,tension
import unittest

class RevisionGuardTests(unittest.TestCase):
    q='How many workshops did I attend in April?'
    def test_mixed_statement(self):
        self.assertTrue(tension(self.q,'You attended 3 workshops in April. No April workshops were documented.'))
        self.assertTrue(tension(self.q,'You attended two workshops in April but no workshops are confirmed for April.'))
    def test_separate_scopes(self):
        for text in ('You attended 3 workshops in April. No May workshops were recorded.',
                     'You attended two workshops. No further workshops were confirmed.',
                     'You attended three workshops. No seminars were recorded.',
                     'You may have attended three workshops. No workshops were confirmed.'):
            self.assertFalse(tension(self.q,text))
    def test_interval_and_access(self):
        self.assertEqual(inspect('How long?','For 10 years.',[1],'8 years.',[1,2],2)['state'],'hold')
        self.assertEqual(inspect('How long?','Ten years.',[1],'10 years.',[2],1)['state'],'hold')
    def test_shared_parts_do_not_hide_change_of_total(self):
        self.assertEqual(inspect('How long?','Total 6 weeks: 2 weeks and 4 weeks.',[1],
            'Total 8 weeks: 2 weeks and 6 weeks.',[1],1)['state'],'hold')
    def test_read_only(self):
        for old,new in (('3','3'),('','x'),('3 days','5 days')):
            self.assertFalse(inspect('How long?',old,[1],new,[1],1)['write'])
