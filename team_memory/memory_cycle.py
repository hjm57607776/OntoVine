"""工作台的纠错与复盘。权限和证据由宿主提供，候选不得改写判断。"""
from collections import defaultdict, Counter
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import sqlite3

from team_memory.memory_revision import RevisionStore, sample_graph, sample_evidence, memory_graph
from team_memory.memory_dream import review_sample, review_memories
from team_memory.memory_dream import sample_transcript
from team_memory.session_records import SessionRecords
from team_memory.dream_workflow import batches, execute
from team_memory.dream_history import answer_transcript


def stamp(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def checked_review(review, model=None):
    """仅在已经拿到回复、结构校验失败时重试一次。不重发未确定的网络请求。"""
    if model is None:
        return review(model=None)
    replies = []
    def wrapper(system, payload):
        if replies:
            system += "\n上次输出不符合结构要求。请重新独立核对原材料。每个键只写一次，每项仅包含 n、kind、evidence 三个键，不要附注或补充字段。"
        raw = model(system, payload)
        replies.append(True)
        return raw
    result = review(model=wrapper)
    if replies and result["model_status"] == "fallback":
        result = review(model=wrapper)
        result["retried"] = True
    return result


class ActiveDefinitions:
    def __init__(self, store, allowed):
        self.store = store
        self.allowed = allowed

    def taxonomy_sources(self, docs):
        return [x for x in self.store.taxonomy_sources(docs) if set(x["used_ids"]) <= self.allowed]

    def _taxonomy_snapshot(self, docs):
        """从同一次授权读取区分现行依据和因判断暂停而缺失的定义。

        只向审议器交付暂停定义的两个指纹。撤权或缺版的原件已被
        MemoryStore 屏蔽，不能用历史记录、同名新项或别名补回。
        """
        from team_memory.memory_taxonomy import _id, _shape
        current, suspended = [], {}
        for p in self.store.taxonomy_sources(docs):
            if set(p["used_ids"]) <= self.allowed:
                current.append(p)
            elif p["类型"] in ("概念", "关系"):
                suspended[_id(p)] = _shape(p["类型"], p["候选"])
        return current, suspended


class Cycle:
    def __init__(self, path, space):
        self.path, self.space = path, space
        self.revisions = RevisionStore(path.with_suffix(f".revision-{space}.sqlite3"))
        self.logfile = path.with_suffix(f".review-log-{space}.sqlite3")

    def filtered(self, rows):
        return self.revisions.filter_rows(rows) if rows else []

    def votes(self, rows):
        path = self.path.with_suffix(f".feedback-{self.space}.sqlite3")
        counts = defaultdict(Counter)
        if path.exists():
            current = {row["id"]:row["version"] for row in rows}
            with closing(sqlite3.connect(path)) as db:
                if db.execute("SELECT name FROM sqlite_master WHERE name='uses'").fetchone():
                    for refs,choice in db.execute("SELECT refs,choice FROM uses WHERE choice IN ('incorrect','scope','missing')"):
                        for key,version in json.loads(refs).items():
                            if current.get(key)==version:
                                counts[key][choice]+=1
        return {k:dict(v) for k,v in counts.items()}

    def _sessions(self, rows):
        """只把已授权判断依赖的会话交给对应分析任务。未选择的对话不出档案。"""
        if self.space != "team":
            return {}
        records=SessionRecords(self.path.with_suffix(".memory-turns.sqlite3"))
        if not records.path.is_file():
            return {}
        mapping={}
        with closing(sqlite3.connect(records.path)) as db:
            for session,source in db.execute("""SELECT events.session, json_extract(body,'$.source')
                     FROM events JOIN sessions ON sessions.id=events.session
                     WHERE json_extract(body,'$.type')='local.release' AND sessions.status='idle'"""):
                mapping[source]=session
        selected,cache={},{}
        for row in rows:
            source=row["refs"][0]["材料编号"]
            if source not in mapping:
                if source.startswith("对话-"):
                    raise ValueError("当前判断缺少获准的已完成会话，暂缓复盘。")
                continue
            sid=mapping[source]
            if sid not in cache:
                snap=records.export(sid,compact=False)
                # 其他旧判断和本体可能已被撤回，不能把曾经出现在 04/05 的全文重新交给分析员。
                for t in snap["threads"]:
                    keep={e["id"] for e in t["events"] if e.get("type")=="agent.tool_use"
                          and e.get("name") in ("memory.01","memory.03","memory.08")}
                    t["events"]=[e for e in t["events"] if e["type"] in ("user.message","local.scope")
                                  or e["id"] in keep or e.get("tool_use_id") in keep]
                cache[sid]=snap
            selected[row["id"]]=cache[sid]
        return selected

    def _answers(self, rows, *, full=False, shown_only=False):
        # 默认取近期解读。完整复盘另行授权，仍只取原件可见、版本一致的历史。
        records=SessionRecords(self.path.with_suffix(".memory-turns.sqlite3"))
        if self.space!="team" or not records.path.exists():
            return []
        current={r["id"]:r["version"] for r in rows}
        results=[]
        with closing(sqlite3.connect(records.path)) as db:
            for sid,body in db.execute("""SELECT session,body FROM events JOIN sessions ON sessions.id=events.session
                    WHERE json_extract(body,'$.type')='local.interpret_scope' AND sessions.status='idle'
                    ORDER BY seq DESC LIMIT ?""", (-1 if full else 10,)):
                saved=json.loads(body)
                if shown_only and saved.get("shown") is not True:
                    continue
                ids=saved["versions"]
                if not ids or not all(current.get(k)==v for k,v in ids.items()):
                    continue
                try:
                    results.append(answer_transcript(records.export(sid,compact=False),
                                           [x for x in rows if x["id"] in ids]))
                except (PermissionError,ValueError,KeyError,TypeError):
                    continue
                if not full and len(results)==2:
                    break
        return results

    def _latest(self, rows):
        if not self.logfile.exists():
            return {}
        with closing(sqlite3.connect(self.logfile)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='directory'").fetchone():
                return {}
            entry=db.execute("SELECT signature, snapshot FROM directory WHERE singleton=1").fetchone()
        if not entry or entry[0]!=stamp(rows):
            return {}
        return json.loads(entry[1])

    def scan(self, rows, *, force=False, model=None, publish=None):
        # 每日首次读取，或可用版本、负反馈发生变化时，最多检查五项。
        # 在本机重新定位出处。日志记录轮次、目标编号，不保存新的引文副本。
        if not rows:
            return {"summary":"暂无可复查的已核判断","suggestions":[],"selected":[],"checks":[]}
        votes = self.votes(rows)
        date = datetime.now(timezone.utc).astimezone().date().isoformat()
        key = stamp(["anthropic-v1", date, [(r["id"],r["version"]) for r in rows],votes])
        with closing(sqlite3.connect(self.logfile,timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS rounds(seq INTEGER PRIMARY KEY, signature TEXT, chosen TEXT, problems INTEGER)")
            db.execute("""CREATE TABLE IF NOT EXISTS alerts(
                       id TEXT,version INTEGER,origin TEXT,reason TEXT,seq INTEGER,
                       PRIMARY KEY (id,version,origin))""")
            db.execute("""CREATE TABLE IF NOT EXISTS directory(
                     singleton INTEGER PRIMARY KEY CHECK(singleton=1),signature TEXT,snapshot TEXT)""")
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute("SELECT signature,chosen,problems FROM rounds ORDER BY seq DESC LIMIT 1").fetchone()
            if latest and latest[0]==key and not force:
                n=len(json.loads(latest[1]))
                return {"summary":f"本机已复查 {n} 条，{latest[2]} 条建议待核","count":latest[2]}
            times={}
            for seq, group in db.execute("SELECT seq,chosen FROM rounds ORDER BY seq"):
                for ident in json.loads(group):
                    times[ident] = seq
            def priority(row):
                ident=row["id"]
                v=votes.get(ident,{})
                risk=sum(weight*min(10,v.get(k,0)) for k,weight in (("incorrect",5),("scope",3),("missing",2)))
                risk+=int(any(c.isdigit() for c in row["claim"]))
                return times.get(ident,-1),-risk,-row["version"],ident
            chosen=sorted(rows,key=priority)[:5]
            sessions=self._sessions(chosen)
            inputs=batches(chosen,sources=sessions)
            audits=self._answers(chosen)
            inputs.extend(audits)
            # 模型复核时不锁住本地状态库。
            db.commit()
            report=execute(inputs,model=model,wrapper=checked_review)
            report["remaining"]=len(rows)-len(chosen)
            report["workflow"]["source_sessions"]=len({v["session"]["id"] for v in sessions.values()})
            report["workflow"]["answer_sessions"]=len(audits)
            report["selected"]=[k for k in report["selected"] if not k.startswith("answer-")]
            # Revalidate inside the short write section, after all model calls.
            with publish() if publish else nullcontext():
                db.execute("BEGIN IMMEDIATE")
                if not report["workflow"]["failures"]:
                    snapshot={k:report[k] for k in ("workflow","index","pages")}
                    db.execute("INSERT OR REPLACE INTO directory VALUES(1,?,?)",
                               (stamp(rows),json.dumps(snapshot,ensure_ascii=False)))
                total=len({x["target"] for x in report["suggestions"]})
                cur=db.execute("INSERT INTO rounds(signature,chosen,problems) VALUES(?,?,?)",
                           (key,json.dumps(report["selected"]),total))
                current={r["id"]:r["version"] for r in rows}
                for tip in report["suggestions"]:
                    target=tip["target"]
                    if target not in current:
                        continue
                    db.execute("INSERT OR REPLACE INTO alerts VALUES(?,?,?,?,?)",
                               (target,current[target],tip["origin"],tip["reason"],cur.lastrowid))
                db.commit()
            report.update(summary=f"本机已复查 {len(report['selected'])} 条，{total} 条建议待核",count=total)
            return report

    def alerts(self, rows):
        if not self.logfile.is_file():
            return []
        current = {(r["id"],r["version"]):r for r in rows}
        with closing(sqlite3.connect(self.logfile)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='alerts'").fetchone():
                return []
            result=[]
            for k,v,origin,reason,seq in db.execute("SELECT * FROM alerts ORDER BY seq DESC"):
                if row:=current.get((k,v)):
                    refs=[ref for x in [row,*row["limits"],*row["explanations"]] for ref in x["refs"]]
                    result.append(dict(target=k,origin=origin,reason=reason,seq=seq,refs=refs))
            return result

    def handle(self, action, data, rows, *, model=None):
        lab = data.get("lab") is True
        if lab and self.space != "demo":
            raise PermissionError()
        store = RevisionStore(self.path.with_suffix(".revision-lab.sqlite3")) if lab else self.revisions
        nodes = sample_graph() if lab else memory_graph(rows)
        if action == "cycle":
            return dict(nodes=nodes,state=store.state(nodes),sample=sample_evidence() if lab else None,
                        directory={} if lab else self._latest(self.filtered(rows)),
                        alerts=[] if lab else self.alerts(self.filtered(rows)))
        if action == "scan":
            return execute([sample_transcript()],model=model,wrapper=checked_review) if lab else self.scan(self.filtered(rows),force=True,model=model)
        if action == "restore":
            key = data.get("event")
            if not isinstance(key,str) or not any(e["id"]==key and e["active"] for e in store.state(nodes)["events"]):
                raise PermissionError()
            return dict(restored=store.restore(nodes,key,checked=data.get("checked") is True))
        target,reason = data.get("target"),data.get("reason")
        if not isinstance(target,str) or target not in {node["id"] for node in nodes}:
            raise PermissionError()
        origin = "human"
        if data.get("dream") is True:
            report = review_sample() if lab else review_memories(
                [r for r in self.filtered(rows) if r["id"]==target],feedback=self.votes(rows),limit=1)
            saved = [] if lab else self.alerts(self.filtered(rows))
            item=next((x for x in [*report["suggestions"], *saved] if x["target"]==target),None)
            if not item:
                raise PermissionError()
            origin, reason = "dream", item["reason"]
        elif lab and target=="W.time":
            reason = sample_evidence()["correction"]
        if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:
            raise ValueError("请简要说明哪条依据发生了变化。")
        plan = store.preview(nodes,target,reason=reason.strip(),origin=origin)
        if action=="preview":
            return plan
        if action!="apply" or not data.get("token") or data["token"]!=plan["token"]:
            raise ValueError("影响范围已经变化，请重新预览。")
        ident=store.apply(nodes,plan,checked=data.get("checked") is True)
        return dict(event=ident,paused=plan["affected"])
