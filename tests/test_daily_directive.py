"""Seam: the world file's top-level "dailyPlannerDirective". The platform reads the instruction there and ignores it under
calendarConfig. The field is optional: an authored file may set it at the top level, and a world without it gains no key.
Temporary folders only."""
import copy, json, tempfile, unittest
from pathlib import Path

from fixture import SEGMENTS   # also puts the scripts folder on the path

import build_world

CARDS = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
CFG = {"author": "a", "segments": SEGMENTS,
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
       "games": {"one": {"worldName": "One", "main": ["aa"]}}}
TEXT = "Most days begin at the guild: the board, the desk.\nAt Night the hall is quiet."


def problems(world):
    return [l for l in build_world.shape_report(world) if l.startswith("PROBLEM ")]


class DailyDirective(unittest.TestCase):
    def build(self, authored=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        wdir = Path(tmp.name) / "a world"
        (wdir / "one").mkdir(parents=True)
        if authored is not None:
            (wdir / "one" / "authored.json").write_text(json.dumps(authored), encoding="utf-8")
        draft, _ = build_world.build(wdir, "one", copy.deepcopy(CFG), copy.deepcopy(CARDS), [], [])
        return draft

    def test_a_text_instruction_at_the_top_level_is_accepted(self):
        world = self.build()
        world["dailyPlannerDirective"] = TEXT
        self.assertEqual(problems(world), [])

    def test_a_world_built_without_the_instruction_gains_no_key(self):
        draft = self.build()
        self.assertNotIn("dailyPlannerDirective", draft)
        self.assertEqual(problems(draft), [])

    def test_the_authored_instruction_reaches_the_world_file_unchanged(self):
        draft = self.build({"dailyPlannerDirective": TEXT})
        self.assertEqual(draft["dailyPlannerDirective"], TEXT)
        self.assertEqual(problems(draft), [])

    def test_a_top_level_key_that_no_list_names_is_still_reported(self):
        draft = self.build({"dailyPlannerDirektive": TEXT})
        self.assertIn("PROBLEM top level: keys in the draft only: ['dailyPlannerDirektive']", problems(draft))


if __name__ == "__main__":
    unittest.main()
