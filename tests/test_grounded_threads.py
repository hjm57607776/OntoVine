import unittest
from formation.grounded_threads import build,diversify
from formation.knowledge_history import extract_turn,personal
from formation.analyzer import analyze,from_document
def row(key,text='Heat exchanger inlet temperature stays stable.',bank='A',**kw):
    return dict(bank=bank,seq=key,turn=1,id=str(key),text=text,**kw)
class ThreadTests(unittest.TestCase):
    def test_permissions(self):
        children=[row(1),row(2,'Other exchanger inlet temperature changed.'),
                  row(3,'Heat exchanger inlet temperature changed.',bank='B'),row(4,visible=False),row(5,active=False)]
        self.assertEqual({p['id'] for p in build(children)}, {'1','2'})
        self.assertTrue(all(t['target'] in ('1','2') for p in build(children) for t in p['neighbours']))
    def test_clones_are_not_independent(self):
        self.assertFalse(list(build([row(1),row(2)])))
    def test_shared_word_does_not_mean_same_experiment(self):
        self.assertFalse(list(build([row(1),row(2,'Room temperature drift.') ])))
    def test_mixed_roles(self):
        for text in ['我喜欢简短回答，但公式仅限稳态。','I prefer concise answers, but this formula only applies in steady flow.']:
            spans=list(extract_turn(row(1,text)))
            self.assertEqual(''.join(x['text'] for x in spans),text)
            self.assertTrue(any(x['kind']=='private' for x in spans))
            self.assertTrue(any(x['kind']=='statement' for x in spans))
    def test_scope_and_style(self):
        for t in ['我喜欢短回答','我更喜欢用表格','I prefer bullets.','Please respond in a formal tone.','用户偏好用英文交流。']:
            self.assertTrue(personal(t),t)
        for t in ['The protocol requires two independent measurements.','规范规定采用公制。','材料具有择优取向。']:
            self.assertFalse(personal(t),t)
    def test_production(self):
        src=from_document('M',1,{'行1':'我喜欢短回答，公式仅在稳态时成立。'})
        def model(_,p):
            return {'候选':[{'完整陈述':s,'原话依据':[{'消息号':'D1','摘句':s}]} for s in ['我喜欢短回答','公式仅在稳态时成立。']],'待澄清':[]}
        data=analyze('何时成立',src,model=model)
        self.assertEqual([v['处理'] for v in data['Q']['逐条']],['挂起','待复核'])
    def test_ranking_rejects_foreign_keys(self):
        with self.assertRaises(PermissionError):
            diversify([(1,'a'),(.9,'b')],{'a':row(1),'b':row(2,bank='b')},{},multiple=True)
