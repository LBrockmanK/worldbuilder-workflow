"""Quick Worlds move, Part 5, fix wave 3: one test (or more) per accepted finding of the third review round (R20.F1 to F17), and the
Daphne reader rule (a drawn expression may name its drawn neutral's sprite or the roll that neutral's locked edit chain starts from).
Four tests of this module pass on 6400ffb3 and only guard behaviour that was already right: the two command-line refusals of the
collage (R20.F15, `CollageCommandLine`) and the two Daphne tests that say what is still refused (`test_nothing_else_is_accepted`,
`test_a_neutral_without_an_edit_chain_does_not_accept_a_roll`). Every other test fails on 6400ffb3 for the reason its finding names.
R20.F14 changes the game-local origin test in test_sprite_layout_fix2.py to assert the named refusal; R20.F16 and F17 change that
module's docstring and one path expression."""
import copy, contextlib, io, json, shutil, tempfile, unittest
from pathlib import Path

import fixture
import shared_layout_fixture as sf
import test_compare_pictures as tcp
import test_sprite_layout as tsl
import test_sprite_layout_fix2 as fix2

import compare_packages as cp, sprite_layout, style_collage
import world_release as wr

KEYS = list(sprite_layout.STANDARD_19)


class ViewBase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = sf.make_world(self.root, exprs=KEYS, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})

    doc = fix2.View.doc

    def refused(self, world, *needles, game=None):
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.checked_view(self.wdir, world, game=game)
        for n in needles:
            self.assertIn(n, str(cm.exception))

    def cards(self, **change):
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        change["fn"](cfg)
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


class Association(ViewBase):
    """R20.F3 and F6: a game's characters are associated with the cast by the game's configured card identities, never by display name."""

    def test_f3_a_card_derived_character_without_its_id_is_refused_when_the_display_names_differ(self):
        self.cards(fn=lambda c: c["cards"]["Aa.png"].update(name="Stand-in"))     # the game says Stand-in, the sprite record says Aa
        doc = self.doc()
        doc["characters"][0]["name"] = "Stand-in"
        del doc["characters"][0]["cardId"]
        doc["characters"][0]["spriteSets"] = []
        self.refused(doc, "Stand-in", "cardId", game="g")
        with self.assertRaises(wr.ReleaseError):
            wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json", game="g")
        with self.assertRaises(SystemExit):
            style_collage.write_collages(doc, self.wdir, "g")

    def test_f6_an_authored_extra_is_never_matched_by_name(self):
        doc = self.doc()
        doc["characters"].append({"name": "Aa", "type": "side", "spriteSets": []})      # named like a sprite record, with the card present
        sprite_layout.checked_view(self.wdir, doc, game="g")
        self.cards(fn=lambda c: c["cards"]["Aa.png"].update(games=["other"]))           # the card of the sprite record is not in this game
        self.cards(fn=lambda c: c["games"].update(other={"worldName": "O"}))
        doc = self.doc()
        doc["characters"] = [{"name": "Aa", "type": "side", "spriteSets": []}]
        sprite_layout.checked_view(self.wdir, doc, game="g")


