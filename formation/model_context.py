"""只缩减 04/06/07 模型能看见的重复元数据，不压缩原话或改动内部快照。"""
from copy import deepcopy
import json
import re
from threading import Lock

_ROLES = ("限制", "解释", "转述", "支持", "待核原话")


def _project(row):
    # 仅对内部生成的候选标识作处理。持久记录的版本不能缩写。
    if (re.fullmatch(r"A[1-9][0-9]*", str(row.get("编号", ""))) and
            re.fullmatch(r"候选:[a-f0-9]{64}", str(row.get("版本", "")))):
        # 同次请求中编号唯一。模型只回编号，宿主按原件、版本和摘要复验。
        row.pop("版本")
        row.pop("批次序号", None)
        row.pop("序号", None)
    refs = row.get("原话依据", [])
    source = row.get("来源")
    if (isinstance(source, dict) and set(source) == {"材料编号", "版本"}
            and refs and all(type(q.get(k)) is type(v) and q.get(k) == v
                             for q in refs for k, v in source.items())):
        row.pop("来源")
    for q in refs:
        if q.get("来源类型") == "原件" and q.get("发言人") == "原件":
            q.pop("发言人")
        if q.get("相邻消息号") == []:
            q.pop("相邻消息号")
    for role in _ROLES:
        children = row.get(role)
        if children == []:
            row.pop(role)
        elif isinstance(children, list):
            for child in children:
                if isinstance(child, dict) and "完整陈述" in child:
                    _project(child)


def projected(stage, payload):
    """返回独立副本。提取、质检、本体映射及主控规划沿用已有输入。"""
    view = deepcopy(payload)
    if stage == "04":
        for key in ("旧记录", "新记录"):
            _project(view[key])
    elif stage == "06":
        # 旧记录整行原样保留，旧库版本与临时候选必须区分。
        for row in view["原子"]:
            _project(row)
    elif stage == "07":
        for row in view["结论"]:
            _project(row)
    return view


def _size(payload):
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf8"))


class RequestViews:
    """仅计有效载荷的 UTF-8 字节，不能据此估计 API 账单或 token。"""
    def __init__(self, enabled=False):
        if type(enabled) is not bool:
            raise ValueError("compact_context 仅接受布尔值")
        self.enabled = enabled
        self.stats = {}
        self.lock = Lock()

    def wrap(self, stage, callback):
        if callback is None or not self.enabled:
            return callback

        def send(system, payload):
            view = projected(stage, payload)
            before, after = _size(payload), _size(view)
            with self.lock:
                info = self.stats.setdefault(stage, {"请求": 0, "原字节": 0, "发送字节": 0})
                info["请求"] += 1
                info["原字节"] += before
                info["发送字节"] += after
            return callback(system, view)
        return send
