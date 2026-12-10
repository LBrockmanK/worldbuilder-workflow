"""Seam: background coverage. Every location in the art configuration's block has its day and night image on disk
beside a prompt record; the world file lists every location under every day segment; removing one image makes the
build fail and name the location."""
import json, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path
from fixture import make_world, png

import build_world


class FillLocations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir = make_world(self.root)
        self.art = json.loads((self.wdir / "art.json").read_text(encoding="utf-8"))

    def fill(self, draft=None):
        draft = draft if draft is not None else {"locations": {}, "mainMenuBackground": "", "mainMenuBackgroundThumbnail": ""}
        report = []
        build_world.fill_locations(self.wdir, self.art, draft, report)
        return draft

    def test_every_location_under_every_segment(self):
        locs = self.fill()["locations"]
        self.assertEqual(list(locs), ["Morning", "Afternoon", "Evening"])
        for seg in locs:
            self.assertEqual([e["name"] for e in locs[seg]], [f"castle_{seg.lower()}", f"garden_{seg.lower()}"])
        self.assertEqual(locs["Morning"][0]["url"], "art/locations/castle_day.png")
        self.assertEqual(locs["Afternoon"][0]["url"], "art/locations/castle_day.png")
        self.assertEqual(locs["Evening"][1]["url"], "art/locations/garden_night.png")
        self.assertEqual(locs["Morning"][0]["prompt"], "A stone castle on a hill.")

    def test_menu_background_and_thumbnail(self):
        draft = self.fill()
        self.assertEqual(draft["mainMenuBackground"], "art/locations/castle_day.png")
        self.assertEqual(draft["mainMenuBackgroundThumbnail"], "art/locations/menu_thumbnail.png")

    def test_missing_image_fails_naming_the_location(self):
        (self.wdir / "art" / "locations" / "garden_night.png").unlink()
        with self.assertRaises(SystemExit) as cm:
            self.fill()
        self.assertIn("garden", str(cm.exception))
        self.assertIn("garden_night.png", str(cm.exception))

    def test_missing_prompt_record_fails_naming_the_location(self):
        (self.wdir / "art" / "locations" / "castle_day.prompt.txt").unlink()
        with self.assertRaises(SystemExit) as cm:
            self.fill()
        self.assertIn("castle", str(cm.exception))

    def test_missing_thumbnail_fails(self):
        (self.wdir / "art" / "locations" / "menu_thumbnail.png").unlink()
        with self.assertRaises(SystemExit) as cm:
            self.fill()
        self.assertIn("menu_thumbnail", str(cm.exception))

    def test_calendar_segments_must_match_the_block(self):
        draft = {"calendarConfig": {"daySegments": ["Morning", "Evening"]}, "locations": {}}
        with self.assertRaises(SystemExit) as cm:
            self.fill(draft)
        self.assertIn("daySegments", str(cm.exception))

    def test_menu_uses_the_day_variant_even_when_variants_are_reordered(self):
        v = self.art["locations"]["variants"]
        self.art["locations"]["variants"] = {"night": v["night"], "day": v["day"]}
        self.assertEqual(self.fill()["mainMenuBackground"], "art/locations/castle_day.png")

    def test_block_without_a_day_variant_fails(self):
        del self.art["locations"]["variants"]["day"]
        with self.assertRaises(SystemExit) as cm:
            self.fill()
        self.assertIn("day", str(cm.exception))

    def test_no_block_leaves_the_draft_alone(self):
        del self.art["locations"]
        draft = {"locations": {}, "mainMenuBackground": ""}
        self.assertEqual(self.fill(dict(draft)), draft)


class MenuImage(unittest.TestCase):
    """The optional `menu_image` entry of the locations block names the main menu background file, relative to the world
    folder; a block without it behaves as before (the menu location's day image)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir = make_world(self.root)
        self.art = json.loads((self.wdir / "art.json").read_text(encoding="utf-8"))
        self.thumb = self.wdir / "art" / "locations" / "menu_thumbnail.png"

    def with_menu_image(self, name="source/key.png", size=(640, 480), draw=True):
        self.art["locations"]["menu_image"] = name
        if draw:
            png(self.wdir / name, size)

    def fill(self):
        draft = {"locations": {}, "mainMenuBackground": "", "mainMenuBackgroundThumbnail": ""}
        build_world.fill_locations(self.wdir, self.art, draft, [])
        return draft

    def test_layout_without_the_entry_is_the_day_image_of_the_menu_location(self):
        self.assertEqual(build_world.location_layout(self.art["locations"])[1:],
                         ("art/locations/castle_day.png", "art/locations/menu_thumbnail.png"))

    def test_layout_with_the_entry_names_that_file_and_keeps_the_thumbnail_path(self):
        self.with_menu_image()
        locations, menu, thumbnail = build_world.location_layout(self.art["locations"])
        self.assertEqual((menu, thumbnail), ("source/key.png", "art/locations/menu_thumbnail.png"))
        self.assertEqual(list(locations), ["Morning", "Afternoon", "Evening"])  # the locations are unchanged

    def test_build_sets_the_menu_background_to_the_named_file(self):
        self.with_menu_image()
        draft = self.fill()
        self.assertEqual(draft["mainMenuBackground"], "source/key.png")
        self.assertEqual(draft["mainMenuBackgroundThumbnail"], "art/locations/menu_thumbnail.png")

    def test_build_fails_naming_a_menu_image_that_is_missing(self):
        self.with_menu_image(draw=False)
        with self.assertRaises(SystemExit) as cm:
            self.fill()
        self.assertIn("source/key.png", str(cm.exception))

    def test_absolute_and_parent_directory_menu_images_are_refused_everywhere(self):
        outside = self.root / "outside.png"
        png(outside, (64, 64))
        for bad in (str(outside), "../outside.png", "source/../../outside.png", "/outside.png"):
            with self.subTest(bad=bad):
                self.art["locations"]["menu_image"] = bad
                with self.assertRaises(SystemExit) as cm:
                    build_world.location_layout(self.art["locations"])
                self.assertIn("menu_image", str(cm.exception))
                with self.assertRaises(SystemExit):
                    self.fill()


class TimeContextKeys(unittest.TestCase):
    def test_the_build_writes_time_context_keys_as_lowercase_with_underscores(self):
        art_style = {"background": {"style_prefix": "p", "time_contexts": {"Blood Day": "red", "Evening": "dusk", "night": "dark"}}}
        out = build_world.snake_time_contexts(art_style)
        self.assertEqual(list(out["background"]["time_contexts"]), ["blood_day", "evening", "night"])
        self.assertEqual(out["background"]["time_contexts"]["blood_day"], "red")
        self.assertEqual(out["background"]["style_prefix"], "p")
        self.assertEqual(build_world.snake_time_contexts({}), {})


if __name__ == "__main__":
    unittest.main()
