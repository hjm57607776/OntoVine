"""直接启动固定哈希的 Node Lead，在临时目录中交付模拟角色回复。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest


RUNTIME = Path(__file__).resolve().parents[1] / "dream_runtime"
NODE = shutil.which("node")
EXPECTED = "2e3d52ca2ff61559cb35a5400886b8606b74c804698bb02e4de5e7f35fd9431b"


def read(path):
    return json.loads(path.read_bytes())


def deliver(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    # 短时扫盘占用不改变文件内容，仍按原子替换交给接收方。
    for attempt in range(6):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if os.name!="nt" or attempt==5:
                raise
            time.sleep(.025*(attempt+1))


@unittest.skipUnless(NODE, "本机需要 Node.js")
class DreamBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.threads = self.root / "threads"
        self.events = self.root / "events.jsonl"
        self.result = self.root / "workflow-result.json"
        self.manifest = self.root / "manifest.json"
        self.inputs = ["inputs/00.txt", "inputs/01.txt", "inputs/02.txt"]
        (self.root / "inputs").mkdir()
        for name in self.inputs:
            (self.root / name).write_text("只用作输入的原话。", encoding="utf-8")
        deliver(self.manifest, dict(files=self.inputs, memDir="memory", groupSize=2))

    def start(self, runtime=RUNTIME, timeout=6000):
        child = subprocess.Popen([NODE, str(runtime / "bridge.cjs")], cwd=self.root,
                                 env=dict(os.environ, DREAM_BRIDGE_TIMEOUT_MS=str(timeout)),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def stop():
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=5)
        self.addCleanup(stop)
        return child

    def finish(self, child, *, success=True):
        stdout, stderr = child.communicate(timeout=6)
        self.assertEqual(child.returncode == 0, success, stderr.decode(errors="replace"))
        if success:
            self.assertEqual(json.loads(stdout), read(self.result))
        return stderr

    def task(self, child, key):
        path = self.threads / f"{key}.task.json"
        until = time.monotonic() + 5
        # On Windows, a newly renamed task can be visible before its handle is readable.
        while True:
            try:
                return read(path)
            except (FileNotFoundError, PermissionError) as exc:
                if isinstance(exc, PermissionError) and os.name != "nt":
                    raise
                if time.monotonic() >= until or child.poll() is not None:
                    raise
                time.sleep(.01)

    def reply(self, key, **kwargs):
        deliver(self.threads / f"{key}.result.json", kwargs)

    def journal(self):
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()]

    def test_native_lead_groups_barrier_summary_isolation_and_replay_refusal(self):
        self.assertEqual(sha256((RUNTIME / "lead-workflow.js").read_bytes()).hexdigest(), EXPECTED)
        self.threads.mkdir()
        (self.root / "memory").mkdir()
        seed = self.root / "memory" / "_index.md"
        seed.write_text("保留本轮起点", encoding="utf-8")
        first = self.start()
        for key in ("00", "01"):
            task = self.task(first, key)
            self.assertEqual(task["agent"], "transcript-analyzer")
            self.assertIn(f"inputs/{key}.txt", task["brief"])
            self.assertIn("directory at memory.", task["brief"])
        second = self.start()
        self.assertIn(b"Recorded run", self.finish(second, success=False))
        self.reply("01", summary="前组私有摘要")
        time.sleep(.09)
        self.assertFalse((self.threads / "02.task.json").exists())
        self.reply("00", summary="已完成")
        self.assertIn("inputs/02.txt", self.task(first, "02")["brief"])
        self.assertFalse((self.threads / "organizer.task.json").exists())
        self.reply("02", summary="已完成")
        org = self.task(first, "organizer")
        self.assertEqual(org["agent"], "memory-organizer")
        self.assertEqual(org["schema"]["required"], ["index_entries", "changes"])
        self.assertNotIn("前组私有摘要", str(org))
        self.reply("organizer", index_entries=1, changes=["汇总完成"])
        self.finish(first)
        result = read(self.result)
        self.assertEqual(result, dict(inputs_expected=3, inputs_processed=3, failures=[], organized=True,
                                      index_entries=1, changes=["汇总完成"], organizer_error=None))
        self.assertEqual([x["info"] for x in self.journal() if x["event"] == "task"],
                         ["00", "01", "02", "organizer"])
        self.assertEqual(self.journal()[-1]["event"], "end")
        self.assertEqual(seed.read_text(encoding="utf-8"), "保留本轮起点")
        previous = self.events.read_bytes()
        self.finish(self.start(), success=False)
        self.assertEqual(previous, self.events.read_bytes())

    def test_failed_roles_still_follow_the_recorded_lead_result_contract(self):
        child = self.start()
        self.task(child, "01")
        self.reply("00", error="本篇未取得原件")
        self.reply("01", summary=123)
        self.task(child, "02")
        self.reply("02", summary="有效")
        self.task(child, "organizer")
        self.reply("organizer", index_entries=1, changes=[123])
        self.finish(child)
        out = read(self.result)
        self.assertEqual(out["inputs_processed"], 1)
        self.assertEqual([r["input"] for r in out["failures"]], self.inputs[:2])
        self.assertEqual(out["failures"][0]["reason"], "本篇未取得原件")
        self.assertFalse(out["organized"])
        self.assertIn("Bad return type organizer", out["organizer_error"])

    def test_host_values_change_only_the_initial_parameters_and_returns_stay_data(self):
        deliver(self.manifest, dict(files=self.inputs[-1:], memDir="草稿", groupSize=1))
        child = self.start()
        task = self.task(child, "00")
        self.assertIn("inputs/02.txt", task["brief"])
        self.assertIn("directory at 草稿.", task["brief"])
        self.assertTrue((self.root / "草稿").is_dir())
        text = "throw Error('reply text is data')"
        self.reply("00", summary=text, code=text)
        self.task(child, "organizer")
        self.reply("organizer", index_entries=0, changes=[text])
        self.finish(child)
        self.assertEqual(read(self.result)["changes"], [text])

    def test_timeout_is_fatal_without_an_organizer_or_success_record(self):
        child = self.start(timeout=180)
        self.assertIn(b"No result for", self.finish(child, success=False))
        self.assertEqual(self.journal()[-1]["event"], "failure")
        self.assertFalse(self.result.exists())
        self.assertFalse((self.threads / "organizer.task.json").exists())

    def test_reject_stale_threads_and_unsafe_manifest_before_dispatch(self):
        for value in (dict(groupSize=0), dict(files=["../outside.txt"]), dict(memDir="../old"),
                      dict(files=[self.inputs[0]] * 2), dict(code="unexpected")):
            cfg = dict(files=self.inputs, memDir="memory", groupSize=1)
            deliver(self.manifest, dict(cfg, **value))
            self.finish(self.start(), success=False)
            self.assertFalse(self.events.exists())
        deliver(self.manifest, cfg)
        self.threads.mkdir()
        self.reply("00", summary="过期结果")
        self.finish(self.start(), success=False)
        self.assertFalse(self.events.exists())
        self.assertFalse((self.threads / "00.task.json").exists())

    def test_tampered_workflow_never_runs(self):
        clone = self.root / "runtime"
        clone.mkdir()
        shutil.copyfile(RUNTIME / "bridge.cjs", clone / "bridge.cjs")
        (clone / "lead-workflow.js").write_bytes((RUNTIME / "lead-workflow.js").read_bytes() + b"\n")
        self.assertIn(b"Unrecognized workflow", self.finish(self.start(clone), success=False))
        self.assertFalse(self.events.exists())
        self.assertFalse(self.threads.exists())
