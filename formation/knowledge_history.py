"""Question-free source projection. No profile is created from a speaker's likes or style."""
import hashlib,re
from team_memory.session_recall import keywords
_PROFILE=re.compile(
 r"\b(?:i|we)\s+(?:really\s+|personally\s+|generally\s+|usually\s+)?(?:prefer|love|like|hate|enjoy|dislike|would prefer|favo[u]?r)\b"
 r"|\b(?:my|our|your|their|his|her)\s+(?:personal\s+)?(?:favo[u]?rite|preference|writing style|preferred)\b"
 r"|\b(?:you|he|she|they)\s+(?:prefer[s]?|love[s]?|like[s]?|enjoy[s]?|hate[s]?|dislike[s]?)\b"
 r"|\b(?-i:[A-Z][a-z]+)\s+(?:prefers|loves|likes|enjoys|hates|dislikes)\b"
 r"|\b(?:i(?:\s+am|['’]m)|(?:he|she|(?-i:[A-Z][a-z]+))(?:\s+is|['’]s))\s+(?:also\s+)?a\s+(?:(?:big|huge|great)\s+)?fan\s+of\b"
 r"|\b(?:please |always |usually |can you |could you )?(?:answer|reply|write|respond|explain|keep (?:it|answers?)) (?:to me )?(?:briefly|concisely|succinctly|in (?:a |my |the )?(?:short|friendly|casual|formal|bullet|concise)|short|simple|brief)\b"
 r"|\b(?:i|we) (?:want|need|would like) (?:my |your )?(?:replies|answers|responses) (?:to be|in)\b"
 r"|(?:我|我们|用户|你|他|她)(?:个人|更|比较|一向|总是|最|很|通常|非常|特别|不)?(?:喜欢|偏爱|偏好|习惯|爱用|讨厌|惯用)"
 r"|(?:以后|每次|总是|请|尽量|一直)[^,，;；。！？.!?\n]{0,14}(?:简短|简洁|口语|语气|风格|幽默|分点|用中文|用英文)"
 r"|(?:回复|回答|解释|写作)[^,，;；。！？.!?\n]{0,6}(?:风格|简洁|简短|口语|语气|精简|少说|精炼)",re.I)
def personal(text):
    return bool(_PROFILE.search(text))
_ACTION=re.compile(r'\b(?:use|add|combine|replace|consider|check|ensure|try|avoid|choose|prepare|take|apply|focus|look for|start|find|learn|include|need|help|suggest|recommend|requires?|works?|allows?|improves?|means|results?|important|essential|good|should|can|could|must|when|if|because|only|depends|before|under)\b|需要|应当|必须|建议|前提|可以|不能|因为|条件|试验|表明|适用|只有|仅限|参数|规定|要求',re.I)
_CHAT=re.compile(r"^(?:(?:hello|hi|hey|wow|sure|thanks|thank you|okay|great|of course|sounds good|goodbye|bye|that's great|awesome|you're welcome|no problem|好的|谢谢|你好)[ ,.!?，。！？]*)+$",re.I)
_SENT=re.compile(r'''(?<=[。！？；])|(?<=[!?;])(?=\s+)|(?<=\.)(?=\s+["'“(A-Z0-9])''')
_LIST=re.compile(r'^\s*(?:[-*•+] |\d+[.)] |[#]{1,6}\s|[|]|[A-Za-z][.)]\s|\*\*)')
def spans(raw,limit=420):
    """Keep list formatting and absolute offsets. Split preferences before selecting claims."""
    base=0
    for line in raw.splitlines(keepends=True):
        end=base+len(line)
        cuts={base,end}
        if not _LIST.match(line) or len(line)>limit or personal(line):
            cuts.update(base+m.end() for m in _SENT.finditer(line))
        if personal(line):
            cuts.update(base+m.end() for m in re.finditer(r'[,，;；]|(?=\b(?:but|however)\b)|(?=不过|(?<!不)但(?!凡))',line,re.I))
            # A trailing preference after a dash should not consume the last list item.
            # Only split immediately before a recognized profile, never inside a compound word.
            for m in re.finditer(r'(?:(?<=\s)-[ \t]+|[–—][ \t]*)',line):
                prefix=_SENT.split(line[:m.start()])[-1]
                # Restrict recovery to an enumerated tail. Never release an opinion
                # or an unrelated lead-in just because it precedes a profile clause.
                if (_PROFILE.match(line,m.end()) and not personal(prefix)
                        and len(re.findall(r'[,，、]',prefix))>=2):
                    cuts.add(base+m.start())
        places=sorted(cuts)
        for a,b in zip(places,places[1:]):
            while b-a>limit:
                mark=raw.rfind(' ',a+limit//2,a+limit)
                cut=mark+1 if mark>a else a+limit
                yield a,cut
                a=cut
            if b>a:yield a,b
        base=end
def decide(text):
    t=text.strip()
    if not t or _CHAT.fullmatch(t) or not re.search(r'\w',t):return 'filler'
    if personal(t):return 'private'
    if t.endswith(('?','？')) and not _LIST.match(t):return 'request'
    if _LIST.match(t):return 'list'
    if _ACTION.search(t) or re.search(r'\d|\b(?:is|are|was|were|by|shows?|found|designed|offers?|features?|has|contains?|includes?)\b',t,re.I):return 'statement'
    return 'context'
def extract_turn(turn):
    # A phrase such as "she" + newline + "loves" can straddle an atom boundary.
    # Suppress every intersecting span before writing either the atom or its vector.
    blocked=[m.span() for m in _PROFILE.finditer(turn['text'])]
    for a,b in spans(turn['text']):
        raw=turn['text'][a:b]
        k='private' if any(a<hi and b>lo for lo,hi in blocked) else decide(raw)
        uid=hashlib.sha256(f"{turn['bank']}/{turn['seq']}/{turn['turn']}/{a}/{b}".encode()).hexdigest()[:22]
        yield dict(turn,id=uid,start=a,end=b,text=raw,kind=k)
def phrase(text):
    return ' '.join(dict.fromkeys(keywords(text)[:16]))
