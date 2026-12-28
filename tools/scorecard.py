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


LANGUAGES = {"en": "README.md", "zh-CN": "README.zh-CN.md"}

PRIMARY = "#1663be"
COMPARISON = "#7387a2"
INK = "#1c283d"
MUTED = "#586b83"
BACKGROUND = "#f6f9fd"
LINE = "#dfe5ee"
PALE = "#e9f1fd"


def svg(rows, lang="en"):
    """Draw both panels on a linear 0–100 scale using multi-hop questions only."""
    m = {key: count(rows, key, "M") for key in [*DIRECT, "nojoin"]}
    subset = {q: row for q, row in rows.items() if q.startswith("M")}
    gain = len(changed(subset, "nojoin", "full"))
    loss = len(changed(subset, "full", "nojoin"))
    zh = lang == "zh-CN"
    title = ("第 16 轮历史实验 · MemoryAgentBench 的 100 道多步题，按参考答案统计命中题数" if zh else
             "MemoryAgentBench, round 16 · Correct answers on 100 multi-hop questions")
    desc = (f"OntoVine 关闭关联检索时答对 {m['nojoin']} 题，开启后答对 {m['full']} 题。" if zh else
            f"OntoVine answered {m['nojoin']} questions correctly without link traversal and {m['full']} with it.")
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="350" viewBox="0 0 1080 350" role="img" aria-labelledby="title desc" lang="{lang}">',
             f'<title id="title">{title}</title>',
             f'<desc id="desc">{desc}</desc>',
             f'<rect width="1080" height="350" rx="16" fill="{BACKGROUND}"/>',
             f'<g font-family="Arial, Microsoft YaHei, PingFang SC, sans-serif" fill="{INK}">',
             f'<path d="M630 34V313" stroke="{LINE}"/>']

    def text(x, y, label, size=20, weight=400, color=INK):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{label}</text>')

    def bar(x, y, scale, value, color):
        for length, fill in [(100, PALE), (value, color)]:
            parts.append(f'<rect x="{x}" y="{y}" width="{scale * length:.1f}" height="20" rx="4" fill="{fill}"/>')
        text(x + scale * 100 + 16, y + 18, value, 21, 700)

    text(34, 50, "四套系统各检索一次" if zh else "Four systems, one retrieval per question", 25, 700)
    text(34, 83, "第 16 轮历史实验  /  100 道多步题的命中数" if zh else "Round 16  /  Correct answers out of 100 multi-hop questions", 17, 400, MUTED)
    for i, (key, label) in enumerate(DIRECT.items()):
        y = 113 + i * 47
        text(34, y + 17, label, 19, 700 if i == 0 else 400)
        bar(212, y, 3.25, m[key], PRIMARY if i == 0 else COMPARISON)
    text(34, 316, "每题最多 6 条材料，合计不超过 4,000 字符" if zh else "Up to 6 passages and 4,000 characters per question", 17, 400, MUTED)
    text(666, 50, "只切换知识关联" if zh else "Effect of following links", 25, 700)
    text(666, 83, "同一套 OntoVine，同一批多步题" if zh else "Same OntoVine index and questions", 17, 400, MUTED)
    for i, (key, label) in enumerate([("nojoin", "关闭" if zh else "Off"), ("full", "开启" if zh else "On")]):
        y = 113 + i * 47
        text(666, y + 17, label, 19, 600)
        bar(729, y, 2.65, m[key], COMPARISON if i == 0 else PRIMARY)
    net = m["full"] - m["nojoin"]
    text(666, 259, f"净增 {net} 题" if zh else f"{net:+d} correct answers", 37, 700, PRIMARY)
    text(666, 311, f"{gain} 题由错转对，{loss} 题由对转错" if zh else
         f"{gain} gained, {loss} lost", 19, 400, MUTED)
    return "\n".join(parts + ["</g>", "</svg>", ""])


