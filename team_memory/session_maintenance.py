"""Incrementally refresh a conversation bank using only authorized, source-aligned passages.

A conversation is an evidence index, not a claim. Membership never implies that
two speakers agree. Model-based decisions about claims remain in the team Journal.
"""
from collections import defaultdict
from team_memory.memory_maintenance import stale_records
from team_memory.memory_topics import SessionTopics
from team_memory.memory_observations import fingerprint

def reviewed(row):
    return dict(id=row['id'],version=row.get('version',1),question=row.get('title') or row['loc'],
        claim=row['text'].strip(),limits=[],explanations=[],
        refs=[dict(材料编号=row['bank']+'-'+str(row['seq']),版本=row.get('version',1),
                   位置=row['loc']+'@'+str(row['start']),摘句=row['text'].strip())],
        **{k:row[k] for k in ('metadata','active','checked','visible','eligible','status') if k in row})

class SessionMaintenance:
    def __init__(self,path):
        self.index=SessionTopics(path)

    def process(self,bank,reader,*,write=False,today=None):
        rows=list(reader())
        if any(r['bank']!=bank for r in rows):
            raise PermissionError('只能归纳当前可见资料库')
        flags=stale_records([reviewed(r) for r in rows],today=today)
        blocked={f['id'] for f in flags if f['blocked']}
        def snapshot():
            live=list(reader())
            if live!=rows:raise PermissionError('会话已变更，请重新归纳')
            return [r for r in live if r['id'] not in blocked]
        result=(self.index.sync if write else self.index.view)(bank,snapshot)
        if not result['fresh']:
            raise PermissionError('资料变化后须先刷新专题')
        by_id={r['id']:r for r in rows}
        # Group only identical, attributed statements. Keep every source pointer.
        sets=defaultdict(list)
        for t in result['topics']:
            for k in t['keys']:
                r=by_id[k]
                mark=fingerprint([r['role'],r['seq'],r['text'].strip(),r.get('title'),r.get('profile')])
                sets[mark].append(k)
        groups=[ids for ids in sets.values() if len(ids)>1]
        return dict(**result,flags=flags,duplicates=groups,stamp=fingerprint(
            [result['topics'],flags,groups]))

def related_turns(topic,by_id,seeds,permitted,*,limit=12):
    """One hop to nearby answers by the same speaker. Re-check the question scope."""
    from formation.grounded_scope import compare_profiles
    from formation.grounded_threads import terms
    found={}
    for rank,k in enumerate(seeds):
        a=by_id[k]
        if a['bank']!=topic['bank'] or a['seq']!=topic['seq'] or k not in topic['keys']:
            raise PermissionError('种子记录不属于本专题')
        if not permitted(a):continue
        title=terms(a.get('title',''))
        for j in topic['keys']:
            if j in seeds:continue
            r=by_id[j]
            if (r['bank']!=a['bank'] or r['seq']!=a['seq']):raise PermissionError('专题来源不一致')
            dist=abs(r['turn']-a['turn'])
            if dist>4 or r['role']!=a['role'] or not permitted(r):continue
            if compare_profiles(a['profile'],r['profile'])['status']=='conflict':continue
            shared=bool(set(a.get('lists',())) & set(r.get('lists',())))
            overlap=len(terms(r.get('title',''))&title)
            if dist>2 and not shared and not overlap:continue
            score=(shared, dist==0, min(3,overlap), -dist, -rank, -r['turn'], -r['start'])
            if j not in found or score>found[j]:found[j]=score
    return sorted(found,key=found.get,reverse=True)[:limit]
