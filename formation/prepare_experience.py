"""独立演示。预先编排已审的速度换算经验，查询只读取匹配的分支。"""
import json
from math import isfinite


def _pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def prepare(db, topic, reviewed):
    """只在整理阶段运行。相同来源版本与条件重复出现时不重复保存。"""
    if topic.get("演示已审") is not True:
        raise ValueError("问题和追问尚未复核")
    key = topic["编号"]
    compiled = {}
    for item in reviewed:
        if item.get("演示已审") is not True or item["问题"] != key:
            raise ValueError("未复核或属于另一问题")
        section, profile = item["截面"], item["剖面"]
        source, quote = item["来源版本"], item["核对位置"]
        if not all((section, profile, source, quote)):
            raise ValueError("缺条件或依据")
        a, b = item["比例"]
        if not all(type(x) is int and x > 0 for x in (a, b)):
            raise ValueError("比例须为正整数之比")
        body = {"方法": f"{section}的{profile}，{topic['目标']}等于{topic['输入']}的 {a}/{b}。",
                "比例": [a, b], "来源版本": source, "核对位置": quote, "依据性质": item["依据性质"]}
        branch = (source, _pack(body))
        if compiled.setdefault((section, profile), branch) != branch:
            raise ValueError("同一条件有不同记录，先复核再整理")
    if not compiled:
        raise ValueError("没有可整理的分支")

    db.executescript("""
        CREATE TABLE IF NOT EXISTS lesson(id TEXT PRIMARY KEY, guide TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS wording(phrase TEXT PRIMARY KEY, lesson_id TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS route(
            lesson_id TEXT, section TEXT, profile TEXT, source_id TEXT, prepared TEXT NOT NULL,
            PRIMARY KEY(lesson_id, section, profile));
        CREATE TABLE IF NOT EXISTS source_state(id TEXT PRIMARY KEY, active INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS access(reader TEXT, source_id TEXT, PRIMARY KEY(reader,source_id));
    """)
    with db:
        guide = _pack(topic)
        old = db.execute("SELECT guide FROM lesson WHERE id=?", (key,)).fetchone()
        if old:
            saved = db.execute("SELECT section,profile,source_id,prepared FROM route WHERE lesson_id=?", (key,))
            if old[0] != guide or {(s, p): (ref, body) for s, p, ref, body in saved} != compiled:
                raise ValueError("已有整理版本不同，先复核变更")
            return
        db.execute("INSERT INTO lesson VALUES(?,?)", (key, guide))
        db.executemany("INSERT INTO wording VALUES(?,?)", ((p, key) for p in topic["问法"]))
        for (section, profile), (source, payload) in compiled.items():
            # 单独核实来源状态和读者授权，整理本身不授予使用权。
            db.execute("INSERT OR IGNORE INTO source_state VALUES(?,0)", (source,))
            db.execute("INSERT INTO route VALUES(?,?,?,?,?)", (key, section, profile, source, payload))


def lookup(db, reader, phrase, *, meaning, section, profile, value):
    """限定已登记问法及结构化条件。只在已获准的分支上代入本次值。"""
    blocked = {"动作": "暂停", "提示": "没有可用的换算依据。"}
    row = db.execute("""SELECT l.id,l.guide FROM wording w JOIN lesson l ON w.lesson_id=l.id
                        WHERE w.phrase=?""", (phrase,)).fetchone()
    if not row:
        return blocked
    key, guide = row[0], json.loads(row[1])
    if type(value) not in (float, int) or not isfinite(value):
        raise ValueError("请提供有限的当前速度值")
    if meaning == guide["目标"]:
        return {"动作": "保留原值", "均速": value}
    if not meaning:
        return {"动作": "追问", "提示": guide["问口径"]}
    if meaning != guide["输入"]:
        return blocked
    if not section:
        return {"动作": "追问", "提示": guide["问截面"]}
    if not profile:
        return {"动作": "追问", "提示": guide["问剖面"].get(section, "速度剖面是什么？")}
    # 匹配、来源有效性与当前读者权限在同一查询内核对，不能退回另一条近似分支。
    branch = db.execute("""
        SELECT r.prepared FROM route r JOIN source_state s ON r.source_id=s.id
        JOIN access a ON a.source_id=s.id WHERE r.lesson_id=? AND r.section=? AND r.profile=?
        AND s.active=1 AND a.reader=?
    """, (key, section, profile, reader)).fetchone()
    if not branch:
        return blocked
    body = json.loads(branch[0])
    a, b = body["比例"]
    return {"动作": "按本次输入换算", "均速": round(value * a / b, 12), **body}
