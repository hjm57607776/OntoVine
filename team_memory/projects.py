"""Local project registry, per-user grants and project audit logs.

Only a trusted OS account should have filesystem access to the workspace.
The registry lives outside the backed-up project. HTTP clients never select a
database path, supply an actor, or administer accounts.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import getpass
import hashlib
import hmac
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import sqlite3
import threading
import time

from team_memory.evidence import ROLES
from team_memory.library import BASE

DEFAULT_HOME = BASE / "local" / "ontovine"
_ROUNDS = 600_000
_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    user TEXT PRIMARY KEY, salt BLOB NOT NULL, rounds INTEGER NOT NULL, verifier BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS grants (
    project TEXT REFERENCES projects(id), user TEXT REFERENCES accounts(user),
    role TEXT NOT NULL, epoch TEXT NOT NULL, PRIMARY KEY (project,user));
CREATE TABLE IF NOT EXISTS administration (
    at TEXT NOT NULL, operator TEXT NOT NULL, action TEXT NOT NULL, project TEXT, user TEXT, role TEXT);
"""
_AUDIT = """CREATE TABLE IF NOT EXISTS actions (
    seq INTEGER PRIMARY KEY, at TEXT NOT NULL, operation TEXT NOT NULL, actor TEXT NOT NULL,
    role TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, target TEXT, decision TEXT)"""
_DECISIONS = ("确认", "停用", "accept", "reject", "approve", "retire", "draft", "withdraw",
              "apply", "restore", "skip", "dismiss", "keep", "publish")
_DENIED = "账号、口令或项目授权无效，请核对后重新登录。"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _id(value):
    if (not isinstance(value, str) or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", value)
            or (ntpath.isreserved(value) if hasattr(ntpath, "isreserved") else PureWindowsPath(value).is_reserved())):
        raise ValueError("标识须为 1 至 48 位小写字母、数字、下划线或短横线，以小写字母或数字开头。")
    return value


def _inside(path):
    if path.resolve() != path or path.is_symlink() or path.is_junction():
        raise ValueError("项目文件或目录不可使用链接。")
    return path


def _derive(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)


def _admin(db, action, project=None, user=None, role=None):
    db.execute("INSERT INTO administration VALUES(?,?,?,?,?,?)",
               (_now(), getpass.getuser(), action, project, user, role))


