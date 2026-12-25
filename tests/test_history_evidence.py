import unittest
from formation.history_evidence import projection,historical_view

class HistoryGate(unittest.TestCase):
    def setUp(self):
        self.data=dict(id='01',version=2,claim='原助手提到一种求解办法。',question='求解方法',concept='方法',refs=[{'摘句':'方法 A'}])
    def test_history_is_not_approval(self):
        item=projection(self.data,['助手'])
        self.assertEqual(item['use'],'history_only')
        self.assertFalse(item['verified'] or item['publishable'])
        for purpose in ('knowledge','check','publish',''):
            self.assertIsNone(historical_view(item,purpose=purpose,visible=True))
        self.assertFalse(historical_view(item,purpose='history',visible=True)['verified'])
    def test_unreadable_or_stale(self):
        item=projection(self.data,['member'])
        self.assertIsNone(historical_view(item,purpose='history',visible=False))
        for extra in [{'当前版本':3},{'有效':False},{'refs':[{'可读':False}]},{'held':True}]:
            self.assertIsNone(historical_view(dict(item,**extra),purpose='history',visible=True))
    def test_mixed_source_never_upgrades(self):
        item=projection(dict(self.data,refs=self.data['refs']*2),['member','assistant'])
        self.assertEqual(item['use'],'history_only')
        self.assertNotIn('refs',historical_view(item,purpose='history',visible=True))
    def test_no_new_profile(self):
        self.assertIsNone(projection(dict(self.data,claim='我喜欢短回答。'),['member']))
        self.assertIsNone(projection(self.data,[]))
        self.assertIsNone(projection(dict(self.data,refs=[]),[]))
