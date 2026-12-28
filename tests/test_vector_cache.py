"""Local, deterministic checks of vector reuse. No BGE download or live store."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from unittest.mock import patch

import numpy as np

from formation.ontology_candidates import _dense
from team_memory import retrieval
from team_memory.memory_recall import retrieve
from tests.test_memory_recall import row


def cards(n):
    return {i: dict(title="", topic="", tags="", rule=f"片段 {i}", scope="", limits="", version=1)
            for i in range(n)}


class VectorCacheTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ONTOVINE_VECTOR_CACHE_MIB="64"))
        self.enterContext(patch.object(retrieval, "CACHE", OrderedDict()))
        self.enterContext(patch.dict(retrieval._VECTOR_STATS, clear=True))
        self.calls = []
        self.enterContext(patch.object(retrieval, "encoder", return_value=self.encode))

    def encode(self, text):
        self.calls.append(text)
        return np.array([[1., 0.], [0., 1.]], dtype=np.float32)

    def test_repeat_700_judgments_over_legacy_threshold(self):
        rows = [row(f"R{i}", f"转子试验记录 {i} 号", f"青山实验室的试验件 {i} 采用了均匀入口。")
                for i in range(700)]
        question = "青山实验室的试验件 105 采用了哪种入口？"
        first = retrieve(question, rows, mode="hybrid", limit=6)
        self.assertEqual(first["mode"], "hybrid")
        self.assertEqual(len(self.calls), 2101)
        self.calls.clear()
        self.assertEqual(retrieve(question, rows, mode="hybrid", limit=6), first)
        self.assertEqual(self.calls, [retrieval.INSTRUCTION + question.rstrip("？")])

    def test_sequential_scan_larger_than_budget_reuses_resident_vectors(self):
        # Each two-chunk document takes 16 bytes. Only one of four must miss.
        pool = cards(4)
        with patch.object(retrieval, "_vector_budget", return_value=48):
            baseline = retrieval.dense_scores("甲", pool, "card")
            for _ in range(4):
                self.calls.clear()
                result = retrieval.dense_scores("乙", pool, "card")
                self.assertEqual(len(self.calls), 2)
                self.assertEqual(list(result.items()), list(baseline.items()))
            info = retrieval.vector_cache_info()
            self.assertEqual((info["entries"], info["bytes"], info["hits"]), (3, 48, 12))
            self.assertEqual((info["misses"], info["evictions"]), (8, 5))

    def test_visibility_version_content_and_model_are_checked_on_every_read(self):
        pool = cards(3)
        retrieval.dense_scores("私人提问", pool, "card")
        del pool[1]
        for mutation in ({"version": 2}, {"rule": "改写片段"}):
            pool[2].update(mutation)
            self.calls.clear()
            self.assertEqual(list(retrieval.dense_scores("乙", pool, "card")), [0, 2])
            self.assertEqual(len(self.calls), 2)
        with patch.dict(retrieval.DIGEST, {"tokenizer.json": "different"}):
            self.calls.clear()
            retrieval.dense_scores("乙", pool, "card")
            self.assertEqual(len(self.calls), 3)
        for text in ("私人提问", "片段 0", "改写片段"):
            self.assertNotIn(text, repr(retrieval.CACHE))
            self.assertNotIn(text, repr(retrieval.vector_cache_info()))

    def test_shared_budget_ontology_custom_encoder_and_disable(self):
        pool = cards(1)
        retrieval.dense_scores("甲", pool, "card")
        _dense(["甲"], ["乙", "丙"], None)
        self.assertEqual(retrieval.vector_cache_info()["entries"], 3)
        _dense(["甲"], ["丁"], self.encode)
        self.assertEqual(retrieval.vector_cache_info()["entries"], 3)
        os.environ["ONTOVINE_VECTOR_CACHE_MIB"] = "0"
        self.assertEqual(retrieval.vector_cache_info()["bytes"], 0)
        _dense(["甲"], ["乙"], None)
        retrieval.dense_scores("甲", pool, "card")
        self.assertFalse(retrieval.CACHE)
        self.assertEqual(retrieval.vector_cache_info()["bypassed"], 2)
        retrieval.clear_vector_cache()
        self.assertEqual(retrieval.vector_cache_info()["misses"], 0)

    def test_partial_hits_keep_their_score_and_ontology_position(self):
        def encode(text):
            strong = text.startswith(retrieval.INSTRUCTION) or "片段 1" in text
            return np.array([[1., 0.]] if strong else [[0., 1.]], dtype=np.float32)

        with patch.object(retrieval, "encoder", return_value=encode):
            pool = cards(3)
            retrieval.dense_scores("甲", {1: pool[1]}, "card")
            self.assertEqual(list(retrieval.dense_scores("甲", pool, "card").items()),
                             [(0, 0.), (1, 1.), (2, 0.)])
            _dense(["甲"], ["片段 1"], None)
            self.assertEqual(list(_dense(["甲"], ["片段 0", "片段 1", "片段 2"], None).items()),
                             [(1, 1.), (0, 0.), (2, 0.)])

    def test_budget_tracks_runtime_changes_without_changing_score(self):
        os.environ["ONTOVINE_VECTOR_CACHE_MIB"] = "invalid"
        self.assertEqual(retrieval.vector_cache_info()["limit_bytes"], 64 * 1024**2)
        os.environ["ONTOVINE_VECTOR_CACHE_MIB"] = "1"
        self.assertEqual(retrieval.vector_cache_info()["limit_bytes"], 1024**2)
        pool = cards(2)
        baseline = retrieval.dense_scores("甲", pool, "card")
        os.environ["ONTOVINE_VECTOR_CACHE_MIB"] = "0"
        self.assertEqual(retrieval.dense_scores("甲", pool, "card"), baseline)
        self.assertEqual(retrieval.vector_cache_info()["entries"], 0)
        os.environ["ONTOVINE_VECTOR_CACHE_MIB"] = "1"
        self.assertEqual(retrieval.dense_scores("甲", pool, "card"), baseline)
        self.assertEqual(retrieval.vector_cache_info()["entries"], 2)

    def test_oversize_fragment_bypasses_cache_without_displacing_small_entries(self):
        with patch.object(retrieval, "_vector_budget", return_value=16):
            retrieval.dense_scores("甲", cards(1), "card")
            with patch.object(retrieval, "encoder", return_value=lambda _: np.ones((3, 2), dtype=np.float32)):
                result = retrieval.dense_scores("乙", {1: cards(2)[1]}, "card")
            self.assertEqual(result, {1: 2.})
            self.calls.clear()
            retrieval.dense_scores("丙", cards(1), "card")
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(retrieval.vector_cache_info()["bypassed"], 1)

    def test_concurrent_calls_share_vectors_but_never_scores_or_visibility(self):
        pool = cards(5)
        def lookup(i):
            return retrieval.dense_scores(str(i), {i: pool[i], 4: pool[4]}, "card")
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lookup, range(4)))
        self.assertEqual([list(r) for r in results], [[i, 4] for i in range(4)])
        self.assertEqual(len(self.calls), 9)
