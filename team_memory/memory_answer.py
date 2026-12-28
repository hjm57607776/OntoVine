"""只读本轮已获准的正式判断。授权、版本校验和原文核对由调用方负责。

模型只见问题与为本轮重新编号的陈述。答案、引用和需要共同展示的
限制由本地生成。可传入检索结果字典以保留截断及未覆盖的分问。
"""
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import re
import unicodedata

from formation.recall_filter import terms
from team_memory.memory_application import _UNIT, _unit
from team_memory.memory_recall import _CHOICE, focus_supported, split_question


_REF = ("材料编号", "版本", "位置", "摘句")
_MISSING = "当前没有足够的依据回答这个问题。请补充相关材料或说明要查的对象。"
_ASK = "请说明要核对的对象和适用条件。"


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _supported(item):
    if (not isinstance(item, dict) or not _text(item.get("claim"))
            or item.get("status", "accepted") != "accepted" or item.get("可读", True) is not True):
        return False
    refs = item.get("refs")
    return isinstance(refs, list) and bool(refs) and all(
        isinstance(ref, dict) and all(_text(ref.get(k)) for k in ("材料编号", "位置", "摘句"))
        and (_text(ref.get("版本")) or type(ref.get("版本")) is int and ref["版本"] > 0)
        for ref in refs)


def _complete(row):
    # 缺少限制字段时，不能假设上游已经确认没有限制。
    return (_supported(row) and _text(row.get("id")) and _text(row.get("question"))
            and type(row.get("version")) is int and row["version"] > 0
            and all(isinstance(row.get(k), list) and all(map(_supported, row[k]))
                    for k in ("limits", "explanations")))


def _topic(row):
    name = unicodedata.normalize("NFKC", row["question"]).casefold()
    return re.sub(r"\s+", "", name).rstrip("。.?!")


def _facts(rows):
    return " ".join(x["claim"] for row in rows
                    for x in (row, *row["limits"], *row["explanations"]))


_GENERIC = terms("如何 怎样 怎么 是否 为什么 多少 哪个 可以 能否 支持 使用 什么 请问")
_DETAIL = re.compile(r"(?:具体|精确|确切|准确)的?([\u4e00-\u9fff]{2,8}?)(?:是|为|有|几|多少|[，？。?]|$)")
_OBJECT = re.compile(r"(?:支持|兼容|导入|导出|生成|转换为|保存为|输出|下载为)\s*([a-zA-Z][a-zA-Z0-9]+)")
_QUANTITY = (
    (r"多快|多久|耗时|多长时间|几分钟", r"速率|速度|均速|流速|时速|耗时|秒|分钟|小时|天|/s"),
    (r"多少钱|单价|售价|报价|价格|价(?:是|为)?多少|几元", r"价|元|￥|¥"),
    (r"哪(?:个|一)?时段|几点钟", r"时段|[0-9一二三四五六七八九十]+[点时:]|上午|下午|凌晨|傍晚|中午"),
)
_SYMBOL = re.compile(r"(?<![a-zA-Z0-9])(?:[a-zA-Z][a-zA-Z0-9]*)(?:-[a-zA-Z0-9]+)*")
_PAIR = re.compile(r"([^，,]{2,24}?)(?:和|与|跟)([^，,]{2,24}?)(?:有何|有什么|的)?(?:差异|不同|区别)")
_VALUE_REQUEST = re.compile(r"多少|(?<![这那哪前后每])几(?:台|度|元|次|秒|米|件|个|人|行|列|页|组|套|种|项|条)|(?:数值|测量值|实测值|读数)(?:是|为|呢|吗|$)")
_NAMED_VALUE = re.compile(r"(?:其|它的|该项的)?([一-鿿]{2,20}?)(?:是|为|有)?多少")
_OBSERVED = re.compile(r"实测|测得|测出|实际|本次|此次|这次|更正后|修正后|校正后")
_NUMBER = re.compile(r"(?<![a-zA-Z0-9.])[-+]?\d+(?:\.\d+)?(?![\d.]|\s*版)|[零一二三四五六七八九十百千万两]+(?=[元次度秒米台件人])")
_DESCRIBE = re.compile(r"(?:什么|哪个|哪一|如何|怎么)(?:公式)?定义|(?:什么|哪个)公式|公式是什么|"
                       r"(?:什么|哪些|何种)(?:适用)?(?:条件|工况)|适用范围")


_NUMBER_UNIT = re.compile(
    r"(?<![a-zA-Z0-9_.-])(?:[+-]?(?:\d+(?:\.\d+)?|\.\d+)|(?P<ask>多少))\s*"
    rf"(?P<unit>(?ai:{_UNIT}))(?![a-zA-Z0-9_/^-]|每)")


def _symbols(text, *, question=False):
    # 用明确写出的记号区分对象。版本由 focus_supported 核对，不能把题名当成证据。
    # 只把紧跟数值的单位单独核对。匹配时捕获大小写变体，比较时严格保留 mPa / MPa。
    units = set()
    def mark(match):
        name = _unit(match["unit"])
        if not re.search("[a-zA-Z]", name) or (match["ask"] and not question):
            return match[0]
        units.add(("unit", name))
        return " "

    text = _NUMBER_UNIT.sub(mark, unicodedata.normalize("NFKC", text.replace("²", "^2")))
    return units | {s.casefold() for s in _SYMBOL.findall(text) if not re.fullmatch(r"[vV]\d+", s)}


_READING_METHOD = re.compile(r"(?:怎么|如何|怎样)(?:依次|逐一|逐个|按顺序)?(记录|采集|读取|保存)([^，。？！?]{0,14}?)(读数|测量值|实测值|数值)$")
_SEQUENCE = re.compile(r"(?:先.{1,120}?(?:再|然后|最后)|依次.{1,70}[、，]|[一-鿿]{1,10}、[^。；]{1,45}依次|第一步.{1,80}第二步)")


def _direct_for(part, row):
    return (row.get("direct", True) and row.get("match") != "同题对照"
            and part in row.get("direct_parts", row.get("matched_parts", [part])))