def check_ablation(rows, readme, lang="en"):
    """Keep each README tied to final answers, never retrieval text matches."""
    zh = lang == "zh-CN"
    heading = "### 知识关联消融实验" if zh else "### Knowledge-link ablation"
    if readme.count(heading) != 1:
        raise ValueError(f"Expected one knowledge-link ablation section in {LANGUAGES[lang]}")
    section = readme.split(heading, 1)[1].split("\n##", 1)[0]
    actual = [[cell.strip().replace("**", "") for cell in line.split("|")[1:-1]]
              for line in section.splitlines() if line.startswith("|")][2:]
    expected, results = [], []
    unit, unchanged, noun = ("个百分点", "持平", "题") if zh else ("pp", "No change", "questions")
    labels = ("多步题", "单步题", "全部") if zh else ("Multi-hop", "Single-hop", "All")
    for prefix, name in zip(("M", "S", ""), labels):
        group = {q: r for q, r in rows.items() if q.startswith(prefix)}
        n = len(group)
        off, on = count(group, "nojoin"), count(group, "full")
        gain = len(changed(group, "nojoin", "full"))
        loss = len(changed(group, "full", "nojoin"))
        delta = f"{100 * (on - off) / n:+g} {unit}" if on != off else unchanged
        expected.append([f"{name} · {n} {noun}", f"{100 * off / n:g}%", f"{100 * on / n:g}%", delta])
        results.append((prefix or "all", f"{off}/{n} -> {on}/{n}", "gains/losses", gain, loss))
    if actual != expected:
        raise ValueError(f"{LANGUAGES[lang]} ablation table differs from main.csv: expected {expected}")
    return results


def ranking_svg(rows, lang="en"):
    """Rank only the four direct-answer arms of the historical one-search experiment."""
    if set(rows) != {f"{kind}{i:02}" for kind in "SM" for i in range(100)}:
        raise ValueError("Ranking requires the entire 200-question comparison")
    results = sorted(((name, count(rows, key)) for key, name in DIRECT.items()),
                     key=lambda pair: pair[1], reverse=True)
    zh = lang == "zh-CN"
    title = ("MemoryAgentBench · 四系统历史单次检索答题排名" if zh else
             "MemoryAgentBench · Single-retrieval ranking for four systems")
    desc = ("FactConsolidation 6k，第 16 轮，200 题。每题只检索一次，按最终答案命中率排名。Hindsight 使用 Recall。" if zh else
            "FactConsolidation 6k, round 16. Final answer accuracy on 200 questions, with one retrieval per question. "
            "Hindsight used Recall.")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="282" viewBox="0 0 960 282" role="img" aria-labelledby="title desc" lang="{lang}">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">{desc}</desc>',
        f'<rect width="960" height="282" rx="16" fill="{BACKGROUND}"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif">',
    ]

    def label(x, y, text, size, weight=400, color=INK, anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}"'
                     f' fill="{color}" text-anchor="{anchor}">{text}</text>')

    label(30, 39, "MemoryAgentBench  /  FactConsolidation 6k", 21, 650)
    label(930, 38, "第 16 轮  ·  单次检索  ·  200 题" if zh else "Round 16  ·  One retrieval  ·  200 questions", 17, 500, MUTED, "end")
    parts.append(f'<path d="M30 59H930" stroke="{LINE}"/>')
    for i, (name, correct) in enumerate(results):
        y = 96 + i * 50
        accent = PRIMARY if not i else COMPARISON
        weight = 700 if not i else 500
        label(31, y, f"{i+1:02}", 17, 600, PRIMARY if not i else MUTED)
        label(76, y, name, 20, weight)
        parts.append(f'<rect x="269" y="{y-16}" width="454" height="17" rx="4" fill="{PALE}"/>')
        parts.append(f'<rect x="269" y="{y-16}" width="{454 * correct / len(rows):.2f}" height="17" rx="4" fill="{accent}"/>')
        label(823, y, f"{correct} / {len(rows)}", 17, 500, MUTED, "end")
        label(929, y, f"{correct * 100 / len(rows):g}%", 23, 700, PRIMARY if not i else INK, "end")
    return "\n".join(parts + ["</g>", "</svg>", ""])


