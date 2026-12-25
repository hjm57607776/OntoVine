import unittest
from formation.review_retention import lost_details
from formation.analyzer import analyze, from_document

class Retention(unittest.TestCase):
    def test_plain(self):
        for s,t,marker in [
            ('仅限2.2版支持离线导出','支持离线导出','2.2'),
            ('只在充分发展层流使用。','该方法可用。','层流'),
            ('In Pennsylvania monitoring is required.','Monitoring is required.','Pennsylvania'),
            ('Check daily and weekly.','Check weekly.','daily'),
            ('The conversion is 20%.','The conversion is 2%.','20%'),
            ('每周复核3次。','每周复核。','3次')]:
            self.assertIn(marker,lost_details(s,s,t))
    def test_unsupported_draft_and_personal(self):
        self.assertFalse(lost_details('每周检查。','每周检查3次。','每周检查。'))
        self.assertFalse(lost_details('我喜欢3次提醒。','我喜欢3次提醒。',''))
        self.assertFalse(lost_details('Valid only in zone A.','Valid only in zone A.','Valid only in zone A.'))
    def test_actual_review_is_advisory(self):
        quote='仅限2.2版支持离线导出。'
        src=from_document('manual',1,{'范围':quote})
        def respond(prompt,payload):
            return {'候选':[{'完整陈述':'支持离线导出。' if '初稿' in payload else quote,
                    '原话依据':[{'消息号':'D1','摘句':quote}]}],'待澄清':[]}
        r=analyze('能否离线导出？',src,model=respond)
        self.assertIn('2.2',r['Q']['删减提醒'][0]['复核后未见'])
        self.assertEqual(r['Q']['原始返回']['候选'][0]['完整陈述'],'支持离线导出。')
