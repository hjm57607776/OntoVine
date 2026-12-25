"""04 的原件版本与依赖检查，只读宿主本轮已获准的当前文档。

pin_record 由宿主在审核通过时保存到旧条目副本。原件仍由各自的归档库保留。
review_versions 先筛条目权限、版本和重复编号。产物仅用于本轮，
不能写回或作为下一次的授权。正文与附注各自绑定整段，避免短摘句掩盖改动。
摘要用于检测已保存数据的错配。宿主仍要保护记录和绑定，摘要不能认证提交者。
"""
from collections import Counter, defaultdict, deque
from copy import deepcopy
from hashlib import sha256
import json
import re

from .analyzer import _Source, from_document
from .recall_filter import paired_positions


class _Pool(dict):
    """丢弃不可查验的原件时只给出通用提示，禁止透出对应条目及版本。"""
    version_gap = False


_FIELDS = ("编号", "版本", "来源", "完整陈述", "原话依据")
_RELATIONS = ("限制", "更正", "反例", "反驳", "依赖")
_QUOTE_FIELDS = {"消息号", "起", "止", "摘句", "来源类型", "发言人"}
_DOCUMENT_FIELDS = _QUOTE_FIELDS | {"材料编号", "版本", "位置", "相邻消息号"}
_MESSAGE_FIELDS = _QUOTE_FIELDS | {"原话SHA256", "调用号", "工具名", "状态"}
_MESSAGE_ID = re.compile(r"D[1-9][0-9]*")


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _version(x):
    return type(x) is int or _text(x)


def _available(row):
    if (not isinstance(row, dict) or row.get("整份挂起") or row.get("处理") == "挂起"
            or not all(row.get(k, True) is True for k in ("可读", "可见", "有效"))):
        return False
    version = row.get("版本")
    return ("当前版本" not in row or _version(version)
            and type(row["当前版本"]) is type(version) and row["当前版本"] == version)


def _located(row, source):
    """核对 02 定位字段，不让其他嵌套内容随引文进入召回与模型请求。"""
    if not _available(row) or row.get("挂起") or not isinstance(source, dict):
        return False
    refs = row.get("原话依据")
    if not (_text(row.get("完整陈述")) and isinstance(refs, list) and refs):
        return False
    document = "材料编号" in source
    if document:
        if (set(source) != {"材料编号", "版本"} or not _text(source["材料编号"])
                or not _version(source["版本"])):
            return False
        fields = _DOCUMENT_FIELDS
    else:
        if (set(source) not in ({"例句编号"}, {"会话号", "线程号", "轮次"})
                or not all(map(_text, source.values()))):
            return False
        fields = _MESSAGE_FIELDS | source.keys()
    for ref in refs:
        if (not isinstance(ref, dict) or not ref.keys() <= fields
                or not _text(ref.get("摘句")) or not _text(ref.get("位置" if document else "消息号"))):
            return False
        for key, value in ref.items():
            if key == "相邻消息号":
                if (not isinstance(value, list) or len(value) > 2
                        or not all(_text(v) and _MESSAGE_ID.fullmatch(v) for v in value)):
                    return False
            elif key in source and key != "轮次":
                # 必要前文的轮次可以早于本轮。版本 1、True、1.0 不能混用。
                if type(value) is not type(source[key]) or value != source[key]:
                    return False
            elif key not in ("起", "止") and not _text(value):
                return False
        if "起" in ref or "止" in ref:
            start, end = ref.get("起"), ref.get("止")
            if (type(start) is not int or type(end) is not int or start < 0
                    or end - start != len(ref["摘句"])):
                return False
        if document:
            if (ref.get("来源类型", "原件") != "原件" or ref.get("发言人", "原件") != "原件"
                    or "消息号" in ref and not _MESSAGE_ID.fullmatch(ref["消息号"])):
                return False
        elif ref.get("来源类型") not in ("人类", "工具返回") or not ref.get("原话SHA256"):
            return False
    return True


def _eligible(rows):
    """只在已获准且当前有效的范围内查重。重复编号留一个无内容的补查标记。"""
    valid = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("可读") is not True:
            continue
        key, ver = row.get("编号"), row.get("版本")
        if (not _text(key) or re.fullmatch(r"A\d+", key) or not _version(ver)
                or "当前版本" not in row
                or not _located(row, row.get("来源"))):
            continue
        valid[key] = None if key in valid else row
    return valid.values()


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def _document(source):
    if not isinstance(source, _Source):
        raise ValueError("当前原件应由宿主通过 from_document 提供")
    try:
        info = source.provenance
        parts = {p["位置"]: p["原话"] for p in source.current}
        if source == from_document(info["材料编号"], info["版本"], parts):
            return info, parts, paired_positions(parts)
    except (TypeError, KeyError, AttributeError, ValueError):
        pass
    raise ValueError("只接受同一版本且定位明确的当前原件")


def _check_quotes(row, info, parts):
    if (not isinstance(row, dict) or info != row.get("来源")
            or type(info["版本"]) is not type(row["来源"]["版本"])
            or not _located(row, info)):
        raise ValueError("原件版本或出处不匹配")
    positions = set()
    for ref in row["原话依据"]:
        position, quote = ref["位置"], ref["摘句"]
        passage = parts.get(position, "")
        if "起" in ref:
            if passage[ref["起"]:ref["止"]] != quote:
                raise ValueError("摘句偏移不匹配")
        else:
            start = passage.find(quote)
            if start < 0 or passage.find(quote, start + 1) >= 0:
                raise ValueError("不能在当前原件中唯一定位摘句")
        positions.add(position)
    return positions


def _paired(primary, index):
    """正文和脚注可分别保存，任一边改动后都要重新对读。"""
    return {other for p in primary for other in index.get(p, ())} - primary