def _procedure_texts(part, rows):
    for row in rows:
        if not _direct_for(part, row):
            continue
        for item in (row, *row["limits"], *row["explanations"]):
            text = item["claim"]
            if not re.search(r"(?:未|没有|尚无)(?:说明|提供|给出|记录)|待定|未知", text):
                yield text


def _value_supported(part, rows, *, metric=""):
    """报数要能指向同一句中的量和值。题名、页码、别的测项和参考值不能凑数。"""
    ask = _VALUE_REQUEST.search(part)
    if not ask:
        return True
    # 问记录方法时只用命中正文中的操作作答。另问数值仍要逐项查到实数。
    if (m := _READING_METHOD.search(part)) and ask.start() == m.start(3):
        action, qualifier, target = m.groups()
        qualifier = re.sub(r"(?:各个?|每个?|所有)(?:测量|校准|采样)?点(?:的)?|的$", "", qualifier)
        ordered = re.search(r"依次|顺序|逐一|逐个", part)
        return any(action in text and target in text and (not qualifier or qualifier in text)
                   and (not ordered or _SEQUENCE.search(text))
                   for text in _procedure_texts(part, rows))
    prefix = re.sub(r"(?:分别|各自|具体|到底|的|是|为|有|等于|达到|达|约|给出|取)+$", "", part[:ask.start()].strip())
    target = re.split(r"[，,的]|实测|测得|实际|本次|这次", prefix)[-1].strip()
    focus = terms(target[-2:]) if re.search(r"[一-龥]{2}$", target) else set()
    # In a count question the unit's noun can follow the interrogative.
    # Require that noun in the same numeric phrase, not an adjacent result.
    counted=re.match(r"(?:多少|几)(?:个|组|套|种|条|项)([一-鿿]{2,10}?)(?:[，,。？！?]|呢|$)",part[ask.start():])
    unit=re.match(r"(?:多少|几)(行|列|页|秒|米|件|台|次)",part[ask.start():])
    if unit and unit[1] in ("米", "秒") and _NUMBER_UNIT.match(part, ask.start()):
        unit = None  # 完整单位由下方的 symbols 核对，避免将“多少米每秒”截为“多少米”。
    noun=counted[1] if counted else ""
    if noun:
        focus=terms(noun)
    symbols = _symbols(part, question=True)
    measured = _OBSERVED.search(part)
    # 简短的“某量是多少”需匹配完整量名。仅凭共有的最后两字会把不同测点混在一起。
    if (not metric and not measured and re.fullmatch(r"[一-鿿]{3,8}[是为]多少", part)
            and "的" not in part and (name := _NAMED_VALUE.fullmatch(part))):
        metric = name[1]
    for row in rows:
        for item in (row, *row["limits"], *row["explanations"]):
            sources = {ref["材料编号"].casefold() for ref in item["refs"]}
            for clause in re.split(r"[。；;，,\n]", item["claim"]):
                if metric and metric not in clause:
                    continue
                # 型号中的数字只标识对象。先遮去标识，再检查同句是否有测量值。
                if not _NUMBER.search(_SYMBOL.sub(" ",clause)) or not symbols <= (_symbols(clause) | sources):
                    continue
                if unit and not re.search(r"(?:\d|[一二三四五六七八九十百千万两])\s*"+unit[1],clause):
                    continue
                if noun and not re.search(r"(?:\d+(?:\.\d+)?|[一二三四五六七八九十百千万两]+)\s*(?:个|组|套|种|条|项)?\s*"+re.escape(noun),clause):
                    continue
                if focus and focus.isdisjoint(terms(clause)):
                    continue
                if re.search(r"未(?:测|知|记录|提供)|待测|无法确认|没有测|尚无", clause):
                    continue
                if measured and re.search(r"参考|对照范围|标称|假设|预测|预计|目标|理论|示例|建议", clause):
                    continue
                if measured and not re.search(r"测[得出量]|实测|记录|读数|观测|实际|采样|复算|更正|修正|校正", clause):
                    continue
                if re.search(r"(?:更正|修正|校正)后", part) and not re.search(r"(?:更正|修正|校正)后", item["claim"]):
                    continue
                return True
    return False


# 只处理明确问某项属性的短句。宽泛地询问方法或操作步骤时，不要求正文逐字复述问法。
_ASK_ATTRIBUTE = re.compile(
    r"(?:采用|使用|选用|用|选择|支持|指定|要求|属于|按|为)(?:哪一?种|何种|什么)"
    r"([一-鿿]{2,10}?)(?:呢|啊|吗)?[?？。!！]*$"
)
_RECORD_LABEL = re.compile(r"(?:试验|实验|样品|方案|试样|批次|样本|研究|设备)[ \t]*"
                           r"(?:[甲乙丙丁戊己庚辛壬癸]|[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)")


# 对措辞明确的操作，题名相近不够，原判断中还要出现相应操作。
# 这里只检查明确的问法，不从名词“租用的设备”推定用户正在问如何租赁。
_OPERATIONS = (
    (r"收费|资费|费用|要钱|付费|免费吗", r"收费|资费|费率|费用|免费|支付|付款|价格|元|￥|¥"),
    (r"开具|补开|开票|发票", r"开具|开票|发票|票据"),
    (r"报名|应聘|应征|招募|加入(?:团队|组织|协会)", r"报名|应聘|应征|招募|入职|申请加入|入会|招收"),
    (r"增加人数|追加人数|加人|加名额|增补名额|扩容", r"增加|追加|加人|增补|名额|上限|扩容|超员"),
    (r"回收|报废|废弃|处置废", r"回收|报废|废弃|废品|再生|处置|弃置"),
    (r"(?:如何|怎么|哪里|哪儿|能否|怎样|可以|想)(?:去)?(?:租|借)|(?:租借|租用|借用)流程",
     r"租|借|领用|出借"),
    (r"培训|上课|(?:可以|去|想|哪里|哪儿|怎么|怎样|如何)学(?!术|校|院|科|者|分)",
     r"培训|教学|教练|课程|学习|授课|开课|上课|练习|训练"),
    (r"申请(?:退款|退费)|退钱|退费", r"退款|退费|退钱|退还|原路返"),
    (r"报修|维修|修理|找谁修", r"修理|报修|维修|检修|售后"),
    (r"补办|挂失", r"补办|挂失|遗失|补领|补卡"),
)


