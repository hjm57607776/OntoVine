import unittest
from unittest.mock import patch

from formation.dialogue_completion import complete_group
from formation.dialogue_evidence import admissible
from formation.grounded_scope import compare_profiles, describe
from formation.knowledge_history import extract_turn


def sample(text="Use bronze, silver, steel - I love steel!", count=2):
    turn = dict(bank="lab", seq=2, turn=3, role="author", date="2026", loc="a", text=text)
    atoms = list(extract_turn(turn))
    head = text[:atoms[count - 1]["end"]]
    row = dict(atoms[0], end=len(head), text=head, profile=describe(head), lists=[])
    tail = dict(atoms[count], profile=describe(atoms[count]["text"]))
    return row, turn, tail


def check(row, turn, *peers, query="", **opts):
    def permitted(r):
        return (r["bank"] == "lab" and admissible(r)
                and compare_profiles(describe(query), r["profile"])["status"] != "conflict")

    return complete_group([row], {("lab", "a"): turn}, [row, *peers], permitted, **opts)[0]


class Completion(unittest.TestCase):
    def test_verbatim_and_budget(self):
        row, turn, tail = sample()
        result = check(row, turn)
        self.assertEqual(result["text"].strip(), "Use bronze, silver, steel")
        self.assertEqual(result["text"], turn["text"][result["start"]:result["end"]])
        self.assertEqual(result["end"], tail["end"])
        self.assertIs(check(row, turn, cap=len(result["text"])), row)
        self.assertEqual(row["text"], "Use bronze, silver,")

    def test_missing_or_blocked(self):
        row, turn, tail = sample()
        for flag in ("active", "visible", "eligible"):
            with self.assertRaises(PermissionError):
                check(dict(row, **{flag: False}), turn)
            self.assertIs(check(row, dict(turn, **{flag: False})), row)
            self.assertIs(check(row, turn, dict(tail, **{flag: False})), row)
        for key in ("bank", "seq", "role", "turn", "loc", "date"):
            with self.assertRaises(PermissionError):
                check(row, dict(turn, **{key: "other"}))
        with self.assertRaises(PermissionError):
            check(row, dict(turn, text="*" + turn["text"][1:]))
        with self.assertRaises(PermissionError):
            complete_group([row, dict(row, bank="other")], {}, [], admissible)

    def test_no_reprojection_across_arbitrary_gap(self):
        for suffix in (" I love steel.", " I love steel, iron.", " steel.",
                       " I love steel. Iron is used.", "\n steel - I like it."):
            row, turn, _ = sample()
            self.assertIs(check(row, dict(turn, text=row["text"] + suffix)), row)
        row, turn, _ = sample("Use lime, wheat, Version 7 - I prefer this.")
        self.assertIs(check(row, turn, query="Version 4"), row)

    def test_same_sentence_requires_contiguous_visible_unseen_atom(self):
        row, turn, tail = sample("Use " + "wire " * 82 + "under 8 mm.", count=1)
        self.assertIs(check(row, turn, tail), row)
        mode = dict(indexed={"seen": {row["id"]}})
        self.assertEqual(check(row, turn, tail, **mode)["text"], turn["text"])
        self.assertIs(check(row, turn, **mode), row)
        self.assertIs(check(row, turn, tail, indexed={"seen": {tail["id"]}}), row)
        for override in (dict(visible=False), dict(active=False), dict(eligible=False),
                         dict(role="outsider"), dict(turn=4), dict(loc="b"), dict(bank="other"),
                         dict(kind="hold"), dict(kind="private"), dict(text="wrong"),
                         dict(start=tail["start"] + 1), dict(title="I love it.")):
            self.assertIs(check(row, turn, dict(tail, **override), **mode), row)
        row, turn, tail = sample("Use wire. Measure the frame.", count=1)
        self.assertIs(check(row, turn, tail, **mode), row)

    def test_reader_and_fresh_resolution(self):
        from benchmarks import fixed10_bank as bank
        from benchmarks.kb13_expansion import augment
        row, turn, tail = sample()
        db = bank.Index.__new__(bank.Index)
        db.hist = {("lab", "a"): turn}
        db.load = lambda name: ([row], None, {}, {}, set(), None, None, [])
        q = dict(bank="lab", question="Which materials?")
        with patch.object(bank, "files", return_value=[]), patch.object(bank, "embed_batch", return_value=[0]), \
                patch.object(bank, "retrieve", return_value={"records": [row]}):
            search, resolve = db.reader(q["bank"], q["question"])
            original = search(q["question"])
            for edition in ("r1", "r2"):
                revised = augment(edition, db, q, search, original)
                self.assertNotEqual(original[0]["id"], revised[0]["id"])
                self.assertEqual(search(q["question"]), original)
                used = resolve([revised[0]["id"]])["used"][0]
                self.assertEqual(used["refs"][0]["终点"], tail["end"])
                self.assertNotIn("I love", revised[0]["text"])
            for bad in (dict(q, bank="other"), dict(q, question="Another question")):
                with self.assertRaises(PermissionError):
                    augment("r1", db, bad, search, original)
            for cards in (original * 17, [dict(original[0], id="fake")], [dict(original[0], text="fake")]):
                with self.assertRaises(PermissionError):
                    augment("r1", db, q, search, cards)
            turn["text"] = turn["text"].replace("steel", "zinc")
            with self.assertRaises(PermissionError):
                resolve([revised[0]["id"]])
