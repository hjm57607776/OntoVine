"""本机主线。来源权限、回放与联网由宿主控制，浏览器不能提交模型输出或发布快照。"""
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import json
import sqlite3
import threading
import urllib.request

from team_memory.model_service import Connection, ModelConfig, authorize, project_runtime
from formation.analyzer import from_document
from formation.lead_workflow import run_compact_workflow
from team_memory.memory_answer import answer
from team_memory.memory_synthesis import RETRIEVABLE_GAPS, interpret
from team_memory.memory_followup import followup, _same_statement
from team_memory.memory_taxonomy import Taxonomy
from team_memory.memory_cycle import Cycle, ActiveDefinitions
from team_memory.memory_maintenance import Maintenance, stale_records
from team_memory.memory_capabilities import assess, matched_scope
from team_memory.memory_recall import retrieve
from team_memory.memory_store import MemoryStore
from team_memory.session_records import SessionRecords, _clean

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "formation_flash.json"
FIELDS = {"planner":"08", "analyzer_model":"01", "compare_model":"04", "ontology_model":"05",
          "links_model":"06", "composite_model":"07"}
FEEDBACK = ("helpful", "scope", "missing", "incorrect")


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(raw.encode()).hexdigest()


def _text(value, length):
    if (not isinstance(value, str) or not value.strip() or len(value) > length
            or _clean(value) != value or "\0" in value):
        raise ValueError(f"请填写不含凭据的文字，最多 {length} 字。")
    return value.strip()


def _flash(call, rec, system, payload):
    return call.complete(system, payload, rec)


def workflow(question, fresh, current, old, request, *, taxonomy=None, direct_groups=False,
             ontology_pairs=True, approved_index=None):
    def handler(stage):
        def run(system, payload):
            slot = "03" if stage == "01" and "初稿" in payload else stage
            if direct_groups:
                from formation.direct_groups import EXTRACT, ONTOLOGY
                system += {"01":EXTRACT,"03":EXTRACT,"05":ONTOLOGY}.get(slot,"")
            return request(slot, system, payload)
        return run
    return run_compact_workflow(question, fresh, current_sources=current, existing=old,
                                ontology_pairs=ontology_pairs, approved_index=approved_index,
                                direct_groups=direct_groups, **(taxonomy or {}), **{k:handler(v) for k, v in FIELDS.items()})


def _transcript(code, text):
    # 一次授权只引入一轮成员原话。保留行号与正文，不能将助手回复冒充成原文。
    return from_document(code, 1, {f"成员原话 · 第 {i} 行":line
        for i,line in enumerate(text.splitlines(),1) if line.strip()})


def examples():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def documents(case):
    return {k:from_document(k, 1, passages) for k, passages in case["documents"].items()}


def replay(case):
    # 输入、提示词或模型请求发生变化时停止回放，不能按位置套用旧答案。
    pool, lock = case["calls"].copy(), threading.Lock()
    def request(slot, system, payload):
        # Reconstruct only the historical prompt version for the archived demo.
        # Never rewrite a saved call digest or reuse it for an online request.
        if slot in ("01", "03"):
            stage = "extract" if slot == "01" else "review"
            legacy = (Path(__file__).resolve().parents[1]/"samples"/f"archived_analyzer_{stage}.md").read_text(encoding="utf8")
            current = system.splitlines(keepends=True)
            if len(current)>1 and current[1].startswith("不沉淀个人偏好、") and "".join(current[:1]+current[2:]) == legacy:
                system = legacy
        elif slot == "05" and sha256(system.encode("utf8")).hexdigest() == (
                "c983b7f35b77ba339f3cead24b411d1da2054a7bca14f17e5fe2330b6420e2fd"):
            # Only this known successor can replay the exact historical prompt.
            # Any other prompt or payload still has to match the archived digest.
            system = (Path(__file__).resolve().parents[1]/"formation"/"ontology_compact_archive.md").read_text(encoding="utf8")
        with lock:
            return pool.pop(_digest([slot, system, payload]))
    docs = documents(case)
    # The archive predates ontology-guided comparisons. Never pass a stored
    # answer off as a response to a different 06 prompt or a larger pair set.
    out = workflow(case["question"], docs, docs, (), request, ontology_pairs=False)
    if pool or len(case["calls"]) != out["简报"]["模型调用"] or not out["简报"]["草稿已交回"]:
        raise ValueError("当前工作流与实测记录不一致，请重新核对样例。")
    return out


