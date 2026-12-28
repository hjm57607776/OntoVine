"""Read-only, project-local evidence for chat. Never use model-supplied source locators."""
from contextlib import closing
import re
import sqlite3
from unicodedata import normalize

from team_memory.calculation_graph import _CITABLE
from team_memory.calculation_match import _BATCH, _ID, _LABEL, _scope, Matcher
from team_memory.calculations import CalculationDesk, _View, _load
from team_memory.evidence import Originals
from team_memory.examples import EXAMPLES
from team_memory.library import FIELDS
from team_memory.memory_cycle import Cycle
from team_memory.memory_maintenance import stale_records
from team_memory.model_service import authorize
from team_memory.session_records import _clean

_LIMIT = 8
_FOLLOW = re.compile(r"^(?:那么?|还有|它|这(?:个|一?批|条)|同(?:一)?批|上述|再说说|接着|继续)|.{1,16}呢[？?。]?$")
_PRONOUN = re.compile(r"^(?:那么?)?(?:它|这个|该批|这批|同一批)(?:呢|怎么样)?[？?。]?$")
_GENERAL = re.compile(r"^(?:你好[啊呀吗]?|您好|在吗|嗨|hello|hi|早上好|谢谢(?:你)?|感谢|你能做什么|你是谁)[~!！。？?,，\s]*$", re.I)
_DISCUSS = re.compile(r"^(?:先|只|我们)?(?:聊聊|讨论(?:一下)?|随便聊|头脑风暴|交流一下|聊一下|想讨论|想聊聊)")
_CARDS = {
    "K001": ("P1", 8, 10, r"参考速度|平均速度|均速|入口(?:峰值|速度)|抛物线|雷诺数|(?<![a-z])re(?![a-z])"),
    "K002": ("P1", 9, 11, r"斯特[罗劳]哈|升力|脱涡|周期|频率|(?<![a-z])st(?![a-z])"),
    "K003": ("P2", 2, 6, r"收敛|网格|时间步|空间离散|数值验证"),
}
_CALC_HINT = "请给出批次和物理量，并在「复算与纠错」核准对应结果。若同一批次存在多份记录，请附记录编号。"
_NO_EVIDENCE = "还没有找到能回答这个问题的已核依据。请补充对象和适用条件，或选择本轮要查阅的文档。"


def _teaching(dialogue, code):
    # Match every field and the source file. A local edit must not enter this allowlist.
    if (dialogue.authorization_check is not None or dialogue.actor != "local"
            or getattr(getattr(dialogue.team.orig, "correction_ledger", None), "project", False)
            or code not in _CARDS):
        return None
    source, first, last, _ = _CARDS[code]
    try:
        card = dialogue.lib.read(code)
        doc = dialogue.team.orig.read(source, 1)
        bundled = Originals().record(source)
    except ValueError:
        return None
    entry = next(fields for key, _, fields in EXAMPLES if key == code)
    if (doc["source"] != bundled or card["version"] != 1 or card["state"] != "文献整理"
            or tuple(card[k] for k in FIELDS) != entry or last > len(doc["lines"])):
        return None
    return dict(kind="teaching", id=code, version=1, source=source, title=card["title"],
                quote="\n".join(doc["lines"][first-1:last]), location=card["source"],
                statement=card["rule"], limits=[card["limits"]], scope=card["scope"],
                refs=[dict(code=source, version=1, first=first, last=last)])


def _memory(dialogue):
    hub = dialogue.hub
    if hub is None:
        return {}, set()
    authorize(hub.authorization_check)
    if hub.role != "member" or hub.runtime is not dialogue.runtime:
        raise PermissionError("记忆权限或项目已变化。")
    docs = hub._sources("team")
    if not docs:
        return {}, set()
    all_rows = hub._store("team").visible(docs)
    rows = Cycle(hub.path, "team").filtered(all_rows)
    paused = {r["id"] for r in all_rows} - {r["id"] for r in rows}
    blocked = {r["id"] for r in stale_records(rows, hub.maintenance.journal)}
    return {r["id"]: r for r in rows if r["id"] not in blocked}, paused


def _memory_item(row):
    parts = [row, *row["limits"], *row["explanations"]]
    refs = [dict(code=r["材料编号"], version=r["版本"], location=r["位置"], quote=r["摘句"])
            for part in parts for r in part["refs"]]
    return dict(kind="memory", id=row["id"], version=row["version"], title=row["question"],
                statement=row["claim"], limits=[p["claim"] for p in row["limits"]],
                explanations=[p["claim"] for p in row["explanations"]],
                refs=refs, quote="\n".join(r["quote"] for r in refs),
                location=" · ".join(dict.fromkeys(r["location"] for r in refs)))


def _attachment(item):
    return dict(kind="attachment", id=item["id"], title=item["name"], name=item["name"],
                quote=item["text"], statement=item["text"], location=item["location"],
                ref=item["ref"], sha256=item["sha256"])


