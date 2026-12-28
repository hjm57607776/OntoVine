"""Private chat attachments. Only user-selected, current excerpts may enter a turn."""
import base64
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import secrets
import sqlite3
import threading

from team_memory.chat_file_text import extract, check_text
from team_memory.library import clean, terms
from team_memory.model_service import authorize, project_runtime
from team_memory.ontology import now


MAX_BYTES = 8 * 1024**2
MAX_SELECTED = 5
MAX_FILES = 50
MAX_TOTAL = 64 * 1024**2
_UNAVAILABLE = '附件或引用不可用，请检查是否已经撤回。'
_PARSE_SLOTS = threading.BoundedSemaphore(2)
_SETUP = threading.Lock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL,
    sha256 TEXT NOT NULL, created TEXT NOT NULL, count INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_owner ON files(owner);
CREATE TABLE IF NOT EXISTS excerpts (
    id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL, ref TEXT NOT NULL UNIQUE,
    location TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY(id,ordinal));
"""
_SUMMARY = re.compile(r'总结|概括|概述|摘要|主要内容|讲了什么|说了什么|汇总|梳理|列出|'
                      r'\b(?:summari[sz]e|summary|overview|outline|key points)\b', re.I)


def _digest(file, ordinal, location, text):
    # Incorporate the upload identity so re-uploading identical bytes never revives old citations.
    payload = json.dumps([file['id'], file['name'], file['sha256'], ordinal, location, text],
                         ensure_ascii=False, separators=(',', ':'))
    return sha256(payload.encode()).hexdigest()


def _citation(file, row):
    ordinal, ref, location, text = row
    if _digest(file, ordinal, location, text) != ref:
        raise ValueError(_UNAVAILABLE)
    return dict(kind='attachment', id=file['id'], name=file['name'], sha256=file['sha256'],
                title=file['name'], ref=ref, location=location, text=text, quote=text)


def _index(n, low, high):
    if type(n) is not int or not low <= n <= high:
        raise ValueError('请检查附件分页范围。')
    return n


def _rank(rows, query, phrase, summary):
    """Rank body matches, with the first row available as context for matching columns."""
    seen = set()
    context = {}
    for row in rows:
        text, location = row['text'], row['location']
        table = re.match(r'^(工作表「.+」|CSV|Word 表 \d+) 第 ', location)
        if table:
            # Excel column labels A/B/etc. are locators, not values in every row.
            if location.startswith('工作表'):
                text = re.sub(r'(?:^| \| )[A-Z]{1,3}(?:=|: )', ' ', text)
            group = table[1]
        matched = query.intersection(terms(text))
        score = len(matched) / (1 + math.log1p(len(text)) / 12)
        if phrase in clean(text):
            score += 3
        if summary and row['ordinal'] == 0:
            score += 10
        if score or summary:
            yield score, row
        elif table and context.get(group, 0) > 0:
            # A column-name-only query should recover data alongside the matching first row.
            context[group] -= 1
            yield 0.1, row
        if table and group not in seen:
            seen.add(group)
            if matched:
                context[group] = 3


class ChatFiles:
    def __init__(self, dialogue):
        self.dialogue = dialogue
        self.actor = dialogue.actor
        self.path = dialogue.lib.path.with_suffix('.chatfiles.sqlite3')
        self.writer = dialogue.runtime.writer

    @classmethod
    def for_actor(cls, path, actor):
        """Read-only lookup from already authorized history and offline audit code."""
        if not actor or not isinstance(actor, str):
            raise ValueError(_UNAVAILABLE)
        obj = cls.__new__(cls)
        obj.dialogue = None
        obj.actor = actor
        obj.path = Path(path).with_suffix('.chatfiles.sqlite3')
        obj.writer = project_runtime(path).writer
        return obj

    def _check(self):
        if self.dialogue is not None:
            if self.actor != self.dialogue.actor:
                raise PermissionError(_UNAVAILABLE)
            self.dialogue.team.member()
            authorize(self.dialogue.authorization_check)

    @contextmanager
    def _db(self, write=False):
        self._check()
        if write and self.dialogue is None:
            raise PermissionError(_UNAVAILABLE)
        # Readers must not race the very first upload between file creation and schema setup.
        with _SETUP:
            if not self.path.exists():
                if not write:
                    raise ValueError(_UNAVAILABLE)
                with closing(sqlite3.connect(self.path)) as db:
                    db.executescript(_SCHEMA)
        with closing(sqlite3.connect(self.path, timeout=12)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db
            self._check()

    def _file(self, db, id):
        if not isinstance(id, str) or not re.fullmatch('[a-f0-9]{32}', id):
            raise ValueError(_UNAVAILABLE)
        row = db.execute('SELECT id,name,size,sha256,created,count FROM files WHERE owner=? AND id=?',
                         (self.actor, id)).fetchone()
        if row is None:
            raise ValueError(_UNAVAILABLE)
        return dict(row)

    def _quota(self, db, size):
        count, total = db.execute('SELECT count(*),coalesce(sum(size),0) FROM files WHERE owner=?',
                                  (self.actor,)).fetchone()
        if count >= MAX_FILES or total + size > MAX_TOTAL:
            raise ValueError('个人附件最多 50 份、共 64 MiB，请先撤回不再需要的附件。')

    def upload(self, name, content):
        self._check()
        if self.dialogue is None:
            raise PermissionError(_UNAVAILABLE)
        if (not isinstance(name, str) or len(name) > 128 or name != name.strip()
                or not re.fullmatch(r'[^.\\/:*?"<>|\x00-\x1f][^\\/:*?"<>|\x00-\x1f]*\.(pdf|docx|xlsx|csv|txt|md)', name, re.I)):
            raise ValueError('请使用不含路径的 PDF、DOCX、XLSX、CSV、TXT 或 MD 文件名。')
        check_text(name)
        if not isinstance(content, str) or not 0 < len(content) <= ((MAX_BYTES+2)//3)*4:
            raise ValueError('请上传不超过 8 MiB 的非空附件。')
        if not _PARSE_SLOTS.acquire(blocking=False):
            raise ValueError('正在解析其他附件，请稍后再试。')
        try:
            try:
                raw = base64.b64decode(content, validate=True)
            except ValueError:
                raise ValueError('请重新选择完整的附件。') from None
            if not 0 < len(raw) <= MAX_BYTES:
                raise ValueError('请上传不超过 8 MiB 的非空附件。')
            if self.path.exists():
                with self._db() as db:
                    self._quota(db, len(raw))
            excerpts = extract(name.rsplit('.', 1)[1].lower(), raw)
        finally:
            _PARSE_SLOTS.release()
        file = dict(id=secrets.token_hex(16), name=name, size=len(raw), sha256=sha256(raw).hexdigest(),
                    created=now(), count=len(excerpts))
        with self.writer, self._db(write=True) as db:
            key = self.dialogue.key
            if key and (key in name or any(key in loc or key in text for loc, text in excerpts)):
                raise ValueError('请先移除附件中的连接凭据。')
            self._quota(db, file['size'])
            db.execute('INSERT INTO files VALUES (:id,:owner,:name,:size,:sha256,:created,:count)',
                       dict(file, owner=self.actor))
            db.executemany('INSERT INTO excerpts VALUES (?,?,?,?,?)',
                           ((file['id'], i, _digest(file, i, loc, text), loc, text)
                            for i, (loc, text) in enumerate(excerpts)))
        return dict(file=file)

    def list(self):
        self._check()
        if not self.path.exists():
            return dict(files=[])
        with self._db() as db:
            rows = db.execute('SELECT id,name,size,sha256,created,count FROM files '
                              'WHERE owner=? ORDER BY rowid DESC', (self.actor,))
            return dict(files=[dict(r) for r in rows])

    def remove(self, id):
        with self.writer, self._db(write=True) as db:
            self._file(db, id)
            db.execute('DELETE FROM files WHERE owner=? AND id=?', (self.actor, id))
        return dict(ok=True)

    @staticmethod
    def _by_ref(db, file, ref):
        if not isinstance(ref, str) or not re.fullmatch('[a-f0-9]{64}', ref):
            raise ValueError(_UNAVAILABLE)
        row = db.execute('SELECT ordinal,ref,location,text FROM excerpts WHERE id=? AND ref=?',
                         (file['id'], ref)).fetchone()
        if row is None:
            raise ValueError(_UNAVAILABLE)
        return row

    def read(self, id, ref):
        with self._db() as db:
            file = self._file(db, id)
            return _citation(file, self._by_ref(db, file, ref))

    def valid(self, refs):
        self._check()
        if not isinstance(refs, (list, tuple)):
            return False
        if not refs:
            return True
        try:
            with self._db() as db:
                for item in refs:
                    if not isinstance(item, dict):
                        return False
                    file = self._file(db, item.get('id'))
                    citation = _citation(file, self._by_ref(db, file, item.get('ref')))
                    if any(item[k] != citation[k] for k in citation.keys() & item.keys()):
                        return False
            return True
        except ValueError:
            return False

    def preview(self, id, ref=None, offset=0, limit=6):
        with self._db() as db:
            file = self._file(db, id)
            limit = _index(limit, 1, 20)
            if ref is not None:
                row = self._by_ref(db, file, ref)
                rows, offset = [row], row['ordinal']
            else:
                _index(offset, 0, file['count']-1)
                rows = db.execute('SELECT ordinal,ref,location,text FROM excerpts '
                                  'WHERE id=? AND ordinal>=? ORDER BY ordinal LIMIT ?', (id, offset, limit))
            return dict(file=file, excerpts=[_citation(file, row) for row in rows],
                        offset=offset, total=file['count'])

    def search(self, ids, question, limit=8):
        self._check()
        if (not isinstance(ids, list) or len(ids) > MAX_SELECTED or not all(isinstance(i, str) for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('请选择最多 5 个不同的附件。')
        _index(limit, 1, 20)
        if not isinstance(question, str) or not question.strip() or len(question) > 1400:
            raise ValueError('请填写要在附件中查找的问题。')
        if not ids:
            return []
        query = set(terms(question))
        phrase = clean(question.strip())
        summary = _SUMMARY.search(question)
        ranked = []
        with self._db() as db:
            files = [self._file(db, id) for id in ids]
            for file in files:
                rows = db.execute('SELECT ordinal,ref,location,text FROM excerpts WHERE id=? ORDER BY ordinal',
                                  (file['id'],)).fetchall()
                if len(rows) != file['count']:
                    raise ValueError(_UNAVAILABLE)
                ranked.extend((score, file, row) for score, row in _rank(rows, query, phrase, summary))
        ranked.sort(key=lambda it: -it[0])
        self._check()
        return [_citation(file, row) for _, file, row in ranked[:limit]]

    def route(self, action, data):
        routes = {'upload': self.upload, 'list': self.list, 'preview': self.preview, 'remove': self.remove}
        if not isinstance(data, dict):
            raise ValueError('请核对附件参数。')
        if action == 'search' and data.keys() == {'ids', 'question'}:
            return dict(excerpts=self.search(**data))
        if action not in routes:
            raise ValueError('未知的附件操作。')
        try:
            return routes[action](**data)
        except TypeError:
            raise ValueError('请核对附件参数。') from None
