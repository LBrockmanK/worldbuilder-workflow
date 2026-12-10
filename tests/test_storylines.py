"""Seam: the future-storylines layer. <world folder>/storylines/<game>/<character id>.txt is appended to that
character's profile, in that game only, as a "Future Storylines" section after the card text; the fidelity check
requires the appended text to equal the file and the card text before it to be unchanged. Temporary folders only."""
import copy, json, tempfile, unittest
from pathlib import Path

import fixture

import build_world

RAW = {"Aa.png": {"name": "Aa", "description": "Aa text.", "scenario": "Aa scene."},
       "Bb.png": {"name": "Bb", "description": "Bb text."}}
CFG = {"author": "a",
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
                 "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}},
       "games": {"one": {"worldName": "One", "main": ["aa"]}, "two": {"worldName": "Two", "main": ["aa"]}}}
STORY = "- The ambush in the lower city.\n- A letter arrives.\n"


class Storylines(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wdir = Path(self._tmp.name) / "a world"   # not under a folder named "worlds"

    def story(self, game, cid, text=STORY):
        p = self.wdir / "storylines" / game / f"{cid}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def build(self, game):
        draft, _ = build_world.build(self.wdir, game, copy.deepcopy(CFG), copy.deepcopy(RAW), [], [])
        return draft

    def profiles(self, game):
        return {c["name"]: c["baseProfile"] for c in self.build(game)["characters"]}

    def test_section_is_appended_after_the_card_text_in_that_game_only(self):
        self.story("one", "aa")
        one, two = self.profiles("one"), self.profiles("two")
        self.assertEqual(one["Aa"], "Aa text.\n\nAa scene.\n\nFuture Storylines\n\n" + STORY.strip())
        self.assertEqual(two["Aa"], "Aa text.\n\nAa scene.")
        self.assertEqual(one["Bb"], "Bb text.")

    def test_a_side_character_may_hold_storylines(self):
        self.story("one", "bb")
        self.assertTrue(self.profiles("one")["Bb"].endswith("Future Storylines\n\n" + STORY.strip()))

    def test_verify_passes_and_checks_the_text_equals_the_file(self):
        self.story("one", "aa")
        d = self.build("one")
        self.assertEqual(build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir), [])
        d["characters"][0]["baseProfile"] = d["characters"][0]["baseProfile"].replace("letter", "note")
        self.assertTrue(any("profile differs" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_verify_catches_a_changed_card_text_before_the_section(self):
        self.story("one", "aa")
        d = self.build("one")
        d["characters"][0]["baseProfile"] = d["characters"][0]["baseProfile"].replace("Aa text.", "Aa texts.")
        self.assertTrue(any("profile differs" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_verify_catches_a_storyline_edited_after_the_build(self):
        self.story("one", "aa")
        d = self.build("one")
        self.story("one", "aa", STORY + "- A new line.\n")
        self.assertTrue(any("profile differs" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_a_file_for_no_character_of_the_game_fails(self):
        self.story("one", "zz")
        with self.assertRaises(SystemExit) as e:
            self.build("one")
        self.assertIn("zz", str(e.exception))

    def test_an_empty_file_fails(self):
        self.story("one", "aa", "  \n")
        with self.assertRaises(SystemExit):
            self.build("one")

    def test_no_storylines_folder_changes_nothing(self):
        self.assertEqual(self.profiles("one")["Aa"], "Aa text.\n\nAa scene.")
        d = self.build("one")
        self.assertEqual(build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir), [])


if __name__ == "__main__":
    unittest.main()
