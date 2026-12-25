"""Source-bound graph navigation; paths are retrieval hints, not inferred facts."""
from collections import Counter, deque
import unicodedata
from .grounded_scope import describe, compare_profiles


def _norm(x):
    return ' '.join(unicodedata.normalize('NFKC', str(x or '')).casefold().split())


def expand_links(rows, seeds, *, hops=2, limit=8, aliases=None):
    """Return additional IDs and paths. aliases maps surface names to canonical names.

    Multiple canonical names for an alias make it unusable. Optional endpoint
    types and bank/tenant/scope fields constrain joins. No facts are inferred.
    """
    counts = Counter(r.get('id') for r in rows)
    pool = {r['id']: r for r in rows if r.get('id') is not None and counts[r['id']] == 1
            and r.get('status', 'accepted') == 'accepted' and r.get('visible', True)
            and r.get('active', True) and not r.get('blocked')
            and isinstance(r.get('triple'), (list, tuple)) and len(r['triple']) == 3}
    amap = {}
    for key, value in (aliases or {}).items():
        values = value if isinstance(value, (list, tuple, set)) else [value]
        amap[_norm(key)] = {_norm(v) for v in values if _norm(v)}
    def canonical(value):
        name, visited = _norm(value), set()
        while name in amap:
            if name in visited or len(amap[name]) != 1:
                return ''
            visited.add(name)
            name = next(iter(amap[name]))
        return name
    def endpoint(row, side):
        return canonical(row['triple'][0 if side == 'subject' else 2])
    profiles = {k: describe('；'.join(str(r.get(f) or '') for f in ('question', 'claim', 'scope'))) for k, r in pool.items()}
    def compatible(a, aside, b, bside):
        if not endpoint(a, aside) or endpoint(a, aside) != endpoint(b, bside):
            return False
        at, bt = _norm(a.get(aside + '_type')), _norm(b.get(bside + '_type'))
        if at and bt and at != bt:
            return False
        # A topic category is not an entity type. A vocabulary owner may
        # explicitly declare one canonical entity namespace across topics.
        shared = a.get('entity_namespace') and a['entity_namespace'] == b.get('entity_namespace')
        if not shared and not (at and bt) and a.get('category') and b.get('category') and _norm(a['category']) != _norm(b['category']):
            return False
        for key in ('bank', 'tenant', 'scope_id', 'source_scope','entity_namespace'):
            if a.get(key) != b.get(key):
                return False
        return compare_profiles(profiles[a['id']], profiles[b['id']])['status'] != 'conflict'
    seeds = list(dict.fromkeys(k for k in seeds if k in pool))
    out = {'added': [], 'paths': {}, 'edges': {}, 'interpretation': 'retrieval only; paths are not inferred facts'}
    if limit <= 0 or hops <= 0:
        return out
    seen = set(seeds)
    for root in seeds:
        queue, local, deferred = deque([(root, [root])]), {root}, []
        while queue and len(out['added']) < limit:
            current, path = queue.popleft()
            if len(path) - 1 >= hops:
                continue
            a, candidates = pool[current], []
            for k, b in pool.items():
                if k in local:
                    continue
                if compatible(a, 'object', b, 'subject'):
                    candidates.append((0, k, 'forward'))
                elif compatible(a, 'subject', b, 'object'):
                    candidates.append((1, k, 'reverse'))
                elif compatible(a, 'subject', b, 'subject'):
                    candidates.append((2, k, 'shared_subject'))
            for _, k, kind in sorted(candidates, key=lambda x: x[0]):
                if kind != 'forward':
                    deferred.append((k, path + [k], kind))
                    continue
                local.add(k)
                newpath = path + [k]
                if k not in seen:
                    seen.add(k)
                    out['added'].append(k)
                    out['paths'][k] = newpath
                    out['edges'][k] = kind
                    if len(out['added']) >= limit:
                        break
                if kind == 'forward':
                    queue.append((k, newpath))
        for k, path, kind in deferred:
            if len(out['added']) >= limit:
                break
            if k not in seen:
                seen.add(k)
                out['added'].append(k)
                out['paths'][k] = path
                out['edges'][k] = kind
        if len(out['added']) >= limit:
            break
    return out
