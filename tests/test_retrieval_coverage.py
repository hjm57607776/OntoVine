"""Tests for the README retrieval metric, independent of DuckDB and the local vector model."""
import unittest
from unittest.mock import patch

from benchmarks.retrieval_coverage import collect, covered


class RetrievalCoverage(unittest.TestCase):
    def test_text_match_respects_boundaries_and_individual_quotes(self):
        self.assertTrue(covered(["From ＮＥＷ   YORK."], ["New York"]))
        self.assertTrue(covered(["Washington, D.C.."], ["DC", "Washington, D.C."]))
        self.assertFalse(covered(["New", "York"], ["New York"]))
        self.assertFalse(covered(["Frankfurt and Yorkshire."], ["York"]))
        with self.assertRaises(ValueError):
            covered(["anything"], ["   "])

    @patch("benchmarks.retrieval_coverage.retrieve")
    def test_same_budget_and_raw_quotes_only(self, retrieve):
        def retrieve_stub(question, rows, *, graph, limit, mode, expand_graph):
            return {"mode": mode, "notice": "additional candidates",
                    "hits": [{"claim": "generated", "refs": [{"摘句": "original"}]}]}

        retrieve.side_effect = retrieve_stub
        result, = collect(["question"], [{}] * 294, {"instance_index": True})
        self.assertEqual(list(result), ["lexical", "vector", "hybrid", "linked"])
        self.assertTrue(all(quotes == ["original"] for quotes in result.values()))
        options = [(c.kwargs["mode"], c.kwargs["limit"], c.kwargs["expand_graph"])
                   for c in retrieve.call_args_list]
        self.assertEqual(options, [("lexical", 6, False), ("vector", 6, False),
                                   ("hybrid", 6, False), ("hybrid", 6, True)])

    @patch("benchmarks.retrieval_coverage.retrieve")
    def test_missing_vectors_or_over_budget_abort_comparison(self, retrieve):
        for hits in ([], [{}] * 7):
            with self.subTest(count=len(hits)), self.assertRaises(RuntimeError):
                retrieve.return_value = {"mode": "lexical", "hits": hits}
                collect(["question"], [{}] * 294, {"instance_index": True})
