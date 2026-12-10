"""Seams: a replace_word fix with a `games` list acts in those games only (an unknown game fails the build, the
fidelity check follows the same rule); a game's authored file may name a `base` game whose keys it lays over; a
card's per-game rewrite may be a list of files applied in order. Fixtures and temporary folders only."""
import copy, json, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

RAW = {"Aa.png": {"name": "Aa", "description": "The red door. Aa text.", "personality": "Calm."},
       "Bb.png": {"name": "Bb", "description": "Bb text."}}
LORE = [{"comment": "Castle", "key": ["castle"], "content": "A red castle.", "keysecondary": []}]
CFG = {"author": "a",
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
                 "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}},
       "games": {"club": {"worldName": "W", "main": ["aa", "bb"]}, "ed": {"worldName": "W2", "main": ["aa", "bb"]}},
       "fixes": []}


def scoped_cfg(games):
    cfg = copy.deepcopy(CFG)
    fx = {"kind": "replace_word", "from": "red", "to": "blue"}
    if games is not None:
        fx["games"] = games
    cfg["fixes"] = [fx]
    return cfg


def fix(cfg, game):
    cards, report = copy.deepcopy(RAW), []
    lore = build_world.apply_fixes(cards, copy.deepcopy(LORE), cfg["fixes"], report, game, cfg["games"])
    return cards, lore


class ScopedReplaceWord(unittest.TestCase):
    def test_applied_in_the_named_game_and_absent_in_the_other(self):
        cfg = scoped_cfg(["club"])
        cards, lore = fix(cfg, "club")
        self.assertIn("blue door", cards["Aa.png"]["description"])
        self.assertEqual(lore[0]["content"], "A blue castle.")
        cards, lore = fix(cfg, "ed")  # no zero-hit failure in the game the fix does not reach
        self.assertIn("red door", cards["Aa.png"]["description"])
        self.assertEqual(lore[0]["content"], "A red castle.")

    def test_without_games_applied_in_both(self):
        for game in ("club", "ed"):
            cards, _ = fix(scoped_cfg(None), game)
            self.assertIn("blue door", cards["Aa.png"]["description"])

    def test_unknown_game_fails_naming_it_in_every_game(self):
        for game in ("club", "ed"):
            with self.assertRaises(SystemExit) as cm:
                fix(scoped_cfg(["nope"]), game)
            self.assertIn("nope", str(cm.exception))

    def test_zero_hits_in_a_named_game_still_fails(self):
        cfg = scoped_cfg(["club"])
        cfg["fixes"][0]["from"] = "absent"
        with self.assertRaises(SystemExit):
            fix(cfg, "club")

    def test_fidelity_check_accepts_the_scoped_build_of_both_games(self):
        cfg = scoped_cfg(["club"])
        for game in ("club", "ed"):
            cards, lore = fix(cfg, game)
            draft, _ = build_world.build(Path("nonexistent-world"), game, cfg, cards, lore, [])
            self.assertEqual(build_world.verify(draft, cfg, RAW, LORE, game), [])
        # the check applies the scope: a draft with the fix applied in the wrong game is a problem
        cards, lore = fix(scoped_cfg(None), "ed")
        draft, _ = build_world.build(Path("nonexistent-world"), "ed", cfg, cards, lore, [])
        self.assertTrue(build_world.verify(draft, cfg, RAW, LORE, "ed"))


class RootCase(unittest.TestCase):
    """A temporary world folder (self.wdir) that sits under a folder named worlds, like fixture.make_world's."""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.wdir = self.root / "worlds" / "w"

    def write(self, rel, data):
        p = self.wdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding="utf-8")


class AuthoredBase(RootCase):
    def cfg(self, base="club"):
        cfg = copy.deepcopy(CFG)
        if base:
            cfg["games"]["ed"]["base"] = base
        return cfg

    def test_base_key_inherited_and_own_key_overrides(self):
        self.write("club/authored.json", {"genre": "Club genre", "initialArc": "Club arc"})
        self.write("ed/authored.json", {"initialArc": "Edition arc"})
        keys, inherited = build_world.load_authored(self.wdir, "ed", self.cfg())
        self.assertEqual(keys, {"genre": "Club genre", "initialArc": "Edition arc"})
        self.assertEqual(inherited, ["genre"])

    def test_game_without_a_file_takes_everything_from_its_base(self):
        self.write("club/authored.json", {"genre": "Club genre"})
        keys, inherited = build_world.load_authored(self.wdir, "ed", self.cfg())
        self.assertEqual((keys, inherited), ({"genre": "Club genre"}, ["genre"]))

    def test_no_base_reads_only_its_own_file(self):
        self.write("club/authored.json", {"genre": "Club genre"})
        self.write("ed/authored.json", {"initialArc": "x"})
        self.assertEqual(build_world.load_authored(self.wdir, "ed", self.cfg(None)), ({"initialArc": "x"}, []))

    def test_unknown_base_fails(self):
        with self.assertRaises(SystemExit) as cm:
            build_world.load_authored(self.wdir, "ed", self.cfg("nope"))
        self.assertIn("nope", str(cm.exception))

    def test_a_base_loop_fails(self):
        cfg = self.cfg()
        cfg["games"]["club"]["base"] = "ed"
        with self.assertRaises(SystemExit):
            build_world.load_authored(self.wdir, "ed", cfg)

    def test_build_lays_the_merged_keys_and_reports_inheritance(self):
        fixture.make_world(self.root)  # art.json and backgrounds
        self.write("club/authored.json", {"genre": "Club genre", "initialArc": "Club arc"})
        self.write("ed/authored.json", {"initialArc": "Edition arc"})
        report = []
        draft, _ = build_world.build(self.wdir, "ed", self.cfg(), copy.deepcopy(RAW), copy.deepcopy(LORE), report)
        self.assertEqual((draft["genre"], draft["initialArc"]), ("Club genre", "Edition arc"))
        line = [l for l in report if "inherited from base game" in l]
        self.assertEqual(len(line), 1)
        self.assertIn("['genre']", line[0])
        self.assertIn("'club'", line[0])


