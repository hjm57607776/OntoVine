"""从本轮获准的正式判断重建 05 可用定义。单独存审议结果，不复制原文。

调用方负责成员身份、写入互斥和当前授权。来源、提案和其依据均来自
MemoryStore.taxonomy_sources。外部只能提交提案编号和决定。重新读取时
校验通过的依赖仍是原编号，不能把同名的新类别换入已核过的关系。
"""
from contextlib import closing, contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import sqlite3

from formation.organizer_ontology import _catalog, _incomplete
from team_memory.memory_graph import _current
from team_memory.ontology import REMINDERS, Vocabulary, norm, rank
from team_memory.term_candidates import multiple_senses


def _id(raw):
    data = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "T" + sha256(data.encode()).hexdigest()[:32]


def _shape(kind, candidate):
    """只忽略本批的依据编号，连含义、上位、端点、约束都必须逐字相同。"""
    return _id([kind, {k: v for k, v in candidate.items() if k != "依据"}])


def _proposals(store, docs):
    from team_memory.memory_cycle import ActiveDefinitions
    if isinstance(store, ActiveDefinitions):
        proposals, suspended = store._taxonomy_snapshot(docs)
    else:
        proposals, suspended = store.taxonomy_sources(docs), {}
    entries, batches = {}, {}
    for p in proposals:
        candidate, kind = p["候选"], p["类型"]
        evidence, used = p["依据明细"], p["used_ids"]
        if (not used or not evidence or not p["batch_id"]
                or set(candidate["依据"]) != {e["编号"] for e in evidence}
                or not _current(candidate)
                or not all(_current(e) and _current(e["来源"]) and e["原话依据"]
                           and all(map(_current, e["原话依据"])) for e in evidence)):
            continue
        ident = _id(p)
        batches[ident] = p["batch_id"]
        blocked = []
        if p["隔离"] is not False or "暂缓采用" in p["建议"]:
            blocked.append("05 已隔离或暂缓此项，需回查原提案。")
        if missing := _incomplete(kind, candidate):
            blocked.append(missing)
        entries[ident] = dict(id=ident, kind=kind, candidate=candidate, evidence=evidence,
                              used_ids=used, suggestion=p["建议"], blockers=blocked, warnings=[],
                              can_accept=False)
    return entries, batches, suspended


def _check_name(name, catalog, notices, alias_of=None, *, item=None):
    if not norm(name):
        raise ValueError("名称不能为空。")
    similar = []
    for existing in catalog.values():
        if any(norm(name) == norm(other) for other in [existing["label"], *existing["aliases"]]):
            raise ValueError("与在用名称或别名重复。请核对含义，不自动合并。")
    # Input excerpts are provided by the authorized Store view. Keep only pointers in the result.
    evidence=[]
    if item is not None:
        for block in item["evidence"]:
            for ref in block["原话依据"]:
                if not all(ref.get(k, True) is True for k in ("可读","有效","可见")):continue
                source=ref.get("材料编号")
                if not source or not ref.get("版本") or not ref.get("位置"):continue
                evidence.append(dict(source=f"{source} v{ref['版本']} · {ref['位置']}",text=ref.get("摘句")))
    hits=rank(catalog, name, evidence=evidence)
    if item is not None:item["matches"]=hits
    for hit in hits:
        if hit["same"] and hit["key"] != alias_of:
            raise ValueError(f"词表已有同义项「{hit['label']}」。若含义不同，请先核实并加上限定。")
        if hit.get("weak"):
            warning="可能有多种含义，需限定适用范围。" if hit["ambiguous"] else "请对照原件再确认。"
            notices.append(f"「{name}」可能对应「{hit['label']}」，根据{hit['basis']}（{hit['source']}）。仅供核查，{warning}")
        else:similar.append(hit["label"])
    if similar:
        notices.append("请核对近名“" + "”、“".join(similar[:5]) + "”的定义及适用范围。")
    if not alias_of and any(h.get('ambiguous') for h in hits):
        raise ValueError("简称有多种可能含义，请加上领域限定词，或使用限定场景的别名。")


