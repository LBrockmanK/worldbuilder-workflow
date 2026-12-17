"""Quick Worlds move, Part 5: the plugin reads the shared sprite tool's layout with a reader of its own (`sprite_layout.py`).

Every sprite folder here is written by tests/shared_layout_fixture.py in the shapes the shared tool's README documents: the
set's manifest and provenance records, the character record and world.json. The reader imports nothing of the shared tool.
The tests cover: the config.json block and the refusal beside an art.json; the sets, look text, expression prompts, stage and
locations the build gets (the same as the old reader gives for the same data); the shipped source of each type and the
per-character override; each pre-ship check, which stops the build; and malformed records, which fail with a clear message and
never a traceback."""
import copy, json, subprocess, sys, tempfile, unittest
from pathlib import Path

import fixture
import shared_layout_fixture as sf

import build_world, fullbody_build, sprite_layout

EXPRS = list(sf.EXPRESSIONS)
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def world(self, block_settings=None, **kw):
        """A fresh world folder (a test may build several); `self.wdir` and `self.s` are the latest."""
        self.count = getattr(self, "count", 0) + 1
        self.wdir, self.s = sf.make_world(self.root, name=f"w{self.count}", block_settings=block_settings, **kw)
        return self.wdir

    def layout(self):
        layout = sprite_layout.open_world(self.wdir)
        self.assertIsNotNone(layout)
        return layout

    def sets(self, identity=None, cid="aa"):
        return self.layout().sprite_sets(cid, EXPRS, identity)

    def refused(self, *needles, identity=None):
        with self.assertRaises(SystemExit) as cm:
            self.sets(identity)
        text = str(cm.exception)
        for n in needles:
            self.assertIn(n, text)
        return text


class Selection(Case):
    def test_a_world_without_the_block_is_read_by_the_old_reader(self):
        self.world()
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]
        self.assertIsNone(sprite_layout.open_world(self.wdir, cfg))
        self.assertIsNone(sprite_layout.open_world(self.root))            # no config.json at all

    def test_a_world_with_the_block_and_an_art_json_is_refused(self):
        self.world(with_art_json=True)
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("art.json", str(cm.exception))
        self.assertIn("sprite_layout", str(cm.exception))

    def test_the_block_is_checked(self):
        self.world()
        base = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        for bad, needle in (({"sprite_type": "full_body"}, "folder"),
                            ({"folder": "art", "bust_source": "crops"}, "bust_source"),
                            ({"folder": "/abs"}, "absolute"),
                            ({"folder": "../out"}, "outside"),
                            ({"folder": "art", "shipped": {"full": "cropped"}}, "full"),
                            ({"folder": "art", "shipped": {"chest": "sideways"}}, "sideways"),
                            ({"folder": "art", "shipped": {"thigh": "backdrop"}}, "backdrop"),
                            ({"folder": "art", "characters": {"aa": {"shipped": {"x": "drawn"}}}}, "x"),
                            ({"folder": "art", "fullbody": {"bust_source": "crops"}}, "bust_source"),
                            ({"folder": "art", "sprite_type": "tall"}, "sprite_type"),
                            ("text", "object")):
            cfg = {**base, "sprite_layout": bad}
            with self.assertRaises(SystemExit, msg=str(bad)) as cm:
                sprite_layout.open_world(self.wdir, cfg)
            self.assertIn(needle, str(cm.exception), str(bad))

    def test_a_sprite_folder_without_world_json_or_with_a_bad_one_is_a_named_refusal(self):
        self.world()
        w = self.s.root / "world.json"
        for text, needle in (("{ not json", "world.json"), ("[]", "object"), (json.dumps({"schema_version": 1}), "schema_version"),
                             (json.dumps({"schema_version": 2, "data_root": "/abs"}), "data_root"),
                             (json.dumps({"schema_version": 2, "cast": "aa"}), "cast"),
                             (json.dumps({"schema_version": 2, "cast": ["../x"]}), "cast")):
            w.write_text(text, encoding="utf-8")
            with self.assertRaises(SystemExit, msg=text) as cm:
                sprite_layout.open_world(self.wdir)
            self.assertIn(needle, str(cm.exception), text)
        w.unlink()
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("world.json", str(cm.exception))

    def test_the_reader_imports_nothing_of_the_shared_tool_and_needs_only_json_and_hashlib(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import sprite_layout; "
                "bad = [m for m in sys.modules if m.split('.')[0] in ('sprite_tool', 'numpy', 'scipy', 'cv2', 'PIL')]; "
                "print(bad); sys.exit(1 if bad else 0)")
        p = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr[-300:])
        source = (SCRIPTS / "sprite_layout.py").read_text(encoding="utf-8")
        self.assertNotIn("sprite_tool", source.replace("shared sprite tool", ""))

    def test_the_expression_list_is_the_builders(self):
        self.assertEqual([k.replace("-", "_") for k in sprite_layout.STANDARD_19], build_world.STANDARD_EXPRESSIONS)


