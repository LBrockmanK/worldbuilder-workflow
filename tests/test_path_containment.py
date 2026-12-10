"""Seam: stored paths and game names are checked before any file is read or written. A game name becomes a folder and file
name, so the audit tool, the builder and the style collage tool refuse one that is not plain. The collage's picture paths,
the builder's card and lorebook paths follow the one stored-path rule of fullbody_build (a `worlds/<name>/` prefix is
dropped; an absolute path or one that leaves the world folder is refused before the file is opened). Fixtures only."""
import argparse, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture  # puts scripts/ on sys.path
from fixture import png

import audit_world, build_world, fullbody_build, style_collage

BAD_GAMES = ("../outside", "..", ".", "a/b", "a b", "C:evil", "", "x" + chr(92) + "y")
GOOD_GAMES = ("adv", "aegis-academy", "a_b.1", "Game2")


def make_link(link: Path, target: Path) -> None:
    """A folder link: a symbolic link, or on Windows a junction; the test is skipped where neither can be made."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        p = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if p.returncode == 0:
            return
    raise unittest.SkipTest("no folder link can be made here")


class GameNames(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir = self.root / "world"
        self.wdir.mkdir()

    def test_plain_names_are_accepted_and_the_others_refused_naming_the_game(self):
        for g in GOOD_GAMES:
            fullbody_build.check_game_name(g)
        for g in BAD_GAMES:
            with self.assertRaises(SystemExit, msg=repr(g)) as cm:
                fullbody_build.check_game_name(g)
            self.assertIn("plain", str(cm.exception))
            self.assertIn(repr(g), str(cm.exception))

    def test_the_audit_tool_refuses_a_traversing_game_before_reading_it(self):
        (self.root / "outside").mkdir()
        (self.root / "outside" / "world.json").write_text("{}", encoding="utf-8")
        (self.wdir / "config.json").write_text(json.dumps({"games": {"../outside": {}}}), encoding="utf-8")
        a = argparse.Namespace(file=None, world=str(self.wdir), game="../outside", config=None)
        with self.assertRaises(SystemExit) as cm:
            audit_world.resolve(a)
        self.assertIn("plain", str(cm.exception))

    def test_the_audit_tool_still_resolves_a_plain_game(self):
        (self.wdir / "adv").mkdir()
        (self.wdir / "adv" / "world.json").write_text("{}", encoding="utf-8")
        (self.wdir / "config.json").write_text(json.dumps({"games": {"adv": {}}}), encoding="utf-8")
        game_dir, path, _, game = audit_world.resolve(argparse.Namespace(file=None, world=str(self.wdir), game=None, config=None))
        self.assertEqual((game_dir, game), (self.wdir.resolve() / "adv", "adv"))

    def test_the_builder_refuses_a_traversing_game_and_writes_nothing_outside(self):
        cfg = {"author": "a", "source_dir": "source", "lorebook": "book.json", "cards": {},
               "games": {"../outside": {"worldName": "W", "main": []}}}
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (self.wdir / "source").mkdir()
        for argv in (["--game", "../outside"], []):
            with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(self.wdir), *argv]):
                with self.assertRaises(SystemExit) as cm:
                    build_world.main()
            self.assertIn("plain", str(cm.exception), argv)
        self.assertFalse((self.root / "outside").exists())

    def test_the_builder_checks_every_configured_game_even_when_game_names_another(self):
        cfg = {"author": "a", "source_dir": "source", "lorebook": "book.json", "cards": {},
               "games": {"adv": {"base": "../outside", "worldName": "W", "main": []}, "../outside": {}}}
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (self.wdir / "source").mkdir()
        with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(self.wdir), "--game", "adv"]):
            with mock.patch.object(build_world, "load_authored", side_effect=AssertionError("read")):
                with self.assertRaises(SystemExit) as cm:
                    build_world.main()
        self.assertIn("plain", str(cm.exception))

    def test_the_collage_tool_refuses_a_traversing_game(self):
        with self.assertRaises(SystemExit) as cm:
            style_collage.main(["--world", str(self.wdir), "--game", "../outside"])
        self.assertIn("plain", str(cm.exception))
        self.assertFalse((self.root / "outside-background.png").exists())

    def _linked_game(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "world.json").write_text("{}", encoding="utf-8")
        make_link(self.wdir / "adv", outside)
        (self.wdir / "config.json").write_text(json.dumps({"author": "a", "source_dir": "source", "lorebook": "book.json",
                                                           "cards": {}, "games": {"adv": {"worldName": "W", "main": []}}}), encoding="utf-8")
        (self.wdir / "source").mkdir()
        return outside

    def test_the_builder_refuses_a_game_folder_that_is_a_link_out_of_the_world_folder(self):
        outside = self._linked_game()
        with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(self.wdir)]):
            with self.assertRaises(SystemExit) as cm:
                build_world.main()
        self.assertIn("outside the world folder", str(cm.exception))
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["world.json"])

    def test_the_audit_tool_refuses_a_game_folder_that_is_a_link_out_of_the_world_folder(self):
        self._linked_game()
        with self.assertRaises(SystemExit) as cm:
            audit_world.resolve(argparse.Namespace(file=None, world=str(self.wdir), game="adv", config=None))
        self.assertIn("outside the world folder", str(cm.exception))

    def test_the_collage_tool_refuses_a_game_folder_that_is_a_link_out_of_the_world_folder(self):
        outside = self._linked_game()
        with self.assertRaises(SystemExit) as cm:
            style_collage.main(["--world", str(self.wdir), "--game", "adv"])
        self.assertIn("outside the world folder", str(cm.exception))
        self.assertFalse((self.wdir / "art").exists())

    def test_a_game_folder_inside_the_world_folder_is_accepted(self):
        (self.wdir / "adv").mkdir()
        self.assertEqual(fullbody_build.game_folder(self.wdir, "adv"), self.wdir / "adv")
        self.assertEqual(fullbody_build.game_folder(self.wdir, "not-yet-built"), self.wdir / "not-yet-built")


class CollagePaths(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir = self.root / "worlds" / "w"
        png(self.wdir / "art" / "locations" / "a.png", (40, 30))
        png(self.root / "elsewhere.png", (40, 30), (200, 0, 0))

    def world(self, *urls):
        return {"mainMenuBackground": None, "locations": {"Day": [{"name": f"l{i}", "url": u} for i, u in enumerate(urls)]}}

    def test_an_absolute_or_escaping_picture_path_is_refused_before_it_is_opened(self):
        outside = str(self.root / "elsewhere.png")
        for bad in (outside, "../../elsewhere.png", "art/../../../elsewhere.png"):
            with mock.patch("PIL.Image.open", side_effect=AssertionError("opened")):
                with self.assertRaises(SystemExit, msg=bad):
                    style_collage.write_collages(self.world(bad), self.wdir, "g")
        self.assertFalse((self.wdir / "art" / "style").exists())

    def test_an_escaping_sprite_path_is_refused(self):
        world = {"stage": {"mode": "x"}, "characters": [{"type": "main", "spriteSets": [
            {"name": "default--full", "expressions": {"neutral": "../../elsewhere.png"}}]}]}
        with self.assertRaises(SystemExit):
            style_collage.write_collages(world, self.wdir, "g")

    def test_a_path_with_the_worlds_prefix_is_read_inside_the_world_folder(self):
        out = style_collage.write_collages(self.world("worlds/w/art/locations/a.png"), self.wdir, "g")
        self.assertEqual(out["background"]["size"], (768, 512))
        self.assertTrue((self.wdir / "art" / "style" / "g-background.png").is_file())

    def test_a_relative_path_that_names_no_file_is_still_skipped(self):
        self.assertEqual(style_collage.write_collages(self.world("art/locations/none.png"), self.wdir, "g"), {})


class CardAndLorebookPaths(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir = self.root / "a world"
        self.src = self.wdir / "source"
        self.src.mkdir(parents=True)
        card = {"spec": "chara_card_v2", "data": {"name": "N", "description": "d"}}
        (self.root / "outside.json").write_text(json.dumps({"entries": {}}), encoding="utf-8")
        (self.wdir / "cards").mkdir()
        (self.wdir / "cards" / "c.json").write_text(json.dumps(card), encoding="utf-8")
        (self.wdir / "extracted.json").write_text(json.dumps({"entries": {}}), encoding="utf-8")

    def test_a_non_local_card_key_that_is_absolute_or_escaping_is_refused_before_it_is_read(self):
        for bad in (str(self.root / "outside.png"), "../outside.png", "../../x.png"):
            with mock.patch.object(build_world, "decode_card", side_effect=AssertionError("read")):
                with self.assertRaises(SystemExit, msg=bad):
                    build_world.load_cards(self.wdir, {"cards": {bad: {"as": "character"}}}, self.src)

    def test_a_scalar_lorebook_that_is_absolute_or_escaping_is_refused_before_it_is_read(self):
        for bad in (str(self.root / "outside.json"), "../../outside.json"):
            with mock.patch.object(build_world, "load_lorebook", side_effect=AssertionError("read")):
                with self.assertRaises(SystemExit, msg=bad):
                    build_world.load_lorebooks(bad, self.src, self.wdir)

    def test_a_list_lorebook_and_a_local_card_drop_the_worlds_prefix(self):
        lore, report = build_world.load_lorebooks(["worlds/a world/extracted.json"], self.src, self.wdir)
        self.assertEqual((lore, report), ([], ["lorebook worlds/a world/extracted.json: 0 entries"]))
        got = build_world.load_local_card(self.wdir, {"file": "worlds/a world/cards/c.json"})
        self.assertEqual(got["name"], "N")

    def test_a_prefixed_value_is_read_with_the_world_folder_and_any_other_with_the_source_folder(self):
        (self.src / "book.json").write_text(json.dumps({"entries": [{"uid": 1, "comment": "S"}]}), encoding="utf-8")
        (self.wdir / "extracted.json").write_text(json.dumps({"entries": [{"uid": 2, "comment": "W"}]}), encoding="utf-8")
        (self.src / "extracted.json").write_text(json.dumps({"entries": [{"uid": 3, "comment": "X"}]}), encoding="utf-8")
        # a scalar lorebook: the prefix names the world folder; a bare name the source folder
        lore, _ = build_world.load_lorebooks("worlds/a world/extracted.json", self.src, self.wdir)
        self.assertEqual([e["comment"] for e in lore], ["W"])
        lore, _ = build_world.load_lorebooks("book.json", self.src, self.wdir)
        self.assertEqual([e["comment"] for e in lore], ["S"])
        # a list lorebook: the prefixed value is the world folder's file even when the source folder holds the same name
        lore, _ = build_world.load_lorebooks(["worlds/a world/extracted.json"], self.src, self.wdir)
        self.assertEqual([e["comment"] for e in lore], ["W"])
        # a card key: the prefix names the world folder
        with mock.patch.object(build_world, "decode_card", side_effect=lambda p: {"path": p}) as dec:
            got = build_world.load_cards(self.wdir, {"cards": {"worlds/a world/source/c.png": {"as": "character"}}}, self.src)
        self.assertEqual(Path(got["worlds/a world/source/c.png"]["path"]), self.src / "c.png")
        dec.assert_called_once()
        with mock.patch.object(build_world, "decode_card", side_effect=lambda p: {"path": p}):
            got = build_world.load_cards(self.wdir, {"cards": {"c.png": {"as": "character"}}}, self.src)
        self.assertEqual(Path(got["c.png"]["path"]), self.src / "c.png")

    def test_a_local_card_path_that_is_absolute_is_refused(self):
        with self.assertRaises(SystemExit):
            build_world.load_local_card(self.wdir, {"file": str((self.wdir / "cards" / "c.json").resolve())})


class PlainNames(unittest.TestCase):
    """A location slug, variant, menu location and a character id each become part of a stored picture path: refused unless plain."""
    def block(self, **changes):
        b = json.loads(json.dumps(fixture.ART["locations"]))
        for k, v in changes.items():
            b[k] = v
        return b

    def test_a_location_slug_variant_or_menu_location_that_is_not_plain_is_refused(self):
        bad = "../../../other-world/art/locations/tavern"
        entry = {"name": "N", "description": "d"}
        for what, block in (
                ("slug", self.block(entries={bad: entry})),
                ("variant", self.block(variants={"day": {"segments": ["Morning"]}, bad: {"segments": ["Evening"]}})),
                ("menu_location", self.block(menu_location=bad))):
            with self.assertRaises(SystemExit, msg=what) as cm:
                build_world.location_layout(block)
            self.assertIn("plain", str(cm.exception), what)

    def test_the_real_shape_of_a_locations_block_is_still_accepted(self):
        locations, menu, thumb = build_world.location_layout(self.block())
        self.assertEqual(menu, "art/locations/castle_day.png")

    def test_a_character_id_that_is_not_plain_is_refused_where_the_art_settings_are_read(self):
        cfg = {"games": {"g": {"worldName": "W", "main": []}}, "cards": {}}
        for bad in ("../x", "a/../../b", "a b"):
            (self.wdir / "art.json").write_text(json.dumps({"characters": {bad: {}}}), encoding="utf-8")
            with self.assertRaises(SystemExit, msg=bad) as cm:
                build_world.build(self.wdir, "g", cfg, {}, [], [])
            self.assertIn("plain", str(cm.exception), bad)

    def test_a_card_id_that_is_not_plain_is_refused_before_any_path_is_made_from_it(self):
        cfg = {"games": {"g": {"worldName": "W", "main": []}}, "macros": {},
               "cards": {"c.png": {"as": "character", "id": "../x", "name": "N", "role": "r", "color": "c"}}}
        (self.wdir / "art.json").write_text(json.dumps({"characters": {}}), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            build_world.build(self.wdir, "g", cfg, {"c.png": {"name": "N"}}, [], [])
        self.assertIn("plain", str(cm.exception))

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.wdir = Path(t.name) / "world"
        self.wdir.mkdir()


if __name__ == "__main__":
    unittest.main()