class RewriteList(RootCase):
    def test_files_applied_in_order_and_the_later_wins(self):
        self.write("rewrites/one.json", {"card": "Aa.png", "fields": {"description": "One.", "personality": "Kept."},
                                          "lore": {"Castle": {"content": "Lore one."}}})
        self.write("rewrites/two.json", {"card": "Aa.png", "fields": {"description": "Two."}})
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = {"ed": ["rewrites/one.json", "rewrites/two.json"]}
        cards, lore = copy.deepcopy(RAW), copy.deepcopy(LORE)
        report = build_world.apply_rewrites(self.wdir, cfg, cards, lore, "ed")
        self.assertEqual(cards["Aa.png"]["description"], "Two.")
        self.assertEqual(cards["Aa.png"]["personality"], "Kept.")
        self.assertEqual(lore[0]["content"], "Lore one.")
        self.assertEqual([l.split(":")[0] for l in report], ["rewrite rewrites/one.json", "rewrite rewrites/two.json"])
        cards2 = copy.deepcopy(RAW)  # the other game keeps the source text
        build_world.apply_rewrites(self.wdir, cfg, cards2, copy.deepcopy(LORE), "club")
        self.assertEqual(cards2, RAW)

    def test_a_shared_list_applies_once_with_no_game(self):
        self.write("rewrites/one.json", {"card": "Aa.png", "fields": {"description": "One."}})
        self.write("rewrites/two.json", {"card": "Aa.png", "fields": {"description": "Two."}})
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = ["rewrites/one.json", "rewrites/two.json"]
        cards = copy.deepcopy(RAW)
        build_world.apply_rewrites(self.wdir, cfg, cards, [])
        self.assertEqual(cards["Aa.png"]["description"], "Two.")


class RewriteAppearance(RootCase):
    def test_per_game_appearance_override_and_fidelity_check(self):
        self.write("art.json", {"characters": {"aa": {"identity": "Shared look"}, "bb": {"identity": "Bb look"}}})
        self.write("rewrites/aa.json", {"card": "Aa.png", "appearance": " Edition look ", "fields": {}})
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = {"ed": "rewrites/aa.json"}
        built = {}
        for game in ("club", "ed"):
            cards, lore = copy.deepcopy(RAW), copy.deepcopy(LORE)
            build_world.apply_rewrites(self.wdir, cfg, cards, lore, game)
            draft, _ = build_world.build(self.wdir, game, cfg, cards, lore, [])
            self.assertEqual(build_world.verify(draft, cfg, cards, lore, game, self.wdir), [])
            built[game] = draft
        look = lambda d, i: d["characters"][i]["appearance"]
        self.assertEqual((look(built["club"], 0), look(built["ed"], 0)), ("Shared look", "Edition look"))
        self.assertEqual((look(built["club"], 1), look(built["ed"], 1)), ("Bb look", "Bb look"))
        built["ed"]["characters"][0]["appearance"] = "Shared look"  # a build that ignored the override is caught
        self.assertTrue(build_world.verify(built["ed"], cfg, cards, lore, "ed", self.wdir))

    def test_empty_appearance_fails(self):
        self.write("rewrites/aa.json", {"card": "Aa.png", "appearance": " "})
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = "rewrites/aa.json"
        with self.assertRaises(SystemExit):
            build_world.apply_rewrites(self.wdir, cfg, copy.deepcopy(RAW), [])


