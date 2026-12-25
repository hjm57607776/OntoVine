"""Optional source checks inside the original dialogue reader's authorization scope."""


def augment(edition, db, q, search, cards):
    if edition not in ("r1", "r2"):
        raise ValueError("unknown dialogue edition")
    return search.reread(q["bank"], q["question"], cards, edition)
