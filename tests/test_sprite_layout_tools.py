"""Quick Worlds move, Part 5: the build, the audit, the release build and the style collage read a world with the `sprite_layout`
block through the shared-layout reader, and read a world without it as before. Sprite folders are written by
tests/shared_layout_fixture.py; no drawing code runs."""
import json, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture
import shared_layout_fixture as sf
import test_release_build as rb
from fixture import calendar_config, make_character, plant_model_report, with_coupled_fields

import audit_world, build_world, fullbody_build, sprite_layout, style_collage
import world_release as wr

EXPRS = list(sf.EXPRESSIONS)


class Build(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = sf.make_world(self.root, locations=True, scale={"source": "tall", "proposed": 1.05, "corrected": 0.97})

    def cfg(self):
        return {"author": "a", "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
                "games": {"g": {"worldName": "Test World", "main": ["aa"]}}, **{sprite_layout.BLOCK: sf.block()}}

    def build(self):
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", EXPRS):
            return build_world.build(self.wdir, "g", self.cfg(), cards, [], [])

    def test_the_world_build_writes_the_sets_the_stage_and_the_locations_from_the_layout(self):
        draft, _ = self.build()
        sets = draft["characters"][0]["spriteSets"]
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        self.assertEqual(sets[0]["appearance"], fixture.LOOK)
        self.assertEqual(draft["stage"]["characters"], {"Aa": {"scale": 0.97}})
        self.assertEqual(draft["stage"]["mode"], "stage")
        self.assertEqual(draft["mainMenuBackground"], "art/backgrounds/castle_day.png")
        self.assertEqual(draft["mainMenuBackgroundThumbnail"], "art/backgrounds/menu_thumbnail.png")
        self.assertEqual(draft["locations"]["Morning"][0]["url"], "art/backgrounds/castle_day.png")
        self.assertEqual([l for l in build_world.shape_report(draft, full_body=True) if l.startswith("PROBLEM")], [])

    def test_a_picture_that_fails_a_check_stops_the_world_build(self):
        self.s.picture("sprites/aa/fullbody/aa_fullbody_sad.png")
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("sad", str(cm.exception))
        self.assertIn("hash", str(cm.exception))

    def test_the_game_s_rewritten_identity_line_is_the_appearance_of_a_drawn_chest_set(self):
        self.wdir, self.s = sf.make_world(self.root, name="w2", chest="drawn", locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})
        cfg = self.cfg()
        cfg["cards"]["Aa.png"]["rewrite"] = "r.json"
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text.", build_world.APPEARANCE_KEY: "a rewritten line"}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", EXPRS):
            draft, _ = build_world.build(self.wdir, "g", cfg, cards, [], [])
        self.assertEqual(draft["characters"][0]["spriteSets"][0]["appearance"], "a rewritten line")

    def test_a_world_with_the_block_and_an_art_json_is_refused_by_the_build(self):
        (self.wdir / "art.json").write_text(json.dumps({"characters": {}}), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("art.json", str(cm.exception))

    def test_a_cast_member_the_cards_do_not_hold_and_a_card_outside_the_cast_are_fine(self):
        cfg = self.cfg()
        cfg["cards"]["Bb.png"] = {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}
        cfg["games"]["g"]["main"] = ["aa"]
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}, "Bb.png": {"name": "Bb", "description": "Bb text."}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", EXPRS):
            draft, _ = build_world.build(self.wdir, "g", cfg, cards, [], [])
        self.assertEqual([len(c["spriteSets"]) for c in draft["characters"]], [4, 0])

    def test_load_art_gives_the_identity_line_the_appearance_check_compares(self):
        art = build_world.load_art(self.wdir, self.cfg())
        self.assertEqual(art["characters"]["aa"]["identity"], fixture.IDENTITY)
        (self.root / "old").mkdir()
        old = fixture.make_world(self.root / "old", with_locations=False)                 # art.json: read as before
        self.assertEqual(build_world.load_art(old)["characters"], {})


class AuditAndRelease(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = sf.make_world(self.root, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})
        self.art = audit_world.read_art(self.wdir, self.wdir / "g")

    def test_the_audit_reads_the_art_settings_through_the_reader(self):
        self.assertEqual(self.art["sprite_type"], "full_body")
        with self.assertRaises(SystemExit) as cm:
            audit_world.require_export_fields({"settingSummary": "s"}, "g/world.json", self.art)
        self.assertIn("stage.mode", str(cm.exception))
        audit_world.require_export_fields({"settingSummary": "s", "stage": {"mode": "stage", "spriteFraming": "full", "spriteShape": "portrait"}},
                                          "g/world.json", self.art)

    def test_a_world_file_built_from_the_layout_is_not_stale_and_one_with_other_pictures_is(self):
        draft = {"calendarConfig": {"daySegments": fixture.SEGMENTS}}
        build_world.fill_locations(self.wdir, self.art, draft, [])
        wr.check_stale(self.wdir, self.art, draft, "g/world.json")
        draft["locations"]["Morning"][0]["url"] = "art/locations/castle_day.png"
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.check_stale(self.wdir, self.art, draft, "g/world.json")
        self.assertIn("stale", str(cm.exception))

    def test_the_subset_cut_knows_the_locations_of_the_layout(self):
        draft = {"calendarConfig": {"daySegments": fixture.SEGMENTS}, "characters": []}
        build_world.fill_locations(self.wdir, self.art, draft, [])
        cut = wr.select(self.wdir, draft, self.art, [], ["garden"], strip=False)
        self.assertTrue(all("garden" in e["name"] for entries in cut["locations"].values() for e in entries if e["name"] != "menu"))
        with self.assertRaises(wr.ReleaseError):
            wr.select(self.wdir, draft, self.art, [], ["nowhere"], strip=False)


