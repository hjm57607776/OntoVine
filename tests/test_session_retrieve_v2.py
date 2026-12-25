from copy import deepcopy
import unittest
from unittest.mock import patch
from team_memory.session_retrieve_v2 import retrieve


def session(date, *lines):
    return {'date':date, 'turns':[['user' if i%2==0 else 'assistant', text]
                                  for i, text in enumerate(lines)]}


class SessionRetrieval(unittest.TestCase):
    date = '2025/08/08 (Fri) 05:17'

    def test_budget_and_locations(self):
        docs = [session(f'2025/07/{i:02} (Tue) 06:19', 'I bought a press yesterday. '*70,
                        'Here is a response.', 'Another press arrived this week.')
                for i in range(1,15)]
        before = deepcopy(docs)
        result = retrieve('How many presses did I buy?', self.date, docs,
                          limit=7, characters=1750, semantic=False)
        self.assertEqual(docs, before)
        self.assertEqual(len(result['excerpts']), 7)
        self.assertLessEqual(sum(len(e['text']) for e in result['excerpts']),1750)
        self.assertEqual(len(set(result['ranking'])),10)
        for p, e in zip(result['locations'],result['excerpts'],strict=True):
            doc = docs[p['session']]
            self.assertTrue(e['date'].startswith(doc['date']))
            for turn,line in zip(p['turns'],e['text'].splitlines(),strict=True):
                self.assertIn(line.removeprefix('user: ').strip('…'),doc['turns'][turn][1])

    def test_time_is_only_a_soft_ranking_signal(self):
        docs=[session('2025/06/12', 'I visited a factory.'),
              session('2025/08/01', 'I visited a factory.')]
        result=retrieve('What factory did I visit one week ago?', self.date, docs, semantic=False)
        self.assertEqual(result['ranking'], [1,0])
        self.assertEqual(len(result['locations']),2)

    def test_previous_answer_and_new_user_event_are_separate(self):
        docs=[session(self.date,'I run on Mondays.', 'Recommended a rest break.')]
        ordinary=retrieve('What do I do on Mondays?', self.date, docs, semantic=False)
        previous=retrieve('What did you recommend?', self.date, docs, semantic=False)
        self.assertNotIn('Recommended',ordinary['excerpts'][0]['text'])
        self.assertIn('assistant: Recommended',previous['excerpts'][0]['text'])

    def test_retrieval_never_sends_unlisted_fields_to_encoder(self):
        import numpy as np
        encoded = []
        def model(texts):
            encoded.extend(texts)
            return np.ones((len(texts), 2))
        docs=[dict(session(self.date,'Hello, I prefer solar power.'),hidden='not authorized')]
        with patch('team_memory.session_semantic.encoder',return_value=model):
            result=retrieve('What do I prefer?',self.date, docs)
        self.assertEqual(result['ranking'],[0])
        self.assertNotIn('not authorized',str(encoded))
        self.assertNotIn('not authorized',str(result))

    def test_empty_and_invalid_inputs(self):
        self.assertEqual(retrieve('Where?', self.date, []),
                         dict(excerpts=[],locations=[],ranking=[]))
        for settings in [dict(limit=True), dict(limit=0), dict(characters=50)]:
            with self.assertRaises(ValueError):
                retrieve('How?',self.date, [], **settings)
