"""项目内的复算审核与纠错。输入留在原件库，结果、审批与纠错同库原子提交。"""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from team_memory.calculation_graph import calculation, canonical, citation, comparison, stamp
from team_memory.calculation_history import History, SCHEMA as HISTORY_SCHEMA
from team_memory.memory_revision import _Graph


_SCHEMA = """
CREATE TABLE IF NOT EXISTS calculations(
    id TEXT PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL,
    actor TEXT NOT NULL, created_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS corrections(
    id TEXT PRIMARY KEY, target TEXT NOT NULL, reason TEXT NOT NULL, affected TEXT NOT NULL,
    actor TEXT NOT NULL, opened_at TEXT NOT NULL, restored_by TEXT, ended_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS current_correction ON corrections(target,reason) WHERE ended_at IS NULL;
""" + HISTORY_SCHEMA
_FIELDS = {
    "state": set(), "detail": {"id"},
    "run": {"batch", "card_code", "series_code", "reference_code"},
    "approve": {"id", "checked"}, "compare": {"left", "right"},
    "preview": {"target", "reason"}, "apply": {"target", "reason", "token", "checked"},
    "restore": {"event", "checked"}, "cite": {"id", "key", "question", "checked"},
    "history": set(), "history_decide": {"id", "decision", "checked"},
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _text(value, label, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"请提供{label}，最长 {limit} 字。")
    return value.strip()


def _load(db):
    records = {}
    for item in db.execute("SELECT * FROM calculations ORDER BY rowid"):
        record = json.loads(item["payload"])
        if record["id"] != item["id"] or stamp(record) != item["digest"]:
            raise ValueError("复算记录与原存档不一致，已停止查用。")
        record.update({k: item[k] for k in ("actor", "created_at", "approved_by", "approved_at")})
        records[item["id"]] = record
    return records


class _View:
    """每次操作重新读取可用原件，并按细分字段传播失效和暂停。"""

    def __init__(self, db, originals, *, history=None):
        self.records = _load(db)
        self.events = []
        for row in db.execute("SELECT * FROM corrections ORDER BY rowid"):
            self.events.append(dict(row, active=row["ended_at"] is None, affected=json.loads(row["affected"])))
        self.labels, nodes, current, denied = {}, {}, {}, set()
        for record in self.records.values():
            invalid = set()
            for src in record["sources"]:
                code = src["code"]
                if code not in current:
                    try:
                        current[code] = originals.current(code)["source"]
                    except (OSError, ValueError):
                        current[code] = {}
                src["valid"] = all(current[code].get(k) == src[k] for k in ("version", "sha256"))
                if not src["valid"]:
                    invalid.add(code)
            for n in record["nodes"]:
                key = n["id"]
                label = record["batch"] + " · " + n["label"]
                nodes[key] = dict(id=key, label=label, requires=[[d] for d in n["depends"]])
                self.labels[key] = label
                if any(ref["code"] in invalid for ref in n["refs"]):
                    denied.add(key)
        self.history = history(self.records) if history else None
        if self.history:
            self.history.attach(nodes, self.labels)
        self.graph = _Graph(list(nodes.values()))
        for event in self.events:
            event["label"] = self.labels[event["target"]]
        self.stale = set(self.graph.blocked(denied))
        self.paused = self.blocked()
        if self.history:
            self.history.project(self)
        for record in self.records.values():
            self._project(record)

    def blocked(self, skip=None):
        roots = {e["target"] for e in self.events if e["active"] and e["id"] != skip}
        return set(self.graph.blocked(roots))

    def _project(self, record):
        values = {}
        for n in record["nodes"]:
            key = n["id"]
            n["status"] = "stale" if key in self.stale else "paused" if key in self.paused else "available"
            if n["status"] == "available":
                values[n["key"]] = n["value"]
            else:
                n["value"] = None
        if "periods" not in values:
            record["peaks"] = []
        states = {n["status"] for n in record["nodes"]}
        status = "approved" if record["approved_by"] else "pending"
        warning = ""
        if "stale" in states:
            status = "stale"
            warning = "原件缺失、版本变化或摘要不一致，相关数值已停用。请核对原件后重新复算。"
        elif "paused" in states:
            status = "paused"
            warning = "有关依据正在复核，暂停的数值不可复用。"
        record.update(status=status, values=values, warning=warning)
        if record["kind"] == "citation":
            record["answer"] = values.get("answer")

    def get(self, ident):
        if not isinstance(ident, str) or ident not in self.records:
            raise ValueError("请选择当前项目中的复算或对比记录。")
        return self.records[ident]

    def preview(self, data, actor):
        target = _text(data.get("target"), "需核对的节点编号")
        reason = _text(data.get("reason"), "纠错原因", 500)
        if target not in self.labels or target in self.stale or target.startswith("H"):
            raise ValueError("该节点已失效或不存在，请重新查阅。")
        if any(e["target"] == target and e["reason"] == reason and e["active"] for e in self.events):
            raise ValueError("该原因已登记暂停，无需重复操作。")
        paths = self.graph.blocked({target}, focus=target)
        before = self.stale | self.paused
        affected = self.graph.ids(paths.keys() - before)
        retained = self.graph.ids(self.labels.keys() - before - paths.keys())
        plan = dict(target=target, reason=reason, affected=affected, retained=retained,
                    labels=self.labels, paths={k: paths[k] for k in affected})
        if self.history:
            plan["history"] = self.history.impact(affected)
        # 确认绑定实际操作人、有效原件、核准状态、事件和依赖，不采用客户端提供的影响范围。
        approvals = [(r["id"], r["approved_at"]) for r in self.records.values()]
        token = stamp([actor, approvals, self.events, sorted(self.stale), self.graph.nodes, plan])
        return dict(plan, token=token)


class CalculationDesk:
    """仅完整成员使用。actor 由可信宿主传入，不接受请求正文声明身份。"""

    def __init__(self, path, originals, *, project=False):
        self.path = Path(path).with_suffix(".calculations.sqlite3")
        self.sessions = Path(path).with_suffix(".sessions.sqlite3")
        self.project = project
        self.originals = originals

    def _history_view(self, db, actor, session=None):
        def scan(records):
            return History(db, self.sessions, self.project, actor, records, session)
        return _View(db, self.originals, history=scan)

    def chat_status(self, session, actor, turn_id=None):
        """Return only the authenticated actor's matched turns for this conversation."""
        if self.originals.role != "member" or not isinstance(actor, str) or not actor:
            raise PermissionError("聊天归属或角色不正确。")
        if not isinstance(session, str) or not session or not self.path.is_file():
            return {}
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(_SCHEMA)
            db.execute("BEGIN")
            view = self._history_view(db, actor, session)
            return {r["turn_id"]: dict(id=r["id"], status=r["status"])
                    for r in view.history.mine.values() if turn_id is None or r["turn_id"] == turn_id}

    def verify_sources(self):
        """Validate saved calculations without creating or upgrading tables in the snapshot."""
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            view = _View(db, self.originals)
            if view.stale:
                raise ValueError("存在原件失效的复算记录，请先核对原件。")

    def paused_fields(self, batch):
        """Apply active corrections to the older, manifest-based calculation tools too."""
        if not self.path.exists():
            return set()
        with closing(sqlite3.connect(self.path)) as db:
            targets = {row[0] for row in db.execute("SELECT target FROM corrections WHERE ended_at IS NULL")}
        if not targets:
            return set()
        # Rebuild from actual inputs. A newly used combination may share a
        # corrected field with an existing run even if it has no ledger entry.
        nodes = calculation(self.originals, batch)["nodes"]
        graph = _Graph([dict(id=n["id"], requires=[[d] for d in n["depends"]]) for n in nodes])
        blocked = graph.blocked(targets)
        return {n["key"] for n in nodes if n["id"] in blocked}

    def route(self, action, data, *, actor="local"):
        if self.originals.role != "member":
            raise PermissionError("只有完整成员可以查阅和管理复算记录。")
        if (not isinstance(action, str) or action not in _FIELDS or not isinstance(data, dict)
                or data.keys() - _FIELDS[action]):
            raise ValueError("复算请求的动作或字段不正确。")
        actor = _text(actor, "操作人")
        if "checked" in _FIELDS[action] and data.get("checked") is not True:
            raise ValueError("请核对影响范围和原件后明确确认。")
        draft = None
        if action == "run":
            draft = calculation(self.originals, _text(data.get("batch"), "批次"),
                                data.get("card_code"), data.get("series_code"), data.get("reference_code", "P1"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript(_SCHEMA)
            db.execute("BEGIN" if action in ("state", "detail", "preview", "history") else "BEGIN IMMEDIATE")
            if action in ("state", "preview", "apply", "restore", "history", "history_decide"):
                view = self._history_view(db, actor)
            else:
                view = _View(db, self.originals)
            result = self._handle(db, view, action, data, actor, draft)
            if self.originals.role != "member":
                raise PermissionError("权限已变化，请重新打开工作区。")
            return result

    def _handle(self, db, view, action, data, actor, draft):
        if action == "state":
            records = [{k: v for k, v in r.items() if k not in ("nodes", "sources", "peaks")}
                       for r in reversed(view.records.values())]
            # Keep field names available for historical impact navigation, even
            # when a paused field's value must be omitted.
            for row in records:
                row["node_labels"] = {n["id"]: n["label"] for n in view.records[row["id"]]["nodes"]}
            return dict(records=records, events=view.events, catalog=self.originals.catalog(),
                        history_summary=view.history.summary())
        if action in ("history", "history_decide"):
            if action == "history_decide":
                view.history.decide(db, data, actor, _now())
                view = self._history_view(db, actor)
            return view.history.response()
        if action == "detail":
            return view.get(data.get("id"))
        if action in ("run", "compare", "cite"):
            if action == "cite":
                draft = citation(view.get(data.get("id")), _text(data.get("key"), "数值名称"),
                                 _text(data.get("question"), "问题", 500), actor)
            if action == "compare":
                draft = comparison(view.get(data.get("left")), view.get(data.get("right")))
            ident = draft["id"]
            before = db.execute("SELECT digest FROM calculations WHERE id=?", (ident,)).fetchone()
            if before is None:
                now = _now()
                approved = (actor, now) if action == "cite" else (None, None)
                db.execute("""INSERT INTO calculations
                    (id,payload,digest,actor,created_at,approved_by,approved_at) VALUES(?,?,?,?,?,?,?)""",
                           (ident, canonical(draft), stamp(draft), actor, now, *approved))
            elif before["digest"] != stamp(draft):
                raise ValueError("同一输入的复算结果变化，请核对方法版本。")
            result = _View(db, self.originals).get(ident)
            if result["status"] == "stale":
                raise ValueError("原件已变化，请重新复算。")
            return result
        if action == "approve":
            record = view.get(data.get("id"))
            if record["status"] != "pending":
                raise ValueError("只能核准待审且依据完整的记录。")
            db.execute("UPDATE calculations SET approved_by=?,approved_at=? WHERE id=?",
                       (actor, _now(), record["id"]))
            result = _View(db, self.originals).get(record["id"])
            if result["status"] != "approved":
                raise ValueError("原件状态变化，核准已撤销。")
            return result
        if action in ("preview", "apply"):
            plan = view.preview(data, actor)
            if action == "preview":
                return plan
            if data.get("token") != plan["token"]:
                raise ValueError("依据、操作人或影响范围已变化，请重新预览。")
            ident = "C" + uuid4().hex
            view.history.anchor(db, plan["affected"])
            db.execute("INSERT INTO corrections(id,target,reason,affected,actor,opened_at) VALUES(?,?,?,?,?,?)",
                       (ident, plan["target"], plan["reason"], canonical(plan["affected"]), actor, _now()))
            return dict(event=ident, paused=plan["affected"])
        ident = _text(data.get("event"), "暂停事件编号")
        event = next((e for e in view.events if e["id"] == ident and e["active"]), None)
        if event is None or event["target"] in view.stale:
            raise ValueError("该事件不存在、已经恢复或所需原件失效，无法解除暂停。")
        db.execute("UPDATE corrections SET restored_by=?,ended_at=? WHERE id=?", (actor, _now(), ident))
        restored = view.paused - view.blocked(skip=ident) - view.stale
        return dict(restored=view.graph.ids(restored))
