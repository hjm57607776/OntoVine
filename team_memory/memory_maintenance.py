"""Session-scoped background work on the authorized team store.

The append-only Journal and the topic registry own the durable backlog. This
sidecar stores only fingerprints and attempt states. A missed wake or crash
before dispatch is recoverable by reconciling the backlog. An uncertain model
request is held for explicit retry. Neither the timer nor a connection grant
survives service shutdown.
"""
from contextlib import closing, contextmanager
from datetime import date
from itertools import zip_longest
from pathlib import Path
import re
import sqlite3
import threading
import time
from uuid import uuid4

from team_memory.memory_observations import Journal, fingerprint, identity, source_parts


INTERVAL = 60
BATCH = 3
LEASE = 300  # Longer than the two local adapter timeouts and one model request.
_UNTIL = re.compile(
    r"(?:有效(?:期|期限)?(?:截至|截止(?:至|到)?|至|到)|valid\s+(?:until|through))"
    r"\s*[：:]?\s*(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})(?!\d)", re.I)


def _day(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


_AMBIGUOUS = re.compile(r"并非|不是|不再|取消|延长|延期|旧版|例如|假如|[?？]|\b(?:not|old|formerly|example|extended|cancelled|if)\b", re.I)

def _validity(row):
    """Bound expiry to the actual assertion. A date in a neighbouring example is not a deadline."""
    meta = row.get("metadata") or {}
    dates = set()
    uncertain = False
    for name in ("valid_until", "expires", "expires_at"):
        if meta.get(name) is not None:
            value = _day(meta[name])
            if value: dates.add(value)
            else: uncertain = True
    for part in (row, *row.get("limits", [])):
        for ref in part["refs"]:
            quote = ref["摘句"]
            for match in _UNTIL.finditer(quote):
                if match[0] not in part["claim"] or _AMBIGUOUS.search(part["claim"]) or _AMBIGUOUS.search(quote):
                    uncertain = True
                    continue
                try:
                    dates.add(date(*map(int, match.groups())))
                except ValueError:
                    uncertain = True
    if uncertain or len(dates)>1:
        return None, True
    return (dates.pop() if dates else None), False


def stale_records(rows, journal=None, *, today=None):
    """Return local, permission-filtered flags. No retraction or model call.

    A date of issue, a higher edition, or a model's suggestion alone cannot
    retire a claim. A document being superseded does not settle each rule.
    """
    today = today or date.today()
    if isinstance(today, str):
        today = date.fromisoformat(today)
    rows = list(rows)
    live = identity(rows)
    state = journal.backlog(rows) if journal and journal.path.exists() else {}
    replaced = set()
    for row in rows:
        meta = row.get("metadata") or {}
        older = meta.get("supersedes")
        if meta.get("status") == "published" and meta.get("family") and isinstance(older, (list,tuple)):
            replaced.update((meta["family"], doc) for doc in older if isinstance(doc, str) and doc)
    flags = []
    for key, row in live.items():
        meta = row.get("metadata") or {}
        until, uncertain = _validity(row)
        if meta.get("status") == "withdrawn":
            kind, reason = "withdrawn", "来源已标注撤回，只供历史回查。"
        elif meta.get("status") == "expired" or until and until < today:
            kind, reason = "expired", f"有效期已于 {until} 结束。" if until else "来源已标注到期。"
        elif key in state.get("retired", ()):
            kind, reason = "replaced", "已复核替代或终止依据，只供历史回查。"
        elif key in state.get("dependency", ()):
            kind, reason = "dependency", "归纳依赖已变化，须按当前可读原文重新核对。"
        elif key in state.get("contested", ()):
            kind, reason = "conflict", "存在待核的变更或终止提案，原判断尚未改动。"
        elif uncertain:
            kind, reason = "validity_check", "有效期有歧义，须核对所指对象、原文及后续修订。"
        elif (meta.get("family"), meta.get("doc")) in replaced:
            kind, reason = "superseded", "同系列发布材料列出本版为被替代文档，须逐条核对适用范围。"
        else:
            continue
        refs = [{k:r[k] for k in ("材料编号","版本","位置","摘句") if k in r}
                for part in source_parts(row) for r in part["refs"]]
        flags.append(dict(id=row["id"], version=row["version"], claim=row["claim"], refs=refs,
                          kind=kind, reason=reason, blocked=kind in ("expired","withdrawn","replaced","dependency")))
    return flags


class Maintenance:
    """Host supplies reader() and model(kind, system, payload). No client I/O here."""
    def __init__(self, path, reader, model=None, *, connection=None):
        path = Path(path)
        self.path = path.with_suffix(".team-maintenance.sqlite3")
        self.journal = Journal(path.with_suffix(".team-observations.sqlite3"))
        self.topic_path = path.with_suffix(".team-topics.sqlite3")
        self.reader, self.model = reader, model
        self.connection = connection or (lambda: model)
        self._control = threading.Lock()
        self._session = None
        self._signal = threading.Event()
        self._thread = None
        self._error = False

    @property
    def topics(self):
        from team_memory.memory_topics import Topics
        return Topics(self.topic_path)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=6)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS attempt(
                seq INTEGER PRIMARY KEY, job TEXT NOT NULL, kind TEXT NOT NULL,
                owner TEXT NOT NULL, state TEXT NOT NULL, deadline REAL,
                at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_job ON attempt(job,seq)")
            db.execute("BEGIN IMMEDIATE")
            # If dispatch may already have happened, never retry on a timer.
            db.execute("""UPDATE attempt SET state=CASE state WHEN 'sent' THEN 'failed' ELSE 'cancelled' END,
                          deadline=NULL WHERE deadline IS NOT NULL AND deadline<=?""", (time.time(),))
            yield db

    def _pending(self, snapshot):
        topics = self.topics.pending(self.reader) if self.topic_path.is_file() else []
        events = [("consolidate", key, fingerprint(["consolidate", key]))
                  for key in snapshot["queued"]]
        refreshes = [("topic_refresh", t["id"], fingerprint(["topic_refresh",t["id"],t["fingerprint"]]))
                     for t in topics]
        # Give topics a turn even during a sustained stream of new judgments.
        return [item for pair in zip_longest(events, refreshes) for item in pair if item]

    @staticmethod
    def _latest(db, job):
        row = db.execute("SELECT state FROM attempt WHERE job=? ORDER BY seq DESC LIMIT 1", (job,)).fetchone()
        return row[0] if row else None

    def status(self):
        rows = list(self.reader())
        scope = fingerprint(rows)
        snapshot = self.journal.backlog(rows)
        pending = self._pending(snapshot)
        stale = stale_records(rows, self.journal)
        readable = {fingerprint(["consolidate",k]) for k in identity(rows)}
        if self.topic_path.is_file():
            readable.update(fingerprint(["topic_refresh",t["id"],t["fingerprint"]])
                            for t in self.topics.pending(self.reader, all_current=True))
        with self._db() as db:
            failed = sum(self._latest(db, job) == "failed" for _,_,job in pending)
            active = db.execute("SELECT job FROM attempt WHERE deadline IS NOT NULL").fetchone()
            history = [dict(kind=kind,state=state,at=at+"Z") for job,kind,state,at in db.execute(
                "SELECT job,kind,state,replace(at,' ','T') FROM attempt ORDER BY seq DESC LIMIT 30")
                if job in readable]
        if scope != fingerprint(list(self.reader())):
            raise PermissionError("资料范围已变化")
        return dict(initialized=snapshot["initialized"], connected=self.connection() is not None,
                    enabled=self.enabled, running=bool(active and active[0] in readable),
                    queued=len(snapshot["queued"]), review=len(snapshot["review"]),
                    topics=sum(kind == "topic_refresh" for kind,_,_ in pending),
                    failed=failed, stale=stale, history=history, interval=INTERVAL, limit=BATCH,
                    notice="上轮维护未完成，将在下次检查时核对队列。" if self._error else "")

    def _claim(self, pending, retry):
        with self._db() as db:
            if db.execute("SELECT 1 FROM attempt WHERE deadline IS NOT NULL").fetchone():
                return None
            for kind, key, job in pending:
                if (self._latest(db,job) == "failed") != retry:
                    continue
                owner = uuid4().hex
                db.execute("""INSERT INTO attempt(job,kind,owner,state,deadline)
                              VALUES(?,?,?,'running',?)""", (job,kind,owner,time.time()+LEASE))
                return kind,key,job,owner

    def _work(self, item, guard):
        kind, key, job, owner = item
        def read():
            guard()
            return list(self.reader())

        def send(system, payload):
            guard()
            with self._db() as db:
                changed = db.execute("""UPDATE attempt SET state='sent'
                    WHERE owner=? AND state='running' AND deadline IS NOT NULL""", (owner,))
                if changed.rowcount != 1:
                    raise PermissionError("本轮维护已结束或已发送")
            guard()
            reply = self.model(kind, system, payload)
            guard()
            return reply

        state = "failed"
        try:
            if kind == "consolidate":
                result = self.journal.next(read, send, key=key)
            else:
                # An edited topic must enter as a new job with its own fingerprint.
                task = next((t for t in self.topics.pending(read) if t["id"] == key), None)
                if not task or fingerprint([kind,key,task["fingerprint"]]) != job:
                    result = dict(state="skipped")
                else:
                    result = self.topics.refresh(read, key, send, expected=task["fingerprint"])
            state = result["state"]
        except PermissionError:
            state = "cancelled"
        except Exception:
            # The host's protected session log contains the diagnostic. Never
            # return provider error strings, source text or prompts in status.
            state = "failed"
        finally:
            with self._db() as db:
                db.execute("""UPDATE attempt SET state=?,deadline=NULL,at=CURRENT_TIMESTAMP
                              WHERE owner=? AND deadline IS NOT NULL""", (state,owner))
        return dict(kind=kind, state=state)

    def run(self, *, limit=BATCH, retry=False, _session=None):
        """Reconcile and process a bounded round. Retry handles failed jobs only."""
        if type(limit) is not int or not 1 <= limit <= BATCH or type(retry) is not bool:
            raise ValueError("每轮维护最多处理三项")
        grant = self.connection()
        if grant is None or self.model is None:
            raise ValueError("请先连接模型并确认允许本次维护")
        def guard():
            if self.connection() is not grant or (_session is not None and self._session is not _session):
                raise PermissionError("连接或维护授权已变化")

        guard()
        rows = list(self.reader())
        self.journal.reserve(rows)
        pending = self._pending(self.journal.backlog(rows))
        results = []
        while pending and len(results) < limit:
            guard()
            item = self._claim(pending, retry)
            if not item:
                break
            pending = [task for task in pending if task[2] != item[2]]
            results.append(self._work(item, guard))
        return dict(processed=len(results), results=results)

    @property
    def enabled(self):
        session = self._session
        return session is not None and self.connection() is session[0]

    def wake(self):
        if self.enabled:
            self._signal.set()

    def stop(self):
        with self._control:
            self._session = None
            self._signal.set()
            return self._thread

    def start(self):
        grant = self.connection()
        if grant is None or self.model is None:
            raise ValueError("本次服务还没有已授权连接")
        self.journal.reserve(list(self.reader()))
        with self._control:
            if self.enabled:
                return
            self._signal.set()
            signal = self._signal = threading.Event()
            session = self._session = (grant, signal)

            def loop():
                while self._session is session and self.enabled:
                    signal.clear()
                    try:
                        self.run(_session=session)
                        self._error = False
                    except Exception:
                        self._error = True
                    signal.wait(INTERVAL)
                with self._control:
                    if self._session is session:
                        self._session = None

            self._thread = threading.Thread(target=loop, name="team-maintenance", daemon=True)
            self._thread.start()
