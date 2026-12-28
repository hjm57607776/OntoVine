"""Desktop, single-principal and shared project HTTP entry points."""
import argparse
import base64
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import secrets
import sqlite3
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

from team_memory.calculations import CalculationDesk
from team_memory.projects import DEFAULT_HOME, ProjectStore
from team_memory.project_sessions import ProjectSessions, TooManyLogins, listener_config
from team_memory.team import Team
from team_memory.memory_hub import MemoryHub
from team_memory.research import Research,ranges
from team_memory.dialogue import Dialogue
from team_memory.evidence import Originals, ROLES
from team_memory.library import BASE, DB, Library, Missing

STATIC={'/':('chat.html','text/html'),'/library':('index.html','text/html'),
        '/chat.js':('chat.js','text/javascript'),'/chat.css':('chat.css','text/css'),
        '/graph.js':('graph.js','text/javascript'),'/graph.css':('graph.css','text/css'),
        '/style.css':('style.css','text/css'),'/app.js':('app.js','text/javascript')}
STATIC.update({'/evidence':('evidence.html','text/html'), '/evidence.css':('evidence.css','text/css'),
               '/evidence.js':('evidence.js','text/javascript'), '/common.js':('common.js','text/javascript')})
STATIC.update({'/structure':('structure.html','text/html'),'/structure.js':('structure.js','text/javascript'),
               '/team.css':('team.css','text/css'),'/team.js':('team.js','text/javascript'),
               '/advice.js':('advice.js','text/javascript'),'/research.js':('research.js','text/javascript')})
STATIC.update({'/memory':('memory.html','text/html'),'/memory.css':('memory.css','text/css'),
               '/memory.js':('memory.js','text/javascript'),'/revision.js':('revision.js','text/javascript'),
               '/memory-maintenance.js':('memory-maintenance.js','text/javascript')})

STATIC.update({'/calculations': ('calculations.html', 'text/html'),
               '/calculations.js': ('calculations.js', 'text/javascript'),
               '/calculations.css': ('calculations.css', 'text/css')})

LOGIN_FILES = {'/login': ('login.html', 'text/html'), '/login.css': ('login.css', 'text/css'),
               '/login.js': ('login.js', 'text/javascript'), '/style.css': STATIC['/style.css']}

# Keep the administrative trail free of arbitrary URL fragments and raw bodies.
_AUDITED = set("archive save review connection talk candidate writePage".split())
_AUDITED.update("team/" + action for action in
                "change propose resolve attach record decide extend revise saveTask forgetTask feedback".split())
_AUDITED.update("memory/" + action for action in (
    "form decide taxonomy_decide remodel withdraw apply restore scan feedback review_run ask "
    "maintenance_start maintenance_run maintenance_stop maintenance_retry hierarchy_run hierarchy_decide "
    "topic_start topic_refresh topic_decide observation_start observation_decide consolidate").split())
_AUDITED.update("calculations/" + action for action in "run approve compare apply restore cite history_decide".split())


_AUDITED.update("chat/" + name for name in
                "ask rename star read share dismiss files/upload files/remove".split())


class Workspace:
    """Session-owned role, request token, connections, chat threads and workers."""

    def __init__(self, lib, originals=None, local_profile='default', *, _session=None, guidance=False):
        self.session = _session
        self.actor = _session.actor if _session else 'local'
        self.role = _session.role if _session else (originals.role if originals else 'member')
        self.guidance = guidance and self.role == 'member'
        self.memory = None
        self._startup = threading.Lock()
        if not _session:
            self._open(lib, originals or Originals(), local_profile, lib.path if lib else DB)
        self.token = secrets.token_hex(24)

    def _open(self, lib, originals, profile, path):
        self.originals = originals
        self.lib = lib
        self.team = Team(path.with_suffix('.team.sqlite3'), originals, profile) if self.role != 'visitor' else None
        self.research = self.dialogue = None
        auth = {"authorization_check": self.session.check} if self.session else {}
        if lib and self.role == 'member':
            self.research = Research(lib, self.team, **({"samples": ()} if self.session else {}))
            self.dialogue = Dialogue(lib, self.team, actor=self.actor, **auth)
        self.calculations = CalculationDesk(path, originals, project=self.session is not None)
        originals.correction_ledger = self.calculations
        self.memory = MemoryHub(path, self.role, self.dialogue, allow_guidance=self.guidance, **auth)
        if self.dialogue is not None:
            self.dialogue.hub = self.memory

    def start_project(self):
        with self._startup:
            self.session.check()
            if self.memory is None:
                root = self.session.root
                path = root / 'data' / 'materials.sqlite3'
                originals = Originals(root / 'originals', self.role, root / 'source_manifest.json')
                lib = Library(path) if self.role == 'member' else None
                self._open(lib, originals, self.actor, path)