class Containers(ViewBase):
    """R20.F4, F5, F9, F10 and F11."""

    def test_f4_a_built_document_without_characters_is_refused_by_the_view_the_release_check_and_the_collage(self):
        doc = self.doc()
        first = style_collage.write_collages(doc, self.wdir, "g")
        self.assertIn("sprite", first)
        before = (self.wdir / first["sprite"]["path"]).read_bytes()
        del doc["characters"]
        self.refused(doc, "characters")
        with self.assertRaises(wr.ReleaseError):
            wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")
        with self.assertRaises(SystemExit):
            style_collage.write_collages(doc, self.wdir, "g")
        self.assertEqual((self.wdir / first["sprite"]["path"]).read_bytes(), before)       # the collage is not removed

    def test_f5_a_lone_menu_thumbnail_counts_as_held_locations(self):
        doc = self.doc()
        (self.s.root / "locations.json").unlink()
        doc["locations"] = {}
        doc.pop("mainMenuBackground")
        self.assertIn("mainMenuBackgroundThumbnail", doc)
        self.refused(doc, "locations")

    def test_f9_a_character_name_that_is_not_a_string_is_a_named_refusal(self):
        for bad in ([], {}, None, 5):
            doc = self.doc()
            doc["characters"].append({"name": bad, "type": "side", "spriteSets": []})
            self.refused(doc, "name")
            with self.assertRaises(wr.ReleaseError, msg=repr(bad)):
                wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")

    def test_f10_a_present_sprite_sets_that_is_not_a_list_is_a_named_refusal(self):
        for bad in (None, {}, "x", 0, False):
            doc = self.doc()
            doc["characters"].append({"name": "Extra", "type": "side", "spriteSets": bad})
            self.refused(doc, "Extra", "spriteSets")
            with self.assertRaises(wr.ReleaseError, msg=repr(bad)):
                wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")

    def test_f11_malformed_location_containers_are_named_refusals_with_or_without_locations_json(self):
        for bad in (None, [None], "x", [3], {"a": 1}):
            doc = self.doc()
            doc["locations"]["Morning"] = bad
            self.refused(doc, "locations")
            with self.assertRaises(wr.ReleaseError, msg=repr(bad)):
                wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")
        for bad in (None, [], "x"):
            doc = self.doc()
            doc["locations"] = bad
            self.refused(doc, "locations")
        doc = self.doc()
        (self.s.root / "locations.json").unlink()
        doc["locations"] = {"Morning": None}
        doc.pop("mainMenuBackground"); doc.pop("mainMenuBackgroundThumbnail")
        self.refused(doc, "locations")
        with self.assertRaises(SystemExit):
            style_collage.write_collages(doc, self.wdir, "g")


class CollageDecode(ViewBase):
    def test_f12_a_truncated_picture_with_an_intact_header_is_a_named_refusal_and_keeps_the_earlier_collage(self):
        doc = self.doc()
        first = style_collage.write_collages(doc, self.wdir, "g")
        kept = (self.wdir / first["background"]["path"]).read_bytes()
        pic = self.s.root / "backgrounds" / "castle_day.png"
        pic.write_bytes(pic.read_bytes()[:33])                     # the signature and the whole IHDR chunk, nothing else
        sprite_layout.checked_view(self.wdir, doc)                  # the reader stays header-only
        with self.assertRaises(SystemExit) as cm:
            style_collage.write_collages(doc, self.wdir, "g")
        self.assertIn("castle_day.png", str(cm.exception))
        self.assertEqual((self.wdir / first["background"]["path"]).read_bytes(), kept)


class Origin(fix2.ReleaseSource):
    """R20.F1, F2 and F14: for a layout world the layout settings sit in the world folder; settings beside a game file are refused by
    name, so verification, packaging, the collage and the picture list share one origin."""
    test_f18_a_valid_switch_between_two_locked_sources_makes_the_world_file_stale = None

    def move_layout_to_game(self):
        gdir = self.wdir / "g"
        shutil.move(str(self.wdir / "art"), str(gdir / "art"))
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        block = cfg.pop("sprite_layout")
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        gcfg = json.loads((gdir / "config.json").read_text(encoding="utf-8"))
        gcfg["sprite_layout"] = block
        (gdir / "config.json").write_text(json.dumps(gcfg), encoding="utf-8")
        return gdir

    def test_f1_a_layout_beside_the_game_file_is_refused_by_the_release_whatever_the_bytes_at_the_world_root(self):
        gdir = self.move_layout_to_game()
        decoy = self.wdir / "art" / "sprites" / "aa" / "fullbody"          # the same relative path at the world root, other bytes
        decoy.mkdir(parents=True)
        for p in (gdir / "art" / "sprites" / "aa" / "fullbody").glob("*.png"):
            sf.Image.new("RGB", (9, 9), (1, 2, 3)).save(decoy / p.name)
        self.assertIn("beside the game", self.refusal())

    def test_f14_the_layout_beside_the_game_file_is_a_named_refusal_in_the_stale_check_too(self):
        gdir = self.move_layout_to_game()
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.refuse_game_local(self.wdir, gdir)
        self.assertIn("beside the game", str(cm.exception))
        self.assertIn("g", str(cm.exception))
        sprite_layout.refuse_game_local(self.wdir, self.wdir)             # the world folder itself is not game-local
        sprite_layout.refuse_game_local(self.wdir, self.wdir / "other")   # a game folder without a config.json is fine


