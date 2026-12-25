"""单次工作流的输入快照。核对本机可见的变更，不取代宿主业务授权。"""
from copy import deepcopy
from threading import Event

from .analyzer import _Source


def _same(a, b):
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    if isinstance(a, _Source):
        return _same(vars(a), vars(b))
    if isinstance(a, dict):
        return (len(a) == len(b) and
                all(k in b and _same(v, b[k]) for k, v in a.items()))
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _retain(v):
    # 迭代器只能读取一次。可变容器则保留引用，以便发现移除、替换和撤权。
    return v if v is None or isinstance(v, (dict, list, tuple)) else tuple(v)


class InputSnapshot:
    def __init__(self, sources, records, docs):
        self.live = (sources, _retain(records), _retain(docs))
        self.frozen = deepcopy(self.live)
        self.revoked = Event()

    def changed(self):
        if not self.revoked.is_set():
            try:
                if not _same(self.live, self.frozen):
                    self.revoked.set()
            except Exception:
                # 并行修改引发的比较错误也不能当作核验通过。
                self.revoked.set()
        return self.revoked.is_set()

    def guard(self, callback):
        if callback is None:
            return None

        def checked(*args, **kwargs):
            if self.changed():
                raise RuntimeError("输入快照已失效")
            answer = callback(*args, **kwargs)
            if self.changed():
                raise RuntimeError("输入快照已失效")
            return answer
        return checked