def _supplement(query, visible, found, mode, limit, graph=None):
    """Retrieve within the original authorized snapshot, retaining whole evidence groups."""
    query=_text(query,140)
    after=retrieve(query,visible,mode=mode,limit=limit,**({"graph":graph} if graph else {}))
    original=found['hits']
    seen={x['id'] for x in original}
    extra=[]
    for x in after['hits']:
        if x['id'] not in seen:
            seen.add(x['id'])
            extra.append(x)
    # Reserve at most a third of a full window for new groups. No fragments.
    add=extra[:max(limit-len(original),max(1,limit//3))]
    keep=original[:limit-len(add)]
    found['hits']=keep+add
    if len(keep)!=len(original) or len(add)!=len(extra) or after.get('truncated'):
        found['truncated']=True
        found['notice']+='补查后仍有未展示的判断。'
    return dict(query=query,added=len(add),retained=len(keep),removed=len(original)-len(keep),
                truncated=bool(found.get('truncated')))


def _question(v):
    question = _text(v.get("question"), 1400)
    mode, limit = v.get("mode", "hybrid"), v.get("limit", 5)
    if not isinstance(mode, str) or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("每次可查 1 至 20 条判断。")
    return question, mode, limit


def _references(row):
    from team_memory.memory_observations import source_parts
    for part in source_parts(row):
        for ref in part["refs"]:
            yield {k:ref[k] for k in ("材料编号", "位置", "版本", "摘句") if k in ref}


def reviewed_answer(question, found, rows, *, port, graph=None, guard=None, limit=5, supplement=True):
    """A second opinion may validate the original. A rewrite requires new evidence."""
    held = []
    def read(result, snapshot, suffix=""):
        return interpret(question, result, port("interpret" + suffix),
                         verify=port("audit" + suffix), hits=snapshot,
                         on_hold=(lambda d, v: held.append((d, v))) if not suffix and supplement else None)

    result = answer(question, found, model=port("select"))
    if guard:
        guard()
    if result["model_status"] != "applied":
        return result, found
    reading = result["interpretation"] = read(result, found)
    if guard:
        guard()
    if not supplement or result.get("boundary") or found.get("mode") == "exact":
        return result, found
    appeal = None
    if held and graph and reading["state"] == "unverified":
        from team_memory.appeal_chain import chain_for
        from team_memory.memory_appeal import reconsider
        draft, original = held[0]
        pool = {r["id"]: r for r in rows}
        selected = [h for h in found["hits"] if h["id"] in result["used_ids"]]
        def current():
            return (len(selected) == len(result["used_ids"])
                    and all(_same_statement(h, pool) for h in selected))
        path = chain_for(draft, result["citations"], found, graph) if current() else []
        if path:
            appeal = reconsider(question, draft, path, port=port, guard=guard)
            if guard:
                guard()
            if not current() or path != chain_for(draft, result["citations"], found, graph):
                raise PermissionError("引用或关联已变化，请重新查询。")
            appeal["initial"] = reading["gaps"][0]
            result["appeal"] = appeal
            if appeal["state"] == "accepted":
                result["interpretation"] = original
                return result, found
    reasons = list(dict.fromkeys(g["reason"] for g in reading.get("gaps", [])
                                 if g.get("reason") in RETRIEVABLE_GAPS))
    gap = ", ".join(reasons) if reading["state"] == "unverified" else ""
    if result["status"] == "answered" and not gap:
        return result, found
    if gap:
        hints = [g["missing"] for g in reading["gaps"] if "missing" in g]
        if appeal:
            hints = [v["issue"]["detail"] for v in appeal["reviews"] if v.get("issue")] + hints
        if hints:
            gap = (gap + " — " + " / ".join(dict.fromkeys(hints)))[:600]
    second, combined, trace = followup(
        question, result, found, rows, graph=graph, guard=guard, limit=limit, gap=gap,
        plan=port("followup"), choose=port("select_retry"))
    if trace["state"] == "applied":
        second["interpretation"] = read(second, combined, "_retry")
        if guard:
            guard()
        if second["interpretation"]["state"] == "shown":
            result, found = second, combined
        else:
            trace["state"] = "unverified"
    result["followup"] = trace
    if appeal:
        result["appeal"] = appeal
    return result, found


def _pending_quotes(v, rows):
    # Index each authorized quotation alone. Neither generated claims nor sister
    # quotations from the same record may expand a match.
    question, mode, limit = _question(v)
    sources = {}
    for row in rows:
        for ref in _references(row):
            entries = sources.setdefault(ref.pop("摘句"), [])
            source = dict(id=row["id"], version=row["version"], **ref)
            if source not in entries:
                entries.append(source)
    cards = [dict(id=_digest(q), version=1, question=q, claim=q) for q in sources]
    found = retrieve(question, cards, mode=mode, limit=limit)
    warning = "归纳待复核，仅列出相关原文摘句，暂不提供综合结论。"
    return dict(status="pending_review", answer=warning, notice=warning+found["notice"],
                raw=[dict(quote=r["claim"], sources=sources[r["claim"]]) for r in found["hits"]],
                citations=[], used_ids=[], matches=[], model_status="skipped", query_id=None,
                mode=found["mode"], truncated=found["truncated"], additional_sources=[])


class MemoryHub:
    def __init__(self, path, role, dialogue=None, *, allow_guidance=False, model_port=None, authorization_check=None):
        # Python host injection only. HTTP clients cannot supply a model transport or JSON replies.
        if model_port is not None and (not callable(model_port) or not isinstance(getattr(model_port,"name",None),str) or not model_port.name.strip()):
            raise TypeError("模型接口缺少名称或不可调用。")
        self._port = model_port
        self.authorization_check = authorization_check
        self.runtime = project_runtime(path)
        self.config = getattr(dialogue, "config", None) or ModelConfig.from_env()
        self._model = model_port.name if model_port is not None else self.config.model
        self.allow_guidance = allow_guidance is True
        self.path, self.role, self.dialogue = Path(path), role, dialogue
        self.writer = self.runtime.writer
        self._hierarchy_job = self.runtime.hierarchy_job
        self.raw = SessionRecords(self.path.with_suffix(".memory-turns.sqlite3"))
        self.maintenance = Maintenance(self.path, self._maintenance_rows, self._maintenance_model,
                                       connection=self._connection)

    def _connection(self):
        try:
            authorize(self.authorization_check)
        except PermissionError:
            # Revocation also makes the background worker's connection expire.
            return None
        if self.role != "member":
            return None
        if self._port is not None:
            return self._port
        if hasattr(self.dialogue, "connection"):
            return self.dialogue.connection
        return getattr(self.dialogue, "key", None) or None

    def model_status(self):
        authorize(self.authorization_check)
        if self.role != "member":
            raise PermissionError()
        profile = (dict(provider="injected", model=self._model, host="", requires_key=False)
                   if self._port is not None else self.config.public())
        return dict(profile, connected=self._connected(), metrics=self.runtime.snapshot())

    def stop_maintenance(self):
        """Stop dispatch on disconnect, credential change or service shutdown."""
        self.maintenance.stop()

    def _maintenance_rows(self):
        docs = self._sources("team")
        rows = Cycle(self.path, "team").filtered(self._store("team").visible(docs))
        if self.role not in ("member","newcomer") or docs != self._sources("team"):
            raise PermissionError("资料权限已变化")
        return rows

    def _maintenance_model(self, kind, system, payload):
        grant = self._connection()
        if grant is None:
            raise PermissionError()
        name = {"consolidate":"知识归纳", "topic_refresh":"专题刷新"}[kind]
        with self.raw.turn(uuid4().hex, agent_name=name, model=self._model) as rec:
            def send():
                if self._connection() is not grant:
                    raise PermissionError()
                return self._send(rec, system, payload, stage=kind, grant=grant)
            return rec.call("memory."+kind, dict(instructions=system, context=payload), send)

    def _maintain(self, action, v):
        worker = self.maintenance
        if action == "maintenance":
            return worker.status()
        if action == "maintenance_stop":
            self.stop_maintenance()
            return worker.status()
        if v.get("checked") is not True or v.get("send") is not True or not self._connected():
            raise ValueError("请先连接模型并明确确认本次知识维护的发送范围。")
        if v.get("initialize") is True:
            worker.journal.reserve(self._maintenance_rows(), initialize=True)
        if action == "maintenance_start":
            worker.start()
            return worker.status()
        report = worker.run(retry=action=="maintenance_retry")
        return dict(worker.status(), **report)

    def _topics(self, action, v):
        grant = self._connection()
        role = self.role
        model = None
        if action == "topic_refresh" and v.get("send") is True:
            if grant is None:
                raise ValueError("请先连接模型，或改为本机刷新。")
            def model(system, payload):
                if self._connection() is not grant:
                    raise PermissionError()
                return self._maintenance_model("topic_refresh", system, payload)
        def read():
            if self.role != role or (model and self._connection() is not grant):
                raise PermissionError()
            return self._maintenance_rows()
        result = self.maintenance.topics.route(action, v, read, member=role=="member", model=model)
        if action in ("topic_start","topic_decide"):
            self.maintenance.wake()
        return result

    def _connected(self):
        return self._connection() is not None

    def _send(self, rec, system, payload, *, stage="review", grant=None, guard=None):
        if grant is None:
            grant = self._connection()

        def check():
            if guard:
                guard()
            if grant is None or self._connection() is not grant:
                raise PermissionError("模型连接或授权已变化。")

        check()
        connection = (grant if self._port is not None or isinstance(grant, Connection)
                      else Connection(self.config, grant))
        with self.runtime.measure(stage, connection, check) as call:
            if self._port is not None:
                call.stats["attempts"] += 1
                result = self._port(system, payload)
            else:
                result = _flash(call, rec, system, payload)
            check()
            return result

    def _store(self, space):
        return MemoryStore(self.path.with_suffix(f".memory-{space}.sqlite3"))

    def _taxonomy(self, space):
        return Taxonomy(self.path.with_suffix(f".taxonomy-{space}.sqlite3"))

    def _observations(self, action, values, store, cycle):
        journal = self.maintenance.journal
        role = self.role
        grant = self._connection()
        def read():
            if self.role != role or (action=="consolidate" and self._connection() is not grant):
                raise PermissionError()
            return cycle.filtered(store.visible(self._sources("team")))
        if action == "observations":
            before = read()
            result = journal.view(before, member=self.role=="member")
            if before != read():
                raise PermissionError("资料范围已变化")
            return result
        if action == "observation_start":
            if values.get("checked") is not True:
                raise ValueError("须确认现有知识作为首批记录")
            return dict(registered=journal.reserve(read(), initialize=True))
        if action == "observation_decide":
            status=journal.decide(read, values.get("seq"), checked=values.get("checked"),
                        decision=values.get("decision"), authority=values.get("authority_checked"))
            self.maintenance.wake()
            return dict(status=status)
        if values.get("send") is not True or not self._connected():
            raise ValueError("须确认本次归纳允许使用已连接模型")
        def model(system, payload):
            if self._connection() is not grant:
                raise PermissionError()
            return self._maintenance_model("consolidate",system,payload)
        return journal.next(read, model)

    def _sources(self, space):
        authorize(self.authorization_check)
        if space == "demo":
            return {k:v for case in examples() for k,v in documents(case).items()}
        if not self.raw.path.exists():
            return {}
        # 仅专用档案中明确交给团队的成员原话。模型输出、历史对话、外部文件均无此授权。
        with closing(sqlite3.connect(self.raw.path)) as db:
            # The maintenance thread can see a freshly created session file
            # before setup commits the event table. No grants exist yet.
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                return {}
            rows = db.execute("""SELECT session, body FROM events WHERE thread='primary'
              AND json_extract(body,'$.type') IN ('user.message','local.release','local.withdraw')
              ORDER BY seq""")
            utterances, allowed = {}, {}
            for session, body in rows:
                e = json.loads(body)
                if e["type"] == "user.message":
                    utterances[session] = e["content"][0]["text"]
                elif e["type"] == "local.withdraw":
                    allowed.pop(e["source"], None)
                else:
                    text = utterances.get(session)
                    if text and e["source"] == "对话-" + _digest([text, session])[:20]:
                        allowed[e["source"]] = text
        return {k:_transcript(k, text) for k,text in allowed.items()}

    def _generation_scope(self, store, cycle):
        """Give each long-running job one versioned, authorized working set."""
        from team_memory.hierarchy_workflow import current_scope

        grant = self._connection()
        if grant is None:
            raise PermissionError()

        def read():
            if self._connection() is not grant:
                raise PermissionError("模型连接或授权已变化。")
            docs = self._sources("team")
            scope, rows = current_scope(store, cycle, docs, self.maintenance.journal)
            state = self._taxonomy("team").state(scope, docs)
            return docs, rows, {k: state[k] for k in ("classes", "relations", "active")}

        with self.writer:
            docs, rows, catalog = read()
            signature = _digest([rows, catalog])
            revision = self.runtime.revision

        def guard():
            with self.writer:
                # A pause and recovery between checks can leave identical rows.
                if revision != self.runtime.revision:
                    raise PermissionError("复核或撤回记录已变化，请重新核对。")
                current, visible, definitions = read()
                if docs != current or _digest([visible, definitions]) != signature:
                    raise PermissionError("来源、可见判断或本体定义已变化，请重新核对。")
        return docs, rows, catalog, guard

    def _scan(self, v, store, cycle):
        if v.get("lab") is True:
            raise PermissionError()
        _, rows, _, guard = self._generation_scope(store, cycle)

        @contextmanager
        def publish():
            with self.writer:
                guard()
                yield

        with self.raw.turn(uuid4().hex, agent_name="复盘", model=self._model) as rec:
            def audit(system, payload):
                guard()
                return rec.call("memory.review", dict(instructions=system, context=payload),
                                lambda: self._send(rec, system, payload, stage="scan", guard=guard))
            review = cycle.scan(rows, force=True, model=audit, publish=publish)
            guard()
            if v.get("consolidate") is True:
                review["consolidation"] = self._observations("consolidate", v, store, cycle)
            return review

    def _remodel(self, v, store, cycle):
        from team_memory.memory_remodel import context, draft, save
        if v.get("send") is not True:
            raise PermissionError()
        owner = _text(v.get("id"), 100)
        docs, rows, catalog, guard = self._generation_scope(store, cycle)
        row = next((r for r in rows if r["id"] == owner), None)
        if row is None:
            raise PermissionError()
        atoms = store.existing(docs, allowed_ids={owner})
        with self.raw.turn(uuid4().hex, agent_name="本体补建", model=self._model) as rec:
            def send(system, payload):
                guard()
                return rec.call("memory.05.remodel", dict(instructions=system, context=payload),
                                lambda: self._send(rec, system, payload, stage="remodel", guard=guard))
            proposals, reason = draft(row["question"], atoms, context(catalog, owner), send)
            with self.writer:
                guard()
                count = save(store, owner, atoms, proposals)
                rec.event("local.remodel", owner=owner, new=count)
        return dict(created=count, proposed=len(proposals), reason=reason)

    def _live(self, v, store, cycle):
        question = _text(v.get("question"), 500)
        message = _text(v.get("message"), 3000)
        if v.get("send") is not True or not self._connected():
            raise ValueError("请连接模型并确认本轮材料和核对所需的旧判断可以发送。")
        session = uuid4().hex
        code = "对话-" + _digest([message, session])[:20]
        current, active, catalog, guard = self._generation_scope(store, cycle)
        ids = {r["id"] for r in active}
        old = store.existing(current, allowed_ids=ids)
        fresh = {code:_transcript(code, message)}
        # 同一段话可围绕其他问题再次分析。若此前撤回过，则新授权使用新编号。
        for existing_id, doc in current.items():
            if doc.current == fresh[code].current:
                code, fresh = existing_id, {existing_id:doc}
                break
        with self.raw.turn(session, agent_name="Lead", model=self._model) as rec:
            rec.user(message)
            rec.event("local.scope", question=question, source=code)
            errors = threading.Event()
            def request(slot, system, payload):
                if errors.is_set():
                    raise ValueError("本轮已停止。")
                if slot == FIELDS["planner"]:
                    system += ("\n团队成员已请求核查材料并整理为待复核的知识草稿。"
                               "“问题”只限定主题，问句不表示只做核查。"
                               "有材料且允许整理时，请安排整理，证据是否充分由后续核查判断。")
                try:
                    guard()
                    return rec.call("memory."+slot, dict(instructions=system, context=payload),
                                    lambda:self._send(rec, system, payload, stage="form."+slot, guard=guard))
                except Exception:
                    errors.set()
                    raise
            from formation.ontology_pairs import approved_index
            from team_memory.memory_graph import build_graph
            definitions = {k: catalog[k] for k in ("classes", "relations")}
            index = approved_index(build_graph(active, catalog))
            try:
                out = workflow(question, fresh, {**current, **fresh}, old, request,
                               taxonomy=definitions, direct_groups=True, approved_index=index)
            finally:
                guard()
            brief = out["简报"]
            rec.event("local.workflow", summary=brief, steps=out["轨迹"])
            if not errors.is_set() and brief["结束原因"] == "本轮不整理":
                raise ValueError("主控本轮只安排了材料核查，未安排整理，未提交草稿。")
            if errors.is_set() or not brief["草稿已交回"]:
                raise ValueError("模型调用不完整或没有可核的判断，未提交草稿。请检查连接、材料与问题。")
            with self.writer:
                guard()
                batch = store.save_draft(out, {**current, **fresh})
                rec.event("local.reuse" if code in current else "local.release", source=code, batch=batch)
            return self._summary(batch, brief)

    @staticmethod
    def _summary(batch, brief):
        return dict(batch=batch, calls=brief["模型调用"], proposed=brief["结论数"],
                    ontology_pairs=brief.get("本体对照数", 0), extra_pairs=brief.get("本体补查数", 0),
                    extra_links=brief.get("补查关联提案数", 0), limited=brief.get("本体补查截断", False),
                    linked=brief["关联提案数"], isolated=brief["本体隔离数"],
                    held=len(brief["暂缓"]), missing=bool(brief["分析缺口"]))

    def _feedback(self, space, *, record=None, vote=None, allowed=None):
        # 仅记问题指纹、引用版本和选项，反馈不能改变原判断或授权。
        with closing(sqlite3.connect(self.path.with_suffix(f".feedback-{space}.sqlite3"))) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS uses(
                id TEXT PRIMARY KEY, qhash TEXT, role TEXT, outcome TEXT, refs TEXT,
                choice TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            if record:
                token = uuid4().hex
                db.execute("INSERT INTO uses(id,qhash,role,outcome,refs) VALUES(?,?,?,?,?)",
                           (token, record[0], self.role, record[1], json.dumps(record[2])))
                return token
            if vote:
                token, choice = vote
                row = db.execute("SELECT refs FROM uses WHERE id=? AND role=?", (token,self.role)).fetchone()
                if not row or any(allowed.get(k) != v for k,v in json.loads(row[0]).items()):
                    raise PermissionError()
                db.execute("UPDATE uses SET choice=? WHERE id=?", (choice,token))
                return {"saved":True}
            return dict(db.execute("SELECT choice,count(*) FROM uses WHERE choice IS NOT NULL GROUP BY choice"))

    def _ask(self, space, v, rows, active=None, *, guard=None, graph=None):
        question, mode, limit = _question(v)
        grant = self._connection() if v.get("select") is True else None
        found = retrieve(question, rows, mode=mode, limit=limit, graph=graph)
        if v.get("select") is True:
            if space != "team" or grant is None or self._connection() is not grant:
                raise PermissionError()
            with self.raw.turn(uuid4().hex, agent_name="回答核对", model=self._model) as rec:
                def send_checked(name, system, payload):
                    if guard is not None:
                        guard()
                    return self._send(rec, system, payload, stage=name, grant=grant)
                def task_port(name):
                    def send(system,payload):
                        return rec.call("memory."+name,dict(instructions=system,context=payload),
                                        lambda:send_checked(name,system,payload))
                    return send
                if active is not None:
                    from team_memory.memory_reason import reason
                    result=reason(question,found,active,planner=task_port("propose"),
                                  writer=task_port("write"),reviewer=task_port("verify"),
                                  lookup=lambda q:_supplement(q,rows,found,mode,limit,graph),
                                  record=lambda k,**data:rec.event("local.reason."+k,**data))
                    rec.event("local.interpret_scope", versions={r["id"]:r["version"] for r in rows
                                                                 if r["id"] in result["used_ids"]})
                elif v.get("interpret") is True:
                    result, found = reviewed_answer(question, found, rows, port=task_port,
                        graph=graph, guard=guard, limit=limit, supplement=v.get("followup", True) is True)
                    if result.get("appeal"):
                        rec.event("local.appeal", state=result["appeal"]["state"],
                                  reviews=len(result["appeal"]["reviews"]))
                    search = result.get("followup", {})
                    if search:
                        rec.event("local.followup", state=search["state"], added=search["added"])
                    if result["model_status"] == "applied":
                        rec.event("local.interpret_scope", retry=search.get("state") == "applied",
                                  shown=result.get("interpretation", {}).get("state") == "shown",
                                  versions={r["id"]:r["version"] for r in rows if r["id"] in result["used_ids"]})
                else:
                    result = answer(question, found, model=task_port("select"))
        else:
            result = answer(question, found)
        if graph is not None and found["mode"] != "exact":
            related = [dict(id=r["id"], version=r["version"], paths=r["paths"],
                            additional=r["via_graph"], claim=r["claim"], question=r["question"],
                            refs=r["refs"], limits=r["limits"], explanations=r["explanations"],
                            used=r["id"] in result["used_ids"]) for r in found["hits"] if r.get("paths")]
            result["graph"] = dict(nodes=len(graph["nodes"]), edges=len(graph["edges"]),
                                   related=related, added=sum(x["additional"] for x in related))
        if space == "team" and v.get("lessons") is True:
            from team_memory.memory_lessons import build_lessons
            by_id = {r["id"]:r for r in rows}
            candidates = [by_id[r["id"]] for r in found["hits"]]
            if v.get("select") is True and candidates:
                with self.raw.turn(uuid4().hex, agent_name="经验回顾", model=self._model) as trace:
                    def organize(system, payload):
                        if guard:
                            guard()
                        return trace.call("memory.lessons",dict(instructions=system,context=payload),
                                          lambda:self._send(trace,system,payload,stage="lessons",grant=grant))
                    result["lessons"] = build_lessons(question,candidates,model=organize)
            else:
                result["lessons"] = build_lessons(question,candidates)
        if grant is not None and self._connection() is not grant:
            raise PermissionError("模型连接已变化，请重新发起查阅。")
        used = {r["id"]:r["version"] for r in rows if r["id"] in result["used_ids"]}
        token = None
        if v.get("track") is True:
            token = self._feedback(space, record=(_digest(question), result["status"], used))
        return dict(result, query_id=token, mode=found["mode"], notice=found["notice"],
                    truncated=found["truncated"], matches=[{"claim":r["claim"],"match":r["match"],
                      "used":r["id"] in used} for r in found["hits"]])

    def route(self, action, v):
        authorize(self.authorization_check)
        space = v.get("space")
        if self.role not in ("member", "newcomer") or space not in ("demo", "team"):
            raise PermissionError()
        member = self.role == "member"
        if not member and (action not in ("state","ask","feedback","observations","topics") or v.get("select")):
            raise PermissionError()
        if action == "model_status":
            if space != "team":
                raise PermissionError()
            return self.model_status()
        self.path.parent.mkdir(exist_ok=True, parents=True)
        if action in ("maintenance","maintenance_start","maintenance_stop","maintenance_run","maintenance_retry"):
            if space != "team":raise PermissionError()
            return self._maintain(action, v)
        if action in ("topics","topic_start","topic_refresh","topic_decide"):
            if space != "team":raise PermissionError()
            return self._topics(action, v)
        store = self._store(space)
        cycle = Cycle(self.path, space)
        if action == "review_run":
            if (not member or space != "team" or v.get("send") is not True
                    or self._connection() is None or type(v.get("full", False)) is not bool):
                raise PermissionError()
            if not self._hierarchy_job.acquire(blocking=False):
                raise ValueError("已有复盘正在进行，请稍后再试。")
            try:
                from team_memory.unified_dream import run
                with self.raw.turn(uuid4().hex, agent_name="统一记忆复核", model=self._model) as rec:
                    return run(self, store, cycle, self._sources(space), self._taxonomy(space), rec,
                               full=v.get("full", False))
            finally:
                self._hierarchy_job.release()
        if action in ("hierarchy", "hierarchy_run", "hierarchy_decide"):
            if not member or space != "team":
                raise PermissionError()
            from team_memory.hierarchy_workflow import current_scope, run
            docs = self._sources(space)
            taxonomy = self._taxonomy(space)
            if action == "hierarchy_run":
                if v.get("send") is not True or self._connection() is None:
                    raise PermissionError()
                if not self._hierarchy_job.acquire(blocking=False):
                    raise ValueError("已有本体复盘正在处理。")
                try:
                    with self.raw.turn(uuid4().hex, agent_name="全局本体归纳与梦境复盘", model=self._model) as rec:
                        return run(self, store, cycle, docs, taxonomy, rec)
                finally:
                    self._hierarchy_job.release()
            with self.writer:
                scope, _ = current_scope(store, cycle, docs, self.maintenance.journal)
                if docs != self._sources(space) or self.role != "member":
                    raise PermissionError()
                if action == "hierarchy_decide":
                    return {"status": taxonomy.decide_hierarchy(scope, docs, _text(v.get("id"), 100),
                              v.get("decision"), checked=v.get("checked") is True)}
                result = taxonomy.hierarchy(scope, docs)
                if docs != self._sources(space) or self.role != "member":
                    raise PermissionError()
                return result
        if action in ("observations","observation_start","observation_decide","consolidate"):
            if space != "team":raise PermissionError()
            # Journal claims its own work. A network wait cannot block withdrawal.
            return self._observations(action,v,store,cycle)
        controls = ("cycle", "scan", "restore", "preview", "apply")
        if action == "remodel" or (action == "scan" and v.get("send") is True):
            if space != "team":
                raise PermissionError()
            if action == "remodel":
                return self._remodel(v, store, cycle)
            return self._scan(v, store, cycle)
        if action == "form" and space == "team":
            return self._live(v, store, cycle)
        if action in ("form", "decide", "withdraw", "taxonomy_decide") + controls:
            if not self.writer.acquire(blocking=action == "withdraw"):
                raise ValueError("已有一批材料正在处理，请稍后再试。")
            try:
                docs = self._sources(space)
                if action in controls:
                    if v.get("reason") and _clean(v["reason"]) != v["reason"]:
                        raise ValueError("请不要在原因中填写凭据。")
                    rows = store.visible(docs)
                    result=cycle.handle(action,v,rows)
                    if space=="team" and action in ("apply","restore"):
                        self.runtime.revision += 1
                        self.maintenance.wake()
                    return result
                if action == "taxonomy_decide":
                    active = ActiveDefinitions(store,{r["id"] for r in cycle.filtered(store.visible(docs))})
                    return {"status":self._taxonomy(space).decide(active, docs, v.get("id"),
                                                                  v.get("decision"), checked=v.get("checked"))}
                if action == "decide":
                    if v.get("decision")=="accept":
                        previous = next((x.get("previous_id") for x in store.pending(docs) if x["id"]==v.get("id")),None)
                        if previous and previous not in {x["id"] for x in cycle.filtered(store.visible(docs))}:
                            raise ValueError("原判断已暂停或发生变化，请先核对原因。")
                    status=store.decide(v.get("id"), v.get("decision"), docs, checked=v.get("checked"))
                    if space=="team" and status=="accepted":
                        self.maintenance.wake()
                    return {"status":status}
                if action == "withdraw":
                    if space != "team" or v.get("source") not in docs:
                        raise PermissionError()
                    with self.raw.turn(uuid4().hex, agent_name="授权", model="local") as rec:
                        rec.event("local.withdraw", source=v["source"])
                    self.runtime.revision += 1
                    self.maintenance.wake()
                    return {"withdrawn":True}
                case = next((x for x in examples() if x["id"] == v.get("case")), None)
                if not case:
                    raise ValueError("请选择样例。")
                out = replay(case)
                # Show the current selector separately. Its additional pairs
                # were never seen by the model that generated the archive.
                from formation.organizer_links import propose_links
                preview = propose_links(out["整理报告"], discover=True)
                result = self._summary(store.save_draft(out, docs), out["简报"])
                result["preview"] = preview.get("本体对照", [])
                result["atoms"] = {a["编号"]: a["完整陈述"] for a in preview["原子"]}
                return result
            finally:
                self.writer.release()
        docs = self._sources(space)
        visible = cycle.filtered(store.visible(docs))
        allowed = {r["id"] for r in visible}
        if action == "taxonomy":
            catalog = self._taxonomy(space).state(ActiveDefinitions(store, allowed), docs)
            if "term" in v:
                from team_memory.memory_taxonomy import scoped_matches
                catalog["scoped_matches"] = scoped_matches(catalog, _text(v["term"], 64))
            if docs != self._sources(space):
                raise PermissionError()
            return catalog
        if action == "history":
            versions = store.history(_text(v.get("id"), 100), docs)
            if docs != self._sources(space):
                raise PermissionError()
            return {"versions":versions}
        if action in ("ask", "graph"):
            if action == "graph":
                if space != "team":
                    raise PermissionError()
                v = {"space":space}
            graph = graph_view = None
            active=None
            guard=None
            projection=None
            rows=visible
            stale=[]
            if space=="team":
                journal=self.maintenance.journal
                # A review can leave the public raw view unchanged while other
                # records are still queued. Check the append-only journal too.
                def revision():
                    if not journal.path.is_file():return None
                    with journal.db() as db:
                        return db.execute("SELECT max(seq) FROM entry").fetchone()[0]
                seq, role, snapshot=revision(), self.role, _digest(visible)
                def guard():
                    latest=self._sources(space)
                    if (role!=self.role or latest!=docs or snapshot!=_digest(cycle.filtered(store.visible(latest)))
                            or revision()!=seq):
                        raise PermissionError("资料权限或归纳复核状态已变化，请重新查询。")
                    if graph_view is not None:
                        definitions=self._taxonomy(space).state(ActiveDefinitions(store, allowed), docs)
                        if any(definitions[k]!=graph_view[k] for k in ("active", "classes", "relations")):
                            raise PermissionError("本体定义或继承关系已变化，请重新查询。")
                stale=stale_records(visible,journal)
                # Explicit raw history lookup may still locate a replaced judgment.
                # Do not send a retired claim to the model as current knowledge.
                history=(v.get("organized") is False and v.get("select") is not True
                         and v.get("lessons") is not True)
                blocked={x["id"] for x in stale if x["blocked"] and not (history and x["kind"]=="replaced")}
                if v.get("organized") is True:
                    projection=journal.view(visible)
                elif "organized" not in v and journal.path.is_file():
                    # The regular search uses reviewed groups as soon as they are current.
                    candidate=journal.view(visible)
                    if candidate["fresh"]:projection=candidate
                if projection is not None:
                    allowed={g["main"]["id"] for g in projection["groups"]}
                allowed-=blocked
                rows=[r for r in visible if r["id"] in allowed]
                if (not history and v.get("mode","hybrid") == "hybrid" and v.get("graph", True) is True
                        and (projection is None or projection["fresh"])):
                    from team_memory.memory_graph import build_graph
                    graph_view = self._taxonomy(space).state(ActiveDefinitions(store,allowed),docs)
                    graph = build_graph(rows,graph_view)
                guard()
                if action == "graph":
                    if graph is None:
                        return dict(nodes=[],edges=[],statements={},pending=True)
                    return {k:graph[k] for k in ("nodes","edges","statements")}
            elif v.get("organized") is True:
                raise PermissionError()
            if v.get("reason") is True and (projection is None or projection["fresh"]):
                if space!="team" or not member or v.get("select") is not True or v.get("interpret") is not True or not self._connected():
                    raise PermissionError()
                active=(graph_view or self._taxonomy(space).state(ActiveDefinitions(store, allowed),docs))["active"]
            if projection is None:
                result = self._ask(space, v, rows, active, guard=guard, graph=graph)
            else:
                if projection["fresh"]:
                    result = self._ask(space, v, rows, active, guard=guard, graph=graph)
                    by_id={r["id"]:r for r in visible}
                    result["additional_sources"]=[
                        dict(main_id=g["main"]["id"], id=e["id"], version=e["version"],
                             refs=list(_references(by_id[e["id"]])))
                        for g in projection["groups"] if g["main"]["id"] in result["used_ids"]
                        for e in g["evidence"] if e["id"]!=g["main"]["id"] and e["id"] not in blocked]
                else:
                    result = _pending_quotes(v, [r for r in visible if r["id"] not in blocked])
                result.update(organized=True, fresh=projection["fresh"])
            if stale and (projection is None or projection["fresh"]):
                used=set(result["used_ids"])
                prior=[r for r in visible if r["id"] in blocked]
                if prior:
                    question, mode, limit = _question(v)
                    used.update(r["id"] for r in retrieve(question,prior,mode=mode,limit=limit)["hits"])
                flags=[x for x in stale if x["id"] in used]
                if flags:
                    result["stale"]=flags
                    warning="发现需要回查的历史判断。"+flags[0]["reason"]
                    result["notice"]=warning+result["notice"]
                    if not result["used_ids"]:
                        result["answer"]=warning+result["answer"]
                    elif set(result["used_ids"]) & {x["id"] for x in flags}:
                        result["status"]="clarify"
                        result["answer"]=warning+result["answer"]
            if active is not None and active!=self._taxonomy(space).state(ActiveDefinitions(store,allowed),docs)["active"]:
                raise PermissionError()
            if guard is None:
                latest = self._sources(space)
                if docs != latest or visible != cycle.filtered(store.visible(latest)):
                    raise PermissionError()
            task=v.get("task","qa")
            if not isinstance(task,str) or task not in ("qa","calculation","research"):
                raise ValueError("请选择知识问答、计算指导或理论研究。")
            scope=matched_scope(v["question"],result)
            result["permissions"]={op:assess(self.role,task,op,result,
                authorized=self.role=="member" and (space=="demo" or self.allow_guidance),scope_id=scope)
                for op in ("read","advise","execute")}
            if guard is not None:
                guard()
            return result
        if action == "feedback" and v.get("choice") in FEEDBACK:
            return self._feedback(space, vote=(_text(v.get("query_id"), 40), v["choice"]),
                                  allowed={r["id"]:r["version"] for r in visible})
        if action != "state":
            raise ValueError("未识别的记忆操作。")
        data = dict(member=member, visible=visible, pending=[], cases=[], sources=[], feedback={})
        if member:
            if self.writer.acquire(blocking=False):
                try:
                    try:
                        data["audit"] = cycle.scan(visible)
                    except (OSError,ValueError):
                        data["audit"] = {"summary":"梦境未完成，可到纠错与复盘中重试。已核判断仍可查询。"}
                finally:
                    self.writer.release()
            data.update(connected=self._connected(), pending=store.pending(docs),
                        feedback=self._feedback(space))
            for row in data["pending"]:
                if row.get("previous_id") and row["previous_id"] not in allowed:
                    row["can_accept"] = False
                    row["blockers"].append("原判断已暂停或发生变化。")
            if space == "demo":
                data["cases"] = [{k:v for k,v in x.items() if k != "calls"} for x in examples()]
            else:
                data["sources"] = [dict(id=k, preview=doc.current[0]["原话"][:55])
                                   for k, doc in docs.items()]
        if docs != self._sources(space):
            raise PermissionError()
        return data
