"""Seam: the stage floor. A world declares `"stage": {"floor": N}` in config.json; the builder writes N into the world
file's stage.floorOffset (desktop) and stage.phone.floorOffset (phone), the keys of the platform export copied unchanged
into tests/platform-export-stage.json. A config.json with no stage block builds as before. Temporary folders only."""
import json, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture
import build_world, fullbody_build

EXPORT_STAGE = json.loads((Path(__file__).parent / "platform-export-stage.json").read_text(encoding="utf-8"))
DESKTOP_KEY = "floorOffset"                     # read from the export: the top-level key holding the number
PHONE_KEY = "floorOffset"                       # the same key inside the export's phone block
FULL_STAGE = {"mode": "stage", "spriteFraming": "full", "spriteShape": "portrait", "vnReferenceFraming": "full",
              "phone": {"spriteFraming": "full"}}


class Floor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wdir = fixture.make_world(Path(tmp.name), with_locations=False)
        self.exprs = ["neutral", "happy", "sad"]
        made = fixture.make_full_body_character(self.wdir, "aa", self.exprs)
        char = {"name": "Aa", "identity": fixture.IDENTITY, "neutral": made["neutral"],
                "scale": {"source": "tall", "proposed": 1.05, "corrected": 0.97}}
        self.full = {"source_dir": "src", "sprite_type": "full_body", "picked_style": "s",
                     "styles": {"s": {"text": fixture.STYLE_TEXT}}, "characters": {"aa": char}, "framing": "f",
                     "fullbody": {"bust_source": "crops"}}
        self.square = {"characters": {}}

    def cfg(self, stage=None):
        cfg = {"author": "a", "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
               "games": {"g": {"worldName": "Test World", "main": ["aa"]}}}
        if stage is not None:
            cfg["stage"] = stage
        return cfg

    def build(self, art, cfg):
        (self.wdir / "art.json").write_text(json.dumps(art), encoding="utf-8")
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            return build_world.build(self.wdir, "g", cfg, cards, [], [])[0]

    def test_the_fixture_is_the_export_and_names_both_floor_keys(self):
        self.assertIn(DESKTOP_KEY, EXPORT_STAGE)
        self.assertIn(PHONE_KEY, EXPORT_STAGE["phone"])
        self.assertIsInstance(EXPORT_STAGE[DESKTOP_KEY], (int, float))

    def test_a_full_body_world_gets_both_keys_beside_its_settings(self):
        stage = self.build(self.full, self.cfg({"floor": 0}))["stage"]
        self.assertEqual(stage[DESKTOP_KEY], 0)
        self.assertEqual(stage["phone"], {"spriteFraming": "full", PHONE_KEY: 0})
        self.assertEqual({k: v for k, v in stage.items() if k in FULL_STAGE and k != "phone"},
                         {k: v for k, v in FULL_STAGE.items() if k != "phone"})
        self.assertEqual(stage["characters"], {"Aa": {"scale": 0.97}})

    def test_a_nonzero_value_is_written_as_given(self):
        stage = self.build(self.full, self.cfg({"floor": -0.01}))["stage"]
        self.assertEqual((stage[DESKTOP_KEY], stage["phone"][PHONE_KEY]), (-0.01, -0.01))

    def test_a_world_with_no_sprite_type_gets_a_block_of_those_keys_alone(self):
        draft = self.build(self.square, self.cfg({"floor": 0}))
        self.assertEqual(draft["stage"], {DESKTOP_KEY: 0, "phone": {PHONE_KEY: 0}})

    def test_no_stage_block_builds_as_before(self):
        self.assertNotIn("stage", self.build(self.square, self.cfg()))
        self.assertEqual(self.build(self.full, self.cfg())["stage"],
                         {"characters": {"Aa": {"scale": 0.97}}, **FULL_STAGE})

    def test_any_other_key_is_refused_naming_it(self):
        for art in (self.full, self.square):
            with self.assertRaises(SystemExit) as cm:
                self.build(art, self.cfg({"floor": 0, "ceiling": 1}))
            self.assertIn("ceiling", str(cm.exception))

    def test_a_block_with_a_non_number_floor_or_no_floor_is_refused(self):
        for bad in ({"floor": "screen"}, {"floor": True}, {}, "x"):
            with self.assertRaises(SystemExit):
                self.build(self.square, self.cfg(bad))

    def test_art_json_still_cannot_set_a_floor(self):
        art = {**self.full, "fullbody": {"bust_source": "crops", "stage": {DESKTOP_KEY: 0}}}
        with self.assertRaises(SystemExit) as cm:
            self.build(art, self.cfg())
        self.assertIn(DESKTOP_KEY, str(cm.exception))
        self.assertNotIn(DESKTOP_KEY, fullbody_build.STAGE_OVERRIDE_KEYS)

    def test_the_shape_report_accepts_the_export_stage_and_the_written_block(self):
        base = {"characters": [], "loreEntries": []}
        for full_body in (False, True):
            ok = {**base, "stage": {"characters": {}, **FULL_STAGE, DESKTOP_KEY: 0, "phone": {"spriteFraming": "full", PHONE_KEY: 0}}}
            self.assertEqual([l for l in build_world.shape_report(ok, full_body=full_body) if l.startswith("PROBLEM stage")], [])
        export = {**base, "stage": EXPORT_STAGE}
        self.assertEqual([l for l in build_world.shape_report(export) if "floorOffset" in l], [])
        bad = {**base, "stage": {DESKTOP_KEY: "0"}}
        self.assertTrue(any(DESKTOP_KEY in l for l in build_world.shape_report(bad) if l.startswith("PROBLEM stage")))


if __name__ == "__main__":
    unittest.main()
