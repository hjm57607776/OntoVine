"""Synthetic reviewed statements. No question set, expected answer or LLM."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from team_memory.memory_graph_recall import expand
from team_memory.memory_instances import grounded_pair
from team_memory.memory_recall import retrieve
from tests.test_graph_recall import Trials


class GroundedInstances(unittest.TestCase):
    def setUp(self):
        self.store = Trials()
        self.store.relation("L", "连接", "H", "H")
        self.store.relation("S", "监视", "R", "M")
        self.link("one", "Rotor Alpha", "Junction Blue")
        self.link("two", "Junction Blue", "Channel Gold")
        self.link("three", "Channel Gold", "Outlet Gamma")
        self.link("four", "Outlet Gamma", "Valve North")
        self.link("five", "Valve North", "Tower Green")
        self.link("other", "Rotor Beta", "Terminal Silver")

    def link(self, key, a, b, *, quote=None, polarity="肯定", limits="", types=("H", "H")):
        s = self.store
        s.add(key, "整理设施记录", quote or f"{b} is connected from {a}.",
              kind="说法", 主语=s.label(types[0]), 宾语=s.label(types[1]),
              关系="连接" if types == ("H", "H") else "监视",
              限定=f"主语实例：{a}；宾语实例：{b}" + limits, 极性=polarity)

    def test_grounding_requires_explicit_non_overlapping_names_in_one_quote(self):
        row = {"限定": "主语实例：Alpha；宾语实例：Alpha North；条件：试运行"}
        self.assertEqual(grounded_pair(row, "Alpha North receives from Alpha."), ("Alpha", "Alpha North"))
        for text in ("Alpha North", "Alpha North receives from Alphabet.", ["Alpha", "Alpha North"]):
            self.assertIsNone(grounded_pair(row, text))
        for qualifier in ("Alpha 与 Beta", "主语实例：Alpha", "主语实例：A；宾语实例：B；主语实例：C"):
            self.assertIsNone(grounded_pair({"限定": qualifier}, "A B C Alpha Beta"))

    def test_four_hop_host_query_even_without_keyword_or_vector_seeds(self):
        rows, graph = self.store.project()
        before = deepcopy((rows, graph))
        with patch("team_memory.memory_recall._vectors", return_value={}), \
             patch("team_memory.memory_recall._rank", return_value={}):
            found = retrieve("Where does Rotor Alpha discharge?", rows, graph=graph)
        self.assertEqual([h["id"] for h in found["hits"]], ["one", "two", "three", "four"])
        self.assertEqual([h["direct"] for h in found["hits"]], [True, False, False, False])
        hit = found["hits"][-1]
        self.assertEqual(hit["source_question"], "整理设施记录")
        self.assertEqual(hit["question"], "Outlet Gamma · 连接")
        self.assertEqual(hit["refs"], self.store.rows["four"]["refs"])
        self.assertEqual([step["ids"] for step in hit["instance_path"]], [["one"], ["two"], ["three"], ["four"]])
        self.assertIn("Valve North", hit["paths"][0])
        self.assertEqual(before, (rows, graph))
        self.assertEqual(json.loads(json.dumps(found)), found)

    def test_reverse_keeps_original_direction_and_uses_longest_whole_name(self):
        self.link("short", "Gamma", "Other Channel")
        rows, graph = self.store.project()
        result = expand("Outlet Gamma", rows, graph, [], hops=3)
        self.assertNotIn("short", result["ids"])
        route = result["instance_paths"]["one"]
        self.assertTrue(all(not step["forward"] for step in route))
        self.assertEqual(route[-1]["source"], "Rotor Alpha")
        self.assertIn("←连接─", result["paths"]["one"][0])
        self.assertEqual(expand("Rotor Alphabet", rows, graph, [])["ids"], [])
        self.assertNotIn("five", expand("Rotor Alpha", rows, graph, [], hops=30)["ids"])

    def test_type_change_and_reverse_reading_never_create_a_new_fact(self):
        self.link("inherited", "Sensor Violet", "Junction Blue", types=("R", "M"))
        rows, graph = self.store.project()
        result = expand("Rotor Alpha and Sensor Violet", rows, graph, [], limit=2)
        self.assertEqual(set(result["ids"]), {"one", "inherited"})
        self.assertFalse(any(e["instances"]["source"] == "Rotor Alpha" and
                             e["instances"]["target"] == "Sensor Violet" for e in graph["edges"]))

    def test_absent_unreadable_changed_or_unsupported_records_cannot_bridge(self):
        for problem in ("invisible", "stale", "unapproved", "blocked", "sourceless", "unlocated"):
            with self.subTest(problem):
                self.setUp()
                row = self.store.rows["two"]
                if problem == "invisible":
                    row["visible"] = False
                elif problem == "stale":
                    row["refs"][0]["当前版本"] = 2
                elif problem == "unapproved":
                    row["status"] = "pending"
                elif problem == "blocked":
                    row["blocked"] = True
                elif problem == "sourceless":
                    row["refs"] = []
                else:
                    item = next(x for x in self.store.taxonomy["active"] if x["id"] == "two")
                    row["refs"][0]["摘句"] = "No endpoints named."
                    item["evidence"][0]["原话依据"] = deepcopy(row["refs"])
                rows, graph = self.store.project()
                result = expand("Rotor Alpha", rows, graph, [], hops=4)
                self.assertFalse({"two", "three", "four"} & set(result["ids"]))
                self.assertNotIn("Channel Gold", str(result))
        self.setUp()
        rows, graph = self.store.project()
        self.store.rows["two"]["version"] += 1
        self.assertEqual(expand("Rotor Alpha", rows, graph, [], hops=4)["ids"], [])

    def test_negative_conflict_or_incompatible_version_cannot_bridge(self):
        self.link("denial", "Junction Blue", "Channel Gold", polarity="否定")
        self.link("versioned", "Junction Blue", "Station Teal", limits="；v4.1")
        rows, graph = self.store.project()
        self.assertEqual(expand("v2.1 Rotor Alpha", rows, graph, [], hops=4)["ids"], ["one"])
        self.assertIn("versioned", expand("v4.1 Rotor Alpha", rows, graph, [])["ids"])

    def test_hidden_peer_flag_is_scoped_to_reviewed_subject_and_relation(self):
        self.link("peer", "Rotor Alpha", "Station Teal")
        rows, graph = self.store.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            one = retrieve("Rotor Alpha", rows, graph=graph, limit=1)["hits"]
            both = retrieve("Rotor Alpha", rows, graph=graph, limit=2)["hits"]
        self.assertTrue(one[0]["topic_truncated"])
        self.assertEqual({h["id"] for h in both}, {"one", "peer"})
        self.assertFalse(any(h.get("topic_truncated") for h in both))

    def test_reverse_comparison_groups_sources_of_requested_target(self):
        self.link("side", "Rotor Alpha", "Probe Green")
        rows, graph = self.store.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            single = retrieve("Probe Green", rows, graph=graph, limit=1)["hits"][0]
            self.assertEqual(single["id"], "side")
            self.assertFalse(single.get("topic_truncated"))
            self.link("second", "Rotor Beta", "Probe Green")
            rows, graph = self.store.project()
            one = retrieve("Probe Green", rows, graph=graph, limit=1)["hits"][0]
            both = retrieve("Probe Green", rows, graph=graph, limit=6)["hits"]
        self.assertTrue(one["topic_truncated"])
        compared = {r["id"] for r in both if r["question"] == one["question"]}
        self.assertEqual(compared, {"side", "second"})
        self.assertIn("Probe Green", one["question"])
        self.assertEqual(one["instance_path"][-1]["target"], "Probe Green")

    def test_a_second_route_cannot_reorient_the_question_anchor(self):
        # Both rotors feed the same junction. Asking about the first rotor
        # does not require listing all other rotors that feed that junction.
        self.link("peer", "Rotor Beta", "Junction Blue")
        rows, graph = self.store.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            result = retrieve("Rotor Alpha", rows, graph=graph, limit=6)
            narrow = retrieve("Rotor Alpha", rows, graph=graph, limit=1)
        hits = {r["id"]: r for r in result["hits"]}
        self.assertIn("Rotor Alpha", hits["one"]["question"])
        self.assertNotEqual(hits["one"]["question"], hits["peer"]["question"])
        self.assertFalse(narrow["hits"][0].get("topic_truncated"))


if __name__ == "__main__":
    unittest.main()
