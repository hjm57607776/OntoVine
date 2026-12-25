import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import Mock
from copy import deepcopy
from team_memory.memory_application import comparisons, cited_inputs
from team_memory.memory_synthesis import interpret
from team_memory.memory_answer import answer
from team_memory.memory_hub import MemoryHub
from team_memory.memory_cycle import Cycle
from team_memory.dream_history import inspect_answer
from tests.test_memory_answer import card


def records(*claims):
    return [dict(n=i,id='M'+str(i),version=1,claim=claim,kind="claim",摘句=claim)
            for i,claim in enumerate(claims,1)]


def vote(*ok):
    return dict(verdicts=[dict(i=i,supported=flag,needed=i==1)
                          for i,flag in enumerate(ok,1)])


class DecimalApplications(unittest.TestCase):
    def test_interval_sides_are_atomic_and_individually_checked(self):
        for expression in ("2<α≤5", "5>=α>2","α∈(2,5]","α在区间(2,5]","α大于2且不超过5"):
            for value,want in ((2,[False,True]),(5,[True,True]),(6,[True,False])):
                steps=comparisons(f"α={value}，能用吗？",records(expression+"时可用。"))
                self.assertEqual([r["satisfied"] for r in steps],want,expression)
                self.assertEqual([r["operator"] for r in steps],[">","<="])
        steps=comparisons("若α=-2可用吗？",records("2≤|α|<5时可用。"))
        self.assertEqual([r["satisfied"] for r in steps],[True,True])

    def test_no_half_interval_or_stitched_bounds(self):
        for rule in ["2<α>5","5<α≤2","2<α≤2","α∈(2,未知]","α大于2或低于5"]:
            self.assertFalse(comparisons("α=3",records(rule)),rule)
        self.assertFalse(comparisons("α=3",records("α大于2","α低于5")))
        c=records("2<α≤5")
        self.assertFalse(comparisons("α=3",[dict(c[0],摘句="α≤5")]))
        self.assertFalse(comparisons("α=3",[dict(c[0],摘句="2≤α≤5")]))
        for q in ("α=2或α=4","α=2与α=3","α=2或3","α=2至3","α=2,3"):
            self.assertFalse(comparisons(q,c),q)

    def test_combined_operator_and_equivalent_unit_names(self):
        for units,name in (("kPa","千帕"),("MPa","兆帕")):
            r=records("压力达到或超过3"+name+"时报警。")
            upper,=comparisons("压力为3"+units+"，是否报警？",r)
            self.assertEqual((upper["satisfied"],upper["operator"]),(True,">="))
            self.assertTrue(cited_inputs("按题设压力为3"+name+"。",[1],[upper]))
        for rule in ("压力∈(2,5]千帕","2千帕<压力≤5千帕","压力高于2千帕且不超过5千帕"):
            self.assertEqual(len(comparisons("压力为3kPa",records(rule))),2)
            self.assertFalse(comparisons("压力为3MPa",records(rule)))
        self.assertFalse(comparisons("压力为3kPa",records("2兆帕<压力≤5千帕")))

    def test_truth_table_at_cutoff(self):
        for op,want in (("<",False),("≤",True),(">",False),("≥",True),
                        ("小于",False),("不低于",True),("大于",False),("不超过",True)):
            with self.subTest(op=op):
                r,=comparisons("若温差为0.100℃，可以继续吗？",records("温差"+op+"0.1°C时，方可继续。"))
                self.assertEqual(r["satisfied"],want)
                self.assertEqual(r["refs"],[1])

    def test_absolute_and_signed(self):
        for rule,ok in (("示值误差超过±0.5 ℃，则停用。",True),
                        ("误差绝对值不超过0.5℃时合格。",False),
                        ("误差大于-0.5℃时记录。",False)):
            step,=comparisons("测得误差为−0.6 ℃，应怎样处理？",records(rule))
            self.assertEqual(step["satisfied"],ok)
            self.assertEqual(step["given"],"-0.6")
        step,=comparisons("当 z=-0.09 时可以用吗？", records("当 |z|≤0.1时，该估计成立。"))
        self.assertTrue(step["satisfied"])
        self.assertTrue(step["absolute"])

    def test_conservative_units_uncertainty_multiple_values(self):
        c=records("压力小于2.1 MPa时才记录。")
        for value in ["2.0 kPa","2.0 Pa","2.0","2.0W","2.0MPa或2.3MPa","2.0 MPa±0.2MPa",
                      "2.0MPa以上","2.0MPa左右","约2.0 MPa","2.0 MPa，压力为1.8 MPa"]:
            self.assertEqual(comparisons("压力为"+value+"，能否记录？",c),[],value)
        for topic in ("出口压力","入口压力","压差"):
            self.assertFalse(comparisons(topic+"为2.0MPa，能否记录？",c))
        self.assertFalse(comparisons("压力为2.01MPa，能否记录？",c+records("压力小于2.0 MPa时才能记录。")))
        self.assertFalse(comparisons("波动为0.01，能投用吗？",records("波动低于1%才可投用。")))

    def test_reconciles_raw_and_reviewed_thresholds(self):
        c=records("温度高于4℃时，触发告警。")
        q="温度为5℃，是否告警？"
        for text in ["温度高于5℃时，触发告警。","温度不高于4℃时触发。","温度高于4K时触发。","编号高于4℃。"]:
            self.assertEqual(comparisons(q,[dict(c[0],摘句=text)]),[])
        self.assertEqual(comparisons(q,[dict(c[0],kind="explanation")]),[])
        self.assertEqual(comparisons(q,[dict(c[0],摘句="说明书"),dict(c[0],n=2)])[0]["refs"],[2])

    def test_multi_condition_does_not_choose_an_overall_decision(self):
        r=comparisons("温度为1℃，压力为3MPa，怎么处理？",
                      records("温度高于0℃且压力不超过2MPa时才运行。"))
        self.assertEqual({s["quantity"]:s["satisfied"] for s in r},{"温度":True,"压力":False})
        self.assertTrue(all("decision" not in s for s in r))

    def test_wrong_sign_unit_or_unmarked_premise_does_not_supply_a_number(self):
        steps=comparisons("误差为-0.7℃，如何处理？",records("误差超过±0.5℃时停用。"))
        self.assertTrue(cited_inputs("按题设，误差为−0.7°C，已超差。",[1],steps))
        for text in ["按题设，误差为0.7℃","按题设，误差为-0.7K","按题设，误差为-0.7","手册说误差为-0.7℃"]:
            self.assertFalse(cited_inputs(text,[1],steps))
        self.assertFalse(cited_inputs("按题设，误差为-0.7°C。",[2],steps))


