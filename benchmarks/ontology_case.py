"""Isolated desktop verification with synthetic CFD notes and local model turn files."""
import json
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import time
import threading
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from team_memory.memory_hub import MemoryHub

NOTES=[
 ("壁面剪切应力偏差怎样排查？","内部算例记录。排查壁面剪切应力偏差时，先核查近壁分辨率。近壁分辨率用首层中心的 y⁺ 衡量。保持其他设置不变时，减小首层高度可以降低 y⁺。"),
 ("弯管算例甲怎么改过网格？","弯管算例甲，采用贴壁解析，首层高度从 0.10 mm 减到 0.02 mm 后，摩阻相对误差从 12% 降到 4%。这个结果只在本次雷诺数下验证过。"),
 ("扩压段算例乙有什么经验？","扩压段算例乙，使用壁面函数。首层高度减半后，摩阻相对误差仍为 11%，没有改善。没有记录入口湍流度。")]
QUESTION="壁面剪切应力偏差怎么排查？"
def dump(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),"utf8")
    tmp.replace(path)

class Port:
    name="local-independent-reader"
    def __init__(self,root):
        self.root=root
        self.lock=threading.Lock()
        self.n=0
    def __call__(self,system,payload):
        with self.lock:
            self.n+=1
            key=f"{self.n:02d}"
        p=self.root/(key+".answer.json")
        dump(self.root/(key+".request.json"),dict(system=system,input=payload))
        end=time.monotonic()+720
        while time.monotonic()<end:
            if p.is_file():
                time.sleep(.15)
                return json.loads(p.read_text("utf-8-sig"))
            time.sleep(.25)
        raise TimeoutError(key)

def approve(h):
    # Only in a new synthetic test store. Never accepts a blocked proposal.
    for row in h.route("state",dict(space="team"))["pending"]:
        if row["can_accept"]:
            h.route("decide",dict(space="team",id=row["id"],decision="accept",checked=True))
    for _ in range(48):
        data=h.route("taxonomy",dict(space="team"))
        item=next((x for x in data["pending"] if x["can_accept"]),None)
        if not item:break
        h.route("taxonomy_decide",dict(space="team",id=item["id"],decision="accept",checked=True))
    return [(x["kind"],x["blockers"]) for x in data["pending"]]

def run(root):
    root.mkdir(parents=True,exist_ok=False)
    sender=Port(root)
    h=MemoryHub(root/"case.sqlite3","member",model_port=sender)
    for i,(q,m) in enumerate(NOTES,1):
        info=h.route("form",dict(space="team",question=q,message=m,send=True))
        print(i,info,flush=True)
        print("pending",approve(h),flush=True)
        dump(root/f"graph{i}.json",h.route("graph",dict(space="team")))
    compare(h,root)
    # Exercise the experience reading step with the actual authorized question snapshot.
    from team_memory.memory_lessons import build_lessons
    rows=h.route("state",dict(space="team"))["visible"]
    from team_memory.memory_graph import build_graph
    from team_memory.memory_recall import retrieve
    graph=build_graph(rows,h.route("taxonomy",dict(space="team")))
    search=retrieve(QUESTION,rows,graph=graph,limit=5)
    hits=[r for r in rows if r["id"] in {x["id"] for x in search["hits"]}]
    result=build_lessons(QUESTION,hits,model=sender)
    dump(root/"lessons.json",result)
    print("done",sender.n,result["model_status"],flush=True)
    (root/"done.txt").write_text("done")

def compare(h,root):
    for on in [False,True]:
        r=h.route("ask",dict(space="team",question=QUESTION,limit=5,lessons=True,graph=on))
        dump(root/f"result{int(on)}.json",r)
        print(on,len(r["matches"]),r.get("graph",{}).get("added"),flush=True)

if __name__=="__main__":
    if len(sys.argv) != 2 or not sys.argv[1] or sys.argv[1] in (".", "..") or Path(sys.argv[1]).name != sys.argv[1]:
        raise SystemExit("python -m benchmarks.ontology_case <名称>")
    run(Path(__file__).resolve().parents[1]/"_build"/sys.argv[1])
