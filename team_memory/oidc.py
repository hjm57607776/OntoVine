"""Optional OpenID Connect identity. Projects and roles stay under local administration."""
from base64 import b64encode, urlsafe_b64encode
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import ssl
from threading import Lock
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote_plus, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from team_memory.projects import _admin, _id

_LINKS = """CREATE TABLE IF NOT EXISTS oidc_links(
    issuer TEXT NOT NULL, subject TEXT NOT NULL, user TEXT NOT NULL REFERENCES accounts(user),
    epoch TEXT NOT NULL, PRIMARY KEY (issuer, subject), UNIQUE (issuer, user))"""
_DENIED = "统一登录未完成，请检查身份绑定和项目授权后重新登录。"
_CALLBACK = "/auth/oidc/callback"
_TTL = 300


def _url(url, *, origin=False):
    if not isinstance(url, str) or not re.fullmatch(r"[\x21-\x7e]{1,2048}", url):
        raise ValueError("请指定完整地址。")
    u = urlsplit(url)
    local = origin and u.scheme == "http" and u.hostname in ("127.0.0.1", "::1")
    if ((u.scheme != "https" and not local) or not u.hostname or u.port == 0
            or u.username is not None or re.search(r"[\\?#]", url) or (origin and u.path)):
        raise ValueError("统一身份地址需为 HTTPS，不允许凭据、查询参数或片段。")
    return url


def _subject(subject):
    if not isinstance(subject, str) or not re.fullmatch(r"[\x21-\x7e]{1,255}", subject):
        raise ValueError("请填写身份提供方给此应用分配的稳定 subject 标识。")
    return subject


def link(store, issuer, subject, user):
    """Explicit one-to-one mapping for each issuer. There is no just-in-time provisioning."""
    args = (_url(issuer), _subject(subject), _id(user), secrets.token_hex(16))
    with store._db() as db:
        db.execute(_LINKS)
        try:
            db.execute("INSERT INTO oidc_links VALUES(?,?,?,?)", args)
        except sqlite3.IntegrityError:
            raise ValueError("本机账号不存在，或该身份或账号已有绑定。请先核对。") from None
        _admin(db, "oidc-link", user=user)


def unlink(store, issuer, subject):
    with store._db() as db:
        db.execute(_LINKS)
        row = db.execute("DELETE FROM oidc_links WHERE issuer=? AND subject=? RETURNING user",
                         (_url(issuer), _subject(subject))).fetchone()
        if row is None:
            raise ValueError("未找到该身份绑定。")
        _admin(db, "oidc-unlink", user=row["user"])


def bindings(store, issuer):
    with store._db() as db:
        db.execute(_LINKS)
        return [dict(r) for r in db.execute(
            "SELECT subject, user FROM oidc_links WHERE issuer=? ORDER BY user", (_url(issuer),))]


def _mapping(store, issuer, subject):
    with store._db() as db:
        row = db.execute("SELECT user,epoch FROM oidc_links WHERE issuer=? AND subject=?",
                         (issuer, subject)).fetchone()
    if not row:
        raise PermissionError(_DENIED)
    return tuple(row)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@dataclass(frozen=True, repr=False)
class _Flow:
    binding: str
    nonce: str
    verifier: str
    deadline: float
    token_endpoint: str
    jwks_uri: str


def _json(data):
    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError()
        return result
    return json.loads(data, object_pairs_hook=unique)


