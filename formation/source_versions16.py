"""Read-time projection of reviewed revisions; never changes stored records."""
from copy import deepcopy
from collections import Counter

def current_view(units, rows, decisions, *, history=False):
    units, rows = deepcopy(units), deepcopy(rows)
    if history:
        return dict(units=units, rows=rows, blocked=[], invalid=[])
    counts = Counter(r.get('id') for r in rows)
    index = {r['id']: r for r in rows if counts[r.get('id')] == 1}
    counts = Counter(u.get('id') for u in units)
    sources = {u['id']: u for u in units if counts[u.get('id')] == 1}
    def banks(row):
        return {sources[x['位置']].get('bank') for x in row.get('refs', []) if x.get('位置') in sources}
    confirmed, invalid = {}, []
    for old, d in decisions.items():
        if old not in index or not isinstance(d, (tuple, list)) or len(d) != 2 or not isinstance(d[0], str) or not isinstance(d[1], str) or not d[1].strip() or old == d[0]:
            invalid.append(dict(id=old, reason='invalid decision')); continue
        target = d[0]
        if target != '-' and (target not in index or index[target].get('status') != 'accepted' or not banks(index[old]) or banks(index[old]) != banks(index[target]) or None in banks(index[old])):
            invalid.append(dict(id=old, reason='invalid or cross-bank replacement')); continue
        confirmed[old] = d
    for old in list(confirmed):
        seen, node = set(), old
        while node in confirmed and node not in seen:
            seen.add(node); node = confirmed[node][0]
        if node in seen or (node in decisions and node not in confirmed):
            for i in seen:
                confirmed.pop(i, None); invalid.append(dict(id=i, reason='cyclic or invalid revision chain'))
    masks, blocked = {}, []
    for old, (target, reason) in confirmed.items():
        row = index[old]
        for ref in row.get('refs', []):
            uid, quote = ref.get('位置'), ref.get('摘句')
            if target == '-' and row.get('claim', '').strip() != (quote or '').strip():
                continue
            if uid not in sources:
                invalid.append(dict(id=old, reason='missing or ambiguous source')); continue
            masks.setdefault(uid, []).append((old, quote, reason))
    readable = []
    for u in units:
        entries, text = masks.get(u.get('id'), []), u.get('text', '')
        if not entries:
            readable.append(u); continue
        for old, quote, reason in entries:
            if not isinstance(quote, str) or not quote or quote not in text:
                text = ''; break
            text = text.replace(quote, '[已撤回的原文]')
        blocked.append(dict(unit=u['id'], atoms=[x[0] for x in entries], reasons=[x[2] for x in entries]))
        if text and text != '[已撤回的原文]':
            u['text'] = text; readable.append(u)
    return dict(units=readable, rows=[r for r in rows if r.get('id') not in confirmed], blocked=blocked, invalid=invalid)

def propose_supersessions(rows):
    """Suggest, but do not apply, same-bank and same-condition later values."""
    result = []
    for a in rows:
        t = a.get('triple')
        if a.get('status') != 'accepted' or not isinstance(t, (list, tuple)) or len(t) != 3 or a.get('seq') is None:
            continue
        for b in rows:
            n = b.get('triple')
            if b.get('status') != 'accepted' or not isinstance(n, (list, tuple)) or len(n) != 3 or a.get('bank') is None or a.get('bank') != b.get('bank') or t[:2] != n[:2] or t[2] == n[2] or a.get('limits', []) != b.get('limits', []):
                continue
            try:
                later = b.get('seq') is not None and b['seq'] > a['seq']
            except TypeError:
                later = False
            if later:
                result.append(dict(old=a['id'], new=b['id'], reason='同一主语、属性和条件的后序不同值，需人工复核'))
    return result
