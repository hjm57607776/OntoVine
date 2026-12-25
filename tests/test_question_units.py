import unittest

from team_memory.memory_answer import answer


def status(question, *claims):
    rows = []
    for i, claim in enumerate(claims):
        ref = {"材料编号": "DOC", "版本": 1, "位置": "正文", "摘句": claim}
        rows.append(dict(id=f"r{i}", question="设备的运行条件", version=1,
                         claim=claim, refs=[ref], limits=[], explanations=[]))
    return answer(question, rows)["status"]


class QuestionUnitsTest(unittest.TestCase):
    def test_equivalent_units(self):
        for value, bound in [("4m/s", "6米每秒"), ("4 m/s", "6米/秒"),
                             ("4米每秒", "6 m/s"), ("0.4 MPa", "1兆帕"),
                             ("0.4MPa", "1 MPa"), ("4 L/min", "6升每分钟")]:
            with self.subTest(value=value, bound=bound):
                self.assertEqual(status(f"设备 F7 的指标为 {value} 时是否超限？",
                                        f"设备 F7 的指标不得超过 {bound}。"), "answered")

    def test_scale_case_and_compound_units(self):
        for value, bound in [("1mPa", "2MPa"), ("1 MPa", "2 mPa"),
                             ("1MPa", "2000千帕"), ("4m/s", "6 m/s²"),
                             ("4m/s", "6秒"), ("4 m/s", "6 mm/s")]:
            with self.subTest(value=value, bound=bound):
                self.assertEqual(status(f"设备 F7 的指标为 {value} 时是否超限？",
                                        f"设备 F7 的指标不得超过 {bound}。"), "no_evidence")

    def test_unit_does_not_supply_identity(self):
        for name in ("F8", "MPa", "P-2MPa", "s"):
            with self.subTest(name=name):
                self.assertEqual(status(f"设备 {name} 的压力为 1 MPa 时是否超限？",
                                        "设备 F7 的压力不得超过 2 MPa。"), "no_evidence")
        self.assertEqual(status("设备 F7 的压力为 1 MPa 时是否超限？",
                                "设备 F7 的压力不得超过 3 kPa。",
                                "设备 F8 的压力不得超过 2 MPa。"), "no_evidence")
        self.assertEqual(status("设备 F7 的压力为 1 MPa 时是否超限？",
                                "设备 F7 的压力不得超过 3 kPa。设备 F8 的压力不得超过 2 MPa。"),
                         "no_evidence")

    def test_only_bound_scope_contributes_identity(self):
        ref = {"材料编号":"D","版本":1,"位置":"正文","摘句":"测得压力上限为 2 兆帕。"}
        row = dict(id="x1",question="维护",claim=ref["摘句"],refs=[ref],version=1,explanations=[],
                   limits=[dict(claim="仅适用于型号 X2 的壳体，不适用于其他型号。",refs=[ref])])
        self.assertEqual(answer("X2 壳体的压力为 3 MPa，是否超限？",[row])["status"],"answered")
        self.assertEqual(answer("X3 壳体的压力为 3 MPa，是否超限？",[row])["status"],"no_evidence")
        row["limits"][0]["claim"]="此处不适用于型号 X2。"
        self.assertEqual(answer("X2 壳体的压力为 3 MPa，是否超限？",[row])["status"],"no_evidence")

    def test_reading_needs_measured_value(self):
        question = "泵 P-4 实测压力是多少 MPa？"
        self.assertEqual(status(question, "泵 P-4 实测压力为 2 兆帕。"), "answered")
        self.assertEqual(status("风机 F7 实测风速是多少米每秒？",
                                "风机 F7 实测风速为 3 m/s。"), "answered")
        for claim in ("泵 P-4 实测压力以 MPa 表示。", "泵 P-4 标称压力为 2 兆帕。",
                      "泵 P-4 实测压力为 2 千帕。", "泵 P-4 实测压力未记录，泵 P-5 实测压力为 2 兆帕。"):
            with self.subTest(claim=claim):
                self.assertEqual(status(question, claim), "no_evidence")
