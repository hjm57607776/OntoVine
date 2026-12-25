"""Read-only conversation retrieval with a bounded second pass over user events.

LongMemEval motivates a user-fact search alongside session search. Hindsight's
fusion and temporal re-ranking motivate separate candidates and soft time boosts.
No generated facts, metadata labels, or persistent embedding caches are used.
"""
import re

from team_memory.session_recall import _assistant, _features, _EVENT, _clip, keywords
from team_memory.session_focus import (_BACKREF, _GROUP, _REL, _QUANT, _calendar_days,
                           _date, _excerpt)


_PERSON = re.compile(r"\b(?:I|my|we|our|I've|I'm)\b", re.I)
_RECENT = re.compile(r"\b(?:now|currently|these days|changed|latest|updated|newest|most recent)\b", re.I)
_FOLLOW = re.compile(r"\b(?:by the way|incidentally|speaking of|also|in fact|actually)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _evidence(text, aggregate):
    return (.40 * bool(_EVENT.search(text)) + .14 * bool(_PERSON.search(text))
            + .18 * bool(_REL.search(text)) + .10 * bool(_FOLLOW.search(text))
            + .18 * (aggregate and bool(_QUANT.search(text))))


def _dense(question, rows, sessions, aggregate, previous):
    """Expand sparse candidates with personal statements and short event passages."""
    from team_memory.session_semantic import encoder
    top = sorted(rows, key=lambda r: -r['role'])[:40]
    extras = sorted(rows, key=lambda r: -r['event'])[:24]
    texts = ['Represent this sentence for searching relevant passages: '+question]
    lookups = []
    seen = set()
    for row in top + extras:
        idx = row['index']
        if idx in seen:
            continue
        seen.add(idx)
        turns = sessions[idx]['turns']
        users = [(score, i) for score, i, role in row['peaks'] if role == 'user']
        agents = [(score, i) for score, i, role in row['peaks'] if role == 'assistant']
        chosen = [i for _, i in sorted(users, key=lambda x: -x[0])[:2]]
        if previous and agents:
            chosen.append(max(agents)[1])
        if row['facts']:
            chosen.append(max(row['facts'], key=row['facts'].get))
        for i in dict.fromkeys(chosen):
            line = turns[i][1]
            # The event may occur after an unrelated preamble.
            if len(line) > 500 and turns[i][0] == 'user':
                parts = _SENTENCE.split(line)
                line = max(parts, key=lambda t: _evidence(t, aggregate)+
                           len(set(keywords(t)) & set(keywords(question))))
            texts.append(line)
            lookups.append((idx,i))
    if lookups:
        vectors = encoder()(texts)
        for (idx, i), value in zip(lookups, (vectors[1:] @ vectors[0]).tolist()):
            rows[idx]['sims'][i] = value


def _user_excerpt(question, turns, row, cap):
    """Keep whole turns first. Use residual space only for a contiguous quote."""
    scores = []
    peak = max((v for v, _, who in row['peaks'] if who == 'user'), default=0.) or 1.
    target = set(keywords(question))
    for score, i, role in row['peaks']:
        if role != 'user':
            continue
        value = (.66 * score/peak + .60 * row['facts'][i]
                 + .52 * max(0., row['sims'].get(i, 0.)-.35))
        scores.append((value, i))
    scores.sort(key=lambda pair: (-pair[0], pair[1]))
    kept = {}
    available = cap
    for _, i in scores:
        text = turns[i][1]
        cost = len(text)+7
        if cost <= available:
            kept[i] = text
        elif not kept:
            kept[i] = _clip(text, available-9, target)
        else:
            continue
        available -= len(kept[i])+7
    if available > 95:
        for _, i in scores:
            if i not in kept:
                kept[i] = _clip(turns[i][1], available-9, target)
                break
    ids = sorted(kept)
    return '\n'.join('user: '+kept[i] for i in ids), ids


def retrieve(question, question_date, sessions, *, limit=7, characters=8400, semantic=True):
    """Return local indices and passages from caller-authorized turns only."""
    if type(limit)!=int or not 1<=limit<=50 or type(characters)!=int or characters<250*limit:
        raise ValueError("invalid reading budget")
    if not question.strip():
        raise ValueError("empty question")
    previous = bool(_BACKREF.search(question) or _assistant(question) and
                    not re.search(r'(?i)(?:any|some) suggestions|would you|could you recommend|do you have any',question))
    aggregate = bool(_GROUP.search(question))
    rows = _features(question, sessions)
    scale = max((r['role'] for r in rows), default=1.) or 1.
    base = max((r['whole'] for r in rows), default=1.) or 1.
    for r in rows:
        turns = sessions[r['index']]['turns']
        r['facts'] = {i:_evidence(turns[i][1], aggregate) for v,i,role in r['peaks'] if role=='user'}
        r['event'] = max((v/scale + .50*r['facts'][i] for v,i,role in r['peaks']
                          if role=='user'),default=0.)
        r['sims'] = {}
    if semantic and rows:
        _dense(question, rows, sessions, aggregate, previous)
    today = _date(question_date)
    offset = _calendar_days(question)
    recent = bool(_RECENT.search(question))
    for r in rows:
        overlap = .75*r['role']/scale + .25*r['whole']/base
        similarity = max(0.,(max(r['sims'].values(),default=0.)-.33)/.50)
        if previous:
            sparse = .40*r['role']/scale + .60*r['whole']/base
            score = .92*sparse + .08*similarity if semantic else sparse
        else:
            sparse = .81*overlap + .19*r['event']
            score = .55*sparse + .45*similarity if semantic else sparse
        date = _date(sessions[r['index']]['date'])
        if date and today:
            gap = (today-date).days
            if offset:
                score += .18*max(0.,1-abs(gap-offset)/max(3.,.50*offset))
            elif recent and gap >= 0:
                score *= 1.+.08*(.5**(gap/30))
        r['score'] = score
    order = sorted((n for n,r in enumerate(rows) if r['peaks']), key=lambda i:-rows[i]['score'])
    count = min(limit,len(order),3 if previous else limit)
    weights = [(.68,.23,.09)[i] if previous else 1.-.30*i/max(count-1,1) for i in range(count)]
    excerpts, locations = [], []
    spare = 0
    for k,j in enumerate(order[:count]):
        cap = int(characters*weights[k]/sum(weights)) + spare
        session, row = sessions[j], rows[j]
        if previous or not row['facts']:
            text, positions = _excerpt(question, session, row, cap, True)
        else:
            text, positions = _user_excerpt(question, session['turns'], row, cap)
        spare = cap-len(text)
        if not text:
            continue
        stamp = session['date']
        date = _date(stamp)
        if today and date and aggregate:
            gap = (today-date).days
            stamp += f' [session date is {abs(gap)} days {"before" if gap>=0 else "after"} question date]'
        excerpts.append(dict(id=len(excerpts)+1,date=stamp,text=text))
        locations.append(dict(session=j,turns=positions))
    return dict(ranking=order[:max(10,limit)],locations=locations,excerpts=excerpts)
