"""Process-configured chat transport and project-local, content-free counters."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
from threading import Lock, RLock
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
import urllib.request


MODEL = "deepseek-flash"
_NATIVE_URL = "https://api.deepseek.com/chat/completions"
_TOKENS = ("prompt_tokens", "completion_tokens", "total_tokens")
_MAX_BYTES = 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _ModelMismatch(Exception):
    pass


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    url: str
    prices: tuple | None = None

    @classmethod
    def from_env(cls):
        # Never inherit another application's API key, base URL or model.
        provider = os.getenv("ONTOVINE_MODEL_PROVIDER", "deepseek")
        name = os.getenv("ONTOVINE_MODEL_NAME", "")
        url = os.getenv("ONTOVINE_MODEL_URL", "")
        if provider == "deepseek":
            if name not in ("", MODEL) or url not in ("", _NATIVE_URL):
                raise ValueError("DeepSeek 使用固定模型和地址。请检查服务端模型配置。")
            name, url = MODEL, _NATIVE_URL
        elif provider in ("compatible", "local"):
            if (not re.fullmatch(r"[\w][\w./:@+-]{0,159}", name)
                    or name.lower().startswith("sk-")):
                raise ValueError("请配置有效的 ONTOVINE_MODEL_NAME。")
            # Only the administrator can set a complete endpoint. No fallback URL.
            try:
                parsed = urlsplit(url)
                valid = (url.isascii() and bool(parsed.hostname) and parsed.username is None and
                         parsed.port != 0 and not parsed.query and not parsed.fragment and
                         parsed.path.endswith("/chat/completions") and
                         not re.search(r"[\s\\\x00-\x1f\x7f?#]", url))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("请配置完整的模型地址，不允许凭据、查询参数或片段。")
            if provider == "local":
                if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "::1"):
                    raise ValueError("本机模型仅允许地址 127.0.0.1 或 [::1]。")
            elif parsed.scheme != "https":
                raise ValueError("兼容模型服务必须使用 HTTPS。")
        else:
            raise ValueError("未知的 ONTOVINE_MODEL_PROVIDER，未启用模型。")
        prices = tuple(os.getenv(f"ONTOVINE_{kind}_PRICE_PER_MILLION") for kind in ("INPUT", "OUTPUT"))
        if any(x is not None for x in prices):
            try:
                prices = tuple(float(x) for x in prices)
                if not all(math.isfinite(x) and 0 <= x <= 1e9 for x in prices):
                    raise ValueError()
            except (TypeError, ValueError):
                raise ValueError("输入、输出每百万 token 价格须同时设置为非负数。") from None
        else:
            prices = None
        return cls(provider, name, url, prices)

    def public(self):
        return dict(provider=self.provider, model=self.model, host=urlsplit(self.url).netloc,
                    requires_key=self.provider != "local")


@dataclass(frozen=True, eq=False)
class Connection:
    config: ModelConfig
    key: str = field(repr=False)

    def __post_init__(self):
        if self.config.provider == "local" and self.key:
            raise ValueError("本机模型不接受远程凭据。")


def authorize(check):
    if check is not None and check() is False:
        raise PermissionError("项目授权已变化。")


def _summary(counters):
    keys = ("calls", "attempts", "failures", "retries", "usage_count", *_TOKENS)
    data = {k: counters[k] for k in keys}
    data["elapsed_ms"] = round(counters["elapsed_ms"], 2)
    data["estimated_cost"] = (round(counters["cost"], 9)
                              if counters["priced"] and counters["priced"] == counters["attempts"]
                              else None)
    return data


class ProjectRuntime:
    """Shared only by live sessions targeting the same database path."""
    def __init__(self):
        self.writer = RLock()
        self.revision = 0
        self.hierarchy_job = Lock()
        self.lock = Lock()
        self.stages = defaultdict(Counter)
        self.errors = Counter()

    @contextmanager
    def measure(self, stage, grant, guard):
        call = Call(grant, guard)
        start = perf_counter()
        try:
            yield call
        except Exception as exc:
            call.stats["failures"] += 1
            if isinstance(exc, PermissionError):
                call.errors["authorization"] += 1
            elif not call.errors:
                call.errors["adapter"] += 1
            raise
        finally:
            call.stats.update(calls=1, elapsed_ms=(perf_counter()-start)*1000)
            with self.lock:
                self.stages[stage].update(call.stats)
                self.errors.update(call.errors)

    def snapshot(self):
        with self.lock:
            total = Counter()
            for counts in self.stages.values():
                total.update(counts)
            return dict(total=_summary(total), errors=dict(self.errors),
                        stages={stage: _summary(c) for stage, c in self.stages.items()})


_projects = {}
_projects_lock = Lock()


def project_runtime(path):
    key = Path(path).resolve()
    with _projects_lock:
        if key not in _projects:
            _projects[key] = ProjectRuntime()
        return _projects[key]


class Call:
    """One logical request. A retry is limited to malformed dialogue output."""
    def __init__(self, grant, guard):
        self.grant, self.guard = grant, guard
        self.stats, self.errors = Counter(), Counter()

    def _usage(self, data):
        raw = data.get("usage")
        if not isinstance(raw, dict) or not all(type(raw.get(k)) is int and 0 <= raw[k] < 10**12
                                                 for k in _TOKENS):
            return {}
        usage = {k: raw[k] for k in _TOKENS}
        self.stats.update(usage)
        self.stats["usage_count"] += 1
        prices = self.grant.config.prices
        if prices is not None:
            self.stats["priced"] += 1
            self.stats["cost"] += (usage["prompt_tokens"] * prices[0] +
                                   usage["completion_tokens"] * prices[1]) / 1e6
        return usage

    def complete(self, system, content, rec, *, dialogue=False):
        cfg = self.grant.config
        body = dict(model=cfg.model, temperature=0, max_tokens=850 if dialogue else 6000,
                    messages=[dict(role="system", content=system),
                              dict(role="user", content=json.dumps(content, ensure_ascii=False))])
        if cfg.provider == "deepseek":
            body["thinking"] = {"type": "disabled"}
        if cfg.provider != "local":
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.grant.key:
            headers["Authorization"] = "Bearer " + self.grant.key
        req = urllib.request.Request(cfg.url, json.dumps(body).encode(), headers)
        handlers = [NoRedirect()]
        if cfg.provider == "local":
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        for attempt in range(2 if dialogue else 1):
            self.guard()
            self.stats["attempts"] += 1
            self.stats["retries"] += attempt
            try:
                with opener.open(req, timeout=50 if dialogue else 60) as response:
                    raw = response.read(_MAX_BYTES + 1)
            except HTTPError as exc:
                self.errors["rate_limit" if exc.code == 429 else f"http_{exc.code // 100}xx"] += 1
                exc.close()
                raise ValueError(f"模型请求未成功，HTTP {exc.code}。") from None
            except (OSError, URLError, HTTPException) as exc:
                self.errors["timeout" if isinstance(getattr(exc, "reason", exc), TimeoutError)
                            else "connection"] += 1
                raise ValueError("模型服务暂时无法连接，未写入候选。") from None
            self.guard()
            try:
                if len(raw) > _MAX_BYTES:
                    raise ValueError()
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError()
                actual = data.get("model")
                if actual != cfg.model and not (cfg.provider == "deepseek" and actual in
                                                ("deepseek-v4.1-flash", "deepseek-v4.1-flash-1214")):
                    self.errors["model_mismatch"] += 1
                    raise _ModelMismatch()
                usage = self._usage(data)
                choice = data["choices"][0]
                text = choice["message"]["content"]
                if (not isinstance(text, str) or not text.strip() or
                        choice.get("finish_reason", "stop" if dialogue else None) != "stop"):
                    raise ValueError()
                result = json.loads(text)
                if not isinstance(result, dict):
                    raise ValueError()
                if dialogue:
                    return result, actual, usage
                if usage:
                    rec.usage(usage)
                return text
            except _ModelMismatch:
                raise ValueError("模型标识不符，已停止处理。") from None
            except (ValueError, TypeError, IndexError, KeyError, AttributeError, RecursionError):
                self.errors["invalid_response"] += 1
                if dialogue and rec:
                    rec.event("local.model_response_invalid", attempt=attempt+1, retry=not attempt)
                if not dialogue or attempt:
                    raise ValueError("未收到完整的结构化结果，未写入候选。") from None
