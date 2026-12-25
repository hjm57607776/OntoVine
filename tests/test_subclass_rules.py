"""独立教学样例。直接运行本文件可重建报告，单元测试只在内存运行。"""
import json
import sys
from pathlib import Path
from unittest import TestCase

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / ".runtime") if sys.prefix == sys.base_prefix else str(HERE.parent))
try:
    import owlrl
    import pyshacl
    import rdflib
    from rdflib import Graph, Namespace, RDF, RDFS, SH
finally:
    sys.path.pop(0)


NS = Namespace("urn:teaching:simulation:")
PREFIX = """
@prefix : <urn:teaching:simulation:> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""
CLASSES = """
:稳态计算 rdfs:subClassOf :仿真计算 .
:非稳态计算 rdfs:subClassOf :仿真计算 .
:自适应时间步的非稳态计算 rdfs:subClassOf :非稳态计算 .
"""
SHAPES = """
:共用要求 a sh:NodeShape ; sh:targetClass :仿真计算 ;
    sh:property [ sh:path :工况编号 ; sh:minCount 1 ; sh:minLength 1 ] .
:非稳态要求 a sh:NodeShape ; sh:targetClass :非稳态计算 ;
    sh:property [ sh:path :物理时间推进方式 ; sh:minCount 1 ; sh:minLength 1 ] .
:自适应要求 a sh:NodeShape ; sh:targetClass :自适应时间步的非稳态计算 ;
    sh:property [ sh:path :步长调整依据 ; sh:minCount 1 ; sh:minLength 1 ] .
:时间类型 a sh:NodeShape ; sh:targetClass :仿真计算 ;
    sh:severity sh:Warning ; sh:message "时间类型待核" ;
    sh:or ( [ sh:class :稳态计算 ] [ sh:class :非稳态计算 ] ) .
"""
CASES = """
:A a :稳态计算 ; :攻角度 5 ; :工况编号 "A" ; :伪时间推进方式 "局部伪时间迭代" .
:B a :非稳态计算 ; :攻角度 5 ; :工况编号 "B" ; :伪时间推进方式 "局部伪时间迭代" .
:C a :非稳态计算 ; :攻角度 5 ; :工况编号 "C" ; :物理时间推进方式 "定步长" .
:D a :自适应时间步的非稳态计算 ; :攻角度 5 ; :工况编号 "D" ;
    :物理时间推进方式 "变步长" ; :步长调整依据 "按局部误差估计调整" .
:E a :自适应时间步的非稳态计算 ; :攻角度 5 ; :工况编号 "E" ; :物理时间推进方式 "变步长" .
:F a :自适应时间步的非稳态计算 ; :攻角度 5 .
:G a :仿真计算 ; :攻角度 5 ; :工况编号 "G" ; :伪时间推进方式 "局部伪时间迭代" .
:H a :稳态计算 ; :攻角度 5 .
"""


def graph(ttl):
    return Graph().parse(data=PREFIX + ttl, format="turtle")


def run_sample(expand=True):
    data, hierarchy = graph(CASES), graph(CLASSES)
    classes = set(hierarchy.subjects(RDFS.subClassOf)) | {NS.仿真计算}
    supplied = dict(data.subject_objects(RDF.type))
    if expand:
        inferred = data + hierarchy
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(inferred)
        # 只传回实例类别。不给 SHACL 子类图，避免把它自身的子类匹配当作 OWL 推理结果。
        for subject in supplied:
            for cls in set(inferred.objects(subject, RDF.type)) & classes:
                data.add((subject, RDF.type, cls))
    _, results, _ = pyshacl.validate(data, shacl_graph=graph(SHAPES), inference="none")
    rows = {}
    for subject, direct in sorted(supplied.items()):
        missing, warnings = [], []
        for item in results.subjects(SH.focusNode, subject):
            if results.value(item, SH.resultSeverity) == SH.Warning:
                warnings.append(str(results.value(item, SH.resultMessage)))
            else:
                missing.append(str(results.value(item, SH.resultPath)).removeprefix(NS))
        inherited = set(data.objects(subject, RDF.type)) - {direct}
        rows[str(subject).removeprefix(NS)] = {
            "给定类别": str(direct).removeprefix(NS),
            "输入": {str(p).removeprefix(NS): o.toPython()
                     for p, o in sorted(data.predicate_objects(subject)) if p != RDF.type},
            "推得父类": sorted(str(c).removeprefix(NS) for c in inherited),
            "缺项": sorted(missing), "提示": warnings,
            "结果": "缺项" if missing else "待核" if warnings else "通过",
        }
    return rows


class TestSubclassRules(TestCase):
    def test_inheritance_and_counterexamples(self):
        rows = run_sample()
        self.assertEqual({r["输入"]["攻角度"] for r in rows.values()}, {5})
        self.assertEqual(rows["A"]["推得父类"], ["仿真计算"])
        self.assertEqual(rows["A"]["结果"], "通过")
        self.assertEqual(rows["B"]["缺项"], ["物理时间推进方式"])
        self.assertEqual(rows["C"]["结果"], "通过")
        self.assertEqual(rows["D"]["结果"], "通过")
        self.assertEqual(rows["E"]["缺项"], ["步长调整依据"])
        self.assertCountEqual(rows["F"]["推得父类"], ["非稳态计算", "仿真计算"])
        self.assertCountEqual(rows["F"]["缺项"], ["工况编号", "物理时间推进方式", "步长调整依据"])
        self.assertEqual(rows["G"]["推得父类"], [])
        self.assertEqual(rows["G"]["结果"], "待核")
        self.assertEqual(rows["G"]["提示"], ["时间类型待核"])
        self.assertEqual(rows["H"]["缺项"], ["工况编号"])
        self.assertEqual(run_sample(expand=False)["F"]["缺项"], ["步长调整依据"])


if __name__ == "__main__":
    report = {
        "范围": "团队演示规范。全部算例为虚构的 5° 工况，未修改正式本体。",
        "版本": {"owlrl": owlrl.__version__, "pyshacl": pyshacl.__version__, "rdflib": rdflib.__version__},
        "方法": "OWL RL 推得实例的父类，再用 SHACL 核对各类规定的记录项。时间类型未知时单独提示待核。",
        "实测": run_sample(),
        "对照": {"说明": "关闭 OWL RL 且不提供子类图，同一 F 算例只能触发自身类别的要求。",
                 "F": run_sample(expand=False)["F"]},
        "局限": "类别由样例给定，未验证自动分类。只检查字段存在且非空，不能判断填写正确或仿真收敛。",
    }
    (HERE / "formation32" / "subclass_rules.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
