"""Appeals reuse approved instance routes and exactly the cited evidence."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from team_memory.appeal_chain import chain_for
from team_memory.memory_answer import _render
from team_memory.memory_recall import retrieve
from team_memory.memory_synthesis import _trace
from tests.test_graph_recall import Trials


class AppealChainTests(unittest.TestCase):
    def setUp(self):
        t = Trials()
        t.relation("R1", "连接", "H", "H")
        for key, a, b in [("a", "Pump Alpha", "Loop Grey"),
                          ("b", "Valve Blue", "Loop Grey"),
                          ("c", "Valve Blue", "Probe Gold")]:
            t.add(key, "调试记录", f"{a} feeds {b} during commissioning.",
                  kind="说法", 主语=t.label("H"), 关系="连接", 宾语=t.label("H"),
                  限定=f"主语实例：{a}；宾语实例：{b}", 极性="肯定",
                  condition="During commissioning." if key == "b" else "")
        rows, self.graph = t.project()
        with patch("team_memory.memory_recall._vectors", return_value={}):
            found = retrieve("Which probe connects to Pump Alpha during commissioning?",
                             rows, graph=self.graph, limit=6)
        self.rows = {r["id"]: r for r in found["hits"] if r["id"] in {"a", "b", "c"}}
        self.hits = {"hits": list(self.rows.values())}
        self.cites = _render([self.rows[k] for k in "abc"], [])[1]

    def draft(self, refs=(4, 1, 2, 3)):
        d = dict(text="Probe Gold", refs=list(refs), quotes=[self.cites[n-1]["claim"] for n in refs])
        d.update(_trace(d, self.cites, self.rows))
        return d

    def test_reverse_is_read_only_and_internal_ids_private(self):
        draft = self.draft()
        steps = chain_for(draft, self.cites, self.hits, self.graph)
        self.assertEqual([s["forward"] for s in steps], [True, False, True])
        self.assertEqual(steps, draft["paths"][0])
        self.assertEqual([s["refs"] for s in steps], [[1], [2], [4]])
        self.assertNotIn("ids", steps[1])
        steps[0]["refs"].clear()
        self.assertEqual(draft["paths"][0][0]["refs"], [1])

    def test_missing_middle_condition_or_single_hop(self):
        for refs in ([1, 4], [1, 2, 4], [1], [1, 2, 3, 4, 4]):
            self.assertFalse(chain_for(self.draft(refs), self.cites, self.hits, self.graph), refs)

    def test_stale_or_revoked_record_even_if_citations_were_also_changed(self):
        draft = self.draft()
        for change in ({"version": 2}, {"active": False}, {"claim": "New"}, {"limits": []}):
            changed = deepcopy(self.hits)
            next(r for r in changed["hits"] if r["id"] == "b").update(change)
            self.assertFalse(chain_for(draft, self.cites, changed, self.graph))
        self.rows["b"]["version"] = 2
        self.cites = _render([self.rows[k] for k in "abc"], [])[1]
        self.assertFalse(chain_for(self.draft(), self.cites, self.hits, self.graph))

    def test_forged_projection_or_altered_graph_evidence(self):
        d = self.draft()
        for field in ("sources", "quotes", "paths"):
            self.assertFalse(chain_for(dict(d, **{field: []}), self.cites, self.hits, self.graph))
        self.assertFalse(chain_for(d, self.cites, self.hits, None))
        for field in ("relation", "source_type", "target_type", "limits"):
            changed = deepcopy(self.hits)
            rows = {r["id"]:r for r in changed["hits"]}
            rows["c"]["instance_path"][1][field] = "forged"
            altered = dict(d, **_trace(d, self.cites, rows))
            self.assertFalse(chain_for(altered, self.cites, changed, self.graph))
        for change in ({"polarity": "否定"}, {"assertions": []}, {"ids": ["a", "bad"]},
                       {"relation_id": "missing"}):
            graph = deepcopy(self.graph)
            graph["edges"][0].update(change)
            self.assertFalse(chain_for(d, self.cites, self.hits, graph))
        self.graph["edges"].append(dict(self.graph["edges"][0], polarity="否定"))
        self.assertFalse(chain_for(d, self.cites, self.hits, self.graph))
