"""离线检查精简请求前后的旧库引文、版本和权限边界。"""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from formation.analyzer import from_document
from formation.model_context import RequestViews, projected
from formation.organizer_compare import compare_memories
from formation.organizer_links import propose_links
from formation.organizer_ontology import propose_ontology
from formation.version_dependencies import pin_record
from tests.test_organizer_compare import existing, handoff


def report(*, verified=False, **changes):
    old = existing("本版允许批量导出。", name="原件手册", version=7, **changes)
    facts = {"问题": "相同", "条件": "收窄原范围", "结论": "范围内保留",
             "依据关系": "已核实同源"} if verified else {}
    result = compare_memories("如何批量导出？", [handoff("说明", "仅内部终端允许批量导出。")],
                              existing=[old], recall=lambda *_: ["K1"], verify=lambda *_: facts)
    return propose_ontology(result)


class OldEvidence(unittest.TestCase):
    def test_bound_old_record_requires_current_authorized_document(self):
        text = "本版允许批量导出。"
        doc = from_document("原件手册", 1, {"表1": text, "表2": "无关内容。"})
        old = pin_record(existing(text, name="原件手册", version=7), doc)
        for current in ([], [from_document("原件手册", 2, {"表1": text})], [doc]):
            model = Mock(return_value={"知识关联": []})
            compared = compare_memories("如何导出？", [handoff("说明", "仅内部终端允许批量导出。")],
                                        existing=[old], current_sources=current, recall=lambda *_: ["K1"])
            propose_links(propose_ontology(compared), discover=True,
                          model=RequestViews(True).wrap("06", model))
            if current != [doc]:
                model.assert_not_called()
                self.assertEqual(compared["旧记录"], [])
                continue
            model.assert_called_once()
            payload = model.call_args.args[1]
            self.assertNotIn("无关内容", str(payload))
            self.assertNotIn("原件绑定", str(payload))
            sent, = payload["旧记录"]
            self.assertEqual((sent["编号"], sent["版本"]), ("K1", 7))
            self.assertEqual(sent["原话依据"], [
                {"材料编号": "原件手册", "版本": 1, "位置": "表1", "摘句": text}])

    def test_record_and_source_versions_in_each_request_only(self):
        for verified in (True, False):
            for compact in (True, False):
                with self.subTest(verified=verified, compact=compact):
                    source = report(verified=verified)
                    old = source["旧记录"][0]
                    old["内部标记"] = "不交给模型"
                    old["原话依据"].extend([
                        {"位置": "表2", "摘句": "仅批量。", "材料编号": "原件手册"},
                        {"位置": "表3", "摘句": "手动导出。", "版本": 1},
                        {"位置": "表4", "摘句": "可导出。", "材料编号": "原件手册", "版本": 1,
                         "来源类型": "原件", "起": 0, "止": 4}])
                    before = deepcopy(source)
                    model = Mock(return_value={"知识关联": []})
                    out = propose_links(source, discover=not verified,
                                        model=RequestViews(compact).wrap("06", model))
                    model.assert_called_once()
                    payload = model.call_args.args[1]
                    sent, = payload["旧记录"]
                    self.assertEqual((sent["编号"], sent["版本"]), ("K1", 7))
                    self.assertNotIn("不交给模型", str(payload))
                    self.assertEqual(sent["原话依据"], [
                        dict(ref, 材料编号="原件手册", 版本=1) for ref in old["原话依据"]])
                    sent["原话依据"][0]["版本"] = "改动请求"
                    self.assertEqual(source, before)
                    self.assertEqual(out["旧记录"], before["旧记录"])

    def test_conflicts_or_wrong_kind_never_sent(self):
        for verified in (True, False):
            for change in ({"材料编号": "其他"}, {"版本": 2}, {"版本": "1"}, {"版本": True},
                           {"版本": 1.0}, {"版本": None}, {"来源类型": "工具返回"},
                           {"内部标记": "不交给模型"}):
                with self.subTest(change=change, verified=verified):
                    source = report(verified=verified)
                    refs = source["旧记录"][0]["原话依据"]
                    refs.append({**refs[0], **change})
                    model = Mock()
                    out = propose_links(source, discover=not verified,
                                        model=RequestViews(True).wrap("06", model))
                    model.assert_not_called()
                    self.assertFalse(out["知识关联"] or out["关联提案"])

    def test_old_version_type_or_unapproved_source_field_blocks_request(self):
        for verified in (True, False):
            for field in ("旧版本", "来源"):
                with self.subTest(verified=verified, field=field):
                    source = report(verified=verified)
                    if field == "旧版本":
                        source["对照"][0]["旧版本"] = 7.0
                    else:
                        source["旧记录"][0]["来源"]["内部标记"] = "不交给模型"
                    model = Mock()
                    propose_links(source, discover=not verified, model=model)
                    model.assert_not_called()

    def test_session_evidence_never_gets_document_defaults(self):
        for kind in ("人类", "工具返回"):
            ref = {"消息号": "m7", "来源类型": kind, "摘句": "本版允许批量导出。",
                   "原话SHA256": "a" * 64, "发言人": "原件"}
            if kind == "工具返回":
                ref.update(调用号="c2", 状态="成功")
            source = report(来源={"会话号": "S", "线程号": "T", "轮次": "R"}, 原话依据=[ref])
            model = Mock(return_value={"知识关联": []})
            propose_links(source, discover=True, model=RequestViews(True).wrap("06", model))
            self.assertEqual(model.call_args.args[1]["旧记录"][0]["原话依据"], [ref])

    def test_denied_or_revoked_record_is_not_reintroduced(self):
        for change in ({"可读": False}, {"可见": False}, {"有效": False}, {"当前版本": 8}):
            with self.subTest(change=change):
                model = Mock()
                callback = RequestViews(True).wrap("06", model)
                denied = report(**change)
                self.assertEqual(denied["旧记录"], [])
                propose_links(denied, discover=True, model=callback)
                revoked = report()
                revoked["旧记录"][0].update(change)
                with self.assertRaises(ValueError):
                    propose_links(revoked, discover=True, model=callback)
                model.assert_not_called()

    def test_incomplete_source_or_wrong_version_type_keeps_record_source(self):
        for change in ({}, {"版本": True}, {"版本": 1.0}):
            row = report()["旧记录"][0]
            row["原话依据"][0].update(材料编号="原件手册", **change)
            for stage, data in (("04", {"旧记录": row, "新记录": deepcopy(row)}),
                                ("07", {"结论": [row]})):
                with self.subTest(stage=stage, change=change):
                    self.assertEqual(projected(stage, data), data)
