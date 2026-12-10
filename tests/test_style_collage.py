"""Seam: the style collage tool. Pictures are made by the tests themselves in a temporary world folder; no real art is read.
The picking rule, the grid of fewer than four, the skip of a game with no stage, the sprite trim and layout, and byte-identical reruns."""
import contextlib, io, json, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on sys.path

from PIL import Image

import style_collage

RED, GREEN, BLUE, YELLOW, CYAN = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255)


def save(path: Path, size, colour, mode="RGB"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, colour).save(path)


def figure(path: Path, canvas, body, colour):
    """A transparent canvas with one opaque rectangle `body` = (left, top, right, bottom)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", canvas, (0, 0, 0, 0))
    im.paste(Image.new("RGBA", (body[2] - body[0], body[3] - body[1]), colour + (255,)), body[:2])
    im.save(path)


def load(path):
    with Image.open(path) as im:
        return im.copy()


def char(name, kind="main", full=None, chest=None):
    sets = [{"name": "default", "description": "", "expressions": {"neutral": chest or f"art/neutrals/{name}.png"}}]
    if full:
        sets.append({"name": "default--full", "description": "", "expressions": {"neutral": full}})
    return {"name": name, "type": kind, "spriteSets": sets}


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name) / "world"
        self.dir.mkdir()

    def world(self, locations, menu=None, characters=(), stage=False, menu_is_location=True):
        """A world file; the menu picture is also listed as a location of a later segment unless `menu_is_location` is false."""
        night = [{"name": "n", "url": "art/locations/night.png"}]
        if menu and menu_is_location:
            night.append({"name": "menu", "url": menu})
        w = {"worldId": "w", "mainMenuBackground": menu, "locations": {"Day": [{"name": n, "url": u} for n, u in locations],
                                                                     "Night": night},
             "characters": list(characters)}
        if stage:
            w["stage"] = {"mode": "full"}
        return w

    def pics(self, *names, size=(300, 300), colours=(RED, GREEN, BLUE, YELLOW, CYAN)):
        for n, c in zip(names, colours):
            save(self.dir / "art" / "locations" / n, size, c)


class Background(Case):
    def test_menu_first_then_distinct_pictures_of_the_first_segment_in_file_order(self):
        self.pics("menu.png", "a.png", "b.png", "c.png", "d.png")
        save(self.dir / "art/locations/night.png", (10, 10), RED)
        locs = [(n, f"art/locations/{n}") for n in ("a.png", "menu.png", "b.png", "a.png", "c.png", "d.png")]
        w = self.world(locs, menu="art/locations/menu.png")
        self.assertEqual(style_collage.background_sources(w, self.dir),
                         ["art/locations/menu.png", "art/locations/a.png", "art/locations/b.png", "art/locations/c.png"])

    def test_only_the_first_segment_is_read_and_a_missing_file_is_skipped(self):
        self.pics("menu.png", "a.png")
        locs = [("gone", "art/locations/gone.png"), ("a", "art/locations/a.png")]
        w = self.world(locs, menu="art/locations/menu.png")
        self.assertEqual(style_collage.background_sources(w, self.dir), ["art/locations/menu.png", "art/locations/a.png"])

    def test_a_menu_picture_that_is_no_location_picture_is_left_out(self):
        self.pics("a.png", "b.png")
        save(self.dir / "menu/title.png", (300, 300), CYAN)
        w = self.world([(n, f"art/locations/{n}") for n in ("a.png", "b.png")], menu="menu/title.png", menu_is_location=False)
        self.assertEqual(style_collage.background_sources(w, self.dir), ["art/locations/a.png", "art/locations/b.png"])

    def test_a_menu_picture_from_a_later_segment_still_comes_first(self):
        self.pics("a.png")
        save(self.dir / "art/locations/night.png", (10, 10), RED)
        w = self.world([("a", "art/locations/a.png")], menu="art/locations/night.png")
        self.assertEqual(style_collage.background_sources(w, self.dir), ["art/locations/night.png", "art/locations/a.png"])

    def test_four_pictures_make_a_two_by_two_grid_of_768_by_512_cells_each_filled(self):
        self.pics("menu.png", "a.png", "b.png", "c.png", size=(400, 400))   # square sources: the cell is filled by cover, not letterboxed
        locs = [(n, f"art/locations/{n}") for n in ("a.png", "b.png", "c.png")]
        w = self.world(locs, menu="art/locations/menu.png")
        out = style_collage.write_collages(w, self.dir, "g")
        im = load(self.dir / "art/style/g-background.png")
        self.assertEqual(im.size, (1536, 1024))
        self.assertEqual(out["background"]["size"], (1536, 1024))
        for (x, y), colour in {(0, 0): RED, (767, 511): RED, (768, 0): GREEN, (1535, 0): GREEN, (0, 512): BLUE,
                               (767, 1023): BLUE, (768, 512): YELLOW, (1535, 1023): YELLOW}.items():
            self.assertEqual(im.getpixel((x, y)), colour, (x, y))

    def test_fewer_than_four_pictures_give_a_smaller_grid_and_none_gives_no_file(self):
        self.pics("menu.png", "a.png", "b.png")
        for n, locs, size in ((3, ["a.png", "b.png"], (2304, 512)), (2, ["a.png"], (1536, 512)), (1, [], (768, 512))):
            with self.subTest(n=n):
                w = self.world([(x, f"art/locations/{x}") for x in locs], menu="art/locations/menu.png")
                style_collage.write_collages(w, self.dir, f"g{n}")
                self.assertEqual(load(self.dir / f"art/style/g{n}-background.png").size, size)
        w = self.world([("x", "art/locations/none.png")], menu="art/locations/none2.png")
        out = style_collage.write_collages(w, self.dir, "empty")
        self.assertNotIn("background", out)
        self.assertFalse((self.dir / "art/style/empty-background.png").exists())


class Sprite(Case):
    def test_the_full_body_neutral_is_picked_over_the_chest_high_one_and_only_main_characters_up_to_six(self):
        chars = [char("a", full="art/crops/a_full.png", chest="art/neutrals/a_chest.png"),
                 char("side", "side", full="art/crops/side_full.png"),
                 char("nofull")]
        chars += [char(n, full=f"art/crops/{n}_full.png") for n in "bcdefgh"]
        for c in chars:
            for s in c["spriteSets"]:
                figure(self.dir / s["expressions"]["neutral"], (50, 100), (10, 10, 40, 90), RED)
        w = self.world([], characters=chars, stage=True)
        self.assertEqual(style_collage.sprite_sources(w, self.dir),
                         [f"art/crops/{n}_full.png" for n in "abcdef"])

    def test_the_sprites_are_trimmed_set_at_1024_high_on_white_with_a_32_pixel_gap(self):
        figure(self.dir / "art/crops/a_full.png", (200, 300), (50, 20, 150, 220), RED)    # opaque 100 x 200 -> 512 x 1024
        figure(self.dir / "art/crops/b_full.png", (200, 300), (0, 0, 100, 100), BLUE)     # opaque 100 x 100 -> 1024 x 1024
        w = self.world([], characters=[char("a", full="art/crops/a_full.png"), char("b", full="art/crops/b_full.png")], stage=True)
        out = style_collage.write_collages(w, self.dir, "g")
        im = load(self.dir / "art/style/g-sprite.png")
        self.assertEqual(im.size, (512 + 32 + 1024, 1024))
        self.assertEqual(out["sprite"]["sources"], ["art/crops/a_full.png", "art/crops/b_full.png"])
        self.assertEqual(im.getpixel((10, 10)), RED)
        self.assertEqual(im.getpixel((511, 1023)), RED)
        self.assertEqual(im.getpixel((520, 500)), (255, 255, 255))     # in the gap
        self.assertEqual(im.getpixel((544, 0)), BLUE)
        self.assertEqual(im.getpixel((1567, 1023)), BLUE)

    def test_a_game_with_no_stage_gets_no_sprite_collage(self):
        figure(self.dir / "art/crops/a_full.png", (50, 100), (0, 0, 50, 100), RED)
        w = self.world([], characters=[char("a", full="art/crops/a_full.png")], stage=False)
        out = style_collage.write_collages(w, self.dir, "g")
        self.assertNotIn("sprite", out)
        self.assertFalse((self.dir / "art/style/g-sprite.png").exists())

    def test_a_stage_game_with_no_full_body_sprite_gets_no_sprite_collage(self):
        w = self.world([], characters=[char("a")], stage=True)
        self.assertNotIn("sprite", style_collage.write_collages(w, self.dir, "g"))


class Determinism(Case):
    def test_a_rerun_gives_the_same_bytes(self):
        self.pics("menu.png", "a.png", size=(333, 211))
        figure(self.dir / "art/crops/a_full.png", (200, 300), (50, 20, 150, 220), RED)
        w = self.world([("a", "art/locations/a.png")], menu="art/locations/menu.png",
                       characters=[char("a", full="art/crops/a_full.png")], stage=True)
        style_collage.write_collages(w, self.dir, "g")
        first = {p.name: p.read_bytes() for p in (self.dir / "art/style").iterdir()}
        self.assertEqual(sorted(first), ["g-background.png", "g-sprite.png"])
        style_collage.write_collages(w, self.dir, "g")
        self.assertEqual(first, {p.name: p.read_bytes() for p in (self.dir / "art/style").iterdir()})

    def test_a_rerun_with_nothing_to_show_removes_the_earlier_collage(self):
        self.pics("menu.png", "a.png")
        figure(self.dir / "art/crops/a_full.png", (200, 300), (50, 20, 150, 220), RED)
        w = self.world([("a", "art/locations/a.png")], menu="art/locations/menu.png",
                       characters=[char("a", full="art/crops/a_full.png")], stage=True)
        style_collage.write_collages(w, self.dir, "g")
        self.assertTrue((self.dir / "art/style/g-background.png").exists())
        self.assertTrue((self.dir / "art/style/g-sprite.png").exists())
        bare = self.world([("x", "art/locations/none.png")], menu="art/locations/none2.png", characters=[char("a")], stage=False)
        self.assertEqual(style_collage.write_collages(bare, self.dir, "g"), {})
        self.assertFalse((self.dir / "art/style/g-background.png").exists())
        self.assertFalse((self.dir / "art/style/g-sprite.png").exists())


class CommandLine(Case):
    """The tool takes a world folder by path: the folder may have any name and sit in any folder."""

    def built_game(self, game="g"):
        self.pics("menu.png", "a.png")
        w = self.world([("a", "art/locations/a.png")], menu="art/locations/menu.png")
        (self.dir / game).mkdir(exist_ok=True)
        (self.dir / game / "world.json").write_text(json.dumps(w), encoding="utf-8")

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            style_collage.main(list(args))
        return out.getvalue()

    def test_a_world_folder_given_by_path_gets_its_collage_in_its_own_style_folder(self):
        self.built_game()
        said = self.run_main("--world", str(self.dir), "--game", "g")
        self.assertTrue((self.dir / "art" / "style" / "g-background.png").is_file())
        self.assertIn("world/g: art/style/g-background.png", said)       # the folder's own name labels the line

    def test_without_a_game_every_built_game_gets_its_collage(self):
        self.built_game("g")
        self.built_game("h")
        self.run_main("--world", str(self.dir))
        self.assertEqual(sorted(p.name for p in (self.dir / "art" / "style").iterdir()), ["g-background.png", "h-background.png"])

    def test_a_folder_with_no_built_world_file_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main("--world", str(self.dir))
        self.assertIn("no built world.json", str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            self.run_main("--world", str(self.dir), "--game", "g")
        self.assertIn("run build_world.py first", str(cm.exception))

    def test_the_world_option_is_required(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            style_collage.main([])


if __name__ == "__main__":
    unittest.main()
