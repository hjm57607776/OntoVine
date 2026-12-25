from unittest import TestCase
from team_memory.memory_reason_scope import check_scope, build_scope
from tests.test_memory_reason_scope import cite, item, plan, cond


class Record(TestCase):
    def test_quoted_list_of_gaps(self):
        a = cite(1, "室温记录为23℃。")
        b = cite(2, "报告没有给出采集日期。", "limit")
        b["摘句"] = "报告没有介绍校准台，也没有给出采集日期。"
        self.assertTrue(check_scope("请对照历史读数。",[a,b],[],plan([1,2]))["ok"])
        b["摘句"] = "报告没有介绍校准台，也没有给出采集日期时必须停用。"
        self.assertFalse(check_scope("请对照历史读数。",[a,b],[],plan([1,2]))["ok"])

    def test_past_reference_only(self):
        a=cite(1,"样本已完成测量。")
        b=cite(2,"本次试验仪器得到的温度为31℃。","limit")
        op=dict(id="v",op="abs",args=[dict(src=2,text="31℃")])
        p=plan([1,2],steps=[op],conditions=[cond(2,"","context")])
        self.assertTrue(check_scope("上次记录是多少？",[a,b],[],p)["ok"])
        self.assertFalse(check_scope("现在温度是多少？",[a,b],[],p)["ok"])
        self.assertFalse(check_scope("上次记录是多少？",[a,b],[],dict(p,steps=[]))["ok"])
        b["摘句"]="试验时必须保持温度为31℃。"
        self.assertFalse(check_scope("上次记录是多少？",[a,b],[],p)["ok"])

    def test_specific_record_does_not_migrate(self):
        a=cite(1,"冬季采样时的温度为12℃。")
        def check(label):
            t=item(a,"说法",主语="样品",关系="测得",宾语="温度",限定=label,极性="肯定")
            return check_scope("请复核原始数据。",[a],[t],plan([1],conditions=[cond(1,"原始数据")]))["ok"]
        self.assertTrue(check("冬季温度12℃"))
        self.assertFalse(check("夏季温度12℃"))
        self.assertFalse(check("冬季温度13℃"))
        self.assertFalse(check("冬季温度上限12℃"))
