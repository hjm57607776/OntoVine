"""HTTP application boundary for personal chat and optional team submissions."""
from contextlib import closing
import re
import sqlite3
from uuid import uuid4

from formation.lead_workflow import run_compact_workflow
from team_memory.memory_hub import _digest, _text, _transcript
from team_memory.model_service import authorize
from team_memory.session_records import _clean


# Never infer consent from the content of a conversation. The shortlist contains
# only pointers to a member's own messages. No model output becomes a source.
_SIGNALS = (
    ("更正", r"应改为|应该改|改正|修正|纠正|更正|有误|错误原因|正确做法|实为|不能用.+应|必须改|correction\b|corrected\b"),
    ("实测经验", r"实测|复测|试验表明|已验证|核实|试验发现|测试发现|测试结果|观察到|确认了|排查发现|后恢复|解决了|verified\b|observed\b"),
    ("操作方法", r"需要先|先.{1,48}再|应当|务必|应使用|必须|只适用于|应避免|记住|请记下|记下来|always\b|must\b"),
)
_SKIP = re.compile(r"[?？]|^请问|^如何|^为什么|不确定|猜测|我猜|可能|假设|未经核实|未验证|不要记|别记|不要保存|不要分享|仅个人|保密|私密|"
                   r"验证码|密码|密钥|口令|(?:api.?key|bearer|password|secret|credential|token)\b|\[已隐藏\]", re.I)


def classify(text):
    """Choose a single attributable passage without splitting off conditions."""
    if (not isinstance(text, str) or not 8 <= len(text.strip()) <= 1200
            or len(text.strip().splitlines()) != 1 or _SKIP.search(text) or _clean(text) != text):
        return None
    return next((kind for kind, pattern in _SIGNALS if re.search(pattern, text, re.I)), None)


def _extract(_prompt, payload):
    # The exact same input is used by both passes of the offline formation
    # workflow. The reviewer sees the entire original sentence.
    return dict(候选=[dict(完整陈述=m["原话"], 原话依据=[dict(消息号=m["消息号"], 摘句=m["原话"])])
                     for m in payload["本轮消息"]], 待澄清=[])