_ORDER_QUERY=re.compile(r"(?:具体)?按(?:什么|哪种|怎样的?)顺序(?:处理|操作|执行|进行|办理|复核|做(?=[呢啊吗？?。！!]|$))")
def _order_supported(part,rows):
    query = _ORDER_QUERY.search(part)
    if not query:
        return True
    if query[0].endswith("做"):
        actions = re.split(r"、|和|与|以及",part[:query.start()].rstrip("应当该要需"))
        return any(_SEQUENCE.search(text) and all(
            not terms(action) or terms(action) & terms(text) for action in actions)
            for text in _procedure_texts(part, rows))
    return any(re.search(r"(?:先.{2,120}?(?:再|然后|最后)|依次.{1,70}[、，]|第一步.{1,80}第二步)",x["claim"])
               for row in rows for x in (row,*row["limits"],*row["explanations"]))

def _attribute_supported(part, rows):
    if _ORDER_QUERY.search(part):
        return _order_supported(part,rows)
    m = _ASK_ATTRIBUTE.search(part.strip())
    if not m or m[1].endswith(("方法", "方式", "做法", "条件", "工况", "流程", "情况", "步骤",
                               "公式", "区别", "差异", "规定", "要求", "限制", "范围", "操作")):
        return True
    # 只看获准的陈述，题名和文件名均不能为一个属性作证。问“探头材料”时，
    # 只提到探头的尺寸不足以说明材料。保留“编码”和“字符编码”等省略说法。
    target = m[1][-2:]
    return any(target in item["claim"] and
               not re.search(r"未(?:给出|说明|注明|提供|记录)|暂无|未知|待定", item["claim"])
               for row in rows for item in (row, *row["limits"], *row["explanations"]))


def _prefer_requested_record(question, group):
    """只调整同题展示顺序。提问同时点名多组或未提编号时保持上游排序。"""
    labels = set(_RECORD_LABEL.findall(question))
    if len(labels) == 1:
        group.sort(key=lambda row: labels.isdisjoint(_RECORD_LABEL.findall(row["claim"])))


_EN_WORD = re.compile(r"[A-Za-z0-9]+(?:[_-][A-Za-z0-9]+)*")
_EN_QUESTION = re.compile(r"\b(?:which|what|who|where)\b", re.I)
_EN_FUNCTION = frozenset(("a an the this that these those one ones of for in on to as at by with from about "
                          "is are was were do did does has have had its their his her our your my me "
                          "and or type types kind kinds").split())

_FACT_WORDS = frozenset("what which who whom whose when where why how".split())
_FILLER_WORDS = _EN_FUNCTION | _FACT_WORDS | frozenset(
    "be being been can could will would may you i it they them he she we s".split())
_RESTRICTED = re.compile(
    r"\d|\b(?:no|not|none|never|neither|nor|except|excluding|without|cannot|must|should|"
    r"version|revision|release|latest|current|permission|allowed|authorized|prohibited|"
    r"every|all|both|each|either|list|total|count|how\s+(?:many|much))\b|n['’]t\b", re.I)


def _without_identifiers(part, rows):
    """型号中的数字须由本次命中的完整实例名及正文共同证实。其余数字仍要核对。"""
    from team_memory.memory_instances import token_pattern
    result = part
    for row in rows:
        path = row.get("instance_path", [])
        if len(path) != 1 or not _direct_for(part, row):
            continue
        for key in ("source", "target"):
            name = path[0].get(key, "")
            if not name or name not in row["claim"] or not any(c.isdigit() for c in name):
                continue
            if not any(name in r.get("摘句", "") for r in row["refs"]):
                continue
            # A quoted title or an alphanumeric model designation may contain
            # digits. Do not remove stand-alone measurements, dates or versions.
            if (f'"{name}"' in part and re.search(r"[a-zA-Z]{3}", name)
                    and re.fullmatch(r"\d+(?: [A-Z][a-zA-Z]+){2,}", name)):
                result = result.replace(f'"{name}"', " title ")
            elif (re.fullmatch(r"[A-Za-z]+-?\d+[A-Za-z]*(?: [A-Za-z]+)*", name)
                  and not re.match(r"(?i)(v|ver|rev|version|release)-?\d", name)):
                result = re.sub(token_pattern(name), " identifier ", result)
    return result


def _model_fact(snapshot):
    """单个英文事实问题可交模型核对语义，带硬约束的问题保留原有逐项检查。"""
    parts = snapshot["parts"]
    if len(parts) != 1 or snapshot.get("mode") == "exact":
        return False
    part = unicodedata.normalize("NFKC", parts[0])
    checked = _without_identifiers(part, [r for r in snapshot.get("hits", []) if _complete(r)])
    checked = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", " ", checked)
    return (bool(re.fullmatch(r"""[\w\s.,，'"’():\-]+""", checked))
            and not re.search(r"[一-鿿]", part) and not _RESTRICTED.search(checked)
            and not re.search(r"\b(?:version|revision|release|latest|current)\b", part, re.I)
            and any(w.casefold() in _FACT_WORDS for w in _EN_WORD.findall(part)))


def _fact_anchor(part, rows):
    """只认正文或附注中的对象。其他跳可以来自不同专题，路径和题名不能单独作证。"""
    words = [w for w in _EN_WORD.findall(part) if w.casefold() not in _FILLER_WORDS]
    if not words:
        return False
    codes = {w for w in words if w.isupper() or "_" in w or any(c.isupper() for c in w[1:])}
    if re.search(r"\d", _without_identifiers(part, rows)):
        return False
    for code in codes - set(_EN_WORD.findall(_facts(rows))):
        # An initialism may appear in full in one cited sentence. This only
        # admits a candidate to the semantic check, never asserts equivalence.
        if not re.fullmatch(r"[A-Z]{2,8}", code):
            return False
        pattern = r"\b" + r"\s+".join(ch + r"[a-z]+" for ch in code) + r"\b"
        if not any(re.search(pattern, r["claim"], re.I) for r in rows):
            return False
    anchors = {w.casefold() for w in words if w[0].isupper()} or {w.casefold() for w in words}
    for row in rows:
        if not _direct_for(part, row):
            continue
        body = {w.casefold() for w in _EN_WORD.findall(_facts([row]))}
        if anchors & body:
            return True
    return False