def _trial(item, classes, relations, hierarchy=None):
    """先在副本中试用。返回依赖的已审编号和通过 05 自身校验的类库。"""
    kind, row, warnings = item["kind"], item["candidate"], item["warnings"]
    sc, _ = _catalog(classes, relations)
    next_classes, next_relations = list(classes), list(relations)
    deps = []

    def resolve(name, group="concepts"):
        # 只接受本名。拼写相似或局部别名不足以证明端点相同。
        for key, obj in sc[group].items():
            if obj["label"] == name:
                deps.append(key)
                return key
        raise ValueError(f"请先核准「{name}」的定义。")

    if kind == "概念":
        if row.get("类型", "类别") != "类别":
            raise ValueError("实例或类型不明的词不能登记为类别。")
        _check_name(row["名称"], sc["concepts"], warnings, item=item)
        if any(norm(a["原词"]) == norm(row["名称"]) for c in classes for a in c.get("限定别名", [])):
            raise ValueError("此名称已作限定别名，请先区分含义。")
        parent = resolve(row["上位"]) if row["上位"] else ""
        if any(norm(c["含义"]) == norm(row["含义"]) for c in classes):
            warnings.append("存在含义相同的类别，请先核对是否只是另一种叫法。")
        # 没有结构化要素时只保存原定义。以类别名区分继承链上的不同定义。
        fields = row.get("要素", dict(定义={row["名称"]: row["含义"]}, 属性={}, 关系={}, 约束={}))
        next_classes.append(dict(编号=item["id"], 名称=row["名称"], 含义=row["含义"],
                                 别名=[], 上位=parent, **deepcopy(fields)))
    elif kind == "关系":
        _check_name(row["名称"], sc["relations"], warnings, item=item)
        next_relations.append(dict(编号=item["id"], 名称=row["名称"], 别名=[],
                                   起点=resolve(row["起点"]), 终点=resolve(row["终点"]),
                                   **({"含义":row["含义"]} if row.get("含义") else {})))
    elif kind == "别名":
        key = resolve(row["对应"])
        _check_name(row["原词"], sc["concepts"], warnings, alias_of=key,item=item)
        if not row["范围"]:
            raise ValueError("别名的适用范围尚未核清。")
        i = next(i for i, obj in enumerate(classes) if obj["编号"] == key)
        updated = next_classes[i] = deepcopy(classes[i])
        if any(norm(a["原词"]) == norm(row["原词"]) and norm(a["范围"]) == norm(row["范围"])
               for c in classes for a in c.get("限定别名", [])):
            raise ValueError("此范围已有相同别名，请核对其对应的类别。")
        if norm(row["范围"]) in ("通用", "全局", "不限", "所有场景","全局通用","全部场景","global","all","通用场景"):
            if multiple_senses(row["原词"]) or any(h.get("weak") and h["key"]!=key for h in item["matches"]):
                raise ValueError("简称可能对应不同含义，禁止直接设为通用别名，请明确具体适用范围。")
            if any(norm(a["原词"]) == norm(row["原词"])
                   for c in classes for a in c.get("限定别名", [])):
                raise ValueError("同名局部别名已存在，请先核对范围。")
            updated["别名"].append(row["原词"])
            warnings.append("请确认依据支持跨场景使用此别名。")
        else:
            updated.setdefault("限定别名", []).append(dict(原词=row["原词"], 范围=row["范围"]))
            warnings.append("仅保留原有范围，不加入通用别名。")
    elif kind == "说法":
        rel = sc["relations"][resolve(row["关系"], "relations")]
        for field, end in (("主语", "left"), ("宾语", "right")):
            key = resolve(row[field])
            if rel[end] not in Vocabulary.lineage(sc, key):
                raise ValueError(f"{field}与关系方向或端点类别不符。")
            # Record the exact independent approval when this assertion needs
            # a subsequently inferred parent, not just matching endpoint names.
            while hierarchy and key != rel[end]:
                if key in hierarchy:
                    deps.append(hierarchy[key])
                key = sc["concepts"][key]["parent"]
        if row.get("极性") not in ("肯定", "否定"):
            raise ValueError("请先核清说法的肯定或否定。")
        warnings.append("仅核对这条带限定的说法。它不会成为类别公理，也不增加证据。")
    else:
        raise ValueError("未知提案类型。")
    _catalog(next_classes, next_relations)
    return sorted(set(deps)), next_classes, next_relations


def _assess(item, classes, relations, hierarchy=None):
    if not item["blockers"]:
        try:
            return _trial(item, classes, relations, hierarchy)
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            item["blockers"].append(str(exc) if isinstance(exc, ValueError) else "请复核提案结构。")
    return None


def _warnings(classes, relations):
    warnings = []
    for group, name, size in (("concepts", "概念", len(classes)), ("relations", "关系", len(relations))):
        if size >= REMINDERS[group]:
            warnings.append(f"已有 {size} 项{name}，建议检查分组和近名，仍可继续核准。")
    for c in classes:
        total = len(c["别名"]) + len(c.get("限定别名", []))
        if total >= 12:
            warnings.append(f"「{c['名称']}」有 {total} 个别名，建议核对重复和适用范围。")
    return warnings


