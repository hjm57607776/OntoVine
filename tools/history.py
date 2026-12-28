"""Offline attribution of pre-upgrade project conversations. Never exports chat text."""
import argparse
from contextlib import closing
import getpass
import json
from pathlib import Path
import sqlite3

from team_memory.projects import DEFAULT_HOME, ProjectStore, _inside, _now, _id


def legacy_sessions(store, project, *, session=None, actor=None, remove=False):
    """Only a local administrator may attach an owner to a legacy conversation."""
    with store.exclusive(project) as root:
        path = _inside(_inside(root / "data") / "materials.sessions.sqlite3")
        if not path.is_file():
            if session is None and root.is_dir():
                return []
            raise ValueError("项目或对话档案不存在。")
        if session is not None and not remove:
            role, _ = store._grant(project, _id(actor))
            if role != "member":
                raise ValueError("只能交给项目完整成员。")
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN" if session is None else "BEGIN IMMEDIATE")
            # New turns appended after attribution carry their own identity.
            # Count only ownerless turns so the original grant can still be
            # audited or revoked without transferring newer answers.
            rows = db.execute("""WITH turns AS (
                    SELECT e.session,json_extract(e.body,'$.turn_id') AS tid,
                           sum(json_extract(e.body,'$.type')='agent.message') AS answers,
                           sum(json_extract(e.body,'$.type')='local.owner') AS owners
                    FROM events e WHERE e.thread='primary'
                    GROUP BY e.session,tid)
                SELECT s.id AS session,s.created,sum(t.answers) AS answers
                FROM sessions s JOIN turns t ON t.session=s.id
                WHERE s.agent='Dialogue' AND t.owners=0 AND t.answers>0 AND t.tid!=''
                GROUP BY s.id ORDER BY s.created""").fetchall()
            existing = {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dialogue_owners'").fetchone():
                existing = dict(db.execute("SELECT session,actor FROM dialogue_owners"))
            if session is None:
                return [dict(row, actor=existing.get(row["session"])) for row in rows]
            if not any(row["session"] == session for row in rows):
                raise ValueError("找不到未带原始归属的旧对话。")
            db.execute("CREATE TABLE IF NOT EXISTS dialogue_owners(session TEXT PRIMARY KEY, actor TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS dialogue_owner_audit(
                           at TEXT, operator TEXT, session TEXT, old_actor TEXT, new_actor TEXT)""")
            old = existing.get(session)
            if remove:
                if old is None:
                    raise ValueError("这份旧对话尚未分配。")
                actor = None
                db.execute("DELETE FROM dialogue_owners WHERE session=?", (session,))
            else:
                if old is not None:
                    raise ValueError("已指定归属，需先解除并重新核实。")
                db.execute("INSERT INTO dialogue_owners VALUES(?,?)", (session, actor))
            db.execute("INSERT INTO dialogue_owner_audit VALUES(?,?,?,?,?)",
                       (_now(), getpass.getuser(), session, old, actor))
            return dict(project=project, session=session, actor=actor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "assign", "unassign"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project")
        if name != "list":
            cmd.add_argument("session")
        if name == "assign":
            cmd.add_argument("actor")
    args = parser.parse_args()
    try:
        result = legacy_sessions(ProjectStore(args.home), args.project,
                                 session=getattr(args, "session", None), actor=getattr(args, "actor", None),
                                 remove=args.command == "unassign")
    except (ValueError, RuntimeError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
