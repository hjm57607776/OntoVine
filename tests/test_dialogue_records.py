"""Offline turn tests. All model responses and project materials are synthetic."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from team_memory.dialogue import Dialogue, MODEL


class DialogueRecordsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Mock(path=Path(tmp.name) / 'library.sqlite3')
        self.team = Mock()
        self.team.impact_key.return_value = 'same-evidence'
        self.dialogue = Dialogue(self.lib, self.team, key='offline-sentinel')
        self.record_path = self.lib.path.with_suffix('.sessions.sqlite3')
        self.usage = dict(prompt_tokens=9, completion_tokens=4, total_tokens=13)
        self.question = '这份材料的适用范围是什么？'
        self.original = dict(source=dict(code='P1', version=1), lines=['仅供本地核对'])
        self.team.orig.read.return_value = self.original
        self.card = dict(code='K001', version=1, state='文献整理', rule='教学基准')
        self.lib.search.return_value = dict(hits=[self.card], total=1)
        self.lib.read.return_value = dict(code='K003', version=2, state='文献整理', rule='已改动')
        self.enterContext(patch('team_memory.dialogue.EXAMPLES', [
            ('K001', '文献整理', ('', '', '', '', '教学基准', '', '只限教学')),
            ('K003', '文献整理', ('', '', '', '', '其他基准', '', '其他说明')),
        ]))
        self.opener = self.enterContext(patch('team_memory.dialogue.urllib.request.build_opener')).return_value
        self.response = self.opener.open.return_value.__enter__.return_value
        self.reply(dict(answer='只限教学。', kind='none'))

    def reply(self, output):
        response = dict(model=MODEL, usage=self.usage, choices=[
            dict(message=dict(content=json.dumps(output, ensure_ascii=False)))
        ])
        self.response.read.return_value = json.dumps(response).encode()

    def events(self, session):
        record = self.dialogue.records.export(session, compact=False)
        return record['threads'][0]['events']

    def test_retry_in_run_archive_only(self):
        good = self.response.read.return_value
        self.response.read.side_effect = [b'{"choices":', good]
        session = self.dialogue.turn(self.question)['session']
        events = self.events(session)
        retry, = [e for e in events if e['type'] == 'local.model_response_invalid']
        self.assertEqual((retry['attempt'], retry['retry']), (1, True))
        folder = self.dialogue.records.save(session, self.record_path.parent/'archive')
        transcript = (folder/'transcript.txt').read_text(encoding='utf8')
        self.assertNotIn('local.model_response_invalid',transcript)
        self.assertNotIn('local.model_request',transcript)
        self.assertTrue((folder/'thread_prompts.json').is_file())
        self.assertIn('TOOL RESULT (orig.read)',transcript)
        for p in folder.iterdir():
            self.assertNotIn('offline-sentinel',p.read_text(encoding='utf8'))

    def test_turn_records_actual_calls_and_keeps_originals_local(self):
        self.assertFalse(self.record_path.exists())
        result = self.dialogue.turn(self.question)
        self.assertEqual(result, dict(session=result['session'], answer='只限教学。', model=MODEL,
                                      usage=self.usage, kind='none', note='这轮没有形成新候选。'))
        self.assertTrue(self.record_path.exists())
        events = self.events(result['session'])
        calls = [e for e in events if e['type'] == 'agent.tool_use']
        self.assertEqual([(e['name'], e['input']) for e in calls], [
            ('library.search', {'q': self.question}),
            ('orig.read', {'code': 'P1', 'version': 1}),
            ('library.read', {'code': 'K003'}),
        ])
        results = [e for e in events if e['type'] == 'agent.tool_result']
        self.assertEqual([json.loads(e['content'][0]['text']) for e in results],
                         [self.lib.search.return_value, self.original, self.lib.read.return_value])
        messages = [e for e in events if e['type'] in ('user.message', 'agent.message')]
        self.assertEqual([e['content'][0]['text'] for e in messages], [self.question, result['answer']])
        self.assertEqual(messages[1]['model_output'], dict(answer='只限教学。', kind='none'))
        self.assertEqual([e['usage'] for e in events if e['type'] == 'local.usage'], [self.usage])
        self.assertEqual([e['status'] for e in events if e['type'] == 'local.candidate_validation'], ['none'])
        self.assertNotIn('offline-sentinel', json.dumps(events))
        payload = json.loads(self.opener.open.call_args.args[0].data)
        self.assertEqual(json.loads(payload['messages'][-1]['content'])['材料'], {'P1': ['教学基准 只限教学']})

    def test_duplicate_draft_reuses_id_and_logs_both_writes(self):
        text = '我核实了这份材料，教学基准只限教学。'
        self.reply(dict(answer='已核对。', kind='fact', source='P1', quote='教学基准只限教学',
                        issue='基准适用范围', after='只限教学。', reason='材料说明',
                        title='教学基准', tags='基准', condition='教学', stop='不可用于生产'))
        first = self.dialogue.turn(text)
        second = self.dialogue.turn(text, first['session'])
        self.assertEqual(first['kind'], 'fact')
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(len(self.dialogue.inbox()['items']), 1)
        events = self.events(first['session'])
        self.assertEqual([e['type'] for e in events].count('user.message'), 2)
        self.assertEqual([e['name'] for e in events if e['type'] == 'agent.tool_use'],
                         ['library.search', 'orig.read', 'library.read', 'orig.read'] * 2)
        writes = [e for e in events if e['type'] == 'local.candidate_write']
        self.assertEqual([(e['status'], e['draft_id']) for e in writes],
                         [('inserted', first['id']), ('duplicate', first['id'])])

    def test_skipped_material_and_rejected_candidate_do_not_abort_turn(self):
        self.team.orig.read.side_effect = ValueError('原件不可读。')
        self.reply(dict(answer='材料不足。', kind='fact', source='P1'))
        result = self.dialogue.turn(self.question)
        self.assertEqual(result['note'], '没有可核查的出处，未写入。')
        events = self.events(result['session'])
        failed = [e for e in events if e['type'] == 'agent.tool_result' and e.get('is_error')]
        self.assertEqual(len(failed), 1)
        self.assertEqual([e['status'] for e in events if e['type'] == 'local.candidate_validation'],
                         ['rejected'])
        self.assertFalse(any(e['type'] in ('local.candidate_write', 'session.error') for e in events))
        self.assertFalse(self.dialogue.dbfile.exists())

    def test_input_and_access_checks_precede_recording(self):
        self.team.member.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.dialogue.turn(self.question)
        self.team.member.side_effect = None
        for message, session in [('', ''), ('sk-' + 'X' * 12, ''), (self.question, 'unknown')]:
            with self.subTest(message=message, session=session), self.assertRaises(ValueError):
                self.dialogue.turn(message, session)
        self.dialogue.key = ''
        with self.assertRaises(ValueError):
            self.dialogue.turn(self.question)
        self.assertFalse(self.record_path.exists())
        self.opener.open.assert_not_called()
        self.lib.search.assert_not_called()

    def test_failed_model_request_keeps_turn_error_without_fake_tool(self):
        self.opener.open.side_effect = OSError('offline')
        with patch('team_memory.dialogue.uid', return_value='failed-session'):
            with self.assertRaisesRegex(ValueError, '暂时无法连接'):
                self.dialogue.turn(self.question)
        events = self.events('failed-session')
        self.assertIn('session.error', [e['type'] for e in events])
        self.assertEqual([e['name'] for e in events if e['type'] == 'agent.tool_use'],
                         ['library.search', 'orig.read', 'library.read'])
        self.assertNotIn('agent.message', [e['type'] for e in events])
        self.assertFalse(self.dialogue.sessions)
        self.assertFalse(self.dialogue.dbfile.exists())