def coverage_svg(answers, lang="en"):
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
    zh = lang == "zh-CN"
    if not zh:
        print("Multi-hop reference text @6", dict(zip(fields, counts)), "gains/losses", gains, losses)
        print("Multi-hop final answers: exact/answered/total", exact, answered, len(answers))
    title = ("OntoVine · MemoryAgentBench 100 道多步题" if zh else
             "OntoVine · 100 multi-hop questions from MemoryAgentBench")
    desc = ("左侧统计前 6 条原文含参考答案文字的题数。右侧统计第 25 轮最终答复与参考答案匹配的题数。" if zh else
            "The left panel counts questions with a reference string in the top 6 passages. "
            "The right panel counts final answers that matched a reference in round 25.")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="322" viewBox="0 0 1040 322" role="img" aria-labelledby="title desc" lang="{lang}">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">{desc}</desc>',
        f'<rect width="1040" height="322" rx="15" fill="{BACKGROUND}"/>',
        f'<rect x="654" width="386" height="322" rx="15" fill="{PRIMARY}"/>',
        f'<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif" fill="{INK}">',
    ]

    def label(x, y, value, size, weight=400, color=INK):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{value}</text>')

    label(30, 43, "检索结果中的答案文字覆盖率" if zh else "Reference text in retrieved passages", 24, 700)
    label(30, 75, "每题最多取 6 条原文，统计包含参考答案文字的题数" if zh else "Share of questions with a reference string in the top 6 passages", 16, 400, MUTED)
    modes = (("关键词", "向量", "混合检索", "混合检索 + 知识关联") if zh else
             ("Lexical", "Vector", "Hybrid", "Hybrid + links"))
    for i, (name, value) in enumerate(zip(modes, counts)):
        y = 103 + i * 42
        color = PRIMARY if i == 3 else COMPARISON
        label(30, y + 16, name, 17, 650 if i == 3 else 400)
        parts.append(f'<rect x="217" y="{y}" width="335" height="18" rx="4" fill="{PALE}"/>')
        parts.append(f'<rect x="217" y="{y}" width="{value * 3.35:.2f}" height="18" rx="4" fill="{color}"/>')
        label(571, y + 16, f"{value}%", 19, 700)
    label(30, 292, f"知识关联使 {gains} 题新增覆盖，{losses} 题失去覆盖，净增 {gains-losses} 题。" if zh else
          f"Following links gained {gains} matches and lost {losses}, a net gain of {gains-losses}.", 17, 600, PRIMARY)
    label(684, 43, "最终答题结果" if zh else "Final answer accuracy", 24, 700, "#ffffff")
    label(684, 75, "第 25 轮  ·  100 道多步题" if zh else "Round 25  ·  100 multi-hop questions", 16, 400, PALE)
    label(680, 153, f"{exact} / 100", 52, 650, "#ffffff")
    label(684, 189, "最终答复命中参考答案" if zh else "answers matched a reference", 18, 500, PALE)
    parts.append('<path d="M684 214H1008" stroke="#7ca4d6"/>')
    label(684, 252, f"{answered} 题给出确定答复，全部附有引文" if zh else f"{answered} definite answers, all with citations", 17, 500, "#ffffff")
    label(684, 286, f"{100-answered} 题未给出确定答复，计入总题数" if zh else f"{100-answered} questions had no definite answer", 16, 400, PALE)
    return "\n".join(parts + ["</g>", "</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-chart", action="store_true", help="Regenerate the README and benchmark charts")
    args = parser.parse_args()
    primary, primary_scores = load("main")
    for lang, filename in LANGUAGES.items():
        checks = check_ablation(primary, (ROOT / filename).read_text(encoding="utf-8"), lang)
        if lang == "en":
            for result in checks:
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
    for lang in LANGUAGES:
        directory = CHART.parent if lang == "en" else CHART.parent / lang
        if args.write_chart:
            directory.mkdir(exist_ok=True)
        for name, chart in ((CHART.name, svg(primary, lang)),
                            ("answer-ranking.svg", ranking_svg(primary, lang)),
                            ("retrieval-coverage.svg", coverage_svg(answers, lang))):
            path = directory / name
            if args.write_chart:
                path.write_text(chart, encoding="utf-8", newline="\n")
            elif not path.is_file() or path.read_text(encoding="utf-8") != chart:
                raise SystemExit(f"{path.relative_to(ROOT)} differs from results. "
                                 "Run python -m tools.scorecard --write-chart")


if __name__ == "__main__":
    main()
