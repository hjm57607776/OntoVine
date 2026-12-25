import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from team_memory.dream_workflow import execute, batches
from team_memory.dream_history import unsupported_condition
from team_memory.memory_dream import sample_transcript
from team_memory.memory_hub import MemoryHub


class HostedLead(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.h=MemoryHub(self.path/'db.sqlite3','member')
        self.act=lambda op,**kw:self.h.route(op,dict(space="demo",**kw))

    def test_official_phases_on_checked_records(self):
        self.act('form',case="2")
        for row in self.act("state")["pending"]:
            self.act("decide",decision="accept",checked=True,id=row["id"])
        rows=self.act("state")["visible"]
        run=self.path/"isolated"
        out=execute(batches(rows),directory=run)
        self.assertEqual(out["workflow"]["inputs_processed"],2)
        self.assertEqual(out["workflow"]["index_entries"],1)
        self.assertIn("1/2",str(out["pages"]))
        self.assertIn("2/3",str(out["pages"]))
        task=json.loads((run/"threads"/"organizer.task.json").read_text(encoding="utf8"))
        self.assertNotIn("1/2",str(task))
        self.assertNotIn("原话",str(task))
        self.assertFalse(out["changed"])
        self.assertTrue(self.act("cycle")["directory"]["workflow"]["organized"])

    def test_retry_survives_organizer(self):
        from team_memory.memory_cycle import checked_review
        calls=[]
        def malformed(system, payload):
            calls.append(True)
            return 'invalid'
        result=execute([sample_transcript()],model=malformed,wrapper=checked_review)
        self.assertEqual(len(calls),2)
        self.assertEqual(result["model_status"],"fallback")
        self.assertTrue(result["retried"])
        self.assertTrue(result["suggestions"])
        self.assertFalse(result["changed"])

    def test_partial_failure_does_not_drop_good_input(self):
        a=sample_transcript()
        result=execute([{},a],group_size=1)
        self.assertTrue(result["workflow"]["organized"])
        self.assertEqual(len(result["workflow"]["failures"]),1)
        self.assertEqual(result["workflow"]["inputs_processed"],1)
        self.assertEqual(result["suggestions"][0]["target"],"A.draft_speed")
        self.assertFalse(result["changed"])

    def test_missing_node_is_not_accepted_as_success(self):
        self.act("form",case="3")
        row=self.act("state")["pending"][0]
        self.act("decide",decision="accept",checked=True,id=row["id"])
        with patch('team_memory.dream_workflow.shutil.which',return_value=None):
            self.assertTrue(self.act("state")["visible"])
            with self.assertRaises(ValueError):self.act("scan")
            self.assertTrue(self.act("ask",question="如何导出 CSV？")["used_ids"])

    def test_replay_requires_existing_authorization(self):
        self.act("form",case="3")
        row=self.act("state")["pending"][0]
        self.act("decide",decision="accept",checked=True,id=row["id"])
        self.act("scan")
        self.assertTrue(self.act("cycle")["directory"]["pages"])
        args=dict(target="产品手册",reason="检查版本")
        token=self.act("preview",**args)["token"]
        self.act("apply",**args,token=token,checked=True)
        self.assertFalse(self.act("cycle")["directory"])
        self.assertFalse(self.act("ask",question="如何导出 CSV？")["citations"])

    def test_heldout_extra_assumption_fails_to_become_a_fact(self):
        quote=["常温下可通过本机终端读取已缓存的记录。"]
        self.assertTrue(unsupported_condition("该功能是否处于静默授权的工作模式？",quote))
        self.assertTrue(unsupported_condition("需要满足生物识别前提。",quote))
        self.assertFalse(unsupported_condition("仅适用于本机终端。",quote))
        self.assertFalse(unsupported_condition("是否处于静默授权状态？",quote,"静默授权状态能使用吗？"))

    def test_task_choice_does_not_grant_solver_actions(self):
        self.act("form",case="2")
        for row in self.act("state")["pending"]:
            self.act("decide",decision="accept",checked=True,id=row["id"])
        query=dict(task="calculation",question="管道里已知正中最大速度，截面平均速度怎么估？")
        for role in ["member","newcomer"]:
            r=MemoryHub(self.path/"db.sqlite3",role).route("ask",dict(space="demo",authorized=True,**query))
            self.assertTrue(r["permissions"]["read"]["allowed"])
            self.assertFalse(r["permissions"]["advise"]["allowed"])
            self.assertFalse(r["permissions"]["execute"]["executed"])