class ProjectStore:
    def __init__(self, home=DEFAULT_HOME):
        self.home = Path(home).expanduser().resolve()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in ("projects", "locks"):
            _inside(self.home / name).mkdir(exist_ok=True, mode=0o700)
        self.registry = _inside(self.home / "access.sqlite3")
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.registry, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def project_path(self, project):
        return _inside(self.home / "projects" / _id(project))

    @contextmanager
    def exclusive(self, project):
        """Same lock for creation, service lifetime and offline backup/restore."""
        root = self.project_path(project)
        lock = _inside(self.home / "locks" / (project + ".lock"))
        with lock.open("a+b") as stream:
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("项目正被占用，请先退出对应服务或等待备份完成。") from exc
            # Closing the descriptor releases the kernel lock, even on process exit.
            yield root

    def create(self, project):
        with self.exclusive(project) as root, self._db() as db:
            if root.exists() or db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
                raise ValueError("项目已存在，不能覆盖。")
            root.mkdir(mode=0o700)
            (root / "data").mkdir(mode=0o700)
            (root / "originals").mkdir(mode=0o700)
            (root / "source_manifest.json").write_text("{}\n", encoding="utf-8")
            (root / "project.json").write_text(
                json.dumps({"format": 1, "project": project}) + "\n", encoding="utf-8")
            db.execute("INSERT INTO projects VALUES(?)", (project,))
            _admin(db, "create", project)
            return root

    def install_restored(self, project, staged):
        """Register a previously verified extraction while holding exclusive(project)."""
        root = self.project_path(project)
        staged = _inside(Path(staged).absolute())
        if staged.parent.parent != root.parent or not staged.is_dir():
            raise ValueError("恢复暂存目录须位于同一项目根目录下的独立临时目录。")
        marker = json.loads(_inside(staged / "project.json").read_text(encoding="utf-8"))
        if marker != {"format": 1, "project": project}:
            raise ValueError("恢复项目标识或格式不匹配。")
        for name in ("data", "originals"):
            if not _inside(staged / name).is_dir():
                raise ValueError("恢复目录不完整。")
        moved = False
        try:
            with self._db() as db:
                db.execute("BEGIN IMMEDIATE")
                if (os.path.lexists(root)
                        or db.execute("SELECT 1 FROM projects WHERE id IN (?,?)", (project, staged.parent.name)).fetchone()
                        or db.execute("SELECT 1 FROM grants WHERE project=?", (project,)).fetchone()):
                    raise ValueError("项目目录或登记已存在，不能覆盖或继承已有授权。")
                db.execute("INSERT INTO projects VALUES(?)", (project,))
                _admin(db, "restore", project)
                staged.rename(root)
                moved = True
        except BaseException:
            if moved and not os.path.lexists(staged):
                root.rename(staged)
            raise
        return root

    def add_user(self, user, password, *, reset=False):
        _id(user)
        if (not isinstance(password, str) or not 12 <= len(password) <= 256 or not password.strip()
                or any(ord(c) < 32 for c in password)):
            raise ValueError("请使用 12 至 256 个字符的非空口令，不含控制字符。")
        salt = secrets.token_bytes(16)
        args = salt, _ROUNDS, _derive(password, salt, _ROUNDS), user
        with self._db() as db:
            if reset:
                if not db.execute("UPDATE accounts SET salt=?,rounds=?,verifier=? WHERE user=?", args).rowcount:
                    raise ValueError("找不到账号。")
                db.execute("UPDATE grants SET epoch=? WHERE user=?", (secrets.token_hex(16), user))
            else:
                if not db.execute("INSERT OR IGNORE INTO accounts(salt,rounds,verifier,user) VALUES(?,?,?,?)",
                                  args).rowcount:
                    raise ValueError("账号已存在。")
            _admin(db, "reset-password" if reset else "add-user", user=user)

    def grant(self, project, user, role):
        _id(project)
        _id(user)
        if role not in ROLES:
            raise ValueError("未知角色。")
        with self._db() as db:
            try:
                db.execute("""INSERT INTO grants VALUES(?,?,?,?) ON CONFLICT(project,user)
                    DO UPDATE SET role=excluded.role, epoch=excluded.epoch""",
                           (project, user, role, secrets.token_hex(16)))
            except sqlite3.IntegrityError as exc:
                raise ValueError("请先创建项目和账号。") from exc
            _admin(db, "grant", project, user, role)

    def revoke(self, project, user):
        with self._db() as db:
            if not db.execute("DELETE FROM grants WHERE project=? AND user=?", (_id(project), _id(user))).rowcount:
                raise ValueError("未找到对应项目授权。")
            _admin(db, "revoke", project, user)

    def _grant(self, project, user):
        with self._db() as db:
            row = db.execute("SELECT role,epoch FROM grants WHERE project=? AND user=?", (project, user)).fetchone()
        if not row or row["role"] not in ROLES:
            raise PermissionError(_DENIED)
        return tuple(row)

    def validate_project(self, project):
        root = self.project_path(project)
        with self._db() as db:
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
                raise ValueError("项目尚未登记。")
        marker = json.loads(_inside(root / "project.json").read_text(encoding="utf-8"))
        if marker != {"format": 1, "project": project}:
            raise ValueError("项目标识或格式不匹配。")
        for name in ("data", "originals"):
            if not _inside(root / name).is_dir():
                raise ValueError("项目目录不完整。")
        for path in (root / "data").iterdir():
            _inside(path)
        _inside(root / "source_manifest.json")
        return root

    def bind(self, project, user):
        role, epoch = self._grant(_id(project), _id(user))
        self.validate_project(project)
        return ProjectSession(self, project, user, role, epoch)

    def authenticate(self, project, user, password):
        session = self.bind(project, user)
        session.login(user, password)
        return session

    def audit(self, project, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("查询条数需在 1 至 1000 之间。")
        path = _inside(self.project_path(project) / "data" / "audit.sqlite3")
        with self._db() as db:
            admin = [dict(r) for r in db.execute(
                "SELECT * FROM administration WHERE project=? ORDER BY rowid DESC LIMIT ?", (project, limit))]
        actions = []
        if path.is_file():
            with closing(sqlite3.connect(path)) as db:
                db.row_factory = sqlite3.Row
                actions = [dict(r) for r in db.execute("SELECT * FROM actions ORDER BY seq DESC LIMIT ?", (limit,))]
        return {"administration": admin, "actions": actions}


class ProjectSession:
    """One authenticated principal, grant epoch and optional external binding."""
    def __init__(self, store, project, user, role, epoch):
        self.store, self.project, self.actor = store, project, user
        self.role, self._epoch = role, epoch
        self.root = store.project_path(project)
        self._proof = None
        self._nonce = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._external_check = None
        self._closed = threading.Event()
        self._expires = float("inf")

    @property
    def expired(self):
        return self._closed.is_set() or time.monotonic() >= self._expires

    def expire_after(self, seconds):
        self._expires = min(self._expires, time.monotonic() + seconds)

    def close(self):
        self._closed.set()

    def accept_identity(self, check):
        """Trusted, verified identity provider only. No request can set this hook."""
        with self._lock:
            if not callable(check) or self._proof is not None or self._external_check is not None:
                raise PermissionError(_DENIED)
            self._external_check = check
            self.check()
        return self

    def check_grant(self):
        if (self.expired or self.store._grant(self.project, self.actor) != (self.role, self._epoch)
                or (self._external_check is not None and self._external_check() is False)):
            raise PermissionError(_DENIED)

    def check(self):
        if self._proof is None and self._external_check is None:
            raise PermissionError(_DENIED)
        self.check_grant()

    def login(self, user, password):
        if user != self.actor or not isinstance(password, str) or not 1 <= len(password) <= 256:
            raise PermissionError(_DENIED)
        proof = hmac.digest(self._nonce, password.encode("utf-8"), "sha256")
        with self._lock:
            if self._external_check is not None or self.expired:
                raise PermissionError(_DENIED)
            if self._proof is None:
                with self.store._db() as db:
                    row = db.execute("SELECT salt,rounds,verifier FROM accounts WHERE user=?", (user,)).fetchone()
                if not row or not hmac.compare_digest(_derive(password, row["salt"], row["rounds"]), row["verifier"]):
                    raise PermissionError(_DENIED)
                self.check_grant()
                self._proof = proof
            elif not hmac.compare_digest(proof, self._proof):
                raise PermissionError(_DENIED)
        self.check()

    @contextmanager
    def operation(self, action, data):
        """Record the start before dispatch. Never save arbitrary request fields."""
        self.check()
        op = secrets.token_hex(12)
        path = _inside(self.root / "data" / "audit.sqlite3")
        choice = data.get("decision", data.get("action"))
        decision = choice if choice in _DECISIONS else None
        ident = next((data[k] for k in ("id", "code", "target", "source", "event", "run_id")
                      if isinstance(data.get(k), str)), None)
        target = hashlib.sha256(ident.encode("utf-8")).hexdigest() if ident else None

        def record(outcome):
            with closing(sqlite3.connect(path, timeout=5)) as db, db:
                db.execute(_AUDIT)
                db.execute("""INSERT INTO actions(at,operation,actor,role,action,outcome,target,decision)
                              VALUES(?,?,?,?,?,?,?,?)""",
                           (_now(), op, self.actor, self.role, action, outcome, target, decision))
        record("started")
        try:
            self.check()
            yield
        except Exception:
            record("failed")
            raise
        else:
            record("ok")
