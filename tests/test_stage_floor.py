"""Seam: the stage floor. A world declares `"stage": {"floor": N}` in config.json; the builder writes N into the world
file's stage.floorOffset (desktop) and stage.phone.floorOffset (phone), the keys of the platform export copied unchanged
into tests/platform-export-stage.json. A config.json with no stage block builds as before. Temporary folders only."""
import contextlib, hashlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture
import build_world, fullbody_build

EXPORT_STAGE = json.loads((Path(__file__).parent / "platform-export-stage.json").read_text(encoding="utf-8"))


def _numeric_keys(obj):
    return [k for k, v in obj.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]


# the platform's floor keys, read from the export's stage block: its one numeric top-level field, and the one numeric
# field of its phone object
(DESKTOP_KEY,) = _numeric_keys(EXPORT_STAGE)                   # exactly one numeric field per level, or this fails
(PHONE_KEY,) = _numeric_keys(EXPORT_STAGE["phone"])
# sha256 of the bytes `build_world.py --world` wrote to world.json at revision 3d15d0e9 (the base builder run on this
# machine, scratch copy outside the repo) for the CLI worlds below with no stage block; the file is written in text mode,
# so the line ending follows the platform: CRLF on Windows, LF elsewhere. The "full" digests follow the default sprite
# shape "tall": with that one value put back to "portrait", the bytes hash to the digests recorded at that revision
BASE_DIGESTS = {"\r\n": {"square": "a6d376710730b03bf26508c3e4d431bb51e9f5c92c0105aa8fe1e7b7fc455a35",
                         "full": "de22d1b11f402af38df44ef0ea5b85433dd58e05afd6901e4ad1d82aed90532c"},
                "\n": {"square": "b75f5276c271041d9585a384d93197b84bed74fcb523c46b446daac25457dca3",
                       "full": "f911c5f9ad2882bcfce22199ba121f3b376fc276739d4038ec54564017b95db1"}}
CLI_ART = {"square": {"characters": {}},
           "full": {"sprite_type": "full_body", "picked_style": "s", "styles": {"s": {"text": "t"}}, "characters": {},
                    "framing": "f", "fullbody": {"bust_source": "crops"}}}
