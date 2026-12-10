"""Seam: the remove_text fix. An exact string is removed from the named cards' text fields and the named lore
entries' content; the number of removals is asserted, and a mismatch fails the build naming the targets. The
word-for-word check replays the removal. Fixtures only."""
import copy, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

TAG = " [Genre: Dark Fantasy]"
RAW = {"Aa.png": {"name": "Aa", "description": "Aa text." + TAG, "personality": "Calm." + TAG},
       "Bb.png": {"name": "Bb", "description": "Bb text." + TAG}}
LORE = [{"comment": "Castle", "key": ["castle"], "content": "A castle." + TAG, "keysecondary": []},
        {"comment": "Other", "key": ["other"], "content": "Other." + TAG, "keysecondary": []}]
CFG = {"author": "a",
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
                 "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}},
       "games": {"g": {"worldName": "W", "main": ["aa", "bb"]}},
       "fixes": [{"kind": "remove_text", "text": TAG, "cards": ["Aa.png"], "lore": ["Castle"], "count": 3}]}


def build(cfg, game="g"):
    cards, report = copy.deepcopy(RAW), []
    lore = build_world.apply_fixes(cards, copy.deepcopy(LORE), cfg["fixes"], report, game, cfg["games"])
    draft, _ = build_world.build(Path("nonexistent-world"), game, cfg, cards, lore, report)
    return draft, report


def two_games():
    cfg = copy.deepcopy(CFG)
    cfg["games"]["h"] = {"worldName": "W2", "main": ["aa", "bb"]}
    cfg["fixes"] = [{"kind": "remove_text", "text": " Bb text.", "cards": ["Bb.png"], "count": 1, "games": ["h"]}]
    return cfg


class RemoveText(unittest.TestCase):
    def test_removes_from_the_named_targets_only(self):
        d, report = build(CFG)
        profiles = {c["name"]: c["baseProfile"] for c in d["characters"]}
        self.assertEqual(profiles["Aa"], "Aa text.\n\nCalm.")
        self.assertIn(TAG, profiles["Bb"])  # not named
        lore = {e["id"]: e["content"] for e in d["loreEntries"]}
        self.assertEqual(lore["lore_castle"], "A castle.")
        self.assertIn(TAG, lore["lore_other"])
        self.assertTrue(any("remove_text" in l and "3 change" in l for l in report))

    def test_count_mismatch_fails_naming_the_targets(self):
        cfg = copy.deepcopy(CFG)
        cfg["fixes"][0]["count"] = 2
        with self.assertRaises(SystemExit) as e:
            build(cfg)
        msg = str(e.exception)
        self.assertIn("expected 2", msg)
        self.assertIn("got 3", msg)
        self.assertIn("Aa.png", msg)
        self.assertIn("Castle", msg)

    def test_unknown_target_fails(self):
        cfg = copy.deepcopy(CFG)
        cfg["fixes"][0]["cards"] = ["Zz.png"]
        with self.assertRaises(SystemExit) as e:
            build(cfg)
        self.assertIn("Zz.png", str(e.exception))

    def test_a_missing_count_fails(self):
        cfg = copy.deepcopy(CFG)
        del cfg["fixes"][0]["count"]
        with self.assertRaises(SystemExit):
            build(cfg)

    def test_a_fix_limited_to_games_removes_the_text_in_those_games_only(self):
        cfg = two_games()
        raw = copy.deepcopy(RAW)
        raw["Bb.png"]["description"] = "Intro. Bb text." + TAG
        global_raw = RAW
        try:
            globals()["RAW"] = raw
            kept, report_g = build(cfg, "g")
            removed, report_h = build(cfg, "h")
            self.assertIn("Bb text.", {c["name"]: c["baseProfile"] for c in kept["characters"]}["Bb"])
            self.assertEqual({c["name"]: c["baseProfile"] for c in removed["characters"]}["Bb"], "Intro." + TAG)
            self.assertTrue(any("remove_text" in l and "1 change" in l for l in report_h))
            self.assertEqual(build_world.verify(kept, cfg, raw, LORE, "g"), [])
            self.assertEqual(build_world.verify(removed, cfg, raw, LORE, "h"), [])
            kept["characters"][1]["baseProfile"] = "Intro." + TAG
            self.assertTrue(any("profile differs" in p for p in build_world.verify(kept, cfg, raw, LORE, "g")))
        finally:
            globals()["RAW"] = global_raw

    def test_the_author_credit_can_be_set_per_game(self):
        cfg = two_games()
        cfg["fixes"] = []
        cfg["authorCredit"] = "Shared credit."
        cfg["games"]["h"]["authorCredit"] = "Credit for the second game."
        self.assertEqual(build(cfg, "g")[0]["authorCredit"], "Shared credit.")
        self.assertEqual(build(cfg, "h")[0]["authorCredit"], "Credit for the second game.")

    def test_a_game_that_is_not_a_game_of_the_world_fails(self):
        cfg = two_games()
        cfg["fixes"][0]["games"] = ["nowhere"]
        with self.assertRaises(SystemExit) as e:
            build(cfg, "g")
        self.assertIn("nowhere", str(e.exception))

    def test_the_audit_checks_a_game_limited_text_only_in_the_games_it_names(self):
        import audit_world
        cfg = two_games()
        self.assertEqual(audit_world.strip_texts(cfg, "g"), [])
        self.assertEqual(audit_world.strip_texts(cfg, None), [])
        self.assertEqual(audit_world.strip_texts(cfg, "h"), [" Bb text."])  # checked in the game it names
        self.assertEqual(audit_world.strip_texts(CFG, "g"), [TAG])

    def test_verify_replays_the_removal_and_catches_other_changes(self):
        d, _ = build(CFG)
        self.assertEqual(build_world.verify(d, CFG, RAW, LORE, "g"), [])
        d["characters"][0]["baseProfile"] = d["characters"][0]["baseProfile"].replace("Calm.", "Calm!")
        self.assertTrue(any("profile differs" in p for p in build_world.verify(d, CFG, RAW, LORE, "g")))
        d, _ = build(CFG)
        d["loreEntries"][0]["content"] += TAG
        self.assertTrue(any("content differs" in p for p in build_world.verify(d, CFG, RAW, LORE, "g")))


if __name__ == "__main__":
    unittest.main()