class ApplicationAnswer(unittest.TestCase):
    def setUp(self):
        self.question="若压差为5kPa，能继续记录吗？"
        self.rows=[card("A1","压差记录条件","压差低于4kPa时才记录。","准则","行二")]
        self.data=answer(self.question,self.rows,model=lambda *_:dict(status='answered',selected=[1]))
        self.line="按题设，压差为5kPa，不满足低于4kPa的条件，不能记录。"

    def call(self, text, yes=True):
        self.generate=Mock(return_value={"sentences":[dict(text=text,refs=[1])]})
        self.review=Mock(return_value={"verdicts":[dict(i=1,supported=yes)]})
        return interpret(self.question,self.data,self.generate,verify=self.review)

    def test_cited_input_checked_without_promotion(self):
        old=deepcopy(self.data)
        out=self.call(self.line)
        self.assertEqual(out["state"],"shown")
        self.assertEqual(self.generate.call_count,1)
        self.assertEqual(self.review.call_count,1)
        step,=out["comparisons"]
        self.assertFalse(step["satisfied"])
        self.assertEqual(self.generate.call_args.args[1]["comparisons"],self.review.call_args.args[1]["comparisons"])
        self.assertEqual(self.data,old)
        self.assertNotIn("5kPa",self.data["citations"][0]["摘句"])

    def test_workbench_and_dream_use_original_quote_not_question_as_source(self):
        port=Mock(side_effect=[dict(status="answered",selected=[1]),
                               dict(sentences=[dict(text=self.line,refs=[1])]),
                               dict(verdicts=[dict(i=1,supported=True)])])
        port.name="offline-contract"
        with TemporaryDirectory() as td:
            h=MemoryHub(Path(td)/"bank.sqlite3","member",model_port=port)
            r=h._ask("team",dict(question=self.question,select=True,interpret=True),self.rows)
            self.assertEqual(r["interpretation"]["state"],"shown")
            self.assertEqual(port.call_count,3)
            self.assertIn("5kPa",r["interpretation"]["text"])
            self.assertNotIn("5kPa",r["answer"])
            cycle=Cycle(h.path,"team")
            history,=cycle._answers(self.rows)
            report=inspect_answer(history)
            self.assertFalse(report["changed"])
            self.assertIn(self.line,report["checks"][0]["observed"])
            self.assertNotIn("5kPa",report["checks"][0]["refs"][0]["摘句"])
            self.assertFalse(cycle._answers([]))

    def test_interval_through_workbench_and_history(self):
        rows=[card("A2","系数α的校正区间","当2<α≤5时，才可应用该校正。","适用范围","表甲")]
        port=Mock(side_effect=[dict(status="answered",selected=[1]),
                               dict(sentences=[dict(text="按题设，α=2不满足2<α，不能用该校正。",refs=[1])]),
                               dict(verdicts=[dict(i=1,supported=True)])])
        port.name="offline-contract"
        with TemporaryDirectory() as td:
            h=MemoryHub(Path(td)/"bank.sqlite3","member",model_port=port)
            r=h._ask("team",dict(question="当系数α=2时，能否应用校正？",select=True,interpret=True),rows)
            self.assertEqual(r["interpretation"]["state"],"shown")
            self.assertEqual([x["satisfied"] for x in r["interpretation"]["comparisons"]],[False,True])
            self.assertEqual(len(Cycle(h.path,"team")._answers(rows)),1)

    def test_quotes_not_enough_to_waive_rules_or_contradict_an_auditor(self):
        for sentence in ("手册记录压差为5kPa。","按题设，压差为-5kPa，应停用。",
                         "按题设，压差为5kPa，试验重复18次。","压差低于4kPa时才记录。"):
            self.assertNotIn("text",self.call(sentence),sentence)
        self.assertEqual(self.call("按题设，压差为5kPa，可以照常记录。",False)["state"],"unverified")
        self.data["truncated"]=True
        self.assertNotIn("text",self.call(self.line))
        self.assertNotIn("comparisons",self.generate.call_args.args[1])

    def test_all_direct_comparisons_stay_on_first_screen(self):
        a=dict(citations=records("温度低于3℃时停用。","流量大于1L/s时报警。","工位采用绿色。"),status="answered")
        model=lambda *_:dict(sentences=[dict(text="按题设，温度为2℃，低于3℃，应停用。",refs=[1]),
                         dict(text="按题设，流量为2L/s，大于1L/s，应报警。",refs=[2]),
                         dict(text="工位采用绿色。",refs=[3])])
        out=interpret("温度为2℃，流量为2L/s，该如何处理？",a,model,verify=lambda *_:vote(True,True,True))
        self.assertEqual(out["primary_refs"],[1,2])
        self.assertEqual(out["detail_refs"],[3])