def _english_supported(part, rows):
    """英文事实问句只核实原话中的实词。题名不能作证，型号不能拆成普通单词。"""
    if (not re.fullmatch(r"[A-Za-z0-9 _.,，'’():\-]+", part)
            or re.search(r"\d\.\d|\b(?:not|never|except|without|must|should)\b|n['’]t\b", part, re.I)):
        return False
    ask = _EN_QUESTION.search(part)
    if not ask:
        return False

    def identifier(word):
        return not word.isalpha() or word.isupper() or any(c.isupper() for c in word[1:])

    def key(word):
        return word if word[0].isdigit() or re.fullmatch(_UNIT, word) else word.casefold()

    def lexeme(word):
        # 只归一普通英文名词复数和动词第三人称，标识符始终按整词核对。
        if not identifier(word) and len(word) > 3:
            if word.endswith("ies"):
                return word[:-3].casefold() + "y"
            if word.endswith("s") and not word.endswith(("ss", "us", "is")):
                return word[:-1].casefold()
        return key(word)

    def words(text):
        return _EN_WORD.findall(text.replace("\\_", "_"))

    # 数字和真实单位仍交原路径。紧连数字的大写代码仅在不是合法单位拼写时按整词查找。
    for token in words(part):
        if token[0].isdigit() and (not re.fullmatch(r"\d+[A-Z]+", token)
                                  or re.fullmatch(r"\d+(?:" + _UNIT + r")", token)):
            return False
    lead, target = words(part[:ask.start()]), words(part[ask.end():])
    names = {key(w) for w in lead if identifier(w) and w != "I"}
    claims = {key(w) for w in words(_facts(rows))}
    if not names <= claims:
        return False
    required = {lexeme(w) for w in target if identifier(w) or w.casefold() not in _EN_FUNCTION}
    if len(required) < 2:
        return False
    ids = {key(w) for w in target if identifier(w) or w.istitle()}
    for row in rows:
        if not _direct_for(part, row) or not focus_supported(part, [row]):
            continue
        for item in (row, *row["limits"], *row["explanations"]):
            body = {key(w) for w in words(item["claim"])}
            if not ids <= body or (names and names.isdisjoint(body)):
                continue
            for text in (item["claim"], *(ref["摘句"] for ref in item["refs"])):
                if required <= {lexeme(w) for w in words(text)}:
                    return True
    return False


def _relevant(part, rows, *, comparison=False):
    """编号、检索匹配和同题对照只用于选材料，不能据此补写事实。"""
    if not any(_direct_for(part, row) for row in rows):
        return False
    if any(row["id"].casefold() == part.strip().casefold() for row in rows):
        return True
    if not focus_supported(part, rows) or not _attribute_supported(part, rows):
        return False
    if not comparison and _english_supported(part, rows):
        return True
    facts = _facts(rows)
    sources = {ref["材料编号"].casefold() for row in rows
               for item in (row, *row["limits"], *row["explanations"]) for ref in item["refs"]}
    symbols = _symbols(facts) | sources
    requested = _symbols(part, question=True)
    # 单位须来自同一句。仅当主结论本身未写型号，才允许从已绑定的正向适用范围
    # 继承一个明确型号。不可跨记录、跨分句借用另一个对象的单位。
    if any(isinstance(s, tuple) for s in requested):
        def supports_unit(row):
            for item in (row, *row["limits"], *row["explanations"]):
                for sentence in re.split(r"[。；;\n]", item["claim"]):
                    syms = _symbols(sentence)
                    if requested <= (syms | {ref["材料编号"].casefold() for ref in item["refs"]}):
                        return True
                    if item is not row or any(isinstance(s,str) for s in _symbols(row["claim"])):
                        continue
                    for limit in row["limits"]:
                        scope = re.split(r"[,，。；;](?=[^，,。；;]*不适用)",limit["claim"])[0]
                        ids = _symbols(scope)
                        if (len(ids)==1 and all(isinstance(s,str) for s in ids)
                                and re.search(r"仅适用[于於]|只适用于",scope)
                                and not re.search("不适用|不含|除外|除了|并非",scope)
                                and requested <= (syms | ids)):
                            return True
            return False
        if not any(supports_unit(row) for row in rows):
            return False
    if comparison:
        from team_memory.memory_transfer import comparison_basis, same_value_request
        # Only allow an unrecorded target for a *question about inference*.
        # The source itself must be named in the approved statement.
        if not any(comparison_basis(part, r) for r in rows):
            return False
        if not requested <= symbols:
            pivot = re.split(r"据此|推[断得出广论]|类推|套用|照搬|沿用",part,maxsplit=1)
            if len(pivot)!=2 or not _symbols(pivot[0]) <= symbols:
                return False
        if not same_value_request(part) and not _value_supported(part, rows):
            return False
    elif not requested <= symbols or not _value_supported(part, rows):
        return False
    if pair := _PAIR.search(part):
        if any((terms(side) - _GENERIC).isdisjoint(terms(facts)) for side in pair.groups()):
            return False
    if any(not (terms(term) & terms(facts)) for term in _DETAIL.findall(_ORDER_QUERY.sub("",part))):
        return False
    if any(obj.casefold() not in terms(facts) for obj in _OBJECT.findall(part)):
        return False
    if any(re.search(ask, part) and not re.search(unit, facts) for ask, unit in (*_QUANTITY, *_OPERATIONS)):
        return False
    if any(part in row.get("matched_parts", []) for row in rows):
        return True
    # 调用方仅传原始列表时，至少要有题名、术语、明示编号或语义匹配线索。
    hints = [c for row in rows for c in row.get("concepts", []) if _text(c)]
    common = terms(part) & terms(" ".join([facts, rows[0]["question"], *hints]))
    return (bool(common - _GENERIC)
            or any("语义" in str(row.get("match", "")) for row in rows))


