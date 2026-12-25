"""回答前的候选范围与最终引文范围分别核对，全部材料均为虚构。"""
import unittest
from unittest.mock import Mock

from team_memory.memory_answer import answer
from team_memory.memory_capabilities import assess
from team_memory.memory_recall import retrieve
from tests.test_memory_answer import flows
from tests.test_memory_recall import row, statement


def select(*ids, status="answered"):
    return Mock(return_value={"status": status, "selected": list(ids)})


class EvidenceGate(unittest.TestCase):
    def test_abbreviations_and_grounded_model_names_are_not_measurement_conditions(self):
        item = row("r", "field notes", "Rotor-32 is observed by the flow monitoring unit.")
        item["instance_path"] = [{"source": "Rotor-32", "target": "flow monitoring unit"}]
        found = dict(hits=[item], truncated=True)
        q = "Which FMU observes/monitors Rotor-32?"
        self.assertEqual(answer(q, found, model=select(1))["status"], "answered")
        for other in ("Which FMU observes/monitors Rotor-33?", "Which FMU observes Rotor-32 at 12 Hz?",
                      "Which FMU observes Rotor-32 in version 2?", "Which FMD monitors Rotor-32?"):
            self.assertNotEqual(answer(other, found, model=select(1))["status"], "answered")

    def test_current_must_be_stated_in_the_record(self):
        q = "Who is the current director of Helix?"
        item = row("r", "Helix", "Mia is the current director of Helix.")
        result = answer(q, dict(hits=[item], truncated=True), model=select(1))
        self.assertEqual(result["status"], "answered")
        self.assertIn("原件之后", result["answer"])
        item["refs"][0]["摘句"] = "Mia was director of Helix."
        self.assertNotEqual(answer(q, dict(hits=[item], truncated=True), model=select(1))["status"], "answered")

    def test_word_form_and_equivalent_phrasing_can_reach_model(self):
        r = row("r", "Observations", "Selene arrived in Nantes on Monday.")
        for q in ("When did Selene arrive in Nantes?", "When did Selene reach Nantes?"):
            with self.subTest(q=q):
                found = retrieve(q, [r], mode="lexical")
                model = select(1)
                result = answer(q, found, model=model)
                self.assertEqual(result["status"], "answered")
                self.assertEqual(result["used_ids"], ["r"])
                model.assert_called_once()

    def test_multi_hop_crosses_topics_without_using_path_as_evidence(self):
        q = "Where did Maren's adviser study?"
        start = row("a", "Mentors", "Maren was supervised by Edda.")
        middle = dict(row("b", "Education", "Edda attended Alder College."),
                      direct=False, match="知识关联", instance_path=[{"source": "private"}])
        end = dict(row("c", "Locations", "Alder College is in Bergen."),
                   direct=False, match="知识关联")
        distractor = row("d", "Mentors", "Linn lives in Oslo.")
        found = dict(hits=[start, middle, end, distractor], truncated=True)
        model = select(1, 2, 3)
        result = answer(q, found, model=model)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["used_ids"], ["a", "b", "c"])
        self.assertEqual([c["id"] for c in result["citations"]], ["a", "b", "c"])
        self.assertNotIn("private", str(model.call_args))
        self.assertTrue(result["truncated"])
        self.assertIn("条数已达上限", result["answer"])
        self.assertFalse(assess("member", "calculation", "advise", result,
                                authorized=True, scope_id="a")["allowed"])
        for bad in (select(2, 3), select(4), select(status="no_evidence")):
            self.assertEqual(answer(q, found, model=bad)["status"], "no_evidence")

    def test_same_import_heading_never_reattaches_unrelated_claims(self):
        q = "Where does Soren work?"
        a = row("a", "Archive", "Soren works at North Lab.",
                limits=[statement("This appointment ends in May.")])
        b = row("b", "Archive", "Soren has a dog.")
        c = row("c", "Archive", "The visitor bus is only available on Sundays.")
        result = answer(q, dict(hits=[a, b, c], truncated=True), model=select(1))
        self.assertEqual(result["used_ids"], ["a"])
        self.assertEqual([c["kind"] for c in result["citations"]], ["claim", "limit"])
        self.assertIn("May", result["answer"])

    def test_related_exception_restored_even_if_omitted(self):
        q = "Where does Soren work?"
        a = row("a", q, "Soren works at North Lab.")
        b = row("b", q, "Soren works remotely if the lab is closed.")
        result = answer(q, [a, b], model=select(1))
        self.assertEqual(result["used_ids"], ["a", "b"])

    def test_reviewed_subject_and_property_keep_competing_positive_values(self):
        q = "Where was Soren born?"
        a = dict(row("a", "Soren · birthplace", "Soren was born in Malmö."), source_question="Notes")
        b = dict(row("b", "Soren · birthplace", "Soren was born in Oslo."), source_question="Notes",
                 direct=False, match="同题对照")
        c = dict(row("c", "Soren · residence", "Soren lives in Lund."), source_question="Notes")
        model = select(1)
        result = answer(q, dict(hits=[a, b, c], truncated=True), model=model)
        self.assertEqual(len(model.call_args.args[1]["candidates"]), 3)
        self.assertEqual(result["status"], "clarify")
        self.assertEqual(result["used_ids"], ["a", "b"])
        result = answer(q, dict(hits=[dict(a, topic_truncated=True)], truncated=True), model=select(1))
        self.assertEqual(result["status"], "clarify")
        self.assertIn("同一属性", result["answer"])

    def test_truncated_chinese_fact_keeps_mark_but_can_be_read(self):
        q = "观测站在哪里？"
        r = row("a", "站点", "观测站在岚桥镇。")
        found = dict(hits=[r], truncated=True)
        self.assertEqual(answer(q, found)["status"], "clarify")
        result = answer(q, found, model=select(1))
        self.assertTrue(result["truncated"])
        self.assertEqual(result["status"], "answered")

    def test_partial_ambiguous_and_scope_questions_still_defer(self):
        q = "Where does Soren work?"
        r = row("a", q, "Soren works at North Lab.")
        found = dict(hits=[r], truncated=True)
        self.assertEqual(answer(q, found, model=select(1, status="clarify"))["status"], "clarify")
        self.assertEqual(answer(q, dict(found, unmatched=["other"]), model=select(1))["status"], "clarify")
        result = answer(q + " Where does Tova live?", found, model=select(1))
        self.assertNotEqual(result["status"], "answered")
        ambiguous = answer("中心峰值怎样换算？", dict(hits=flows(), truncated=True), model=select(1))
        self.assertEqual((ambiguous["status"], len(ambiguous["used_ids"])), ("clarify", 2))

    def test_wrong_version_units_identifier_negation_and_no_access(self):
        item = row("r", "Survey", "RadarX v3 records readings of 5 MPa.")
        for q in ("What did RadarY record?", "What did RadarX v2 record?",
                  "Which RadarX readings were 5 mPa?", "What did RadarX not record?",
                  "What did RadarX record without calibration?"):
            with self.subTest(q=q):
                model = select(1)
                self.assertEqual(answer(q, dict(hits=[item], truncated=True), model=model)["status"],
                                 "no_evidence")
                model.assert_not_called()
        for change in (dict(可读=False), dict(status="pending"), dict(refs=[]),
                       dict(limits=[dict(statement("Secret"), 可读=False)]),
                       dict(direct=False), dict(claim="Other findings.", question="RadarX")):
            model = select(1)
            self.assertEqual(answer("What did RadarX record?", [dict(item, **change)],
                                    model=model)["status"], "no_evidence")
            model.assert_not_called()

    def test_no_unverified_answer_on_model_failure(self):
        q = "Where did Elin study?"
        rows = [row("a", "School", "Elin attended South College."),
                row("b", "School", "Other records.")]
        self.assertEqual(answer(q, rows)["status"], "no_evidence")
        for bad in (Mock(side_effect=RuntimeError("private")), select(99)):
            r = answer(q, rows, model=bad)
            self.assertEqual((r["status"], r["model_status"]), ("no_evidence", "fallback"))
            self.assertEqual(r["used_ids"], [])
            self.assertNotIn("private", str(r))