class RewriteBookByPosition(RootCase):
    BOOK = {"entries": [{"content": "First."}, {"name": "Named", "content": "Second."}, {"content": "Third."}]}

    def run_rewrite(self, book):
        self.write("rewrites/aa.json", {"card": "Aa.png", "book": book})
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = "rewrites/aa.json"
        raw = copy.deepcopy(RAW)
        raw["Aa.png"]["character_book"] = copy.deepcopy(self.BOOK)
        report = []
        report += build_world.apply_rewrites(self.wdir, cfg, raw, [])
        return raw["Aa.png"]["character_book"]["entries"], report

    def test_an_unnamed_entry_is_set_by_position(self):
        entries, report = self.run_rewrite({"#3": {"content": "New."}, "#1": {"content": ""}})
        self.assertEqual([e["content"] for e in entries], ["", "Second.", "New."])
        self.assertIn("#3", report[0])

    def test_position_out_of_range_fails_naming_the_rewrite(self):
        for pos in ("#0", "#4"):
            with self.assertRaises(SystemExit) as cm:
                self.run_rewrite({pos: {"content": "x"}})
            self.assertIn("rewrites/aa.json", str(cm.exception))

    def test_a_named_entry_must_be_named(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_rewrite({"#2": {"content": "x"}})
        self.assertIn("name", str(cm.exception))

    def test_only_content_may_change(self):
        with self.assertRaises(SystemExit):
            self.run_rewrite({"#1": {"content": "x", "name": "y"}})


class EmptyGamesScope(unittest.TestCase):
    def test_an_empty_games_list_fails_naming_the_fix_in_every_game(self):
        for game in ("club", "ed"):
            with self.assertRaises(SystemExit) as cm:
                fix(scoped_cfg([]), game)
            self.assertIn("red", str(cm.exception))
            self.assertIn("games", str(cm.exception))

    def test_a_non_list_games_value_fails_and_an_absent_key_still_means_every_game(self):
        with self.assertRaises(SystemExit):
            fix(scoped_cfg("club"), "club")
        self.assertIn("blue door", fix(scoped_cfg(None), "ed")[0]["Aa.png"]["description"])

    def test_an_empty_games_list_on_remove_text_fails(self):
        cfg = copy.deepcopy(CFG)
        cfg["fixes"] = [{"kind": "remove_text", "text": "Calm.", "count": 1, "cards": ["Aa.png"], "games": []}]
        with self.assertRaises(SystemExit):
            fix(cfg, "club")


class RewriteShape(RootCase):
    def apply(self, rw, rewrite_value="rewrites/aa.json"):
        if rw is not None:
            self.write("rewrites/aa.json", rw)
        cfg = copy.deepcopy(CFG)
        cfg["cards"]["Aa.png"]["rewrite"] = rewrite_value
        return build_world.apply_rewrites(self.wdir, cfg, copy.deepcopy(RAW), [])

    def test_unknown_top_level_key_fails(self):
        for key in ("appearence", "feilds", "fieldz"):
            with self.assertRaises(SystemExit) as cm:
                self.apply({"card": "Aa.png", "fields": {"description": "x"}, key: {}})
            self.assertIn(key, str(cm.exception))

    def test_a_rewrite_with_no_operation_fails(self):
        for rw in ({"card": "Aa.png"}, {"card": "Aa.png", "fields": {}, "book": {}}):
            with self.assertRaises(SystemExit) as cm:
                self.apply(rw)
            self.assertIn("no operation", str(cm.exception))

    def test_empty_lore_and_book_entries_fail(self):
        for rw in ({"card": "Aa.png", "lore": {"Castle": {}}}, {"card": "Aa.png", "lore": {"Castle": "x"}},
                   {"card": "Aa.png", "book": {"Name": {}}}):
            RAW["Aa.png"].setdefault("character_book", {"entries": [{"name": "Name", "content": "c"}]})
            self.write("rewrites/aa.json", rw)
            cfg = copy.deepcopy(CFG)
            cfg["cards"]["Aa.png"]["rewrite"] = "rewrites/aa.json"
            raw = copy.deepcopy(RAW)
            with self.assertRaises(SystemExit) as cm:
                build_world.apply_rewrites(self.wdir, cfg, raw, copy.deepcopy(LORE))
            self.assertIn("rewrites/aa.json", str(cm.exception))
        RAW["Aa.png"].pop("character_book", None)

    def test_the_five_keys_are_accepted(self):
        self.apply({"card": "Aa.png", "fields": {"description": "x"}, "appearance": "a", "lore": {}, "book": {}})

    def test_rewrite_value_must_be_a_path_or_a_list_of_paths(self):
        self.write("rewrites/aa.json", {"card": "Aa.png", "fields": {"description": "x"}})
        bad = [[], {}, {"ed": []}, {"ed": {"a": "b"}}, 5, ["rewrites/aa.json", 3],
               ["rewrites/aa.json", ""], "", {"ed": ["rewrites/aa.json", None]}, {"ed": 7}]
        for value in bad:
            with self.assertRaises(SystemExit, msg=repr(value)):
                self.apply(None, value)

    def test_valid_rewrite_values_pass(self):
        self.write("rewrites/aa.json", {"card": "Aa.png", "fields": {"description": "x"}})
        for value in ("rewrites/aa.json", ["rewrites/aa.json"], {"ed": "rewrites/aa.json"},
                      {"club": "rewrites/aa.json", "ed": ["rewrites/aa.json", "rewrites/aa.json"]}):
            self.apply(None, value)


if __name__ == "__main__":
    unittest.main()