class GameLocalCommands(unittest.TestCase):
    """R20.F2: the collage and the picture list refuse a layout beside the game file by name."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = tcp.layout_world(self.root)
        p = tcp.run("build_world.py", "--world", str(self.wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        gdir = self.wdir / "adv"
        shutil.move(str(self.wdir / "art"), str(gdir / "art"))
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        block = cfg.pop("sprite_layout")
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (gdir / "config.json").write_text(json.dumps({"sprite_layout": block}), encoding="utf-8")

    def test_the_picture_list_refuses_it(self):
        p = tcp.run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", "adv", "--unconverted")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("beside the game", p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_the_collage_refuses_it(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            style_collage.main(["--world", str(self.wdir), "--game", "adv"])
        self.assertIn("beside the game", str(cm.exception))


class CollageCommandLine(unittest.TestCase):
    """R20.F15: the two command-line refusals of the collage, called through `main`."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = tcp.layout_world(self.root)
        p = tcp.run("build_world.py", "--world", str(self.wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            style_collage.main(list(args))

    def test_game_naming_the_sprite_folder_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.main("--world", str(self.wdir), "--game", "art")
        self.assertIn("sprite folder", str(cm.exception))

    def test_a_game_document_that_is_not_text_or_json_is_refused_by_name(self):
        path = self.wdir / "adv" / "world.json"
        for data in (b"\xff\xfe\x00bad", b"{ not json"):
            path.write_bytes(data)
            with self.assertRaises(SystemExit) as cm:
                self.main("--world", str(self.wdir), "--game", "adv")
            self.assertIn("world.json", str(cm.exception))
            self.assertIn("not a valid JSON text file", str(cm.exception))


class PictureShape(unittest.TestCase):
    """R20.F8: the picture list validates the values of each set's `name` and expression names before the view replaces anything."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = tcp.layout_world(self.root)
        p = tcp.run("build_world.py", "--world", str(self.wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.path = self.wdir / "adv" / "world.json"
        self.world = json.loads(self.path.read_text(encoding="utf-8"))

    def run_pictures(self):
        return tcp.run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", "adv", "--unconverted")

    def test_f8_a_set_name_that_is_not_text_and_an_empty_expression_name_are_refused(self):
        for label, change in (("null name", lambda w: w["characters"][0]["spriteSets"][1].update(name=None)),
                              ("number name", lambda w: w["characters"][0]["spriteSets"][1].update(name=3)),
                              ("empty name", lambda w: w["characters"][0]["spriteSets"][1].update(name="")),
                              ("empty expression name", lambda w: w["characters"][0]["spriteSets"][1]["expressions"].update({"": "art/x.png"}))):
            w = copy.deepcopy(self.world)
            change(w)
            self.path.write_text(json.dumps(w), encoding="utf-8")
            p = self.run_pictures()
            self.assertEqual(p.returncode, 1, label + p.stdout)
            self.assertNotIn("Traceback", p.stderr, label)
        self.path.write_text(json.dumps(self.world), encoding="utf-8")
        self.assertEqual(self.run_pictures().returncode, 0)


class Reader(tsl.Case):
    def test_f7_a_mixed_square_set_whose_cropped_expressions_are_all_kept_from_an_earlier_neutral_reads(self):
        self.world(chest="both", types=("full", "chest"))
        for k in ("neutral", "sad"):                                    # drawn only
            self.s.manifest["crops"]["chest"].pop(k)
            self.s.prov["production"][k]["crops"].pop("chest")
        self.s.manifest["drawn"]["chest"].pop("happy")                  # happy: cropped only
        self.s.prov["drawn"]["chest"].pop("happy")
        self.s.replace_neutral(drawn=False, keep=("happy",))            # the only cropped key is kept from an earlier neutral
        self.s.write()
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]["sprite_type"]
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        sets = self.sets()
        self.assertEqual(sets[0]["appearance"], fixture.LOOK)            # the full-body neutral's look
        self.assertEqual(set(sets[0]["expressionPrompts"]), {"happy"})
        self.assertIn("/chest/", sets[0]["expressions"]["happy"])
        self.assertNotIn("/drawn/", sets[0]["expressions"]["happy"])

    def test_f13_a_drawn_container_that_is_not_an_object_is_refused_not_read_as_unfinished(self):
        for bad in (None, True, [1], "x", 0):
            self.world(chest="drawn", types=("full", "chest"))
            self.s.prov["production"].clear()
            self.s.prov["drawn"] = {"chest": bad}
            self.s.manifest.update(keys={}, crops={}, drawn={"chest": {}})
            self.s.write()
            with self.assertRaises(SystemExit, msg=repr(bad)) as cm:
                self.sets()
            self.assertIn("drawn", str(cm.exception))
        self.world(chest="drawn", types=("full", "chest"))              # an empty object is still an unfinished set
        self.s.prov["production"].clear()
        self.s.prov["drawn"] = {"chest": {}}
        self.s.manifest.update(keys={}, crops={}, drawn={"chest": {}})
        self.s.write()
        self.assertEqual(self.sets(), [])


class Daphne(tsl.Case):
    """A drawn expression's record may name, as its neutral, the drawn neutral's sprite or the roll that neutral's locked edit chain
    starts from, and nothing else."""

    def edited_world(self):
        self.world(chest="drawn")
        neutral = self.s.prov["drawn"]["chest"]["neutral"]
        self.pre_roll = "diagnostics/aa/fullbody/aa_fullbody_neutral_candidate_sq-r1.png"
        self.pre_hash = "d" * 64
        neutral["edit_chain"] = [{"file": self.pre_roll, "sha256": self.pre_hash, "check": {"kind": "square", "passed": True}},
                                 {"file": "diagnostics/aa/fullbody/aa_fullbody_neutral_edit.png", "sha256": neutral["sha256"],
                                  "check": {"kind": "square", "passed": True}}]
        self.s.write()

    def name_input(self, key, image, digest):
        self.s.edit_prov(lambda p: p["drawn"]["chest"][key].update(input_images=[image], input_sha256=[digest]))

    def test_an_expression_may_name_the_roll_its_neutral_edit_chain_starts_from(self):
        self.edited_world()
        self.assertEqual(len(self.sets()), 4)                           # naming the neutral's sprite
        self.name_input("sad", self.pre_roll, self.pre_hash)
        self.name_input("happy", self.pre_roll, self.pre_hash)
        self.assertEqual(len(self.sets()), 4)                           # naming the pre-edit roll

    def test_nothing_else_is_accepted(self):
        self.edited_world()
        self.name_input("sad", self.pre_roll, "e" * 64)                 # the roll with another hash
        self.refused("neutral", "sad")
        self.edited_world()
        self.name_input("sad", "diagnostics/aa/fullbody/other_roll.png", self.pre_hash)   # another roll with the chain's hash
        self.refused("neutral", "sad")
        self.edited_world()
        edited = self.s.prov["drawn"]["chest"]["neutral"]["edit_chain"][1]
        self.name_input("sad", edited["file"], edited["sha256"])        # the edited file is not the sprite and not the chain's start
        self.refused("neutral", "sad")

    def test_a_neutral_without_an_edit_chain_does_not_accept_a_roll(self):
        self.world(chest="drawn")
        self.name_input("sad", "diagnostics/aa/fullbody/aa_fullbody_neutral_candidate_sq-r1.png", "d" * 64)
        self.refused("neutral", "sad")


if __name__ == "__main__":
    unittest.main()
