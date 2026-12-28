"""Private chat attachments, locations, extraction boundaries and revocation."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import secrets
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from team_memory.chat_files import ChatFiles, MAX_BYTES
from team_memory.dialogue import Dialogue
from team_memory.evidence import Originals
from team_memory.library import Library
from team_memory.projects import ProjectStore
from team_memory.team import Team
from tools import backup


def encoded(content):
    return base64.b64encode(content if isinstance(content, bytes) else content.encode()).decode()


def package(entries):
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as doc:
        for key, value in entries.items():
            doc.writestr(key, value)
    return output.getvalue()


def document():
    return package({'word/document.xml': """
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>试验</w:t></w:r><w:r><w:t>条件</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>温度</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>25 ℃</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      </w:body>
    </w:document>"""})


def workbook():
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    return package({
        'xl/workbook.xml': f"""<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>
          <sheet name="实验结果" sheetId="4" r:id="r3"/>
          <sheet name="私人草稿" sheetId="2" state="hidden" r:id="r2"/>
          </sheets></workbook>""",
        'xl/_rels/workbook.xml.rels': f"""<Relationships>
          <Relationship Id="r3" Target="/xl/worksheets/sheet4.xml" Type="{rel}/worksheet"/>
          <Relationship Id="r2" Target="worksheets/sheet2.xml" Type="{rel}/worksheet"/>
          </Relationships>""",
        'xl/sharedStrings.xml': f'<sst xmlns="{ns}"><si><t>试验名称</t></si></sst>',
        'xl/worksheets/sheet4.xml': f"""<worksheet xmlns="{ns}">
          <cols><col min="2" max="2" hidden="1"/></cols><sheetData>
          <row r="1"><c r="A1" t="s"><v>0</v></c></row>
          <row r="8"><c r="A8" t="inlineStr"><is><t>圆柱绕流</t></is></c>
          <c r="B8"><v>999</v></c><c r="D8"><v>0.32</v></c><c r="E8"><f>D8*2</f><v>999</v></c></row>
          <row r="9" hidden="1"><c r="A9"><v>999</v></c></row>
          </sheetData></worksheet>""",
        'xl/worksheets/sheet2.xml': f"""<worksheet xmlns="{ns}"><sheetData>
          <row r="1"><c r="A1"><v>999</v></c></row></sheetData></worksheet>"""
    })


def pdf(text=True, password=False):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    output = BytesIO()
    doc = PdfWriter()
    doc.add_blank_page(300, 300)
    if text:
        page = doc.add_blank_page(300, 300)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
        data = DecodedStreamObject()
        data.set_data(b'BT /F1 14 Tf 50 50 Td (velocity = 3 m/s) Tj ET')
        page[NameObject('/Contents')] = doc._add_object(data)
    if password:
        doc.encrypt('test-only')
    doc.write(output)
    return output.getvalue()


class Attachments(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder / 'materials.sqlite3'
        self.files = self.user('lin')

    def user(self, name, role='member', path=None):
        path = self.path if path is None else path
        team = Team(path.with_suffix('.team.sqlite3'), Originals(role=role), name)
        return ChatFiles(Dialogue(Library(path), team, actor=name))

    def upload(self, name='说明.txt', body='温度为 20 ℃'):
        return self.files.route('upload', dict(name=name, content=encoded(body)))['file']

    def test_txt_markdown_chinese_search_and_reopen_by_ref(self):
        raw = '\ufeff# 实验说明\r\n\r\n圆柱绕流的入口速度为 3 m/s。\r\n另一个试验'
        file = self.upload('试验说明.MD', raw)
        self.assertEqual(file['sha256'], sha256(raw.encode()).hexdigest())
        self.assertEqual(file['count'], 3)
        self.assertEqual(self.files.route('list', {})['files'], [file])
        result = self.files.route('search', {'ids': [file['id']], 'question': '入口速度是多少？'})
        hit, = result['excerpts']
        self.assertEqual(hit['location'], '第 3 行')
        self.assertIn('3 m/s', hit['text'])
        self.assertTrue(self.files.valid([hit]))
        other_session = self.user('lin')
        self.assertEqual(other_session.read(file['id'], hit['ref']), hit)
        self.assertEqual(other_session.preview(file['id'], ref=hit['ref'])['excerpts'], [hit])
        self.assertEqual(other_session.search([file['id']], '完全无关的内容？'), [])
        self.assertEqual(other_session.search([file['id']], '请总结附件中的主要内容')[0]['text'], '# 实验说明')

    def test_csv_physical_lines_quotes_and_offsets(self):
        file = self.upload('测试.csv', '测点,结果\r\n"华北,\r\n一区",37\r\nB,23\r\n')
        preview = self.files.route('preview', dict(id=file['id'], offset=1, limit=1))
        self.assertEqual((preview['total'], preview['offset']), (3, 1))
        hit, = preview['excerpts']
        self.assertEqual(hit['location'], 'CSV 第 2–3 行')
        self.assertIn('华北,', hit['text'])
        self.assertIn('37', hit['text'])
        self.assertEqual(self.files.search([file['id']], '一区')[0]['ref'], hit['ref'])
        self.assertEqual(self.files.preview(file['id'], offset=2)['excerpts'][0]['location'], 'CSV 第 4 行')

    def test_header_search_keeps_example_rows_and_respects_selected_files(self):
        table = self.upload('flow.csv', 'sample,velocity\nA,2.35\nB,4.6\nC,7.8\nD,10.1')
        unrelated = self.upload('private.txt', 'velocity for another project')
        rows = self.files.search([table['id']], 'velocity')
        self.assertEqual([item['text'] for item in rows], ['sample\tvelocity', 'A\t2.35', 'B\t4.6', 'C\t7.8'])
        self.assertEqual({item['id'] for item in rows}, {table['id']})
        summary = self.files.search([table['id'], unrelated['id']], 'summarize the files', limit=2)
        self.assertEqual({item['id'] for item in summary}, {table['id'], unrelated['id']})

    def test_long_line_chunks_remain_distinct(self):
        file = self.upload('long.txt', 'x'*640 + 'x'*640 + ' last')
        hits = self.files.preview(file['id'])['excerpts']
        self.assertEqual(len({h['ref'] for h in hits}), 3)
        self.assertTrue(all(0 < len(h['text']) <= 640 for h in hits))
        self.assertIn('641', hits[1]['location'])
        self.assertEqual(self.files.search([file['id']], 'last')[0], hits[-1])

    def test_docx_runs_paragraph_and_table_location(self):
        file = self.upload('报告.docx', document())
        p, row = self.files.preview(file['id'])['excerpts']
        self.assertEqual((p['location'], p['text']), ('Word 第 1 段', '试验条件'))
        self.assertEqual((row['location'], row['text']), ('Word 表 1 第 1 行', '温度\t25 ℃'))

    def test_xlsx_relationships_visibility_formulas_and_row_positions(self):
        file = self.upload('实验.xlsx', workbook())
        first, row = self.files.preview(file['id'])['excerpts']
        self.assertIn('试验名称', first['text'])
        self.assertEqual(row['location'], '工作表「实验结果」第 8 行')
        self.assertIn('D=0.32', row['text'])
        self.assertIn('=D8*2', row['text'])
        self.assertNotIn('999', row['text'])
        self.assertEqual(self.files.search([file['id']], '圆柱')[0], row)

    def test_pdf_page_not_zero_based_scan_and_encryption(self):
        file = self.upload('flow.pdf', pdf())
        hit, = self.files.search([file['id']], 'velocity')
        self.assertEqual((hit['location'], hit['text']), ('PDF 第 2 页', 'velocity = 3 m/s'))
        with self.assertRaisesRegex(ValueError, '文字识别'):
            self.upload('scan.pdf', pdf(False))
        with self.assertRaisesRegex(ValueError, '加密'):
            self.upload('locked.pdf', pdf(password=True))

    def test_isolation_fail_closed_and_withdrawal_is_permanent(self):
        file = self.upload()
        hit, = self.files.search([file['id']], '温度')
        other = self.user('lu')
        self.assertEqual(other.list()['files'], [])
        self.assertFalse(other.valid([hit]))
        self.assertFalse(ChatFiles.for_actor(self.folder/'other.sqlite3', 'lin').valid([hit]))
        for method, args in ((other.read, (hit['id'], hit['ref'])), (other.preview, (hit['id'],)),
                             (other.remove, (hit['id'],)), (other.search, ([hit['id']], '温度'))):
            with self.assertRaises(ValueError):
                method(*args)
        self.assertTrue(ChatFiles.for_actor(self.path, 'lin').valid([hit]))
        with self.assertRaises(PermissionError):
            ChatFiles.for_actor(self.path, 'lin').remove(file['id'])
        self.assertTrue(self.files.route('remove', dict(id=file['id']))['ok'])
        replacement = self.upload()
        self.assertNotEqual(file['id'], replacement['id'])
        self.assertFalse(self.files.valid([hit]))
        with self.assertRaises(ValueError):
            self.files.search([replacement['id'], hit['id']], '温度')
        with self.assertRaises(ValueError):
            self.files.read(replacement['id'], hit['ref'])

    def test_role_and_expired_grant_during_extraction(self):
        with self.assertRaises(ValueError):
            self.user('lu', 'newcomer').list()
        self.files.dialogue.authorization_check = lambda: False
        with self.assertRaises(PermissionError):
            self.files.list()
        self.files.dialogue.authorization_check = lambda: True

        def revoked(*_):
            self.files.dialogue.authorization_check = lambda: False
            return [('第 1 行', '内容')]

        with patch('team_memory.chat_files.extract', side_effect=revoked), self.assertRaises(PermissionError):
            self.upload()
        self.assertEqual(self.user('lin').list()['files'], [])

    def test_reopened_chat_hides_revoked_answer_and_excludes_it_from_context(self):
        from team_memory.chat_history import ChatHistory

        file = self.upload()
        first = self.files.dialogue.ask('温度是多少？', attachments=[file['id']])
        self.assertEqual(first['status'], 'answered')
        hit, = first['citations']
        self.assertEqual(hit['id'], file['id'])
        request = dict(session=first['session'])
        history = ChatHistory(self.user('lin').dialogue)
        self.assertEqual(history.route('detail', request)['turns'][0]['citations'], [hit])
        with self.assertRaises(ValueError):
            ChatHistory(self.user('lu').dialogue).route('detail', request)
        self.files.remove(file['id'])
        revoked, = history.route('detail', request)['turns']
        self.assertEqual(revoked['status'], 'stale')
        self.assertIsNone(revoked['assistant'])
        self.assertEqual(revoked['citations'], [])
        self.assertEqual(history.resume(first['session']), [])

    def test_bad_metadata_wrong_digest_and_content_tampering(self):
        file = self.upload()
        hit, = self.files.search([file['id']], '温度')
        for invalid in (None, {}, dict(hit, id='other'), dict(hit, ref='?'),
                        dict(hit, sha256='0'*64), dict(hit, location='other')):
            self.assertFalse(self.files.valid([invalid]))
        with closing(sqlite3.connect(self.files.path)) as db, db:
            db.execute("UPDATE excerpts SET text='篡改温度'")
        self.assertFalse(self.files.valid([hit]))
        with self.assertRaises(ValueError):
            self.files.read(hit['id'], hit['ref'])
        with self.assertRaises(ValueError):
            self.files.search([file['id']], '温度')

    def test_reject_unsafe_text_binary_format_credentials_and_limits(self):
        self.files.dialogue.key = 'private-connection-marker'
        for name, data in (
            ('../abc.txt', 'data'), ('a.exe', 'test'), ('a.xls', 'old'), ('a.xlsm', 'macro'),
            ('a.txt', '\ufeff'), ('b.txt', '\x00'), ('b.txt', b'\xff'), ('a.csv', '"unclosed'),
            ('a.txt', '密钥=secret'), ('a.md', 'private-connection-marker'),
            ('private-connection-marker.md', 'demo'), ('a.pdf', 'not pdf'),
            ('a.txt', 'x'*1_200_001), ('b.md', 'x\n'*20001),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.upload(name, data)
        for content in ('', 'not-base64', False, 'x'*(4*(MAX_BYTES//3+2))):
            with self.assertRaises(ValueError):
                self.files.upload('a.txt', content)
        self.assertEqual(self.files.list()['files'], [])

    def test_reject_office_unsafe_xml_macro_wrong_package_and_path(self):
        for body in (
            package({'word/document.xml': '<!DOCTYPE foo><foo/>'}),
            package({'word/document.xml': '<foo/>', '../bad.xml': 'bad'}),
            package({'word/document.xml': '<foo/>', 'word/vbaProject.bin': 'macros'}),
            workbook(), b'PK\x03\x04invalid',
        ):
            with self.assertRaises(ValueError):
                self.upload('bad.docx', body)
        self.assertEqual(self.files.list()['files'], [])

    def test_timeout_and_expansion_limits_leave_no_excerpts(self):
        with patch('team_memory.chat_file_text.subprocess.run',
                   side_effect=subprocess.TimeoutExpired('parser', 15)), self.assertRaisesRegex(ValueError, '超时'):
            self.upload('slow.pdf', b'%PDF-1.7')
        with self.assertRaisesRegex(ValueError, '解压后过大'):
            self.upload('large.docx', package({'word/document.xml': b'a'*(32*1024**2+1)}))
        self.assertEqual(self.files.list()['files'], [])

    def test_route_arguments_duplicates_pagination_and_selection(self):
        file = self.upload()
        ident = file['id']
        for action, data in (
            ('other', {}), ('preview', {'id': ident, 'limit': True}),
            ('preview', {'id': ident, 'offset': -1}), ('preview', {'id': ident, 'limit': 21}),
            ('list', {'actor': 'lin'}), ('search', {'ids': 'bad', 'question': '温度'}),
            ('search', {'ids': [ident]*2, 'question': '温度'}), ('remove', {}),
            ('upload', {'name': 'a.txt', 'content': encoded('foo'), 'actor': 'lin'}),
        ):
            with self.assertRaises(ValueError):
                self.files.route(action, data)
        self.assertEqual(self.files.search([], '温度'), [])

    def test_concurrent_uploads_and_quota_atomicity(self):
        self.upload()
        with patch('team_memory.chat_files.MAX_FILES', 2):
            def save(i):
                try:
                    self.upload(f'file-{i}.txt')
                    return True
                except ValueError:
                    return False
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(save, [1, 2])), 1)
        self.assertEqual(len(self.files.list()['files']), 2)

    def test_backup_round_trip_includes_private_excerpts(self):
        source = ProjectStore(self.folder/'old')
        dest = ProjectStore(self.folder/'new')
        path = source.create('flow') / 'data/materials.sqlite3'
        self.files = self.user('lin', path=path)
        file = self.upload()
        hit, = self.files.search([file['id']], '温度')
        archive = self.folder/'backup.zip'
        backup.create(source, 'flow', archive)
        backup.restore(dest, 'flow', archive)
        recovered = dest.project_path('flow') / 'data/materials.sqlite3'
        self.assertTrue(ChatFiles.for_actor(recovered, 'lin').valid([hit]))
        self.assertFalse(ChatFiles.for_actor(recovered, 'lu').valid([hit]))

    def test_shared_http_large_upload_private_citation_and_relogin(self):
        from tests.test_multiuser import Browser, online

        store = ProjectStore(self.folder/'home')
        store.create('trial')
        credentials = {name: secrets.token_urlsafe(20) for name in ('lin', 'lu')}
        for name, password in credentials.items():
            store.add_user(name, password)
            store.grant('trial', name, 'member')
        with online(store) as app:
            owner, peer = Browser(app), Browser(app)
            owner.login('lin', credentials['lin'])
            peer.login('lu', credentials['lu'])
            body = 'private velocity = 2.14 m/s\n' + 'filler\n'*5000
            status, uploaded = owner.request('/api/chat/files/upload',
                                             {'name':'measurements.txt', 'content':encoded(body)})[:2]
            self.assertEqual(status, 200)
            fid = uploaded['file']['id']
            status, result = owner.call('chat/ask', message='velocity', attachments=[fid])
            self.assertEqual(status, 200)
            hit, = result['citations']
            self.assertEqual(hit['location'], '第 1 行')
            key = dict(id=fid, ref=hit['ref'])
            self.assertEqual(peer.call('chat/files/list'), (200, {'files': []}))
            for action, data in [('files/preview', key), ('files/remove', {'id':fid}),
                                 ('ask', {'message':'velocity', 'attachments':[fid]})]:
                code, error = peer.call('chat/' + action, **data)
                self.assertEqual(code, 400)
                self.assertNotIn('private', str(error))
            self.assertEqual(owner.call('stop')[0], 200)
            owner.login('lin', credentials['lin'])
            self.assertEqual(owner.call('chat/files/preview', **key)[1]['excerpts'][0]['text'], hit['quote'])
            self.assertEqual(owner.call('chat/files/remove', id=fid), (200, {'ok':True}))
            self.assertEqual(owner.call('chat/files/preview', **key)[0], 400)
            self.assertNotIn('private velocity', str(store.audit('trial')))
