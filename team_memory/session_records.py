"""Local session capture. No network, knowledge publication or model invocation here."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from cookbook_transcript import compact_events, render_text

# Event names and result references distinguish the three tool families in the Cookbook.
_TOOLS = {
    "builtin": ("agent.tool_use", "agent.tool_result", "tool_use_id"),
    "custom": ("agent.custom_tool_use", "user.custom_tool_result", "custom_tool_use_id"),
    "mcp": ("agent.mcp_tool_use", "agent.mcp_tool_result", "mcp_tool_use_id"),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY, title TEXT, agent TEXT, model TEXT, status TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS threads(
    session TEXT NOT NULL REFERENCES sessions(id), id TEXT NOT NULL,
    parent TEXT, agent TEXT NOT NULL, PRIMARY KEY(session,id));
CREATE TABLE IF NOT EXISTS events(
    seq INTEGER PRIMARY KEY, session TEXT NOT NULL, thread TEXT NOT NULL,
    body TEXT NOT NULL, FOREIGN KEY(session,thread) REFERENCES threads(session,id));
CREATE INDEX IF NOT EXISTS event_order ON events(session,seq);
"""
_HIDDEN = "[已隐藏]"
_SECRET = re.compile(r"(?i)^(?:api[-_ ]?key|authorization|proxy-authorization|x-api-key|password|passwd|cookie|set-cookie|credentials?|secret|access[-_ ]?token|token|refresh[-_ ]?token|private[-_ ]?key|client_secret|密钥|密码|口令|凭据)$")
_KEY = re.compile(r"(?i)(?:\bsk-[a-z0-9_-]{8,}|\bbearer\s+[^\s,;\"']+|(?:api[_-]?key|password|access_token|密钥|密码)\s*[:=]\s*[^\s,;\"']+)")
_PRIVATE = {"reasoning_content", "chain_of_thought", "thinking", "redacted_thinking", "reasoning"}


def _clean(value):
    """Only log data returned by the host. Never request reasoning, secrets or binary attachments."""
    if isinstance(value, dict):
        if value.get("type") in ("thinking", "redacted_thinking", "reasoning"):
            return _HIDDEN
        return {str(k): _HIDDEN if _SECRET.fullmatch(str(k)) else _clean(v)
                for k, v in value.items() if str(k).lower() not in _PRIVATE}
    if isinstance(value, (list, tuple)):
        return [_clean(i) for i in value]
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": len(value), "sha256": sha256(value).hexdigest()}
    if isinstance(value, str):
        return _KEY.sub(_HIDDEN, value)
    if value is None or isinstance(value, (bool, float, int)):
        return value
    return _clean(str(value)) if isinstance(value, Path) else "[unsupported data]"


def _text(value):
    data = _clean(value)
    return [{"type": "text", "text": data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)}]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _id(prefix):
    return prefix + "_" + uuid4().hex


class SessionRecords:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def _setup(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            try:
                os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            except FileExistsError:
                pass
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def turn(self, session, *, agent_name, model, title=""):
        if not session or not isinstance(session, str) or session != _clean(session):
            raise ValueError("Invalid session ID")
        self._setup()
        now = _now()
        with self._db() as db:
            db.execute("""INSERT INTO sessions VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET status='running',updated=excluded.updated""",
                       (session, _clean(title), _clean(agent_name), _clean(model), "running", now, now))
            db.execute("INSERT OR IGNORE INTO threads VALUES(?,?,?,?)",
                       (session, "primary", None, _clean(agent_name)))
        rec = Thread(self, session, "primary", _id("turn"))
        status = "idle"
        try:
            yield rec
        except BaseException as exc:
            status = "error"
            rec.event("session.error", error={"type": type(exc).__name__, "message": str(exc)})
            raise
        finally:
            with self._db() as db:
                db.execute("UPDATE sessions SET updated=?,status=? WHERE id=?", (_now(), status, session))

    def export(self, session, *, compact=True):
        if not self.path.is_file():
            raise KeyError("Session not found")
        with self._db() as db:
            db.execute("BEGIN")
            meta = db.execute("SELECT * FROM sessions WHERE id=?", (session,)).fetchone()
            if not meta:
                raise KeyError("Session not found")
            threads = {r["id"]: dict(id=r["id"], parent_thread_id=r["parent"],
                                      agent_name=r["agent"], events=[])
                       for r in db.execute("SELECT * FROM threads WHERE session=? ORDER BY rowid", (session,))}
            for ev in db.execute("SELECT thread,body FROM events WHERE session=? ORDER BY seq", (session,)):
                threads[ev["thread"]]["events"].append(json.loads(ev["body"]))
        if compact:
            for thread in threads.values():
                thread["events"] = compact_events(thread["events"])
        return dict(log_format="managed_agents_export",
                    session=dict(id=session, title=meta["title"], status=meta["status"],
                                 created_at=meta["created"], updated_at=meta["updated"]),
                    agent=dict(name=meta["agent"], model=meta["model"]), threads=list(threads.values()))

    def save(self, session, folder):
        """Export a consistent snapshot into a NEW directory, with no implicit public URL."""
        full = self.export(session, compact=False)
        path = Path(folder)
        path.mkdir(parents=True, mode=0o700, exist_ok=False)
        def put(name, value):
            with (path / name).open("x", encoding="utf-8", newline="\n") as f:
                f.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)+"\n")
        put("session_export.json", full)
        put("threads.json", [{k:v for k,v in t.items() if k != "events"} for t in full["threads"]])
        prompts = {}
        for t in full["threads"]:
            for e in t["events"]:
                if e["type"] == "local.model_request" and e.get("instructions"):
                    prompts.setdefault(t["id"], {})[e["turn_id"]] = e["instructions"]
        if prompts:
            put("thread_prompts.json", prompts)
        for thread in full["threads"]:
            thread["events"] = compact_events(thread["events"])
        put("transcript.txt", render_text(full))
        return path


