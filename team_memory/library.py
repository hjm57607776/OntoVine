"""单人原型。数据库只收结构化知识、方法、出处指针与版本。"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib, json, re, sqlite3, unicodedata
from team_memory import retrieval

BASE = Path(__file__).resolve().parents[1]
DB = BASE/'data'/'materials.sqlite3'
FIELDS = {'kind':8,'title':80,'topic':60,'tags':120,'rule':500,'scope':320,'limits':320,'source':300}
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards(
 id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, kind TEXT NOT NULL CHECK(kind IN ('知识','经验')));
CREATE TABLE IF NOT EXISTS versions(
 id INTEGER PRIMARY KEY, card INTEGER NOT NULL REFERENCES cards(id), version INTEGER NOT NULL,
 title TEXT NOT NULL,topic TEXT NOT NULL,tags TEXT NOT NULL,rule TEXT NOT NULL,
 scope TEXT NOT NULL,limits TEXT NOT NULL,source TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('文献整理','待复核','本机确认','已停用')),
 saved TEXT NOT NULL, fingerprint TEXT NOT NULL, UNIQUE(card,version));
CREATE INDEX IF NOT EXISTS by_fingerprint ON versions(fingerprint);
CREATE VIEW IF NOT EXISTS current_cards AS
 SELECT c.code,c.kind,v.* FROM versions v JOIN cards c ON c.id=v.card
 WHERE version=(SELECT max(old.version) FROM versions old WHERE old.card=v.card);
CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(title,tags,rule,scope,limits,tokenize='unicode61');
"""
class Missing(ValueError): pass

def clean(s):
    return unicodedata.normalize('NFKC',s).lower()

def terms(s):
    for part in re.findall(r'[㐀-鿿]+|[a-z0-9α-ω]+',clean(s)):
        if '㐀'<=part[0]<='鿿' and len(part)>1:
            yield from (part[i:i+2] for i in range(len(part)-1))
        else: yield part

def field(v,n):
    if not isinstance(v,str) or not v.strip() or len(v.strip())>n:
        raise ValueError(f'请填写完整的文字内容，每项不得超过对应长度（当前上限 {n} 字）')
    if any(ord(c)<32 and c not in '\n\r\t' for c in v):
        raise ValueError('内容中有无法识别的字符')
    lines=v.strip().splitlines()
    if len(lines)>7 or sum(bool(re.match(r'^\s*(?:[^,，;\t ]+[,，;\t])?\s*[-+]?\d*\.?\d+\s*[,，;\t ]\s*[-+]?\d',t)) for t in lines)>=2:
        raise ValueError('请提炼成知识或方法，原始数据表应保留在库外')
    return v.strip()

def validate(data):
    if not isinstance(data,dict) or data.keys()!=FIELDS.keys():raise ValueError('只接受完整的知识或经验条目')
    card={k:field(data[k],n) for k,n in FIELDS.items()}
    if card['kind'] not in ('知识','经验'): raise ValueError('请选择知识或经验')
    return card

