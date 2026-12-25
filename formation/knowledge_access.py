"""Project an authorized, reviewed memory snapshot into grounded search and native Reflect.

Only active rows are exposed to the real interfaces. Diagnostic ablations live
outside this module. Navigation paths guide retrieval; they never create a claim.
"""
from collections import defaultdict
from functools import lru_cache
import re
import unicodedata

from .grounded_scope import compare_profiles, describe
from .knowledge_links16 import expand_links
from .offline_knowledge import ontology, package
from .offline_recall import MemoryReader
from .source_versions16 import current_view


def project_visible(units, rows, decisions):
    """The caller supplies a single ACL scope. Historical records stay in storage."""
    if any(not x.get("visible", True) or x.get("blocked") for x in [*units, *rows]):
        raise PermissionError("expected a pre-authorized snapshot")
    if any(x.get("status") != "accepted" or not x.get("active", True) for x in rows):
        raise PermissionError("unreviewed atom in snapshot")
    if len({u["bank"] for u in units}) != 1:
        raise PermissionError("cannot mix source banks")
    if any(len({e['id'] for e in g}) != len(g) for g in (units, rows)):
        raise ValueError("ambiguous source or atom identifiers")
    view = current_view(units, rows, decisions)
    if view["invalid"]:
        raise ValueError("incomplete or conflicting version decisions")
    return view


def make_reader(units, rows, embed, *, composite=True):
    """Build an index for a particular read view; never share vectors across views."""
    import numpy as np
    if not units:
        raise ValueError("no readable source")
    bank = units[0]["bank"]
    by = {u["id"]:u for u in units}
    if any(r.get("bank", bank) != bank for r in rows):
        raise PermissionError("atom from another bank")
    if not composite:
        rows = [dict(r, topic_id=r['id']) for r in rows]
    groups = package(rows)
    if any(topic["held"] for topic in groups.values()):
        raise ValueError("a topic contains unverified citations")
    locate = {}
    for row in rows:
        refs = row["refs"]
        if not refs or any(not x.get("摘句") or x["位置"] not in by or x["摘句"] not in by[x["位置"]]["text"] for x in refs):
            raise PermissionError("evidence missing, masked, or revoked")
        locate[row["id"]] = list(dict.fromkeys(x["位置"] for x in refs))
    raw = embed([u["text"] for u in units])
    av = embed([r['question']+' | '+r['claim'] for r in rows]) if rows else np.empty((0,384))
    mem = dict(rows=rows, graph=ontology(rows), topics=groups, locate=locate, selected=locate)
    return MemoryReader(bank, units, raw, mem, av)


def _normalize(x):
    return ' '.join(unicodedata.normalize("NFKC",x).casefold().split())


