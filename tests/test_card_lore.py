"""Seam: the `card_lore_in_profile` switch appends a character card's enabled `character_book` entries to its
baseProfile, word for word, and the fidelity check covers them. Fixtures only."""
import copy, json, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

NOWORLD = Path("nonexistent-world")  # a world folder that does not exist: nothing is read from it

BOOK = {"entries": [{"content": "Entry one {{char}}.", "enabled": True},
                    {"content": "Hidden entry.", "enabled": False},
                    {"content": "Entry two.", "enabled": True}]}
CARDS = {"Aa.png": {"name": "Aa", "description": "Aa text.", "character_book": BOOK},
         "Dd.png": {"name": "Dd", "description": "Dd text.", "character_book": {"entries": [{"content": "Dropped lore."}]}}}
CFG = {"author": "a", "macros": {"{{char}}": "<name>"},
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
                 "Dd.png": {"as": "drop"}},
       "games": {"g": {"worldName": "W", "main": ["aa"]}}}


def cfg(on):
    c = copy.deepcopy(CFG)
    if on:
        c["card_lore_in_profile"] = True
    return c


def build(on):
    c = cfg(on)
    draft, _ = build_world.build(NOWORLD, "g", c, copy.deepcopy(CARDS), [], [])
    return c, draft


class CardLore(unittest.TestCase):
    def test_on_appends_enabled_entries_in_order(self):
        _, d = build(True)
        self.assertEqual(d["characters"][0]["baseProfile"], "Aa text.\n\nEntry one Aa.\n\nEntry two.")

    def test_off_leaves_profile_alone(self):
        _, d = build(False)
        self.assertEqual(d["characters"][0]["baseProfile"], "Aa text.")

    def test_dropped_card_book_contributes_nothing(self):
        _, d = build(True)
        self.assertNotIn("Dropped lore.", str(d))

    def test_disabled_entry_is_skipped(self):
        _, d = build(True)
        self.assertNotIn("Hidden entry.", d["characters"][0]["baseProfile"])

    def test_verify_passes_then_catches_a_changed_entry(self):
        c, d = build(True)
        self.assertEqual(build_world.verify(d, c, CARDS, [], "g"), [])
        d["characters"][0]["baseProfile"] = d["characters"][0]["baseProfile"].replace("Entry two.", "Entry 2.")
        self.assertTrue(build_world.verify(d, c, CARDS, [], "g"))


