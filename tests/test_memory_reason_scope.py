"""离线合成引用，检验跨范围和错误绑定，无模型调用。"""
import json
import unittest

from team_memory.memory_reason_scope import build_scope, check_scope


def cite(n, text, kind="claim", owner="私有编号"):
    return dict(n=n, id=owner, kind=kind, version=1, claim=text, 摘句=text,
                材料编号="私有资料", 版本=1, 位置=f"页{n}")


def item(c, kind, **fields):
    raw = {k: c[k] for k in ("材料编号", "版本", "位置", "摘句")}
    return dict(id="私有本体编号", kind=kind, candidate=dict(依据=["A"], **fields),
                used_ids=[c["id"]], blockers=[], evidence=[dict(编号="A", 原话依据=[raw])])


def plan(refs=(1,), mode="apply", **extra):
    return dict(mode=mode, refs=list(refs), **extra)


def cond(ref, quote, state="met"):
    return dict(ref=ref, state=state, quote=quote)


class ScopeTests(unittest.TestCase):
    def test_visible_only_and_no_source_identifiers(self):
        c = cite(1, "红光测定强度。")
        approved = item(c, "概念", 名称="强度", 上位="物理量")
        stale = dict(approved, used_ids=["另一记录"])
        hidden = item(dict(c, 版本=2), "概念", 名称="失效", 上位="")
        scope = build_scope([c], [approved, stale, hidden, dict(approved, 隔离=True),
                                  dict(approved, blockers=["暂停"]), dict(approved, status="pending")])
        self.assertEqual(scope["concepts"], [dict(name="强度", parent="物理量", refs=[1])])
        self.assertNotIn("私有", json.dumps(scope, ensure_ascii=False))
        self.assertFalse(build_scope([dict(c, 可读=False)], [approved])["concepts"])

    def test_denial_and_direction(self):
        c = cite(1, "红光激发蓝光。")
        rel = item(c, "关系", 名称="激发", 起点="红光", 终点="蓝光")
        no = item(c, "说法", 主语="红光", 关系="激发", 宾语="蓝光", 限定="通用", 极性="否定")
        self.assertTrue(check_scope("红光激发蓝光", [c], [rel], plan())["ok"])
        self.assertFalse(check_scope("蓝光激发红光", [c], [rel], plan())["ok"])
        self.assertFalse(check_scope("红光激发蓝光", [c], [no], plan())["ok"])
        self.assertTrue(check_scope("蓝光激发红光", [c], [no], plan(mode="contrast"))["ok"])

    def test_local_formula_and_scoped_alias(self):
        c = cite(1, "固定步长记为η。")
        b = dict(ref=1, term="固定步长", symbol="η")
        p = plan(bindings=[b])
        self.assertTrue(check_scope("固定步长", [c], [], p)["ok"])
        self.assertFalse(check_scope("固定步长记为η", [cite(1, "固定步长。")], [], p)["ok"])
        self.assertFalse(check_scope("固定步长", [c], [], plan(bindings=[dict(b, symbol="η2")]))["ok"])
        reviewed = item(c, "别名", 对应="固定步长", 原词="η", 范围="迭代法")
        self.assertFalse(check_scope("固定步长", [c], [reviewed], p)["ok"])
        self.assertTrue(check_scope("迭代法固定步长", [c], [reviewed], p)["ok"])

    def test_positive_limit_identifies_owner_but_negative_limit_does_not(self):
        cs = [cite(1, "取读数的两倍。"), cite(2, "仅适用于设备甲。", "limit")]
        p = plan(conditions=[cond(2, "设备甲")])
        self.assertTrue(check_scope("设备甲读数", cs, [], p)["ok"])
        self.assertFalse(check_scope("设备乙读数", cs, [], plan(conditions=[cond(2, "设备乙")]))["ok"])
        self.assertFalse(check_scope("不是设备甲读数", cs, [], p)["ok"])
        self.assertFalse(check_scope("设备甲读数", cs, [], plan())["ok"])
        cs[1] = cite(2, "设备甲不适用。", "limit")
        self.assertFalse(check_scope("设备甲读数", cs, [], plan(conditions=[cond(2, "设备甲", "excluded")]))["ok"])

    def test_exception_state_is_not_self_certifying(self):
        cs = [cite(1, "取两倍。"), cite(2, "结冰时不得使用。", "limit")]
        p = plan(conditions=[cond(2, "结冰", "excluded")])
        self.assertFalse(check_scope("结冰时", cs, [], p)["ok"])
        self.assertFalse(check_scope("常温", cs, [], p)["ok"])
        self.assertTrue(check_scope("未结冰", cs, [], plan(conditions=[cond(2, "未结冰", "excluded")]))["ok"])

    def test_distinct_owners_in_steps_and_version_change(self):
        cs = [cite(1, "装置甲取2。"), cite(2, "装置乙取3。", owner="乙")]
        step = dict(id="s", op="mul", args=[dict(src=1, text="2"), dict(src=2, text="3")])
        self.assertFalse(check_scope("装置甲", cs, [], plan(steps=[step]))["ok"])
        self.assertFalse(check_scope("装置甲", cs, [], plan(mode="contrast", steps=[step]))["ok"])
        self.assertFalse(check_scope("装置甲", cs, [], plan([999]))["ok"])
        self.assertFalse(check_scope("产品3.1版", [cite(1, "产品3.0版")], [], plan())["ok"])

    def test_units_and_math_subscripts_are_not_models(self):
        c = cite(1, "计算 x_2 和 P₁，压力为 20 MPa。")
        self.assertTrue(check_scope("压力为 5 MPa，求 x_2。", [c], [], plan())["ok"])

    def test_bound_as_comparison_not_premise(self):
        cs = [cite(1, "比较温度。"), cite(2, "温度低于30°C。", "limit")]
        step = dict(id="s", op="<", args=[dict(src="q", text="25°C"), dict(src=2, text="30°C")])
        p = plan(steps=[step], conditions=[cond(2, "", "context")])
        self.assertTrue(check_scope("温度25°C", cs, [], p)["ok"])
        self.assertFalse(check_scope("温度25°C", cs, [], dict(p, steps=[]))["ok"])

    def test_qualifier_is_not_a_class_axiom(self):
        c = cite(1, "传输信号。")
        st = item(c, "说法", 主语="光纤", 关系="传输", 宾语="信号", 限定="低温", 极性="肯定")
        self.assertFalse(check_scope("常温", [c], [st], plan(conditions=[cond(1, "常温")]))["ok"])
        self.assertTrue(check_scope("低温", [c], [st], plan(conditions=[cond(1, "低温")]))["ok"])


if __name__ == "__main__":
    unittest.main()
