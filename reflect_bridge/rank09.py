"""Reflect 查阅可见判断。分数只用于排序，附注和原话始终随主句返回。"""
from collections import Counter
from itertools import zip_longest
from math import log, fsum
import re
import unicodedata

from team_memory import retrieval
from team_memory.memory_recall import split_question
from formation.recall_filter import terms


_DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")
_CN = re.compile(r"[零〇一二两三四五六七八九十百千]{1,12}(?=版|号|年|月|日|周|天|小时|分钟|秒|次|批|台|个|级|期|轮|组|条|页|米|度|倍|档)")
_VERSION = re.compile(r"(?<![a-z0-9])v\s*(\d+(?:\.\d+)*)|版本\s*(\d+(?:\.\d+)*)|第?(\d+(?:\.\d+)*)\s*版")
_CODE = re.compile(r"(?<![a-z0-9])[a-z]+[-_]?\d+[a-z0-9]*(?:[-_.][a-z0-9]+)*")
_ASK = re.compile("请问|是否|怎么|多少|哪些|需要|什么|如何|可以|能否|为什么|怎样|有没有")


def _number(m):
    s = m[0].translate(_DIGITS)
    if s.isdigit():
        return s
    value = 0
    for unit, scale in (("千", 1000), ("百", 100), ("十", 10)):
        if unit in s:
            head, _, s = s.partition(unit)
            if head and not head.isdigit():
                return m[0]
            value += int(head or 1) * scale
    return str(value + int(s or 0)) if not s or s.isdigit() else m[0]


def _normal(s):
    s = unicodedata.normalize("NFKC", s).casefold()
    s = _CN.sub(_number, s)
    return _VERSION.sub(lambda m: " v" + next(filter(None, m.groups())) + " ", s).strip()


def _words(s):
    # 型号作为完整词参与统计，避免让连字符两侧的片段制造伪命中。
    codes = {m[0].replace("-", "").replace("_", "") for m in _CODE.finditer(s)}
    return terms(_CODE.sub(" ", _ASK.sub(" ", s))) | codes


def _project(s):
    names = re.findall(r"([a-z]+|[一-鿿]{1,2})\s*项目", s)
    return {x[-1] if x[-1] in "甲乙丙丁戊己庚辛壬癸" else x for x in names}


def _codes(words):
    codes = {t for t in words if _CODE.fullmatch(t)}
    versions = {t for t in codes if re.fullmatch(r"v\d+(?:\.\d+)*", t)}
    return codes - versions, versions


def _literal(needle, text):
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", text))


def _index(row):
    parts = [row, *row.get("limits", ()), *row.get("explanations", ())]
    refs = [r for p in parts for r in p.get("refs", ())]
    sources = frozenset(str(r["材料编号"]) for r in refs if r.get("材料编号"))
    lines = [p["claim"] for p in parts] + [r.get("摘句", "") for r in refs]
    body = _normal(" ".join(dict.fromkeys(lines + list(row.get("concepts", ())))))
    title = _normal(row.get("question", "")).rstrip("?!。")
    meta = [_normal(x) for x in sources] + [_normal(str(r.get("位置", ""))) for r in refs]
    return body, title, sources, meta, _words(body), _words(title)


def _route(part, index, cards, limit):
    q = _normal(part)
    query = _words(q)
    if not query:
        return []
    df = Counter(t for *_, body, title in index for t in query & (body | title))
    weight = {t: (.5 + log((len(index)+1)/(n+.5))) *
              (2 if _CODE.fullmatch(t) else 1) for t, n in df.items()}

    def mass(words):
        return fsum(weight[t] for t in words)

    try:
        dense = retrieval.dense_scores(part, cards, "card")
    except Exception:
        dense = {}  # 本机向量服务未就绪时仍可查原句、编号和术语。
    peak = max(dense.values(), default=0)
    lex, matches, conflicts = {}, {}, set()
    codes = _codes(query)
    projects = _project(q)
    for i, (body, title, _, meta, words, heading) in enumerate(index):
        primary = query & words
        other = query & heading - primary
        matches[i] = primary | other
        exact = _literal(q, body) or q == title or any(len(x) >= 2 and _literal(x, q) for x in meta)
        lex[i] = mass(primary) + .48 * mass(other) + 1.5 * exact
        # 明示的不同型号、项目或版次降权；未写型号的补充说明仍有机会。
        for wanted, found in zip(codes, _codes(words)):
            if wanted and found and wanted.isdisjoint(found):
                conflicts.add(i)
        named = _project(body)
        if projects and named and projects.isdisjoint(named):
            conflicts.add(i)

    if _CODE.fullmatch(q) and not any(lex.values()):
        return []
    high = max(lex.values(), default=0) or 1
    lexical = {i: s for i, s in lex.items() if s >= high * .22 and
               (any(not x.isnumeric() for x in matches[i]) or len(query) == 1 or s >= 1.5)}
    semantic = {i: s for i, s in dense.items()
                if s >= max(peak - .085, .44 if i in lexical else .55)}
    score = Counter()
    for route in (lexical, semantic):
        for pos, i in enumerate(sorted(route, key=route.get, reverse=True)):
            score[i] += 1 / (6 + pos)
    for i in score:
        score[i] += lex[i] / high
    topics = {index[i][1] for i in score if index[i][1] and i not in conflicts}
    for i, (_, title, *_) in enumerate(index):
        if title in topics:
            score[i] = max(score[i], .24)
        if i in conflicts and i in score:
            score[i] *= .12

    # 按尚未覆盖的检索词、同题条件和独立出处动态补齐窗口。
    selected, covered, seen, questions = [], set(), set(), set()
    def priority(i):
        _, title, docs, *_ = index[i]
        bonus = .65 * mass(matches[i] - covered) / high
        bonus += .12 * bool(docs - seen) + .10 * (title in questions)
        return score[i] + (0 if i in conflicts else bonus), -i

    while score and len(selected) < limit:
        i = max(score, key=priority)
        del score[i]
        selected.append(i)
        covered.update(matches[i])
        seen.update(index[i][2])
        if index[i][1]:
            questions.add(index[i][1])
    return selected


def rank(query, rows, limit=8):
    """只返回传入快照中的原对象，不合并不同原件，不生成判断。"""
    if type(limit) is not int or limit < 0:
        raise ValueError("条数须为非负整数")
    if not limit or not rows or not query.strip():
        return []
    exact = [r for r in rows if str(r.get("id", "")).casefold() == query.strip().casefold()]
    if exact:
        return exact[:limit]
    index = [_index(r) for r in rows]
    cards = {i: dict(title=title, rule=body, topic="", tags="", scope="", limits="",
                     version=rows[i].get("version")) for i, (body, title, *_) in enumerate(index)}
    routes = [_route(part, index, cards, limit) for part in split_question(query)]
    order = dict.fromkeys(i for group in zip_longest(*routes) for i in group if i is not None)
    return [rows[i] for i in list(order)[:limit]]
