"""Private dialogue history. SessionRecords remains the only copy of the transcript."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from team_memory.calculations import CalculationDesk
from team_memory.library import Missing, clean, field
from team_memory.model_service import authorize
from team_memory.session_records import _clean


_FIELDS = {
    "list": {"q", "starred", "offset", "limit"},
    "detail": {"session"},
    "rename": {"session", "title"},
    "star": {"session", "starred"},
    "alerts": set(),
    "read": {"id", "all"},
}
_BLOCKED = ("stale", "paused", "review")
_MISSING = "找不到可用的会话。"

# Group by turn, never by session alone. A pre-upgrade session can have both
# attributed legacy turns and newer turns carrying their own host identity.
_PAIRS = """
WITH parts AS (
  SELECT e.seq, e.session, json_extract(e.body,'$.turn_id') AS tid,
         json_extract(e.body,'$.type') AS kind, json_extract(e.body,'$.actor') AS actor
  FROM events e JOIN sessions s ON s.id=e.session
  WHERE s.agent='Dialogue' AND e.thread='primary' {scope}
), pairs AS (
  SELECT p.session,p.tid,
         max(CASE WHEN kind='user.message' THEN seq END) AS question,
         max(CASE WHEN kind='agent.message' THEN seq END) AS answer
  FROM parts p
  WHERE typeof(tid)='text' AND tid!=''
  GROUP BY p.session,p.tid
  HAVING sum(kind='user.message')=1 AND sum(kind='agent.message')=1
     AND sum(kind='session.error')=0 AND question<answer
     AND ((sum(kind='local.owner')=1 AND max(CASE WHEN kind='local.owner' THEN actor END)=:actor)
       OR (sum(kind='local.owner')=0 AND {legacy}))
)
SELECT pairs.session,pairs.tid,q.body,a.body FROM pairs
JOIN events q ON q.seq=pairs.question JOIN events a ON a.seq=pairs.answer
ORDER BY pairs.answer
"""
_PREFS = """CREATE TABLE IF NOT EXISTS chat_preferences(
    actor TEXT, session TEXT, title TEXT, starred INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(actor,session))"""
_ALERTS = """CREATE TABLE IF NOT EXISTS chat_alerts(
    actor TEXT, session TEXT, turn_id TEXT, id TEXT UNIQUE, status TEXT NOT NULL,
    created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, event TEXT,
    PRIMARY KEY(actor,session,turn_id))"""


def _message(event):
    return "".join(p["text"] for p in event.get("content", []) if isinstance(p, dict)
                   and p.get("type") == "text" and isinstance(p.get("text"), str))


def _session(value):
    if not isinstance(value, str) or not value or len(value) > 256:
        raise Missing(_MISSING)
    return value


def _validate(action, data):
    if (not isinstance(action, str) or action not in _FIELDS or not isinstance(data, dict)
            or data.keys() - _FIELDS[action]):
        raise ValueError("会话请求不正确。")
    if "session" in _FIELDS[action]:
        _session(data.get("session"))
    if action == "rename":
        field(data.get("title"), 80)
    if ("starred" in data or action == "star") and type(data.get("starred")) is not bool:
        raise ValueError("请选择是否收藏。")
    if action == "list":
        if (not isinstance(data.get("q", ""), str) or len(data.get("q", "")) > 200
                or type(data.get("limit", 50)) is not int or not 1 <= data.get("limit", 50) <= 200
                or type(data.get("offset", 0)) is not int or data.get("offset", 0) < 0):
            raise ValueError("请检查搜索词和分页范围。")
    if action == "read" and not (
            (set(data) == {"all"} and data["all"] is True)
            or (set(data) == {"id"} and isinstance(data["id"], str) and data["id"])):
        raise ValueError("请选择要标为已读的提醒。")


class ChatHistory:
    def __init__(self, dialogue):
        self.dialogue = dialogue
        self.records = dialogue.records
        self.actor = dialogue.actor
        self.ledger = getattr(dialogue.team.orig, "correction_ledger", None)
        self.project = (dialogue.authorization_check is not None or self.actor != "local"
                        or getattr(self.ledger, "project", False) is True)

    def _guard(self):
        self.dialogue.team.member()
        authorize(self.dialogue.authorization_check)
        if not isinstance(self.actor, str) or not self.actor or self.actor != self.dialogue.actor:
            raise PermissionError("会话归属已变化。")
        if isinstance(self.ledger, CalculationDesk) and (
                self.ledger.sessions != self.records.path or self.ledger.originals is not self.dialogue.team.orig):
            raise PermissionError("会话和复算记录不在同一项目中。")

    def _archive(self, session):
        if not self.records.path.is_file():
            return []
        with self.records._db() as db:
            db.execute("BEGIN")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"events", "sessions"} <= tables:
                return []
            legacy = "0" if self.project else "1"
            if self.project and "dialogue_owners" in tables:
                legacy = "EXISTS(SELECT 1 FROM dialogue_owners o WHERE o.session=p.session AND o.actor=:actor)"
            sql = _PAIRS.format(scope="AND e.session=:session" if session else "", legacy=legacy)
            return db.execute(sql, dict(actor=self.actor, session=session)).fetchall()

    def _calculations(self, session):
        if session:
            return {(session, tid): row for tid, row in self.dialogue._chat_status(session).items()}
        if not isinstance(self.ledger, CalculationDesk) or not self.ledger.path.is_file():
            return {}
        # Project the graph once across all conversations, including corrections
        # applied by someone else. Never return their text or their identity.
        rows = self.ledger.route("history", {}, actor=self.actor)["items"]
        return {(r["session"], r["turn_id"]): r for r in rows}

    def _checker(self):
        factory = getattr(self.dialogue, "citation_checker", None)
        check = factory() if factory else getattr(self.dialogue, "check_citations", None)
        if not check:
            return None
        # The same citation often supports multiple turns. Reuse a verdict only
        # within this request, for byte-identical complete citation lists.
        verdicts = {}

        def verify(citations):
            key = json.dumps(citations, ensure_ascii=False, separators=(",", ":"))
            if key not in verdicts:
                verdicts[key] = check(citations)
            return verdicts[key]

        return verify

    @staticmethod
    def _turn(tid, question, answer, calc, check):
        user, assistant = _message(question), _message(answer)
        if not user or not assistant:
            return None
        output = answer.get("model_output")
        if not isinstance(output, dict) or output.get("chat_evidence") is not True:
            output = {}
        citations = output.get("citations", [])
        state = "ok"
        if output:
            valid = (isinstance(citations, list) and all(isinstance(c, dict) for c in citations)
                     and (citations or output.get("status") in ("insufficient", "discussion")))
            state = check(citations) if check and valid else "stale"
            if state not in ("ok", "paused", "stale"):
                state = "stale"
        status = calc["status"] if calc else "active"
        status = next((s for s in _BLOCKED if s in (status, state)), status)
        blocked = status in _BLOCKED
        return dict(turn_id=tid, created_at=answer["created_at"], user=user,
                    assistant=None if blocked else assistant, status=status,
                    calculation=dict(id=calc["id"], status=calc["status"]) if calc else None,
                    citations=[] if blocked else citations,
                    attachment=not blocked and (output.get("attachment") is True or
                                                any(c.get("kind") == "attachment" for c in citations)),
                    note="" if blocked else output.get("note", ""),
                    answer_status=output.get("status", "answered") if not blocked else status,
                    model="" if blocked else output.get("model", ""),
                    model_status="off" if blocked else output.get("model_status", "off"))

    def _load(self, session=None):
        rows = self._archive(session)
        states = self._calculations(session) if rows else {}
        groups, events = {}, {}
        check = self._checker() if rows else None
        for sid, tid, q, a in rows:
            calc = states.get((sid, tid))
            turn = self._turn(tid, json.loads(q), json.loads(a), calc, check)
            if turn:
                groups.setdefault(sid, []).append(turn)
                if calc and calc.get("events"):
                    events[sid, tid] = calc["events"][-1]
        if session and session not in groups:
            raise Missing(_MISSING)
        return groups, events

    def resume(self, session):
        """Return a fresh, owner-checked model context, even after restart or eviction."""
        self._guard()
        groups, _ = self._load(_session(session))
        turns = []
        for turn in groups[session]:
            if turn["assistant"] is not None:
                item = dict(user=turn["user"], assistant=turn["assistant"][:1700], turn_id=turn["turn_id"])
                if turn["attachment"]:
                    item["attachment"] = True
                turns.append(item)
        self._guard()
        return turns[-6:]

    def user_turns(self, keys):
        """Fetch the caller's usable original user passages for private suggestions."""
        self._guard()
        wanted = set(keys)
        if not wanted:
            return {}
        groups, _ = self._load()
        result = {(sid, t["turn_id"]): {k: t[k] for k in ("turn_id", "user", "created_at", "status")}
                  for sid, turns in groups.items() for t in turns
                  if (sid, t["turn_id"]) in wanted and t["status"] not in _BLOCKED}
        self._guard()
        return result

    def filter_calculations(self, payload):
        """Revalidate evidence on the calculation history and decision endpoints too."""
        self._guard()
        items = {(i["session"], i["turn_id"]): i for i in payload["items"]}
        valid = {}
        if items:
            check = self._checker()
            for sid, tid, q, a in self._archive(None):
                item = items.get((sid, tid))
                if item is None:
                    continue
                turn = self._turn(tid, json.loads(q), json.loads(a), item, check)
                if turn:
                    # Owners need the exact wording to judge ambiguous matches in
                    # the review view. Such turns still stay out of resumed chat.
                    answer = item["answer"] if turn["status"] == "review" else turn["assistant"]
                    valid[sid, tid] = dict(item, status=turn["status"], answer=answer)
        self._guard()
        return dict(payload, items=[valid[k] for k in items if k in valid])

    def _summaries(self, db, groups, action, data, tables):
        if action in ("rename", "star"):
            column = "title" if action == "rename" else "starred"
            value = " ".join(data["title"].split()) if action == "rename" else data["starred"]
            if action == "rename" and (_clean(value) != value or
                                       (self.dialogue.key and self.dialogue.key in value)):
                raise ValueError("请勿在标题中填写凭据。")
            db.execute(_PREFS)
            tables.add("chat_preferences")
            db.execute(f"""INSERT INTO chat_preferences(actor,session,{column}) VALUES(?,?,?)
                        ON CONFLICT(actor,session) DO UPDATE SET {column}=excluded.{column}""",
                       (self.actor, data["session"], value))
        prefs = {r["session"]: r for r in db.execute(
            "SELECT * FROM chat_preferences WHERE actor=?", (self.actor,))} if "chat_preferences" in tables else {}
        items = {}
        for sid, turns in groups.items():
            pref = prefs.get(sid)
            title = (pref and pref["title"]) or " ".join(turns[0]["user"].split())[:52]
            items[sid] = dict(session=sid, title=title, starred=bool(pref and pref["starred"]),
                              created_at=turns[0]["created_at"], updated_at=turns[-1]["created_at"],
                              count=len(turns), paused=sum(t["status"] in _BLOCKED for t in turns))
        return items

    def _alerts(self, db, groups, summaries, events, action, data, tables):
        saved = {(r["session"], r["turn_id"]): r for r in db.execute(
            "SELECT * FROM chat_alerts WHERE actor=?", (self.actor,))} if "chat_alerts" in tables else {}
        items, changed = [], False
        for sid, turns in groups.items():
            for turn in turns:
                tid = turn["turn_id"]
                prev, event = saved.get((sid, tid)), events.get((sid, tid))
                status = turn["status"]
                if status not in _BLOCKED:
                    if not prev and not event:
                        continue
                    status = "restored"
                # A new correction can start and end between two polling cycles.
                # Never acknowledge its new state with an older notification ID.
                if not prev or prev["status"] != status or (event and prev["event"] != event):
                    if "chat_alerts" not in tables:
                        db.execute(_ALERTS)
                        tables.add("chat_alerts")
                    ident, at, seen = uuid4().hex, datetime.now(timezone.utc).isoformat(), False
                    db.execute("""INSERT OR REPLACE INTO chat_alerts
                                  (actor,session,turn_id,id,status,created_at,event) VALUES(?,?,?,?,?,?,?)""",
                               (self.actor, sid, tid, ident, status, at, event or (prev and prev["event"])))
                else:
                    ident, at, seen = prev["id"], prev["created_at"], bool(prev["seen"])
                if action == "read" and (data.get("all") or data.get("id") == ident):
                    db.execute("UPDATE chat_alerts SET seen=1 WHERE actor=? AND id=?", (self.actor, ident))
                    changed = seen = True
                items.append(dict(id=ident, session=sid, turn_id=tid, title=summaries[sid]["title"],
                                  status=status, created_at=at, read=seen, calculation=turn["calculation"]))
        if action == "read" and "id" in data and not changed:
            raise Missing("提醒不可用或状态已变化，请刷新。")
        items.sort(key=lambda r: (not r["read"], r["created_at"]), reverse=True)
        return dict(items=items, unread=sum(not r["read"] for r in items))

    def route(self, action, data):
        self._guard()
        _validate(action, data)
        session = data.get("session")
        groups, events = self._load(session)
        self._guard()
        if not groups:
            if action == "read" and "id" in data:
                raise Missing("提醒不可用或状态已变化，请刷新。")
            return dict(items=[], total=0, unread=0) if action == "list" else dict(items=[], unread=0)
        with self.records._db() as db:
            db.execute("BEGIN IMMEDIATE")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            summaries = self._summaries(db, groups, action, data, tables)
            alerts = self._alerts(db, groups, summaries, events, action, data, tables)
            self._guard()
        if action == "detail":
            return dict(summaries[session], turns=groups[session])
        if session:
            return summaries[session]
        if action in ("alerts", "read"):
            return alerts
        q = clean(data.get("q", "").strip())
        items = [row for sid, row in summaries.items()
                 if (not data.get("starred") or row["starred"])
                 and (q in clean(row["title"]) or any(
                     q in clean(t["user"]) or q in clean(t["assistant"] or "") for t in groups[sid]))]
        items.sort(key=lambda r: (r["starred"], r["updated_at"], r["session"]), reverse=True)
        start = data.get("offset", 0)
        self._guard()
        return dict(items=items[start:start + data.get("limit", 50)], total=len(items), unread=alerts["unread"])