class KnowledgeIndex:
    """Read-only bank. Share among requests only within one permission snapshot."""
    def __init__(self, reader, query_encoder, *, rank=None, aliases=None):
        self.reader=reader
        self.vector=query_encoder
        self.rank=rank or (lambda r,q,v:r.retrieve(q,v))
        self.units={u['id']:u for u in reader.units}
        self.pool=reader.by_id
        self.subjects=defaultdict(list)
        for key,r in self.pool.items():
            if len(r.get('triple',()))==3:
                term=_normalize(r['triple'][0])
                if term:
                    self.subjects[term].append(key)
        # Cache paths on this one snapshot, never across a revision.
        @lru_cache(maxsize=2048)
        def traverse(key):
            return expand_links(self.reader.rows,[key],hops=3,limit=16,aliases=aliases)
        self.traverse=traverse

    def anchors(self, query, seeds):
        text=_normalize(query)
        # Prefer longest explicit names. Match on word boundaries, so e.g.
        # a short alias inside another name cannot activate that other entity.
        names=sorted((s for s in self.subjects if s in text and len(s)>=2),key=len,reverse=True)
        if not names:
            return list(seeds[:1])
        pattern='|'.join(re.escape(n) for n in names)
        found=[m[0] for m in re.finditer(r'(?<!\w)(?:'+pattern+r')(?!\w)',text)]
        ids=[]
        for name in sorted(found,key=len,reverse=True):
            group=self.subjects[name]
            types={self.pool[x].get('subject_type') for x in group if self.pool[x].get('subject_type')}
            if len(types)>1:
                continue
            allowed=[k for k in group if compare_profiles(describe(query),describe(self.pool[k]['claim']))['status']!='conflict']
            ids.extend(k for k in seeds if k in allowed)
            ids.extend(k for k in allowed if k not in ids)
        return list(dict.fromkeys(ids))[:3] or list(seeds[:1])

    def search_ids(self, query, *, graph=True, limit=6):
        rr=self.rank(self.reader,query,self.vector(query))
        start=rr['ours' if graph else 'nograph']
        seeds=rr.get('seeds',[])
        anchors=self.anchors(query,seeds) if graph else []
        direct,more,via,paths=[],[],[],{}
        for k in anchors:
            link=self.traverse(k)
            direct.append(k)
            for other in link['added']:
                path=link['paths'][other]
                if any(compare_profiles(describe(query),describe(self.pool[t]['claim']))['status']=='conflict' for t in path):
                    continue
                paths.setdefault(other,path)
                if link['edges'][other]=='forward':
                    more.append(other)
                else:
                    via.append(other)
        atoms=list(dict.fromkeys(direct+more+seeds+via))
        def refs(ids):
            return [s for k in ids for s in self.reader.mem['locate'][k]]
        if graph and anchors:
            # Leave a slot for direct textual evidence, including material
            # that has not been reduced to a claim yet.
            candidates=refs(direct[:1])+start[:1]+refs(more)+refs(direct[1:])+start[1:4]+refs(via[:1])+start
        else:
            candidates=start
        ids=list(dict.fromkeys(candidates))[:limit]
        return dict(ids=ids,atoms=atoms,paths=paths,seeds=seeds,anchors=anchors,source=rr['source'])

    def session(self):
        return KnowledgeSession(self)


class KnowledgeSession:
    """One answer, one authorized snapshot. Stable topic IDs map to cited sources."""
    def __init__(self,index):
        self.index=index
        self.seen=set()

    def _fact(self,key):
        u=self.index.units[key]
        f=dict(id=key,text=u['text'],fact_type='world')
        if u.get('date'):
            f['mentioned_at']=u['date']+'T00:00:00Z' if len(u['date'])==10 else u['date']
        return f

    def resolve(self,ids):
        if not set(ids)<=self.seen:
            raise PermissionError("cannot resolve unrequested sources")
        return [self._fact(i) for i in ids]

    def search(self,query):
        ids=self.index.search_ids(query)['ids']
        self.seen.update(ids)
        return self.resolve(ids)

    def observations(self,query):
        ranked=self.index.search_ids(query)
        groups=self.index.reader.mem['topics']
        visited=set()
        out=[]
        for k in ranked['atoms']:
            r=self.index.pool[k]
            tid=r['topic_id']
            if tid in visited:
                continue
            visited.add(tid)
            t=groups[tid]
            keys=[i for i in t['members'] if compare_profiles(describe(query),describe(self.index.pool[i]['claim']))['status']!='conflict']
            if not keys:
                continue
            # A topic may contain conditional alternatives. Copy the claims,
            # never derive a new answer, and keep the exact evidence set.
            keys=list(dict.fromkeys([k]+keys)) if k in keys else keys
            keys=keys[:5]
            lines=[self.index.pool[i]['claim'] for i in keys]
            ids=list(dict.fromkeys(s for i in keys for s in self.index.reader.mem['locate'][i]))
            self.seen.update(ids)
            item=dict(id='summary.'+'.'.join(keys),fact_type='observation',
                      text=t['title']+'\n'+'\n'.join(lines),source_ids=ids)
            out.append(item)
            if len(out)==6:
                break
        return out
