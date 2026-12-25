import base64
from contextlib import closing
import http.client
import json
import math
from pathlib import Path
import shutil
import tempfile
import threading
import unittest

from team_memory.evidence import Originals, PROJECT, compute, filename_ok
from team_memory.library import BASE, Library, Missing
from server import Server


def make_project(folder):
    root = Path(folder) / '测试项目'
    for record in [*Originals().registered.values(),*Originals(manifest=BASE/'case_sources.json').registered.values()]:
        relative = Path('首轮样例') / record['path']
        dst = root / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT / relative, dst)
    return root


def encoded(raw):
    return base64.b64encode(raw).decode()


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = make_project(tmp.name)
        self.data = Originals(self.root)
        self.db = Path(tmp.name) / '知识库' / 'materials.sqlite3'
        self.lib = Library(self.db)
        self.lib.seed()

    def test_catalog_scope_and_query(self):
        for role, codes in [('member', ['P1','P2','A','A-CL','B','B-CL','T1']),
                            ('newcomer', ['P1','P2','B','B-CL']), ('visitor', ['P1','P2'])]:
            view = Originals(self.root, role)
            self.assertEqual([r['code'] for r in view.catalog()['hits']], codes)
        self.assertEqual([s['code'] for s in self.data.catalog('时序')['hits']], ['A-CL','B-CL'])
        self.assertIn('尚无结论', self.data.read('T1')['lines'][0])
        self.assertIn('NASA', self.data.read('P2')['lines'][1])
        for code in ('R-01','C-01','../首轮样例','W','07 验收控制'):
            with self.assertRaises(Missing):
                self.data.read(code)
        with self.assertRaises(Missing):
            self.data.read('P1', version=2)

    def test_real_inputs_and_exact_citations(self):
        for batch, span, rows in [('A',2,[12,45,79,112,145,179,212]), ('B',2.04,[12,46,80,114,148,182,216])]:
            values = self.data.calculate(batch)
            self.assertEqual(values['speed'], 1)
            self.assertEqual(values['re'], 100)
            self.assertEqual(values['periods'], 6)
            self.assertAlmostEqual(values['frequency'], 6/span)
            self.assertAlmostEqual(values['st'], (6/span)*.1)
            self.assertEqual([p['line'] for p in values['peaks']], rows)
            lines = self.data.read(batch+'-CL')['lines']
            for peak in values['peaks']:
                self.assertEqual(lines[peak['line']-1].split(',')[1], peak['time'])
            self.assertEqual([s['code'] for s in values['sources']], ['P1',batch,batch+'-CL'])
            for rec in values['sources']:
                self.assertEqual(rec['version'], 1)
                self.assertEqual(len(rec['sha256']), 64)
            self.assertNotIn('升力系数_CL_合成', str(values))

    def test_change_signal_and_speed_recompute(self):
        p,c,s = [self.data.read(k)['lines'] for k in ('P1','A','A-CL')]
        # 独立构造 2 Hz 信号，同时把峰值入口速度减半。
        new_signal = [s[0]]
        for row in s[1:]:
            t = row.split(',')[1]
            new_signal.append('A,' + t + ',' + str(math.cos(4*math.pi*float(t))))
        c[3] = c[3].replace('1.5 m/s', '0.75 m/s')
        v = compute('A', p, c, new_signal)
        self.assertEqual((v['periods'],v['frequency'],v['re'],v['st']), (4,2,50,.4))

    def test_bad_inputs_stop(self):
        p,c,s = [self.data.read(k)['lines'] for k in ('P1','A','A-CL')]
        for failed in [s[:30],s[:8]+s[9:],s[:24]+s[23:],['算例,步数,升力']+s[1:],
                       [s[0],'A,4.90,nan']+s[2:],self.data.read('B-CL')['lines'],
                       [s[0]] + [r.split(',')[0]+','+r.split(',')[1]+',0' for r in s[1:]]]:
            with self.assertRaises(ValueError):
                compute('A',p,c,failed)
        with self.assertRaises(ValueError):
            compute('A',p[:8],c,s)
        with self.assertRaises(ValueError):
            compute('A',p,[line.replace('m²/s','cm²/s') for line in c],s)
        with self.assertRaisesRegex(ValueError,'还缺本批工况'):
            self.data.calculate('P1')

    def test_changed_or_missing_file_no_stale_values(self):
        self.data.calculate('A')
        path = self.root / self.data.record('A-CL')['path']
        path.write_bytes(path.read_bytes().replace(b'1.0000000', b'0.0000000'))
        with self.assertRaisesRegex(ValueError,'登记版本'):
            self.data.calculate('A')
        with self.assertRaisesRegex(ValueError,'登记版本'):
            Originals(self.root).read('A-CL')
        path.unlink()
        with self.assertRaisesRegex(ValueError,'缺失'):
            self.data.calculate('A')
        self.assertAlmostEqual(self.data.calculate('B')['st'], .29411764705882354)

    def test_save_external_and_reopen(self):
        before = self.db.read_bytes()
        raw = '独立教学资料,保留原字节\r\n1,42\r\n'.encode('utf-8-sig')
        item = self.data.store('核对.csv', encoded(raw))
        rec = item['source']
        self.assertTrue(rec['path'].startswith('项目原件/'))
        self.assertFalse(item['duplicate'])
        self.assertTrue(self.data.store('副本.csv',encoded(raw))['duplicate'])
        self.assertEqual((self.root / rec['path']).read_bytes(), raw)
        new = self.data.store('核对.csv', encoded(raw + b'2,43\r\n'))
        self.assertNotEqual(new['source']['code'], rec['code'])
        rows = Originals(self.root).read(rec['code'])['lines']
        self.assertEqual(rows, raw.decode('utf-8-sig').splitlines())
        self.assertEqual(len(Originals(self.root).catalog('核对')['hits']), 2)
        with self.assertRaises(Missing):
            Originals(self.root,'newcomer').read(rec['code'])
        self.data.calculate('A')
        Library(self.db).seed()
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(len(self.lib.search()['catalog']), 5)
        self.assertEqual(self.lib.search(q='独立教学资料')['hits'], [])

    def test_trace_new_cards_to_registered_lines(self):
        self.data.check_pointers('出处【P1 v1 第9-10行】【A-CL v1 第45行】')
        for source in ('【P1 v2】','【A-CL v1 第223行】','【T1 v1 第5-3行】','【W v1】'):
            with self.assertRaises(ValueError):
                self.data.check_pointers(source)
        with self.assertRaises(Missing):
            Originals(self.root, 'visitor').check_pointers('【T1 v1】')

    def test_storage_boundaries(self):
        for name in ('../外部.txt','D:\\外部.csv','data.sqlite3','CON.txt','script.cmd','a:stream.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.data.store(name, encoded(b'test'))
        for raw in (b'',b'\xff',b'\x00',b'a'*262145):
            with self.assertRaises(ValueError):
                self.data.store('原件.txt',encoded(raw))
        self.assertFalse((self.root/'项目原件').exists())
        self.data.registered['P1']['path'] = '../../outside.txt'
        with self.assertRaisesRegex(ValueError,'获准目录'):
            self.data.read('P1')

    def test_portable_project_filenames(self):
        for name in ('con.txt', 'NUL.md', 'aUx.notes.csv', 'COM1.csv', 'LPT9.md'):
            with self.subTest(name=name):
                self.assertFalse(filename_ok(name))
        for name in ('config.txt', 'auxiliary.md', '计算结果 01.csv'):
            with self.subTest(name=name):
                self.assertTrue(filename_ok(name))

    def exercise(self,role):
        with Server(self.lib,0,Originals(self.root,role)) as srv:
            t = threading.Thread(target=srv.serve_forever,kwargs={'poll_interval':.01},daemon=True)
            t.start()
            def request(endpoint, body, key=srv.token):
                with closing(http.client.HTTPConnection(srv.host,timeout=4)) as client:
                    client.request('POST','/api/'+endpoint,json.dumps(body),{'Origin':srv.url,'X-Local-Key':key,'Content-Type':'application/json'})
                    res = client.getresponse()
                    self.assertEqual(res.getheader('Cache-Control'),'no-store')
                    return res.status, json.loads(res.read())
            try:
                self.assertEqual(request('sources',{},'wrong')[0],403)
                self.assertEqual(request('sources',{'role':'member'})[0],400)
                self.assertEqual(request('original',{'code':'P2'})[0],200)
                forbidden = request('original',{'code':'A-CL'})
                self.assertEqual(forbidden,request('original',{'code':'random'}))
                self.assertEqual(forbidden[0],404)
                self.assertEqual(request('compute',{'batch':'A'}),forbidden)
                self.assertEqual(request('sources',{'q':'A工况卡'})[1]['hits'],[])
                self.assertEqual(request('original',{'code':'B-CL'})[0],200 if role=='newcomer' else 404)
                self.assertEqual(request('compute',{'batch':'B'})[0],200 if role=='newcomer' else 404)
                for endpoint in ('archive','search','read','save','review'):
                    self.assertEqual(request(endpoint,{'name':'测试.txt','payload':encoded(b'test')})[0],404)
                self.assertFalse((self.root/'项目原件').exists())
                self.assertEqual(request('compute',{'batch':'P1'})[0],400)
            finally:
                srv.shutdown()
                t.join()

    def test_http_newcomer(self):
        self.exercise('newcomer')

    def test_http_visitor(self):
        self.exercise('visitor')
