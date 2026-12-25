"""第三阶段的本地审阅库。宿主传入真实 08 报告和每次获准的 from_document 映射。

库文件、报告来源、操作者身份和审阅权限由宿主保护。不能把请求体或模型回复
当作报告、授权或人工确认。库中只有定稿前的结构快照和逐条决议。读取时从原件
还原摘句，再核对绑定。05 的提案始终仅供核对，不能据此创建正式类别。
"""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import sqlite3
from typing import NamedTuple

from formation.input_snapshot import InputSnapshot
from formation.organizer_compare import _atoms, _attach_notes
from formation.organizer_composite import compose_memory
from formation.organizer_ontology import _draft as check_ontology
from formation.version_dependencies import _document, pin_record, review_versions


_ROLES = ("限制", "解释", "支持", "转述", "待核原话")
_DENIED = "没有可核验的授权记录，请重新取得原件及其版本。"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches(
    id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS judgments(
    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
    root TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    checked INTEGER NOT NULL DEFAULT 0, decided_at TEXT,
    UNIQUE(batch_id, root),
    CHECK(status IN ('pending', 'accepted', 'rejected')),
    CHECK(status != 'accepted' OR checked = 1)
);
CREATE INDEX IF NOT EXISTS by_status ON judgments(status, batch_id);
CREATE INDEX IF NOT EXISTS by_target ON judgments(root, status);
"""
# 本轮原子用 A 序号，跨轮修订以被审主句的持久编号 M… 为目标。只有人明确
# 采纳修订后，旧主句及同一旧版的其他待审稿才退出查用。新依据失权也不能回退
# 到一个遗漏限制的历史判断。其他主句的状态不变。
_CURRENT = """
NOT EXISTS (SELECT 1 FROM judgments newer
            WHERE newer.status='accepted' AND newer.root=j.id)
AND NOT (j.status='pending' AND j.root LIKE 'M%' AND EXISTS (
    SELECT 1 FROM judgments other WHERE other.status='accepted' AND other.root=j.root))
"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _require(condition, message="草稿缺少可核对的出处、版本或关系，请回查 08 报告。"):
    if not condition:
        raise ValueError(message)


def _snapshot(sources):
    snap = InputSnapshot(sources, (), None)
    docs = snap.frozen[0]
    try:
        if not isinstance(docs, dict) or any(
                _document(doc)[0]["材料编号"] != key for key, doc in docs.items()):
            raise PermissionError(_DENIED)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise PermissionError(_DENIED) from None
    return snap, docs


def _check_snapshot(snap):
    if snap.changed():
        raise PermissionError(_DENIED)


def _short(text):
    # 原始采样表和大段原件留在档案中。超出范围时拒绝，不能截去判断的限定。
    _require(isinstance(text, str) and text.strip() and len(text) <= 2048
             and len(text.splitlines()) <= 16, "只保存简短判断和出处，请在原件中保留长文和数据。")
    return text


def _ontology(report, atoms):
    """仅保留候选本身及其本批出处。近名、旧类库、模型日志等不随批次入库。"""
    items = []
    draft = {k: [] for k in ("概念", "关系", "别名", "说法", "待核")}
    for isolated, rows in ((False, report["本体提案"]), (True, report["本体核验"]["隔离项"])):
        for row in rows:
            kind = row["类型"]
            candidate = row["原提案" if isolated else "候选"]
            _require((isolated or row["仅供复核"] is True) and kind in draft and kind != "待核"
                     and candidate["依据"] == row["依据"] and set(row["依据"]) <= atoms.keys())
            _short(_json(candidate))
            draft[kind].append(candidate)
            items.append(dict(类型=kind, 候选=candidate, 依据=row["依据"], 隔离=isolated,
                              建议=_short(row["原因" if isolated else "建议"]),
                              仅供复核=True, 可作证据=False))
    check_ontology(draft)
    return items


def _verify_report(out):
    """从 02 重算 04 的候选版本，从 06 离线重建 07，不能靠改一份结论去掉限制。"""
    report, draft, brief = out["整理报告"], out["复合草稿"], out["简报"]
    _require(out["允许直接写入"] is False and draft and draft["允许直接写入"] is False
             and draft["状态"] == "待复核" and draft["结论"]
             and draft["问题"] == report["问题"] == out["问题"]
             and _json(draft) == _json(report["复合草稿"])
             and brief["草稿已交回"] is True and brief["允许直接采用"] is False
             and brief["应分析"] == brief["已分析"] == len(out["分析批次"])
             and not brief["未完成"] and not brief["待补查旧记录"]
             and not any(x["整份挂起"] or x["需补证"] or x["挂起"] for x in out["分析批次"]),
             "待复核草稿不完整，或尚有挂起、缺段、待补证的材料。")
    notes = {}
    atoms = _atoms(out["分析批次"], [], notes)
    _attach_notes(atoms, notes)
    _require(atoms and _json(atoms) == _json(report["原子"]))
    rebuilt = compose_memory(report)["复合草稿"]
    expected = {row["编号"]: row for row in rebuilt["结论"]}
    roots = [row["编号"] for row in draft["结论"]]
    held = set(draft["暂缓"])
    _require(len(roots) == len(set(roots)) == brief["结论数"]
             and not set(roots) & held and set(rebuilt["暂缓"]) <= held
             and set(expected) <= set(roots) | held
             and all(_json(row) == _json(expected[row["编号"]]) for row in draft["结论"])
             and brief["不可单独使用"] == [r["编号"] for r in draft["结论"] if r.get("可单独使用") is False]
             and brief["已核关联数"] == len(report["知识关联"])
             and brief["关联提案数"] == len(report["关联提案"])
             and brief["待核原话数"] == len(report["待核原话"]))
    return report, {a["编号"]: a for a in atoms}


def _pin(atom, docs, ident, dependencies, version):
    source = atom["来源"]
    doc = docs.get(source["材料编号"])
    if not doc:
        raise PermissionError(_DENIED)
    refs = atom["原话依据"]
    for ref in refs:
        _require({"材料编号", "版本", "位置", "起", "止", "摘句", "消息号"} <= ref.keys())
    if "原件绑定" in atom:
        # 仅库中按原位置和摘要复验过的旧项允许换阅读顺序。新原子的临时编号仍须原样核对。
        order = {r["位置"]: i for i, r in enumerate(doc.current)}
        ids = [r["消息号"] for r in doc.current]
        refs = [dict(ref, 消息号=ids[i], 相邻消息号=ids[max(0, i-1):i] + ids[i+1:i+2])
                for ref in refs for i in (order[ref["位置"]],)]
    row = dict(编号=ident, 版本=version, 来源=source, 原话依据=refs,
               完整陈述=_short(atom["完整陈述"]), **dependencies)
    pinned = pin_record(row, doc)
    # 只保存定位和绑定，连短摘句也等当前授权通过后再从原件取。
    for ref in pinned["原话依据"]:
        del ref["摘句"]
    return pinned


def _group(root):
    links = []
    for role in _ROLES:
        for child in root.get(role, ()):
            links.append(dict(依据编号=child["编号"], 目标编号=root["编号"], 关系=role,
                              依据版本=child["版本"], 目标版本=root["版本"],
                              处理=child["处理"], 独立依据增量=child["独立依据增量"]))
    return links


def _inherit(name, old, previous, atoms, groups):
    """04 仅交接需联读索引。关系方向、类型和条件原句必须从已核准快照取得。"""
    if not previous:
        raise PermissionError(_DENIED)
    members = previous.members
    actual = members[previous.root]
    _require(all(_json(old[k]) == _json(actual[k]) for k in
                 ("编号", "版本", "来源", "完整陈述", "原话依据")))
    expected = {a["编号"] for k, a in members.items() if k != previous.root}
    _require(set(old.get("需联读", [])) == expected, "旧判断的关联已发生变化，请重新核对。")
    _require(not expected or name in groups, "已有复合判断不能拆开移作其他判断的单条依据。")
    atoms[name] = actual
    inherited = []
    for link in previous.links:
        child = members[link["依据编号"]]
        key = child["编号"]
        atoms[key] = child
        inherited.append(dict(依据编号=key, 目标编号=name, 关系=link["关系"], 沿用=True,
                              依据版本=child["版本"], 目标版本=actual["版本"],
                              处理="已核准，沿用", 独立依据增量=link["独立依据增量"]))
    if inherited:
        groups[name] = inherited + groups[name]


def _prepare(out, docs, prior):
    report, atoms = _verify_report(out)
    question = _short(report["问题"])
    ontology = _ontology(report, atoms)
    groups = {}
    for row in out["复合草稿"]["结论"]:
        links = _group(row)
        # 仅为不同条件而并列展示的原判断无需重复入库。
        if row["编号"] in atoms or links:
            groups[row["编号"]] = links
    _require(groups, "本次没有新的判断或可核对的修订。")
    used = set(groups) | {link["依据编号"] for links in groups.values() for link in links}
    for old in report["旧记录"]:
        name = old["编号"]
        if name not in used:
            continue
        _inherit(name, old, prior.get(name), atoms, groups)
    _require(used <= atoms.keys())
    versions = {k: a["版本"] for k, a in atoms.items()}
    queries = {}
    for k, atom in atoms.items():
        if "批次序号" not in atom:
            continue
        # 同份文档也可能只授权了部分段落。其他段落上的澄清问题不随本判断交接。
        batch = out["分析批次"][atom["批次序号"] - 1]
        cited = {r["消息号"] for r in atom["原话依据"]}
        queries[k] = [_short(q["问题"]) for q in batch["待澄清"]
                      if q["消息号"] and set(q["消息号"]) <= cited]
    # 批次内编号可跨运行重复。按内容命名，排除耗时、预算、调用日志与排序。
    seed = _digest([question, versions, groups, ontology, queries])
    ids = {k: "M" + _digest([seed, k])[:32] for k in atoms}
    pins = {}
    for k, atom in atoms.items():
        dependencies = {}
        for link in groups.get(k, ()):
            role = "限制" if link["关系"] == "限制" else "依赖"
            dependencies.setdefault(role, []).append(dict(编号=ids[link["依据编号"]], 版本=1))
        version = atom["版本"] + 1 if k in prior and k in groups else 1
        pins[k] = _pin(atom, docs, ids[k], dependencies, version)
    return {"question": question, "pins": pins, "groups": groups, "versions": versions,
            "ontology": ontology, "queries": queries}


def _restore(batch, docs):
    """只给本次调用补上可读与当前版本。即使摘句未变，也要验证整段和成对附注。"""
    rows = batch["pins"]
    needed = {row["来源"]["材料编号"] for row in rows.values()}
    docs = {k: docs[k] for k in needed if k in docs}
    parts = {k: {r["位置"]: r["原话"] for r in doc.current} for k, doc in docs.items()}
    for row in rows.values():
        row.update(可读=True, 当前版本=row["版本"])
        for ref in row["原话依据"]:
            text = parts.get(ref["材料编号"], {}).get(ref["位置"], "")
            ref["摘句"] = text[ref["起"]:ref["止"]]
    pool = review_versions(rows.values(), docs)
    return {k: row for k, row in rows.items()
            if row["编号"] in pool and not pool[row["编号"]].get("需补查")}


def _blockers(members, links):
    if any(link["关系"] == "待核原话" for link in links):
        return ["附注的作用还未确定，请先核清限制或解释关系。"]
    quoted = {(row["来源"]["材料编号"], pos)
              for row in members.values() for pos in row["原件绑定"]["引文"]}
    for row in members.values():
        if any((row["来源"]["材料编号"], pos) not in quoted for pos in row["原件绑定"]["附注"]):
            return ["正文与附注尚未一同列为依据，请先补齐对应关系。"]
    return []


def _details(proposal, batch, available):
    return [dict(编号=k, 版本=batch["versions"][k], 来源=available[k]["来源"],
                 原话依据=available[k]["原话依据"]) for k in proposal["依据"]]


def _view(batch_id, batch, root, available, pending):
    links = batch["groups"][root]
    members = {k: available[k] for k in [root, *(e["依据编号"] for e in links)]}
    problems = _blockers(members, links)
    if problems and not pending:
        return None
    proposals = [p for p in batch["ontology"] if set(p["依据"]) & members.keys()
                 and set(p["依据"]) <= available.keys()]
    # 只用确实出现在本条陈述里的词作检索标签，不能让未审概念增添事实。
    concepts = [p["候选"]["名称"] for p in proposals if p["类型"] == "概念" and not p["隔离"]
                and any(p["候选"]["名称"] in members[k]["完整陈述"]
                        for k in p["依据"] if k in members)]

    def statement(key):
        atom = members[key]
        return dict(claim=atom["完整陈述"], refs=atom["原话依据"])

    def children(role):
        return [statement(e["依据编号"]) for e in links if e["关系"] == role]

    item = dict(id=members[root]["编号"], question=batch["question"], **statement(root),
                limits=children("限制"), explanations=children("解释"),
                concepts=list(dict.fromkeys(concepts)), version=members[root]["版本"])
    if pending:
        notes = [f'{e["依据编号"]} 被建议作为 {root} 的{e["关系"]}，须核对双方原话和方向。'
                 for e in links if not e.get("沿用") and e["处理"] != "待复核"]
        if root.startswith("M"):
            count = sum(e.get("沿用", False) for e in links)
            notes.append(f"本次修订沿用 {count} 条已核关联，新增 {len(links)-count} 条。采纳后只查用新版。")
        notes.extend(q for k in members for q in batch["queries"].get(k, []))
        atoms = [dict(编号=k, 版本=batch["versions"][k], 完整陈述=a["完整陈述"],
                      原话依据=a["原话依据"], 来源=a["来源"]) for k, a in members.items()]
        # 05 的一项概念可能跨多个 07 主句。保留所有获准端点，未获准的整项已过滤。
        proposals = [dict(p, 依据明细=_details(p, batch, available)) for p in proposals]
        item.update(previous_id=root if root.startswith("M") else None, batch_id=batch_id, status="pending", can_accept=not problems, blockers=problems,
                    atoms=atoms, relations=links, ontology_proposals=proposals,
                    review_notes=list(dict.fromkeys(notes)))
    return item


class _Judgment(NamedTuple):
    batch_id: str
    batch: dict
    root: str
    available: dict
    current: bool
    decided_at: str | None

    @property
    def links(self):
        return self.batch["groups"][self.root]

    @property
    def members(self):
        return {k: self.available[k] for k in [self.root, *(e["依据编号"] for e in self.links)]}

    @property
    def ident(self):
        return self.available[self.root]["编号"]

    def view(self, pending=False):
        return _view(self.batch_id, self.batch, self.root, self.available, pending)


def _records(db, docs, *, pending=False, history=False):
    rows = db.execute(f"""SELECT b.id,b.payload,j.root,j.id,j.decided_at,{_CURRENT}
        FROM judgments j JOIN batches b ON b.id=j.batch_id
        WHERE j.status=? ORDER BY b.rowid,j.rowid""", ("pending" if pending else "accepted",))
    last = None
    for batch_id, payload, root, ident, when, current in rows:
        if not current and not history:
            continue
        if batch_id != last:
            last, batch = batch_id, json.loads(payload)
            _require(batch_id == "B" + _digest(batch))
            available = _restore(batch, docs)
        if root not in available or available[root]["编号"] != ident:
            continue
        item = _Judgment(batch_id, batch, root, available, bool(current), when)
        if pending or not _blockers(item.members, item.links):
            yield item


def _chains(db, docs):
    """从有权查用的现行判断反向追溯。中途缺版就不交出该链，不能以旧代新。"""
    by_id = {row.ident: row for row in _records(db, docs, history=True)}
    for tip in by_id.values():
        if not tip.current:
            continue
        chain = [tip]
        while chain[-1].root.startswith("M"):
            child = chain[-1]
            parent = by_id.get(child.root)
            if not parent or parent.available[parent.root]["版本"] + 1 != child.available[child.root]["版本"]:
                break
            chain.append(parent)
        else:
            yield list(reversed(chain))


class MemoryStore:
    """独立的 SQLite 文件。一个已确认的主句连同它的限制和解释是最小复用单位。"""

    def __init__(self, path):
        self.path = path
        with self._connect() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            _require(not names or names == {"batches", "judgments"}, "请为审阅记录使用独立的库文件。")
            if not names:
                db.executescript("BEGIN IMMEDIATE;" + _SCHEMA)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def save_draft(self, report, sources):
        """只存草稿。返回 batch_id，pending 中每个 id 可单独交给 decide。"""
        snap, docs = _snapshot(sources)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                prior = {}
                if (report.get("整理报告") or {}).get("旧记录"):
                    prior = {item.ident: item for item in _records(db, docs)}
                batch = _prepare(report, docs, prior)
            except (KeyError, TypeError, IndexError, AttributeError):
                raise ValueError("需要完整的 08 文档分析与复合草稿。") from None
            batch_id = "B" + _digest(batch)
            cur = db.execute("INSERT INTO batches(id,payload) VALUES(?,?) ON CONFLICT(id) DO NOTHING",
                             (batch_id, _json(batch)))
            if cur.rowcount:
                try:
                    db.executemany("INSERT INTO judgments(id,batch_id,root) VALUES(?,?,?)",
                                   [(batch["pins"][k]["编号"], batch_id, k) for k in batch["groups"]])
                except sqlite3.IntegrityError as error:
                    raise ValueError("草稿与原有绑定不一致，请核对原件版本。") from error
            _check_snapshot(snap)
        return batch_id

    def _read(self, sources, project):
        try:
            snap, docs = _snapshot(sources)
            with self._connect() as db:
                db.execute("PRAGMA query_only=ON")
                result = list(project(db, docs))
            _check_snapshot(snap)
            return result
        except (PermissionError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def pending(self, sources):
        return self._read(sources, lambda db, docs: (r.view(True) for r in _records(db, docs, pending=True)))

    def visible(self, sources):
        return self._read(sources, lambda db, docs: (r.view() for r in _records(db, docs)))

    def existing(self, sources, *, allowed_ids=None):
        """交给 04 的已核快照。调用方仍须同时传 current_sources=sources。"""
        def project(db, docs):
            return {a["编号"]: a for r in _records(db, docs)
                    if allowed_ids is None or r.ident in allowed_ids for a in r.members.values()}.values()
        return self._read(sources, project)

    def history(self, judgment_id, sources):
        """按任一已批主句编号查同一修订链。仅供追溯，问答仍只用 visible。"""
        def project(db, docs):
            for chain in _chains(db, docs):
                if any(r.ident == judgment_id for r in chain):
                    for i, r in enumerate(chain):
                        yield dict(r.view(), current=r.current, previous_id=chain[i-1].ident if i else None,
                                   decided_at=r.decided_at.replace(" ", "T") + "Z")
                    return
        return self._read(sources, project)

    def taxonomy_sources(self, sources):
        """给 05 独立审阅。每个依据都须属于一条当前可见的已批判断或其沿用原子。"""
        def project(db, docs):
            batches, owners, current = {}, {}, {}
            for chain in _chains(db, docs):
                current[chain[-1].ident] = chain[-1]
                for r in chain:
                    batches[r.batch_id] = r
                    coverage = owners.setdefault(r.batch_id, {})
                    for key in r.members:
                        coverage.setdefault(key, []).append(chain[-1].ident)
            for batch_id, r in batches.items():
                coverage = owners[batch_id]
                for proposal in r.batch["ontology"]:
                    keys = proposal["依据"]
                    if set(keys) <= coverage.keys():
                        yield dict(batch_id=batch_id, 类型=proposal["类型"], 候选=proposal["候选"],
                                   隔离=proposal["隔离"], 建议=proposal["建议"],
                                   依据明细=_details(proposal, r.batch, r.available),
                                   used_ids=list(dict.fromkeys(i for k in keys for i in coverage[k])))
            from team_memory.memory_remodel import sources as rebuilt
            yield from rebuilt(self, current)
        return self._read(sources, project)

    def decide(self, draft_id, decision, sources, *, checked=False):
        """仅供宿主的审阅操作调用。checked=True 表示已核原文、限定、解释和待核项。"""
        _require(decision in ("accept", "reject") and isinstance(draft_id, str), "无效的审阅操作。")
        status = "accepted" if decision == "accept" else "rejected"
        snap, docs = _snapshot(sources)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            found = db.execute(f"""SELECT b.id,b.payload,j.root,j.status FROM judgments j
                JOIN batches b ON b.id=j.batch_id WHERE j.id=? AND {_CURRENT}""", (draft_id,)).fetchone()
            if not found:
                raise PermissionError(_DENIED)
            batch_id, payload, root, previous = found
            batch = json.loads(payload)
            _require(batch_id == "B" + _digest(batch))
            available = _restore(batch, docs)
            if root not in available or available[root]["编号"] != draft_id:
                raise PermissionError(_DENIED)
            _require(previous == "pending", "这条判断已经处理。")
            if decision == "accept":
                _require(checked is True, "请明确确认已经核对原话和所有限制、解释与待核项。")
                item = _view(batch_id, batch, root, available, True)
                if item["blockers"]:
                    raise ValueError(item["blockers"][0])
            db.execute("UPDATE judgments SET status=?,checked=?,decided_at=CURRENT_TIMESTAMP WHERE id=?",
                       (status, int(checked is True), draft_id))
            _check_snapshot(snap)
        return status