def _title_only(rows, part):
    direct = [row["match"] for row in rows if row.get("direct", True)
              and part in row.get("matched_parts", []) and row.get("match")]
    return bool(direct) and all(m in ("关键词·问题", "语义·问题") for m in direct)


def _anchored(parts, rows):
    """Keep an explicit leading subject attached to elliptical follow-ups in that topic."""
    declared = None
    words = terms(_facts(rows)) | terms(rows[0]["question"])
    words.update(x for r in rows for c in r.get("concepts",()) if _text(c) for x in terms(c))
    for p in parts:
        anchor = re.match(r"^\s*(?:针对|关于|对于|对(?!比|照))\s*([^，,。？！?]{4,32})[，,]",p)
        if anchor:
            declared = terms(anchor[1]) - _GENERIC - terms("本次 这次 情况 问题 一下 该项 这个 我们 具体")
        elif not re.match(r"^(?:那|这|还|能|可以|是否|可否|如何|怎么|会不会|直接|需要)",p):
            declared = None
        if declared and len(declared)>=3 and not words.intersection(declared):
            continue
        yield p


def _eligible(result, *, comparison=False, semantic=False):
    groups = defaultdict(list)
    incomplete = False
    seen = {}
    for row in result.get("hits", []):
        if not _complete(row):
            incomplete = True
            continue
        key = row["id"]
        if key in seen:
            if row != seen[key]:  # 同一正式编号不能有两种内容或版本
                return [], {}, True
            continue
        seen[key] = row
        groups[_topic(row)].append(row)

    if semantic:
        # 选材范围仍仅限本轮的完整、获准记录。跨跳的中间事实无需重复问题中的词。
        rows = list(seen.values())
        if not _fact_anchor(result["parts"][0], rows):
            return [], {}, incomplete
        return rows, {key: result["parts"] for key in groups}, incomplete

    # “哪台设备……，温度是多少”中后问省略了对象。不能把同题对照的温度
    # 或另一主题的数字补到前问。仅在能定位到同一条直接依据时核实完整量名。
    parts = result["parts"]
    followups = result.get("followups", {})
    coverage = {}
    for key, rows in groups.items():
        matched = []
        for p in _anchored(parts, rows):
            if p in followups:
                prev = followups[p]
                direct = [r for r in rows if _direct_for(prev, r)]
                metric = _NAMED_VALUE.match(p)
                if (prev not in matched or len(direct) != 1 or not metric
                        or not _direct_for(p, direct[0])
                        or not _value_supported(p, direct, metric=metric[1])):
                    continue
            if _relevant(p, rows, comparison=comparison):
                matched.append(p)
        if matched:
            coverage[key] = matched
    # 同一分问有多个主题时，只有题名相似的旁支不能压过同时命中正文的主题。
    for part in result["parts"]:
        keys = [k for k in coverage if part in coverage[k]]
        if len(keys) < 2 or _COMPARE.search(part):
            continue
        weak = [key for key in keys if _title_only(groups[key], part)]
        if len(weak) < len(keys):
            for key in weak:
                coverage[key].remove(part)
    eligible = [row for row in seen.values() if coverage.get(_topic(row))]
    return eligible, coverage, incomplete


def _chinese_paths(snapshot):
    """单个中文事实问句的选材范围。返回每个候选所需的中间判断，None 沿用逐专题规则。"""
    parts, hits = snapshot["parts"], snapshot.get("hits", [])
    minimum = 1 if snapshot.get("supplemented") else 2
    if (len(parts) != 1 or snapshot.get("mode") == "exact" or snapshot.get("unmatched")
            or not any(isinstance(h.get("instance_path"), list) and len(h["instance_path"]) >= minimum
                       for h in hits)):
        return None
    part = unicodedata.normalize("NFKC", parts[0])
    checked = _without_identifiers(part, [r for r in hits if _complete(r)])
    if (not re.search(r"哪|谁|什么|何处", part)
            or re.search(r"不|未|无|非|禁止|许可|授权|除外|排除|版本|当前|最新|现行|日期|时间|"
                         r"何时|条件|工况|范围|如果|假如|仅限|换算|计算|执行|操作|判断|是否|能否", part)
            or _RESTRICTED.search(checked)
            or any(rule.search(part) for rule in (_STRONG, _COMPARE, _VALUE_REQUEST))):
        return None

    from team_memory.memory_graph import readable_statements
    from team_memory.memory_graph_recall import _instance_roots
    from team_memory.memory_instances import name_key
    from team_memory.memory_synthesis import _cited_path

    # 路径只是导航。复用逐句审查的方向、端点同句和所有权检查，不用题名或路径补证。
    if not all(_complete(h) for h in hits) or len(readable_statements(hits)) != len(hits):
        return {}
    by_id = {h["id"]: h for h in hits}
    quotes = defaultdict(list)
    for c in _render(hits, [])[1]:
        if c["kind"] == "claim":
            quotes[c["id"]].append(c)
    routes = {}
    for key, row in by_id.items():
        path = row.get("instance_path")
        steps = _cited_path(path, quotes)
        if not steps or key not in path[-1]["ids"]:
            continue
        start = steps[0]["source" if steps[0]["forward"] else "target"]
        end = steps[-1]["target" if steps[-1]["forward"] else "source"]
        routes[key] = name_key(start), name_key(end), path

    roots = _instance_roots(part, {start for start, _, _ in routes.values()})
    required, prefixes = {}, {}
    for key, (start, end, path) in routes.items():
        # 补查路径从中间对象重新出发，保留首轮从原问题到该对象的整段引文。
        if start in roots:
            if not any(_direct_for(parts[0], by_id[k]) and _instance_roots(by_id[k]["claim"], {start})
                       for k in path[0]["ids"]):
                continue
            prefix = set()
        elif snapshot.get("supplemented") and start in prefixes:
            prefix = prefixes[start]
        else:
            continue
        owners = {k for edge in path for k in edge["ids"]}
        if not owners <= routes.keys():
            continue
        required[key] = prefix | owners
        if start in roots:
            prefixes.setdefault(end, required[key])

    # 完整链须通过正常的属性、对象、量名等检查。仅保留相应主体和关系的反例与对照。
    rows = [h for h in hits if h["id"] in required]
    if not roots or not rows or not _relevant(parts[0], rows):
        return None
    # 命中同一对象的独立直接依据仍可回答，例如设施的负责人不一定建成图关系。
    ordinary, _, _ = _eligible(snapshot)
    for h in ordinary:
        if (not h.get("instance_path") and _direct_for(parts[0], h)
                and _instance_roots(h["claim"], roots)):
            required[h["id"]] = {h["id"]}
    peers = {_topic(h): required[h["id"]] - set(h["instance_path"][-1]["ids"])
             for h in rows if h.get("source_question")}
    for h in hits:
        if h.get("source_question") and _topic(h) in peers and not h.get("instance_path"):
            required[h["id"]] = peers[_topic(h)] | {h["id"]}
    return required


