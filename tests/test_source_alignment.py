"""Offline workbench fixtures. No live model or archived response is used."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from team_memory.memory_hub import _transcript, workflow
from team_memory.memory_store import MemoryStore


class SourceAlignment(unittest.TestCase):
    fact = "Mira: We sent them paint, paper and chalk"
    line = fact + " — they prefer the blue set."
    caption = "[image caption] students painting a mural"

    def run_workbench(self, quote):
        docs = {"source": _transcript("source", self.line + "\n" + self.caption)}
        seen = {}

        def request(slot, system, payload):
            seen[slot] = (system, payload)
            if slot == "08":
                return dict(批次=[payload["材料编号"]], 整理=True)
            if slot in ("01", "03"):
                return dict(候选=[
                    dict(完整陈述="Mira 列举了寄出的颜料、纸和粉笔。",
                         原话依据=[dict(消息号="D1", 摘句=quote)]),
                    dict(完整陈述="图注描述学生在画壁画。",
                         原话依据=[dict(消息号="D2", 摘句=self.caption)]),
                ], 待澄清=[])
            if slot == "04":
                return dict(旧错已证实=False, 判定=8, 理由="A1 引 D1 寄送记录，A2 引 D2 图注，无法确定收件人。")
            if slot == "05":
                return dict(概念=[], 关系=[], 别名=[], 说法=[], 待核=[])
            if slot == "06":
                return dict(知识关联=[])
            if slot == "07":
                return dict(结论顺序=[c["编号"] for c in payload["结论"]], 暂缓=[])
            raise AssertionError(slot)

        out = workflow("What supplies were sent?", docs, docs, [], request, direct_groups=True)
        self.assertTrue(out["简报"]["草稿已交回"], out["轨迹"])
        for slot in ("01", "03"):
            system, payload = seen[slot]
            for cue in ("引文边界", "姓名前缀", "指代不明", "[image caption]"):
                self.assertIn(cue, system)
            self.assertEqual([r["原话"] for r in payload["本轮消息"]], [self.line, self.caption])
        self.assertEqual(seen["03"][1]["初稿"]["候选"][0]["原话依据"][0]["摘句"], quote)
        return out, docs

    def test_exact_fact_and_distinct_caption_can_be_saved_for_review(self):
        out, docs = self.run_workbench(self.fact)
        batch, = out["分析批次"]
        self.assertFalse(batch["挂起"] or batch["需补证"])
        fact, caption = [c["原话依据"][0] for c in batch["候选"]]
        self.assertEqual((fact["起"], fact["止"], fact["摘句"]), (0, len(self.fact), self.fact))
        self.assertEqual((caption["消息号"], caption["发言人"], caption["摘句"]),
                         ("D2", "原件", self.caption))
        with TemporaryDirectory() as tmp:
            self.assertTrue(MemoryStore(Path(tmp) / "test.sqlite3").save_draft(out, docs))

    def test_preference_or_invented_recipient_still_blocks_whole_draft(self):
        for quote, reason in ((self.line, "个人偏好"),
                              (self.fact.replace("them", "students"), "无法唯一定位")):
            with self.subTest(quote=quote), TemporaryDirectory() as tmp:
                out, docs = self.run_workbench(quote)
                held, = out["分析批次"][0]["挂起"]
                self.assertIn(reason, "".join(held["疑点"]))
                with self.assertRaisesRegex(ValueError, "挂起"):
                    MemoryStore(Path(tmp) / "test.sqlite3").save_draft(out, docs)
