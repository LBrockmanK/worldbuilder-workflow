"""Seam: the future-storylines layer. <world folder>/storylines/<game>/<character id>.txt becomes that character's
futureStorySeeds field, in that game only, with no heading and nothing added to baseProfile; the fidelity check
requires the field to equal the file's trimmed text and the profile to be the card text alone. A character with no
file gets no field. Temporary folders only."""
import contextlib, copy, io, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture

import build_world
from test_compare_commands import make_buildable_world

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


class CheckCommand(unittest.TestCase):
    """`build_world.py --check` through main(), on a written world.json: the storylines file is part of what it compares."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wdir = make_buildable_world(Path(tmp.name) / "a world")
        self.file = self.wdir / "storylines" / "adv" / "si.txt"
        self.file.parent.mkdir(parents=True)
        self.file.write_text(STORY, encoding="utf-8")
        self.assertEqual(self.run_main()[0], 0)       # write the world

    def run_main(self, *flags):
        out = io.StringIO()
        code = 0
        with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(self.wdir), *flags]), \
                contextlib.redirect_stdout(out):
            try:
                build_world.main()
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue()

    def test_the_written_world_holds_the_field_and_the_check_passes(self):
        w = json.loads((self.wdir / "adv" / "world.json").read_text(encoding="utf-8"))
        self.assertEqual(w["characters"][0]["futureStorySeeds"], STORY.strip())
        self.assertNotIn("Future Storylines", w["characters"][0]["baseProfile"])
        code, out = self.run_main("--check")
        self.assertEqual(code, 0, out)

    def test_the_check_fails_after_a_storyline_is_edited(self):
        self.file.write_text(STORY + "- A new line.\n", encoding="utf-8")
        code, out = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertIn("differs from a fresh build", out)

    def test_a_storyline_with_windows_line_endings_reports_no_difference(self):
        # the world file is built from the LF text; the file is then checked out with CRLF bytes
        self.file.write_bytes(STORY.encode("utf-8"))
        self.assertEqual(self.run_main()[0], 0)
        self.file.write_bytes(STORY.replace("\n", "\r\n").encode("utf-8"))
        self.assertIn(b"\r\n", self.file.read_bytes())
        code, out = self.run_main("--check")
        self.assertEqual(code, 0, out)

    def test_storyline_text_turns_crlf_and_a_lone_cr_into_lf(self):
        self.file.write_bytes(b"- one\r\n- two\r- three\n")
        self.assertEqual(build_world.storyline_text(self.wdir, "adv", "si"), "- one\n- two\n- three")

    def test_the_check_fails_after_a_storyline_file_is_removed(self):
        self.file.unlink()
        code, out = self.run_main("--check")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