def _linked_target(part, rows, paths):
    """截断时不把两条中间依据当成完整链。要求后续端点有问题中的目标词。"""
    clues = terms(part) - _GENERIC
    for row in rows:
        path = row.get("instance_path")
        if not path or len(paths.get(row["id"], ())) < 2:
            continue
        first, last = path[0], path[-1]
        start = first["source" if first["forward"] else "target"]
        end = last["target" if last["forward"] else "source"]
        if clues & (terms(end) - terms(start)):
            return True
    return False


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("重复字段")
    return obj


def _companion(row, selected, question):
    """同题中只补回相关的条件、限制和对照，导入批次的共用题名不能证明相关。"""
    peers = [other for other in selected if _topic(row) == _topic(other)]
    if not peers:
        return False
    if row.get("source_question") and any(peer.get("source_question") for peer in peers):
        # 检索端已按获准的主体和关系分组。不同取值仍须并列供核对。
        return True
    body = _facts([row])
    shared = (terms(body) & terms(_facts(peers) + " " + question)) - _GENERIC - _FILLER_WORDS
    if not shared:
        return False
    return bool(row["limits"] or _FACTOR.match(row["claim"]) or _COMPARE.search(question)
                or re.search(r"仅|不适用|禁止|除外|未达|不得|反例|相反|条件|工况|"
                             r"\b(?:if|unless|only|except|without|not|never|however)\b", body, re.I)
                or (re.search(r"[一-鿿]", body) and len(shared) > 1))


def _choose(model, question, rows, *, comparison=False, semantic=False, paths=None):
    data = [{"n": n, "question": row["question"], "claim": row["claim"],
             "limits": [x["claim"] for x in row["limits"]],
             "explanations": [x["claim"] for x in row["explanations"]]}
            for n, row in enumerate(rows, 1)]
    prompt = Path(__file__).with_name("memory-answer-prompt.md").read_text(encoding="utf-8")
    if semantic or paths:
        prompt += ("\n允许词形变化、同义表述及跨条目推理。按原陈述逐步核对对象和关系方向，"
                   "选全从问题中的对象到答案所必需的每条依据，包括中间步骤，排除无关记录。"
                   "同名或同题不能证明有关联。从每一步已知对象看，若所问关系有多个候选值，须将各项都列出。"
                   "反向查找只改变查找方向，不改变原陈述的含义。一个厂生产多种产品时，问特定产品的厂商，其他产品不构成冲突。"
                   "有冲突且无法根据问题分辨时选 clarify。缺少任何必要步骤选 no_evidence，"
                   "有多个无法区分的对象或适用范围时选 clarify。")
    if len(split_question(question)) > 1:
        prompt += ("\n请逐个核对分问。若只有部分分问有直接依据，选 clarify 并列出这些依据的编号。"
                   "不得用对照对象或其他指标的数值填补缺项。")
    if comparison:
        prompt += ("\n当前只判断已知范围能否推广。先找明确写出原对象的操作、判据或指标的候选，"
                   "再看问题想把它用于什么新对象或新指标。若可指出具体的原有范围及待证关系，"
                   "即使目标的记录完全未知，也应选 boundary 和具体原依据。若连有依据的对照都无法提供，"
                   "选 no_evidence。本次仅可返回这两种状态。")
    reply = model(prompt, {"question": question, "candidates": data})
    if isinstance(reply, str):
        reply = json.loads(reply, object_pairs_hook=_unique)
    if not isinstance(reply, dict) or set(reply) != {"status", "selected"}:
        raise ValueError("选择格式有误")
    status, order = reply["status"], reply["selected"]
    if (status not in ("answered", "clarify", "no_evidence", "boundary") or not isinstance(order, list)
            or not all(type(n) is int and 1 <= n <= len(rows) for n in order)
            or len(set(order)) != len(order) or (status == "answered" and not order)
            or (status == "no_evidence" and order)):
        raise ValueError("无效选择")
    selected = [rows[n-1] for n in order]
    if comparison and status != "boundary":
        return "no_evidence", []
    if status == "boundary":
        from team_memory.memory_transfer import boundary_allowed, comparison_basis
        if comparison and not all(comparison_basis(question, r) for r in selected):
            return "no_evidence", []
        if not boundary_allowed(question, selected):
            return "no_evidence", []
    if semantic and status == "answered" and not _fact_anchor(split_question(question)[0], selected):
        return "no_evidence", []
    if paths and selected:
        chosen = {r["id"] for r in selected}
        if (any(not paths[k] <= chosen for k in chosen)
                or not _relevant(split_question(question)[0], selected)):
            return "no_evidence", []
    companions = [row for n, row in enumerate(rows, 1)
                  if n not in order and _companion(row, selected, question)]
    if status == "answered" and any(
            row.get("source_question") and not any(
                _topic(other) == _topic(row) and other["claim"] == row["claim"]
                and other["limits"] == row["limits"] for other in selected)
            for row in companions):
        # 模型遗漏了同一主体和属性的其他陈述，不能替它随意选定一个版本。
        status = "clarify"
    selected += companions
    return status, selected


# _conditions 和计算建议授权共用此识别器，不能让步骤或函数定义变成可选工况。
# 优先排除明确的顺序结构与定义句。显式条件（例如“当 g(t)=0 时”）仍走原有核对。
_STEP_SEQUENCE = (r"\s*(?:先|首先|依次|按顺序|第一步)[^，,。；]{1,48}"
                  r"[，,]\s*(?:再|然后|随后|接着|最后|下一步|第二步)")
