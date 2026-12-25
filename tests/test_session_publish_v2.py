from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from team_memory.memory_hub import examples, documents, replay
from team_memory.memory_revision import RevisionStore, memory_graph
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy
from team_memory.session_publish_v2 import publish
from tests.test_memory_store import sources, workflow


class IsolatedReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def test_limit_and_refs_survive_reopen_and_permission_change(self):
        docs = sources()
        report = workflow(docs)
        before = deepcopy(report)
        out = publish(self.path, report, docs)
        self.assertEqual(report, before)
        self.assertEqual(out['stats']['error'], '')
        self.assertEqual(out['stats']['evidence'], 2)
        self.assertEqual(out['stats']['approved'], 1)
        self.assertTrue(out['stats']['revoked_ok'])
        self.assertTrue(out['stats']['restored_ok'])
        store = MemoryStore(self.path/'approval/memory.sqlite3')
        self.assertEqual(store.visible(docs), out['rows'])
        self.assertEqual(store.visible({}), [])
        self.assertEqual(store.visible(sources(version=3)), [])
        self.assertEqual(len(out['rows'][0]['limits']), 1)
        decision, = out['decisions']
        self.assertEqual(decision['domain'], 'judgment')
        self.assertEqual(decision['decision'], 'accept')
        self.assertEqual(len(decision['evidence']), 2)

    def test_unlinked_notes_remain_blocked_and_are_not_counted_as_a_pass(self):
        docs = sources()
        out = publish(self.path, workflow(docs, role=None), docs)
        self.assertEqual(out['rows'], [])
        self.assertEqual(out['stats']['blocked'], 2)
        self.assertFalse(out['stats']['revocation_checked'])
        self.assertFalse(out['stats']['revoked_ok'])
        self.assertTrue(out['stats']['error'])
        self.assertTrue(all(a['decision']=='blocked' for a in out['decisions']))

    def test_real_ontology_review_blocks_only_ineligible_items(self):
        case = next(c for c in examples() if '甲' in c['documents'])
        docs = documents(case)
        out = publish(self.path, replay(case), docs)
        stats = out['stats']
        self.assertFalse(stats['error'])
        self.assertGreater(stats['taxonomy_approved'], 0)
        self.assertGreater(stats['taxonomy_blocked'], 0)
        self.assertGreater(stats['relations'], 0)
        self.assertGreater(stats['classes'], 0)
        store = MemoryStore(self.path/'approval/memory.sqlite3')
        tax = Taxonomy(self.path/'approval/taxonomy.sqlite3')
        self.assertEqual(tax.context(store, {}), dict(classes=[], relations=[]))
        self.assertEqual(tax.context(store, docs), out['taxonomy'])
        pending = [x for x in tax.state(store, docs)['pending']]
        self.assertTrue(all(not x['can_accept'] for x in pending))
        active_ids = {x['id'] for x in tax.state(store, docs)['active']}
        self.assertEqual(active_ids, {x['id'] for x in out['decisions']
                                      if x['domain']=='taxonomy' and x['decision']=='accept'})

    def test_malformed_partial_or_unauthorized_report_never_returns_content(self):
        docs = sources()
        report = workflow(docs)
        bad = deepcopy(report)
        bad['简报']['已分析'] = 0
        for i, (draft, current) in enumerate(((None, docs), ({}, docs), (bad, docs),
                                                (report, {}), (report, sources(version=3)))):
            out = publish(self.path/str(i), draft, current)
            self.assertEqual(out['rows'], [])
            self.assertTrue(out['stats']['error'])
            self.assertFalse(out['stats']['revoked_ok'])
            self.assertEqual(out['taxonomy'], {'classes':[], 'relations':[]})

    def test_prohibit_cross_question_reuse_or_overwrite(self):
        docs = sources()
        report = workflow(docs)
        first = publish(self.path, report, docs)
        again = publish(self.path, report, docs)
        self.assertTrue(first['rows'])
        self.assertFalse(again['rows'])
        self.assertIn('isolation', again['stats']['error'])
        self.assertEqual(first['rows'], MemoryStore(self.path/'approval/memory.sqlite3').visible(docs))

    def test_failed_revoke_is_not_exposed_as_valid_approval(self):
        docs = sources()
        report = workflow(docs)
        get = MemoryStore.visible
        with patch.object(MemoryStore, 'visible', lambda s,d:get(s,d) if d else ['leak']):
            out = publish(self.path, report, docs)
        self.assertIn('revoke', out['stats']['error'])
        self.assertFalse(out['stats']['revoked_ok'])
        self.assertFalse(out['rows'])
        self.assertEqual(out['taxonomy'], dict(classes=[],relations=[]))

    def test_prior_suspension_hides_claim_and_its_approved_definitions(self):
        case = next(c for c in examples() if '产品手册' in c['documents'])
        docs = documents(case)
        root = self.path / 'approval'

        def seed_journal(journal):
            # Simulate an earlier approved correction; use real journal events.
            claim, = MemoryStore(root/'memory.sqlite3').visible(docs)
            graph = memory_graph([claim])
            rev = RevisionStore(journal)
            plan = rev.preview(graph, claim['id'], reason='需要核实当前版本的适用范围')
            rev.apply(graph, plan, checked=True)
            return RevisionStore(journal)

        with patch('team_memory.session_publish_v2.RevisionStore', side_effect=seed_journal):
            out = publish(self.path, replay(case), docs)
        self.assertFalse(out['stats']['error'])
        self.assertEqual(out['stats']['approved'], 1)
        self.assertGreater(out['stats']['taxonomy_approved'], 0)
        self.assertEqual(out['stats']['visible'], 0)
        self.assertEqual(out['rows'], [])
        self.assertEqual(out['taxonomy'], dict(classes=[], relations=[]))
        # The signed historical judgment remains retrievable by an auditor.
        original = MemoryStore(root/'memory.sqlite3').visible(docs)
        self.assertEqual(len(original), 1)
        self.assertEqual(RevisionStore(root/'revision.sqlite3').filter_rows(original), [])
