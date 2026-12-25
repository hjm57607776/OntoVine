"""历史原子中的有向关系线索。只读，不发布，不跨原子补主语或推断反向边。"""
from __future__ import annotations

from collections import defaultdict
import re
import unicodedata

from team_memory.ontology import Vocabulary, initial


# 两个端点独立认类。词头只作类型线索，注册表的具体名称和别名优先。
_HEADS = {
    "Question": "研究问题|question",
    "Method": "算法|核对方法|method|algorithm|procedure",
    "Activity": "试验|实验|复核|运行|仿真|experiment|trial|run|simulation|activity",
    "Material": "报告|文件|文献|手册|数据集|来源材料|report|document|dataset|material",
    "Claim": "论断|结论|claim|conclusion",
    "Condition": "前提|适用条件|condition|precondition",
    "Argument": "argument",
    "Decision": "决定|decision",
    "Experience": "案例|经验记忆|case|experience",
    "Collection": "集合|collection",
}
_TOOLS = "工具|软件|软件包|程序|函数库|平台|框架|tool|software|package|program|library|framework"

# 中性动作，第二列只列明确反向的句法。关系名中的类别词仍须留在原文端点中。
_ACTIONS = {
    "answers": ("回答|answer|answers|answered", "answered by"),
    "uses": ("使用|use|uses|used", "used by"),
    "applies": ("采用|应用|apply|applies|applied|adopt|adopts|adopted", "applied by|adopted by"),
    "supports": ("支持|support|supports|supported", "supported by"),
    "basedOn": ("依据|基于|based on|rests on", ""),
    "requires": ("需要|要求|require|requires|required", "required by"),
    "learnedFrom": ("源自|源于|derived from|drawn from", ""),
    "suggests": ("提炼出|提炼|suggests|suggested", "suggested by"),
    "addresses": ("针对|addresses|addressed", "addressed by"),
    "reviews": ("评议|reviews|reviewed", "reviewed by"),
    "includes": ("收录|includes|included", "included in"),
    "documents": ("记录|documents|documented", "documented by"),
    "dependsOn": ("取决于|依赖于|依赖|depends on|depend on|depended on", ""),
    "causes": ("引发|引起|导致|造成|cause|causes|caused|leads to|led to|results in",
               "caused by|results from|resulted from"),
    "affects": ("影响|affect|affects|affected", "affected by"),
    "increases": ("提高|增大|增加|increase|increases|increased", "increased by"),
    "reduces": ("降低|减小|减少|reduce|reduces|reduced", "reduced by"),
    "measures": ("测量|测得|measures|measured", "measured by"),
    "partOf": ("is part of|are part of", ""),
    "implements": ("实现|implement|implements|implemented", "implemented in|implemented by"),
}

# 只供回查的文本关系，绝不追加到已有类库。@term 表示有名词短语形态的原词，
# 不是推测该词属于某个专业类别。实名类别与右边的约束冲突时不能退回 @term。
_FACTOR = "@term Method Activity Condition"
_LOCAL = {
    "dependsOn": ("@term Claim Activity Method", _FACTOR + " Material"),
    "causes": (_FACTOR, "@term Condition Activity"),
    "affects": (_FACTOR, "@term Condition Activity"),
    "increases": (_FACTOR, "@term"),
    "reduces": (_FACTOR, "@term"),
    "measures": ("Activity Method", "@term"),
    "partOf": ("@term", "@term"),
    "implements": ("@term @tool", "@term Method"),
}

_CUT = re.compile(r"[。！？!?；;\n]+|\.(?=\s|\Z)")
_CLAUSE = re.compile(r"[^，,]+")
_SPACE = re.compile(r"\s+")
_CODE = (r"(?:\s*(?:[甲乙丙丁戊己庚辛壬癸一二三四五六七八九十]|"
         r"(?-i:[A-Z0-9][A-Za-z0-9]*|[a-z]\d+)(?:[._-][A-Za-z0-9]+)*))?")
_PASSIVE = re.compile(r"(.+?)(?:被|由)(.+)")
_PART = re.compile(r"是(?=.{1,96}的(?:组成)?一?部分$)")
_AMOUNT = re.compile(r"^(?:约|近|大约|[±~≈+\-])?\s*(?:\d|[零一二两三四五六七八九十百千万]+(?:倍|级|度|成|个|米|秒|分|次))")
_BE = re.compile(r"\b(?:is|are|was|were|be|been|being)(?:\s+not|n['’]t)?\s*$", re.I)
_PERSONAL = re.compile(r"(?:我|你|用户|个人)(?:更|最|比较|不)?(?:喜欢|偏好|偏爱|倾向于)|"
                       r"\b(?:(?:i|you|users?) (?:prefer|like|love)|(?:my|your) favou?rite)\b", re.I)
