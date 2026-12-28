"""Local fixture for browser tests. Only disposable credentials and storage."""
import json
import os
import time
from unittest.mock import patch
from tempfile import TemporaryDirectory

from server import project_server
from team_memory.projects import ProjectStore
from team_memory import memory_hub


def seed_source(path):
    sample = memory_hub.examples()[2]
    replies = iter(sample["calls"].values())

    def replay(system, payload):
        text = next(replies)
        if "材料编号" in payload and "批次" in text:
            return json.dumps(dict(批次=[payload["材料编号"]], 整理=True), ensure_ascii=False)
        return text

    replay.name = "fixture"
    hub = memory_hub.MemoryHub(path, "member", model_port=replay)
    hub.route("form", dict(space="team", send=True, question=sample["question"],
                              message="\n".join(sample["documents"]["产品手册"].values())))


def slow_call(call, rec, system, payload):
    print("waiting", flush=True)
    for _ in range(400):
        time.sleep(.025)
        call.guard()
    raise AssertionError("withdrawal did not interrupt the long-running job")


def main():
    with TemporaryDirectory() as home:
        store = ProjectStore(home)
        root = store.create("trial")
        seed_source(root / "data/materials.sqlite3")
        store.add_user("reviewer", os.environ.pop("TEST_LOGIN"))
        store.grant("trial", "reviewer", "member")
        with patch.object(memory_hub, "_flash", side_effect=slow_call), \
                project_server(store, "trial", "reviewer") as app:
            print(app.url, flush=True)
            while not app.stopping:
                app.handle_request()


if __name__ == "__main__":
    main()
