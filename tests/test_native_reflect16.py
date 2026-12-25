import asyncio
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from team_memory.native_reflect import with_team_recall
try:
    from hindsight_api.engine.response_models import MemoryFact, RecallResult
    from hindsight_api.engine.reflect.tools import tool_search_observations
    from hindsight_api.models import RequestContext
except ModuleNotFoundError as err:
    if err.name != 'hindsight_api':
        raise
    raise unittest.SkipTest("run in hlocal for native Hindsight tools") from err

class Output:
    def __init__(self, items): self.items = items
    def model_dump(self, mode): return {'based_on': {'observation': self.items}, 'text': 'ok'}

class Base:
    async def reflect_async(self, bank, query, **kwargs):
        data = await tool_search_observations(self, bank, query, RequestContext(internal=True))
        return Output(data['observations'])

class Reader:
    def observations(self, query):
        return [{'id':'obs', 'text':'Combined fact', 'fact_type':'observation', 'source_ids':['raw']}]
    def search(self, query): return []
    def resolve(self, ids): return [{'id':i, 'text':'Source text', 'fact_type':'world'} for i in ids]

class TestBridge(unittest.TestCase):
    def test_summary_needs_text_on_initial_and_final_check(self):
        class IDsOnly(Reader):
            def resolve(self, ids): return list(ids)
        class Downgrade(Reader):
            def resolve(self, ids):
                if getattr(self, 'opened', False): return list(ids)
                self.opened = True
                return super().resolve(ids)
        async def check():
            engine = with_team_recall(Base, MemoryFact, RecallResult)()
            for reader in [IDsOnly(), Downgrade()]:
                with self.assertRaises(PermissionError):
                    await engine.answer_team('a','q',reader)
        asyncio.run(check())

    def test_native_tool_and_scope(self):
        async def run():
            engine = with_team_recall(Base, MemoryFact, RecallResult)()
            out, calls, used = await engine.answer_team('a', 'query', Reader())
            self.assertEqual(out['based_on']['observation'][0]['text'], 'Combined fact')
            self.assertEqual(used[0]['id'], 'raw')
            self.assertEqual(calls[0]['kinds'], ['observation'])
            with self.assertRaises(PermissionError):
                await engine.recall_async('b', 'query', fact_type=['observation'])
            class Missing(Reader):
                def resolve(self, ids): return []
            with self.assertRaises(PermissionError):
                await engine.answer_team('a', 'query', Missing())
        asyncio.run(run())

if __name__ == '__main__': unittest.main()