_FUNCTION_DEF = (r"\s*(?!(?:当|若|如果|只要|只有|在|仅当|针对|给定|假设|假如|对于))"
                 r"(?:(?:[^，,。；]{0,20}?(?:函数|映射|多项式|表达式|公式)"
                 r"(?:定义为|记为|为|是|取|为例)?|设|令|定义|取)\s*)?"
                 r"[a-zA-Z]\w{0,9}\s*[(（][^()（）]{1,16}[)）]\s*[=＝]"
                 r"[^，,。；]{1,48}(?<!时)(?<!下)(?<!则)(?<!\s)[，,]")
_FACTOR = re.compile(
    rf"^(?!{_STEP_SEQUENCE})(?!{_FUNCTION_DEF})"
    # An interval's internal comma is part of the qualifier. Reject partial
    # scopes even if the second endpoint is the only numeric value that follows.
    r"((?:[^，,。；]|[，,](?=\s*[+-]?\d+(?:\.\d+)?\s*[\])）])){2,48})"
    r"[，,](?!\s*[+-]?\d+(?:\.\d+)?\s*[\])）]).*?(?:\d+\s*/\s*\d+|\d+(?:\.\d+)?\s*[%％]|[=≈为是×*]\s*\d+)")
_COMPARE = re.compile(r"分别|比较|对比|区别|各自|各有|有哪些|列出|不同条件|不同工况")
_STRONG = re.compile(r"必然|一定|所有|一律|总是|任何|均可|都能|全部|因果|必定|证明|导致")


def _specified(scope, part):
    value = re.sub(r"\s+", "", part)
    words = re.split(r"的|且|、", re.sub(r"\s+", "", scope))
    def present(word):
        if re.search(r"(?:非|排除|不含|并非|不是)" + re.escape(word), value):
            return False
        if word in value:
            return True
        # 原文的“形容词＋对象”也允许明确写成“对象为形容词”，不凭零散关键词猜条件。
        return any(word[i:] + verb + word[:i] in value
                   for i in range(2, len(word)-1) for verb in ("为", "是", "采用"))
    return all(present(word) for word in words if word)


def _conditions(parts, rows):
    # 只识别明示在数值关系前的条件。先列原文，不能自行选系数或重算。
    scopes = list(dict.fromkeys(m[1] for row in rows if (m := _FACTOR.match(row["claim"]))))
    if not scopes:
        return ""
    for part in parts:
        if (_COMPARE.search(part) or _DESCRIBE.search(part)
                or any(part.strip().casefold() == row["id"].casefold() for row in rows)):
            continue
        choices = [s for s in scopes if _specified(s, part)]
        if len(choices) != 1 or re.search(r"不是|不符合|不满足|并非", part):
            return "请先确认适用条件。是“" + "”、“".join(scopes) + "”，还是其他工况？下列数值仅供对照。"
        rows.sort(key=lambda row: not row["claim"].startswith(choices[0]))
    return ""


def _render(rows, notes):
    cites, blocks = [], []

    def sentence(row, entry, kind):
        marks = []
        for ref in entry["refs"]:
            n = len(cites) + 1
            cites.append({"n": n, "id": row["id"], "version": row["version"],
                          "kind": kind, "claim": entry["claim"], **{k: ref[k] for k in _REF}})
            marks.append(f"[{n}]")
        return entry["claim"] + "".join(marks)

    for row in rows:
        lines = [sentence(row, row, "claim")]
        for key, kind, label in (("limits", "limit", "限制"), ("explanations", "explanation", "解释")):
            lines.extend(label + "　" + sentence(row, entry, kind) for entry in row[key])
        blocks.append("\n".join(lines))
    return "\n\n".join([*notes, *blocks]), cites


def _recorded_current_fact(parts, rows):
    """Only an explicitly current statement in the cited record can pass.

    This preserves strict lexical selection for current/version queries.
    A newer ingestion time alone does not make a statement current.
    """
    if len(parts) != 1 or len(rows) != 1 or not _EN_QUESTION.search(parts[0]):
        return False
    row = rows[0]
    plain = re.sub(r"\bcurrent\b", " ", parts[0], flags=re.I)
    return (plain != parts[0] and not _RESTRICTED.search(plain)
            and _direct_for(parts[0], row) and not row["limits"]
            and bool(re.search(r"\bcurrent\b", row["claim"], re.I))
            and any(re.search(r"\bcurrent\b", r["摘句"], re.I) for r in row["refs"])
            and _english_supported(parts[0], rows))