class ArtView(Case):
    def test_the_art_view_gives_the_settings_the_old_art_json_gave(self):
        self.world(scale={"source": "tall", "proposed": 1.05, "corrected": 0.97},
                   block_settings={"fullbody": {"stage": {"spriteShape": "tall"}, "framing_names": {"thigh": "knee"},
                                                "appearance_replacements": {"a": "b"}}})
        art = self.layout().art()
        self.assertEqual(art["sprite_type"], "full_body")
        self.assertTrue(fullbody_build.is_full_body(art))
        self.assertEqual(art["characters"]["aa"]["identity"], fixture.IDENTITY)
        self.assertEqual(fullbody_build.character_scale(art["characters"]["aa"]), 0.97)
        self.assertEqual(art["fullbody"]["framing_names"], {"thigh": "knee"})
        self.assertEqual(fullbody_build.stage_for(art, [("Aa", art["characters"]["aa"])])["spriteShape"], "tall")
        fullbody_build.check_settings(art)            # no bust_source in a layout world: the shipped sources are the setting
        self.assertNotIn("locations", art)

    def test_a_stage_override_outside_the_five_keys_is_refused(self):
        self.world(block_settings={"fullbody": {"stage": {"characters": {}}}})
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("stage", str(cm.exception))

    def test_locations_come_from_locations_json_and_the_pictures_from_the_sprite_folder(self):
        self.world(locations=True)
        art = self.layout().art()
        block = art["locations"]
        self.assertEqual(sorted(block["entries"]), ["castle", "garden"])
        layout, menu, thumb = build_world.location_layout(block)
        self.assertEqual(layout["Morning"][0], {"name": "castle_morning", "url": "art/backgrounds/castle_day.png", "prompt": "A stone castle on a hill."})
        self.assertEqual((menu, thumb), ("art/backgrounds/castle_day.png", "art/backgrounds/menu_thumbnail.png"))
        draft, report = {}, []
        build_world.fill_locations(self.wdir, art, draft, report)
        self.assertEqual(draft["mainMenuBackground"], "art/backgrounds/castle_day.png")
        self.assertEqual(draft["locations"]["Evening"][1]["url"], "art/backgrounds/garden_night.png")

    def test_a_missing_location_picture_is_named(self):
        self.world(locations=True)
        (self.s.root / "backgrounds" / "garden_night.png").unlink()
        with self.assertRaises(SystemExit) as cm:
            build_world.fill_locations(self.wdir, self.layout().art(), {}, [])
        self.assertIn("art/backgrounds/garden_night.png", str(cm.exception))

    def test_a_locations_file_with_a_variant_that_serves_no_segments_is_refused(self):
        self.world(locations=True)
        data = json.loads((self.s.root / "locations.json").read_text(encoding="utf-8"))
        del data["variants"]["night"]["segments"]
        (self.s.root / "locations.json").write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self.layout().art()
        self.assertIn("segments", str(cm.exception))
        (self.s.root / "locations.json").write_text("[1]", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.layout().art()

    def test_read_art_reads_the_block_world_and_the_old_world(self):
        self.world(locations=True)
        art = sprite_layout.read_art(self.wdir, self.wdir / "g")
        self.assertEqual(art["sprite_type"], "full_body")
        self.assertIn("locations", art)
        old = fixture.make_world(self.root, name="old")
        self.assertIn("locations", sprite_layout.read_art(old))
        self.assertEqual(sprite_layout.read_art(self.root / "nowhere"), {})

    def test_the_style_folder_is_inside_the_sprite_folder(self):
        self.world()
        self.assertEqual(self.layout().style_folder, "art/style")
        self.world(folder="world-art/sprites")
        self.assertEqual(self.layout().style_folder, "world-art/sprites/style")


class Sets(Case):
    def test_the_default_set_is_the_chest_set_and_a_version_set_follows_for_each_other_type(self):
        self.world()
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        bust = sets[0]
        self.assertEqual((bust["framing"], "versionOf" in bust), ("bust", False))
        self.assertEqual(list(bust["expressions"]), EXPRS)
        self.assertEqual(bust["expressions"]["happy"], "art/sprites/aa/fullbody/chest/aa_fullbody_happy_chest.png")
        self.assertEqual(bust["baseImage"], bust["expressions"]["neutral"])
        self.assertEqual(bust["appearance"], fixture.LOOK)
        self.assertEqual(bust["expressionPrompts"]["neutral"], fixture.NEUTRAL_ACTING)
        self.assertEqual(bust["expressionPrompts"]["sad"], fixture.acting_for("sad"))      # the stay sentence is not part of it
        for s in sets[1:]:
            self.assertEqual((s["versionOf"], s["appearance"]), ("default", fixture.LOOK))
            self.assertEqual(s["expressionPrompts"], bust["expressionPrompts"])
        self.assertEqual(sets[1]["expressions"]["sad"], "art/sprites/aa/fullbody/thigh/aa_fullbody_sad_thigh.png")
        self.assertEqual(sets[2]["expressions"]["sad"], "art/sprites/aa/fullbody/ankle/aa_fullbody_sad_ankle.png")
        self.assertEqual(sets[3]["expressions"]["sad"], "art/sprites/aa/fullbody/aa_fullbody_sad.png")
        self.assertEqual([s["framing"] for s in sets], ["bust", "thigh", "ankle", "full"])

    def test_the_framing_names_setting_is_used(self):
        self.world(block_settings={"fullbody": {"framing_names": {"thigh": "knee"}}})
        self.assertEqual([s["framing"] for s in self.sets()], ["bust", "knee", "ankle", "full"])

    def test_the_same_data_in_both_layouts_gives_the_same_sets_and_stage(self):
        """One fixture character built both ways: the old reader (art.json, prompt records, normalisation records, crops) and
        the new one (the shared layout's records). Pictures differ by path; everything else must be equal."""
        old_root = self.root / "old"
        old_root.mkdir()
        old = fixture.make_world(old_root, with_locations=False)
        made = fixture.make_full_body_character(old, "aa", EXPRS)
        art_char = {"name": "Aa", "identity": fixture.IDENTITY, "neutral": made["neutral"],
                    "scale": {"source": "tall", "proposed": 1.05, "corrected": 0.97}}
        art = {"sprite_type": "full_body", "characters": {"aa": art_char}, "fullbody": {"bust_source": "crops"}}
        from unittest import mock
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", EXPRS):
            old_sets = build_world.sprite_sets(old, "aa", art_char, art)
        self.world(scale={"source": "tall", "proposed": 1.05, "corrected": 0.97})
        new_sets = self.sets()
        shape = lambda sets: [{k: (sorted(v) if k == "expressions" else v) for k, v in s.items() if k != "baseImage"} for s in sets]
        self.assertEqual(shape(new_sets), shape(old_sets))
        self.assertEqual(fullbody_build.stage_for(self.layout().art(), [("Aa", self.layout().art()["characters"]["aa"])]),
                         fullbody_build.stage_for(art, [("Aa", art_char)]))
        for n in new_sets:                                         # each key has its own picture
            for e in EXPRS:
                self.assertIn(f"_{e}", Path(n["expressions"][e]).name)

    def test_the_game_s_identity_line_is_the_appearance_of_a_drawn_chest_set(self):
        self.world(chest="drawn")
        sets = self.sets(identity="a rewritten line")
        self.assertEqual(sets[0]["appearance"], "a rewritten line")
        self.assertNotIn("expressionPrompts", sets[0])
        self.assertEqual(sets[1]["appearance"], fixture.LOOK)           # the version sets carry the look as drawn

    def test_a_character_that_is_not_in_the_cast_or_has_no_locked_set_has_no_sprite_sets(self):
        self.world()
        self.assertEqual(self.sets(cid="zz"), [])
        (self.s.set_dir / "manifest.json").unlink()
        (self.s.set_dir / "provenance.json").unlink()          # nothing locked: not drawn yet
        self.assertEqual(self.sets(), [])

    def test_a_set_with_locked_pictures_and_an_expression_missing_is_damage_not_unfinished(self):
        self.world()
        self.s.edit_manifest(lambda m: m["keys"].pop("sad"))
        self.refused("sad")

    def test_a_set_with_variants_or_several_sets_is_refused_unless_the_block_names_the_set(self):
        self.world()
        self.s.character["sets"]["second"] = {"outfit": "x", "variants": []}
        self.s.write()
        self.refused("sets", "set")
        self.world(block_settings={"characters": {"aa": {"set": "fullbody"}}})
        self.s.character["sets"]["second"] = {"outfit": "x", "variants": []}
        self.s.write()
        self.assertEqual(len(self.sets()), 4)
        self.world()
        self.s.character["sets"]["fullbody"]["variants"] = ["night"]
        self.s.write()
        self.refused("variants")


class Sources(Case):
    def test_a_type_with_one_locked_source_ships_it_and_a_drawn_chest_is_read_from_the_drawn_folder(self):
        self.world(chest="drawn")
        bust = self.sets()[0]
        self.assertEqual(bust["expressions"]["sad"], "art/sprites/aa/fullbody/chest/drawn/aa_fullbody_sad_chest.png")
        self.assertEqual(bust["appearance"], fixture.IDENTITY)

    def test_with_both_sources_locked_the_setting_picks_one_and_no_setting_is_refused(self):
        self.world(chest="both")
        self.refused("chest", "cropped", "drawn")
        for source, folder in (("cropped", "chest"), ("drawn", "chest/drawn")):
            self.world(chest="both", block_settings={"shipped": {"chest": source}})
            self.assertIn(f"/{folder}/aa_fullbody_sad_chest.png", self.sets()[0]["expressions"]["sad"])

    def test_the_worlds_shipped_sources_setting_is_used_when_the_block_names_none(self):
        self.world(chest="both")
        self.s.world["shipped_sources"] = {"chest": "drawn"}
        self.s.write()
        self.assertIn("/chest/drawn/", self.sets()[0]["expressions"]["sad"])

    def test_a_per_character_override_wins_over_the_world_setting(self):
        self.world(chest="both", block_settings={"shipped": {"chest": "cropped"}, "characters": {"aa": {"shipped": {"chest": "drawn"}}}})
        self.assertIn("/chest/drawn/", self.sets()[0]["expressions"]["sad"])

    def test_the_backdrop_picture_ships_where_the_setting_names_it_and_is_read_from_its_provenance_entry(self):
        self.world(chest="backdrop", block_settings={"characters": {"aa": {"shipped": {"chest": "backdrop"}}}})
        bust = self.sets()[0]
        self.assertEqual(bust["expressions"]["sad"], "art/sprites/aa/fullbody/chest/backdrop/aa_fullbody_sad_chest.png")
        self.assertEqual(bust["appearance"], fixture.LOOK)                 # the backdrop is a cut of the full-body picture
        self.world(chest="backdrop", block_settings={"shipped": {"chest": "cropped"}})        # no backdrop setting: the crop ships
        self.assertEqual(self.sets()[0]["expressions"]["sad"], "art/sprites/aa/fullbody/chest/aa_fullbody_sad_chest.png")

    def test_a_backdrop_that_the_records_do_not_hold_is_refused(self):
        self.world(chest="cropped", block_settings={"shipped": {"chest": "backdrop"}})
        self.refused("backdrop", "neutral")

    def test_a_type_the_world_does_not_ship_is_not_a_set_and_the_chest_type_is_needed(self):
        self.world(types=("full", "chest", "ankle"))
        self.assertEqual([s["name"] for s in self.sets()], ["default", "default--ankle", "default--full"])
        self.world(types=("full", "thigh"))
        self.refused("chest")

    def test_a_square_world_ships_the_default_set_only(self):
        self.world(chest="drawn", types=("full", "chest"))
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]["sprite_type"]
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], ["default"])
        self.assertNotIn("sprite_type", self.layout().art())

    def test_a_square_world_with_drawn_sprites_only_needs_no_full_body_sprite(self):
        self.world(chest="drawn", types=("full", "chest"))
        self.s.prov["production"].clear()
        self.s.manifest["keys"].clear()
        self.s.write()
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]["sprite_type"]
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], ["default"])
        self.assertEqual(list(sets[0]["expressions"]), EXPRS)


