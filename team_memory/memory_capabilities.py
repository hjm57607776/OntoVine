"""第五阶段的任务授权判断。仅供宿主对本轮 MemoryHub 问答结果调用。

role、authorized 和 scope_id 由服务端按当前身份、任务和适用条件确定。浏览器、
模型输出、旧答复和其他成员的结果都不能充当授权。每次使用之前先由 MemoryHub
按当前权限、原件版本和暂停事件重新选取证据。这里只判断能否操作，不执行操作。
"""
import re

from team_memory.memory_answer import _COMPARE, _FACTOR, _specified
from team_memory.memory_recall import split_question


TASKS = ("qa", "calculation", "research")
ACTIONS = ("read", "advise", "execute")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _evidence(result):
    """检查给出主判断的每一条引用，拒绝单有检索命中、缺原话或版本混用的结果。"""
    if not isinstance(result, dict) or result.get("status") not in ("answered", "clarify"):
        return []
    ids, refs = result.get("used_ids"), result.get("citations")
    if not (isinstance(ids, list) and ids and all(map(_text, ids)) and len(ids) == len(set(ids))
            and isinstance(refs, list) and refs and _text(result.get("answer"))):
        return []
    claims, versions, sources = set(), {}, {}
    for n, ref in enumerate(refs, 1):
        if (not isinstance(ref, dict) or type(ref.get("n")) is not int or ref["n"] != n
                or ref.get("kind") not in ("claim", "limit", "explanation")
                or ref.get("id") not in ids or not all(_text(ref.get(k)) for k in
                                                     ("材料编号", "位置", "摘句", "claim"))):
            return []
        key, version = ref["id"], ref.get("version")
        material, revision = ref["材料编号"], ref.get("版本")
        if (type(version) is not int or version < 1 or versions.setdefault(key, version) != version
                or not (_text(revision) or type(revision) is int and revision > 0)
                or sources.setdefault(material, revision) != revision):
            return []
        if ref["kind"] == "claim":
            claims.add(key)
    return ids.copy() if claims == set(ids) else []


def matched_scope(question, result):
    """在数值主句中找问题明示的唯一适用条件，无法唯一定位就留空。

    该辅助函数不推断实际工况，也不批准操作。宿主有独立核实的工况记录时可直接
    提供对应主判断的 scope_id。对照多组条件、只报一个编号均不能自行选中分支。
    """
    if (not _text(question) or not _evidence(result) or result["status"] != "answered"
            or result.get("truncated", False) is not False or len(split_question(question)) != 1
            or _COMPARE.search(question) or re.search(r"不是|并非|不符合|不满足|不适用|排除|不含", question)):
        return None
    hits = {ref["id"] for ref in result["citations"] if ref["kind"] == "claim"
            and (match := _FACTOR.match(ref["claim"])) and _specified(match[1], question)}
    return next(iter(hits)) if len(hits) == 1 else None


def assess(role, task, action, result, *, authorized=False, scope_id=None):
    """按任务分开检查查阅、建议、执行。authorized 仅表示宿主对本次建议的明确授权。"""
    def decision(code, reason, ids=()):
        return dict(allowed=bool(ids), reason=reason, code=code, executed=False, used_ids=list(ids))

    if task not in TASKS or action not in ACTIONS or role not in ("member", "newcomer", "visitor"):
        return decision("invalid_request", "未识别的角色、任务或操作。")
    if action == "execute":
        return decision("executor_unavailable", "本原型未接入求解器，没有提交或运行仿真。")
    if role == "visitor":
        return decision("role_forbidden", "访客仅可查阅公开资料，无权使用团队记忆。")
    if action == "advise":
        if role != "member":
            return decision("role_forbidden", "当前角色只能查阅获准依据，不能据此提出操作建议。")
        if authorized is not True:
            return decision("authorization_required", "需要宿主对本次任务单独批准提出建议。")
    ids = _evidence(result)
    if not ids:
        return decision("no_evidence", "本轮没有可核对的完整引用。")
    partial = result["status"] != "answered" or result.get("truncated", False) is not False
    if action == "read":
        if partial:
            return decision("reference_only", "可以查阅现有依据，尚需补齐条件或材料。", ids)
        return decision("read_allowed", "可以查阅本轮获准的判断和出处。", ids)
    if partial:
        return decision("incomplete_evidence", "适用条件或依据尚未齐全，目前只能查阅。")
    if task == "calculation":
        if not _text(scope_id) or scope_id not in ids:
            return decision("scope_required", "请先核对本次工况与哪条有依据的判断相符。")
        ids = [scope_id]
    return decision("advice_allowed", "可以在已核对的范围内提出建议，未执行任何操作。", ids)
