import unittest, asyncio
from types import SimpleNamespace
from team_memory.native_reflect import with_team_recall


class Reader:
    def __init__(self, identity):
        self.identity = identity
        self.revalidated = False
    def search(self, query):
        return [dict(id=self.identity, text=query, fact_type='world', context='original')]
    def resolve(self, ids):
        self.revalidated = True
        if self.identity == 'revoked':
            raise PermissionError('revoked')
        if self.identity == 'partial':
            return []
        return ids


class Engine:
    async def reflect_async(self, bank, question, context='', **kwargs):
        await asyncio.sleep(0)
        result = await self.recall_async(bank, question, **kwargs)
        await asyncio.sleep(0)
        facts = list(result.results)
        if context == 'invent':
            facts = [dict(id='not-read', text='a claim')]
        if context == 'edit':
            facts = [dict(facts[0], text='a changed claim')]
        if context == 'hide':
            facts = []
        return SimpleNamespace(model_dump=lambda mode: dict(based_on={'world':facts}))


class Isolation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = with_team_recall(Engine, dict, SimpleNamespace)()

    async def test_concurrent(self):
        rows = await asyncio.gather(*(self.engine.answer_team("A",str(i),Reader(i)) for i in range(10)))
        for i,(out,access,refs) in enumerate(rows):
            self.assertEqual([i],refs)
            self.assertEqual([str(i)],[x['query'] for x in access])
            self.assertEqual(out['based_on']['world'],access[0]['items'])

    async def test_unknown_and_modified(self):
        for hint in ('edit','invent'):
            with self.assertRaises(PermissionError):
                await self.engine.answer_team('a','q',Reader(1),guidance=hint)
        with self.assertRaises(PermissionError):
            await self.engine.recall_async('a','q')

    async def test_resolution_cannot_be_skipped(self):
        for identity,hint in [('revoked','hide'),('revoked',''),('partial','')]:
            reader=Reader(identity)
            with self.assertRaises(PermissionError):
                await self.engine.answer_team('a','q',reader,guidance=hint)
            self.assertTrue(reader.revalidated)

    async def test_filter(self):
        with self.assertRaises(PermissionError):
            await self.engine.answer_team('a','q',Reader(1),tags=['closed'])
        a,c,r=await self.engine.answer_team('a','q',Reader(1),fact_type='observation')
        self.assertFalse(r)
        self.assertFalse(c[0]['items'])
