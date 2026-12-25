"""Measure reference-string coverage in six retrieved quotes, without calling an answer model."""
import argparse
import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from team_memory.memory_recall import retrieve

# Freeze the inputs. Comparing a different bank needs a separate result file.
DIGESTS = {
    "dataset": "24d5c3f09ce0ce15625cb9f8a98f44f0d864ca6c94d7b4ad04eb697ca3a5ff45",
    "rows.json": "a9e563e49b202ea54858af9c5d1e03a6663db521535b24fae2125076af27d014",
    "graph.json": "61ca9e351302a84f3476f372356c4a5d29d6c0314c81d0aef4f10947eeb744e5",
}
MODES = {
    "lexical": ("lexical", False),
    "vector": ("vector", False),
    "hybrid": ("hybrid", False),
    "linked": ("hybrid", True),
}


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def covered(quotes, answers):
    """Never join fragments from separate quotes, or accept a substring inside a word."""
    for answer in answers:
        term = normalize(answer)
        if not term:
            raise ValueError("Empty reference")
        pattern = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)")
        if any(pattern.search(normalize(quote)) for quote in quotes):
            return True
    return False


def collect(questions, rows, graph):
    if len(rows) != 294 or not graph.get("instance_index"):
        raise ValueError("Unexpected snapshot")
    output = []
    for question in questions:
        item = {}
        for name, (mode, expand) in MODES.items():
            result = retrieve(question, rows, graph=graph, limit=6, mode=mode, expand_graph=expand)
            hits = result["hits"]
            if result["mode"] != mode or len(hits) > 6:
                raise RuntimeError(f"Check retrieval mode and local weights for {name}")
            # The pinned snapshot contains exactly one source quote per judgment.
            item[name] = [hit["refs"][0]["摘句"] for hit in hits]
        output.append(item)
    return output


def run(dataset, snapshot):
    import duckdb  # Optional. Recounting the result CSV does not require DuckDB.

    for name, digest in DIGESTS.items():
        source = dataset if name == "dataset" else snapshot / name
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected input: {name}")
    rows, graph = (json.loads((snapshot / name).read_text("utf-8-sig"))
                   for name in ("rows.json", "graph.json"))
    if any(len(r["refs"]) != 1 or r["limits"] or r["explanations"] for r in rows):
        raise ValueError("Unexpected evidence structure")
    source = duckdb.read_parquet(str(dataset)).filter("metadata.source = 'factconsolidation_mh_6k'")
    [(questions,)] = source.project("questions").fetchall()
    if len(questions) != 100:
        raise ValueError("Expected 100 multi-hop questions")
    results = collect(questions, rows, graph)
    [(answers,)] = source.project("answers").fetchall()
    if not all(answers):
        raise ValueError("Missing references")
    return [
        {"id": f"M{i:02}", **{k: int(covered(quotes, refs)) for k, quotes in result.items()}}
        for i, (result, refs) in enumerate(zip(results, answers, strict=True))
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = run(args.dataset, args.snapshot)
    with args.output.open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=["id", *MODES], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    print({k: sum(r[k] for r in results) for k in MODES})


if __name__ == "__main__":
    main()
