"""Seam: the future-storylines layer. <world folder>/storylines/<game>/<character id>.txt becomes that character's
futureStorySeeds field, in that game only, with no heading and nothing added to baseProfile; the fidelity check
requires the field to equal the file's trimmed text and the profile to be the card text alone. A character with no
file gets no field. Temporary folders only."""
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

    def chars(self, game):
        return {c["name"]: c for c in self.build(game)["characters"]}

    def test_the_text_goes_to_futureStorySeeds_in_that_game_only_and_not_to_the_profile(self):
        self.story("one", "aa")
        one, two = self.chars("one"), self.chars("two")
        self.assertEqual(one["Aa"]["futureStorySeeds"], STORY.strip())
        self.assertEqual(one["Aa"]["baseProfile"], "Aa text.\n\nAa scene.")
        self.assertNotIn("Future Storylines", one["Aa"]["baseProfile"])
        self.assertNotIn("futureStorySeeds", two["Aa"])
        self.assertNotIn("futureStorySeeds", one["Bb"])
        self.assertEqual(two["Aa"]["baseProfile"], "Aa text.\n\nAa scene.")

    def test_a_side_character_may_hold_storylines(self):
        self.story("one", "bb")
        self.assertEqual(self.chars("one")["Bb"]["futureStorySeeds"], STORY.strip())

    def test_verify_passes_and_checks_the_field_equals_the_file(self):
        self.story("one", "aa")
        d = self.build("one")
        self.assertEqual(build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir), [])
        d["characters"][0]["futureStorySeeds"] = d["characters"][0]["futureStorySeeds"].replace("letter", "note")
        self.assertTrue(any("storylines) differ" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_verify_catches_a_changed_card_text(self):
        self.story("one", "aa")
        d = self.build("one")
        d["characters"][0]["baseProfile"] = d["characters"][0]["baseProfile"].replace("Aa text.", "Aa texts.")
        self.assertTrue(any("profile differs" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_verify_catches_a_storyline_edited_after_the_build(self):
        self.story("one", "aa")
        d = self.build("one")
        self.story("one", "aa", STORY + "- A new line.\n")
        self.assertTrue(any("storylines) differ" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_verify_catches_a_storyline_file_deleted_after_the_build(self):
        self.story("one", "aa")
        d = self.build("one")
        (self.wdir / "storylines" / "one" / "aa.txt").unlink()
        self.assertTrue(any("storylines) differ" in p for p in build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir)))

    def test_the_reference_shape_accepts_futureStorySeeds(self):
        self.story("one", "aa")
        self.assertEqual([l for l in build_world.shape_report(self.build("one")) if "futureStorySeeds" in l], [])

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
        self.assertEqual(self.chars("one")["Aa"]["baseProfile"], "Aa text.\n\nAa scene.")
        d = self.build("one")
        self.assertEqual(build_world.verify(d, CFG, RAW, [], "one", wdir=self.wdir), [])


if __name__ == "__main__":
    unittest.main()