def _refreshes(entries, batches, suspended, reviews):
    """现行重复提案只能更新已核定义的出处。每份原子须有同批已核说法
    独立使用同一份依据，且审批时明确依赖这个定义编号。绝不拆开多依据说法。
    """
    approved = {k: deps for k, (status, deps) in reviews.items() if status == "accepted"}
    wanted = {shape: key for key, shape in suspended.items() if key in approved}
    if not wanted:
        return {}
    witnesses = {}
    for key, deps in approved.items():
        item = entries.get(key)
        if (not item or item["kind"] != "说法" or item["blockers"]
                or len(item["evidence"]) != 1):
            continue
        for dep in deps:
            # 同一原子可支撑多个关系。后审的说法失效时，其他说法仍可独立印证。
            witnesses.setdefault((dep, batches[key], _id(item["evidence"][0])), set()).add(key)
    options = {}
    for key, item in entries.items():
        if key in reviews or item["kind"] not in ("概念", "关系") or item["blockers"]:
            continue
        original = wanted.get(_shape(item["kind"], item["candidate"]))
        if not original:
            continue
        support = [witnesses.get((original, batches[key], _id(e)), set()) for e in item["evidence"]]
        # 同批同一份原子依据的所有说法必须归属完全相同的判断，不能拼凑所有者。
        if any(len({frozenset(entries[k]["used_ids"]) for k in group}) != 1 for group in support):
            continue
        if set(item["used_ids"]) != {
                owner for group in support for k in group for owner in entries[k]["used_ids"]}:
            continue
        options.setdefault(original, []).append((key, support))
    return options


def _reviewed(reviews, entries, selected):
    classes, relations, active, paused = [], [], [], []
    for key, (status, saved) in reviews.items():
        if status != "accepted":
            continue
        source = selected.get(key, key)
        if source not in entries:
            continue
        item = deepcopy(entries[source])
        if source != key:
            item.update(id=key, refreshed_from=source)
            item["warnings"].append("原依据有暂停项，沿用已核定义编号，改用现行同定义提案及已核说法的依据。")
        trial = _assess(item, classes, relations)
        if not trial or trial[0] != saved:
            item["blockers"].append("原先核准的依赖已变化，此项暂停使用。")
            paused.append(item)
            continue
        _, classes, relations = trial
        active.append(item)
    return classes, relations, active, paused


def _state(db, snapshot, store=None, docs=None, *, rows=None):
    entries, batches, suspended = snapshot
    reviews = {k: (s, json.loads(d)) for k, s, d in
               db.execute("SELECT id,status,deps FROM reviews ORDER BY rowid")}
    options = _refreshes(entries, batches, suspended, reviews)
    # 说法的其他依赖也可能失效。剔除不能印证的备选，直至剩余支持均在用。
    while True:
        selected = {k: choices[0][0] for k, choices in options.items() if choices}
        classes, relations, active, paused = _reviewed(reviews, entries, selected)
        valid = {v["id"] for v in active}
        # 审批顺序保证依赖在前。先换掉未通过审议的最早定义，再检查下游。
        # 同时剔除会把仅因这次上游选择而暂停的有效关系也永久丢掉。
        failed = next((k for k in reviews if k in selected and k not in valid), None)
        if failed is not None:
            options[failed].pop(0)
            continue
        invalid = [k for k in selected if not all(group & valid for group in options[k][0][1])]
        if not invalid:
            break
        for k in invalid:
            options[k].pop(0)
    hierarchy = {}
    if db.execute("SELECT 1 FROM hierarchies WHERE status='accepted' LIMIT 1").fetchone():
        from team_memory.memory_hierarchy import current_rows, project
        rows = current_rows(store, docs) if rows is None else rows
        # A previously accepted assertion may have used a separately approved
        # parent. Recover only its exact dependency chain, never a lookalike.
        for _ in range(len(classes)):
            added = project(db, classes, relations, active, rows)
            if not added:
                break
            hierarchy.update(added)
            for old in paused[:]:
                key = old["id"]
                if old["kind"] != "说法" or key not in entries:
                    continue
                item = deepcopy(entries[key])
                trial = _assess(item, classes, relations, hierarchy)
                if trial and trial[0] == reviews[key][1]:
                    paused.remove(old)
                    active.append(item)
    pending = []
    for key, item in entries.items():
        if key in reviews:
            continue
        if trial := _assess(item, classes, relations, hierarchy):
            item["dependencies"], item["can_accept"] = trial[0], True
        pending.append(item)
    return dict(pending=pending, active=active, paused=paused, classes=classes, relations=relations,
                warnings=_warnings(classes, relations))


