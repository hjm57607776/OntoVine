from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import sqlite3
from team_memory.library import Library, FIELDS, Missing

class TestKnowledge(TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo=Library(Path(directory.name)/'knowledge.db')
        self.repo.seed()
        self.card=dict(kind='经验',title='采样核查',topic='流体仿真',tags='采样频率',
                       rule='先查记录时钟。',scope='准备计算前',limits='时间失效时暂停',source='试验组笔记 12345')
    def test_only_cards(self):
        self.repo.seed()
        self.assertEqual(len(self.repo.search()['hits']),3)
        self.assertEqual(len(self.repo.search(area='pending')['hits']),2)
        self.assertFalse(self.repo.search(kind='经验')['hits'])
        with self.repo.connect() as db:
            with self.assertRaises(sqlite3.OperationalError): db.execute('DELETE FROM cards')
            self.assertFalse(db.execute("select name from sqlite_master where name in ('observations','revisions','passages','documents')").fetchall())
            self.assertEqual(db.execute('pragma integrity_check').fetchone()[0],'ok')
    def test_retrieval(self):
        for q,k in [('入口平均速度','K001'),('Re','K001'),('St','K002'),('网格收敛','K003'),('k002','K002')]:
            self.assertEqual(self.repo.search(q)['hits'][0]['code'],k)
        self.assertFalse(self.repo.search('不存在的超导电极')['hits'])
        self.assertFalse(self.repo.search('NASA')['hits'])
        self.assertEqual(len(self.repo.search(topic='数值验证')['hits']),1)
        self.assertFalse(self.repo.search('壁面效应')['hits'])
        self.assertEqual(self.repo.search('壁面效应',area='pending')['hits'][0]['code'],'E005')
    def test_no_raw_records(self):
        for data in [dict(self.card,raw=b'csv'),dict(self.card,kind='数据'),dict(self.card,rule='A,1,2\nA,2,3'),dict(self.card,source='')]:
            with self.assertRaises(ValueError): self.repo.save(data)
        self.assertEqual(len(self.repo.search()['catalog']),5)
    def test_versions(self):
        code=self.repo.save(self.card)['code']
        self.assertTrue(self.repo.save(self.card)['duplicate'])
        self.assertEqual(self.repo.search('时钟')['hits'],[])
        self.repo.review(code,1,'确认')
        self.assertEqual(Library(self.repo.path).search('时钟')['hits'][0]['code'],code)
        with self.assertRaises(ValueError):self.repo.save(self.card,code,1)
        self.repo.save(dict(self.card,rule='保留时间标签'),code,2)
        self.assertFalse(self.repo.search('时钟')['hits'])
        self.assertFalse(self.repo.search('时钟',area='pending')['hits'])
        self.assertEqual(self.repo.read(code,1)['rule'],self.card['rule'])
        self.assertEqual(self.repo.read(code)['state'],'待复核')
        self.repo.review(code,3,'确认')
        self.repo.review(code,4,'停用')
        self.assertFalse(self.repo.search(code)['hits'])
        self.assertEqual(len(self.repo.search(code,area='off')['hits']),1)
        with self.assertRaises(Missing):self.repo.read(code,9)
    def test_rollback(self):
        with self.repo.connect(True) as db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON versions BEGIN SELECT raise(abort,'test'); END;")
        with self.assertRaises(sqlite3.IntegrityError): self.repo.save(self.card)
        with self.assertRaises(sqlite3.IntegrityError): self.repo.review('K001',1,'停用')
        self.assertEqual(len(self.repo.search()['catalog']),5)
        self.assertEqual(self.repo.search('雷诺数')['hits'][0]['code'],'K001')