def answer(question, hits, *, model=None):
    """回答本轮问题。hits 为 retrieve 的返回对象或正式判断列表。

    可选 model(system, payload) 返回 {status, selected} 字典或 JSON。
    model_status 区分 off（未启用）、skipped（无材料）、applied（选择有效）
    和 fallback（调用或格式失败）。来源版本“版本”和记忆版本 version 独立。
    """
    result = {"status": "no_evidence", "answer": _MISSING, "citations": [],
              "used_ids": [], "model_status": "skipped" if model is not None else "off"}
    if not _text(question):
        return {**result, "status": "clarify", "answer": _ASK}
    snapshot = deepcopy(hits if isinstance(hits, dict) else {"hits": list(hits or [])})
    if snapshot.get("truncated"):
        result["truncated"] = True
    snapshot["parts"] = [question.strip()] if snapshot.get("mode") == "exact" else split_question(question)
    parts = snapshot["parts"]
    snapshot["followups"] = {p: prev for prev, p in zip(parts, parts[1:])
                             if _CHOICE.match(prev) and _VALUE_REQUEST.search(p)
                             and re.search(re.escape(prev) + r"\s*[,，]\s*" + re.escape(p), question)}
    semantic = model is not None and _model_fact(snapshot)
    # If the ordinary factual path declines a cross-object question, allow
    # a single verified comparison. Never turn these hits into local answers.
    from team_memory.memory_transfer import changed_subject
    changed = changed_subject(question)
    paths = _chinese_paths(snapshot) if model is not None and not semantic and not changed else None
    if paths is None:
        rows, coverage, incomplete = _eligible(snapshot, semantic=semantic)
    elif paths:
        rows = [h for h in snapshot["hits"] if h["id"] in paths]
        coverage = {_topic(h): parts for h in rows}
        incomplete = False
    else:
        return result
    comparison = not rows or changed
    if comparison and (model is None or incomplete or len(snapshot["parts"]) != 1
                       or snapshot.get("truncated") or snapshot.get("unmatched")
                       or snapshot.get("mode") == "exact"):
        return result
    if comparison and not rows:
        rows, coverage, incomplete = _eligible(snapshot, comparison=True)
    if not rows:
        return result
    status = "answered"
    if model is not None:
        try:
            status, rows = _choose(model, question, rows, comparison=comparison, semantic=semantic, paths=paths)
            result["model_status"] = "applied"
        except Exception:  # 回调不可用或输出越界，只读本地原句，不回显异常或原回复。
            result["model_status"] = "fallback"
            if comparison:
                return result
            if semantic or paths:
                # 放宽的是模型的候选范围。调用失败后禁止把待核实的整批候选当答案。
                rows, coverage, incomplete = _eligible(snapshot)
                if not rows:
                    return result
        if status == "no_evidence":
            return result
        if not rows:
            return {**result, "status": "clarify", "answer": _ASK}

    groups = defaultdict(list)
    for row in rows:
        groups[_topic(row)].append(row)
    covered = set().union(*(coverage[key] for key in groups))
    notes = []
    if status == "boundary":
        # 仅供读者对照旧条件。权限判断仍按缺少依据的 clarify 处理。
        result["boundary"] = True
        notes.append("以下仅供对照。要判断当前对象，还缺少连接原有范围与本次问题的证据。")
    missing = [str(i) for i, p in enumerate(snapshot["parts"], 1) if p not in covered]
    if missing and len(snapshot["parts"]) > 1:
        notes.append("本次只能列出部分依据。第 " + "、".join(missing) + " 个问题还需补充材料。")
        for p in snapshot["parts"]:
            if p not in covered and (metric := _NAMED_VALUE.match(p)):
                notes.append(f"现有依据无法确认“{metric[1]}”的数值，不能用其他数据代替。")
    elif incomplete or snapshot.get("unmatched"):
        notes.append("本次只能列出部分依据。请缩小范围或分开提问，再核对其余内容。")
    truncated = snapshot.get("truncated")
    description = all(_DESCRIBE.search(part) for part in covered)
    if any(row.get("topic_truncated") for row in rows):
        notes.append("同一对象、同一属性还有依据未展示。请扩大查阅范围，核对其他取值和限制。")
    simple_fact = (len(parts) == 1 and re.search(r"谁|何时|在哪里|叫什么|是什么", question)
                   and not re.search(r"不|无|禁止|许可|授权|版本|操作|换算|计算|执行|判断", question)
                   and not any(rule.search(question) for rule in
                               (_RESTRICTED, _STRONG, _COMPARE, _VALUE_REQUEST)))
    as_recorded = _recorded_current_fact(parts, rows)
    # “在哪里”等短问法也可能跨越多跳。缺少尾端时不能套用单条事实的截断例外。
    if truncated and paths and any(len(paths[r["id"]]) > 1 for r in rows):
        simple_fact = _linked_target(parts[0], rows, paths)
    checked_fact = ((semantic or simple_fact or as_recorded)
                    and result["model_status"] == "applied" and status == "answered"
                    and not notes and not comparison)
    if truncated and not description and not checked_fact:
        notes.append("查阅条数已达上限，目前只有部分依据。请增加条数后再核对。")
    for key, group in groups.items():
        _prefer_requested_record(question, group)
        # 仅查到对象时保留各组原句供对照。此时已明确缺量，不能再让人挑选工况代入。
        if missing and all(p in snapshot["followups"].values() for p in coverage[key]):
            continue
        if note := _conditions(coverage[key], group):
            notes.append(note)
    rows = [row for group in groups.values() for row in group]
    if notes:
        status = "clarify"
    elif status == "clarify":
        notes.append(_ASK)
    if truncated and description:
        notes.append("这里只列出已查到的定义或适用条件。查阅条数已达上限，不能据此选定工况。")
    elif truncated and checked_fact:
        notes.append("查阅条数已达上限。此处仅列出核对过的依据，未穷尽其他记录。")
    if as_recorded:
        notes.append("“当前”沿用所引原件的表述。未核实原件之后是否又有变化。")
    if _STRONG.search(question):
        notes.append("请按原件给出的适用范围理解结论。没有相应依据，不能直接推及其他情况。")
    text, citations = _render(rows, notes)
    if notes:
        result["notices"] = list(notes)
    return {**result, "status": status, "answer": text, "citations": citations,
            "used_ids": [row["id"] for row in rows]}


def answer_sessions(question, question_date, selection, *, model):
    """Read only the authorized excerpts selected for this request. No publication.
    The caller supplies a model(messages) callback after confirming external use.
    A broken model reply gets one schema retry, never a retry on network failure.
    """
    from team_memory import session_reader as reader
    from team_memory.session_intervals import calculate, _DURATION
    excerpts=selection['excerpts']
    positions=selection['locations']
    if len(excerpts)!=len(positions) or any(x['id']!=i for i,x in enumerate(excerpts,1)):
        raise ValueError("inconsistent source map")
    if not excerpts:
        return dict(status='no_evidence',answer=reader.ABSTAIN,sources=[],citations=[],attempts=0)
    styles=('verified','initial') if _DURATION.search(question) else ('context','verified')
    for attempt,style in enumerate(styles,1):
        messages=reader.build_messages(question,question_date,excerpts,style=style)
        raw=model(messages)
        try:
            result=calculate(question,reader.parse_reply(raw,excerpts))
        except ValueError:
            continue
        refs=result['sources']
        return dict(**result,status='answered' if refs else 'no_evidence',
                    citations=[deepcopy(positions[i-1]) for i in refs],attempts=attempt)
    return dict(status='invalid',answer='',sources=[],citations=[],attempts=len(styles))
