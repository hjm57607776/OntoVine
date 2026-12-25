"""模型视图只动副本。以下模型回调为离线检查，不评估真实提取质量。"""
from copy import deepcopy
import unittest

from formation.model_context import projected
from formation.lead_workflow import run_workflow
from tests.test_lead_improvements import QUESTION, doc, extract


class Views(unittest.TestCase):
    def test_views_preserve_evidence_flags_and_local_versions(self):
        trace = []
        def run(slim):
            def respond(stage, result):
                def model(system, payload):
                    trace.append((stage, deepcopy(payload)))
                    payload.clear()  # 传出的是独立副本
                    return result
                return model
            return run_workflow(QUESTION, {"手册": doc()}, analyzer_model=extract,
                compare_model=respond("04", {"判定":4,"理由":"限定使用范围","旧错已证实":False}),
                links_model=respond("06", {"知识关联":[{"依据编号":"A2","目标编号":"A1",
                                                       "关系":"限制","理由":"只允许归档内容。"}]}),
                composite_model=respond("07", {"结论顺序":["A1"],"暂缓":[]}),
                compact_context=slim)
        first = run(False)
        base = trace.copy()
        trace.clear()
        second = run(True)
        self.assertEqual(len(base),3)
        self.assertEqual([(s,projected(s,p)) for s,p in base], trace)
        self.assertEqual(first["复合草稿"], second["复合草稿"])
        self.assertEqual(first["整理报告"], second["整理报告"])
        self.assertEqual(first["简报"]["模型调用"], second["简报"]["模型调用"])
        stats = second["简报"]["精简请求"]
        self.assertEqual(set(stats), {"04","06","07"})
        self.assertTrue(all(s["原字节"]>s["发送字节"] for s in stats.values()))
        self.assertNotIn("候选:", str(trace))
        row = trace[-1][1]["结论"][0]
        self.assertFalse(row["可单独使用"])
        obj = row["限制"][0]
        self.assertFalse(obj["可作证据"])
        self.assertEqual(obj["原话依据"][0]["位置"], "第3页脚注")
        self.assertEqual(obj["原话依据"][0]["版本"], 2)
        self.assertEqual(obj["原话依据"][0]["材料编号"], "手册")
        self.assertIn("候选:", second["复合草稿"]["结论"][0]["版本"])

    def test_keep_record_version_tool_contents_and_missing_fields(self):
        ref = {"摘句":"工具超时","消息号":"m7","状态":"报错","轮次":"T1",
               "发言人":"计算工具","来源类型":"工具返回","原话SHA256":"abc"}
        card = {"编号":"K7","版本":"v2","原话依据":[ref],"完整陈述":"工具报错，工具超时。",
                "来源":{"会话号":"S9","线程号":"root","轮次":"T2"}}
        model_input = {"问题":"查询结果","旧记录":card,"新记录":deepcopy(card)}
        self.assertEqual(projected("04", model_input), model_input)
        for x in ["01","03","05","08"]:
            self.assertEqual(projected(x, model_input),model_input)

    def test_do_not_drop_source_if_any_quote_lacks_its_own_version(self):
        src = {"材料编号":"甲","版本":2}
        row = {"编号":"K1","版本":4,"来源":src,
               "原话依据":[{**src,"摘句":"有条件。"},{"材料编号":"甲","摘句":"仍待证。"}]}
        original = {"结论":[row]}
        copy = projected("07",original)
        self.assertEqual(copy,original)
        copy["结论"][0]["来源"]["版本"]=0
        self.assertEqual(src["版本"],2)

    def test_no_model_and_invalid_settings(self):
        with self.assertRaises(ValueError):
            run_workflow("查",{},compact_context="false")
        x = run_workflow("查",{},compact_context=True,budget=0)
        self.assertEqual(x["简报"]["精简请求"], {})
        self.assertEqual(x["简报"]["模型调用"],0)