class LayoutRelease(rb.Base):
    """The release build of a world with the block: the stage requirement and the stale check read the layout's art view."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir, self.s = sf.make_world(self.root, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})
        art = sprite_layout.read_art(self.wdir)
        draft = {"worldName": "Test World", "worldId": "test_world", "moods": [], "locations": {},
                 "settingSummary": "Test World is a kingdom where Aa and Bb live.", "calendarConfig": calendar_config(),
                 "stage": fullbody_build.stage_for(art, []),
                 "characters": [{**make_character(self.wdir, "aa", "Aa", color="text-red-300"), "cardId": "aa"},
                                {**make_character(self.wdir, "bb", "Bb", color="text-blue-400"), "cardId": "bb"},
                                {**make_character(self.wdir, "cc", "Cc", sprites=False, color="text-green-300"), "cardId": "cc"}]}
        build_world.fill_locations(self.wdir, art, draft, [])
        with_coupled_fields(draft)
        draft["storyTriggers"] = [{"id": "evt_market", "name": "The market", "triggerOnDay": 3, "promptInjection": "Open.",
                                   "recurring": False, "recurrence": "once", "playerBlurb": "The market opens.", "kind": "character",
                                   "justification": "A fixed appointment."}]
        (self.wdir / "g").mkdir()
        (self.wdir / "g" / "world.json").write_text(json.dumps(draft), encoding="utf-8")
        (self.wdir / "g" / "config.json").write_text(json.dumps({**fixture.CONFIG, "audit": {"waived_checks": [
            {"check": 4, "reason": "The colour stays because the card names it and the world keeps it."}]}}), encoding="utf-8")
        self.write_settings(rb.release_settings())
        plant_model_report(self.wdir / "g")
        self.count = 0

    def test_a_world_with_the_block_builds_a_package(self):
        self.assertTrue(self.build().is_file())

    def test_a_full_body_world_file_without_its_stage_is_refused(self):
        self.write_world(lambda w: w.pop("stage"))
        text = self.refusal()
        for field in ("stage.mode", "stage.spriteFraming", "stage.spriteShape"):
            self.assertIn(field, text)

    def test_a_world_file_whose_location_pictures_are_not_the_layouts_is_stale(self):
        self.write_world(lambda w: w["locations"]["Morning"][0].update(url="art/locations/castle_day.png"))
        self.assertIn("stale", self.refusal())

    def test_a_world_with_the_block_and_an_art_json_is_refused(self):
        (self.wdir / "art.json").write_text(json.dumps({"characters": {}}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.build()


class Collage(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_a_world_with_the_block_keeps_its_collages_in_the_style_folder_of_the_sprite_folder(self):
        wdir, s = sf.make_world(self.root, locations=True)
        world = {"locations": {"Day": [{"name": "c", "url": "art/backgrounds/castle_day.png"}]},
                 "mainMenuBackground": "art/backgrounds/castle_day.png", "characters": []}
        out = style_collage.write_collages(world, wdir, "g")
        self.assertEqual(out["background"]["path"], "art/style/g-background.png")
        self.assertTrue((wdir / "art" / "style" / "g-background.png").is_file())
        wdir2, s2 = sf.make_world(self.root, name="w2", folder="world-art/sprites", locations=True)
        world["locations"]["Day"][0]["url"] = "world-art/sprites/backgrounds/castle_day.png"
        world["mainMenuBackground"] = world["locations"]["Day"][0]["url"]
        out = style_collage.write_collages(world, wdir2, "g")
        self.assertEqual(out["background"]["path"], "world-art/sprites/style/g-background.png")
        self.assertTrue((wdir2 / "world-art" / "sprites" / "style" / "g-background.png").is_file())
        self.assertFalse((wdir2 / "art").exists())

    def test_a_world_without_the_block_keeps_art_style(self):
        wdir = fixture.make_world(self.root, name="old")
        world = {"locations": {"Day": [{"name": "c", "url": "art/locations/castle_day.png"}]},
                 "mainMenuBackground": "art/locations/castle_day.png", "characters": []}
        out = style_collage.write_collages(world, wdir, "g")
        self.assertEqual(out["background"]["path"], "art/style/g-background.png")


if __name__ == "__main__":
    unittest.main()
