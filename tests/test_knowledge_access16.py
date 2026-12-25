"""Small synthetic checks that exercise actual indexing and source resolution."""
import unittest
import numpy as np
from formation.knowledge_access import project_visible,make_reader,KnowledgeIndex
from formation.knowledge_links16 import expand_links

class TestKnowledgeAccess(unittest.TestCase):
 def setUp(self):
  self.units=[];self.rows=[]
  for n,(s,p,o,c) in enumerate([('model-alpha','uses','old-table','models'),('model-alpha','uses','table-beta','models'),('table-beta','unit','pascals','units')],1):
   uid=f'F{n}';claim=f'{s} {p} {o}.'
   self.units.append(dict(id=uid,bank='F',seq=n,text=claim,turns=[n]))
   ref=dict(材料编号=uid,版本=1,位置=uid,摘句=claim,起=0,止=len(claim),来源类型='原件')
   self.rows.append(dict(id='F.'+str(n),topic_id=s,question=s+' details',triple=[s,p,o],category=c,claim=claim,
     refs=[ref],version=1,status='accepted',seq=n,turn=n,bank='F',entity_namespace='approved-a',limits=[],explanations=[]))
 def test_no_cross_scope(self):
  r=self.rows[1:]
  self.assertIn('F.3',expand_links(r,['F.2'])['added'])
  r[1]['tenant']='different'
  self.assertEqual(expand_links(r,['F.2'])['added'],[])
 def test_dual_read(self):
  data=project_visible(self.units,self.rows,{'F.1':['F.2','superseded']})
  self.assertEqual([x['id'] for x in data['units']],['F2','F3'])
  r=make_reader(data['units'],data['rows'],lambda a:np.zeros((len(a),384)))
  k=KnowledgeIndex(r,lambda q:np.zeros(384))
  s=k.session();obs=s.observations('model-alpha')
  self.assertTrue(obs)
  self.assertIn('pascals',' '.join(x['text'] for x in obs))
  self.assertNotIn('old-table',str(obs)+str(s.search('old-table')))
  for x in obs:
   self.assertEqual([y['id'] for y in s.resolve(x['source_ids'])],x['source_ids'])
  with self.assertRaises(PermissionError):s.resolve(['F1'])
  with self.assertRaises(PermissionError):k.session().resolve(['F2'])
 def test_bad_decision(self):
  with self.assertRaises(ValueError):project_visible(self.units,self.rows,{'F.1':['F.999','bad']})
 def test_ambiguous_input(self):
  with self.assertRaises(ValueError):project_visible(self.units+self.units[:1],self.rows,{})
  self.rows[1]['visible']=False
  with self.assertRaises(PermissionError):project_visible(self.units,self.rows,{})
if __name__=='__main__':unittest.main()
