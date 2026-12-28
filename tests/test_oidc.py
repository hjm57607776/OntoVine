"""Local TLS issuer and signed ID tokens. No real account, external service or static secret."""
from base64 import b64encode, urlsafe_b64encode
from contextlib import closing, contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import secrets
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from team_memory import oidc
from team_memory.projects import ProjectStore
from tools import identity

try:
    import jwt
    from jwt.algorithms import RSAAlgorithm
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
except ImportError:
    jwt = None


def _tls(folder):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "OntoVine test issuer")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False).sign(key, hashes.SHA256()))
    pub, pem = Path(folder) / "self.crt", Path(folder) / "private.pem"
    pub.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pub, pem)
    return context, str(pub)


class _Provider:
    def __init__(self, store, user, subject):
        self.store, self.user, self.subject = store, user, subject
        self.client = "ontovine-fixture"
        self.secret = secrets.token_urlsafe(32)
        self.signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = dict(json.loads(RSAAlgorithm.to_jwk(self.signing.public_key())), kid="test", use="sig")
        self.codes, self.overrides, self.metadata = {}, {}, {}
        self.token_calls = 0
        self.last_authorization = None

    def bind(self):
        oidc.link(self.store, self.issuer, self.subject, self.user)

    def unbind(self):
        oidc.unlink(self.store, self.issuer, self.subject)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.server.provider
        path = urlsplit(self.path)
        if path.path == "/.well-known/openid-configuration":
            meta = dict(issuer=p.issuer, authorization_endpoint=p.issuer + "/authorize",
                        token_endpoint=p.issuer + "/token", jwks_uri=p.issuer + "/keys",
                        code_challenge_methods_supported=["S256"])
            self.send({**meta, **p.metadata})
        elif path.path == "/keys":
            self.send({"keys": [p.jwk]})
        elif path.path == "/authorize":
            q = {k: v[0] for k, v in parse_qs(path.query).items()}
            if (q.get("response_type") != "code" or q.get("client_id") != p.client
                    or q.get("scope") != "openid" or q.get("code_challenge_method") != "S256"
                    or urlsplit(q["redirect_uri"]).hostname != "127.0.0.1"):
                return self.send({}, 400)
            code = secrets.token_urlsafe(32)
            p.last_authorization = p.codes[code] = q
            params = urlencode(dict(code=code, state=q["state"], iss=p.issuer))
            self.send_response(303)
            self.send_header("Location", q["redirect_uri"] + "?" + params)
            self.end_headers()
        else:
            self.send({}, 404)

    def do_POST(self):
        p = self.server.provider
        p.token_calls += 1
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        q = p.codes.pop(data["code"][0], {})
        challenge = urlsafe_b64encode(hashlib.sha256(data["code_verifier"][0].encode()).digest()).decode().strip("=")
        secret = "Basic " + b64encode(f"{p.client}:{p.secret}".encode()).decode()
        if (self.path != "/token" or not q or q["code_challenge"] != challenge
                or q["redirect_uri"] != data["redirect_uri"][0] or data["grant_type"] != ["authorization_code"]
                or (p.secret and self.headers.get("Authorization") != secret)
                or (not p.secret and (data.get("client_id") != [p.client] or "Authorization" in self.headers))):
            return self.send({}, 400)
        now = int(time.time())
        claims = dict(iss=p.issuer, sub=p.subject, aud=p.client, iat=now, exp=now + 1800, nonce=q["nonce"],
                      role="member", email="untrusted@example.invalid")
        token = jwt.encode({**claims, **p.overrides}, p.signing, algorithm="RS256", headers=dict(kid="test"))
        self.send(dict(id_token=token, access_token="unused", token_type="Bearer"))


@contextmanager
def simulated_provider(store, user, subject="person-01"):
    """Bind an existing user, configure --sso and serve TLS discovery, code exchange and JWKS."""
    if jwt is None:
        raise unittest.SkipTest("install requirements-sso.txt for signed fixture")
    p = _Provider(store, user, subject)
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), _Handler) as server:
        tls, p.cafile = _tls(tmp)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        p.issuer = f"https://127.0.0.1:{server.server_port}"
        p.context = ssl.create_default_context(cafile=p.cafile)
        p.bind()
        server.provider = p
        thread = Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, ONTOVINE_OIDC_ISSUER=p.issuer, ONTOVINE_OIDC_CLIENT_ID=p.client,
                            ONTOVINE_OIDC_CLIENT_SECRET=p.secret, ONTOVINE_OIDC_CA_FILE=p.cafile):
                yield p
        finally:
            server.shutdown()
            thread.join(timeout=3)


