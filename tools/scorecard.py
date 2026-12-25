"""Recount the archived outcomes. No model, network access or original text required."""
import argparse
import csv
from collections import Counter
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks" / "results"
CHART = ROOT / "docs" / "multihop.svg"
DIRECT = {"full": "OntoVine", "mem0": "Mem0", "graphiti": "Graphiti", "hindsight": "Hindsight Recall"}
MODES = ["full", "mem0", "graphiti", "hindsight", "raw", "atom", "graph", "nodream",
         "nojoin", "nocomposite", "oldsource", "team", "href"]
FLAGS = {"full_stale", "oldsource_stale", "nodream_stale", "nojoin_stale",
         "nocomposite_stale", "composite_changed"}
RERUN_FLAGS = {"unknown", "nojoin_unknown", "retriever_shared", "prior_full", "prior_nojoin"}


def load(name):
    with (DATA / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        scores = [k for k in reader.fieldnames if k in MODES or k.startswith("r15_")]
        rows = {}
        for raw in reader:
            q = raw.pop("id")
            if q in rows or not q or q[0] not in "SMP" or not q[1:].isdigit():
                raise ValueError(f"Invalid or duplicate ID {q}")
            row = {}
            for key, value in raw.items():
                if key.startswith("review_"):
                    if value not in {"Y", "N", "U", ""}:
                        raise ValueError(f"Invalid review for {q}")
                    row[key] = value
                elif key in FLAGS or key in scores or (name == "round17" and key in RERUN_FLAGS):
                    if value not in {"0", "1"}:
                        raise ValueError(f"Invalid {key} for {q}")
                    row[key] = int(value)
                elif name == "round17" and key in {"cited", "nojoin_cited"} and value.isdecimal() and int(value) <= 6:
                    row[key] = int(value)
                elif key.endswith(("_observations", "_records")) and value.isdecimal():
                    row[key] = int(value)
                else:
                    raise ValueError(f"Unexpected field or value in {q} / {key}")
            rows[q] = row
    expected = (19, 8, 9) if name == "pilot" else (100, 100, 0)
    if tuple(sum(q.startswith(p) for q in rows) for p in "SMP") != expected:
        raise ValueError(f"Incomplete {name} results")
    return rows, scores


def count(rows, key, prefix=""):
    return sum(row[key] for q, row in rows.items() if q.startswith(prefix))


def changed(rows, before, after):
    return [q for q, row in rows.items() if row[before] == 0 and row[after] == 1]


def report(name, rows, scores):
    print(f"\n{name}  n={len(rows)}")
    print(f"{'configuration':<20} {'S':>4} {'M':>4} {'P':>4} {'total':>6} {'rate':>7}")
    for key in scores:
        s, m, p = (count(rows, key, part) for part in "SMP")
        total = s + m + p
        print(f"{key:<20} {s:4} {m:4} {p:4} {total:6} {total / len(rows):7.1%}")
    for key in sorted(FLAGS & next(iter(rows.values())).keys()):
        print(key, count(rows, key))
    for before, after in [("nojoin", "full"), ("nodream", "full"), ("full", "team"), ("href", "team")]:
        if before in scores and after in scores:
            up = changed(rows, before, after)
            down = changed(rows, after, before)
            print(f"{before} -> {after}  +{len(up)} -{len(down)}  net {len(up) - len(down):+}")
    if name == "main":
        for key in ("team", "href"):
            print(key, "mean tool items", *(round(mean(r[key + suffix] for r in rows.values()), 2)
                                            for suffix in ("_observations", "_records")))
        gains = changed(rows, "full", "team")
        votes = [(rows[q]["review_a"], rows[q]["review_b"]) for q in gains]
        if any(not a or not b for a, b in votes):
            raise ValueError("Missing evidence review")
        print("reflect gains / paired reviews", len(votes), "both N", votes.count(("N", "N")),
              "either Y", sum("Y" in pair for pair in votes))


def review_rerun(rows, previous):
    if rows.keys() != previous.keys():
        raise ValueError("Round 17 must use the same questions as main")
    votes = {}
    for q, r in rows.items():
        for mode, prefix in (("full", ""), ("nojoin", "nojoin_")):
            if r["prior_" + mode] != previous[q][mode]:
                raise ValueError(f"Prior result differs for {q} / {mode}")
            unknown = r[prefix + "unknown"]
            if unknown != (r[prefix + "cited"] == 0) or (unknown and r[mode]):
                raise ValueError(f"Inconsistent citations for {q} / {mode}")
        if r["retriever_shared"] and (r["full"], r["unknown"], r["cited"]) != (
                r["nojoin"], r["nojoin_unknown"], r["nojoin_cited"]):
            raise ValueError(f"Shared response differs for {q}")
        pair = r["review_a"] + r["review_b"]
        if len(pair) != (2 if q.startswith("M") and r["full"] else 0):
            raise ValueError(f"Unexpected review coverage for {q}")
        if pair:
            votes[q] = pair
    print("blind responses", 2 * len(rows) - count(rows, "retriever_shared"),
          "abstentions", count(rows, "unknown"))
    for label, ids in [("multi-hop hits", votes), ("gains over prior", changed(rows, "prior_full", "full")),
                       ("gains over nojoin", changed(rows, "nojoin", "full"))]:
        yes = sum(votes.get(q) == "YY" for q in ids)
        no = sum(votes.get(q) == "NN" for q in ids)
        print(label, len(ids), "both Y", yes, "both N", no, "other", len(ids) - yes - no)
    print("losses vs prior", len(changed(rows, "full", "prior_full")))


def review_evidence(previous, rerun, name="round18", archive=None):
    """Recount closed-book votes separately from reference matches."""
    with (DATA / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
        raw = list(csv.DictReader(stream))
    rows = {r["id"]: r for r in raw}
    if len(rows) != len(raw) or rows.keys() != previous.keys():
        raise ValueError("Duplicate or missing question in the evidence audit")
    if archive is not None:
        runs = ("trial19", "trial20", "workstation") if name == "round21" else ("workstation",)
        for q, row in rows.items():
            if any(row[k] != archive[q][k] for k in ("href", "href_cited", "href_a", "href_b")):
                raise ValueError(f"Changed Hindsight review for {q}")
            for key in runs:
                state = row[key + "_status"]
                if (state not in {"answered", "unverified", "clarify", "no_evidence"}
                        or row[key] not in {"0", "1"} or (state != "answered" and row[key] == "1")):
                    raise ValueError(f"Invalid answer status for {q} / {key}")
                if key == "workstation" and (state == "answered") != (row[key + "_a"] != "X"):
                    raise ValueError(f"Missing or unexpected verdict for {q}")
        for key in runs:
            print(key, "hits S/M", *(sum(int(r[key]) for q, r in rows.items() if q.startswith(g))
                                      for g in "SM"), Counter(r[key + "_status"] for r in rows.values()))
    for arm in (("workstation", "reader", "href") if archive is None else ("workstation", "href")):
        print(f"\n{name}  {arm}")
        bad = set()
        counts = Counter()
        citations = 0
        for q, row in rows.items():
            hit = row[arm]
            votes_a, votes_b = row[arm + "_a"], row[arm + "_b"]
            pair = votes_a + votes_b
            refs = int(row[arm + "_cited"])
            if arm == "href" and hit != str(previous[q][arm]):
                raise ValueError(f"Hindsight archive mismatch for {q}")
            if hit not in {"1", "0"} or len(votes_a) != 1 or len(votes_b) != 1 or refs < 0:
                raise ValueError(f"Invalid outcome for {q} / {arm}")
            if pair == "XX":
                if refs or hit == "1":
                    raise ValueError(f"Unexpected answer or citation for {q} / {arm}")
            elif set(pair) - set("YNU") or not refs:
                raise ValueError(f"Incomplete review for {q} / {arm}")
            if hit == "1" and pair == "NN":
                bad.add(q)
            votes = pair if pair in ("YY", "NN", "XX") else "other"
            counts[q[0], hit, votes] += 1
            citations += refs
        for group in ("S", "M"):
            for hit in ("1", "0"):
                total = [counts[group, hit, vote] for vote in ("YY", "NN", "other", "XX")]
                print(group, "hit" if hit == "1" else "miss", sum(total),
                      "both Y, both N, other, abstained", *total)
        print("citations", citations, "hits with both Y", sum(counts[g, "1", "YY"] for g in "SM"))
        if arm == "href":
            shared = [q for q in bad if rerun[q]["review_a"] == rerun[q]["review_b"] == "N"]
            print("unsupported hits also flagged in round17", len(shared))
    return rows


def review_followup(rows):
    """Separate reference matches, access to evidence and independent review."""
    paths, searches, held = Counter(), Counter(), Counter()
    for q, r in rows.items():
        phase = r["followup"]
        if (phase not in {"none", "skipped", "stale", "stopped", "invalid", "unresolved",
                          "unverified", "no_new", "applied"} or not 0 <= int(r["added"]) <= 6):
            raise ValueError(f"Invalid follow-up budget or state for {q}")
        first, final = r["initial_status"], r["workstation_status"]
        if (first not in {"answered", "unverified", "clarify", "no_evidence"}
                or r["first"] not in {"0", "1"} or (first != "answered" and r["first"] != "0")):
            raise ValueError(f"Invalid first-pass outcome for {q}")
        if (int(r["added"]) > 0) != (phase in {"applied", "unresolved", "unverified"}):
            raise ValueError(f"Unexpected evidence count for {q}")
        if phase == "applied":
            if first == "answered" or final != "answered" or int(r["added"]) == 0:
                raise ValueError(f"Follow-up did not add usable evidence for {q}")
        elif first != final or r["first"] != r["workstation"]:
            raise ValueError(f"First pass was replaced without a successful follow-up for {q}")
        searches[phase] += 1
        if r["held_votes"]:
            for votes in r["held_votes"].split("/"):
                if len(votes) != 2 or set(votes) - set("YNU"):
                    raise ValueError(f"Invalid withheld-draft review for {q}")
                held[votes] += 1
        included = r["href"] == "1" and r["href_a"] == r["href_b"] == "Y"
        for field in ("active", "off", "on", "after"):
            val = r["path_" + field]
            if (included and val not in {"0", "1"}) or (not included and val):
                raise ValueError(f"Invalid evidence cohort for {q}")
            if included:
                paths[q[0], field] += int(val)
        if included and (r["path_on"] > r["path_after"] or r["path_after"] > r["path_active"]
                         or r["path_off"] > r["path_active"]):
            raise ValueError(f"Inconsistent retrieval trace for {q}")
    print("initial / final hits", *(sum(int(r[k]) for r in rows.values()) for k in ("first", "workstation")))
    print("supplement outcomes", searches, "withheld draft votes", held)
    print("reference-path coverage by evidence availability, traversal and final selection", paths)
    for key in ("workstation", "href"):
        supported = {q for q, r in rows.items() if r[key] == "1" and r[key + "_a"] == r[key + "_b"] == "Y"}
        print(key, "hits with both Y", len(supported), "multi-hop", sum(q.startswith("M") for q in supported))


def review_induction():
    """Check taxonomy proposal stages independently of the QA score."""
    with (DATA / "round23.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    pairs, decisions, reviews, queued, revisited = set(), Counter(), Counter(), [], Counter()
    for i, r in enumerate(rows, 1):
        ident = r["id"]
        pair = frozenset((r["left"], r["right"]))
        if ident != f"C{i:02}" or len(pair) != 2 or "" in pair or pair in pairs:
            raise ValueError(f"Invalid class pair {ident}")
        pairs.add(pair)
        decision, review = r["decision"], r["dream"]
        if (decision not in {"subclass", "uncertain", "role", "overlap", "homonym", "same", "unrelated"}
                or review not in {"", "propose", "reject", "hold"}
                or r["blocked"] not in ("0", "1") or r["pending"] not in ("0", "1")):
            raise ValueError(f"Unknown decision {ident}")
        if any(not t.startswith("L") or not t[1:].isdigit() or not 0 <= int(t[1:]) < 455
               for t in (r["cited"] + " " + r["dream_cited"]).split()):
            raise ValueError(f"Invalid original location {ident}")
        inherited = decision == "subclass"
        blocked, pending = r["blocked"] == "1", r["pending"] == "1"
        if (int(r["shared"]) < 0 or not r["signals"]
                or (int(r["shared"]) > 0) != ("shared_name" in r["signals"].split("/"))
                or (inherited and {r["child"], r["parent"]} != pair)
                or (not inherited and (blocked or r["child"] or r["parent"]))
                or bool(review) != (inherited and not blocked)
                or pending != (review == "propose")
                or (pending and not (r["cited"] and r["dream_cited"]))
                or (not pending and r["simulation_review"])
                or r["simulation_review"] not in {"", "retain", "hold", "revise"}):
            raise ValueError(f"Inconsistent review sequence {ident}")
        decisions[decision] += 1
        if review:
            reviews[review] += 1
        if pending:
            queued.append((r["child"], r["parent"]))
            revisited[r["simulation_review"]] += 1
    print("round23 class pairs", len(pairs), "decisions", decisions)
    print("independent review", reviews, "pending", queued, "isolated recheck", revisited)


def review_unified(previous):
    """Recount the new bank separately from its post-answer reviewer."""
    with (DATA / "round24.csv").open(encoding="utf-8-sig", newline="") as stream:
        raw = list(csv.DictReader(stream))
    rows = {row["id"]: row for row in raw}
    if len(raw) != len(rows) or rows.keys() != previous.keys():
        raise ValueError("Round 24 ID mismatch")
    summary, changes, audit = Counter(), Counter(), Counter()
    for q, row in rows.items():
        if row["prior22"] != previous[q]["workstation"]:
            raise ValueError(f"Round 22 comparison changed for {q}")
        if any(row[k] not in {"0", "1"} for k in ("shown", "first", "exact")):
            raise ValueError(f"Invalid binary field for {q}")
        status, verdict = row["status"], row["history_check"]
        if status not in {"answered", "clarify", "no_evidence", "unverified", "boundary"}:
            raise ValueError(f"Invalid answer state for {q}")
        shown = row["shown"] == "1"
        if (verdict not in {"keep", "flag", "none"} or (verdict != "none" and not shown)
                or (status == "answered" and (not shown or int(row["citations"]) < 1))
                or (row["exact"] == "1" and status != "answered")
                or int(row["first"]) > int(row["exact"]) or int(row["added"]) < 0):
            raise ValueError(f"Inconsistent outcome for {q}")
        summary[q[0]] += int(row["exact"])
        changes[int(row["exact"]) - int(row["prior22"])] += 1
        audit[verdict] += 1
    print("round24 hits S/M", summary["S"], summary["M"], "gains/losses", changes[1], changes[-1])
    print("round24 historical answers", audit)
    with (DATA / "round24-review.csv").open(encoding="utf-8-sig", newline="") as stream:
        votes = list(csv.DictReader(stream))
    held = {q for q, r in rows.items() if r["status"] == "unverified"}
    if (len({v["id"] for v in votes}) != len(votes) or len(votes) != len(held) + 10
            or {v["id"] for v in votes if v["group"] == "held"} != held):
        raise ValueError("Round 24 blind review coverage mismatch")
    paired = Counter()
    for vote in votes:
        q, group = vote["id"], vote["group"]
        if (q not in rows or group not in {"control", "held"}
                or vote["prior22"] != rows[q]["prior22"]
                or any(vote[k] not in {"0", "1"} for k in ("vote_a", "vote_b", "text_matches"))
                or (group == "control" and (not q.startswith("M")
                    or rows[q]["exact"] != "1" or vote["text_matches"] != "1"))):
            raise ValueError(f"Invalid blind review for {q}")
        paired[group, int(vote["vote_a"]) + int(vote["vote_b"])] += 1
    print("round24 blind review (group, support count)", paired)
    with (DATA / "round24-hierarchy.csv").open(encoding="utf-8-sig", newline="") as stream:
        hierarchy = list(csv.DictReader(stream))
    seen = set()
    for item in hierarchy:
        pair = item["child"], item["parent"]
        if pair in seen or not all(pair) or pair[0] == pair[1]:
            raise ValueError(f"Invalid hierarchy pair {pair}")
        seen.add(pair)
        if ((item["origin"], item["first"]) not in
                {("existing", "retain"), ("new", "propose"), ("new", "hold")}
                or (item["simulation"] not in {"retain", "revise", ""})
                or (item["first"] == "hold") != (item["simulation"] == "")
                or bool(item["simulation"]) != bool(item["simulation_refs"])):
            raise ValueError(f"Inconsistent hierarchy review for {pair}")
        for ref in (item["refs"] + " " + item["simulation_refs"]).split():
            if not ref.startswith("L") or not ref[1:].isdigit() or not 1 <= int(ref[1:]) <= 455:
                raise ValueError(f"Invalid location for {pair}")
    print("round24 hierarchy decisions", Counter(i["first"] for i in hierarchy),
          "simulation", Counter(i["simulation"] for i in hierarchy if i["simulation"]))
    answers = review_appeals(rows, {v["id"]: v for v in votes if v["group"] == "held"})
    # Combine disjoint question sets only. This is not a single execution.
    multi = sum(int(r["exact"]) for r in answers.values())
    print("Workstation split summary (S24 + M25)", summary["S"], "+", multi, "=", summary["S"] + multi)
    return answers


def review_appeals(previous, held):
    """Keep fixed-draft decisions separate from the fresh multi-hop run."""
    def indexed(name, expected):
        with (DATA / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            raw = list(csv.DictReader(stream))
        by_id = {r["id"]: r for r in raw}
        if len(raw) != len(by_id) or by_id.keys() != expected:
            raise ValueError(f"Question IDs differ in {name}")
        return by_id

    fixed = indexed("round25-regression", set(held))
    groups = Counter()
    for q, r in fixed.items():
        votes = int(held[q]["vote_a"]) + int(held[q]["vote_b"])
        if (r["prior_support"] != str(votes) or r["draft_matches"] != held[q]["text_matches"]
                or r["pass1"] not in {"0","1"} or r["pass2"] not in {"0","1"}
                or r["reviews"] not in {"1","2"}):
            raise ValueError(f"Invalid regression record {q}")
        if r["pass2"] == "1":
            if r["reviews"] != "2" or r["step"] or r["gap"]:
                raise ValueError(f"Incomplete second opinion {q}")
        elif r["step"] not in {"0","1","2","3","4"} or not r["gap"]:
            raise ValueError(f"Missing appeal decision {q}")
        groups[votes, r["pass1"], r["pass2"]] += 1
    rows = indexed("round25", {q for q in previous if q.startswith("M")})
    totals = Counter()
    for q, r in rows.items():
        a, status = r["appeal"], r["status"]
        applied = r["followup"] == "applied"
        if (r["prior24"] != previous[q]["exact"] or r["exact"] not in {"0","1"}
                or r["first"] not in {"0","1"} or r["first"] > r["exact"]
                or status not in {"answered","clarify","no_evidence","unverified"}
                or r["history"] not in {"flag","keep","none"}
                or (r["history"] != "none") != (status in {"answered","clarify"})
                or (status == "answered" and int(r["citations"]) < 1)
                or (status != "answered" and r["exact"] == "1")
                or r["reviews"] not in {"none":{"0"}, "accepted":{"2"}, "rejected":{"1","2"}}.get(a, set())
                or (a == "accepted" and (r["followup"] != "none" or status != "answered"))
                or (a != "none" and r["first"] == "1")):
            raise ValueError(f"Invalid multi-hop review for {q}")
        if r["exact"] != r["first"] and not (a == "accepted" or applied):
            raise ValueError(f"Unexplained gain for {q}")
        totals.update(prior=int(r["prior24"]), exact=int(r["exact"]), first=int(r["first"]),
                      appeal=int(a == "accepted" and r["exact"] == "1"),
                      added=int(applied and r["exact"] == "1"), reviews=int(r["reviews"]),
                      triggered=int(a != "none"), overlap=int(a != "none" and q in fixed))
    print("round25 regression (prior votes, first, second)", groups)
    print("round25 multi-hop", totals)
    return rows


def svg(rows):
    """Draw both panels on a linear 0–100 scale using multi-hop questions only."""
    m = {key: count(rows, key, "M") for key in [*DIRECT, "nojoin"]}
    subset = {q: row for q, row in rows.items() if q.startswith("M")}
    gain = len(changed(subset, "nojoin", "full"))
    loss = len(changed(subset, "full", "nojoin"))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="350" viewBox="0 0 1080 350" role="img" aria-labelledby="title">',
             '<title id="title">第 16 轮历史实验 · MemoryAgentBench 的 100 道多步题，按参考答案统计命中题数</title>',
             '<rect width="1080" height="350" rx="16" fill="#f4f8f7"/>',
             '<g font-family="Arial, Microsoft YaHei, PingFang SC, sans-serif" fill="#163631">',
             '<path d="M630 34V313" stroke="#cadbd5"/>']

    def text(x, y, label, size=20, weight=400, color="#163631"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{label}</text>')

    def bar(x, y, scale, value, color):
        for length, fill in [(100, "#dfe9e6"), (value, color)]:
            parts.append(f'<rect x="{x}" y="{y}" width="{scale * length:.1f}" height="20" rx="4" fill="{fill}"/>')
        text(x + scale * 100 + 16, y + 18, value, 21, 700)

    text(34, 50, "四套系统各检索一次", 25, 700)
    text(34, 83, "第 16 轮历史实验  /  100 道多步题的命中数", 17, 400, "#476660")
    for i, (key, label) in enumerate(DIRECT.items()):
        y = 113 + i * 47
        text(34, y + 17, label, 19, 700 if i == 0 else 400)
        bar(212, y, 3.25, m[key], "#087c69" if i == 0 else "#668782")
    text(34, 316, "每题最多 6 条材料，合计不超过 4,000 字符", 17, 400, "#476660")
    text(666, 50, "只切换知识关联", 25, 700)
    text(666, 83, "同一套 OntoVine，同一批多步题", 17, 400, "#476660")
    for i, (key, label) in enumerate([("nojoin", "关闭"), ("full", "开启")]):
        y = 113 + i * 47
        text(666, y + 17, label, 19, 600)
        bar(729, y, 2.65, m[key], "#668782" if i == 0 else "#087c69")
    text(666, 259, f"净增 {m['full'] - m['nojoin']} 题", 37, 700, "#056854")
    text(666, 311, f"{gain} 题由错转对，{loss} 题由对转错", 19, 400, "#476660")
    return "\n".join(parts + ["</g>", "</svg>", ""])


def check_ablation(rows, readme):
    """Keep the landing page tied to final answers, never retrieval text matches."""
    heading = "### 知识关联消融实验"
    if readme.count(heading) != 1:
        raise ValueError("Expected one knowledge-link ablation section in README.md")
    section = readme.split(heading, 1)[1].split("\n##", 1)[0]
    actual = [[cell.strip().replace("**", "") for cell in line.split("|")[1:-1]]
              for line in section.splitlines() if line.startswith("|")][2:]
    expected, results = [], []
    for prefix, name in (("M", "多步题"), ("S", "单步题"), ("", "全部")):
        group = {q: r for q, r in rows.items() if q.startswith(prefix)}
        n = len(group)
        off, on = count(group, "nojoin"), count(group, "full")
        gain = len(changed(group, "nojoin", "full"))
        loss = len(changed(group, "full", "nojoin"))
        delta = f"{100 * (on - off) / n:+g} 个百分点" if on != off else "持平"
        expected.append([f"{name} · {n} 题", f"{100 * off / n:g}%", f"{100 * on / n:g}%", delta])
        results.append((prefix or "all", f"{off}/{n} -> {on}/{n}", "gains/losses", gain, loss))
    if actual != expected:
        raise ValueError(f"README.md ablation table differs from main.csv: expected {expected}")
    return results


def ranking_svg(rows):
    """Rank only the four direct-answer arms of the historical one-search experiment."""
    if set(rows) != {f"{kind}{i:02}" for kind in "SM" for i in range(100)}:
        raise ValueError("Ranking requires the entire 200-question comparison")
    results = sorted(((name, count(rows, key)) for key, name in DIRECT.items()),
                     key=lambda pair: pair[1], reverse=True)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="282" viewBox="0 0 960 282" role="img" aria-labelledby="title desc" lang="zh-CN">',
        '<title id="title">MemoryAgentBench · 四系统历史单次检索答题排名</title>',
        '<desc id="desc">FactConsolidation 6k，200 题。每题只检索一次，按最终答案命中率排名。Hindsight 使用 Recall。</desc>',
        '<rect width="960" height="282" rx="16" fill="#f3f7f6"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif">',
    ]

    def label(x, y, text, size, weight=400, color="#193c36", anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}"'
                     f' fill="{color}" text-anchor="{anchor}">{text}</text>')

    label(30, 39, "MemoryAgentBench  /  FactConsolidation 6k", 21, 650)
    label(930, 38, "历史排名  ·  单次检索  ·  200 题", 17, 500, "#40665f", "end")
    parts.append('<path d="M30 59H930" stroke="#cddeda"/>')
    for i, (name, correct) in enumerate(results):
        y = 96 + i * 50
        accent = "#08745d" if not i else "#678781"
        weight = 700 if not i else 500
        label(31, y, f"{i+1:02}", 17, 600, accent)
        label(76, y, name, 20, weight)
        parts.append(f'<rect x="269" y="{y-16}" width="454" height="17" rx="4" fill="#dbe8e4"/>')
        parts.append(f'<rect x="269" y="{y-16}" width="{454 * correct / len(rows):.2f}" height="17" rx="4" fill="{accent}"/>')
        label(823, y, f"{correct} / {len(rows)}", 17, 500, "#496861", "end")
        label(929, y, f"{correct * 100 / len(rows):g}%", 23, 700, "#08634e" if not i else "#243f3c", "end")
    return "\n".join(parts + ["</g>", "</svg>", ""])


def coverage_svg(answers):
    """Plot text matches at retrieval separately from final exact answers."""
    fields = ("lexical", "vector", "hybrid", "linked")
    with (DATA / "retrieval-coverage.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["id", *fields]:
            raise ValueError("Unexpected coverage columns")
        rows = list(reader)
    if len(rows) != 100 or {r["id"] for r in rows} != answers.keys():
        raise ValueError("Coverage and answer questions differ")
    if any(r[key] not in {"0", "1"} for r in rows for key in fields):
        raise ValueError("Invalid coverage flag")
    counts = [sum(int(r[k]) for r in rows) for k in fields]
    gains = sum(r["linked"] > r["hybrid"] for r in rows)
    losses = sum(r["linked"] < r["hybrid"] for r in rows)
    answered = sum(r["status"] == "answered" for r in answers.values())
    exact = sum(int(r["exact"]) for r in answers.values())
    print("Multi-hop reference text @6", dict(zip(fields, counts)), "gains/losses", gains, losses)
    print("Multi-hop final answers: exact/answered/total", exact, answered, len(answers))
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="322" viewBox="0 0 1040 322" role="img" aria-labelledby="title desc" lang="zh-CN">',
        '<title id="title">OntoVine · MemoryAgentBench 100 道多步题</title>',
        '<desc id="desc">左侧统计前六条原文能找到参考答案文字的题数。右侧统计最终答复与参考答案匹配的题数。</desc>',
        '<rect width="1040" height="322" rx="15" fill="#f3f7f6"/>',
        '<rect x="654" width="386" height="322" rx="15" fill="#103f38"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif" fill="#153d39">',
    ]

    def label(x, y, value, size, weight=400, color="#153d39"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{value}</text>')

    label(30, 43, "检索结果中的答案文字覆盖率", 24, 700)
    label(30, 75, "每题最多取 6 条原文，统计包含参考答案文字的题数", 16, 400, "#456761")
    for i, (name, value) in enumerate(zip(("关键词", "向量", "混合检索", "混合检索 + 知识关联"), counts)):
        y = 103 + i * 42
        color = "#087964" if i == 3 else "#75928f"
        label(30, y + 16, name, 17, 650 if i == 3 else 400)
        parts.append(f'<rect x="217" y="{y}" width="335" height="18" rx="4" fill="#dce8e6"/>')
        parts.append(f'<rect x="217" y="{y}" width="{value * 3.35:.2f}" height="18" rx="4" fill="{color}"/>')
        label(571, y + 16, f"{value}%", 19, 700)
    label(30, 292, f"知识关联使 {gains} 题新增覆盖，{losses} 题失去覆盖，净增 {gains-losses} 题。", 17, 600, "#096653")
    label(684, 43, "最终答题结果", 24, 700, "#ffffff")
    label(684, 75, "MemoryAgentBench  ·  100 道多步题", 16, 400, "#c1e3dc")
    label(680, 153, f"{exact} / 100", 52, 650, "#ffffff")
    label(684, 189, "最终答复命中参考答案", 18, 500, "#e0f1eb")
    parts.append('<path d="M684 214H1008" stroke="#48726b"/>')
    label(684, 252, f"{answered} 题给出确定答复，全部附有引文", 17, 500, "#ffffff")
    label(684, 286, f"{100-answered} 题未给出确定答复，计入总题数", 16, 400, "#c1e3dc")
    return "\n".join(parts + ["</g>", "</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-chart", action="store_true", help="Regenerate the README and benchmark charts")
    args = parser.parse_args()
    primary, primary_scores = load("main")
    for result in check_ablation(primary, (ROOT / "README.md").read_text(encoding="utf-8")):
        print("Link ablation", *result)
    rerun, rerun_scores = load("round17")
    pilot, pilot_scores = load("pilot")
    if len(primary.keys() & pilot.keys()) != 27:
        raise ValueError("Unexpected overlap between suites")
    report("round17", rerun, rerun_scores)
    review_rerun(rerun, primary)
    archived = review_evidence(primary, rerun)
    review_evidence(primary, rerun, "round21", archived)
    previous = review_evidence(primary, rerun, "round22", archived)
    review_followup(previous)
    review_induction()
    answers = review_unified(previous)
    report("main", primary, primary_scores)
    report("pilot", pilot, pilot_scores)
    for path, chart in ((CHART, svg(primary)),
                        (CHART.with_name("answer-ranking.svg"), ranking_svg(primary)),
                        (CHART.with_name("retrieval-coverage.svg"), coverage_svg(answers))):
        if args.write_chart:
            path.write_text(chart, encoding="utf-8", newline="\n")
        elif path.read_text(encoding="utf-8") != chart:
            raise SystemExit(f"{path.name} differs from results. Run python -m tools.scorecard --write-chart")


if __name__ == "__main__":
    main()
