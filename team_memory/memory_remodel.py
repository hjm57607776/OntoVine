"""补建只新增 05 草案。绑定整条主判断及全部附注，重读时从现有授权快照复原摘句。"""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

from formation.direct_groups import ONTOLOGY
from formation.organizer_ontology import propose_ontology
from team_memory.memory_store import _digest, _json, _ontology


def _path(store):
    return Path(store.path).with_suffix(".remodel.sqlite3")


def context(state, owner):
    """Use only approved definitions of the current owner's own statements."""
    used = set()
    for item in state["active"]:
        if item["kind"] == "说法" and item["used_ids"] == [owner]:
            c = item["candidate"]
            used.update((c["主语"], c["宾语"], c["关系"]))
    return dict(classes=state["classes"], relations=state["relations"], bindings=sorted(used))


def _include_definitions(payload, catalog, names):
    # Keep both endpoints and their ancestors together, even when language or
    # a change of wording prevented lexical recall. No earlier judgment text.
    classes = {c["编号"]: c for c in catalog["classes"]}
    rels = [r for r in catalog["relations"] if r["名称"] in names]
    stack = [k for k, c in classes.items() if c["名称"] in names]
    stack.extend(r[f] for r in rels for f in ("起点", "终点"))
    keep = set()
    while stack:
        key = stack.pop()
        if key in keep:
            continue
        keep.add(key)
        if parent := classes[key].get("上位"):
            stack.append(parent)
    for key, pinned in (("已有类", [c for k, c in classes.items() if k in keep]), ("已有关系", rels)):
        present = {item["编号"] for item in pinned}
        payload[key] = deepcopy(pinned) + [item for item in payload[key] if item["编号"] not in present]


def draft(question, atoms, catalog, send):
    def request(system, payload):
        if catalog.get("bindings"):
            _include_definitions(payload, catalog, catalog["bindings"])
        return send(system + ONTOLOGY, payload)
    report = propose_ontology(dict(问题=question, 原子=atoms, 待核=[], 允许直接写入=False),
                              model=request, classes=catalog["classes"], relations=catalog["relations"])
    proposals = _ontology(report, {a["编号"]:a for a in atoms})
    return proposals, report["本体核验"].get("暂停原因", "")


def _pin(owner, atoms):
    return _digest([owner, sorted(atoms, key=lambda a:a["编号"])])


def save(store, owner, atoms, proposals):
    if not proposals:
        return 0
    pin = _pin(owner, atoms)
    with closing(sqlite3.connect(_path(store))) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS proposals (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, pin TEXT NOT NULL, body TEXT NOT NULL)""")
        # 同一次 05 的定义和说法须能互相印证。不能跨两次补建拼接依据。
        # 整批保存并验指纹，单项审议仍由 Taxonomy 按提案内容分别编号。
        batch = sorted({_json(p): p for p in proposals}.values(), key=_json)
        body = batch[0] if len(batch) == 1 else batch
        key = "R"+_digest([pin, body])
        db.execute("INSERT OR IGNORE INTO proposals VALUES(?,?,?,?)", (key, owner, pin, _json(body)))
        return len(batch) if db.total_changes else 0


def sources(store, current):
    path = _path(store)
    if not path.exists():
        return
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA query_only=ON")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='proposals'").fetchone():
            return
        for ident, owner, pin, body in db.execute("SELECT id,owner,pin,body FROM proposals ORDER BY rowid"):
            if owner not in current:
                continue
            atoms = list(current[owner].members.values())
            if _pin(owner, atoms) != pin:
                continue
            batch = json.loads(body)
            if ident != "R"+_digest([pin, batch]):
                continue
            lookup = {a["编号"]:a for a in atoms}
            # 旧库和只有一项的补建仍按单条读取，沿用原有审批编号。
            proposals = [batch] if isinstance(batch, dict) else batch
            if not all(set(p["依据"]) <= lookup.keys() for p in proposals):
                continue
            for p in proposals:
                refs = [{k:lookup[a][k] for k in ("编号","版本","来源","原话依据")} for a in p["依据"]]
                yield dict(batch_id=ident, 类型=p["类型"], 候选=p["候选"], 隔离=p["隔离"],
                           建议=p["建议"], 依据明细=refs, used_ids=[owner])