class RewriteBook(unittest.TestCase):
    """A rewrite file's "book" key replaces the content of the card's own embedded entries."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wdir = Path(self._tmp.name) / "a world"   # not under a folder named "worlds"
        (self.wdir / "rewrites").mkdir(parents=True)

    def run_rewrite(self, rw):
        (self.wdir / "rewrites" / "aa.json").write_text(json.dumps(rw), encoding="utf-8")
        cards = copy.deepcopy(CARDS)
        cards["Aa.png"]["character_book"] = {"entries": [
            {"name": "Old name", "content": "Old text.", "enabled": True},
            {"name": "", "comment": "Commented", "content": "Comment text.", "enabled": True},
            {"name": "Twin", "content": "One.", "enabled": True}, {"name": "Twin", "content": "Two.", "enabled": True}]}
        c = cfg(True)
        c["cards"]["Aa.png"]["rewrite"] = "rewrites/aa.json"
        report = build_world.apply_rewrites(self.wdir, c, cards, [])
        return c, cards, report

    def test_entry_rewritten_by_name_reaches_profile(self):
        c, cards, report = self.run_rewrite({"card": "Aa.png", "book": {"Old name": {"content": "New text."}}})
        d, _ = build_world.build(self.wdir, "g", c, cards, [], [])
        profile = d["characters"][0]["baseProfile"]
        self.assertIn("New text.", profile)
        self.assertNotIn("Old text.", profile)
        self.assertIn("Comment text.", profile)
        self.assertIn("embedded book entries ['Old name']", report[0])
        self.assertEqual(build_world.verify(d, c, cards, [], "g"), [])

    def test_entry_found_by_comment_when_name_empty(self):
        _, cards, _ = self.run_rewrite({"card": "Aa.png", "book": {"Commented": {"content": "Replaced."}}})
        self.assertEqual(cards["Aa.png"]["character_book"]["entries"][1]["content"], "Replaced.")

    def test_unknown_entry_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"card": "Aa.png", "book": {"Missing": {"content": "x"}}})
        self.assertIn("Missing", str(cm.exception))

    def test_ambiguous_entry_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"card": "Aa.png", "book": {"Twin": {"content": "x"}}})
        self.assertIn("2 embedded entries", str(cm.exception))
        self.assertIn("'Twin'", str(cm.exception))

    def test_key_other_than_content_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"card": "Aa.png", "book": {"Old name": {"content": "x", "enabled": False}}})
        self.assertIn("rewrites/aa.json", str(cm.exception))
        self.assertIn("may set only content", str(cm.exception))

    def test_change_not_an_object_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"card": "Aa.png", "book": {"Old name": "new text"}})
        self.assertIn("must be an object", str(cm.exception))
        self.assertIn("rewrites/aa.json", str(cm.exception))
        self.assertIn("'Old name'", str(cm.exception))

    def test_change_without_content_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"card": "Aa.png", "book": {"Old name": {}}})
        self.assertIn("has no content to set", str(cm.exception))
        self.assertIn("rewrites/aa.json", str(cm.exception))
        self.assertIn("'Old name'", str(cm.exception))

    def test_non_string_content_refused(self):
        for bad in (None, ["a"]):
            with self.subTest(content=bad):
                with self.assertRaises(SystemExit) as cm:
                    self.run_rewrite({"card": "Aa.png", "book": {"Old name": {"content": bad}}})
                self.assertIn("content must be a string", str(cm.exception))
                self.assertIn("rewrites/aa.json", str(cm.exception))
                self.assertIn("'Old name'", str(cm.exception))

    def test_no_book_key_behaves_as_before(self):
        c, cards, report = self.run_rewrite({"card": "Aa.png", "fields": {"description": "Rewritten."}})
        self.assertEqual(cards["Aa.png"]["description"], "Rewritten.")
        self.assertEqual(cards["Aa.png"]["character_book"]["entries"][0]["content"], "Old text.")
        self.assertNotIn("embedded book", report[0])


    def test_a_per_game_rewrite_reaches_that_game_only(self):
        rw = self.wdir / "rewrites"
        (rw / "one.json").write_text(json.dumps({"card": "Aa.png", "fields": {"description": "Game one text."}}), encoding="utf-8")
        c = cfg(True)
        c["games"] = {"one": {}, "two": {}}
        c["cards"]["Aa.png"]["rewrite"] = {"one": "rewrites/one.json"}
        for game, expected in (("one", "Game one text."), (None, CARDS["Aa.png"]["description"]),
                               ("two", CARDS["Aa.png"]["description"])):
            cards = copy.deepcopy(CARDS)
            build_world.apply_rewrites(self.wdir, c, cards, [], game)
            self.assertEqual(cards["Aa.png"]["description"], expected, game)

    def test_a_per_game_rewrite_naming_an_unknown_game_fails(self):
        c = cfg(True)
        c["games"] = {"one": {}}
        c["cards"]["Aa.png"]["rewrite"] = {"three": "rewrites/one.json"}
        with self.assertRaises(SystemExit) as cm:
            build_world.apply_rewrites(self.wdir, c, copy.deepcopy(CARDS), [], "one")
        self.assertIn("three", str(cm.exception))


FIX_CARDS = {"Aa.png": {"name": "Aa", "description": "Aa text.", "character_book": {"entries": [
    {"content": "A releatively shipped entry.", "enabled": True},
    {"content": "A releatively hidden entry.", "enabled": False}]}}}


def fixed_build(on, fixes, cards=None, game="g"):
    """The builder path: apply_fixes with the world's switch, then build and verify."""
    c = cfg(on)
    c["games"] = {"g": {"worldName": "W", "main": ["aa"]}, "h": {"worldName": "H", "main": ["aa"]}}
    c["fixes"] = fixes
    raw = copy.deepcopy(cards or FIX_CARDS)
    raw["Dd.png"] = copy.deepcopy(CARDS["Dd.png"])
    built_cards = copy.deepcopy(raw)
    report = []
    lore = build_world.apply_fixes(built_cards, [], fixes, report, game, c["games"],
                                   book_files=build_world.book_cards(c, game))
    draft, _ = build_world.build(NOWORLD, game, c, built_cards, lore, report)
    return c, raw, built_cards, draft, report


WORD = {"kind": "replace_word", "from": "releatively", "to": "relatively"}


