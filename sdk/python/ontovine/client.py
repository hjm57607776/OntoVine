"""本机知藤项目的只读客户端。所有身份参数由可信宿主提供。"""
from base64 import b64encode
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
import re


class OntoVineError(Exception):
    """接口不可用、权限变化、项目不匹配或数据不再有效。"""


def _bounded(value, upper, field):
    if type(value) is not int or not 1 <= value <= upper:
        raise ValueError(f"{field}须为 1 至 {upper} 的整数。")
    return value


def _identifier(value, pattern, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"{field}格式不正确。")
    return value


def _pick(obj, fields):
    return {k: obj[k] for k in fields if k in obj}


def _approved(item):
    return (item.get("status") == "approved" and item.get("approved_at")
            and item.get("kind") in {"run", "comparison", "citation"}
            and all(n["status"] == "available" for n in item.get("nodes", [])))


_SUMMARY = ("id", "batch", "kind", "status", "method", "parents", "values",
            "approved_at", "question", "answer", "citation_key")
_BODY_LIMIT = 16 * 1024 * 1024


class Client:
    """只访问本机指定项目。不跟随重定向，不使用 HTTP 代理，不缓存项目内容。"""

    def __init__(self, *, port: int, project: str, user: str, password: str):
        self._port = _bounded(port, 65535, "服务端口")
        name = r"[a-z0-9][a-z0-9_-]{0,47}"
        self._project = _identifier(project, name, "项目编号")
        self._user = _identifier(user, name, "账号")
        if not isinstance(password, str) or not 1 <= len(password) <= 256 or not password.strip():
            raise ValueError("请配置本机项目口令。")
        self._authorization = "Basic " + b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
        self._identity()

    @classmethod
    def from_env(cls):
        """从受信任的启动环境读取固定端口、项目、账号和口令。"""
        port = _identifier(os.environ.get("ONTOVINE_PORT"), r"[0-9]{1,5}", "服务端口")
        return cls(port=int(port), project=os.environ.get("ONTOVINE_PROJECT"),
                   user=os.environ.get("ONTOVINE_USER"), password=os.environ.get("ONTOVINE_PASSWORD"))

    def _request(self, endpoint, data=None, token=None):
        headers = {"Authorization": self._authorization, "Origin": f"http://127.0.0.1:{self._port}"}
        body = None
        if data is not None:
            headers.update({"Content-Type": "application/json", "X-Local-Key": token})
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            # 固定数字回环地址和内部常量路径，拒绝代理、重定向和任意来源 URL。
            with closing(HTTPConnection("127.0.0.1", self._port, timeout=30)) as conn:
                conn.request("POST" if body else "GET", "/api/" + endpoint, body, headers)
                with conn.getresponse() as response:
                    if response.status in (401, 403):
                        raise OntoVineError("项目认证失败或授权已变化。")
                    if response.status != 200 or response.headers.get_content_type() != "application/json":
                        raise OntoVineError(f"本次查阅不可用（HTTP {response.status}）。")
                    raw = response.read(_BODY_LIMIT + 1)
                    if len(raw) > _BODY_LIMIT:
                        raise OntoVineError("响应过大，请在工作台核对。")
                    result = json.loads(raw)
            if not isinstance(result, dict) or "error" in result:
                raise OntoVineError("项目响应无效。")
            return result
        except (OSError, HTTPException, ValueError):
            # 不回显服务端原文、请求头、凭据或响应片段。
            raise OntoVineError("本机知藤服务不可用或响应无效。") from None

    def _identity(self):
        identity = self._request("identity")
        token = identity.get("token")
        if (identity.get("project") != self._project or identity.get("user") != self._user
                or identity.get("role") not in ("member", "newcomer", "visitor")
                or not isinstance(token, str) or not re.fullmatch("[0-9a-f]{48}", token)):
            raise OntoVineError("服务与指定项目或账号不匹配。请确认已启动项目模式。")
        return identity["role"], token

    def _read(self, endpoint, data, roles):
        role, token = self._identity()
        if role not in roles:
            raise OntoVineError("当前角色无权查阅该类数据。")
        return self._request(endpoint, data, token)

    def ask(self, question: str, limit: int = 6) -> dict:
        """查阅当前团队已核判断和引文。关闭在线选材、解读和反馈跟踪。"""
        if not isinstance(question, str) or not question.strip() or len(question) > 1400:
            raise ValueError("问题须为 1 至 1400 字。")
        response = self._read("memory/ask", dict(space="team", question=question.strip(),
                              mode="hybrid", limit=_bounded(limit, 20, "条数"),
                              select=False, interpret=False, track=False), ("member", "newcomer"))
        # 不返回候选池、未审核原文、历史标记中的内容或图中未采用的材料。
        if response.get("stale") or response.get("status") == "pending_review":
            return dict(status="pending_review", answer="相关材料需复核，请在工作台确认。", citations=[])
        return _pick(response, ("status", "answer", "citations", "mode", "notice", "notices", "truncated"))

    def calculations(self, limit: int = 20) -> dict:
        """列出当前已核且有效的复算、比较和数值引用，按最新创建顺序返回。"""
        _bounded(limit, 100, "条数")
        page = self._read("calculations/state", {}, ("member",))
        items = [_pick(r, _SUMMARY) for r in page["records"] if _approved(r)]
        return dict(records=items[:limit], truncated=len(items) > limit)

    def calculation(self, record_id: str) -> dict:
        """按记录编号查阅有效的已核结果、实际输入依赖和出处。"""
        _identifier(record_id, r"[RDQ][0-9a-f]{24}", "记录编号")
        item = self._read("calculations/detail", {"id": record_id}, ("member",))
        if item.get("id") != record_id or not _approved(item):
            raise OntoVineError("本条记录尚未核准或已暂停、失效。")
        return dict(_pick(item, (*_SUMMARY, "nodes", "peaks")),
                    sources=[s for s in item["sources"] if s.get("valid") is True])

    def excerpt(self, code: str, version: int, first: int, last: int) -> dict:
        """只取指定原件版本的连续行，行号从 1 起、含两端，单次至多 100 行。"""
        _identifier(code, r"[a-zA-Z0-9_-]{1,128}", "原件编号")
        _bounded(version, 2**31-1, "版本")
        _bounded(first, 2**31-1, "起始行")
        _bounded(last, 2**31-1, "结束行")
        if not 1 <= last - first + 1 <= 100:
            raise ValueError("一次只能读取连续的 1 至 100 行。")
        doc = self._read("original", dict(code=code, version=version), ("member", "newcomer", "visitor"))
        source, lines = doc["source"], doc["lines"]
        if source["code"] != code or source["version"] != version or last > len(lines):
            raise OntoVineError("原件编号、版本或行号不匹配。")
        return dict(code=code, version=version, sha256=source["sha256"],
                    first=first, last=last, lines=lines[first-1:last])
