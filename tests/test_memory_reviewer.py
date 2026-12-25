"""Read-only semantic review. Model fixtures cover protocol and ownership only."""
from copy import deepcopy
import json
import unittest

from team_memory.memory_graph import build_graph
from team_memory.memory_reviewer import review
from tests.test_memory_graph import judgment, part


def graph(rows):
    return build_graph(rows, dict(active=[], classes=[], relations=[]))


def reply(payload, *issues):
    disputed = {x["n"] for x in issues}
    return dict(ok=[t["n"] for t in payload["tasks"] if t["n"] not in disputed], issues=list(issues))


def flag(task, kind, refs=None):
    return dict(n=task["n"], kind=kind, refs=task["refs"] if refs is None else refs,
                reason="原件中给出的条件与当前对象不一致。")


def linked_rows():
    classes = [dict(编号=k, 名称=name, 含义=name, 上位="", 别名=[])
               for k, name in [("S", "试验台"), ("T", "实验室")]]
    relation = dict(编号="R", 名称="位于", 起点="S", 终点="T", 含义="设备所在实验室")
    rows = [judgment("A", "甲台位于乙室。")]
    row, = rows

    def proposal(kind, key, **fields):
        return dict(id=key, kind=kind, candidate=dict(依据=["A1"], **fields), used_ids=["A"],
                    evidence=[dict(编号="A1", 版本=1, 来源=dict(材料编号="A", 版本=1),
                                   原话依据=deepcopy(row["refs"]))])

    items = [proposal("概念", c["编号"], 名称=c["名称"], 含义=c["含义"], 上位="") for c in classes]
    items += [proposal("关系", "R", 名称="位于", 起点="试验台", 终点="实验室", 含义=relation["含义"]),
              proposal("说法", "X", 主语="试验台", 关系="位于", 宾语="实验室", 极性="肯定",
                       限定="主语实例：甲台；宾语实例：乙室")]
    return rows, build_graph(rows, dict(active=items, classes=classes, relations=[relation]))