def store_revision(db,card_id,version,data,state):
    digest=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    args=[data[k] for k in FIELDS if k!='kind']
    rid=db.execute('''INSERT INTO versions(card,version,title,topic,tags,rule,scope,limits,source,state,saved,fingerprint)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',(card_id,version,*args,state,datetime.now(timezone.utc).isoformat(timespec='seconds'),digest)).lastrowid
    if state!='已停用':
        columns=(data['title'],data['tags']+' '+data['topic'],data['rule'],data['scope'],data['limits'])
        db.execute('INSERT INTO lookup(rowid,title,tags,rule,scope,limits) VALUES(?,?,?,?,?,?)',
                   (rid,*[' '.join(terms(x)) for x in columns]))

def current(db,code):
    row=db.execute('SELECT * FROM current_cards WHERE code=?',(code,)).fetchone()
    if not row: raise Missing('找不到这个条目')
    return row

class Library:
    def __init__(self,path=DB):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect(True) as db:
            version=db.execute('pragma user_version').fetchone()[0]
            if version not in (0,2):
                raise ValueError('请检查资料库版本')
            db.executescript(SCHEMA)
            if not version: db.execute('PRAGMA user_version=2')

    @contextmanager
    def connect(self,write=False):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        if not write: db.execute('PRAGMA query_only=ON')
        try:
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
        finally: db.close()

    def seed(self):
        from team_memory.examples import EXAMPLES
        with self.connect(True) as db:
            for code,state,fields in EXAMPLES:
                if db.execute('SELECT 1 FROM cards WHERE code=?',(code,)).fetchone():continue
                data=validate(dict(zip(FIELDS,fields,strict=True)))
                cid=db.execute('INSERT INTO cards(code,kind) VALUES(?,?)',(code,data['kind'])).lastrowid
                store_revision(db,cid,1,data,state)

    def save(self,data,code='',expected=0):
        data=validate(data)
        with self.connect(True) as db:
            prev=current(db,code) if code else None
            if prev and (prev['kind']!=data['kind'] or prev['version']!=expected):
                raise ValueError('类型不符或条目已经更新，请刷新后再编辑')
            digest=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            same=db.execute("SELECT code,version,state FROM current_cards WHERE fingerprint=?",(digest,)).fetchone()
            if same:return dict(same,duplicate=True)
            if prev:
                cid=prev['card'];version=expected+1
                db.execute('DELETE FROM lookup WHERE rowid=?',(prev['id'],))
            else:
                cid=db.execute('SELECT coalesce(max(id),0)+1 FROM cards').fetchone()[0]
                code=('K' if data['kind']=='知识' else 'E')+f'{cid:03}'
                db.execute('INSERT INTO cards(id,code,kind) VALUES(?,?,?)',(cid,code,data['kind']))
                version=1
            store_revision(db,cid,version,data,'待复核')
            return dict(code=code,version=version,state='待复核',duplicate=False)

    def review(self,code,expected,action):
        with self.connect(True) as db:
            prev=current(db,code)
            if prev['version']!=expected:raise ValueError('条目已更新，请刷新后复核')
            if action=='确认' and prev['state']=='待复核':state='本机确认'
            elif action=='停用' and prev['state']!='已停用':state='已停用'
            else: raise ValueError('当前状态不支持该操作')
            data={k:prev[k] for k in FIELDS}
            db.execute('DELETE FROM lookup WHERE rowid=?',(prev['id'],))
            store_revision(db,prev['card'],expected+1,data,state)
            return dict(code=code,version=expected+1,state=state)

    def read(self,code,version=None):
        with self.connect() as db:
            last=current(db,code)
            if version is None: row=last
            else:
                row=db.execute('SELECT c.code,c.kind,v.* FROM cards c JOIN versions v ON v.card=c.id WHERE c.code=? AND v.version=?',(code,version)).fetchone()
                if not row:raise Missing('版本不存在')
            return dict(row,latest=last['version'])

    def search(self,q='',kind='',topic='',area='main',mode='hybrid'):
        q=field(q,180) if q else ''
        areas={'main':("文献整理","本机确认"),'pending':("待复核",),'off':("已停用",)}
        if area not in areas: raise ValueError('选择的范围不存在')
        with self.connect() as db:
            catalog=[dict(r) for r in db.execute('SELECT code,topic,kind,state FROM current_cards')]
            args=list(areas[area])
            where=['v.state IN ('+','.join('?' for _ in args)+')']
            for k,v in [('kind',kind),('topic',topic)]:
                if v:where.append('v.'+k+'=?');args.append(field(v,60))
            pool=[]
            if area!='main':mode='lexical'
            if q and mode!='lexical' and not retrieval.exact(q):
                pool=[dict(r) for r in db.execute('SELECT v.* FROM current_cards v WHERE '+' AND '.join(where)+' ORDER BY v.card',args)]
            join='';order='v.card'
            if q:
                if retrieval.exact(q):
                    where.append('v.code=?');args.append(q.upper())
                elif area=='off' or len(q)==1 and '㐀'<=q<='鿿':
                    where.append("instr(lower(v.title||' '||v.tags||' '||v.rule||' '||v.scope||' '||v.limits||' '||v.topic),lower(?))>0")
                    args.append(q)
                else:
                    keys=list(dict.fromkeys(terms(q)))[:96]
                    if not keys:return dict(hits=[],catalog=catalog)
                    join=' JOIN lookup ON lookup.rowid=v.id '
                    where.append('lookup MATCH ?')
                    args.append(' OR '.join('"'+k+'"' for k in keys))
                    order='bm25(lookup,5.0,3.0,2.0,1.0,1.0),v.card'
            sql='SELECT v.* FROM current_cards v '+join+' WHERE '+' AND '.join(where)+' ORDER BY '+order
            hits=[dict(r) for r in db.execute(sql,args)]
            return dict(retrieval.combine(q,pool,hits,'card',mode),catalog=catalog)
