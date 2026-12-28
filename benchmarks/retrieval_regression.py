"""Measure Chinese evidence selection and repeated hybrid retrieval with local BGE.

The reader uses fixed synthetic responses. This measures evidence flow to the
selector and verifier, not answer accuracy. Run in an isolated Python process.
"""
import argparse
import json
from statistics import median
from time import perf_counter
from unittest.mock import patch

from team_memory import retrieval
from team_memory.memory_hub import reviewed_answer
from team_memory.memory_recall import retrieve
from tests.test_graph_recall import Trials
from tests.test_grounded_instance_recall import GroundedInstances
from tests.test_memory_recall import row


def pump_graph():
    """Three supported steps and an unrelated branch with the same predicate."""
    t = Trials()
    t.rows.clear()
    t.taxonomy = dict(classes=[dict(编号="H", 名称="设施", 上位="", 含义="设施的定义")],
                      relations=[], active=[])
    t.add("H", "术语说明H", "设施的定义", kind="概念", 名称="设施", 上位="", 含义="设施的定义")
    t.relation("L", "连接", "H", "H")
    edges = [("青山泵站", "东风接头"), ("东风接头", "红星管道"),
             ("红星管道", "北溪出口"), ("大河泵站", "青林出口")]
    for i, (start, end) in enumerate(edges, 1):
        t.add(f"边{i}", "整理设施记录", f"{start}连接至{end}。", kind="说法",
              主语="设施", 宾语="设施", 关系="连接", 极性="肯定",
              限定=f"主语实例：{start}；宾语实例：{end}")
    return t.project()


def measure_path(question, rows, graph, required, endpoint):
    """Use claim text, never rank, to script the selection of the target chain."""
    ids = {r["claim"]: r["id"] for r in rows}
    page = retrieve(question, rows, mode="hybrid", graph=graph, limit=6)
    if page["mode"] != "hybrid":
        raise RuntimeError(page["notice"])
    candidates = []
    audited = []

    def respond(system, data):
        if "candidates" in data:
            choices = {ids[x["claim"]]: x["n"] for x in data["candidates"]}
            candidates.extend(choices)
            if not set(required) <= choices.keys():
                return dict(status="no_evidence", selected=[])
            return dict(status="answered", selected=[choices[k] for k in required])
        if "evidence" in data:
            return dict(sentences=[dict(text=endpoint, refs=[x["n"] for x in data["evidence"]])])
        if "draft" in data:
            item, = data["draft"]
            audited.extend(ids[x] for x in item["quotes"])
            return dict(verdicts=[dict(i=1, supported=tuple(audited) == required)])
        raise ValueError("Unexpected model task")

    result, _ = reviewed_answer(question, page, rows, graph=graph, limit=6,
                                port=lambda name: respond, supplement=False)
    return dict(question=question, hits=[h["id"] for h in page["hits"]],
                candidates=candidates, required=required, audited=audited,
                status=result["status"], display=result.get("interpretation", {}).get("state"),
                citations=[x["id"] for x in result["citations"]])


def paths():
    fixture = GroundedInstances()
    fixture.setUp()
    rows, graph = fixture.store.project()
    for q in ("Which outlet does Rotor Alpha ultimately lead to?", "Rotor Alpha 最终通向哪个出口？"):
        yield measure_path(q, rows, graph, ("one", "two", "three"), "Outlet Gamma")
    rows, graph = pump_graph()
    for q in ("青山泵站最终通向哪个出口？", "青山泵站的下游出口是哪一个？"):
        yield measure_path(q, rows, graph, ("边1", "边2", "边3"), "北溪出口")


def timings(size, repeats):
    """Include every field lookup and ranking. Exclude model startup and chat."""
    rows = [row(f"R{i}", f"转子试验记录 {i} 号", f"青山实验室的试验件 {i} 采用了均匀入口。")
            for i in range(size)]
    encode = retrieval.encoder()
    if hasattr(retrieval, "clear_vector_cache"):
        retrieval.clear_vector_cache()
    else:  # Allow this benchmark to run against the original cache implementation.
        retrieval.CACHE.clear()

    def counted(text):
        nonlocal calls
        calls += 1
        return encode(text)

    elapsed, counts, rankings = [], [], []
    with patch.object(retrieval, "encoder", return_value=counted):
        for _ in range(repeats + 1):
            calls = 0
            start = perf_counter()
            result = retrieve("青山实验室的试验件 105 采用了哪种入口？", rows, mode="hybrid", limit=6)
            elapsed.append((perf_counter() - start) * 1000)
            if result["mode"] != "hybrid":
                raise RuntimeError(result["notice"])
            counts.append(calls)
            rankings.append([x["id"] for x in result["hits"]])
    if any(r != rankings[0] for r in rankings):
        raise ValueError("Ranking changed on a repeated query")
    return dict(rows=size, cold_ms=round(elapsed[0], 2),
                warm_median_ms=round(median(elapsed[1:]), 2),
                encodes=counts, top=rankings[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="*", default=[650, 700])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--check", action="store_true",
                        help="Require complete paths and no document re-encoding with a warm cache")
    args = parser.parse_args()
    if args.repeats < 1 or any(n < 106 for n in args.sizes):
        parser.error("Use at least one repeat and sizes >= 106")
    report = dict(paths=list(paths()), timings=[timings(n, args.repeats) for n in args.sizes])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.check:
        for item in report["paths"]:
            expected = list(item["required"])
            if (item["status"] != "answered" or item["display"] != "shown"
                    or item["audited"] != expected or item["citations"] != expected
                    or "边4" in item["candidates"]):
                raise SystemExit("Evidence selection failed: " + item["question"])
        for item in report["timings"]:
            if any(n != 1 for n in item["encodes"][1:]):
                raise SystemExit(f"Repeated document encoding at {item['rows']} rows")


if __name__ == "__main__":
    main()