class Checks(Case):
    """Each pre-ship check stops the build and names the picture."""


    def drawn_bytes(self, data: bytes, key="sad"):
        """Replace a drawn chest picture's bytes (a file named .png) and keep its provenance hash right."""
        self.world(chest="drawn")
        rel = f"sprites/aa/fullbody/chest/drawn/aa_fullbody_{key}_chest.png"
        (self.s.root / rel).write_bytes(data)
        digest = sf.sha(self.s.root / rel)
        self.s.edit_prov(lambda p: p["drawn"]["chest"][key].update(sha256=digest))

    @staticmethod
    def jpeg(width: int, height: int) -> bytes:
        import io
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (width, height), (200, 120, 40)).save(out, format="JPEG")
        return out.getvalue()

    def test_a_drawn_picture_stored_as_jpeg_in_a_png_file_is_read_by_its_real_format(self):
        self.drawn_bytes(self.jpeg(8, 8))
        self.assertEqual(len(self.sets()), 4)
        self.drawn_bytes(self.jpeg(8, 6))
        self.refused("sad", "8x6", "square")                                  # the size is read, not guessed

    def test_a_jpeg_whose_frame_header_lies_beyond_a_megabyte_is_read(self):
        good = self.jpeg(8, 8)
        comment = b"\xff\xfe\xff\xff" + bytes(65533)                     # a comment segment of the largest size
        self.drawn_bytes(good[:2] + comment * 17 + good[2:])               # the frame header lies 1.1 MB in
        self.assertEqual(len(self.sets()), 4)
        self.drawn_bytes(good[:2] + comment * 17 + self.jpeg(8, 6)[2:])
        self.refused("sad", "8x6", "square")

    def test_a_drawn_picture_with_an_unreadable_header_is_a_named_refusal(self):
        good = self.jpeg(8, 8)
        zeros = bytes(30)
        png_head = b"\x89PNG\r\n\x1a\n"
        for label, data in (("not an image", b"GIF89a" + bytes(40)), ("empty", b""), ("a JPEG cut after its signature", good[:3]),
                            ("a JPEG cut inside its frame header", good[:good.index(b"\xff\xc0") + 6]),
                            ("a JPEG with no frame header", b"\xff\xd8\xff\xd9" + zeros),
                            ("a JPEG whose segment length is wrong", b"\xff\xd8\xff\xe0\x00\x01" + zeros),
                            ("a JPEG with a zero-sized frame", b"\xff\xd8\xff\xc0\x00\x0b\x08\x00\x00\x00\x00\x01\x01\x11\x00"),
                            ("a PNG cut inside its header", png_head + b"\x00\x00\x00\rIHDR\x00\x00")):
            self.drawn_bytes(data)
            with self.subTest(label):
                self.refused("sad", "size cannot be read")

    def test_the_clean_fixture_passes_every_check(self):
        self.world(sizes={"happy": 0.96})
        self.assertEqual(len(self.sets()), 4)

    def test_a_picture_whose_hash_differs_from_its_provenance_record_stops_the_build(self):
        for rel, needle in (("sprites/aa/fullbody/aa_fullbody_sad.png", "sad"),
                            ("sprites/aa/fullbody/thigh/aa_fullbody_sad_thigh.png", "thigh"),
                            ("sprites/aa/fullbody/chest/aa_fullbody_neutral_chest.png", "chest")):
            self.world()
            self.s.picture(rel)
            self.refused("hash", needle)

    def test_a_drawn_and_a_backdrop_picture_are_checked_too(self):
        self.world(chest="drawn")
        self.s.picture("sprites/aa/fullbody/chest/drawn/aa_fullbody_happy_chest.png")
        self.refused("hash", "happy")
        self.world(chest="backdrop", block_settings={"shipped": {"chest": "backdrop"}})
        self.s.picture("sprites/aa/fullbody/chest/backdrop/aa_fullbody_happy_chest.png")
        self.refused("hash", "happy")

    def test_a_backdrop_made_from_another_chest_crop_stops_the_build(self):
        self.world(chest="backdrop", block_settings={"shipped": {"chest": "backdrop"}})
        self.s.edit_prov(lambda p: p["production"]["happy"]["backdrop"].update(source_sha256="f" * 64))
        self.refused("backdrop", "chest crop")

    def test_a_missing_picture_file_is_named(self):
        self.world()
        (self.s.set_dir / "aa_fullbody_sad.png").unlink()
        self.refused("missing", "sad")

    def test_a_manifest_and_a_provenance_record_that_name_different_files_stop_the_build(self):
        self.world()
        self.s.edit_manifest(lambda m: m["keys"].update(sad="aa_fullbody_happy.png"))
        self.refused("manifest", "provenance", "sad")
        self.world()
        self.s.edit_manifest(lambda m: m["crops"]["thigh"].update(sad="thigh/aa_fullbody_happy_thigh.png"))
        self.refused("manifest", "provenance", "sad")
        self.world(chest="drawn")
        self.s.edit_manifest(lambda m: m["drawn"]["chest"].update(sad="chest/drawn/aa_fullbody_happy_chest.png"))
        self.refused("manifest", "provenance", "sad")

    def test_a_normalisation_record_that_names_another_roll_stops_the_build(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].update(roll=self.s.roll("sad", "other")))
        self.refused("roll", "sad")

    def test_an_edited_sprite_is_normalised_from_the_last_file_of_its_edit_chain(self):
        self.world()
        edited = self.s.roll("sad", "edit")[:-len(".png")] + "_edited.png"
        self.s.edit_prov(lambda p: p["production"]["sad"].update(edit_chain=[{"file": self.s.roll("sad")}, {"file": edited}]))
        self.refused("roll", "sad")                                  # the record still names the unedited roll
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].update(roll=edited))
        self.assertEqual(len(self.sets()), 4)

    def test_an_expression_sized_from_a_neutral_that_is_not_the_locked_one_stops_the_build(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"]["neutral"].update(record=self.s.record("neutral", "b")))
        self.refused("neutral", "sad")
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"]["neutral"].update(digest="d" * 64))
        self.refused("neutral", "sad")
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].pop("neutral"))
        self.refused("neutral", "sad")

    def test_a_set_size_changed_after_the_picture_was_locked_stops_the_build(self):
        self.world(sizes={"happy": 0.96})
        self.s.character["sets"]["fullbody"]["picture_sizes"]["happy"] = 0.9                  # the set's size now
        self.s.write()
        self.refused("size", "happy")
        self.world(sizes={"happy": 0.96})
        del self.s.character["sets"]["fullbody"]["picture_sizes"]                              # the set names none now
        self.s.write()
        self.refused("size", "happy")
        self.world()
        self.s.character["sets"]["fullbody"]["picture_sizes"] = {"sad": 1.0}                    # the record carries none
        self.s.write()
        self.refused("size", "sad")
        self.world(sizes={"happy": 0.96})
        self.s.edit_prov(lambda p: p["production"]["happy"]["normalisation"].pop("picture_size"))
        self.refused("size", "happy")

    def test_a_neutral_that_carries_a_size_stops_the_build(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["neutral"]["normalisation"].update(picture_size=0.9))
        self.refused("size", "neutral")