def _ledger(dialogue, *, mentions=None):
    ledger = getattr(dialogue.team.orig, "correction_ledger", None)
    if not isinstance(ledger, CalculationDesk) or not ledger.path.is_file():
        return {}
    if ledger.sessions != dialogue.records.path or ledger.originals is not dialogue.team.orig:
        raise PermissionError("复算记录不属于当前项目。")
    # Use the same read projection as the desk, without loading or exposing other chats.
    with closing(sqlite3.connect(ledger.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='corrections'").fetchone():
            return {}
        view = _View(db, ledger.originals)
        if mentions is not None:
            blocked = view.stale | view.paused
            if blocked:
                # The public view intentionally hides values. Match locally against
                # the archived values, then return only the IDs of blocked nodes.
                question, text = mentions
                links = Matcher(_load(db)).links(question, text, (set(), set()))
                return {link["node"] for link in links if link["node"] in blocked}
            return set()
        return view.records


def held(dialogue, question, items):
    """Do not send a paused calculation through a quotation in a different source."""
    text = "\n".join(part for item in items if item["kind"] in ("attachment", "memory")
                     for part in (item["statement"], item["quote"], *item.get("limits", ())))
    return (bool(re.search(r"\d", text)) and any(_scope(question + "\n" + text))
            and bool(_ledger(dialogue, mentions=(question, text))))


def _approved(record):
    return (record and record["kind"] in ("run", "comparison")
            and record["approved_by"] and record["approved_at"])


def _calculation(record, key):
    node = next(n for n in record["nodes"] if n["key"] == key)
    value = node["value"]
    formatted = format(value, ".12g") if isinstance(value, float) else str(value)
    unit = node["unit"]
    batch = record["batch"]
    label = node["label"]
    text = f"{batch} · {label} = {formatted}" + (f" {unit}" if unit else "")
    return dict(kind="calculation", id=record["id"], record=record["id"], key=key,
                title=f"{batch} · {label}", batch=batch, label=label, node=node["id"],
                unit=unit, value=value, formatted=formatted, formula=node["formula"],
                refs=node["refs"], statement=text, quote=text, location=record["id"] + " · " + label)


def _targets(question):
    text = normalize("NFKC", question)
    ids, batches = _scope(text)
    # Also allow “A 的 St” and “A、B 两批”. Never infer a batch from a value.
    plain = _ID.sub("", text)
    labels = list(dict.fromkeys(m.lastgroup for m in _LABEL.finditer(_BATCH.sub(" ", plain))))
    if "st" in labels and re.search(r"相差|差(?:多少|额|别)|差值|减去?|−", plain):
        labels = ["delta_st" if key == "st" else key for key in labels]
    for match in re.finditer(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{0,63})(?![A-Za-z0-9])"
                             r"(?=\s*(?:的|、|与|和|及|[，,]|两批|批次|批|[Ss][Tt]|[Rr][Ee]))", plain):
        if not _LABEL.fullmatch(match[1]):
            batches.add(match[1])
    return ids, batches, labels


def _quantities(dialogue, question, prior):
    ids, batches, keys = _targets(question)
    if prior:
        old_ids, old_batches, old_keys = _targets(prior)
        if not ids and not batches and len(old_ids) <= 1 and len(old_batches) <= 1:
            ids, batches = old_ids, old_batches
        if not keys and (_PRONOUN.fullmatch(question)
                         or re.fullmatch(r"(?:那么?)?\s*[A-Z][A-Z0-9]*\s*(?:批|批次|工况)呢[?？。]?", question)):
            keys = old_keys
    if not (ids or batches) or (not keys and not re.search("复算|结果|计算值", question)):
        return None
    if not keys:
        keys = ["re", "st", "frequency", "speed"]
    records = _ledger(dialogue)
    result = []
    for key in keys:
        scopes = {b for b in batches if (" − " in b) == (key == "delta_st")}
        if key == "delta_st" and not scopes and len(batches) == 2:
            scopes = {r["batch"] for r in records.values() if _approved(r) and key in r["values"]
                      and set(r["batch"].split(" − ")) == batches}
            if len(scopes) != 1:
                return []
        if not scopes and not ids:
            return []
        eligible = [r for r in records.values() if _approved(r) and key in r["values"]
                    and (not ids or r["id"] in ids) and (not scopes or r["batch"] in scopes)]
        if ((ids and {r["id"] for r in eligible} != ids)
                or (scopes and {r["batch"] for r in eligible} != scopes)
                or (not ids and len(eligible) != len(scopes))):
            return []
        result.extend(_calculation(r, key) for r in eligible)
    return result if len(result) <= _LIMIT else []


def collect(dialogue, question, attachments, turns):
    """Return candidate evidence and a local response when evidence is absent."""
    prior = turns[-1]["user"] if turns and _FOLLOW.search(question) else ""
    if _GENERAL.fullmatch(question):
        return [], "discussion", "你好！我可以查团队已核记忆、核准的复算结果和你本轮选择的文档。告诉我想核对的问题吧。"
    if attachments:
        from team_memory.chat_files import ChatFiles
        files = ChatFiles(dialogue)
        excerpts = files.search(attachments, question, limit=_LIMIT)
        if not excerpts and prior:
            excerpts = files.search(attachments, (prior + "\n" + question)[-1400:], limit=_LIMIT)
        if not excerpts:
            return [], "insufficient", "所选文档没有匹配的摘录。请提供文档中的术语、章节或原句。"
        return [_attachment(r) for r in excerpts], "answered", "仅依据本轮选择的文档摘录，尚未经过团队审核。"
    if ((prior and turns[-1].get("attachment"))
            or re.search(r"上次的?(附件|文档)|附件|这份(?:文件|文档)|刚才的?(文件|文档)", question)):
        return [], "insufficient", "请重新选择本轮要查的文档。聊天不会自动沿用上轮选取的附件。"
    calc = _quantities(dialogue, question, prior)
    if calc is not None:
        if not calc:
            return [], "insufficient", "没有唯一、完整且当前可用的已核准结果。" + _CALC_HINT
        return calc, "answered", "按已核准的复算记录查值，未重新运行仿真。"
    rows, _ = _memory(dialogue)
    queries = [question]
    if prior:
        queries.append(prior if _PRONOUN.fullmatch(question) else (prior + " " + question)[-1400:])
    for query in (queries if rows else ()):
        result = dialogue.hub.route("ask", dict(space="team", question=query, limit=_LIMIT))
        ids = result["used_ids"]
        if not ids or len(ids) > _LIMIT or not set(ids) <= rows.keys():
            continue
        if not result["permissions"]["read"]["allowed"]:
            continue
        items = [_memory_item(rows[key]) for key in ids]
        if result["status"] == "answered":
            return items, "answered", "来自当前可用的团队已核记忆。"
        if result["status"] == "clarify":
            return items, "clarify", "还需确认适用条件或补充材料。以下已核记录仅供对照。"
    if (_targets(question)[2] and re.search("多少|数值|实测|复算", question)
            and not re.search("如何|怎样|计算方法|公式", question)):
        return [], "insufficient", _CALC_HINT
    if dialogue.authorization_check is None:
        for query in queries:
            explicit = set(re.findall(r"(?<![A-Z0-9])K\d{3,}(?![A-Z0-9])", query.upper()))
            if not explicit and re.search("团队|项目|本批|算例|实测|复算|具体数值", query):
                continue
            choices = [code for code, (*_, pattern) in _CARDS.items()
                       if (code in explicit if explicit else re.search(pattern, query, re.I))]
            if not choices and "圆柱绕流" in query:
                choices = ["K001", "K002"]
            cards = [card for code in choices if (card := _teaching(dialogue, code))]
            if cards:
                return cards, "answered", "仅供教学参考。以下是内置文献卡，未核验你的实际工况。"
    if _DISCUSS.search(question):
        return [], "discussion", "可以先把讨论拆成三个问题。要解决什么？哪些是已知条件？什么结果会改变目前的判断？你可以先说一个具体场景。"
    return [], "insufficient", _NO_EVIDENCE


def check(dialogue, citations, snapshot):
    """Rebuild the citation from current permissions and compare all archived fields."""
    dialogue.team.member()
    authorize(dialogue.authorization_check)
    if not isinstance(citations, list) or len(citations) > _LIMIT:
        return "stale"
    try:
        for i, saved in enumerate(citations, 1):
            kind, ident = saved["kind"], saved["id"]
            if kind == "memory":
                if "memory" not in snapshot:
                    snapshot["memory"] = _memory(dialogue)
                rows, paused = snapshot["memory"]
                if ident in paused:
                    return "paused"
                current = _memory_item(rows[ident])
            elif kind == "teaching":
                if ("teaching", ident) not in snapshot:
                    snapshot["teaching", ident] = _teaching(dialogue, ident)
                current = snapshot["teaching", ident]
            elif kind == "attachment":
                from team_memory.chat_files import ChatFiles
                cache_key = "attachment", ident, saved["ref"]
                if cache_key not in snapshot:
                    snapshot[cache_key] = _attachment(ChatFiles(dialogue).read(ident, saved["ref"]))
                current = snapshot[cache_key]
            elif kind == "calculation":
                if "calculation" not in snapshot:
                    snapshot["calculation"] = _ledger(dialogue)
                record, key = snapshot["calculation"][ident], saved["key"]
                if not _approved(record) or key not in _CITABLE:
                    return "stale"
                if key not in record["values"]:
                    node = next(n for n in record["nodes"] if n["key"] == key)
                    return "paused" if node["status"] == "paused" else "stale"
                current = _calculation(record, key)
            else:
                return "stale"
            if (not current or type(saved["number"]) is not int
                    or dict(current, number=i) != saved or saved != _clean(saved)):
                return "stale"
    except (KeyError, TypeError, StopIteration, ValueError, OSError, sqlite3.Error):
        return "stale"
    authorize(dialogue.authorization_check)
    return "ok"