class Thread:
    def __init__(self, records, session, thread, turn):
        self.records, self.session, self.thread_id, self.turn_id = records, session, thread, turn

    def _insert(self, db, kind, fields):
        if "thinking" in kind or "reasoning" in kind:
            raise ValueError("Private reasoning is not a session input")
        ev = _clean(fields)
        ev.update(type=kind, id=_id("evt"), turn_id=self.turn_id, created_at=_now())
        db.execute("INSERT INTO events(session,thread,body) VALUES(?,?,?)",
                   (self.session, self.thread_id, json.dumps(ev, ensure_ascii=False)))
        return ev["id"]

    def event(self, kind, /, **fields):
        with self.records._db() as db:
            return self._insert(db, kind, fields)

    def user(self, text):
        return self.event("user.message", content=_text(text))

    def message(self, text, *, model_output=None):
        return self.event("agent.message", content=_text(text), model_output=model_output)

    def usage(self, usage):
        return self.event("local.usage", usage=usage)

    def child(self, name):
        tid = _id("thread")
        with self.records._db() as db:
            db.execute("INSERT INTO threads VALUES(?,?,?,?)", (self.session, tid, self.thread_id, _clean(name)))
            self._insert(db, "session.thread_created", dict(session_thread_id=tid, agent_name=name))
        return Thread(self.records, self.session, tid, self.turn_id)

    def send(self, target, text):
        if self.records is not target.records or self.session != target.session:
            raise ValueError("Cannot relay across sessions")
        with self.records._db() as db:
            content = _text(text)
            self._insert(db, "agent.thread_message_sent", dict(to_session_thread_id=target.thread_id, content=content))
            target._insert(db, "agent.thread_message_received", dict(from_session_thread_id=self.thread_id, content=content))

    @contextmanager
    def tool(self, name, inputs, *, family="builtin", server=None):
        use, result, ref = _TOOLS[family]
        extra = {"mcp_server_name": server} if family == "mcp" and server else {}
        call_id = self.event(use, name=name, input=inputs, **extra)
        item = ToolCall(self, call_id, result, ref)
        try:
            yield item
        except BaseException as exc:
            if not item.finished:
                item.result(str(exc), is_error=True)
            raise
        if not item.finished:
            item.result("Tool exited without a recorded result", is_error=True)

    def call(self, name, inputs, operation, *, family="builtin", server=None):
        with self.tool(name, inputs, family=family, server=server) as item:
            value = operation()
            item.result(value)
            return value


class ToolCall:
    def __init__(self, rec, call_id, result_kind, ref):
        self.rec, self.call_id, self.finished = rec, call_id, False
        self.result_kind, self.ref = result_kind, ref

    def result(self, value, *, is_error=False):
        if self.finished:
            raise ValueError("Duplicate tool result")
        self.rec.event(self.result_kind, content=_text(value), is_error=is_error, **{self.ref: self.call_id})
        self.finished = True


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Export one local session into a new private directory.")
    parser.add_argument("database", type=Path)
    parser.add_argument("session")
    parser.add_argument("new_directory", type=Path)
    args = parser.parse_args()
    print(SessionRecords(args.database).save(args.session, args.new_directory))
