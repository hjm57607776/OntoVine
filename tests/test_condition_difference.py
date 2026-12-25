import unittest
from decimal import localcontext

from team_memory.memory_application import comparisons
from team_memory.memory_synthesis import interpret


def citation(claim, quote=None, n=1):
    return {"kind":"limit","n":n,"claim":claim,"摘句":claim if quote is None else quote}


class DifferenceTests(unittest.TestCase):
    question = "两个点的温度分别为 10 和 11 摄氏度，满足条件吗？"
    rule = "两点温度的绝对差小于1°C。"

    def test_strict_boundary_and_source(self):
        step, = comparisons(self.question, [citation(self.rule,"两者的绝对差<1摄氏度。")])
        self.assertFalse(step["satisfied"])
        self.assertEqual(step["operation"],"absolute_difference")
        self.assertEqual(step["given"],"1")
        self.assertEqual(step["expression"],"|10°C - (11°C)| = 1°C")
        self.assertEqual(step["inputs"],[dict(value=x,unit="°C",source="question") for x in ("10","11")])

    def test_adjacent_subject_and_inclusive_boundary(self):
        q="两套计算的无量纲系数分别是 0.21 和 0.22，是否达标？"
        claim="对比两套计算的无量纲系数，若绝对差不超过0.01则符合。"
        quote="无量纲系数的差值的绝对值≤0.01。"
        step, = comparisons(q,[citation(claim,quote)])
        self.assertEqual(step["given"],"0.01")
        self.assertEqual(step["unit"],"")
        self.assertTrue(step["satisfied"])

    def test_signed_operands_and_decimal_precision(self):
        with localcontext() as ctx:
            ctx.prec=3
            step, = comparisons("两组位移分别为-9.1234毫米与+0.8765mm。",
                                [citation("位移绝对差<10mm")])
        self.assertEqual(step["given"],"9.9999")
        self.assertTrue(step["satisfied"])
        self.assertIn("-9.1234mm - (+0.8765mm)",step["expression"])

    def test_shared_metric_and_duplicate_sources(self):
        q="若A点与B点的温度分别为10℃、11摄氏度，是否符合？"
        claim="比较两点的温度，若其绝对差小于1摄氏度则符合。"
        step, = comparisons(q,[citation(claim,self.rule),citation(self.rule,n=2)])
        self.assertEqual(step["refs"],[1,2])
        self.assertFalse(step["satisfied"])

    def test_ambiguous_values_and_metrics(self):
        for q in ("温度和压力分别为10和11摄氏度", "温度分别为10K与11°C",
                  "温度分别为10°C和11", "温度分别为10和11摄氏度每秒",
                  "温度分别为10和11和12摄氏度", "温度分别为10和11°C，另有12°C",
                  "温度分别为约10和11摄氏度", "环境温度分别为10和11摄氏度",
                  "温度分别为10至11摄氏度", "温度分别为10和11°C左右",
                  "不要求温度分别为10和11°C"):
            with self.subTest(q=q):
                self.assertEqual(comparisons(q,[citation(self.rule)]),[])

    def test_require_consistent_double_support(self):
        for quote in ("","温度相对差小于1°C","温度绝对差≤1°C","温度绝对差<1K",
                      "压力绝对差<1°C","对比压力，绝对差小于1°C","温度绝对差<-1°C",
                      "温度小于1°C","温度绝对差<1°C或超过3°C","不要求温度的绝对差小于1°C"):
            with self.subTest(quote=quote):
                self.assertEqual(comparisons(self.question,[citation(self.rule,quote)]),[])
        self.assertEqual(comparisons(self.question,[citation("绝对差小于1°C")]),[])
        self.assertEqual(comparisons(self.question,[citation(self.rule),
                         citation("温度绝对差<2°C",n=2)]),[])
        self.assertEqual(comparisons("速度的变化率分别为1和2。",[citation("压力的变化率绝对差<3")]),[])

    def test_answer_and_audit_receive_identical_steps(self):
        payloads=[]
        def model(prompt,request):
            payloads.append(request["comparisons"])
            self.assertIn("absolute_difference",prompt)
            formula=request["comparisons"][0]["expression"]
            return {"sentences":[{"text":f"按题设，温度绝对差{formula}，不满足小于1°C的条件。","refs":[1]}]}
        def audit(prompt,request):
            payloads.append(request["comparisons"])
            self.assertIn("absolute_difference",prompt)
            return {"verdicts":[{"i":1,"supported":True}]}
        result={"status":"answered","citations":[citation(self.rule)]}
        answer=interpret(self.question,result,model,verify=audit)
        self.assertEqual(answer["state"],"shown")
        self.assertEqual(payloads,[answer["comparisons"]]*2)
        for bad in ("按题设，温度绝对差为1°C。","按题设，|-10°C - (11°C)| = 1°C。"):
            def altered(prompt,request):
                return {"sentences":[{"text":bad,"refs":[1]}]}
            self.assertNotEqual(interpret(self.question,result,altered,verify=audit)["state"],"shown")
        self.assertEqual(len(payloads),2)

    def test_single_input_unchanged(self):
        step, = comparisons("温度为11摄氏度。",[citation("温度小于12摄氏度。")])
        self.assertEqual(step,dict(quantity="温度",given="11",unit="°C",absolute=False,
                                  operator="<",threshold="12",satisfied=True,refs=[1]))


if __name__=="__main__":
    unittest.main()
