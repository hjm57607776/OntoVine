"""Only explicit, source-locatable endpoints of a reviewed assertion.

The model supplies the direction. Neither text order nor co-occurrence can
create an assertion. A shared spelling is a search key, not an identity axiom.
"""
import re
import unicodedata


_FIELD = re.compile(r"(?:^|[；;])\s*(主语实例|宾语实例)\s*[:：]\s*([^；;]*)")


def name_key(name):
    """Normalize only for navigation, after a literal source check."""
    text = unicodedata.normalize("NFKC", name).casefold()
    return re.sub(r"\s*,\s*", ",", " ".join(text.split()))


def token_pattern(name):
    # Latin names must not match pieces of another name. Chinese names can
    # appear inside unsegmented sentences, including next to Latin identifiers.
    word = r"[^\W\u3400-\u9fff]"
    left = f"(?<!{word})" if re.match(word, name) else ""
    right = f"(?!{word})" if re.match(word, name[-1]) else ""
    return left + re.escape(name) + right


def grounded_pair(statement, evidence_text) -> tuple[str, str] | None:
    """Return (subject, object) only when both occur in the same cited quote.

    Accept a single quotation or an iterable of quotations. Never concatenate
    unrelated fragments, and never count a substring of one name as the other.
    """
    qualifier = statement.get("限定") if isinstance(statement, dict) else None
    if not isinstance(qualifier, str):
        return None
    fields = _FIELD.findall(qualifier)
    names = {field: value.strip() for field, value in fields}
    if len(fields) != 2 or len(names) != 2:
        return None
    a, b = names["主语实例"], names["宾语实例"]
    if (not a or not b or name_key(a) == name_key(b)
            or not all(any(c.isalnum() for c in s) for s in (a, b))):
        return None
    quotes = [evidence_text] if isinstance(evidence_text, str) else evidence_text
    for quote in quotes or ():
        if not isinstance(quote, str) or a not in quote or b not in quote:
            continue
        for first in re.finditer(token_pattern(a), quote):
            if any(second.start() >= first.end() or second.end() <= first.start()
                   for second in re.finditer(token_pattern(b), quote)):
                return a, b
    return None
