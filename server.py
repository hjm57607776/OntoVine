"""Local desktop entry. All API calls must come from the locally served page."""
import argparse, json, secrets, sys, time, webbrowser, traceback
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

from team_memory.team import Team
from team_memory.memory_hub import MemoryHub
from team_memory.research import Research,ranges
from team_memory.dialogue import Dialogue
from team_memory.evidence import Originals, ROLES
from team_memory.library import BASE, DB, Library, Missing

STATIC={'/':('index.html','text/html'),'/style.css':('style.css','text/css'),'/app.js':('app.js','text/javascript')}
STATIC.update({'/evidence':('evidence.html','text/html'), '/evidence.css':('evidence.css','text/css'),
               '/evidence.js':('evidence.js','text/javascript'), '/common.js':('common.js','text/javascript')})
STATIC.update({'/structure':('structure.html','text/html'),'/structure.js':('structure.js','text/javascript'),
               '/team.css':('team.css','text/css'),'/team.js':('team.js','text/javascript'),
               '/advice.js':('advice.js','text/javascript'),'/research.js':('research.js','text/javascript')})
STATIC.update({'/memory':('memory.html','text/html'),'/memory.css':('memory.css','text/css'),
               '/memory.js':('memory.js','text/javascript'),'/revision.js':('revision.js','text/javascript'),
               '/memory-maintenance.js':('memory-maintenance.js','text/javascript')})

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False
    def __init__(self,lib,port,originals=None,local_profile='default'):
        self.originals=originals or Originals()
        self.lib=lib
        self.team=Team((lib.path if lib else DB).with_suffix('.team.sqlite3'),self.originals,local_profile) if self.originals.role!='visitor' else None
        self.research=Research(lib,self.team) if lib and self.originals.role=='member' else None
        self.dialogue=Dialogue(lib,self.team) if self.research else None
        self.memory=MemoryHub(lib.path if lib else DB,self.originals.role,self.dialogue)
        self.token=secrets.token_hex(24)
        self.last=time.monotonic()
        self.stopping=False
        super().__init__(('127.0.0.1',port),Handler)
        self.host=f'127.0.0.1:{self.server_port}'
        self.url='http://'+self.host
        self.timeout=1

    def server_close(self):
        self.memory.stop_maintenance()
        super().server_close()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,data,mime='application/json',status=200):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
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

    def do_GET(self):
        if self.headers.get('Host')!=self.server.host: return self.send_error(403)
        if self.path not in STATIC:return self.send_error(404)
        if (self.path.startswith('/memory') or self.path=='/revision.js') and self.server.originals.role=='visitor':return self.send_error(404)
        if self.path in ('/structure','/structure.js','/team.js','/research.js') and self.server.originals.role!='member':
            return self.send_error(404)
        route = '/evidence' if self.path=='/' and self.server.originals.role != 'member' else self.path
        name,mime=STATIC[route]
        raw=(BASE/'web'/name).read_text('utf-8-sig').replace('@@token@@',self.server.token)
        self.server.last=time.monotonic()
        self.reply(raw.encode(),mime)

    def do_POST(self):
        if (self.headers.get('Host')!=self.server.host or self.headers.get('Origin')!=self.server.url or
            self.headers.get('X-Local-Key')!=self.server.token or self.headers.get_content_type()!='application/json'):
            # 在 Windows 上，直接关闭仍有未读正文的连接可能使调用方读不到 403。
            # 只丢弃有界的短请求，不解析正文，不交给业务接口。
            size=self.headers.get('Content-Length','')
            if size.isascii() and size.isdecimal() and len(size)<=5 and 0<int(size)<=16384:
                self.connection.settimeout(0.5)
                try:self.rfile.read(int(size))
                except OSError:pass
            return self.reply({'error':'只允许本机页面访问，请刷新页面'},status=403)
        self.server.last=time.monotonic()
        lib=self.server.lib
        originals=self.server.originals
        try:
            n=int(self.headers.get('Content-Length',0))
            limit=360000 if self.path=='/api/archive' and originals.role=='member' else 16384
            if not 1<=n<=limit:raise ValueError('请限制条目长度并确认内容完整')
            v=json.loads(self.rfile.read(n))
            if not isinstance(v,dict):raise ValueError('无效的请求')
            if self.path=='/api/sources':
                result=originals.catalog(**v)
            elif self.path=='/api/original':
                result=originals.read(**v)
            elif self.path=='/api/compute':
                result=originals.calculate(**v)
            elif self.path=='/api/stop':
                self.server.memory.stop_maintenance()
                self.server.stopping=True
                result={'ok':True}
            elif self.path.startswith('/api/memory/') and originals.role!='visitor':
                result=self.server.memory.route(self.path[12:],v)
            elif self.path.startswith('/api/team/') and self.server.team:
                result=self.server.team.route(self.path[10:],v)
            elif originals.role!='member':
                raise Missing('接口不可用')
            elif self.path=='/api/connection':
                self.server.memory.stop_maintenance()
                result=self.server.dialogue.configure(**v)
            elif self.path=='/api/talk':result=self.server.dialogue.turn(**v)
            elif self.path=='/api/inbox':result=self.server.dialogue.inbox()
            elif self.path=='/api/candidate':result=self.server.dialogue.resolve(**v)
            elif self.path=='/api/pages':result=self.server.research.pages(**v)
            elif self.path=='/api/writePage':result=self.server.research.write(**v)
            elif self.path=='/api/timeline':result=self.server.research.timeline(**v)
            elif self.path=='/api/links':result=self.server.research.links(**v)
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
        except Missing as e: return self.reply({'error':str(e)},status=404)
        except PermissionError: return self.reply({'error':'本轮没有可用的授权，请刷新核对当前范围。'},status=403)
        except ValueError as e: return self.reply({'error':str(e)},status=400)
        except (KeyError,TypeError,OverflowError): return self.reply({'error':'请核对请求信息'},status=400)
        except Exception:
            traceback.print_exc()
            return self.reply({'error':'读取或写入失败，请检查知识库状态'},status=500)
        self.reply(result)

def serve():
    opt=argparse.ArgumentParser()
    opt.add_argument('--no-browser',action='store_true')
    opt.add_argument('--memory',action='store_true')
    opt.add_argument('--allow-guidance',action='store_true',help='仅给本机完整成员开放建议资格，仍需核对条件')
    opt.add_argument('--port',type=int,default=18762)
    opt.add_argument('--role',choices=ROLES,default='member')
    opt.add_argument('--profile',default='default',help='本机进度分组，不能替代身份认证')
    args=opt.parse_args()
    originals=Originals(role=args.role)
    lib=Library(DB) if args.role=='member' else None
    if args.role=='member': lib.seed()
    try: http=Server(lib,args.port,originals,args.profile)
    except OSError: http=Server(lib,0,originals,args.profile)
    with http:
        http.memory.allow_guidance=args.allow_guidance and args.role=="member"
        print('本机服务已启动',ROLES[args.role],http.url,flush=True)
        if not args.no_browser: webbrowser.open(http.url+('/memory' if args.memory and args.role!='visitor' else ''))
        try:
            while not http.stopping and time.monotonic()-http.last<8*3600:
                http.handle_request()
        except KeyboardInterrupt:pass
if __name__=='__main__': serve()
