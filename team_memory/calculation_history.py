"""Read dialogue turns from the archive, project inferred dependencies into the review graph."""
from collections import Counter
from contextlib import closing
import json
import sqlite3

from team_memory.calculation_graph import stamp
from team_memory.calculation_match import Matcher, context


# No user or assistant text is copied into the calculation ledger.
SCHEMA = """
CREATE TABLE IF NOT EXISTS history_decisions(
    seq INTEGER PRIMARY KEY, actor TEXT NOT NULL, link TEXT NOT NULL,
    decision TEXT NOT NULL, decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history_anchors(link TEXT PRIMARY KEY);
"""
_DECISIONS = {"confirm": "confirmed", "dismiss": "dismissed", "reset": None}
_ACTIVE = {"confirmed", "auto"}


def _turns(path, project, session):
    """Use only complete primary dialogue pairs and host-authored identity events."""
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "events" not in tables:  # File created before the initial schema commit.
            return
        legacy = {}
        if project and "dialogue_owners" in tables:
            legacy = dict(db.execute("SELECT session,actor FROM dialogue_owners"))
        query = """SELECT e.session, e.body FROM events e JOIN sessions s ON s.id=e.session
                   WHERE s.agent='Dialogue' AND e.thread='primary'
                   AND json_extract(e.body,'$.type') IN ('local.owner','user.message','agent.message')"""
        args = ()
        if session is not None:
            query += " AND e.session=?"
            args = (session,)
        turns = {}
        for sid, raw in db.execute(query + " ORDER BY e.seq", args):
            e = json.loads(raw)
            tid = e.get("turn_id")
            if not isinstance(tid, str) or not tid:
                continue
            pair = turns.setdefault((sid, tid), {})
            kind = e["type"]
            if kind in pair:
                pair["invalid"] = True
            elif kind == "local.owner":
                pair[kind] = e.get("actor")
            else:
                pair[kind] = "".join(p["text"] for p in e.get("content", [])
                                     if p.get("type") == "text" and isinstance(p.get("text"), str))
                pair["created_at"] = e.get("created_at", "")
    prior = {}
    for (sid, tid), pair in turns.items():
        q, a = pair.get("user.message"), pair.get("agent.message")
        if pair.get("invalid") or not q or not a:
            prior.pop(sid, None)
            continue
        owner = pair.get("local.owner", legacy.get(sid) if project else "local")
        previous_owner, scope = prior.get(sid, (None, (set(), set())))
        if not owner or owner != previous_owner:
            scope = (set(), set())
        yield owner, sid, tid, pair["created_at"], q, a, scope
        prior[sid] = owner, context(q, a)


class History:
    """Anonymous graph endpoints for the project, original messages only for their owner."""

    def __init__(self, db, path, project, actor, records, session=None):
        self.mine, self.bindings = {}, {}
        self.scanned = self.anonymous = 0
        matcher = Matcher(records)
        choices = {(uid, link): _DECISIONS[action] for uid, link, action in db.execute(
            "SELECT actor,link,decision FROM history_decisions ORDER BY seq")}
        anchors = {row[0] for row in db.execute("SELECT link FROM history_anchors")}
        for owner, sid, tid, at, question, answer, prior in _turns(path, project, session):
            self.scanned += owner == actor
            self.anonymous += not owner
            if not matcher.by_id:
                continue
            links = matcher.links(question, answer, prior)
            if not links:
                continue
            # Include both source content and location. A changed transcript must not
            # inherit an earlier reviewer's decision, even under the same turn id.
            ident = "H" + stamp([sid, tid, question, answer])[:24]
            for link in links:
                key = "L" + stamp([ident, link["record_id"], link["node"]])[:24]
                link["id"] = key
                if key in anchors:
                    link.update(decision="auto", reason="已按纠错时的原记录定位")
                decision = choices.get((owner, key))
                if decision:
                    link["decision"] = decision
            # A member choosing one version of a claim resolves that ambiguity.
            # Keep independent claims in the same answer and reconsider the
            # alternatives if the member resets their selection.
            chosen = {l["_claim"] for l in links if l["decision"] in _ACTIVE}
            links = [l for l in links if l.pop("_claim") not in chosen or l["decision"] != "candidate"]
            active = [(l["node"], l["id"], l["decision"]) for l in links if l["decision"] in _ACTIVE]
            if active:
                self.bindings[ident] = active
            if owner == actor:
                self.mine[ident] = dict(id=ident, session=sid, turn_id=tid, created_at=at,
                                        question=question, answer=answer, links=links)

    def attach(self, nodes, labels):
        for ident, refs in self.bindings.items():
            labels[ident] = "历史聊天答复 · " + ident[-7:]
            nodes[ident] = dict(id=ident, label=labels[ident], requires=[[node] for node, _, _ in refs])

    def project(self, view):
        for ident, item in self.mine.items():
            for link in item["links"]:
                node = link["node"]
                link["status"] = ("stale" if node in view.stale else
                                  "paused" if node in view.paused else "available")
            decisions = {l["decision"] for l in item["links"]}
            if ident in view.stale or ident in view.paused:
                item["status"] = "stale" if ident in view.stale else "paused"
                item["answer"] = None
            elif "candidate" in decisions:
                item["status"] = "review"
            elif decisions & _ACTIVE:
                item["status"] = "active"
            else:
                item["status"] = "dismissed"
            item["events"] = []
        for event in view.events:
            affected = set(event["affected"])
            if event["active"]:
                affected.update(view.graph.blocked({event["target"]}))
            for ident in self.mine.keys() & affected:
                self.mine[ident]["events"].append(event["id"])

    def summary(self):
        counts = Counter(item["status"] for item in self.mine.values())
        return dict({k: counts[k] for k in ("active", "paused", "stale", "review", "dismissed")},
                    scanned=self.scanned, anonymous=self.anonymous)

    def response(self):
        return dict(items=list(reversed(self.mine.values())), scanned=self.scanned, anonymous=self.anonymous)

    def impact(self, affected):
        mine = [i for i in affected if i in self.mine]
        return dict(mine=mine, others=len(self.bindings.keys() & set(affected)) - len(mine))

    def anchor(self, db, affected):
        # A later run yielding the same rounded value must never release an old
        # paused reply simply by making its former automatic match ambiguous.
        for ident in self.bindings.keys() & set(affected):
            db.executemany("INSERT OR IGNORE INTO history_anchors VALUES (?)",
                           [(key,) for _, key, decision in self.bindings[ident] if decision == "auto"])

    def decide(self, db, data, actor, now):
        decision = data.get("decision")
        if decision not in tuple(_DECISIONS):
            raise ValueError("请选择确认、排除或重置关联。")
        for item in self.mine.values():
            for link in item["links"]:
                if link["id"] == data.get("id"):
                    db.execute("INSERT INTO history_decisions(actor,link,decision,decided_at) VALUES(?,?,?,?)",
                               (actor, link["id"], decision, now))
                    return
        raise ValueError("该聊天关联不存在或已变化，请重新查阅。")
