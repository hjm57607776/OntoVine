"""第三阶段人工核验。独立入口，临时数据，不读写日常知识库。"""
import argparse
import json
import secrets
import tempfile
import time
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

from team_memory.evidence import Originals
from team_memory.library import BASE, field
from team_memory.ontology import rank
from server import Handler
from team_memory.team import Team
from tests.test_evidence import make_project

HERE=Path(__file__).parent
class Review:
    def __init__(self,folder):
        root=make_project(folder)
        self.sources=Originals(root, 'newcomer')
        self.sessions={}
        self.peers={}
        for mode in ('control','assisted'):
            path=Path(folder)/(mode+'.sqlite3')
            owner=Team(path,Originals(root))
            owner.record(example=True)
            for method in owner.desk()['cases'][0]['methods']:
                owner.decide(method['id'],1,'通过',True)
                if mode=='assisted':
                    owner.decide(method['id'],2,'共享')
            self.peers[mode]=Team(path,self.sources)

    def compare(self,left,right):
        # 与本体页使用同一个候选函数，仅改变临时候选词，不把评测词写入正式词表。
        hits=rank({'reference':dict(label=field(left,45),active=True)},field(right,45))
        return dict(hit=('同名或内置同义' if hits[0]['same'] else '近名候选') if hits else '未列为候选')

    def start(self,mode):
        if mode not in self.peers:raise ValueError('请选择一组。')
        stamp=time.monotonic()
        self.sessions={k:r for k,r in self.sessions.items() if stamp-r[1]<10800}
        key=secrets.token_urlsafe(18)
        docs={k:self.sources.read(k)['lines'] for k in ('P1','B','B-CL')}
        self.sessions[key]=(mode,stamp,None)
        return dict(token=key,docs=docs)

    def lock(self,token,speed,periods):
        current=self.sessions.get(token)
        if not current or current[2]!=None:raise ValueError('这次初答已锁定或过期。')
        mode,start,_=current
        suggestions=self.peers[mode].check('B',speed=speed,periods=periods)
        stamp=time.monotonic()
        self.sessions[token]=(mode,start,stamp)
        return dict(seconds=round(stamp-start),notes=[r['note'] for r in suggestions['items']])

    def finish(self,token):
        current=self.sessions.get(token)
        if not current or current[2] is None:raise ValueError('请先锁定初答。')
        data=self.sources.calculate('B')
        self.sessions.pop(token)
        return dict(seconds=round(time.monotonic()-current[2]),
                    reference={k:data[k] for k in ('speed','periods','duration','frequency','st')})

class ReviewHandler(Handler):
    def do_GET(self):
        if self.headers.get('Host')!=self.server.host:return self.send_error(403)
        files={'/':(HERE/'review.html','text/html'),'/review.js':(HERE/'review.js','text/javascript'),
               '/review.css':(HERE/'review.css','text/css'),'/style.css':(BASE/'web'/'style.css','text/css')}
        if self.path not in files:return self.send_error(404)
        path,mime=files[self.path]
        data=path.read_text('utf-8-sig').replace('@@token@@',self.server.token)
        self.server.last=time.monotonic()
        self.reply(data.encode('utf-8'),mime)

    def do_POST(self):
        srv=self.server
        if (self.headers.get('Host')!=srv.host or self.headers.get('Origin')!=srv.url or
            self.headers.get('X-Local-Key')!=srv.token or self.headers.get_content_type()!='application/json'):
            return self.reply(dict(error='请刷新本机核验页。'),status=403)
        srv.last=time.monotonic()
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 1<=size<=4096:raise ValueError('请求不完整。')
            args=json.loads(self.rfile.read(size))
            if self.path=='/close':
                srv.stopping=True
                out=dict(ok=True)
            else:
                routes={'/compare':srv.lab.compare,'/start':srv.lab.start,'/lock':srv.lab.lock,'/finish':srv.lab.finish}
                if self.path not in routes:return self.reply(dict(error='无此入口。'),status=404)
                out=routes[self.path](**args)
        except (TypeError,KeyError,OverflowError):
            return self.reply(dict(error='请核对输入。'),status=400)
        except ValueError as e:
            return self.reply(dict(error=str(e)),status=400)
        self.reply(out)

def main():
    opt=argparse.ArgumentParser()
    opt.add_argument('--no-browser',action='store_true')
    opt.add_argument('--port',type=int,default=18763)
    args=opt.parse_args()
    with tempfile.TemporaryDirectory(prefix='memory-review-') as d:
        lab=Review(d)
        try:server=ThreadingHTTPServer(('127.0.0.1',args.port),ReviewHandler)
        except OSError:server=ThreadingHTTPServer(('127.0.0.1',0),ReviewHandler)
        with server:
            server.lab=lab
            server.host='127.0.0.1:'+str(server.server_port)
            server.url='http://'+server.host
            server.last=time.monotonic()
            server.token=secrets.token_hex(24)
            server.stopping=False
            server.timeout=1
            print('独立核验页已启动',server.url,flush=True)
            if not args.no_browser:webbrowser.open(server.url)
            try:
                while not server.stopping and time.monotonic()-server.last<3*3600:server.handle_request()
            except KeyboardInterrupt:pass

if __name__=='__main__':main()
