"""Seam: a local card (an original character with no source card) and per-game card membership. A card entry that
names a "file" is read from the world folder; a "games" list builds the card into those games only; the
word-for-word check skips local cards. Fixtures only: no images, no source download."""
import json, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

STANDIN = {"spec": "chara_card_v2", "data": {"name": "Stand-in", "description": "Raelinn's adopted daughter.",
                                             "appearance": "a small girl with a braid"}}
CFG = {
    "author": "a",
    "cards": {
        "Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "ra", "color": "c"},
        "standin": {"file": "cards/standin.json", "as": "character", "id": "si", "name": "Stand-in",
                    "role": "the daughter", "color": "c", "games": ["adv"]},
    },
    "games": {"adv": {"worldName": "Adventurer", "main": ["aa", "si"]}, "other": {"worldName": "Other", "main": ["aa"]}},
}
SRC_CARDS = {"Aa.png": {"name": "Aa", "description": "Aa text."}}


class LocalCard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wdir = self.root / "a world"   # not under a folder named "worlds"
        (self.wdir / "cards").mkdir(parents=True)
        (self.wdir / "cards" / "standin.json").write_text(json.dumps(STANDIN), encoding="utf-8")

    def cards(self, cfg=CFG):
        return {"Aa.png": dict(SRC_CARDS["Aa.png"]),
                "standin": build_world.load_local_card(self.wdir, cfg["cards"]["standin"])}

    def build(self, game, cfg=CFG):
        draft, _ = build_world.build(self.wdir, game, cfg, self.cards(cfg), [], [])
        return draft

    def test_local_card_is_in_its_game_only(self):
        adv = self.build("adv")
        si = next(c for c in adv["characters"] if c["name"] == "Stand-in")
        self.assertEqual(si["role"], "the daughter")
        self.assertEqual(si["baseProfile"], "Raelinn's adopted daughter.")
        self.assertEqual(si["type"], "main")
        self.assertEqual(si["spriteSets"], [])
        self.assertEqual(si["image"], "")
        self.assertNotIn("Stand-in", [c["name"] for c in self.build("other")["characters"]])

    def test_local_card_appearance_comes_from_art(self):
        (self.wdir / "art.json").write_text(json.dumps({"characters": {"si": {"identity": "a girl, braid"}}}),
                                            encoding="utf-8")
        si = next(c for c in self.build("adv")["characters"] if c["name"] == "Stand-in")
        self.assertEqual(si["appearance"], "a girl, braid")

    def test_no_games_key_means_every_game(self):
        for g in ("adv", "other"):
            self.assertIn("Aa", [c["name"] for c in self.build(g)["characters"]])

    def test_unknown_game_names_card_and_game(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["cards"]["standin"]["games"] = ["adv", "nope"]
        with self.assertRaises(SystemExit) as cm:
            self.build("adv", cfg)
        self.assertIn("standin", str(cm.exception))
        self.assertIn("nope", str(cm.exception))

    def test_main_id_must_be_in_the_game(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["games"]["other"]["main"] = ["aa", "si"]
        with self.assertRaises(SystemExit) as cm:
            self.build("other", cfg)
        self.assertIn("si", str(cm.exception))

    def test_fidelity_check_skips_local_card_and_still_checks_source(self):
        adv = self.build("adv")
        raws = self.cards()
        self.assertEqual(build_world.verify(adv, CFG, raws, [], "adv"), [])
        adv["characters"][0]["baseProfile"] = "changed"
        self.assertTrue(build_world.verify(adv, CFG, raws, [], "adv"))
        # a local card's profile differs freely from anything: no source to compare
        adv = self.build("adv")
        next(c for c in adv["characters"] if c["name"] == "Stand-in")["baseProfile"] = "anything"
        self.assertEqual(build_world.verify(adv, CFG, raws, [], "adv"), [])

    def test_verify_reports_a_missing_local_character_in_its_game(self):
        adv = self.build("adv")
        adv["characters"] = [c for c in adv["characters"] if c["name"] != "Stand-in"]
        self.assertTrue(any("Stand-in" in p for p in build_world.verify(adv, CFG, self.cards(), [], "adv")))
        self.assertEqual(build_world.verify(self.build("other"), CFG, self.cards(), [], "other"), [])

    def test_bad_local_card_files_fail(self):
        (self.wdir / "cards" / "bad.json").write_text(json.dumps({"spec": "x"}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            build_world.load_local_card(self.wdir, {"file": "cards/bad.json"})
        with self.assertRaises(SystemExit):
            build_world.load_local_card(self.wdir, {"file": "cards/missing.json"})
        with self.assertRaises(SystemExit):
            build_world.load_local_card(self.wdir, {"file": "../outside.json"})

    def test_load_cards_reads_local_without_a_source_card(self):
        cfg = {"cards": {"standin": CFG["cards"]["standin"]}}
        got = build_world.load_cards(self.wdir, cfg, self.root / "nosource")
        self.assertEqual(got["standin"]["name"], "Stand-in")

    def test_main_id_on_a_fold_or_drop_entry_fails(self):
        for kind in ("fold", "drop"):
            cfg = json.loads(json.dumps(CFG))
            cfg["cards"]["Aa.png"] = {"as": kind, "id": "aa", "keywords": ["Aa"], "into": "setting"}
            with self.assertRaises(SystemExit, msg=kind) as cm:
                self.build("other", cfg)
            self.assertIn("aa", str(cm.exception))

    def test_empty_games_list_means_no_game(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["cards"]["standin"]["games"] = []
        cfg["games"]["adv"]["main"] = ["aa"]
        for g in ("adv", "other"):
            self.assertNotIn("Stand-in", [c["name"] for c in self.build(g, cfg)["characters"]])
        cfg["cards"]["standin"]["games"] = "adv"
        with self.assertRaises(SystemExit):
            self.build("adv", cfg)

    def test_same_display_name_local_and_source_are_tracked_apart(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["cards"]["standin"].update(name="Aa", id="aa2", games=["adv", "other"])
        cfg["games"]["adv"]["main"] = ["aa"]
        raws = self.cards(cfg)
        draft = self.build("adv", cfg)
        self.assertEqual(build_world.verify(draft, cfg, raws, [], "adv"), [])
        draft["characters"][0]["baseProfile"] = "changed"  # the source card's entry is still fidelity-checked
        self.assertTrue(any("profile differs" in p for p in build_world.verify(draft, cfg, raws, [], "adv")))
        draft["characters"] = []  # both missing: both reported
        missing = [p for p in build_world.verify(draft, cfg, raws, [], "adv") if "missing" in p]
        self.assertEqual(len(missing), 2)


if __name__ == "__main__":
    unittest.main()