class KeptNeutral(Case):
    """An expression kept from an earlier neutral: the three tests Plan amendment 1 lists for the neutral check."""

    def kept_world(self, drawn=False, **kw):
        self.world(chest="drawn" if drawn else "cropped", **kw)
        self.earlier = self.s.replace_neutral(drawn=drawn, keep=("happy",))
        self.s.write()

    def test_a_key_in_the_map_built_from_its_mapped_earlier_neutral_passes(self):
        self.kept_world()
        self.assertEqual(len(self.sets()), 4)

    def test_the_same_key_built_from_an_unrelated_neutral_stops_the_build(self):
        self.kept_world()
        self.s.edit_prov(lambda p: p["production"]["happy"]["normalisation"]["neutral"].update(record=self.s.record("neutral", "zz")))
        self.refused("neutral", "happy")
        self.kept_world()
        self.s.edit_prov(lambda p: p["production"]["happy"]["normalisation"]["neutral"].update(digest=sf.digest(sf.OTHER_FINAL)))
        self.refused("neutral", "happy")            # the current neutral's measure is not the earlier neutral's

    def test_a_key_outside_the_map_built_from_an_earlier_neutral_stops_the_build(self):
        self.kept_world()
        earlier = {"record": self.s.record("neutral"), "digest": sf.digest(sf.FINAL)}
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].update(neutral=earlier))
        self.refused("neutral", "sad")

    def test_a_map_value_that_names_no_replaced_entry_stops_the_build(self):
        self.kept_world()
        self.s.edit_prov(lambda p: p["production"]["neutral"]["kept_from_earlier_neutral"]["happy"].update(position=3))
        self.refused("happy", "earlier")
        self.kept_world()
        self.s.edit_prov(lambda p: p["production"]["neutral"]["kept_from_earlier_neutral"]["happy"].update(sha256="e" * 64))
        self.refused("happy", "earlier")

    def test_a_kept_roll_is_left_out_of_the_look_comparison(self):
        self.kept_world()
        acting = fixture.acting_for("happy")
        self.s.edit_prov(lambda p: p["production"]["happy"].update(prompt=fixture.prompt_record("an earlier style. a tall woman.", acting, "happy")))
        sets = self.sets()
        self.assertEqual(sets[1]["appearance"], fixture.LOOK)               # sad's look, the neutral's: happy is left out
        self.assertEqual(sets[1]["expressionPrompts"]["happy"], acting)     # its own acting text still ships

    def test_a_drawn_expression_must_name_the_drawn_neutral_among_its_inputs(self):
        self.world(chest="drawn")
        self.assertEqual(len(self.sets()), 4)
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(input_sha256=["9" * 64]))
        self.refused("neutral", "sad")
        self.world(chest="drawn")
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(input_images=[], input_sha256=[]))
        self.refused("neutral", "sad")
        self.world(chest="drawn")
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(input_images=[p["drawn"]["chest"]["happy"]["sprite"]]))
        self.refused("neutral", "sad")

    def test_a_kept_drawn_expression_names_its_earlier_drawn_neutral_and_no_other(self):
        self.kept_world(drawn=True)
        self.assertEqual(len(self.sets()), 4)                                 # happy names the earlier drawn neutral's hash
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["happy"].update(input_sha256=[p["drawn"]["chest"]["neutral"]["sha256"]]))
        self.refused("neutral", "happy")                                      # the current drawn neutral is not its neutral
        self.kept_world(drawn=True)
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(input_sha256=[self.earlier["sha256"]]))
        self.refused("neutral", "sad")                                        # a key outside the map built from the earlier one