def scoped_matches(view, term):
    """Search only the authorized, current scoped aliases. Never expand global matches."""
    if not isinstance(term, str):
        raise ValueError("请填写简称。")
    q = norm(term)
    if not q:
        return []
    scoped = {(c["名称"], a["原词"], a["范围"]) for c in view["classes"]
              for a in c.get("限定别名", []) if norm(a["原词"]) == q}
    hits = []
    for item in view["active"]:
        if item["kind"] != "别名" or item.get("blockers"):
            continue
        c = item["candidate"]
        if (c["对应"], c["原词"], c["范围"]) not in scoped:
            continue
        refs = [ref for block in item["evidence"] for ref in block["原话依据"]]
        if not refs or not all(ref.get("材料编号") and ref.get("位置") and ref.get("版本")
                               and all(ref.get(k, True) is True for k in ("可见", "有效", "可读"))
                               for ref in refs):
            continue
        pointers = dict.fromkeys(f"{r['材料编号']} v{r['版本']} · {r['位置']}" for r in refs)
        hits.append(dict(term=c["原词"], label=c["对应"], scope=c["范围"], source=" / ".join(pointers)))
    ambiguous = len({(r["label"], r["scope"]) for r in hits}) > 1
    return [dict(row, ambiguous=ambiguous) for row in hits]


class Taxonomy:
    """每个空间单独的审议文件。后续建模通过 context 取得当前有效的只读副本。"""

    def __init__(self, path):
        self.path = path
        with self._connect() as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables - {"reviews", "hierarchies"}:
                raise ValueError("请为本体审议使用独立的库文件。")
            db.execute("""CREATE TABLE IF NOT EXISTS reviews(
                id TEXT PRIMARY KEY, status TEXT NOT NULL CHECK(status IN ('accepted','rejected','retired')),
                deps TEXT NOT NULL, changed TEXT DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS hierarchies(
                id TEXT PRIMARY KEY, status TEXT NOT NULL
                  CHECK(status IN ('pending','accepted','rejected','retired')),
                manifest TEXT NOT NULL, added TEXT DEFAULT CURRENT_TIMESTAMP,
                changed TEXT DEFAULT CURRENT_TIMESTAMP)""")

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def state(self, store, docs):
        with self._connect() as db:
            db.execute("BEGIN")
            return _state(db, _proposals(store, docs), store, docs)

    def stage_hierarchy(self, store, docs, induction, dream):
        """Host only. Validate the two complete model reports; never publish."""
        from team_memory.memory_hierarchy import stage
        with self._connect() as db:
            return stage(db, store, docs, induction, dream)

    def hierarchy(self, store, docs):
        from team_memory.memory_hierarchy import review
        with self._connect() as db:
            return review(db, store, docs)

    def decide_hierarchy(self, store, docs, ident, decision, *, checked=False):
        from team_memory.memory_hierarchy import decide
        with self._connect() as db:
            return decide(db, store, docs, ident, decision, checked=checked)

    def context(self, store, docs):
        view = self.state(store, docs)
        return {k: view[k] for k in ("classes", "relations")}

    def decide(self, store, docs, ident, decision, *, checked=False):
        if not isinstance(ident, str) or decision not in ("accept", "reject", "retire"):
            raise ValueError("请选择已有的本体提案和有效操作。")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            snapshot = _proposals(store, docs)
            view = _state(db, snapshot, store, docs)
            pool = view["active"] + view["paused"] if decision == "retire" else view["pending"]
            item = next((p for p in pool if p["id"] == ident), None)
            if not item:
                raise PermissionError("当前没有可处理的提案，请重新核对。")
            if decision == "accept" and (checked is not True or not item["can_accept"]):
                raise ValueError("请先核对定义、依赖及原话，并处理暂停原因。")
            status = {"accept": "accepted", "reject": "rejected", "retire": "retired"}[decision]
            if decision == "retire":
                db.execute("UPDATE reviews SET status=?,changed=CURRENT_TIMESTAMP WHERE id=?", (status, ident))
            else:
                db.execute("INSERT INTO reviews(id,status,deps) VALUES(?,?,?)",
                           (ident, status, json.dumps(item.get("dependencies", []))))
            # 批次索引的键覆盖所有现行提案的完整指纹，也核对暂停定义是否仍可见。
            if snapshot[1:] != _proposals(store, docs)[1:]:
                raise PermissionError("核对期间来源已变化，请刷新。")
            return status
