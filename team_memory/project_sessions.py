"""Process-local sessions for one shared project. Never persist login secrets."""
from collections import defaultdict, deque
from http.cookies import SimpleCookie, CookieError
from ipaddress import IPv4Address
import re
import secrets
import sqlite3
import ssl
import threading
import time

from team_memory.projects import _id


def listener_config(bind, host, cert, key):
    """Return the advertised host and optional TLS context, before binding a socket."""
    bind = str(IPv4Address(bind))
    if not any(x is not None for x in (host, cert, key)):
        if bind != "127.0.0.1":
            raise ValueError("非本机监听必须显式配置对外主机名、TLS 证书和私钥。")
        return bind, None
    if (not host or len(host) > 253 or not cert or not key
            or not all(re.fullmatch("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", p)
                       for p in host.split(".")) or host == "0.0.0.0"):
        raise ValueError("请同时指定 --public-host（不含协议或端口）、--tls-cert 和 --tls-key。")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return host.lower(), context


class TooManyLogins(Exception):
    pass


class ProjectSessions:
    """An opaque cookie per browser login, separate contexts for explicit Basic clients."""
    def __init__(self, store, project, workspace, *, ttl, port, tls):
        if type(ttl) is not int or not 1 <= ttl <= 86400:
            raise ValueError("会话时限应为 1 至 86400 秒。")
        self.store, self.project, self.workspace = store, project, workspace
        self.ttl, self.tls = ttl, tls
        self.name = ("__Host-" if tls else "") + f"ov_{project}_{port}"
        self._sessions = {}
        self._lock = threading.RLock()
        self._basic = [threading.Lock() for _ in range(16)]
        self._failures = defaultdict(deque)
        self._workers = set()
        self._sweep = 0

    def cookie(self, value, *, binding=False):
        name = self.name + ("_oidc" if binding else "")
        age = (300 if binding else self.ttl) if value else 0
        return (f"{name}={value}; Max-Age={age}; Path=/; HttpOnly; SameSite=Lax"
                + ("; Secure" if self.tls else ""))

    def read_cookie(self, header, *, binding=False):
        name = self.name + ("_oidc" if binding else "")
        try:
            cookies = SimpleCookie(header)
        except CookieError:
            return ""
        return cookies[name].value if name in cookies else ""

    def check_limit(self, peer):
        with self._lock:
            attempts = self._failures.get(peer)
            if attempts and len(attempts) >= 12 and attempts[0] > time.monotonic() - 60:
                raise TooManyLogins()

    def failed(self, peer):
        with self._lock:
            attempts = self._failures[peer]
            attempts.append(time.monotonic())
            if len(attempts) > 12:
                attempts.popleft()

    def _issue(self, key, session, *, previous=None):
        if session.store is not self.store or session.project != self.project:
            raise PermissionError()
        session.expire_after(self.ttl)
        session.check()
        with self._lock:
            if len(self._sessions) >= 128 and previous not in self._sessions:
                raise TooManyLogins()
            scope = self.workspace(session)
            scope.start_project()
            with session.operation("login", {}):
                self._sessions[key] = scope
            if previous:
                self.drop(previous)
            return scope

    def browser_login(self, session, previous):
        key = secrets.token_hex(32)
        # Never let an untrusted cookie value name an SDK session.
        previous = self.browser_key(previous)
        scope = self._issue(key, session, previous=previous)
        return key, scope

    @staticmethod
    def browser_key(value):
        return value if re.fullmatch("[0-9a-f]{64}", value) else ""

    def browser(self, value):
        key = self.browser_key(value)
        return key, self._get(key)

    def basic(self, user, password, *, allow_login):
        key = "basic:" + _id(user)
        with self._basic[hash(key) % len(self._basic)]:
            try:
                scope = self._get(key)
            except KeyError:
                if not allow_login:
                    raise PermissionError() from None
                session = self.store.authenticate(self.project, user, password)
                return key, self._issue(key, session)
            scope.session.login(user, password)
            return key, scope

    def _get(self, key):
        with self._lock:
            scope = self._sessions[key]
        try:
            scope.session.check()
        except (OSError, sqlite3.Error, ValueError):
            self.drop(key, scope)
            raise PermissionError() from None
        return scope

    def stop(self, scope):
        """Interrupt workers immediately. Only shutdown waits for slow requests."""
        scope.session.close()
        worker = scope.memory.maintenance.stop()
        if scope.dialogue is not None:
            with scope.dialogue.lock:
                scope.dialogue.connection = None
                scope.dialogue.sessions.clear()
        if worker:
            with self._lock:
                self._workers.add(worker)

    def drop(self, key, expected=None):
        with self._lock:
            if key not in self._sessions or (expected and self._sessions[key] is not expected):
                return
            scope = self._sessions.pop(key)
        self.stop(scope)

    def sweep(self):
        now = time.monotonic()
        if self._sweep > now:
            return
        self._sweep = now + min(self.ttl, 30)
        with self._lock:
            current = list(self._sessions)
            self._workers = {worker for worker in self._workers if worker.is_alive()}
            for peer, attempts in list(self._failures.items()):
                if not attempts or attempts[-1] <= now - 60:
                    del self._failures[peer]
        for key in current:
            try:
                self._get(key)
            except (KeyError, PermissionError):
                pass

    def shutdown(self):
        # HTTP threads have already drained at this point.
        for key in list(self._sessions):
            self.drop(key)
        for worker in self._workers:
            if worker is not threading.current_thread():
                worker.join()
