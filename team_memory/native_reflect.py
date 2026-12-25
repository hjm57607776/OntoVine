"""Bind an authorized read-only memory view to a native Reflect call.

Use an otherwise empty dedicated bank for each trust boundary. The reader passed
to answer_team must be fresh per request, with search(query) and resolve(ids).
Only the native host needs the Hindsight dependency. This module contains no
file paths, caller permissions, benchmark keys or domain vocabulary.
"""
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class _Reading:
    engine: object
    bank: str
    reader: object
    calls: list = field(default_factory=list)
    closed: bool = False
    observations: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)


_scope = ContextVar('team_reflect_read', default=None)


def with_team_recall(base_engine, fact_type, result_type):
    """Create a native engine subclass. No patch to global Hindsight state."""
    class TeamEngine(base_engine):
        async def recall_async(self, bank_id, query, **kwargs):
            session = _scope.get()
            if (session is None or session.closed or session.engine is not self
                    or session.bank != bank_id):
                raise PermissionError("没有该库的有效查阅会话")
            if any(kwargs.get(k) for k in ('tags','tag_groups','created_before','created_after')):
                raise PermissionError("此视图不支持附加筛选，不能忽略筛选继续作答")
            kinds = kwargs.get("fact_type") or ["world"]
            if isinstance(kinds, str):
                kinds = [kinds]
            items = [dict(r) for r in session.reader.search(query)] if 'world' in kinds else []
            for item in items:
                key = item['id']
                if key in session.observations or (key in session.sources and item != session.sources[key]):
                    raise PermissionError("原文与已读取来源冲突")
                session.sources[key] = dict(item)
            if 'observation' in kinds and hasattr(session.reader, 'observations'):
                for raw in session.reader.observations(query):
                    item = dict(raw)
                    ids = item.pop('source_ids', None)
                    if (not isinstance(ids, list) or not ids or
                            any(not isinstance(i, str) or not i for i in ids) or
                            len(set(ids)) != len(ids)):
                        raise ValueError("归纳条目必须包含非空且不重复的 source_ids")
                    if item.get('fact_type') != 'observation' or not item.get('id') or not item.get('text'):
                        raise ValueError("归纳条目需要 id、text 和 observation 类型")
                    resolved = list(session.reader.resolve(ids))
                    if any(not isinstance(r, dict) for r in resolved):
                        raise PermissionError("归纳条目要求能够回查原文内容")
                    by_id = {r.get('id'): r for r in resolved}
                    if len(resolved) != len(ids) or set(by_id) != set(ids) or any(not by_id[i].get('text') for i in ids):
                        raise PermissionError("归纳条目的原文无法完整回查")
                    if item['id'] in ids or item['id'] in session.sources:
                        raise PermissionError("归纳与原文 ID 冲突")
                    item['source_fact_ids'] = ids
                    previous = session.observations.get(item['id'])
                    record = (item, ids)
                    if previous is not None and previous != record:
                        raise PermissionError("归纳条目 ID 冲突")
                    for i in ids:
                        if i in session.sources and session.sources[i] != by_id[i]:
                            raise PermissionError("原文 ID 冲突或内容变化")
                        session.sources[i] = dict(by_id[i])
                    session.observations[item['id']] = record
                    items.append(item)
            session.calls.append(dict(query=query, kinds=kinds, items=items))
            sources = None
            if kwargs.get('include_source_facts') and 'observation' in kinds:
                sources = {i: fact_type(**session.sources[i]) for item in items
                           for i in item.get('source_fact_ids', [])}
            return result_type(results=[fact_type(**item) for item in items], source_facts=sources)

        async def _evidence_as_stored(self, bank_id, facts):
            session = _scope.get()
            if session is None or session.closed or session.engine is not self or session.bank != bank_id:
                raise PermissionError("没有该库的有效查阅会话")
            # External facts do not live in the native bank; never hydrate from another store.
            return facts

        async def answer_team(self, bank_id, query, reader, *, guidance="", **kwargs):
            if _scope.get() is not None:
                raise RuntimeError("不能在一次查阅中切换团队或读者")
            session = _Reading(self, bank_id, reader)
            token = _scope.set(session)
            try:
                if guidance:
                    kwargs["context"] = guidance
                result = await self.reflect_async(bank_id, query, **kwargs)
                out = result.model_dump(mode="json")
                actual = [item for group in out["based_on"].values() for item in group if item.get("text")]
                seen = {item["id"]:item for call in session.calls for item in call["items"]}
                for item in actual:
                    source = seen.get(item["id"])
                    if not source or source["text"] != item["text"]:
                        raise PermissionError("回答援引了本轮未查阅或已变化的资料")
                # Even an answer citing no IDs must recheck the entire read set.
                raw_ids = list(dict.fromkeys(
                    source_id for item in actual
                    for source_id in (session.observations[item['id']][1]
                                      if item['id'] in session.observations else [item['id']])
                ))
                verified = list(reader.resolve(raw_ids))
                # Legacy source-only readers reauthorize the exact ordered list of IDs.
                # A reader supplying summaries must instead return the source records.
                if not hasattr(reader, 'observations') and verified == raw_ids:
                    return out, session.calls, verified
                if any(not isinstance(item, dict) for item in verified):
                    raise PermissionError("来源复核需要完整记录")
                by_id = {item.get('id'): item for item in verified}
                if len(verified) != len(raw_ids) or set(by_id) != set(raw_ids):
                    raise PermissionError("来源复核不完整")
                for i in raw_ids:
                    expected = session.sources.get(i) or seen.get(i)
                    if expected is None or by_id[i] != expected:
                        raise PermissionError("来源内容发生变化")
                return out, session.calls, verified
            finally:
                session.closed = True
                _scope.reset(token)
    return TeamEngine