class ReviewerTests(unittest.TestCase):
    def setUp(self):
        a = judgment("A", "均速取峰值的一半。", "圆管理想抛物线入口。")
        b = judgment("B", "平行板理想抛物线入口取峰值的三分之二。")
        b["explanations"] = [part("B", "圆管越靠外的等宽圆环面积越大。", "推导")]
        a["question"] = b["question"] = "怎样计算均速？"
        a["private_notes"] = "严禁发出的整理意见"
        self.rows = [a, b, dict(judgment("C", "不相关的内部记录"), question="另一个问题")]
        self.graph = graph(self.rows)

    def run_review(self, fn, ids=("A", "B")):
        return review(self.rows, self.graph, ids, model=lambda s, p: fn(p))

    def test_location_and_scope_differ_for_atom_link_and_combination(self):
        saved = deepcopy((self.rows, self.graph))

        def respond(payload):
            text = json.dumps(payload, ensure_ascii=False)
            self.assertNotIn("整理意见", text)
            self.assertNotIn("不相关的内部记录", text)
            atoms = [t for t in payload["tasks"] if t["layer"] == "atom"]
            self.assertEqual(len(atoms), 4)
            note, = [t for t in payload["tasks"] if t.get("kind") == "explanation"]
            group, = [t for t in payload["tasks"] if t["layer"] == "composite"]
            self.assertEqual(len(group["members"]), 2)
            return json.dumps(reply(payload, flag(atoms[1], "scope"), flag(note, "attachment"),
                                    flag(group, "merge", [1, 3])))

        report = self.run_review(respond)
        self.assertEqual(len(report["checks"]), 7)
        a, b, c = report["suggestions"]
        self.assertEqual((a["target"], a["part"], a["refs"][0]["位置"]), ("A", "limits", "脚注"))
        self.assertEqual((b["layer"], b["target"], b["part"], b["index"]), ("link", "B", "explanations", 0))
        self.assertEqual([r["位置"] for r in b["refs"]], ["正文", "推导"])
        self.assertEqual((c["layer"], c["scope"]), ("composite", ["A", "B"]))
        self.assertFalse(report["changed"])
        self.assertEqual(saved, (self.rows, self.graph))
        self.assertEqual(sum(c["status"] == "review" for c in report["checks"]), 3)

    def test_edge_checked_independently_using_approved_endpoints_and_instances(self):
        rows, bank = linked_rows()

        def respond(system, payload):
            edge, = [t for t in payload["tasks"] if t.get("kind") == "edge"]
            self.assertEqual([edge[k] for k in ("subject", "predicate", "object")], ["试验台", "位于", "实验室"])
            self.assertEqual(edge["instances"], {"source": "甲台", "target": "乙室"})
            return reply(payload, flag(edge, "direction"))

        report = review(rows, bank, ["A"], model=respond)
        item, = report["suggestions"]
        self.assertEqual(item["edge_id"], bank["edges"][0]["id"])
        self.assertEqual(item["part"], "edge")
        self.assertEqual(item["refs"], rows[0]["refs"])
        self.assertEqual(report["checks"][0]["status"], "checked")

    def test_missing_model_never_reports_a_pass(self):
        result = review(self.rows, self.graph, ["A"])
        self.assertEqual(result["calls"], 0)
        self.assertEqual(result["model_status"], "not_requested")
        self.assertEqual({r["status"] for r in result["checks"]}, {"unchecked"})
        self.assertFalse(result["suggestions"])
        self.assertEqual(self.run_review(None, [])["model_status"], "empty")

    def test_protocol_must_cover_all_tasks_and_cite_only_matching_evidence(self):
        def invalid_cases(p):
            a, _, b, _, _, note, group = p["tasks"]
            atom = flag(a, "scope")
            yield dict(ok=[], issues=[])
            yield dict(ok=[True, 2, 3, 4, 5, 6, 7], issues=[])
            yield '{"ok":[],"ok":[1,2,3,4,5,6,7],"issues":[]}'
            yield dict(reply(p), publish=True)
            yield dict(reply(p), issues=[atom])
            yield reply(p, atom, atom)
            yield reply(p, flag(a, "scope", b["refs"]))
            yield reply(p, flag(a, "merge"))
            yield reply(p, flag(a, "value", [True]))
            yield reply(p, dict(atom, reason="  "))
            yield reply(p, dict(atom, action="retire"))
            yield reply(p, flag(note, "attachment", [3]))
            yield reply(p, flag(group, "conflict", [1, 2]))
            yield reply(p, flag(group, "merge", [1, 1]))

        pages = []
        self.run_review(lambda p: pages.append(p) or reply(p))
        for bad in invalid_cases(pages[0]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.run_review(lambda p: bad)

    def test_outside_context_is_never_a_target(self):
        def respond(p):
            group = p["tasks"][-1]
            self.assertEqual(len(group["context"]), 1)
            refs = group["context"][0]["refs"]
            return reply(p, flag(group, "merge", [1, *refs]))

        report = self.run_review(respond, ["A"])
        item, = report["suggestions"]
        self.assertEqual(item["scope"], ["A"])
        self.assertEqual(item["context_ids"], ["B"])
        with self.assertRaises(ValueError):
            self.run_review(lambda p: reply(p, flag(p["tasks"][-1], "support", [3])), ["A"])

    def test_changed_claim_or_source_hidden_before_dispatch_and_during_review(self):
        for patch in ({"version": 2}, {"visible": False}, {"status": "pending"}):
            rows = deepcopy(self.rows)
            rows[0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(PermissionError):
                review(rows, self.graph, ["A"], model=lambda *_: self.fail("不得发送旧快照"))
        rows, bank = linked_rows()
        bank["edges"][0]["assertions"][0]["evidence"][0]["refs"][0]["可读"] = False
        with self.assertRaises(PermissionError):
            review(rows, bank, ["A"], model=lambda *_: self.fail("不得发送隐藏引文"))

        def withdrawn(payload):
            self.rows[0]["limits"][0]["refs"][0]["可读"] = False
            return reply(payload)

        with self.assertRaises(PermissionError):
            self.run_review(withdrawn)

    def test_no_quoting_a_forged_pointer_or_hidden_duplicate(self):
        rows = [*self.rows, dict(self.rows[0], visible=False)]
        with self.assertRaises(PermissionError):
            review(rows, graph(rows), ["A"], model=lambda *_: self.fail("不应复核"))
        rows, bank = linked_rows()
        bank["edges"][0]["assertions"][0]["evidence"][0]["refs"][0]["位置"] = "伪造"
        with self.assertRaises(PermissionError):
            review(rows, bank, ["A"], model=lambda *_: self.fail("不应复核"))

    def test_no_mutable_model_pointer_to_evidence(self):
        def change(payload):
            payload["quotes"][0]["text"] = "替换后的伪引文"
            return reply(payload, flag(payload["tasks"][0], "value"))

        result = self.run_review(change)
        self.assertEqual(result["suggestions"][0]["refs"], self.rows[0]["refs"])
        result["suggestions"][0]["refs"][0]["位置"] = "已改变"
        self.assertEqual(self.rows[0]["refs"][0]["位置"], "正文")

    def test_stale_edge_fields_rejected_but_duplicate_grounded_assertions_allowed(self):
        rows, bank = linked_rows()
        edge = bank["edges"][0]
        edge["assertions"].append(dict(deepcopy(edge["assertions"][0]), id="renewal"))
        report = review(rows, bank, ["A"], model=lambda _, p: reply(p))
        self.assertEqual(sum(c["layer"] == "link" for c in report["checks"]), 1)
        for update in (dict(polarity="否定"), dict(limits="外部未通过的条件"),
                       dict(instances={"source": "乙室", "target": "甲台"}), dict(id="伪造")):
            stale = deepcopy(bank)
            stale["edges"][0].update(update)
            with self.subTest(update=update), self.assertRaises(PermissionError):
                review(rows, stale, ["A"], model=lambda *_: self.fail("不应发送"))

    def test_withdrawn_batch_during_callback_discards_outcome(self):
        def withdraw(payload):
            self.rows.clear()
            return reply(payload)

        with self.assertRaises(PermissionError):
            self.run_review(withdraw)

    def test_oversized_pages_split_without_losing_or_rechecking_atoms(self):
        rows = [dict(judgment(str(i), "材料" * 650), question="同题") for i in range(24)]
        result = review(rows, graph(rows), [r["id"] for r in rows], model=lambda _, p: reply(p))
        self.assertGreater(result["calls"], 2)
        atoms = [c for c in result["checks"] if c["layer"] == "atom"]
        self.assertEqual([a["target"] for a in atoms], [r["id"] for r in rows])
        self.assertTrue(all(c["omitted"] > 0 for c in result["checks"] if c["layer"] == "composite"))
        self.assertFalse(result["suggestions"])
        too_long = [judgment("A", "原件" * 20000)]
        with self.assertRaises(ValueError):
            review(too_long, graph(too_long), ["A"], model=lambda *_: self.fail("禁止截断后核验"))
