"""4.1、4.2 共用的已知错误处置。仅宿主可传授权图和经人核准的操作。

requires 的各组必须同时满足，每组至少有一个有效依据。替代依据能否独立
支持同一结论和条件由宿主核实。同源副本须指回其原件。纠错库只记事件和线索，
不保存整图、原件、权限或模型回复。每次查用按当前依赖重新计算。
"""
from contextlib import closing, contextmanager
import csv
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from team_memory.evidence import PROJECT


_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS revision_events(
    id TEXT PRIMARY KEY, target TEXT NOT NULL, version TEXT NOT NULL,
    issue TEXT NOT NULL, affected TEXT NOT NULL,
    opened_at TEXT DEFAULT CURRENT_TIMESTAMP, ended_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS active_revision
    ON revision_events(target,version,issue) WHERE ended_at IS NULL;
CREATE TABLE IF NOT EXISTS revision_clues(
    event TEXT NOT NULL REFERENCES revision_events(id), origin TEXT NOT NULL,
    reason TEXT NOT NULL, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(event,origin,reason)
);
"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("需要明确的编号、名称或更正理由。")
    return value


def _version(value):
    return value if type(value) is int else _text(value)


class _Graph:
    def __init__(self, nodes):
        self.nodes = {}
        for row in nodes:
            key = _text(row.get("id"))
            if key in self.nodes:
                raise ValueError("判断或出处编号重复。")
            groups = row.get("requires", [])
            if (not isinstance(groups, list) or not all(isinstance(g, list) and g
                    and all(_text(k) for k in g) for g in groups)):
                raise ValueError("每项必要条件都要有可核对的依据。")
            self.nodes[key] = dict(id=key, label=_text(row.get("label", key)),
                                   kind=_text(row.get("kind", "claim")),
                                   version=_version(row.get("version", 1)),
                                   requires=[list(g) for g in groups])
        dependencies = {k: {v for group in row["requires"] for v in group}
                        for k, row in self.nodes.items()}
        if any(not deps <= self.nodes.keys() for deps in dependencies.values()):
            raise ValueError("依赖缺少对应的受信节点。")
        try:
            self.order = list(TopologicalSorter(dependencies).static_order())
        except CycleError:
            raise ValueError("依据不能循环证明。") from None

    def version(self, key):
        if not isinstance(key, str) or key not in self.nodes:
            raise PermissionError("本次没有可核对的目标。")
        return _json(self.nodes[key]["version"])

    def blocked(self, roots, focus=None):
        """在最先失效的一组中保留一条解释路径。多事件重叠时优先解释本次新增的影响。"""
        paths = {}
        for key in self.order:
            if key in roots:
                paths[key] = [key]
                continue
            for group in self.nodes[key]["requires"]:
                if all(parent in paths for parent in group):
                    # 普通查阅与恢复只需知道哪些编号失效，长链无需为每个节点复制整条路径。
                    if focus is None:
                        paths[key] = []
                    else:
                        parent = min((paths[p] for p in group), key=lambda path: (path[0] != focus, len(path)))
                        paths[key] = [*parent, key]
                    break
        return paths

    def ids(self, keys):
        return [k for k in self.nodes if k in keys]


def _events(db, graph):
    events = {}
    for row in db.execute("""SELECT e.*, c.origin, c.reason FROM revision_events e
            JOIN revision_clues c ON e.id=c.event ORDER BY e.rowid,c.rowid"""):
        target = row["target"]
        if target not in graph.nodes or graph.version(target) != row["version"]:
            continue
        key = row["id"]
        if key not in events:
            affected = [k for k, v in json.loads(row["affected"])
                        if k in graph.nodes and graph.version(k) == v]
            events[key] = dict(id=key, target=target, version=json.loads(row["version"]),
                               issue=row["issue"], reason=row["reason"], origins=[], clues=[],
                               active=row["ended_at"] is None, affected=affected,
                               opened_at=row["opened_at"], ended_at=row["ended_at"])
        item = events[key]
        item["clues"].append(dict(origin=row["origin"], reason=row["reason"]))
        if row["origin"] not in item["origins"]:
            item["origins"].append(row["origin"])
    return events


def _roots(events, skip=None):
    return {e["target"] for k, e in events.items() if e["active"] and k != skip}


def _preview(graph, events, target, reason, origin, issue):
    graph.version(target)
    _text(origin)
    _text(reason)
    if not isinstance(issue, str) or len(reason) > 1000:
        raise ValueError("请简述更正理由，最多 1000 字。")
    active = _roots(events)
    before = graph.blocked(active)
    after = graph.blocked(active | {target}, target)
    affected = graph.ids(after.keys() - before.keys())
    duplicate = next((k for k, e in events.items()
                      if e["active"] and e["target"] == target and e["issue"] == issue), None)
    plan = dict(target=target, reason=reason, origin=origin, issue=issue, affected=affected,
                retained=graph.ids(graph.nodes.keys() - after.keys()),
                paths={k: after[k] for k in affected}, existing_event=duplicate)
    stamp = [(k, e["active"]) for k, e in events.items()]
    plan["token"] = sha256(_json([graph.nodes, stamp, plan]).encode()).hexdigest()
    return plan


class RevisionStore:
    """独立 SQLite 事件库。预览只读，审核须在写事务中再次核查目标版本和影响。"""

    def __init__(self, path):
        self.path = path
        with self._connect() as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not tables:
                db.executescript(_SCHEMA)
            elif tables != {"revision_events", "revision_clues"}:
                raise ValueError("请为纠错事件指定独立的库文件。")

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def preview(self, nodes, target, *, reason, origin="human", issue=""):
        """相同目标、版本和问题合为同一次处置。若有独立错误，宿主给不同的 issue 编号。"""
        graph = _Graph(nodes)
        with self._connect() as db:
            return _preview(graph, _events(db, graph), target, reason, origin, issue)

    def apply(self, nodes, preview, *, checked=False):
        if checked is not True or not isinstance(preview, dict):
            raise ValueError("请先核实错误和影响范围并明确批准。")
        graph = _Graph(nodes)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            events = _events(db, graph)
            target = preview.get("target")
            args = target, preview.get("reason"), preview.get("origin"), preview.get("issue")
            plan = _preview(graph, events, *args)
            ident = plan["existing_event"]
            if _json(plan) != _json(preview):
                # 人和梦境可能同时取得同一份预览。只允许在效果完全一致时追加第二条线索。
                previous = {k: e for k, e in events.items() if k != ident}
                if not ident or _json(_preview(graph, previous, *args)) != _json(preview):
                    raise ValueError("目标、依赖或其他更正已变化，请重新预览。")
            if not ident:
                ident = "C" + uuid4().hex
                affected = [(k, graph.version(k)) for k in plan["affected"]]
                db.execute("""INSERT INTO revision_events(id,target,version,issue,affected)
                    VALUES(?,?,?,?,?)""", (ident, target, graph.version(target), plan["issue"], _json(affected)))
            db.execute("""INSERT INTO revision_clues(event,origin,reason) VALUES(?,?,?)
                ON CONFLICT DO NOTHING""", (ident, plan["origin"], plan["reason"]))
        return ident

    def restore(self, nodes, event_id, *, checked=False):
        if checked is not True:
            raise ValueError("恢复前须确认本次暂停可以解除。")
        graph = _Graph(nodes)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            events = _events(db, graph)
            if not isinstance(event_id, str) or event_id not in events:
                raise PermissionError("本次没有可核对的更正。")
            if not events[event_id]["active"]:
                raise ValueError("该事件已经恢复。")
            before = graph.blocked(_roots(events))
            after = graph.blocked(_roots(events, event_id))
            db.execute("UPDATE revision_events SET ended_at=CURRENT_TIMESTAMP WHERE id=?", (event_id,))
        return graph.ids(before.keys() - after.keys())

    def state(self, nodes, *, denied=()):
        """仅供宿主。hidden 是本轮屏蔽清单，不能转发给该读者，个人撤权不会写入事件。"""
        graph = _Graph(nodes)
        if isinstance(denied, str):
            raise ValueError("请传入个人无权使用的编号集合。")
        denied = set(denied)
        with self._connect() as db:
            events = _events(db, graph)
        active = _roots(events)
        paused = graph.blocked(active)
        combined = graph.blocked(active | denied)
        hidden = graph.blocked(denied).keys() | (combined.keys() - paused.keys())
        return dict(available=graph.ids(graph.nodes.keys() - combined.keys()),
                    paused=graph.ids(paused.keys() - hidden), hidden=graph.ids(hidden),
                    events=[] if denied else list(events.values()))

    def filter_rows(self, rows, *, denied=()):
        """只过滤宿主刚从 MemoryStore.visible 取得的整条判断，不提升旧版或去掉限制。"""
        rows = list(rows)
        allowed = set(self.state(memory_graph(rows), denied=denied)["available"])
        return [r for r in rows if r["id"] in allowed]


def memory_graph(rows):
    """每个判断、限制、解释的原件都必须有效。不能把摘自同一材料的两处话当作替代证据。"""
    materials, claims = {}, []
    for row in rows:
        required = {}
        for piece in [row, *row["limits"], *row["explanations"]]:
            if not piece["refs"]:
                raise ValueError("判断或条件没有原话依据。")
            for ref in piece["refs"]:
                source, version = _text(ref["材料编号"]), _version(ref["版本"])
                node = dict(id=source, kind="source", label=source, version=version, requires=[])
                if source in materials and materials[source] != node:
                    raise ValueError("同一材料同时出现多个版本。")
                materials[source] = node
                required[source] = None
        claims.append(dict(id=row["id"], kind="claim", label=row["claim"], version=row["version"],
                           requires=[[k] for k in required]))
    return [*materials.values(), *claims]


_SAMPLES = PROJECT / "首轮样例"


def _measure(folder, name):
    card = (folder / f"{name}工况卡.txt").read_text(encoding="utf-8-sig")
    start, end = map(float, re.search(r"的 ([\d.]+) 至 ([\d.]+) s", card).groups())
    diameter = float(re.search(r"圆柱 D＝([\d.]+) m", card)[1])
    peak = float(re.search(r"峰值 ([\d.]+) m/s", card)[1])
    if "二维抛物线" not in card:
        raise ValueError("该样例不适用二维抛物线均速换算。")
    speed = 2 * peak / 3
    source = folder / f"{name}升力时序.csv"
    with source.open(encoding="utf-8-sig", newline="") as f:
        data = csv.reader(f)
        next(data)
        rows = [(float(t), float(y)) for case, t, y in data if case == name]
    peaks = [t for i, (t, y) in enumerate(rows[1:-1], 1)
             if start <= t <= end and rows[i-1][1] < y > rows[i+1][1]]
    if len(peaks) < 2 or peaks[0] != start or peaks[-1] != end:
        raise ValueError("样例窗口需从一个峰值到另一个峰值。")
    frequency = (len(peaks) - 1) / (end - start)
    return dict(frequency=round(frequency, 8), St=round(frequency * diameter / speed, 8),
                mean_speed=speed, cycles=len(peaks)-1, window=[start, end], file=source.name)


def sample_evidence():
    """首轮虚构教学样例。W 数字只用于复现更正前记录，不能当作更正后的有效结果。"""
    notice = _SAMPLES / "06 证据变化" / "W时间轴更正.txt"
    return dict(correction=notice.read_text(encoding="utf-8-sig").strip(), source=notice.name,
                W=_measure(_SAMPLES / "05 理论研究", "W"), A=_measure(_SAMPLES / "02 仿真复核", "A"))


def sample_graph():
    data = sample_evidence()
    rows = []

    def add(key, label, *deps, kind="claim"):
        rows.append(dict(id=key, label=label, kind=kind,
                         requires=[d if isinstance(d, list) else [d] for d in deps]))

    add("W.time", "W 批升力时序的时间列（第 1 版）", kind="source")
    add("W.copy", "假设找回的同源时间列副本", "W.time", kind="source")
    add("A.time", "A 批升力时序的时间列", kind="source")
    for name in ("W", "A"):
        sample = data[name]
        add(name + ".geometry", name + " 批工况卡中的几何尺寸", kind="source")
        add(name + ".mean_speed", f"{name} 批截面均速 {sample['mean_speed']:.2f} m/s", kind="condition")
        time = ["W.time", "W.copy"] if name == "W" else "A.time"
        add(name + ".frequency", f"{name} 批原记录频率 {sample['frequency']:.2f} Hz", time)
        add(name + ".St", f"{name} 批原记录 St 为 {sample['St']:.2f}",
            name + ".frequency", name + ".geometry", name + ".mean_speed")
    add("WA.compare", "W 与 A 两批 St 的数值比较", "W.St", "A.St")
    add("T1", "研究问题仍保留，改变 D/H 会影响脱涡频率吗？")
    add("A.draft_speed", "A-01 未核草稿把峰值 1.50 m/s 作为参考速度", kind="condition")
    add("A.draft_St", "A-01 草稿 St 为 0.20（未核）", "A.frequency", "A.geometry", "A.draft_speed")
    return rows
