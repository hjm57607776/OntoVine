"""Find compact, verbatim alternatives for a single quarantined Fresh14 draft.

No store, model or approval API. A complete lexical cover is only a reading aid.
Offsets are Python character offsets into one unchanged source message.
"""
import re

from team_memory.session_recall import keywords
from .knowledge_history import extract_turn


_BULLET = re.compile(r"^(?:\*{2})?(?:\d+[.)]|[-+*•]|[a-zA-Z][.)])\s+")
_CAVEAT = re.compile(
    r"\b(?:if|when|unless|until|only|except|otherwise|provided that|assuming|without|"
    r"however|instead|but|never|not|cannot|no|before|after|depending|despite|"
    r"subject to|at least|at most|note|caution|warning|correction|limitations?)\b"
    r"|n['’]t\b|仅限|如果|除非|否则|不适用|注意|更正", re.I)
_WARNING = re.compile(r"\b(?:only|never|not|cannot|except|unless|caution|warning|"
                      r"correction|limitations?)\b|n['’]t\b|仅限|除非|不适用|注意|更正", re.I)
_REQUIRED = re.compile(
    r"\b(?:not|never|only|without|unless|except|before|after|when|if|must|"
    r"always|all|at least|at most|no|cannot|days?|weeks?|months?|years?)\b"
    r"|n['’]t\b|[$€£%°<>≤≥]", re.I)
_POINTER = re.compile(r"^(?:it|they|this|these|those|such|that|its|their)\b", re.I)
_END = re.compile(r'(?<=[!?。！？])\s+|(?<=\.)(?=\s+[A-Z])\s+')
_ABBREVIATION = re.compile(r"\b(?:[a-z]|e\.g|i\.e|vs|mr|ms|mrs|dr|prof|etc)\.$", re.I)


def _body(text):
    return re.sub(r"https?://\S+", " ", _BULLET.sub("", text.strip()))


def _terms(text):
    # List ordinals are not quantities. Preserve high-impact words normally
    # dropped by the recall tokenizer. Don't treat numbers as equivalent units.
    body = _body(text)
    return set(keywords(body)) | {"@" + m[0].casefold() for m in _REQUIRED.finditer(body)}


def _pairs(text):
    words = keywords(_body(text))
    return set(zip(words, words[1:]))


def _units(text):
    """Never use a 420-character cut as a sentence boundary. Keep list items intact."""
    start = 0
    for line in text.splitlines(keepends=True):
        lo = start + len(line) - len(line.lstrip())
        hi = start + len(line.rstrip())
        start += len(line)
        if lo >= hi:
            continue
        body = text[lo:hi]
        if not _BULLET.match(body) and not body.startswith(("*", "#", "|")):
            for match in _END.finditer(text, lo, hi):
                if not _ABBREVIATION.search(text[lo:match.start()]):
                    yield lo, match.start()
                    lo = match.end()
        yield lo, hi


def _minimum(terms, hits, sizes, parents, required, max_chars, max_refs):
    """Exact set cover with prerequisites, ordered by characters, count, offsets.

    Branch on the rarest uncovered cue. Reject the turn on search exhaustion
    instead of returning an unverified partial optimum.
    """
    options = {t: [i for i, h in enumerate(hits) if t in h] for t in terms}
    best = None
    seen = set()

    def visit(chosen):
        nonlocal best
        if len(chosen) > max_refs or chosen in seen:
            return
        seen.add(chosen)
        if len(seen) > 20000:
            raise OverflowError
        cost = sum(sizes[i] for i in chosen)
        if cost > max_chars or (best and cost > best[0]):
            return
        missing = terms.difference(*(hits[i] for i in chosen))
        if not missing:
            score = (cost, len(chosen), tuple(sorted(chosen)))
            if best is None or score < best:
                best = score
            return
        cue = min(missing, key=lambda t: (len(options[t]), str(t)))
        for i in options[cue]:
            visit(chosen | parents[i] | {i})

    visit(frozenset(required))
    return best[2] if best else ()


def propose(bank, row, source, *, max_chars=1200, max_refs=6):
    """Return a quarantined proposal or a reason for abstention, never a draft row."""
    ident = row["id"]
    result = dict(id=ident, status="held", refs=[])

    def skip(reason):
        return dict(result, reason=reason)

    seq, turn = row["seq"], row["turn"]
    material = f"{bank}.{seq:03}"
    text = source["text"]
    if len(row["refs"]) != 1:
        return skip("locator")
    old = row["refs"][0]
    lo, hi = old["起"], old["止"]
    if not (ident.startswith(material + ".") and old["材料编号"] == material
            and row["version"] == old["版本"] == 1 and old["来源类型"] == "原件"
            and turn >= 0 and old["消息号"] == f"D{turn+1}" and old["位置"] == source["loc"]
            and row["speaker"] == source["who"] and old["发言人"] in ("原件", source["who"])
            and 0 <= lo < hi <= len(text) and old["摘句"] == text[lo:hi]):
        return skip("locator")

    claim = row["claim"]
    terms = _terms(claim)
    if not terms or not terms.difference(_terms(old["摘句"])):
        return skip("no_gain")
    if terms.difference(_terms(text)):
        return skip("incomplete_turn")
    raw = dict(bank=bank, seq=seq, turn=turn, text=text)
    denied = [(u["start"], u["end"]) for u in extract_turn(raw)
              if u["kind"] in {"private", "request"}]
    if any(a < hi and b > lo for a, b in denied):
        return skip("blocked_old")
    spans = list(_units(text))
    hits, parents, required, blocked = [], [], set(), set()
    # If a pair is available together, don't reconstruct it from unrelated hits.
    pairs = _pairs(claim)
    present = set()
    heading = None
    for i, (a, b) in enumerate(spans):
        body = text[a:b]
        label = _BULLET.sub("", body).strip("*_# ")
        header = label.endswith((":", "：")) or body.startswith("#") or (
            body.startswith("**") and body.endswith("**"))
        if any(x < b and y > a for x, y in denied) or body.endswith(("?", "？")):
            blocked.add(i)
        # Local "if/when" details stay within their whole list item. Keep
        # separate warnings and unscoped conditions even if they fall in a gap.
        if _WARNING.search(body) or (_CAVEAT.search(body) and (
                header or not _BULLET.match(body) or _CAVEAT.match(label))):
            required.add(i)
        linked = set()
        if heading is not None and (not header or _BULLET.match(body)):
            linked.add(heading)
        if i and _POINTER.match(label):
            linked.add(i-1)
        parents.append(linked.union(*(parents[j] for j in linked)))
        if header:
            heading = i
        here = pairs & _pairs(body)
        present.update(here)
        hits.append((terms & _terms(body)) | here)

    terms.update(present)
    required.update(set().union(*(parents[i] for i in required)))
    if required & blocked:
        return skip("blocked_context")
    for i in range(len(spans)):
        if i in blocked or parents[i] & blocked:
            hits[i].clear()
    if terms.difference(*hits):
        return skip("incomplete_units")
    try:
        selected = _minimum(terms, hits, [b-a for a, b in spans], parents, required,
                            max_chars, max_refs)
    except OverflowError:
        return skip("search_limit")
    if not selected:
        return skip("budget")
    if len(selected) < 2:
        return skip("single_unit")
    refs = []
    for i in selected:
        a, b = spans[i]
        refs.append(dict(old, 起=a, 止=b, 摘句=text[a:b], 发言人=source["who"]))
    return dict(result, claim=claim, speaker=source["who"], old=dict(old), refs=refs,
                seq=seq, turn=turn, reason="review_only")
