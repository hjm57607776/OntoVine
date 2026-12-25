"""Recheck a clipped enumeration against its authorized turn, never a neighbouring turn."""
import re

from .dialogue_evidence import admissible
from .grounded_scope import describe
from .grounded_threads import compatible
from .knowledge_history import extract_turn, personal


_ORIGIN = ("bank", "seq", "turn", "loc", "role", "date")
_DASH = re.compile(r"(?:-[ \t]+|[–—][ \t]*)")


def _complete(row, turn, rows, permitted, indexed):
    # Only the clean, source-only schema is eligible for re-projection. In particular,
    # a turn with its own access/status metadata needs a separate authorization policy.
    if set(turn) != {*_ORIGIN, "text"}:
        return row
    start, end = row["start"], row["end"]
    if (any(row[k] != turn[k] for k in _ORIGIN)
            or not 0 <= start < end <= len(turn["text"])
            or turn["text"][start:end] != row["text"]):
        raise PermissionError("source drift")
    if row["text"].rstrip().endswith((".", "!", "?", "。", "！", "？", ";", "；")):
        return row
    if not indexed and not row["text"].rstrip().endswith((",", "，", "、")):
        return row

    # A legacy projection can have discarded a list item together with a trailing
    # preference. Require the current parser to separate the two independently.
    pieces = iter(extract_turn(turn))
    tail = next((p for p in pieces if p["start"] == end), None)
    private = next(pieces, None)
    if (not tail or not admissible(tail) or "\n" in tail["text"]
            or "\n" in row["text"][len(row["text"].rstrip()):]):
        return row
    peers = [peer for peer in rows if peer["bank"] == row["bank"]
             and peer["seq"] == row["seq"] and peer["turn"] == row["turn"]
             and peer["start"] < tail["end"] and peer["end"] > end]
    if peers:
        # R2 can also re-read an indexed continuation within the same sentence.
        # It must have its own authorization, even when it shares a source turn.
        peer = peers[0]
        if (not indexed or len(peers) != 1 or peer["id"] in indexed["seen"]
                or any(peer[k] != turn[k] for k in _ORIGIN)
                or peer["start"] != end or not tail["end"] <= peer["end"] <= len(turn["text"])
                or turn["text"][end:peer["end"]] != peer["text"]
                or not admissible(peer) or not permitted(peer) or not compatible(row, peer)):
            return row
    elif (not row["text"].rstrip().endswith((",", "，", "、"))
            or not private or private["kind"] != "private"
            or not _DASH.match(private["text"]) or tail["end"] != private["start"]):
        return row
    text = turn["text"][start:tail["end"]]
    item = dict(tail, profile=describe(tail["text"]))
    expanded = dict(row, text=text, end=tail["end"], profile=describe(text))
    if (personal(text) or not permitted(item) or not permitted(expanded)
            or not compatible(row, item)):
        return row
    expanded["continuation"] = peers[0]["id"] if peers else tail["id"]
    return expanded


def complete_group(group, history, rows, permitted, *, cap=470, indexed=None):
    """Only change already authorized excerpts. Keep attribution and exact source offsets."""
    if (len({(r["bank"], r["seq"]) for r in group}) != 1
            or not all(admissible(r) and permitted(r) for r in group)):
        raise PermissionError("unauthorized group")
    result = list(group)
    for i, row in enumerate(group):
        candidate = _complete(row, history[row["bank"], row["loc"]], rows, permitted, indexed)
        if candidate is row or any(not compatible(peer, candidate) for peer in result):
            continue
        trial = result.copy()
        trial[i] = candidate
        claim = "\n".join(f"[{r['loc']}] {r['role']}: {r['text'].strip()}" for r in trial)
        if len(claim) <= cap:
            result = trial
    return result