class OIDC:
    """One trusted issuer per project service. Only public metadata is read before login."""

    @classmethod
    def from_env(cls, store, origin):
        return cls(store, origin, os.environ.get("ONTOVINE_OIDC_ISSUER"),
                   os.environ.get("ONTOVINE_OIDC_CLIENT_ID"),
                   os.environ.get("ONTOVINE_OIDC_CLIENT_SECRET", ""),
                   os.environ.get("ONTOVINE_OIDC_CA_FILE"))

    def __init__(self, store, origin, issuer, client_id, secret="", cafile=None):
        self.store = store
        self.callback = _url(origin, origin=True) + _CALLBACK
        self.issuer = _url(issuer)
        if (not isinstance(client_id, str) or not re.fullmatch(r"[\x21-\x7e]{1,512}", client_id)
                or not isinstance(secret, str) or not re.fullmatch(r"[\x21-\x7e]{0,2048}", secret)):
            raise ValueError("请检查统一登录客户端配置。")
        try:
            import jwt
            from jwt.algorithms import RSAAlgorithm
        except ImportError:
            raise ValueError("启用统一登录前请安装 requirements-sso.txt。") from None
        self._jwt, self._rsa = jwt, RSAAlgorithm
        self.client_id, self._secret = client_id, secret
        self._context = ssl.create_default_context(cafile=cafile)
        self._lock = Lock()
        self._pending = {}
        with store._db() as db:
            db.execute(_LINKS)

    def _fetch(self, url, form=None):
        req = Request(_url(url), headers={"Accept": "application/json"})
        if form is not None:
            if self._secret:
                pair = quote_plus(self.client_id) + ":" + quote_plus(self._secret)
                req.add_header("Authorization", "Basic " + b64encode(pair.encode()).decode())
            else:
                form["client_id"] = self.client_id
            req.data = urlencode(form).encode("ascii")
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        opener = build_opener(ProxyHandler({}), _NoRedirect(), HTTPSHandler(context=self._context))
        try:
            with opener.open(req, timeout=8) as resp:
                raw = resp.read(1024 * 1024 + 1)
                if resp.status != 200 or len(raw) > 1024 * 1024:
                    raise ValueError()
        except HTTPError as error:
            error.close()
            raise ValueError() from None
        obj = _json(raw)
        if not isinstance(obj, dict) or "error" in obj:
            raise ValueError()
        return obj

    def begin(self):
        try:
            meta = self._fetch(self.issuer.rstrip("/") + "/.well-known/openid-configuration")
            if meta["issuer"] != self.issuer or "S256" not in meta.get("code_challenge_methods_supported", ["S256"]):
                raise ValueError()
            authorize = _url(meta["authorization_endpoint"])
            state = secrets.token_urlsafe(32)
            flow = _Flow(secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48),
                         time.monotonic() + _TTL, _url(meta["token_endpoint"]), _url(meta["jwks_uri"]))
            with self._lock:
                now = time.monotonic()
                self._pending = {k: v for k, v in self._pending.items() if v.deadline > now}
                if len(self._pending) >= 256:
                    raise ValueError()
                self._pending[state] = flow
            challenge = urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest()).decode().rstrip("=")
            params = dict(response_type="code", scope="openid", client_id=self.client_id,
                          redirect_uri=self.callback, state=state, nonce=flow.nonce,
                          code_challenge=challenge, code_challenge_method="S256")
            return authorize + "?" + urlencode(params), flow.binding
        except Exception:
            raise PermissionError(_DENIED) from None

    def _claims(self, flow, token):
        if not isinstance(token, str) or len(token) > 32768:
            raise ValueError()
        header = self._jwt.get_unverified_header(token)
        kid = header.get("kid")
        if (header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 256
                or header.get("crit")):
            raise ValueError()
        # Only the issuer's discovery document may select a JWKS URL.
        keys = [k for k in self._fetch(flow.jwks_uri)["keys"] if k.get("kid") == kid]
        key, = keys
        ops = key.get("key_ops", ["verify"])
        if (key["kty"] != "RSA" or key.get("use", "sig") != "sig" or key.get("alg", "RS256") != "RS256"
                or not isinstance(ops, list) or "verify" not in ops or "d" in key):
            raise ValueError()
        public = self._rsa.from_jwk(key)
        if public.key_size < 2048:
            raise ValueError()
        claims = self._jwt.decode(token, public, algorithms=["RS256"], issuer=self.issuer,
                                  audience=self.client_id, options={"require": [
                                      "iss", "sub", "aud", "iat", "exp", "nonce"]})
        if (claims["iss"] != self.issuer or claims["aud"] not in (self.client_id, [self.client_id])
                or claims.get("azp", self.client_id) != self.client_id
                or type(claims["exp"]) is not int or type(claims["iat"]) is not int
                or not hmac.compare_digest(claims["nonce"], flow.nonce)):
            raise ValueError()
        return _subject(claims["sub"]), claims["exp"]

    def finish(self, raw_query, binding, project):
        """Exchange the code exactly once and hand off a revocable ProjectSession."""
        try:
            if not isinstance(binding, str) or not binding or len(raw_query) > 12288:
                raise ValueError()
            query = parse_qs(raw_query, strict_parsing=True, keep_blank_values=True, max_num_fields=16)
            if any(len(values) != 1 for values in query.values()):
                raise ValueError()
            state = query["state"][0]
            with self._lock:
                flow = self._pending[state]
                if not hmac.compare_digest(binding, flow.binding):
                    raise ValueError()
                del self._pending[state]
            if (time.monotonic() >= flow.deadline or "error" in query or not query["code"][0]
                    or query.get("iss", [self.issuer]) != [self.issuer]):
                raise ValueError()
            response = self._fetch(flow.token_endpoint, dict(grant_type="authorization_code",
                                   code=query["code"][0], redirect_uri=self.callback, code_verifier=flow.verifier))
            sub, expires = self._claims(flow, response["id_token"])
            user, epoch = _mapping(self.store, self.issuer, sub)

            def check():
                if (time.time() >= expires or
                        _mapping(self.store, self.issuer, sub) != (user, epoch)):
                    raise PermissionError(_DENIED)

            session = self.store.bind(project, user)
            session.expire_after(expires - time.time())
            return session.accept_identity(check)
        except Exception:
            # Never propagate a token, callback code, subject or provider response.
            raise PermissionError(_DENIED) from None