FULL_STAGE = {"mode": "stage", "spriteFraming": "full", "spriteShape": "tall", "vnReferenceFraming": "full",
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

    def is_number(self, v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def test_the_fixture_is_the_export_and_names_both_floor_keys(self):
        self.assertIn(DESKTOP_KEY, EXPORT_STAGE)
        self.assertIn(PHONE_KEY, EXPORT_STAGE["phone"])
        self.assertIsInstance(EXPORT_STAGE[DESKTOP_KEY], (int, float))

    def test_a_full_body_world_gets_both_keys_beside_its_settings(self):
        stage = self.build(self.full, self.cfg({"floor": 0}))["stage"]
        self.assertTrue(self.is_number(stage[DESKTOP_KEY]) and self.is_number(stage["phone"][PHONE_KEY]))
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
        self.assertTrue(self.is_number(draft["stage"][DESKTOP_KEY]) and self.is_number(draft["stage"]["phone"][PHONE_KEY]))
        self.assertEqual([l for l in build_world.shape_report(draft) if l.startswith("PROBLEM")], [])

    def test_no_stage_block_builds_as_before(self):
        self.assertNotIn("stage", self.build(self.square, self.cfg()))
        self.assertEqual(self.build(self.full, self.cfg())["stage"],
                         {"characters": {"Aa": {"scale": 0.97}}, **FULL_STAGE})

    def test_the_command_line_writes_the_same_bytes_as_before_for_a_world_with_no_stage_block(self):
        for name, art in CLI_ART.items():
            with tempfile.TemporaryDirectory() as tmp:
                wdir = Path(tmp) / "w"
                (wdir / "source").mkdir(parents=True)
                (wdir / "source" / "book.json").write_text(json.dumps({"entries": {"1": {
                    "uid": 1, "comment": "Rule", "name": "", "key": ["k"], "content": "The law.", "constant": True}}}), encoding="utf-8")
                (wdir / "config.json").write_text(json.dumps({"author": "a", "source_dir": "source", "lorebook": "book.json",
                                                              "cards": {}, "games": {"g": {"worldName": "W", "main": []}}}), encoding="utf-8")
                (wdir / "art.json").write_text(json.dumps(art), encoding="utf-8")
                with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(wdir)]), contextlib.redirect_stdout(io.StringIO()):
                    build_world.main()
                written = (wdir / "g" / "world.json").read_bytes()
            self.assertEqual(hashlib.sha256(written).hexdigest(), BASE_DIGESTS[os.linesep][name], name)

    def test_a_phone_framing_the_base_builder_accepted_still_builds(self):
        art = {**self.full, "fullbody": {"bust_source": "crops", "stage": {"phone": {"spriteFraming": None}}}}
        self.assertIsNone(self.build(art, self.cfg())["stage"]["phone"]["spriteFraming"])
        self.assertEqual([l for l in build_world.shape_report({"characters": [], "loreEntries": [],
                          "stage": {"phone": {"spriteFraming": None}}}) if l.startswith("PROBLEM stage")], [])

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

    def test_the_shape_report_accepts_the_floor_keys_of_the_export_and_of_each_built_stage(self):
        base = {"characters": [], "loreEntries": []}
        for full_body in (False, True):
            ok = {**base, "stage": {"characters": {}, **FULL_STAGE, DESKTOP_KEY: 0, "phone": {"spriteFraming": "full", PHONE_KEY: 0}}}
            self.assertEqual([l for l in build_world.shape_report(ok, full_body=full_body) if l.startswith("PROBLEM stage")], [])
        built = self.build(self.full, self.cfg({"floor": 0}))
        self.assertEqual([l for l in build_world.shape_report(built, full_body=True) if l.startswith("PROBLEM")], [])
        export = {**base, "stage": EXPORT_STAGE}
        self.assertEqual([l for l in build_world.shape_report(export) if "floorOffset" in l], [])
        bad = {**base, "stage": {DESKTOP_KEY: "0"}}
        self.assertTrue(any(DESKTOP_KEY in l for l in build_world.shape_report(bad) if l.startswith("PROBLEM stage")))

    def test_authored_json_cannot_replace_a_configured_floor(self):
        for art in (self.square, self.full):
            for authored in ({"stage": {"mode": "grid"}}, {"stage": {DESKTOP_KEY: 0.5, "phone": {PHONE_KEY: 0.5}}}):
                with mock.patch.object(build_world, "load_authored", return_value=(authored, [])):
                    with self.assertRaises(SystemExit) as cm:
                        self.build(art, self.cfg({"floor": 0}))
                self.assertIn("stage", str(cm.exception))
        with mock.patch.object(build_world, "load_authored", return_value=({"stage": {"mode": "grid"}}, [])):
            self.assertEqual(self.build(self.square, self.cfg())["stage"], {"mode": "grid"})   # no floor: as before

    def test_art_settings_cannot_supply_a_phone_floor(self):
        for phone in ({PHONE_KEY: 0.8}, {"spriteFraming": "full", PHONE_KEY: 0.8}):
            art = {**self.full, "fullbody": {"bust_source": "crops", "stage": {"phone": phone}}}
            for cfg in (self.cfg(), self.cfg({"floor": 0})):
                with self.assertRaises(SystemExit) as cm:
                    self.build(art, cfg)
                self.assertIn(PHONE_KEY, str(cm.exception))

    def test_a_phone_override_that_is_not_an_object_is_refused_not_a_crash(self):
        for bad in ("full", False, []):
            art = {**self.full, "fullbody": {"bust_source": "crops", "stage": {"phone": bad}}}
            with self.assertRaises(SystemExit) as cm:
                self.build(art, self.cfg({"floor": 0}))
            self.assertIn("phone", str(cm.exception))

    def test_phone_settings_the_platform_already_accepts_stay_accepted(self):
        phone = {"spriteFraming": "full", "characters": {"Aa": {"scale": 1.1}}}
        stage = {"characters": {}, **{**FULL_STAGE, "phone": phone}}
        for floor in (False, True):
            if floor:
                stage = {**stage, DESKTOP_KEY: 0, "phone": {**phone, PHONE_KEY: 0}}
            for full_body in (False, True):
                self.assertEqual([l for l in build_world.shape_report({"characters": [], "loreEntries": [], "stage": stage}, full_body=full_body)
                                  if l.startswith("PROBLEM stage")], [])
        art = {**self.full, "fullbody": {"bust_source": "crops", "stage": {"phone": phone}}}
        self.assertEqual(self.build(art, self.cfg({"floor": 0}))["stage"]["phone"], {**phone, PHONE_KEY: 0})

    def test_a_non_finite_floor_is_refused_and_flagged(self):
        for bad in (float("inf"), float("-inf"), float("nan"), 10 ** 400):
            with self.assertRaises(SystemExit):
                fullbody_build.stage_floor({"stage": {"floor": bad}})
        base = {"characters": [], "loreEntries": []}
        for bad in (float("inf"), float("nan")):
            lines = build_world.shape_report({**base, "stage": {DESKTOP_KEY: bad}})
            self.assertTrue(any(DESKTOP_KEY in l for l in lines if l.startswith("PROBLEM stage")), bad)
            lines = build_world.shape_report({**base, "stage": {"phone": {PHONE_KEY: bad}}})
            self.assertTrue(any(PHONE_KEY in l for l in lines if l.startswith("PROBLEM stage")), bad)
        for text in ("1e400", "NaN"):    # what json.loads reads from a config.json
            with self.assertRaises(SystemExit):
                fullbody_build.stage_floor({"stage": json.loads('{"floor": %s}' % text)})


class FloorBesideSharedLayout(unittest.TestCase):
    """A config.json that holds both the `sprite_layout` block and the `stage` block: neither refuses the other."""

    def test_a_world_with_the_layout_block_and_a_stage_floor_builds_both(self):
        import shared_layout_fixture as sf
        import sprite_layout
        import test_sprite_layout as tsl
        with tempfile.TemporaryDirectory() as tmp:
            wdir, _ = sf.make_world(Path(tmp), scale={"source": "x", "proposed": 1.0, "corrected": None})
            cfg = {"author": "a", "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
                   "games": {"g": {"worldName": "Test World", "main": ["aa"]}},
                   sprite_layout.BLOCK: sf.block(), "stage": {"floor": 0}}
            cards = {"Aa.png": {"name": "Aa", "description": "t"}}
            with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", tsl.EXPRS):
                draft, _ = build_world.build(wdir, "g", cfg, cards, [], [])
        stage = draft["stage"]
        self.assertEqual(stage[DESKTOP_KEY], 0)
        self.assertEqual(stage["phone"][PHONE_KEY], 0)
        self.assertEqual(stage["spriteFraming"], "full")        # the computed settings are still there
        self.assertIn("Aa", stage["characters"])


if __name__ == "__main__":
    unittest.main()
