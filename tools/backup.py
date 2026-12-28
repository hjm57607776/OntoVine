"""Offline, verified project backups. Credentials and grants never travel with a project."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile

from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals, filename_ok, MAX_BYTES
from team_memory.projects import DEFAULT_HOME, ProjectStore, _id

INDEX = "backup.json"
META = ("project.json", "source_manifest.json")
MAX_FILES = 50000
MAX_TOTAL = 8 * 1024**3
MAX_JSON = 16 * 1024**2


def _allowed(name):
    parts = PurePosixPath(name).parts
    if (not parts or PurePosixPath(name).as_posix() != name or ".." in parts
            or "\\" in name or ":" in name or "\0" in name):
        return False
    if name in META:
        return True
    if len(parts) == 2 and parts[0] == "data":
        return bool(re.fullmatch(r"(?:materials(?:\.[a-z0-9-]+)*|audit)\.sqlite3", parts[1]))
    return (len(parts) >= 3 and parts[0] == "originals" and filename_ok(parts[-1])
            and ((parts[1] == "项目原件" and len(parts) == 4 and re.fullmatch("[0-9a-f]{64}", parts[2]))
                 or (parts[1] == "首轮样例" and all(re.fullmatch(r"[\w（）() -]+", p) for p in parts[2:-1]))))


def _inventory(root):
    found = {}
    for p in root.rglob("*"):
        if p.is_symlink() or p.is_junction() or p.resolve() != p:
            raise ValueError("备份目录不可包含链接。")
        if p.is_dir():
            continue
        name = p.relative_to(root).as_posix()
        if not p.is_file():
            raise ValueError("备份目录只允许普通文件。")
        base = re.sub(r"-(?:wal|shm|journal)$", "", name)
        if base != name and base.startswith("data/") and _allowed(base) and (root / base).is_file():
            continue  # SQLite backup incorporates WAL and never copies runtime sidecars.
        if not _allowed(name):
            raise ValueError("发现未登记的项目文件，已停止备份。")
        found[name] = p
    if not set(META) <= found.keys() or any(not (root / d).is_dir() for d in ("data", "originals")):
        raise ValueError("项目结构不完整。")
    return found


def _validate(root, project):
    marker = json.loads((root / "project.json").read_text("utf-8"))
    if marker != {"format": 1, "project": project}:
        raise ValueError("项目标识或格式不一致。")
    orig = Originals(root / "originals", manifest=root / "source_manifest.json")
    paths = set()
    for rec in orig.records():
        name = "originals/" + rec["path"]
        if not _allowed(name):
            raise ValueError("原件路径不符合项目结构。")
        orig.read(rec["code"], rec["version"])
        paths.add(name)
    if paths != {name for name in _inventory(root) if name.startswith("originals/")}:
        raise ValueError("存在未登记的原件。")
    # Run on the temporary copy only. It is never the live project.
    desk = CalculationDesk(root / "data/materials.sqlite3", orig)
    if desk.path.exists():
        desk.verify_sources()


def _db_copy(src, dest):
    if not src.stat().st_size:
        raise ValueError('数据库为空，不能备份。')
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as old, \
            closing(sqlite3.connect(dest)) as new:
        old.backup(new)


def _digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read(archive, root):
    root.mkdir(mode=0o700)
    for sub in ("data", "originals"):
        (root / sub).mkdir(mode=0o700)
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        names = {i.filename for i in infos}
        if (not {INDEX, *META} <= names or len(infos) > MAX_FILES
                or len({n.casefold() for n in names}) != len(infos)
                or sum(i.file_size for i in infos) > MAX_TOTAL):
            raise ValueError("备份目录不完整、文件名重复或超限。")
        for i in infos:
            n = i.filename
            if (i.orig_filename != n or i.is_dir() or stat.S_ISLNK(i.external_attr >> 16)
                    or (n != INDEX and not _allowed(n))
                    or (n.endswith(".json") and i.file_size > MAX_JSON)
                    or (n.startswith("originals/") and i.file_size > MAX_BYTES)):
                raise ValueError("备份中存在非法路径或文件。")
        meta = json.loads(z.read(INDEX))
        if (not isinstance(meta, dict) or meta.get("format") != 1 or not isinstance(meta.get("files"), dict)
                or set(meta["files"]) != names - {INDEX}):
            raise ValueError("备份清单与文件不一致。")
        project = _id(meta.get("project"))
        for n, expected in meta["files"].items():
            dest = root / n
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            if _digest(dest) != expected:
                raise ValueError("文件摘要与备份清单不一致。")
            if n.startswith("data/"):
                if not dest.stat().st_size:
                    raise ValueError("数据库为空。")
                with closing(sqlite3.connect(dest.as_uri() + "?mode=ro", uri=True)) as db:
                    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise ValueError("数据库完整性检查失败。")
    _validate(root, project)
    return dict(project=project, databases=sum(n.startswith("data/") for n in names),
                originals=sum(n.startswith("originals/") for n in names), files=len(names) - 1)


def verify(archive):
    with tempfile.TemporaryDirectory() as tmp:
        return _read(archive, Path(tmp).resolve() / "project")


def create(store, project, archive):
    dest = Path(archive).absolute()
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(store.home / "projects"):
        raise ValueError("请选择项目目录以外的新备份文件。")
    with store.exclusive(project) as root, tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        paths = _inventory(root)
        tmp = Path(tmp).resolve()
        saved = tmp / "backup.zip"
        meta = dict(format=1, project=project, created=datetime.now(timezone.utc).isoformat(), files={})
        with zipfile.ZipFile(saved, "x", zipfile.ZIP_DEFLATED) as z:
            for name, src in sorted(paths.items()):
                if name.startswith("data/"):
                    copy = tmp / src.name
                    _db_copy(src, copy)
                    src = copy
                meta["files"][name] = _digest(src)
                z.write(src, name)
            z.writestr(INDEX, json.dumps(meta, ensure_ascii=False))
        result = verify(saved)
        # Publish a complete archive only, with no clobber even for racing writers.
        os.link(saved, dest)
        return result


def restore(store, project, archive):
    with store.exclusive(project), tempfile.TemporaryDirectory(dir=store.home / "projects") as tmp:
        staged = Path(tmp).resolve() / "project"
        result = _read(archive, staged)
        if result["project"] != project:
            raise ValueError("请使用备份中登记的项目标识。")
        store.install_restored(project, staged)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", default=DEFAULT_HOME, type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "verify", "restore"):
        cmd = actions.add_parser(name)
        if name != "verify":
            cmd.add_argument("project")
        cmd.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "verify":
            result = verify(args.archive)
        else:
            method = create if args.action == "create" else restore
            result = method(ProjectStore(args.home), args.project, args.archive)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, zipfile.BadZipFile, LookupError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