class Server(Workspace, ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    pool = None

    def __init__(self, lib, port, originals=None, local_profile='default', *, _session=None, guidance=False):
        Workspace.__init__(self, lib, originals, local_profile, _session=_session, guidance=guidance)
        if _session:
            self.daemon_threads = False
        self.last = time.monotonic()
        self.stopping = False
        ThreadingHTTPServer.__init__(self, ('127.0.0.1', port), Handler)
        self.host = f'127.0.0.1:{self.server_port}'
        self.url = 'http://' + self.host
        self.timeout = 1

    def server_close(self):
        if self.memory:
            self.memory.stop_maintenance()
        super().server_close()
        if self.session and self.memory:
            # A request already inside the handler could have started a fresh
            # maintenance worker while shutdown was waiting for HTTP threads.
            worker = self.memory.maintenance.stop()
            if worker and worker is not threading.current_thread():
                worker.join()


@contextmanager
def project_server(store, project, user, port=0, *, guidance=False):
    """Bind a single authorized account. No project data opens before login."""
    with store.exclusive(project):
        session = store.bind(project, user)
        with Server(None, port, _session=session, guidance=guidance) as server:
            yield server


class SharedServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False
    request_queue_size = 64

    def __init__(self, store, project, port, *, bind, public_host, tls_cert, tls_key,
                 guidance, session_ttl, sso, sso_only):
        host, context = listener_config(bind, public_host, tls_cert, tls_key)
        self.pool = None
        self.stopping = False
        self.last = time.monotonic()
        self.timeout = 1
        super().__init__((bind, port), Handler)
        try:
            if context:
                self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
            self.host = host if context and self.server_port == 443 else f"{host}:{self.server_port}"
            self.url = ("https://" if context else "http://") + self.host
            self.local = not sso_only
            if sso is True or (not sso and sso_only):
                from team_memory.oidc import OIDC
                sso = OIDC.from_env(store, self.url)
            self.sso = sso
            self.pool = ProjectSessions(store, project, lambda session: Workspace(
                None, _session=session, guidance=guidance), ttl=session_ttl,
                port=self.server_port, tls=bool(context))
        except BaseException:
            self.server_close()
            raise

    def service_actions(self):
        self.pool.sweep()

    def server_close(self):
        super().server_close()
        if self.pool:
            self.pool.shutdown()


@contextmanager
def shared_project_server(store, project, port=0, *, guidance=False, session_ttl=28800, sso=None,
                          sso_only=False, bind="127.0.0.1", public_host=None, tls_cert=None, tls_key=None):
    """Many principals, one project lock. Every request obtains its own workspace reference."""
    with store.exclusive(project):
        store.validate_project(project)
        with SharedServer(store, project, port, bind=bind, public_host=public_host,
                          tls_cert=tls_cert, tls_key=tls_key, guidance=guidance, session_ttl=session_ttl,
                          sso=sso, sso_only=sso_only) as server:
            yield server


class Handler(BaseHTTPRequestHandler):
    # A pre-opened browser socket must not hold an offline project lock forever.
    timeout = 15
    def log_message(self,*args): pass
    def reply(self,data,mime='application/json',status=200, *, challenge=False, location=None, cookies=()):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        for cookie in cookies:
            self.send_header('Set-Cookie', cookie)
        if location:
            self.send_header('Location', location)
        if challenge:
            self.send_header('WWW-Authenticate', 'Basic realm="OntoVine", charset="UTF-8"')
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'")
        self.end_headers()
        try:self.wfile.write(data)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
            # Browser closed a dialog or navigated away during a read.
            self.close_connection=True

    def _reject(self, status):
        # Do not parse an unauthorized POST. Drain short bodies so Windows
        # clients still receive a useful error before the connection closes.
        size = self.headers.get('Content-Length', '')
        if self.command == 'POST' and size.isascii() and size.isdecimal() and len(size) <= 5 and 0 < int(size) <= 16384:
            self.connection.settimeout(0.5)
            try:
                self.rfile.read(int(size))
            except OSError:
                pass
        message = {401: '请登录项目。', 429: '登录请求过多，请稍后再试。'}.get(status, '请核对项目授权并刷新页面。')
        self.reply({'error': message}, status=status, challenge=status == 401 and not self.server.pool)
        return False

    def _trusted(self):
        return (self.headers.get_all('Host') == [self.server.host]
                and self.headers.get_all("Origin", [self.server.url]) == [self.server.url]
                and not self.headers.get_all("Transfer-Encoding")
                and len(self.headers.get_all("Content-Length", [])) <= 1
                and len(self.headers.get_all("Authorization", [])) <= 1)

    def _identity(self):
        app = self.workspace
        data = dict(user=app.actor, project=app.session.project if app.session else None,
                    role=app.role, token=app.token)
        if self.server.pool:
            data.update(shared=True)
        return data

    def _template(self, name, mime, *, user='', project='', token=''):
        raw = (BASE / 'web' / name).read_text('utf-8-sig')
        values = dict(token=token, user=user, project=project, shared='1' if self.server.pool else '',
                      sso='1' if getattr(self.server, 'sso', None) else '',
                      local='1' if getattr(self.server, 'local', True) else '')
        for key, value in values.items():
            raw = raw.replace('@@' + key + '@@', value)
        self.reply(raw.encode(), mime)

    def _redirect(self, location, *cookies):
        self.reply(b"", status=303, location=location, cookies=cookies)
        return False

    def _browser_login(self, session, previous):
        pool = self.server.pool
        self.session_key, self.workspace = pool.browser_login(session, previous)
        return pool.cookie(self.session_key)

    def _sso(self, path, header):
        sso, pool = self.server.sso, self.server.pool
        clear = pool.cookie("", binding=True)
        if not sso:
            return self._redirect('/login?error=sso', clear)
        try:
            if path == '/auth/oidc/start':
                location, binding = sso.begin()
                return self._redirect(location, pool.cookie(binding, binding=True))
            binding = pool.read_cookie(header, binding=True)
            session = sso.finish(self.path.partition('?')[2], binding, pool.project)
            cookie = self._browser_login(session, pool.read_cookie(header))
            where = {'visitor': '/evidence', 'newcomer': '/memory'}.get(self.workspace.role, '/')
            return self._redirect(where, clear, cookie)
        except Exception:
            # Never include an upstream response, nonce, error detail or callback URL.
            return self._redirect('/login?error=sso', clear)

    def _shared_login(self, header):
        pool = self.server.pool
        if (not self.server.local or self.headers.get('Origin') != self.server.url
                or self.headers.get_content_type() != 'application/json'
                or self.headers.get('Authorization') is not None):
            return self._reject(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 1 <= size <= 4096:
                return self._reject(400)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or set(data) != {'user', 'password'}:
                raise ValueError()
            pool.check_limit(self.client_address[0])
            session = pool.store.authenticate(pool.project, data['user'], data['password'])
            cookie = self._browser_login(session, pool.read_cookie(header))
            self.reply(self._identity(), cookies=[cookie])
        except TooManyLogins:
            self.reply({'error': '登录请求过多，请稍后再试。'}, status=429)
        except (OSError, ValueError, TypeError, sqlite3.Error, RecursionError):
            pool.failed(self.client_address[0])
            self.reply({'error': '账号、口令或项目授权无效。'}, status=401)
        return False

    def _shared_request(self):
        pool = self.server.pool
        header = self.headers.get('Cookie', '')
        path = self.path.partition('?')[0]
        if self.command == 'GET' and path in ('/auth/oidc/start', '/auth/oidc/callback'):
            return self._sso(path, header)
        if self.command == 'GET' and path in LOGIN_FILES:
            self._template(*LOGIN_FILES[path], project=pool.project)
            return False
        if self.command == 'POST' and self.path == '/api/login':
            return self._shared_login(header)
        auth = self.headers.get('Authorization')
        api = path.startswith('/api/')
        try:
            value = pool.read_cookie(header)
            if auth is not None:
                # Basic is for API clients with an explicit login on /api/identity.
                # No browser challenge, no identity fallback and no Basic + cookie mixing.
                if not api or value or not self.server.local:
                    return self._reject(403)
                pool.check_limit(self.client_address[0])
                user, password = self._basic()
                allow = self.command == 'GET' and self.path == '/api/identity'
                self.session_key, self.workspace = pool.basic(user, password, allow_login=allow)
            else:
                self.session_key, self.workspace = pool.browser(value)
        except TooManyLogins:
            return self._reject(429)
        except (KeyError, OSError, ValueError, sqlite3.Error):
            if auth is not None:
                pool.failed(self.client_address[0])
            if not api and self.command == 'GET':
                return self._redirect('/login')
            return self._reject(401)
        return True

    def _basic(self):
        scheme, _, value = self.headers.get('Authorization', '').partition(' ')
        if scheme.lower() != 'basic' or len(value) > 2048:
            raise PermissionError()
        user, password = base64.b64decode(value, validate=True).decode('utf-8').split(':', 1)
        return user, password

    def finish(self):
        try:
            super().finish()
        finally:
            scope = getattr(self, 'workspace', None)
            if scope and self.server.pool and scope.session.expired:
                # An older request might have started a maintenance worker just as
                # another request logged out. Catch that worker before lock release.
                self.server.pool.drop(self.session_key, scope)
                self.server.pool.stop(scope)

    def _authorized(self):
        if not self._trusted():
            return self._reject(403)
        if self.server.pool:
            return self._shared_request()
        self.workspace = self.server
        session = self.workspace.session
        if session is None:
            return True
        try:
            session.check_grant()
            try:
                session.login(*self._basic())
            except (ValueError, PermissionError):
                return self._reject(401)
            self.server.start_project()
            return True
        except (OSError, ValueError, sqlite3.Error):
            return self._reject(403)

    def do_GET(self):
        if not self._authorized():
            return
        self.server.last = time.monotonic()
        session = self.workspace.session
        if self.path == '/api/identity':
            return self.reply(self._identity())
        if self.path not in STATIC:
            return self.send_error(404)
        if (self.path.startswith('/memory') or self.path == '/revision.js') and self.workspace.role == 'visitor':
            return self.send_error(404)
        if (self.path in ('/structure', '/structure.js', '/team.js', '/research.js', '/library',
                           '/chat.js', '/chat.css')
                or self.path.startswith('/calculations')) and self.workspace.role != 'member':
            return self.send_error(404)
        route = '/evidence' if self.path == '/' and self.workspace.role != 'member' else self.path
        name, mime = STATIC[route]
        self._template(name, mime, project=session.project if session else '',
                       token=self.workspace.token, user=self.workspace.actor)

    def do_POST(self):
        if not self._authorized():
            return
        if (self.headers.get('Origin') != self.server.url or self.headers.get_all('X-Local-Key') != [self.workspace.token]
                or self.headers.get_content_type() != 'application/json'):
            return self._reject(403)
        self.server.last = time.monotonic()
        session = self.workspace.session
        try:
            n = int(self.headers.get('Content-Length', 0))
            limit = 360000 if self.path == '/api/archive' and self.workspace.role == 'member' else 16384
            if self.path == '/api/chat/files/upload' and self.workspace.role == 'member':
                limit = 12 * 1024 ** 2
            if not 1 <= n <= limit:
                raise ValueError('请限制条目长度并确认内容完整')
            v = json.loads(self.rfile.read(n))
            if not isinstance(v, dict):
                raise ValueError('无效的请求')
            action = self.path.removeprefix('/api/')
            if session:
                session.check()
                if {'actor', 'project', 'role', 'user', 'project_id', 'project_user', 'project_role'} & v.keys():
                    raise PermissionError()
                if self.path.startswith('/api/memory/') and (v.get('space') != 'team' or v.get('lab')):
                    raise PermissionError()
                if self.path == '/api/team/prepare' or (
                        self.path == '/api/team/record' and (v.get('example') or v.get('retold'))):
                    raise PermissionError()
            if self.server.pool and action in ("logout", "stop"):
                with session.operation("logout", {}):
                    self.server.pool.drop(self.session_key, self.workspace)
                cookies = [] if self.session_key.startswith("basic:") else [self.server.pool.cookie("")]
                return self.reply(dict(ok=True, logout=True), cookies=cookies)
            audit = session.operation(action, v) if session and action in _AUDITED else nullcontext()
            with audit:
                result = self._dispatch(v)
            if session:
                session.check()
        except Missing as e:
            return self.reply({'error': str(e)}, status=404)
        except PermissionError:
            return self.reply({'error': '本轮没有可用的授权，请刷新核对当前范围。'}, status=403)
        except ValueError as e:
            return self.reply({'error': str(e)}, status=400)
        except (KeyError, TypeError, OverflowError):
            return self.reply({'error': '请核对请求信息'}, status=400)
        except Exception:
            if not session:
                traceback.print_exc()
            return self.reply({'error': '读取或写入失败，请检查知识库状态'}, status=500)
        self.reply(result)

    def _dispatch(self, v):
        lib = self.workspace.lib
        originals = self.workspace.originals
        if self.path=='/api/sources':
            result=originals.catalog(**v)
        elif self.path=='/api/original':
            result=originals.read(**v)
        elif self.path=='/api/compute':
            result=originals.calculate(**v)
        elif self.path=='/api/stop':
            self.workspace.memory.stop_maintenance()
            self.server.stopping=True
            result={'ok':True}
        elif self.path.startswith('/api/memory/') and originals.role!='visitor':
            result=self.workspace.memory.route(self.path[12:],v)
        elif self.path.startswith('/api/team/') and self.workspace.team:
            result=self.workspace.team.route(self.path[10:],v)
        elif self.path.startswith('/api/calculations/'):
            action = self.path.removeprefix('/api/calculations/')
            result = self.workspace.calculations.route(action, v, actor=self.workspace.actor)
            if action in ("history", "history_decide"):
                from team_memory.chat_history import ChatHistory
                result = ChatHistory(self.workspace.dialogue).filter_calculations(result)
        elif originals.role!='member':
            raise Missing('接口不可用')
        elif self.path.startswith('/api/chat/'):
            from team_memory.chat import route
            result = route(self.workspace.dialogue, self.path.removeprefix('/api/chat/'), v)
        elif self.path=='/api/connection':
            self.workspace.memory.stop_maintenance()
            result=self.workspace.dialogue.configure(**v)
        elif self.path=='/api/talk':result=self.workspace.dialogue.turn(**v)
        elif self.path=='/api/inbox':result=self.workspace.dialogue.inbox()
        elif self.path=='/api/candidate':result=self.workspace.dialogue.resolve(**v)
        elif self.path=='/api/pages':result=self.workspace.research.pages(**v)
        elif self.path=='/api/writePage':result=self.workspace.research.write(**v)
        elif self.path=='/api/timeline':result=self.workspace.research.timeline(**v)
        elif self.path=='/api/links':result=self.workspace.research.links(**v)
        elif self.path=='/api/ranges':result=ranges(originals,**v)
        elif self.path=='/api/archive':
            result=originals.store(**v)
        elif self.path=='/api/search':
            result=lib.search(**v)
        elif self.path=='/api/read':
            result=lib.read(**v)
        elif self.path=='/api/save':
            if isinstance(v.get('data'),dict):
                originals.check_pointers(v['data'].get('source'))
            result=lib.save(**v)
        elif self.path=='/api/review':
            result=lib.review(**v)
        else: raise Missing('接口不存在')
        return result


def serve():
    opt = argparse.ArgumentParser()
    opt.add_argument('--no-browser', action='store_true')
    opt.add_argument('--memory', action='store_true')
    opt.add_argument('--allow-guidance', action='store_true', help='仅给本机完整成员开放建议资格，仍需核对条件')
    opt.add_argument('--port', type=int, default=18762)
    opt.add_argument('--role', choices=ROLES)
    opt.add_argument('--profile', help='本机进度分组，不能替代身份认证')
    opt.add_argument('--home', type=Path)
    opt.add_argument('--project')
    opt.add_argument('--user')
    opt.add_argument('--shared', action='store_true', help='允许多名已授权用户同时登录一个项目')
    opt.add_argument('--sso', action='store_true', help='同时开放 OIDC 统一登录')
    opt.add_argument('--sso-only', action='store_true', help='仅允许 OIDC 统一登录')
    opt.add_argument('--session-ttl', type=int, help='共享会话有效秒数，默认 28800')
    opt.add_argument('--bind', help='IPv4 监听地址，非本机地址须配置 TLS')
    opt.add_argument('--public-host', help='用户访问的主机名或 IPv4 地址，不含协议和端口')
    opt.add_argument('--tls-cert', type=Path)
    opt.add_argument('--tls-key', type=Path)
    args = opt.parse_args()
    if not args.shared and (args.sso or args.sso_only or any(x is not None for x in (
            args.session_ttl, args.bind, args.public_host, args.tls_cert, args.tls_key))):
        opt.error('统一登录、会话时限和网络设置仅可用于 --shared 项目。')
    if args.shared:
        if not args.project or any(x is not None for x in (args.user, args.profile, args.role)):
            opt.error('--shared 需指定 --project，不接受预设账号、角色或进度分组。')
        store = ProjectStore(args.home or DEFAULT_HOME)
        def start(port):
            return shared_project_server(store, args.project, port, guidance=args.allow_guidance,
                    sso=args.sso, sso_only=args.sso_only,
                    session_ttl=args.session_ttl if args.session_ttl is not None else 28800,
                    bind=args.bind or "127.0.0.1", public_host=args.public_host, tls_cert=args.tls_cert,
                    tls_key=args.tls_key)
    elif any(x is not None for x in (args.home, args.project, args.user)):
        if not args.project or not args.user or args.role is not None or args.profile is not None:
            opt.error('请同时指定 --project 和 --user，项目角色由管理员授权，不接受 --role 或 --profile。')
        store = ProjectStore(args.home or DEFAULT_HOME)
        def start(port):
            return project_server(store, args.project, args.user, port, guidance=args.allow_guidance)
    else:
        role = args.role or 'member'
        originals = Originals(role=role)
        lib = Library(DB) if role == 'member' else None
        if lib:
            lib.seed()
        def start(port):
            return Server(lib, port, originals, args.profile or 'default', guidance=args.allow_guidance)

    from contextlib import ExitStack
    with ExitStack() as stack:
        try:
            try:
                http = stack.enter_context(start(args.port))
            except OSError as exc:
                import errno
                if args.shared or exc.errno != errno.EADDRINUSE:
                    raise
                http = stack.enter_context(start(0))
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            opt.error(str(exc))
        if args.shared:
            print('多人项目服务已启动', args.project, http.url, flush=True)
        else:
            print('本机服务已启动', ROLES[http.role], http.url, flush=True)
        if not args.no_browser:
            webbrowser.open(http.url + ('/memory' if args.memory and (args.shared or http.role != 'visitor') else ''))
        try:
            while not http.stopping and (args.shared or time.monotonic() - http.last < 8 * 3600):
                if args.shared:
                    http.service_actions()
                elif http.session:
                    try:
                        http.session.check_grant()
                    except (OSError, sqlite3.Error):
                        break
                http.handle_request()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    serve()
