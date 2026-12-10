"""Seam: the configuration's "lorebook" may be a list of files (each in the source folder or, for an extracted
embedded-lore file, in the world folder); the books load in order, a title or id in two books fails naming both, the
fidelity check compares each entry with its own book, and the single-string form behaves as before."""
import contextlib, copy, io, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture  # puts scripts/ on the path

import build_world

CFG = {"author": "a", "cards": {}, "games": {"g": {"worldName": "W", "main": []}}}


def entry(uid, comment, content=None, **kw):
    return {"uid": uid, "comment": comment, "name": "", "key": [f"k{uid}"], "content": content or f"text {comment}", **kw}


def book(path: Path, *entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"entries": {str(e["uid"]): e for e in entries}}), encoding="utf-8")


class TwoLorebooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "source"
        self.wdir = Path(tmp.name) / "world"
        self.wdir.mkdir()
        book(self.src / "a.json", entry(2, "Beta"), entry(1, "Alpha"))
        book(self.src / "b.json", entry(1, "Gamma"), entry(2, "Delta"))

    def load(self, value):
        return build_world.load_lorebooks(value, self.src, self.wdir)

    def test_two_books_concatenate_in_order(self):
        lore, report = self.load(["a.json", "b.json"])
        self.assertEqual([build_world.lore_name(e) for e in lore], ["Alpha", "Beta", "Gamma", "Delta"])
        self.assertEqual(report, ["lorebook a.json: 2 entries", "lorebook b.json: 2 entries"])

    def test_built_world_counts_and_fidelity(self):
        lore, _ = self.load(["a.json", "b.json"])
        cfg = {**CFG, "fixes": [{"kind": "drop_lore_entry", "entry": "Gamma"}]}
        built = build_world.apply_fixes({}, copy.deepcopy(lore), cfg["fixes"], [], "g", cfg["games"])
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, built, [])
        self.assertEqual(len(draft["loreEntries"]), 4 - 1)
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["loreEntries"][-1]["content"] = "changed"
        problems = build_world.verify(draft, cfg, {}, lore, "g")
        self.assertTrue(any("lore_delta: content differs" in p for p in problems))

    def test_title_in_two_books_fails_naming_both(self):
        book(self.src / "c.json", entry(1, "Alpha", "other text"))
        with self.assertRaises(SystemExit) as cm:
            self.load(["a.json", "c.json"])
        msg = str(cm.exception)
        self.assertIn("a.json", msg)
        self.assertIn("c.json", msg)
        self.assertIn("Alpha", msg)

    def test_id_in_two_books_fails_naming_both(self):
        book(self.src / "c.json", entry(1, "alpha!"))
        with self.assertRaises(SystemExit) as cm:
            self.load(["a.json", "c.json"])
        msg = str(cm.exception)
        self.assertIn("a.json", msg)
        self.assertIn("c.json", msg)
        self.assertIn("lore_alpha", msg)

    def test_a_world_folder_file_in_the_list(self):
        book(self.wdir / "extracted.json", entry(1, "Epsilon"))
        lore, report = self.load(["a.json", "extracted.json"])
        self.assertEqual([build_world.lore_name(e) for e in lore], ["Alpha", "Beta", "Epsilon"])
        self.assertEqual(report[-1], "lorebook extracted.json: 1 entries")

    def test_a_missing_file_fails_naming_it(self):
        with self.assertRaises(SystemExit) as cm:
            self.load(["a.json", "nope.json"])
        self.assertIn("nope.json", str(cm.exception))

    def test_constant_and_disabled_entries_collide_too(self):
        for kw in ({"constant": True}, {"disable": True}):
            book(self.src / "c.json", entry(1, "Alpha", **kw))
            with self.assertRaises(SystemExit, msg=str(kw)) as cm:
                self.load(["a.json", "c.json"])
            self.assertIn("a.json", str(cm.exception))

    def test_empty_id_in_two_books_fails_naming_both(self):
        book(self.src / "e1.json", entry(1, "!!!"))
        book(self.src / "e2.json", entry(1, "???"))
        with self.assertRaises(SystemExit) as cm:
            self.load(["e1.json", "e2.json"])
        self.assertIn("e1.json", str(cm.exception))
        self.assertIn("e2.json", str(cm.exception))

    def test_names_outside_both_folders_are_refused(self):
        book(self.src.parent / "outside.json", entry(1, "Zed"))
        for name in ("../outside.json", "../../x.json", str((self.src.parent / "outside.json").resolve())):
            with self.assertRaises(SystemExit, msg=name) as cm:
                self.load(["a.json", name])
            self.assertIn(name, str(cm.exception))

    def test_constant_in_second_book_counts_and_is_checked(self):
        book(self.src / "c.json", entry(1, "Rule", "The law.\nSecond line.", constant=True), entry(2, "Epsilon"))
        lore, _ = self.load(["a.json", "c.json"])
        cfg = {**CFG, "fixes": []}
        built = build_world.apply_fixes({}, copy.deepcopy(lore), [], [], "g", cfg["games"])
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, built, [])
        self.assertEqual(len(draft["loreEntries"]), 2 + 1)  # Alpha, Beta, Epsilon; the constant is not one of them
        self.assertEqual(draft["settingSummary"], "The law.\nSecond line.")
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["settingSummary"] = "The law."
        problems = build_world.verify(draft, cfg, {}, lore, "g")
        self.assertTrue(any("'Rule'" in p and "settingSummary" in p for p in problems))

    def test_single_file_constant_is_checked_too(self):
        book(self.src / "k.json", entry(1, "Rule", "The law.", constant=True), entry(2, "Epsilon"))
        lore, _ = self.load("k.json")
        cfg = {**CFG, "fixes": []}
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, copy.deepcopy(lore), [])
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["settingSummary"] = "Changed."
        self.assertTrue(build_world.verify(draft, cfg, {}, lore, "g"))

    def test_main_reads_the_configuration_and_reports_each_book(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        wdir = root / "my world"      # a world folder under any name, not under a folder named "worlds"
        book(wdir / "source" / "a.json", entry(1, "Alpha"), entry(2, "Beta"))
        book(wdir / "source" / "b.json", entry(1, "Rule", "The law.", constant=True), entry(2, "Gamma"))
        cfg = {**CFG, "source_dir": "source", "lorebook": ["a.json", "b.json"]}
        (wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(wdir)]), contextlib.redirect_stdout(out):
            build_world.main()
        self.assertIn("3 lore entries", out.getvalue())
        self.assertIn("0 problems", out.getvalue())
        report = (wdir / "g" / "build-report.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(report[:2], ["lorebook a.json: 2 entries", "lorebook b.json: 2 entries"])
        world = json.loads((wdir / "g" / "world.json").read_text(encoding="utf-8"))
        self.assertEqual([e["id"] for e in world["loreEntries"]], ["lore_alpha", "lore_beta", "lore_gamma"])
        self.assertEqual(world["settingSummary"], "The law.")

    def constants(self, fixes=(), macros=None, contents=("The law.", "Second law.")):
        """A built draft and its source for two constant entries (one in each book)."""
        book(self.src / "k1.json", entry(1, "Law one", contents[0], constant=True), entry(2, "Epsilon"))
        book(self.src / "k2.json", entry(1, "Law two", contents[1], constant=True))
        lore, _ = self.load(["k1.json", "k2.json"])
        cfg = {**CFG, "fixes": list(fixes), "macros": macros or {}}
        built = build_world.apply_fixes({}, copy.deepcopy(lore), cfg["fixes"], [], "g", cfg["games"])
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, built, [])
        return draft, cfg, lore

    def test_appended_text_after_the_constant_block_fails(self):
        draft, cfg, lore = self.constants()
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["settingSummary"] += " TAMPERED"
        self.assertTrue(build_world.verify(draft, cfg, {}, lore, "g"))
        sole = {**CFG, "fixes": []}
        one = [entry(1, "Rule", "The law.", constant=True)]
        d, _ = build_world.build(Path("nonexistent-world"), "g", sole, {}, copy.deepcopy(one), [])
        d["settingSummary"] = "The law. TAMPERED"
        self.assertTrue(build_world.verify(d, sole, {}, one, "g"))

    def test_deleted_separator_between_constants_fails(self):
        draft, cfg, lore = self.constants()
        self.assertEqual(draft["settingSummary"], "The law.\n\nSecond law.")
        draft["settingSummary"] = "The law.Second law."
        self.assertTrue(build_world.verify(draft, cfg, {}, lore, "g"))

    def test_a_dropped_constant_is_skipped(self):
        draft, cfg, lore = self.constants(fixes=[{"kind": "drop_lore_entry", "entry": "Law one"}])
        self.assertEqual(draft["settingSummary"], "Second law.")
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])

    def test_replace_then_remove_follows_configuration_order(self):
        fixes = [{"kind": "replace_word", "from": "Alpha", "to": "Beta"},
                 {"kind": "remove_text", "text": "Beta", "count": 1, "lore": ["Law one"]}]
        draft, cfg, lore = self.constants(fixes=fixes, contents=("Alpha rules.", "Second law."))
        self.assertEqual(draft["settingSummary"], " rules.\n\nSecond law.")
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])

    def test_macros_apply_after_the_fixes(self):
        fixes = [{"kind": "replace_word", "from": "Alpha", "to": "Beta"}]
        draft, cfg, lore = self.constants(fixes=fixes, macros={"{{x}}": "Alpha"}, contents=("Alpha {{x}} rules.", "Second law."))
        self.assertTrue(draft["settingSummary"].startswith("Beta Alpha rules."))
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["settingSummary"] = draft["settingSummary"].replace("rules", "Zed")
        self.assertTrue(build_world.verify(draft, cfg, {}, lore, "g"))

    def test_text_after_the_last_constant_must_be_the_next_part(self):
        one = [entry(1, "Rule", "The law.", constant=True)]
        cfg = {**CFG, "fixes": []}
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, copy.deepcopy(one), [])
        self.assertEqual(build_world.verify(draft, cfg, {}, one, "g"), [])
        draft["settingSummary"] = "The law.\n\nTAMPERED"
        self.assertTrue(build_world.verify(draft, cfg, {}, one, "g"))

    def test_a_folded_card_follows_the_constants(self):
        one = [entry(1, "Rule", "The law.", constant=True)]
        cfg = {**CFG, "fixes": [], "cards": {"Fold.png": {"as": "fold", "into": "setting"}}}
        cards = {"Fold.png": {"name": "Fold", "description": "Folded text."}}
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, copy.deepcopy(cards), copy.deepcopy(one), [])
        self.assertEqual(draft["settingSummary"], "The law.\n\nFolded text.")
        self.assertEqual(build_world.verify(draft, cfg, cards, one, "g"), [])
        draft["settingSummary"] += "\n\nTAMPERED"
        self.assertTrue(build_world.verify(draft, cfg, cards, one, "g"))
        draft["settingSummary"] = "The law.\n\nFolded text changed."
        self.assertTrue(build_world.verify(draft, cfg, cards, one, "g"))

    def test_the_authored_append_follows_the_constants(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        wdir = root / "my world"
        (wdir / "g").mkdir(parents=True)
        (wdir / "g" / "authored.json").write_text(json.dumps({"settingSummaryAppend": "Extra."}),
                                                                    encoding="utf-8")
        one = [entry(1, "Rule", "The law.", constant=True)]
        cfg = {**CFG, "fixes": []}
        draft, _ = build_world.build(wdir, "g", cfg, {}, copy.deepcopy(one), [])
        self.assertEqual(draft["settingSummary"], "The law.\n\nExtra.")
        self.assertEqual(build_world.verify(draft, cfg, {}, one, "g", wdir), [])
        draft["settingSummary"] = "The law.\n\nExtra. TAMPERED"
        self.assertTrue(build_world.verify(draft, cfg, {}, one, "g", wdir))

    def test_single_string_form_is_unchanged(self):
        lore, report = self.load("a.json")
        self.assertEqual(lore, build_world.load_lorebook(self.src / "a.json"))
        self.assertEqual(report, [])
        self.assertFalse(any("_book" in e for e in lore))

    def test_one_element_list_equals_the_string(self):
        self.assertEqual(self.load(["a.json"])[0], self.load("a.json")[0])


if __name__ == "__main__":
    unittest.main()