class WordFixInBook(unittest.TestCase):
    """A replace_word fix reaches the card's embedded entries; only entries that ship count as hits."""

    def test_switch_on_fix_reaches_entry_and_profile_and_verifies(self):  # seam 1
        c, raw, cards, d, _ = fixed_build(True, [WORD])
        self.assertIn("A relatively shipped entry.", d["characters"][0]["baseProfile"])
        self.assertNotIn("releatively", d["characters"][0]["baseProfile"])
        self.assertEqual(build_world.verify(d, c, raw, [], "g"), [])

    def test_switch_on_shipped_hit_alone_counts_one_and_does_not_stop(self):  # seam 2
        _, _, _, _, report = fixed_build(True, [WORD])
        self.assertIn("-> 1 change(s)", report[0])

    def test_switch_on_hit_in_disabled_entry_alone_stops_the_build(self):  # seam 3
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text.", "character_book": {"entries": [
            {"content": "Only releatively here.", "enabled": False}]}}}
        with self.assertRaises(SystemExit) as cm:
            fixed_build(True, [WORD], cards)
        self.assertIn("fix had no effect", str(cm.exception))

    def test_switch_off_card_field_hit_counts_one_despite_book_hits(self):  # seam 4, the Adolion case
        cards = copy.deepcopy(FIX_CARDS)
        cards["Aa.png"]["description"] = "Aa releatively text."
        _, _, built, _, report = fixed_build(False, [WORD], cards)
        self.assertIn("-> 1 change(s)", report[0])
        self.assertIn("relatively", built["Aa.png"]["character_book"]["entries"][0]["content"])  # seam 4a, after apply_fixes

    def test_switch_off_book_hits_alone_stop_the_build(self):  # seam 4
        with self.assertRaises(SystemExit) as cm:
            fixed_build(False, [WORD])
        self.assertIn("fix had no effect", str(cm.exception))

    def test_entries_that_do_not_ship_are_still_changed(self):  # seam 4a
        on = copy.deepcopy(FIX_CARDS["Aa.png"])
        build_world.fix_card_text(on, WORD, "g", "Aa.png", True)
        hidden = on["character_book"]["entries"][1]["content"]
        self.assertIn("relatively", hidden)
        self.assertNotIn("releatively", hidden)
        off = copy.deepcopy(FIX_CARDS["Aa.png"])
        build_world.fix_card_text(off, WORD, "g", "Aa.png")
        shipped = off["character_book"]["entries"][0]["content"]
        self.assertIn("relatively", shipped)
        self.assertNotIn("releatively", shipped)

    def test_hit_only_in_a_dropped_or_folded_cards_book_stops_the_build(self):  # review: a book that never ships is no hit
        for how in ("drop", "fold"):
            cards = {"Aa.png": {"name": "Aa", "description": "Aa text."},
                     "Dd.png": {"name": "Dd", "description": "Dd text.", "character_book": {"entries": [
                         {"content": "Only releatively here.", "enabled": True}]}}}
            c = cfg(True)
            c["fixes"] = [WORD]
            c["cards"]["Dd.png"] = {"as": "fold", "keywords": ["dd"]} if how == "fold" else {"as": "drop"}
            with self.assertRaises(SystemExit) as cm:
                build_world.apply_fixes(copy.deepcopy(cards), [], c["fixes"], [], "g", c["games"],
                                        book_files=build_world.book_cards(c, "g"))
            self.assertIn("fix had no effect", str(cm.exception))

    def test_hit_only_in_a_card_excluded_from_the_game_stops_the_build(self):  # review round 4
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."},
                 "Dd.png": {"name": "Dd", "description": "Dd text.", "character_book": {"entries": [
                     {"content": "Only releatively here.", "enabled": True}]}}}
        c = cfg(True)
        c["games"] = {"g": {"worldName": "W", "main": ["aa"]}, "h": {"worldName": "H", "main": ["aa"]}}
        c["fixes"] = [WORD]
        c["cards"]["Dd.png"] = {"as": "character", "id": "dd", "name": "Dd", "role": "r", "color": "c", "games": ["h"]}
        self.assertEqual(build_world.book_cards(c, "g"), {"Aa.png"})
        with self.assertRaises(SystemExit) as cm:
            build_world.apply_fixes(copy.deepcopy(cards), [], c["fixes"], [], "g", c["games"],
                                    book_files=build_world.book_cards(c, "g"))
        self.assertIn("fix had no effect", str(cm.exception))

    def test_fix_scoped_to_another_game_leaves_the_entry_alone(self):  # seam 5
        scoped = dict(WORD, games=["h"])
        cards = copy.deepcopy(FIX_CARDS)
        cards["Aa.png"]["description"] = "Aa releatively text."
        _, _, built, _, _ = fixed_build(True, [scoped], cards, game="g")
        self.assertIn("releatively", built["Aa.png"]["character_book"]["entries"][0]["content"])

    def test_rewritten_book_entry_holding_the_word_is_fixed(self):  # seam 6
        rb = RewriteBook("run_rewrite")
        rb.setUp()
        try:
            c, cards, _ = rb.run_rewrite({"card": "Aa.png", "book": {"Old name": {"content": "New releatively text."}}})
        finally:
            rb._tmp.cleanup()
        c["fixes"] = [WORD]
        raw = copy.deepcopy(cards)
        report = []
        lore = build_world.apply_fixes(cards, [], c["fixes"], report, "g", c["games"],
                                       book_files=build_world.book_cards(c, "g"))
        d, _ = build_world.build(NOWORLD, "g", c, cards, lore, report)
        self.assertIn("New relatively text.", d["characters"][0]["baseProfile"])
        self.assertEqual(build_world.verify(d, c, raw, [], "g"), [])


if __name__ == "__main__":
    unittest.main()