class Suggestions:
    def __init__(self, dialogue):
        self.chat = dialogue
        self.actor = dialogue.actor
        self.path = dialogue.lib.path.with_suffix(".suggestions.sqlite3")

    def _db(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS suggestions(
          actor TEXT NOT NULL, id TEXT NOT NULL, session TEXT NOT NULL, turn TEXT NOT NULL,
          fingerprint TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
          PRIMARY KEY(actor,id), UNIQUE(actor,fingerprint))""")
        return db

    def capture(self, message, result):
        message = message.strip()
        if not classify(message) or (result.get("calculation") or {}).get("status") in ("paused", "stale", "review"):
            return None
        authorize(self.chat.authorization_check)
        ident = uuid4().hex
        with closing(self._db()) as db, db:
            saved = db.execute("""INSERT INTO suggestions(actor,id,session,turn,fingerprint)
                VALUES(?,?,?,?,?) ON CONFLICT(actor,fingerprint) DO NOTHING""",
                (self.actor, ident, result["session"], result["turn_id"], _digest(message.strip())))
            if saved.rowcount:
                return ident
        return None

    def _card(self, row, history, cache):
        sid = row["session"]
        if sid not in cache:
            try:
                cache[sid] = {t["turn_id"]:t for t in history.route("detail", {"session":sid})["turns"]}
            except (PermissionError, ValueError, KeyError):
                cache[sid] = {}
        turn = cache[sid].get(row["turn"])
        if not turn or turn["status"] in ("paused", "stale", "review"):
            return None
        text = turn["user"].strip()
        kind = classify(text)
        if not kind or _digest(text) != row["fingerprint"]:
            return None
        return dict(id=row["id"], session=sid, turn_id=row["turn"], text=text, kind=kind,
                    topic=text[:80], created_at=turn["created_at"])

    def annotate(self, detail):
        """Keep the original turn immutable after a suggestion has been handled."""
        if not self.path.is_file():
            return
        with closing(self._db()) as db:
            states = dict(db.execute(
                "SELECT turn, state FROM suggestions WHERE actor=? AND session=? AND state!='pending'",
                (self.actor, detail["session"])))
        for turn in detail["turns"]:
            if turn["assistant"] and turn["turn_id"] in states:
                turn["submission"] = states[turn["turn_id"]]
        authorize(self.chat.authorization_check)

    def route(self, action, data, history):
        authorize(self.chat.authorization_check)
        query = "SELECT * FROM suggestions WHERE actor=? AND state='pending'"
        if action == "suggestions":
            if not self.path.is_file():
                return {"items":[]}
            with closing(self._db()) as db:
                rows = db.execute(query + " ORDER BY rowid DESC", (self.actor,)).fetchall()
            cache = {r["session"]: {} for r in rows}
            turns = history.user_turns((r["session"], r["turn"]) for r in rows)
            for (sid, tid), turn in turns.items():
                cache[sid][tid] = turn
            cards = [card for r in rows if (card := self._card(r, history, cache))]
            authorize(self.chat.authorization_check)
            return {"items":cards}
        ident = _text(data.get("id"), 64)
        with self.chat.runtime.writer, closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(query + " AND id=?", (self.actor, ident)).fetchone()
            if not row:
                raise ValueError("这条建议已处理或不可用。")
            authorize(self.chat.authorization_check)
            if action == "dismiss":
                db.execute("UPDATE suggestions SET state='dismissed' WHERE actor=? AND id=?", (self.actor, ident))
                return {"dismissed":True}
            if action != "share" or data.get("confirmed") is not True:
                raise ValueError("请确认同意把这段原话交给团队审核。")
            card = self._card(row, history, {})
            if not card:
                raise ValueError("原始对话已不可用，不能提交。")
            question = _text(data.get("topic", card["topic"]), 500)
            text, hub = card["text"], self.chat.hub
            sid = uuid4().hex
            source = "对话-" + _digest([text, sid])[:20]
            docs = {source:_transcript(source, text)}
            report = run_compact_workflow(question, docs, analyzer_model=_extract)
            # Publish the source grant last. A partial save without it stays invisible.
            if not self._card(row, history, {}):
                raise ValueError("对话依据发生变化，请重新核对。")
            authorize(self.chat.authorization_check)
            batch = hub._store("team").save_draft(report, docs)
            with hub.raw.turn(sid, agent_name="Member", model="verbatim") as rec:
                rec.user(text)
                authorize(self.chat.authorization_check)
                rec.event("local.release", source=source, batch=batch)
            db.execute("UPDATE suggestions SET state='submitted' WHERE actor=? AND id=?", (self.actor, ident))
            return {"batch":batch, "status":"pending"}


def route(dialogue, action, data):
    if dialogue is None:
        raise PermissionError()
    authorize(dialogue.authorization_check)
    if action.startswith("files/"):
        from team_memory.chat_files import ChatFiles
        return ChatFiles(dialogue).route(action[6:], data)
    if action == "ask":
        if "message" not in data or set(data) - {"message", "session", "attachments", "use_model"}:
            raise ValueError("未识别的提问选项。")
        result = dialogue.ask(**data)
        try:
            result["suggestion"] = Suggestions(dialogue).capture(data["message"], result)
        except sqlite3.Error:
            # The answer is already archived. Do not repeat a paid request.
            result["note"] = "回答已保存。暂时无法整理个人记忆建议。"
        return result
    from team_memory.chat_history import ChatHistory
    history = ChatHistory(dialogue)
    if action in ("suggestions", "share", "dismiss"):
        fields = {"suggestions": set(), "share": {"id", "topic", "confirmed"}, "dismiss": {"id"}}
        if data.keys() - fields[action]:
            raise ValueError("未识别的记忆建议选项。")
        return Suggestions(dialogue).route(action, data, history)
    result = history.route(action, data)
    if action == "detail":
        Suggestions(dialogue).annotate(result)
    return result