class Looks(Case):
    def test_expressions_drawn_with_different_looks_are_refused(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"].update(prompt=fixture.prompt_record("another style. a tall woman.", fixture.acting_for("sad"), "sad")))
        self.refused("different look preamble")

    def evidence_world(self, names_it=True):
        """A Corva-shaped set: `sad` was drawn with another look preamble from an earlier neutral the character record keeps as an
        evidence-only reference, and `sad`'s recorded inputs name that picture (or, with `names_it` false, do not)."""
        self.world()
        picture = "references/earlier_neutral.png"
        self.s.character["references"] = [{"picture": picture, "shows": "the earlier neutral", "for": "evidence only"}]
        self.s.write()
        def change(p):
            e = p["production"]["sad"]
            e["prompt"] = fixture.prompt_record("another style. a tall woman.", fixture.acting_for("sad"), "sad")
            if names_it:
                e["input_images"] = [*e["input_images"], picture]
                e["input_sha256"] = [*e["input_sha256"], "f" * 64]
        self.s.edit_prov(change)

    def test_a_key_whose_inputs_name_an_evidence_only_reference_is_left_out_of_the_look_comparison(self):
        self.evidence_world()
        sets = self.sets()
        self.assertEqual(sets[1]["appearance"], fixture.LOOK)               # the look of the keys drawn without it
        self.assertEqual(sets[1]["expressionPrompts"]["sad"], fixture.acting_for("sad"))

    def test_a_different_look_with_no_evidence_only_input_is_still_refused(self):
        self.evidence_world(names_it=False)
        self.refused("different look preamble")
        self.evidence_world()
        self.s.character["references"][0]["for"] = "all"                  # an ordinary reference is no evidence-only input
        self.s.write()
        self.s.edit_prov(lambda p: p["production"]["sad"].update(prompt=fixture.prompt_record("another style. a tall woman.", fixture.acting_for("sad"), "sad")))
        self.refused("different look preamble")

    NAMES = ["default", "default--thigh", "default--ankle", "default--full"]

    def neutral_roll_world(self, evidence_is_roll=True, data_root=None, spell=(str, str, str), **kw):
        """An Aegis-shaped set: the neutral was drawn in a card style, every expression in the house style from the neutral's own source
        roll, which the character record keeps as an evidence-only reference (or, with `evidence_is_roll` false, another picture).
        `spell` is how the character record, the expressions' inputs and the neutral's source_roll write the roll."""
        self.world(**kw)
        roll = self.s.prov["production"]["neutral"]["source_roll"]
        picture = roll if evidence_is_roll else "references/earlier_neutral.png"
        shown = spell[0](picture) if evidence_is_roll else picture
        inputs = spell[1](picture) if evidence_is_roll else picture
        if data_root is not None:
            self.s.world["data_root"] = data_root
        self.s.character["references"] = [{"picture": shown, "shows": "evidence only", "for": "evidence only"}]
        self.s.write()
        def change(p):
            p["production"]["neutral"]["prompt"] = fixture.prompt_record("card style: glossy. a tall woman", fixture.NEUTRAL_ACTING, "neutral")
            p["production"]["neutral"]["source_roll"] = spell[2](roll)
            for key, e in p["production"].items():
                if key != "neutral":
                    e["input_images"] = [*e["input_images"], inputs]
                    e["input_sha256"] = [*e["input_sha256"], "f" * 64]
        self.s.edit_prov(change)

    def test_the_neutrals_own_roll_as_evidence_does_not_leave_the_expressions_out_of_the_look(self):
        self.neutral_roll_world()
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], self.NAMES)
        self.assertEqual([s["appearance"] for s in sets], [fixture.LOOK] * 4)

    def test_another_evidence_only_picture_still_leaves_the_expressions_out(self):
        self.neutral_roll_world(evidence_is_roll=False)
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], self.NAMES)
        self.assertEqual([s["appearance"] for s in sets], ["card style: glossy. a tall woman"] * 4)

    def test_a_character_with_both_kinds_of_evidence_keeps_the_roll_drawn_one_and_leaves_the_other_out(self):
        self.neutral_roll_world()
        earlier = "references/earlier_neutral.png"
        self.s.character["references"].append({"picture": earlier, "shows": "the earlier neutral", "for": "evidence only"})
        (self.s.root / "characters" / "aa.json").write_text(json.dumps(self.s.character, indent=2), encoding="utf-8")   # the character record only: the provenance edits stay
        def change(p):
            sad = p["production"]["sad"]
            sad["input_images"] = [*sad["input_images"], earlier]
            sad["input_sha256"] = [*sad["input_sha256"], "e" * 64]
            sad["prompt"] = fixture.prompt_record("another style. a tall woman.", fixture.acting_for("sad"), "sad")
        self.s.edit_prov(change)
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], self.NAMES)
        self.assertEqual([s["appearance"] for s in sets], [fixture.LOOK] * 4)          # happy (the roll only) keeps its look; sad is left out
        self.assertEqual(sets[0]["expressionPrompts"]["sad"], fixture.acting_for("sad"))
        prov = json.loads((self.s.set_dir / "provenance.json").read_text(encoding="utf-8"))["production"]
        roll = prov["neutral"]["source_roll"]                                             # the inputs the reader gets are the intended ones
        self.assertIn(roll, prov["happy"]["input_images"])
        self.assertNotIn(earlier, prov["happy"]["input_images"])
        self.assertIn(roll, prov["sad"]["input_images"])
        self.assertIn(earlier, prov["sad"]["input_images"])

    def test_equivalent_spellings_of_the_roll_under_a_data_root_are_the_same_picture(self):
        for spell in ((str, str, str), (lambda r: "./" + r, lambda r: r.replace("/", chr(92)), str),
                      (str, lambda r: "./" + r, lambda r: r.replace("/", chr(92))), (lambda r: r.replace("/", chr(92)), str, lambda r: "./" + r)):
            with self.subTest(spell=[f(".") for f in spell]):
                self.neutral_roll_world(data_root="..", spell=spell)
                sets = self.sets()
                self.assertEqual([s["name"] for s in sets], self.NAMES)
                self.assertEqual([s["appearance"] for s in sets], [fixture.LOOK] * 4)

    def edit_neutral(self):
        """The neutral was edited: its edit chain starts at its roll, and its normalisation record names the chain's last file."""
        roll = self.s.prov["production"]["neutral"]["source_roll"]
        edited = roll[:-len(".png")] + "_edited.png"
        def change(p):
            n = p["production"]["neutral"]
            n["edit_chain"] = [{"file": roll}, {"file": edited}]
            n["normalisation"]["roll"] = edited
        self.s.edit_prov(change)

    def test_a_damaged_source_roll_of_the_neutral_is_refused_not_read_as_another_look(self):
        self.neutral_roll_world()
        self.edit_neutral()
        self.assertEqual(self.sets()[0]["appearance"], fixture.LOOK)                    # the edited neutral's chain starts at the roll
        for label, change in (("no source_roll", lambda n: n.pop("source_roll")),
                              ("another source_roll", lambda n: n.update(source_roll="diagnostics/other_roll.png")),
                              ("a source_roll that is no text", lambda n: n.update(source_roll=5))):
            self.neutral_roll_world()
            self.edit_neutral()
            self.s.edit_prov(lambda p: change(p["production"]["neutral"]))
            with self.subTest(label):
                self.refused("source_roll")
        self.neutral_roll_world()                                                       # an unedited neutral: its normalisation record names the roll
        self.s.edit_prov(lambda p: p["production"]["neutral"]["normalisation"].update(roll="diagnostics/other_roll.png"))
        self.refused("roll")

    def test_the_recorded_input_paths_are_checked_when_the_neutrals_roll_is_the_only_evidence(self):
        for bad in ("../image.png", "/bad.png", ""):
            self.neutral_roll_world()
            self.s.edit_prov(lambda p: p["production"]["happy"].update(input_images=[bad, p["production"]["happy"]["input_images"][-1]]))
            with self.subTest(bad=bad):
                self.refused("input_images")

    def test_a_missing_or_malformed_input_list_is_a_named_refusal_before_the_expression_is_classified(self):
        for world in (self.evidence_world, self.neutral_roll_world):
            for label, bad in (("missing", None), ("not a list", "x.png"), ("a null element", ["references/portrait.png", None]),
                               ("a number", [5]), ("an object", [{}])):
                world()
                def change(p):
                    e = p["production"]["happy"]
                    if bad is None:
                        e.pop("input_images")
                    else:
                        e["input_images"] = bad
                self.s.edit_prov(change)
                with self.subTest(msg=f"{world.__name__} {label}"):
                    self.refused("happy", "input_images")

    def test_every_recorded_input_path_is_checked_in_any_position_and_with_any_evidence(self):
        earlier = "references/earlier_neutral.png"
        for bad in ("../bad.png", "/bad.png", ""):
            def at_end(p, first):
                e = p["production"]["happy"]
                e["input_images"] = [first, bad]
                e["input_sha256"] = ["f" * 64, "f" * 64]
            for label, make, first in (("the neutral's roll first", self.neutral_roll_world, None),
                                       ("earlier evidence first", lambda: self.evidence_world(), earlier),
                                       ("no evidence at all", self.world, "references/portrait.png")):
                make()
                roll = self.s.prov["production"]["neutral"]["source_roll"]
                self.s.edit_prov(lambda p: at_end(p, first or roll))
                with self.subTest(label, bad=bad):
                    self.refused("input_images")

    def test_a_malformed_neutral_roll_path_is_refused_naming_the_neutral_and_the_field(self):
        self.neutral_roll_world()
        self.edit_neutral()
        self.s.edit_prov(lambda p: p["production"]["neutral"].update(source_roll="../image.png"))
        text = self.refused("source_roll")
        self.assertIn("aa neutral", text)
        self.neutral_roll_world()
        self.edit_neutral()
        self.s.edit_prov(lambda p: p["production"]["neutral"]["edit_chain"][0].update(file="/bad.png"))
        text = self.refused("edit chain")
        self.assertIn("aa neutral", text)

    def earlier_world(self):
        """A Corva-shaped set whose every non-neutral expression (happy and sad) was drawn with another look from an earlier neutral the
        character record keeps as evidence only: the neutral's look ships, and losing the record of one input changes it."""
        self.evidence_world()
        picture = "references/earlier_neutral.png"
        def change(p):
            p["production"]["neutral"]["prompt"] = fixture.prompt_record("card style: glossy. a tall woman", fixture.NEUTRAL_ACTING, "neutral")
            e = p["production"]["happy"]
            e["prompt"] = fixture.prompt_record("another style. a tall woman.", fixture.acting_for("happy"), "happy")
            e["input_images"] = [*e["input_images"], picture]
            e["input_sha256"] = [*e["input_sha256"], "f" * 64]
        self.s.edit_prov(change)
        self.earlier_look = "card style: glossy. a tall woman"
        self.assertEqual(self.sets()[0]["appearance"], self.earlier_look)  # both expressions are left out, so the neutral's look ships; losing the record of an input changes that
        return picture

    def test_a_lost_input_is_refused_when_its_hash_is_still_recorded(self):
        self.earlier_world()
        self.s.edit_prov(lambda p: p["production"]["happy"].update(input_images=p["production"]["happy"]["input_images"][:-1]))
        self.refused("happy", "input_sha256")
        self.earlier_world()
        self.s.edit_prov(lambda p: p["production"]["happy"].pop("input_sha256"))               # a record with no hashes at all still passes
        self.assertEqual(self.sets()[0]["appearance"], self.earlier_look)
        self.earlier_world()
        self.s.edit_prov(lambda p: p["production"]["happy"].update(input_sha256="x"))
        self.refused("happy", "input_sha256")

    def test_an_input_path_that_is_not_a_picture_path_is_refused(self):
        for bad in (".", "./.", "./C:/bad.png", "C:/bad.png", "a" + chr(0) + "b"):
            picture = self.earlier_world()
            self.s.edit_prov(lambda p: p["production"]["happy"].update(
                input_images=[i if i != picture else bad for i in p["production"]["happy"]["input_images"]]))
            with self.subTest(bad=bad):
                self.refused("happy", "input_images")

    def test_a_damaged_evidence_only_reference_is_refused_not_dropped(self):
        for label, change in (("no picture", lambda c: c["references"][0].pop("picture")), ("picture is a number", lambda c: c["references"][0].update(picture=5)),
                              ("references is an object", lambda c: c.update(references={"picture": "x"})),
                              ("an empty picture", lambda c: c["references"][0].update(picture="")),
                              ("a parent picture", lambda c: c["references"][0].update(picture="../image.png"))):
            self.earlier_world()
            change(self.s.character)
            (self.s.root / "characters" / "aa.json").write_text(json.dumps(self.s.character, indent=2), encoding="utf-8")
            with self.subTest(label):
                self.refused("aa", "reference")
        self.neutral_roll_world()                                                       # the neutral has a roll: the message still names the reference
        self.s.character["references"][0]["picture"] = "../image.png"
        (self.s.root / "characters" / "aa.json").write_text(json.dumps(self.s.character, indent=2), encoding="utf-8")
        self.refused("evidence-only reference", "aa")

    def test_a_malformed_roll_of_a_shipped_neutral_is_refused_naming_the_neutral_and_the_field(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["neutral"].update(source_roll="../image.png"))
        self.refused("aa neutral", "source_roll")
        self.world()
        self.edit_neutral()
        self.s.edit_prov(lambda p: p["production"]["neutral"]["edit_chain"][-1].update(file="/bad.png"))
        self.refused("aa neutral", "edit chain")

    def test_an_edited_neutrals_source_roll_is_validated_with_no_evidence_references(self):
        for label, change in (("no source_roll", lambda n: n.pop("source_roll")),
                              ("another source_roll", lambda n: n.update(source_roll="diagnostics/other_roll.png"))):
            self.world()
            self.edit_neutral()
            self.s.edit_prov(lambda p: change(p["production"]["neutral"]))
            with self.subTest(label):
                self.refused("source_roll")

    def mixed_square_world(self, **kw):
        """A square world whose neutral is a drawn chest picture and whose other keys are cropped chest pictures, the neutral drawn
        in a card style from the roll the character record keeps as evidence only."""
        self.neutral_roll_world(chest="both", types=("full", "chest"), **kw)
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]["sprite_type"]
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        def prov(p):
            for key, e in p["production"].items():
                e["crops"].pop("chest" if key == "neutral" else "x", None)
            for key in ("happy", "sad"):
                p["drawn"]["chest"].pop(key)
        self.s.edit_prov(prov)
        def manifest(m):
            m["crops"]["chest"].pop("neutral")
            for key in ("happy", "sad"):
                m["drawn"]["chest"].pop(key)
        self.s.edit_manifest(manifest)

    def test_a_mixed_square_set_establishes_the_neutrals_lock_before_the_roll_exception(self):
        self.mixed_square_world()
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], ["default"])
        self.assertEqual(sets[0]["appearance"], fixture.LOOK)
        for label, change in (("no lock", lambda: self.s.edit_manifest(lambda m: m["keys"].pop("neutral"))),
                              ("another roll", lambda: self.s.edit_prov(lambda p: p["production"]["neutral"]["normalisation"].update(roll="diagnostics/other_roll.png"))),
                              ("another hash", lambda: self.s.edit_prov(lambda p: p["production"]["neutral"].update(sha256="9" * 64)))):
            self.mixed_square_world()
            change()
            with self.subTest(label):
                text = self.refused("neutral")
                if label == "no lock":
                    self.assertIn("no locked full-body neutral", text)
                if label == "another roll":
                    self.assertIn("roll", text)
                if label == "another hash":
                    self.assertIn("hash", text)

    def test_the_roll_exception_is_recognised_through_equivalent_spellings_of_the_inputs(self):
        for spell in ((str, lambda r: "./" + r, str), (lambda r: r.replace("/", chr(92)), lambda r: r.replace("/", chr(92)), lambda r: "./" + r)):
            self.mixed_square_world(data_root="..", spell=spell)
            self.assertEqual(self.sets()[0]["appearance"], fixture.LOOK)
            self.mixed_square_world(data_root="..", spell=spell)
            self.s.edit_prov(lambda p: p["production"]["neutral"].update(sha256="9" * 64))
            with self.subTest([f(".") for f in spell]):
                self.assertIn("hash", self.refused("neutral"))              # only a recognised roll reaches the neutral's checks

    def test_a_neutral_in_another_style_ships_the_expressions_look(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["neutral"].update(prompt=fixture.prompt_record("card style: glossy. a tall woman", fixture.NEUTRAL_ACTING, "neutral")))
        for s in self.sets()[1:]:
            self.assertEqual(s["appearance"], fixture.LOOK)

    def test_a_prompt_with_no_subject_line_or_no_prompt_is_refused(self):
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"].update(prompt="Subject: only the one line\n"))
        self.refused("Pose and expression", "sad")
        self.world()
        self.s.edit_prov(lambda p: p["production"]["sad"].pop("prompt"))
        self.refused("prompt", "sad")

    def test_appearance_replacements_reword_the_look(self):
        self.world(block_settings={"fullbody": {"appearance_replacements": {"inked.": "ink:"}}})
        self.assertEqual(self.sets()[1]["appearance"], "ink: a tall woman.")
        self.world(block_settings={"fullbody": {"appearance_replacements": {"": "x"}}})
        self.refused("appearance_replacements")