def _record_digest(row, quotes, notes):
    # 不能靠删去依赖，或把它换成另一条可读记录而绕过补查。
    links = {k: row[k] for k in _RELATIONS if k in row}
    return _digest([{k: row[k] for k in _FIELDS}, quotes, notes, links])


def pin_record(row, original, required_positions=()):
    """传入审核时的获准原件并保留阅读顺序。跨页等额外依赖位置由宿主登记。"""
    info, parts, index = _document(original)
    primary = _check_quotes(row, info, parts)
    # 消息号是审核批次内的临时序号。日后允许改变获准片段的顺序，按位置和摘要复验。
    ids = {m["位置"]: m["消息号"] for m in original.current}
    if any("消息号" in ref and ref["消息号"] != ids[ref["位置"]] for ref in row["原话依据"]):
        raise ValueError("引文消息号与原件位置不符")
    if not _text(row.get("编号")) or not _version(row.get("版本")):
        raise ValueError("待绑定条目需有编号和版本")
    if not isinstance(required_positions, (tuple, list, set, frozenset)) or not all(map(_text, required_positions)):
        raise ValueError("附注位置须为集合或列表")
    required = (set(required_positions) - primary) | _paired(primary, index)
    if not required <= parts.keys():
        raise ValueError("无法绑定未提供的原件位置")
    pinned = deepcopy(row)
    quotes = {p: _digest(parts[p]) for p in sorted(primary)}
    notes = {p: _digest(parts[p]) for p in sorted(required)}
    pinned["原件绑定"] = {"记录摘要": _record_digest(row, quotes, notes), "引文": quotes, "附注": notes}
    return pinned


def _check_record(row, documents):
    """返回是否仍能展示当前原话、是否缺少必要的附注。"""
    pinned = "原件绑定" in row
    if not pinned and (documents is None or "材料编号" not in row["来源"]):
        # 未启用原件核查的旧试验以及非文档记录沿用既有条目授权。
        return True, False
    if not pinned:
        # 不能用今天的摘句补造历史绑定。即使摘句吻合，前后文或附注可能已改。
        return False, True
    doc = (documents or {}).get(row["来源"].get("材料编号"))
    if not doc:
        return False, True
    info, parts, index = doc
    try:
        primary = _check_quotes(row, info, parts)
        notes = _paired(primary, index)
        binding = row["原件绑定"]
        if (not isinstance(binding, dict) or set(binding) != {"记录摘要", "引文", "附注"}
                or not isinstance(binding["附注"], dict)
                or binding["引文"] != {p: _digest(parts[p]) for p in primary}
                or binding["记录摘要"] != _record_digest(row, binding["引文"], binding["附注"])):
            return False, True
        required = binding["附注"]
        gap = (not notes <= required.keys()
               or any(p not in parts or _digest(parts[p]) != digest for p, digest in required.items()))
        return True, gap
    except (ValueError, TypeError, KeyError):
        return False, True


def review_versions(rows, current_sources=None):
    """由 _visible 调用。先筛过期原件，再沿真实引用反向标记，联读方向与依赖方向分开。"""
    documents = None
    if current_sources is not None:
        documents = {}
        sources = current_sources.values() if isinstance(current_sources, dict) else current_sources
        for source in sources:
            document = _document(source)
            key = document[0]["材料编号"]
            # 同一材料同时交来多份快照时不猜哪一份是当前版。
            documents[key] = None if key in documents else document

    pool = _Pool()
    refs_by_key = {}
    for row in _eligible(rows):
        if row is None:
            pool.version_gap = True
            continue
        show, gap = _check_record(row, documents)
        if not show:
            pool.version_gap = True
            continue
        key = row["编号"]
        pool[key] = deepcopy({k: row[k] for k in _FIELDS})
        refs_by_key[key] = row
        if gap or row.get("需补查"):
            pool[key]["需补查"] = True

    reverse = defaultdict(set)
    remaining = Counter()
    neighbors = defaultdict(dict)
    for key, row in refs_by_key.items():
        for kind in _RELATIONS:
            refs = row.get(kind, [])
            if not isinstance(refs, list):
                pool[key]["需补查"] = True
                continue
            for ref in refs:
                target = ref.get("编号") if isinstance(ref, dict) else None
                if (not _text(target) or set(ref) != {"编号", "版本"} or target not in pool
                        or type(ref.get("版本")) is not type(pool[target]["版本"])
                        or ref["版本"] != pool[target]["版本"]):
                    pool[key]["需补查"] = True
                    continue
                if target == key:
                    pool[key].update(需补查=True, 处理="挂起")
                    continue
                if key in reverse[target]:
                    continue
                reverse[target].add(key)
                remaining[key] += 1
                neighbors[key][target] = neighbors[target][key] = None
    for key, related in neighbors.items():
        pool[key]["需联读"] = list(related)

    # 按上游先于下游的顺序检查，每条已登记的依赖只处理一次。
    queue = deque(k for k in pool if not remaining[k])
    while queue:
        key = queue.popleft()
        row = pool[key]
        original = refs_by_key[key]
        if row.get("需补查") and (documents is not None or "原件绑定" in original or "依赖" in original):
            row["处理"] = "挂起"
        for dependent in reverse[key]:
            if row.get("需补查"):
                pool[dependent]["需补查"] = True
                if row.get("处理") == "挂起":
                    pool[dependent]["处理"] = "挂起"
            remaining[dependent] -= 1
            if not remaining[dependent]:
                queue.append(dependent)
    # 拓扑排序剩下的只有闭环及其下游，不能让循环引用彼此放行。
    for key, count in remaining.items():
        if count:
            pool[key].update(需补查=True, 处理="挂起")
    if any(row.get("处理") == "挂起" for row in pool.values()):
        pool.version_gap = True
    return pool
