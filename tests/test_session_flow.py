"""Business-independent checks. No remote model or benchmark labels."""
import unittest,json
from copy import deepcopy
from team_memory.memory_answer import answer_sessions
from team_memory.memory_recall import retrieve_sessions
from team_memory.session_intervals import calculate
from team_memory.session_reader import ABSTAIN

Q='How many days between the two trips?'
STAMP='2026/04/30 (Thu) 00:00'
class SessionHistory(unittest.TestCase):
    def setUp(self):
        self.rows=[
            dict(date='2026/04/22 (Wed) 00:00',turns=[['user','I took my second trip today.']]),
            dict(date='2026/04/15 (Wed) 00:00',turns=[['user','I left for the first trip this morning.']])]
        self.selection=retrieve_sessions(Q,STAMP,self.rows,semantic=False)
    def test_chronological_source_mapping(self):
        messages=[]
        def model(turns):
            messages.append(turns)
            return '{"answer":"DAYS(2026-04-22,2026-04-15)","sources":[2,1]}'
        before=deepcopy(self.rows)
        out=answer_sessions(Q,STAMP,self.selection,model=model)
        self.assertEqual(out['answer'],'7 days (2026-04-15 to 2026-04-22).')
        ids=json.loads(messages[0][1]['content'])['excerpts']
        self.assertLess(ids[0]['date'],ids[1]['date'])
        self.assertEqual(out['citations'][0],self.selection['locations'][1])
        self.assertEqual(before,self.rows)
    def test_input_is_projection(self):
        extended=[dict(r,has_answer=True,answer='INJECTED',question_id='INJECTED',private='INJECTED') for r in self.rows]
        self.assertEqual(retrieve_sessions(Q,STAMP,extended,semantic=False),self.selection)
    def test_retry_only_format(self):
        count=[]
        def llm(_):
            count.append(1)
            return '{"answer":"x","sources":[42]}'
        out=answer_sessions(Q,STAMP,self.selection,model=llm)
        self.assertEqual(out['status'],'invalid')
        self.assertEqual(len(count),2)
        out=answer_sessions(Q,STAMP,self.selection,model=lambda _:'{"answer":"Insufficient information.","sources":[]}')
        self.assertEqual((out['status'],out['answer'],out['attempts']),('no_evidence',ABSTAIN,1))
    def test_error_does_not_retry(self):
        count=[]
        def model(_):
            count.append(1)
            raise TimeoutError()
        with self.assertRaises(TimeoutError):answer_sessions(Q,STAMP,self.selection,model=model)
        self.assertEqual(count,[1])
    def test_only_explicit_valid_dates(self):
        for val in ['DAYS(2026-02-29,2025-01-15)','DAYS(other,123)','DAYS(2024-01-01,2024-02-01)call']:
            with self.assertRaises(ValueError):calculate(Q,dict(answer=val,sources=[1]))
        with self.assertRaises(ValueError):calculate('Who came?',dict(answer='DAYS(2025-01-01,2025-06-10)',sources=[1]))
    def test_empty_memory_never_calls_model(self):
        out=answer_sessions(Q,STAMP,dict(locations=[],excerpts=[]),model=None)
        self.assertEqual(out['attempts'],0)
    def test_tampered_id_not_sent(self):
        self.selection['excerpts'][0]['id']=12
        with self.assertRaises(ValueError):answer_sessions(Q,STAMP,self.selection,model=None)
    def test_compact_bounds(self):
        out=retrieve_sessions(Q,STAMP,self.rows,limit=1,characters=250,semantic=False)
        self.assertEqual(len(out['excerpts']),1)
        self.assertLessEqual(len(out['excerpts'][0]['text']),250)
        with self.assertRaises(ValueError):retrieve_sessions(Q,STAMP,self.rows,limit=0)
