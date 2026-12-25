"""只用自造原子，覆盖方向、证据、本体和不应产生正向边的情形。"""
import unittest
from itertools import product

from formation.grounded_relations import RelationExtractor, extract, review
from team_memory.ontology import initial


def atom(text):
    return dict(id="atom-2", bank="lab", seq=7, turn=8, role="user", text=text,
                date="2026-02-02", loc="notes:7", start=13, end=13 + len(text))


def catalog():
    sc = dict(initial(), v=9)
    sc["concepts"].update(
        Evidence=dict(label="实验报告", parent="Material", active=True),
        Raw=dict(label="测量原件", parent="Evidence", aliases=["原始附件"], active=True),
        Run=dict(label="标定工作", parent="Activity", active=True),
    )
    sc["relations"]["cites"] = dict(label="援引", aliases=["cites"], active=True,
                                   left="Activity", right="Evidence")
    return sc


class GroundedRelations(unittest.TestCase):
    def one(self, statement, status="candidate", schema=None):
        row = atom(statement)
        edge, = extract(row, schema=schema)
        self.assertEqual(status, edge["status"], edge)
        self.assertEqual(row["text"][edge["quote_start"]:edge["quote_end"]], edge["quote"])
        for field in ("subject", "object", "surface"):
            self.assertIn(edge[field], edge["quote"])
        return edge

    def test_registered_signatures(self):
        for predicate, text in {
            "answers": "主张甲回答问题乙。", "uses": "活动甲使用材料乙。",
            "applies": "活动甲采用方法乙。", "supports": "论证甲支持主张乙。",
            "basedOn": "论证甲依据材料乙。", "requires": "方法甲需要条件乙。",
            "learnedFrom": "经验甲源自活动乙。", "suggests": "经验甲提炼出方法乙。",
            "addresses": "案例甲针对研究问题乙。", "reviews": "决策甲评议方法乙。",
            "includes": "集合甲收录案例乙。", "documents": "经验甲记录论证乙。",
        }.items():
            with self.subTest(predicate=predicate):
                edge = self.one(text)
                self.assertEqual((predicate, "vocabulary"), (edge["predicate"], edge["ontology"]))

    def test_cross_product_of_initial_signatures(self):
        sc = initial()
        forms = dict(answers="回答", uses="使用", applies="采用", supports="支持",
                     basedOn="依据", requires="需要", learnedFrom="源自", suggests="提炼出",
                     addresses="针对", reviews="评议", includes="收录", documents="记录")
        classes = sc["concepts"]
        for key, relation in sc["relations"].items():
            for a, b in product(classes, repeat=2):
                text = classes[a]["label"] + "甲" + forms[key] + classes[b]["label"] + "乙。"
                fits = (a, b) == (relation["left"], relation["right"])
                edge = self.one(text, "candidate" if fits else "hold")
                self.assertEqual(key, edge["predicate"], text)

    def test_active_and_passive_direction(self):
        for text, expected in [
            ("报告乙由复核甲使用。", ("复核甲", "uses", "报告乙")),
            ("主张乙被论证甲支持。", ("论证甲", "supports", "主张乙")),
            ("A report was used by an experiment.", ("an experiment", "uses", "A report")),
            ("An argument is based on Dataset A.", ("An argument", "basedOn", "Dataset A")),
            ("Tool X implements Algorithm Y.", ("Tool X", "implements", "Algorithm Y")),
            ("某工具实现了某算法。", ("某工具", "implements", "某算法")),
            ("某算法由某工具实现。", ("某工具", "implements", "某算法")),
            ("Y is implemented in X.", ("X", "implements", "Y")),
            ("X implements Y.", ("X", "implements", "Y")),
            ("Noise is reduced by damping.", ("damping", "reduces", "Noise")),
            ("压差取决于高度。", ("压差", "dependsOn", "高度")),
            ("负载影响性能。", ("负载", "affects", "性能")),
            ("组件甲是装置乙的一部分。", ("组件甲", "partOf", "装置乙")),
        ]:
            with self.subTest(text=text):
                edge = self.one(text)
                self.assertEqual(tuple(edge[k] for k in ("subject", "predicate", "object")), expected)
                if edge["predicate"] == "implements":
                    self.assertEqual("local", edge["ontology"])

    def test_wrong_types_are_never_swapped_or_inferred(self):
        for text in ["报告乙使用实验甲。", "结论甲支持论证乙。", "实验甲采用报告乙。",
                     "算法甲实现工具乙。", "Method B is supported by Claim C.",
                     "Report B is applied by Experiment A.", "X supports Y.", "Report B uses X."]:
            with self.subTest(text=text):
                edge = self.one(text, "hold")
                self.assertTrue({"subject_type", "object_type"} & set(edge["reasons"]))

    def test_scoped_or_unsettled(self):
        for cue, text in [
            ("conditional", "如果参数固定，实验甲使用报告乙。"),
            ("conditional", "Experiment A used Dataset B only if stable."),
            ("question", "实验甲是否使用报告乙？"),
            ("question", "Does X implement Y"),
            ("modal", "Input X might affect output Y."),
            ("modal", "工具甲能实现算法乙。"),
            ("future", "X will implement Y by 2028."),
            ("future", "实验甲计划采用方法乙。"),
            ("ended", "X no longer implements Y."),
            ("complex", "X implements Y and Z."),
            ("multiple_actions", "实验甲使用报告乙支持主张丙。"),
            ("self_edge", "X implements X."),
            ("endpoint", "It implements Y."),
            ("change_amount", "浓度增加了两倍。"),
            ("change_amount", "Pressure was increased by 5 kPa."),
            ("ongoing", "Algorithm Y is being implemented in X."),
            ("voice", "X implemented by Y."),
        ]:
            with self.subTest(text=text):
                edge = self.one(text, "hold")
                self.assertIn(cue, edge["reasons"])
                self.assertEqual(text, edge["quote"])
                self.assertEqual("2026-02-02", edge["reference_time"])
                self.assertNotIn("invalid_at", edge)

    def test_negative_not_missing_evidence(self):
        for text in ["复核甲并未使用报告乙。", "报告乙没被复核甲使用。",
                     "The report was not used by the experiment.", "X didn't implement Y."]:
            with self.subTest(text=text):
                self.assertEqual("negative", self.one(text, "hold")["polarity"])
        for text in ["尚未观察到浓度影响温度。", "No evidence that A causes B.",
                     "并非没有证据表明试验甲采用方法乙。"]:
            with self.subTest(text=text):
                self.assertEqual("unknown", self.one(text, "hold")["polarity"])

    def test_no_link_from_similarity_profile_or_absent_endpoint(self):
        for text in ["实验甲和报告乙。", "算法甲与工具乙同名。", "Two values: P and p.",
                     "使用报告甲。", "我喜欢使用软件。", "My favorite library implements Y."]:
            with self.subTest(text=text):
                self.assertEqual([], extract(atom(text)))

    def test_real_ancestry_and_aliases(self):
        sc = catalog()
        engine = RelationExtractor(sc)
        for verb in ("使用", "援引", " cites "):
            edge, = engine.extract(atom("标定工作甲" + verb + "原始附件乙。"))
            self.assertEqual(("candidate", "Run", "Raw", 9),
                             tuple(edge[k] for k in ("status", "subject_type", "object_type", "schema_version")))
        self.one("标定工作甲援引材料乙。", "hold", sc)
        sc["relations"]["cites"]["active"] = False
        self.assertIn("inactive_relation", self.one("标定工作甲援引原始附件乙。", "hold", sc)["reasons"])

    def test_bad_hierarchies_and_ambiguous_names(self):
        for patch in (dict(active=False), dict(parent="Raw"), dict(parent="Missing")):
            sc = catalog()
            sc["concepts"]["Evidence"].update(patch)
            edge = self.one("标定工作甲援引原始附件乙。", "hold", sc)
            self.assertIn("invalid_lineage", edge["reasons"])
        sc = catalog()
        sc["concepts"]["Method"]["aliases"] = ["原始附件"]
        self.assertIn("ambiguous_type", self.one("标定工作甲援引原始附件乙。", "hold", sc)["reasons"])
        sc = catalog()
        sc["relations"]["other"] = dict(sc["relations"]["cites"])
        self.assertIn("ambiguous_action", self.one("标定工作甲援引原始附件乙。", "hold", sc)["reasons"])

    def test_local_verb_does_not_bypass_a_declared_signature(self):
        sc = catalog()
        sc["relations"]["builds"] = dict(label="实现", active=True, left="Run", right="Method")
        self.one("软件甲实现方法乙。", "hold", sc)
        self.assertEqual("builds", self.one("标定工作甲实现方法乙。", schema=sc)["predicate"])

    def test_exact_instances_and_repeated_names(self):
        sc = catalog()
        sc["nodes"] = [dict(label="Alpha", kind="Run"), dict(label="Beta", kind="Raw")]
        self.one("Alpha cites Beta.", schema=sc)
        sc["nodes"].append(dict(label="Beta", kind="Material"))
        self.one("Alpha cites Beta.", "hold", sc)

    def test_batch_policy_inherited_by_subclasses(self):
        sc = catalog()
        sc["concepts"]["Evidence"]["policy"] = "batch"
        text = "标定工作甲援引原始附件乙。"
        self.assertIn("batch_missing", self.one(text, "hold", sc)["reasons"])
        sc["nodes"] = [dict(label="标定工作甲", kind="Run", caseBatch="one"),
                       dict(label="原始附件乙", kind="Raw", caseBatch="two")]
        self.assertIn("batch_mismatch", self.one(text, "hold", sc)["reasons"])
        sc["concepts"]["Run"]["policy"] = "compare"
        self.one(text, schema=sc)
        sc["nodes"][0]["label"] = "报告甲"
        self.assertIn("conflicting_type", self.one("报告甲援引原始附件乙。", "hold", sc)["reasons"])

    def test_duplicate_and_directional_evidence(self):
        row = atom("P affects p. P affects p. p affects P. P does not affect p.")
        a, b, c = extract(row)
        self.assertEqual((a["subject"], b["subject"], c["status"]), ("P", "p", "hold"))
        self.assertEqual(2, len(a["occurrences"]))
        for start, end in a["occurrences"]:
            self.assertEqual(row["text"][start:end].strip(), "P affects p.")
        self.assertEqual(a, review(row, a))
        self.assertEqual("hold", review(row, dict(c, status="candidate", reasons=[]))["status"])

    def test_recheck_uses_original_source_and_current_schema(self):
        row = atom("实验甲使用报告乙。")
        edge, = extract(row)
        for field in ("bank", "loc", "role", "id", "date", "text"):
            self.assertEqual("hold", review(dict(row, **{field: "changed"}), edge)["status"])
        for field in ("subject", "predicate", "object", "quote", "surface", "object_type"):
            self.assertEqual("hold", review(row, dict(edge, **{field: "changed"}))["status"])
        self.assertEqual("hold", review(row, edge, schema=catalog())["status"])


if __name__ == "__main__":
    unittest.main()