_AUX = re.compile(
    r"(?:\b(?:do|did|does|will|may|can|could|should|would|might|must|have|has|had|"
    r"is|are|was|were|be|been|being|never|not|no longer|cannot|[a-z]+n['’]t)|"
    r"并未|并不|未曾|并没有|没有|从未|尚未|不再|并非|可能|计划|将要|已经|正在|没|未|不|将|已|也|会|仅|只)\s*$", re.I)
_DIRECT_NEG = re.compile(r"(?:并未|并不|未曾|没有|尚未|不再|并非|没|未|不|\b(?:not|never|no longer)|n['’]t)\s*$", re.I)
_NEG = re.compile(r"没有?|未(?!来)|不(?!同|变|确定度)|并非|否认|无法|无需|无须|禁止|绝非|无证据|"
                  r"\b(?:no|never|not|without|cannot|neither|nor|denies|denied|false|failed to)\b|n['’]t\b", re.I)
_GUARDS = {
    "unobserved": r"(?:没有|未|无法|不能)(?:能|曾)?(?:观察|观测|发现|证实|验证|证明|确认|检测)|"
                  r"无(?:法确认|证据)|\b(?:no evidence|not (?:observed|confirmed|established)|"
                  r"(?:not|never) (?:observe|find|confirm|detect|verify))\b",
    "question": r"[？?]|是否|吗|能否|为何|为什么|如何|可否|\b(?:whether|why|how|which|what)\b|"
                r"^\s*(?:do|does|did|is|are|was|were)\b",
    "conditional": r"如果|假如|若|只要|只有|除非|仅|只在|^当|当.{1,96}时|在.{1,96}(?:下|时|中)|前提下|条件下|"
                   r"\b(?:if|unless|when|whenever|only|under|provided|assuming|given that|in case)\b",
    "modal": r"可能|或许|也许|推测|似乎|应该|应当|建议|假设|据说|尚待|有望|疑似|可以|能够|必须|"
             r"\b(?:can|may|might|could|should|would|must|possibly|perhaps|apparently|allegedly|hypothesi[sz]\w*)\b",
    "future": r"计划|打算|(?<!模)拟|预计|明年|明天|将|"
              r"\b(?:will|shall|plans? to|planned|planning|intends?|scheduled|going to|tomorrow)\b|['’]ll\b",
    "ended": r"已停止|不再|取消|终止|已废弃|曾经|原先|\b(?:no longer|used to|ceased|stopped|formerly)\b",
    "ongoing": r"正在|进行中|\bbeing\b",
    "complex": r"[，,]|而非|而是|或者|以及|并且|但是|并将|反之|分别|据称|指出|声称|据报道|列出|时出现|"
               r"\b(?:and|or|but|except|rather than|instead of|reported that|claims? that)\b",
    "request": r"请|务必|试着|能不能|需要确认|\b(?:please|try to|check whether)\b",
}
_GUARDS = {key: re.compile(expr, re.I) for key, expr in _GUARDS.items()}
_BAD_TERM = re.compile(
    r"^(?:它|他|她|此|这|那|其|该|本次|我|我们|你|用户)|"
    r"\b(?:i|me|my|we|our|you|your|he|she|they|their|it|this|that|those|these|which|who|to)\b|"
    r"^[\d.\s%]+$|(?:\d\s*[%％])|[、:：=<>≠≤≥/]|(?:的|和|或|与|也|并|把|被|由|已|正在|会)$|"
    r"^[的是把被由]|[和与或]|是|表示|认为|发现|指出|表明|显示|说明|确认|证明|需要时|以便|为了|"
    r"\b(?:is|are|was|were|has|have|shows?|showed|found|says?|said|believes?|for|by|using|in|from|with|"
    r"during|after|before|at|until|since|due to)\b", re.I)


def _key(text):
    # 科研符号的大小写、空格和连字符可能有意义，不套用本体近名归并。
    return _SPACE.sub(" ", unicodedata.normalize("NFC", text.strip()))