class Malformed(Case):
    """A missing or malformed field fails with a clear message, never a traceback."""

    def test_each_malformed_record_is_a_named_refusal(self):
        cases = (
            ("provenance is not JSON", lambda s: (s.set_dir / "provenance.json").write_text("{", encoding="utf-8"), "provenance.json"),
            ("manifest is a list", lambda s: (s.set_dir / "manifest.json").write_text("[]", encoding="utf-8"), "manifest.json"),
            ("provenance has no production", lambda s: s.edit_prov(lambda p: p.pop("production")), "production"),
            ("an entry is not an object", lambda s: s.edit_prov(lambda p: p["production"].update(sad="x")), "sad"),
            ("an entry has no sprite", lambda s: s.edit_prov(lambda p: p["production"]["sad"].pop("sprite")), "sprite"),
            ("an entry has no hash", lambda s: s.edit_prov(lambda p: p["production"]["sad"].pop("sha256")), "sha256"),
            ("a hash is not a hash", lambda s: s.edit_prov(lambda p: p["production"]["sad"].update(sha256="xyz")), "sha256"),
            ("no normalisation record", lambda s: s.edit_prov(lambda p: p["production"]["sad"].pop("normalisation")), "normalisation"),
            ("normalisation is text", lambda s: s.edit_prov(lambda p: p["production"]["sad"].update(normalisation="x")), "normalisation"),
            ("no crops block", lambda s: s.edit_prov(lambda p: p["production"]["sad"].pop("crops")), "crops"),
            ("no crop of a shipped type", lambda s: s.edit_prov(lambda p: p["production"]["sad"]["crops"].pop("thigh")), "thigh"),
            ("the manifest lacks the keys block", lambda s: s.edit_manifest(lambda m: m.pop("keys"), rederive=False), "keys"),
            ("the manifest names no crop file", lambda s: s.edit_manifest(lambda m: m["crops"]["thigh"].pop("sad")), "thigh"),
            ("the manifest is for another character", lambda s: s.edit_manifest(lambda m: m.update(character="bb")), "character"),
            ("the provenance is not locked", lambda s: s.edit_prov(lambda p: p.update(status="draft")), "status"),
            ("an absolute sprite path", lambda s: s.edit_prov(lambda p: p["production"]["sad"].update(sprite="/etc/x.png")), "absolute"),
            ("a sprite path that leaves the folder", lambda s: s.edit_prov(lambda p: p["production"]["sad"].update(sprite="../x.png")), "outside"),
            ("a manifest path that leaves the folder", lambda s: s.edit_manifest(lambda m: m["keys"].update(sad="../../x.png")), "outside"),
            ("the character record is missing", lambda s: (s.root / "characters" / "aa.json").unlink(), "characters"),
            ("the character record has no identity", lambda s: (s.character.pop("identity"), s.write()), "identity"),
            ("the character's scale is not an object", lambda s: (s.character.update(scale=3), s.write()), "scale"),
        )
        for label, change, needle in cases:
            self.world()
            change(self.s)
            try:
                if label.startswith("the character's scale"):
                    self.layout().art()
                    self.fail("no refusal: " + label)
                self.sets()
                self.fail("no refusal: " + label)
            except SystemExit as e:
                self.assertIn(needle, str(e), label)

    def test_a_malformed_record_never_escapes_as_a_traceback(self):
        """Break each field of one entry to a wrong type, one at a time: every result is SystemExit or a clean build."""
        for field in ("sprite", "sha256", "normalisation", "crops", "prompt", "source_roll", "input_images", "post_processing"):
            for wrong in (None, 5, [], {}, "text"):
                self.world()
                self.s.edit_prov(lambda p: p["production"]["happy"].update({field: wrong}))
                try:
                    self.sets()
                except SystemExit:
                    pass
        for field in ("record", "digest"):
            for wrong in (None, 5, [], {}):
                self.world()
                self.s.edit_prov(lambda p: p["production"]["happy"]["normalisation"]["neutral"].update({field: wrong}))
                with self.assertRaises(SystemExit):
                    self.sets()


if __name__ == "__main__":
    unittest.main()
