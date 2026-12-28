"""Disposable login, dialogue and calculation data for the two-browser workflow."""
from contextlib import nullcontext
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from base64 import b64encode

from server import shared_project_server
from team_memory.calculations import CalculationDesk
from team_memory.evidence import Originals
from team_memory.library import BASE
from team_memory.projects import ProjectStore
from team_memory.session_records import SessionRecords


def prepare(store):
    root = store.create("flow")
    password = environ.pop("TEST_LOGIN")
    for actor in ("lin", "mei"):
        store.add_user(actor, password)
        store.grant("flow", actor, "member")
    path = root / "data/materials.sqlite3"
    files = Originals(root / "originals", manifest=root / "source_manifest.json")
    demo = Originals(BASE / "examples")
    args = dict(batch="A")
    for key, code in (("reference_code", "P1"), ("card_code", "A"), ("series_code", "A-CL")):
        src = demo.root / demo.record(code)["path"]
        args[key] = files.store(src.name, b64encode(src.read_bytes()).decode())["source"]["code"]
    history = SessionRecords(path.with_suffix(".sessions.sqlite3"))
    for name, actor, question, reply in [
        ("before", None, "旧项目没有署名的原始问题", "A 批 St 为 0.30。"),
        ("one", "lin", "A 批的 St 是多少？", "A 批 St 为 0.30。"),
        ("two", "lin", "A 批的频率是多少？", "A 批频率为 3。"),
        ("three", "mei", "另一位成员的私人提问", "A 批 St = 0.30。")
    ]:
        with history.turn(name, agent_name="Dialogue", model="simulation") as rec:
            if actor:
                rec.event("local.owner", actor=actor)
            rec.user(question)
            rec.message(reply)
    CalculationDesk(path, files, project=True).route("run", args, actor="mei")


def main():
    with TemporaryDirectory() as folder:
        store = ProjectStore(Path(folder))
        prepare(store)
        sso = environ.get("TEST_OIDC") == "1"
        issuer = nullcontext()
        if sso:
            from tests.test_oidc import simulated_provider
            issuer = simulated_provider(store, "lin")
        response = (dict(answer="A 批 St 为 0.30。", kind="none"), "fixture", {})
        with issuer, patch("team_memory.dialogue.flash", return_value=response), \
                shared_project_server(store, "flow", port=0, sso=sso) as app:
            thread = Thread(target=app.serve_forever, args=(.03,), daemon=True)
            thread.start()
            try:
                print(app.url, flush=True)
                input()
            finally:
                app.shutdown()
                thread.join(5)
        log = store.audit("flow")["actions"]
        for action, user in [("calculations/approve", "lin"), ("calculations/history_decide", "lin"),
                            ("calculations/apply", "mei"), ("calculations/restore", "mei"),
                            ("logout", "lin"), ("logout", "mei")]:
            if not any(r["actor"] == user and r["action"] == action and r["outcome"] == "ok" for r in log):
                raise AssertionError((action, user))


if __name__ == "__main__":
    main()