def _pattern(names):
    parts = []
    for name in sorted(names, key=lambda x: (-len(x), x)):
        left = r"(?<![A-Za-z0-9_])" if name[0].isascii() else ""
        right = r"(?![A-Za-z0-9_])" if name[-1].isascii() else ""
        parts.append(left + re.escape(name).replace(r"\ ", r"\s+") + right)
    return "(?:" + "|".join(parts) + ")" if parts else r"(?!)"


def _strip_aux(left):
    while match := _AUX.search(left):
        left = left[:match.start()].strip()
    return left


def _sentences(text):
    start = 0
    for stop in _CUT.finditer(text):
        yield start, text[start:stop.end()], text[start:stop.start()]
        start = stop.end()
    if start < len(text):
        yield start, text[start:], text[start:]


class RelationExtractor:
    """可复用一次已授权的本体快照，批处理中不要原地修改该快照。"""

    def __init__(self, schema):
        self.schema = schema
        self.classes = defaultdict(set)
        self.instances = defaultdict(list)
        self.actions = defaultdict(set)
        for key, item in schema["concepts"].items():
            for name in (item["label"], *item.get("aliases", ()), *_HEADS.get(key, "").split("|")):
                if name.strip():
                    self.classes[_key(name).casefold()].add(key)
        for name in _TOOLS.split("|"):
            if name not in self.classes:
                self.classes[name].add("@tool")
        for node in schema.get("nodes", ()):
            self.instances[_key(node["label"])].append(node)
        default = initial()["relations"]
        for key, item in schema["relations"].items():
            names = (item["label"], *item.get("aliases", []))
            for name in names:
                if name.strip() and name != default.get(key, {}).get("label"):
                    self.actions[_key(name).casefold()].add((key, False))
        for key, pair in _ACTIONS.items():
            for reverse, group in enumerate(pair):
                for name in group.split("|"):
                    if name and not (key in _LOCAL and name in self.actions):
                        self.actions[name].add((key, bool(reverse)))
        self.head = re.compile("(" + _pattern(self.classes) + ")" + _CODE + "$", re.I)
        self.tail = re.compile("(" + _pattern(self.classes) + ")$", re.I)
        self.verb = re.compile(_pattern(self.actions), re.I)

    def _type(self, text, issues):
        nodes = self.instances.get(_key(text))
        head = self.tail.search(text) or self.head.search(text)
        if nodes:
            matches = [node["kind"] for node in nodes]
        elif head:
            matches = self.classes[_key(head[1]).casefold()]
        else:
            return "@term", {"@term"}
        if len(matches) != 1:
            issues.append("ambiguous_type")
            return "", set()
        kind = next(iter(matches))
        if kind == "@tool":
            return kind, {kind}
        try:
            lineage = Vocabulary.lineage(self.schema, kind)
        except (KeyError, ValueError):
            issues.append("invalid_lineage")
            return kind, set()
        if nodes and head and not self.classes[_key(head[1]).casefold()].intersection(lineage):
            issues.append("conflicting_type")
        return kind, lineage

    def _batch(self, subject, obj, ancestors, targets, issues):
        """只读快照的显式批次。没有原件和参数时不替代完整 SHACL。"""
        if "Activity" not in ancestors or "Material" not in targets:
            return
        concepts = self.schema["concepts"]
        compare = any(concepts[k].get("policy") == "compare" for k in ancestors)
        attr = []
        for text in (subject, obj):
            nodes = self.instances.get(_key(text), ())
            attr.append(nodes[0].get("caseBatch") if len(nodes) == 1 else None)
        if attr[1] and attr[0] != attr[1] and not compare:
            issues.append("batch_mismatch")
        if not attr[1] and any(concepts[k].get("policy") == "batch" for k in targets):
            issues.append("batch_missing")

    def _check(self, action, subject, obj, issues):
        left, ancestors = self._type(subject, issues)
        right, targets = self._type(obj, issues)
        relation = self.schema["relations"].get(action)
        if relation is not None:
            if not relation.get("active"):
                issues.append("inactive_relation")
            source, target = {relation["left"]}, {relation["right"]}
            self._batch(subject, obj, ancestors, targets, issues)
        elif action in _LOCAL:
            source, target = (set(x.split()) for x in _LOCAL[action])
        else:
            issues.append("unknown_relation")
            source, target = set(), set()
        if not (ancestors & source):
            issues.append("subject_type")
        if not (targets & target):
            issues.append("object_type")
        return left, right, "vocabulary" if relation is not None else "local"

    def _clause(self, clause, quote):
        clause = clause.strip()
        hits = list(self.verb.finditer(clause))
        part = _PART.search(clause)
        if part:
            hits.append(part)
        for match in hits:
            left, right = clause[:match.start()].strip(), clause[match.end():].strip()
            if not left:
                continue
            if not match[0].isascii():
                right = right.removeprefix("了").strip()
            passive = _PASSIVE.fullmatch(left) if not right else None
            if not right and not passive:
                continue
            issues = [name for name, guard in _GUARDS.items() if guard.search(quote)]
            if len(hits) > 1:
                issues.append("multiple_actions")
            if re.search(r"(?<![性动势热内电光])能$|可$|应$|须$|会$", left):
                issues.append("modal")
            if match is part:
                right = re.sub(r"的(?:组成)?一?部分$", "", right).strip()
                forms = {("partOf", False)}
            else:
                forms = self.actions[_key(match[0]).casefold()]
            if len(forms) != 1:
                issues.append("ambiguous_action")
            action, reverse = min(forms)
            if passive:
                left, right = passive[1].strip(), passive[2].strip()
                reverse = True
            elif "被" in left or "由" in left:
                issues.append("voice")
            elif reverse and match[0].casefold().endswith((" by", " in")) and not _BE.search(left):
                issues.append("voice")
            neg = list(_NEG.finditer(quote))
            polarity = "positive"
            if neg or "unobserved" in issues:
                direct = _DIRECT_NEG.search(left)
                polarity = ("negative" if len(neg) == 1 and direct and not issues else "unknown")
                issues.append("negation" if polarity == "negative" else "unclear_polarity")
            left = _strip_aux(left)
            if not left or not right:
                continue
            subject, obj = (right, left) if reverse else (left, right)
            if _key(subject) == _key(obj):
                issues.append("self_edge")
            if action in ("increases", "reduces") and _AMOUNT.search(right):
                issues.append("change_amount")
            for phrase in (subject, obj):
                if (len(phrase) > 96 or len(phrase.split()) > 12 or _BAD_TERM.search(phrase)
                        or not any(ch.isalpha() for ch in phrase)):
                    issues.append("endpoint")
            a, b, namespace = self._check(action, subject, obj, issues)
            yield dict(subject=subject, predicate=action, object=obj, surface=match[0],
                       subject_type=a, object_type=b, ontology=namespace, reversed=reverse,
                       polarity=polarity, reasons=list(dict.fromkeys(issues)),
                       status="hold" if issues else "candidate")
            # 同一分句有多个动作时保留待核原因，不拼接或枚举两端。
            break

    def extract(self, row):
        seen = {}
        for start, quote, sentence in _sentences(row["text"]):
            if _PERSONAL.search(quote):
                continue
            for clause in _CLAUSE.finditer(sentence):
                for edge in self._clause(clause[0], quote):
                    key = (_key(edge["subject"]), edge["predicate"], _key(edge["object"]),
                           _key(quote), edge["polarity"])
                    span = [start, start + len(quote)]
                    if key in seen:
                        seen[key]["occurrences"].append(span)
                        continue
                    edge.update(quote=quote, quote_start=start, quote_end=start + len(quote),
                                occurrences=[span], source_id=row["id"], bank=row["bank"],
                                loc=row["loc"], reference_time=row["date"],
                                schema_version=self.schema.get("v"),
                                source={k: row[k] for k in ("seq", "turn", "role", "start", "end")})
                    seen[key] = edge
        return list(seen.values())


_BASE = RelationExtractor(dict(initial(), v=1))


def extract(row: dict, *, schema=None) -> list[dict]:
    """quote_start/end 是原子 text 内的字符下标，含起不含止。"""
    return (_BASE if schema is None else RelationExtractor(schema)).extract(row)


def review(row: dict, edge: dict, *, schema=None) -> dict:
    """从原文重新派生方向、限定及签名。过期或无法定位的边只返回待核原因。"""
    fields = ("source", "source_id", "bank", "loc", "reference_time", "schema_version", "quote",
              "quote_start", "quote_end", "subject", "predicate", "object", "surface",
              "subject_type", "object_type", "polarity", "reversed", "ontology")
    for current in extract(row, schema=schema):
        if all(k in edge and edge[k] == current[k] for k in fields):
            return current
    return dict(status="hold", reasons=["stale_or_unsupported"])
