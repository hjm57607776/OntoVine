"""English question checks on approved in-memory fixtures only."""
import unittest

from team_memory.memory_answer import answer
from team_memory.memory_recall import retrieve
from tests.test_memory_recall import row


def record(name, claim, quote):
    item = row(name, "Which methods are available?", claim)
    item["refs"][0]["摘句"] = quote
    return item


class EnglishQuestions(unittest.TestCase):
    def test_choice_uses_whole_identifiers_and_cited_relation(self):
        choices = record("A", "可选 4S、META 和 Poly2Map。", "Options include 4S, META and Poly2Map.")
        link = record("B", "4S 集成在 FIELD_APP 中。", r"It is integrated in the FIELD\_APP package.")
        q = "We discussed 4S, META and Poly2Map. Could you recall which one is integrated in the FIELD_APP package?"
        hits = retrieve(q, [choices, link], mode="lexical")
        result = answer(q, hits)
        self.assertEqual(result["status"], "answered")
        self.assertIn("4S 集成在 FIELD_APP 中。", result["answer"])
        for wrong in (q.replace("4S", "8S"), q.replace("Poly2Map", "Poly3Map"),
                      q.replace("FIELD_APP", "FIELD_APP_X"), q.replace("integrated", "prohibited"),
                      q.replace("4S", "4s"), q.replace("4S", "4 s")):
            with self.subTest(wrong=wrong):
                self.assertEqual(answer(wrong, [choices, link])["status"], "no_evidence")

    def test_content_and_person_must_match_the_same_authorized_statement(self):
        query = "What type of events does Nina organize for local families?"
        item = record("E", "Nina 为本地家庭组织野餐。", "Nina organizes picnic events for local families.")
        neighbor = record("N", "Luis 负责交通。", "Luis arranges transport.")
        self.assertEqual(answer(query, [item])["status"], "answered")
        for q in (query.replace("Nina", "Luis"), query.replace("events", "payments"),
                  query.replace("families", "companies")):
            self.assertEqual(answer(q, [item, neighbor])["status"], "no_evidence")
        for changes in (dict(可读=False), dict(refs=[]), dict(direct=False), dict(match="同题对照")):
            self.assertEqual(answer(query, [dict(item, **changes)])["status"], "no_evidence")

    def test_units_versions_and_model_numbers_stay_bound(self):
        item = record("M", "FX-8 v2 压力为 2 MPa。", "The FX-8 v2 pressure reading is 2 MPa.")
        for q in ("What pressure reading does FX-9 v2 have?",
                  "What pressure reading does FX-8 v3 have?",
                  "Which FX-8 v2 pressure reading is 2 mPa?",
                  "Which FX-8 v2 pressure reading is 2 kPa?"):
            self.assertEqual(answer(q, [item])["status"], "no_evidence")
