"""Create a checked source archive from Git HEAD. Never copy the working directory."""
import argparse
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "OntoVine"
REQUIRED = {
    "README.md", "README.zh-CN.md", "requirements.txt", "requirements-sso.txt", "server.py", "LICENSE.md", "NOTICE.md",
    "SECURITY.md", "CONTRIBUTING.md", ".github/workflows/ci.yml", "web/memory.html",
    "cookbook_transcript/LICENSE", "dream_runtime/LICENSE", "benchmarks/results/main.csv",
    "samples/formation_flash.json", "tools/scorecard.py", "tests/test_project.py",
    "web/login.html", "web/login.css", "web/login.js", "tools/identity.py", "tools/history.py",
    "team_memory/project_sessions.py", "team_memory/projects.py", "team_memory/oidc.py",
    "team_memory/calculation_match.py", "team_memory/calculation_history.py",
    "team_memory/dialogue.py", "team_memory/chat.py", "team_memory/chat_evidence.py",
    "team_memory/chat_claims.py", "team_memory/chat_history.py",
    "team_memory/chat_files.py", "team_memory/chat_file_text.py",
    "web/chat.html", "web/chat.js", "web/chat.css", "web/graph.js", "web/graph.css",
    "web/common.js", "web/style.css", "web/index.html", "web/app.js",
    "tests/chat.cjs", "tests/isolated_server.py", "tests/test_chat.py",
    "tests/test_chat_files.py", "tests/test_chat_history.py", "tests/test_chat_evidence.py",
    "docs/chat-files.md", "docs/chat-history.md", "docs/chat-evidence.md",
    "docs/chat.png", "docs/zh-CN/chat.png",
    "docs/history.md", "docs/identity.md", "docs/multiuser.md", "docs/calculations.md",
    "tools/backup.py", "tools/projects.py", "web/calculations.html", "web/calculations.js",
    "sdk/python/pyproject.toml", "sdk/python/ontovine/client.py", "sdk/python/ontovine/mcp_server.py",
}
LOCAL = {".git", ".venv", ".runtime", "data", "local", "dist", "_build",
         "artifacts", "__pycache__", "node_modules"}
CREDENTIAL = re.compile(rb"sk-[A-Za-z0-9_-]{24,}|gh[pors]_[a-zA-Z0-9]{30,}|-----BEGIN (?:\w+ )?PRIVATE KEY-----")


def check_archive(archive):
    files = set()
    for entry in archive.infolist():
        path = PurePosixPath(entry.filename)
        if (not path.parts or path.parts[0] != PREFIX or ".." in path.parts
                or "\\" in entry.filename or ":" in entry.filename
                or stat.S_ISLNK(entry.external_attr >> 16)):
            raise ValueError(f"Invalid archive path: {path}")
        rel = path.relative_to(PREFIX)
        if (LOCAL.intersection(rel.parts) or rel.parts[:2] == ("examples", "项目原件")
                or rel.name.startswith(".env")
                or re.search(r"\.(?:db|sqlite\d*)(?:-shm|-wal)?$|\.(?:log|onnx|key|pem|pyc|zip)$",
                             rel.name, re.I)):
            raise ValueError(f"Local-only path in source archive: {rel}")
        if entry.is_dir():
            continue
        if rel.as_posix() in files or CREDENTIAL.search(archive.read(entry)):
            raise ValueError(f"Duplicate path or possible credential: {rel}")
        files.add(rel.as_posix())
    if REQUIRED - files:
        raise ValueError(f"Missing files: {sorted(REQUIRED - files)}")
    return len(files)


def _snapshot_env():
    env = os.environ.copy()
    for key in list(env):
        if key.upper().startswith(("TEAM_", "ONTOVINE_", "PYTHONPATH", "DEEPSEEK_", "OPENAI_")):
            del env[key]
    return env


def _verify_browser(folder):
    # Launch both the UI test and its Python fixture from the extracted tree.
    env = _snapshot_env()
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    modules = [str(ROOT / "node_modules"), env.get("NODE_PATH")]
    env["NODE_PATH"] = os.pathsep.join(filter(None, modules))
    (folder / "artifacts/screenshots").mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", "tests/chat.cjs"], cwd=folder, env=env, check=True, timeout=180)


def verify_snapshot(folder, *, browser=False):
    env = _snapshot_env()
    for cmd in (["tools.scorecard"], ["unittest", "tests.test_project", "tests.test_ontology_pairs",
                                     "tests.test_memory_mainline", "tests.test_calculations",
                                     "tests.test_backup", "tests.test_project_access", "tests.test_sdk",
                                     "tests.test_concurrent_review", "tests.test_model_service",
                                     "tests.test_dialogue_history", "tests.test_calculation_history",
                                     "tests.test_chat", "tests.test_chat_files",
                                     "tests.test_chat_history", "tests.test_chat_evidence",
                                     "tests.test_multiuser", "tests.test_oidc", "tests.test_readme"]):
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", *cmd],
                       cwd=folder, env=env, check=True)
    if browser:
        _verify_browser(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--browser", action="store_true",
                        help="Run the Playwright chat test against the extracted package.")
    args = parser.parse_args()
    git = ["git", "-C", str(ROOT)]
    commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{PREFIX}-{commit[:12]}.zip"
    with TemporaryDirectory(dir=dest) as tmp:
        bundle = Path(tmp) / target.name
        subprocess.run([*git, "archive", "--format=zip", f"--prefix={PREFIX}/",
                        f"--output={bundle}", commit], check=True)
        with ZipFile(bundle) as archive:
            count = check_archive(archive)
            archive.extractall(tmp)
        verify_snapshot(Path(tmp) / PREFIX, browser=args.browser)
        digest = sha256(bundle.read_bytes()).hexdigest()
        bundle.replace(target)
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii", newline="\n")
    print(f"Verified {count} files from {commit}\n{target}\nSHA256 {digest}")


if __name__ == "__main__":
    main()