def _authorize(p, url):
    target = urlsplit(url)
    with closing(HTTPSConnection(target.netloc, context=p.context, timeout=5)) as c:
        c.request("GET", target.path + "?" + target.query)
        reply = c.getresponse()
        if reply.status != 303:
            raise AssertionError("fixture received unexpected authorization request")
        return urlsplit(reply.getheader("Location")).query


class Registry(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(self.enterContext(TemporaryDirectory()))
        self.store.add_user("lee", secrets.token_urlsafe(24))
        self.issuer = "https://issuer.example.invalid"

    def test_explicit_admin_mapping_unique_per_issuer_and_host_only(self):
        from tools import backup

        argv = ["--home", str(self.store.home), "--issuer", self.issuer]
        with redirect_stdout(io.StringIO()):
            identity.main([*argv, "link", "id-01", "lee"])
        for subject, user in (("id-01", "lee"), ("new", "lee"), ("id-02", "missing")):
            with self.assertRaises(ValueError):
                oidc.link(self.store, self.issuer, subject, user)
        self.assertEqual(oidc.bindings(self.store, self.issuer), [{"subject": "id-01", "user": "lee"}])
        self.assertFalse(oidc.bindings(self.store, self.issuer + "/other"))
        self.assertFalse(any((self.store.home / "projects").iterdir()))
        self.store.create("flow")
        self.store.grant("flow", "lee", "newcomer")
        dest = self.store.home / "drill.zip"
        backup.create(self.store, "flow", dest)
        clean = ProjectStore(self.store.home / "drill")
        backup.restore(clean, "flow", dest)
        self.assertFalse(oidc.bindings(clean, self.issuer))
        with redirect_stdout(io.StringIO()):
            identity.main([*argv, "unlink", "id-01"])
        with self.store._db() as db:
            events = db.execute("SELECT action FROM administration WHERE action LIKE 'oidc-%' ORDER BY rowid")
            self.assertEqual([r[0] for r in events], ["oidc-link", "oidc-unlink"])

    def test_configuration_rejects_untrusted_inputs_before_network(self):
        for bad in ("http://127.0.0.1", "https://a:b@host", "https://host/path?scope=all", "https://host/#f"):
            with self.assertRaises(ValueError):
                oidc.link(self.store, bad, "abc", "lee")
        with self.assertRaises(ValueError):
            oidc.OIDC(self.store, "http://192.168.1.1", self.issuer, "id")
        with patch.dict("sys.modules", {"jwt": None}), self.assertRaisesRegex(ValueError, "requirements-sso"):
            oidc.OIDC(self.store, "https://localhost", self.issuer, "id")


@unittest.skipUnless(jwt, "install requirements-sso.txt for local TLS issuer")
class SignedLogin(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(self.enterContext(TemporaryDirectory()))
        self.store.create("flow")
        self.store.add_user("lee", secrets.token_urlsafe(24))
        self.store.grant("flow", "lee", "newcomer")
        self.p = self.enterContext(simulated_provider(self.store, "lee"))
        self.client = oidc.OIDC.from_env(self.store, "http://127.0.0.1:8762")

    def start(self):
        url, cookie = self.client.begin()
        if self.p.secret:
            self.assertNotIn(self.p.secret, url)
        return _authorize(self.p, url), cookie

    def sign_in(self):
        return self.client.finish(*self.start(), "flow")

    def test_real_code_pkce_identity_mapping_and_unlink(self):
        session = self.sign_in()
        session.check()
        self.assertEqual((session.actor, session.role), ("lee", "newcomer"))
        self.assertNotIn("code_verifier", self.p.last_authorization)
        self.p.unbind()
        self.p.bind()
        with self.assertRaises(PermissionError):
            session.check()
        with self.assertRaises(PermissionError):
            self.client.finish(*self.start(), "other")
        self.p.secret = ""
        with patch.dict(os.environ, ONTOVINE_OIDC_CLIENT_SECRET=""):
            self.client = oidc.OIDC.from_env(self.store, "http://127.0.0.1:8762")
        second = self.sign_in()
        self.store.revoke("flow", "lee")
        with self.assertRaises(PermissionError):
            second.check()

    def test_state_browser_binding_ttl_and_single_use(self):
        q, cookie = self.start()
        for wrong, supplied in [(q, None), (q, "other"), (q + "&state=x", cookie), ("state=wrong", cookie)]:
            with self.assertRaises(PermissionError):
                self.client.finish(wrong, supplied, "flow")
        self.assertEqual(self.p.token_calls, 0)
        self.client.finish(q, cookie, "flow")
        with self.assertRaises(PermissionError):
            self.client.finish(q, cookie, "flow")
        self.assertEqual(self.p.token_calls, 1)
        q, cookie = self.start()
        with patch.object(oidc.time, "monotonic", return_value=time.monotonic() + 301):
            with self.assertRaises(PermissionError):
                self.client.finish(q, cookie, "flow")
        self.assertEqual(self.p.token_calls, 1)

    def test_signed_claims_key_and_discovery_checks(self):
        p = self.p
        for changes in (dict(sub="unlinked"), dict(aud="other"), dict(iss=p.issuer + "/elsewhere"),
                        dict(exp=1), dict(iat=int(time.time()) + 600), dict(nonce="no"), dict(azp="other"),
                        dict(aud=[p.client, "other"])):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                p.overrides = changes
                self.sign_in()
        p.overrides = {}
        p.signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with self.assertRaises(PermissionError):
            self.sign_in()
        for meta in (dict(issuer=p.issuer + "/bad"), dict(token_endpoint="http://localhost"),
                     dict(code_challenge_methods_supported=["plain"])):
            with self.subTest(meta=meta), self.assertRaises(PermissionError):
                p.metadata = meta
                self.client.begin()

    def test_revocation_and_expiry_are_rechecked(self):
        session = self.sign_in()
        with patch.object(oidc.time, "time", return_value=time.time() + 1900):
            with self.assertRaises(PermissionError):
                session.check()
        self.p.unbind()
        with self.assertRaises(PermissionError) as error:
            self.sign_in()
        self.assertNotIn(self.p.subject, str(error.exception))
        self.assertNotIn(self.p.secret, str(error.exception))

    def test_browser_callback_issues_restricted_project_session(self):
        from server import shared_project_server
        # A second, independent certificate is used for the project service.
        folder = self.enterContext(TemporaryDirectory())
        _, cert = _tls(folder)
        context = ssl.create_default_context(cafile=cert)
        with shared_project_server(self.store, "flow", port=0, sso_only=True, public_host="127.0.0.1",
                                   tls_cert=cert, tls_key=Path(folder) / "private.pem") as app:
            thread = Thread(target=app.serve_forever, args=(.03,), daemon=True)
            thread.start()

            def get(path, cookie=""):
                with closing(HTTPSConnection(app.host, timeout=10, context=context)) as c:
                    c.request("GET", path, headers={"Cookie": cookie} if cookie else {})
                    response = c.getresponse()
                    cookies = []
                    for key, value in response.getheaders():
                        if key.lower() == "set-cookie" and "Max-Age=0" not in value:
                            self.assertTrue(value.startswith("__Host-"))
                            for attr in ("Secure", "HttpOnly", "SameSite=Lax"):
                                self.assertIn(attr, value)
                            cookies.append(value.split(";", 1)[0])
                    return response.status, response.getheader("Location"), cookies, response.read()
            try:
                status, url, cookies, _ = get("/auth/oidc/start")
                self.assertIn(status, (302, 303))
                binding, = cookies
                callback = "/auth/oidc/callback?" + _authorize(self.p, url)
                self.assertEqual(self.p.last_authorization["redirect_uri"], app.url + "/auth/oidc/callback")
                status, redirect, cookies, _ = get(callback, binding)
                self.assertIn(status, (302, 303))
                self.assertNotIn("error", redirect)
                cookie, = cookies
                status, _, _, body = get("/api/identity", cookie)
                self.assertEqual(status, 200)
                result = json.loads(body)
                self.assertEqual((result["user"], result["role"], result["project"]), ("lee", "newcomer", "flow"))
                self.assertNotIn(self.p.subject, str(result))
                self.assertNotIn("id_token", str(result))
                replay = get(callback, binding)
                self.assertEqual(replay[1], "/login?error=sso")
                self.assertFalse(replay[2])
                self.assertEqual(self.p.token_calls, 1)
                self.p.unbind()
                self.p.bind()
                self.assertIn(get("/api/identity", cookie)[0], (401, 403))
            finally:
                app.shutdown()
                thread.join(timeout=5)
