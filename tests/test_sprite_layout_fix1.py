"""Quick Worlds move, Part 5, fix wave 1: one test (or more) per accepted finding of the review round (R18.F1 to F25, minus the
rejected F22 and F24). Each fails on the first Part 5 commit (2591b9b4) for the reason the finding names."""
import contextlib, copy, io, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture
import shared_layout_fixture as sf
import test_compare_pictures as tcp
import test_release_build as rb
import test_sprite_layout as tsl
from fixture import calendar_config, plant_model_report, with_coupled_fields

import build_world, compare_packages as cp, fullbody_build, sprite_layout, style_collage
import world_release as wr

EXPRS = tsl.EXPRS
KEYS = list(sprite_layout.STANDARD_19)


class Reader(tsl.Case):
    # F1
    def test_f1_a_sprite_folder_that_is_or_lies_inside_a_game_folder_is_refused(self):
        for folder in ("g", "g/sub"):
            self.world(folder=folder)
            with self.assertRaises(SystemExit, msg=folder) as cm:
                sprite_layout.open_world(self.wdir)
            self.assertIn("game", str(cm.exception))
            self.assertIn("'g'", str(cm.exception))

    # F3
    def test_f3_damage_to_a_locked_set_is_a_refusal_and_only_an_empty_set_reads_as_unfinished(self):
        self.world()
        self.s.edit_manifest(lambda m: m["keys"].pop("sad"))            # entries follow the indexes
        self.refused("sad", "locked")
        self.world(chest="drawn", types=("full", "chest"))
        self.s.edit_manifest(lambda m: m["drawn"]["chest"].pop("sad"))
        self.refused("sad", "chest")
        self.world()
        (self.s.set_dir / "manifest.json").unlink()                 # provenance still shows locked pictures
        self.refused("manifest.json")
        self.world()
        (self.s.set_dir / "manifest.json").unlink()
        (self.s.set_dir / "provenance.json").unlink()                # nothing locked at all: not drawn yet
        self.assertEqual(self.sets(), [])
        self.world()
        self.s.prov["production"].clear(); self.s.prov["drawn"].clear()
        self.s.manifest.update(keys={}, crops={}, drawn={})
        self.s.write()
        self.assertEqual(self.sets(), [])

    # F4
    def test_f4_a_world_record_without_cast_is_refused_and_an_empty_cast_is_legal(self):
        self.world()
        del self.s.world["cast"]
        self.s.write()
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("cast", str(cm.exception))
        self.s.world["cast"] = []
        self.s.write()
        self.assertEqual(self.layout().art()["characters"], {})
        self.assertEqual(self.sets(), [])

    # F5
    def test_f5_a_misspelled_sprite_type_is_refused(self):
        self.world()
        self.s.world["sprite_types"] = ["full", "chest", "thihg", "ankle"]
        self.s.write()
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("thihg", str(cm.exception))

    # F6
    def test_f6_an_override_for_a_character_outside_the_cast_is_refused(self):
        self.world(chest="backdrop", block_settings={"characters": {"mirra": {"shipped": {"chest": "backdrop"}}}})
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.open_world(self.wdir)
        self.assertIn("mirra", str(cm.exception))
        self.assertIn("cast", str(cm.exception))

    # F8
    def test_f8_a_missing_or_unknown_sizing_is_refused_and_the_link_is_checked_for_every_expression(self):
        for bad in (None, "sideways"):
            self.world()
            self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].update(sizing=bad) if bad else p["production"]["sad"]["normalisation"].pop("sizing"))
            self.refused("sizing", "sad")
        self.world()
        self.s.replace_neutral(keep=("happy",))
        self.s.write()
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].update(neutral={"record": self.s.record("neutral"), "digest": sf.digest(sf.FINAL)}))
        self.s.edit_prov(lambda p: p["production"]["sad"]["normalisation"].pop("sizing"))
        self.refused("sizing", "sad")

    # F9
    def test_f9_a_manifest_whose_entries_block_contradicts_its_indexes_is_refused(self):
        self.world(chest="drawn", types=("full", "chest"))
        self.s.edit_manifest(lambda m: m.pop("entries"), rederive=False)
        self.refused("entries")
        self.world(chest="drawn", types=("full", "chest"))
        self.s.edit_manifest(lambda m: m["entries"]["happy"]["chest"].update(drawn=None), rederive=False)
        self.refused("entries", "happy")
        self.world()
        self.s.edit_manifest(lambda m: m["entries"]["sad"].update(full="aa_fullbody_happy.png"), rederive=False)
        self.refused("entries", "sad")

    # F10
    def test_f10_a_drawn_picture_that_is_not_square_stops_the_build(self):
        self.world(chest="drawn")
        self.assertEqual(len(self.sets()), 4)
        from PIL import Image
        path = self.s.set_dir / "chest" / "drawn" / "aa_fullbody_sad_chest.png"
        Image.new("RGB", (9, 5), (1, 2, 3)).save(path)
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(sha256=sf.sha(path)))
        self.refused("square", "sad")
        path.write_bytes(b"not a png at all, but long enough to hold a header" * 2)
        self.s.edit_prov(lambda p: p["drawn"]["chest"]["sad"].update(sha256=sf.sha(path)))
        self.refused("sad", "PNG")

    # F11
    def test_f11_the_backdrop_colours_are_required_and_must_agree(self):
        shipped = {"shipped": {"chest": "backdrop"}}
        self.world(chest="backdrop", block_settings=shipped)
        self.s.edit_prov(lambda p: p["production"]["happy"]["backdrop"].pop("top_rgb"))
        self.refused("top_rgb", "happy")
        self.world(chest="backdrop", block_settings=shipped)
        del self.s.character["backdrop"]["bottom_rgb"]
        self.s.write()
        self.refused("bottom_rgb")
        self.world(chest="backdrop", block_settings=shipped)
        self.s.edit_prov(lambda p: p["production"]["happy"]["backdrop"].update(top_rgb=[1, 2, 3]))
        self.refused("colours", "happy")
        self.world(chest="backdrop", block_settings=shipped)
        self.s.edit_prov(lambda p: p["production"]["happy"]["backdrop"].update(top_rgb=[1, 2, 300]))
        self.refused("top_rgb", "happy")

    # F12
    def test_f12_a_square_world_ships_the_backdrop_or_cropped_chest_its_settings_name(self):
        for source, folder in (("backdrop", "chest/backdrop"), ("cropped", "chest")):
            self.world(chest="backdrop", block_settings={"shipped": {"chest": source}})
            cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
            del cfg["sprite_layout"]["sprite_type"]
            (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
            sets = self.sets()
            self.assertEqual([s["name"] for s in sets], ["default"])
            self.assertIn(f"/{folder}/aa_fullbody_sad_chest.png", sets[0]["expressions"]["sad"])
            self.assertEqual(sets[0]["appearance"], fixture.LOOK)

    # F13
    def test_f13_with_no_setting_each_key_ships_its_one_locked_picture(self):
        self.world(chest="both")
        self.s.manifest["crops"]["chest"].pop("neutral")
        self.s.prov["production"]["neutral"]["crops"].pop("chest")
        for k in ("happy", "sad"):
            self.s.manifest["drawn"]["chest"].pop(k)
            self.s.prov["drawn"]["chest"].pop(k)
        self.s.write()
        bust = self.sets()[0]["expressions"]
        self.assertIn("/chest/drawn/aa_fullbody_neutral_chest.png", bust["neutral"])
        self.assertIn("/chest/aa_fullbody_happy_chest.png", bust["happy"])
        self.world(chest="both")                     # two locked pictures for one key and no setting
        self.refused("chest", "neutral", "cropped", "drawn")

    # F14
    def test_f14_a_malformed_stage_setting_is_refused_by_name(self):
        for stage in (True, ["mode"], {"bogus": 1}, {"characters": {}}):
            self.world(block_settings={"fullbody": {"stage": stage}})
            with self.assertRaises(SystemExit, msg=str(stage)) as cm:
                sprite_layout.open_world(self.wdir)
            self.assertIn("stage", str(cm.exception))

    # F15
    def test_f15_malformed_location_records_are_named_refusals(self):
        def change(fn):
            self.world(locations=True)
            data = json.loads((self.s.root / "locations.json").read_text(encoding="utf-8"))
            fn(data)
            (self.s.root / "locations.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                self.layout().art()
            return str(cm.exception)
        self.assertIn("description", change(lambda d: d["entries"]["castle"].pop("description")))
        self.assertIn("menu_location", change(lambda d: d.pop("menu_location")))
        self.assertIn("garden", change(lambda d: d["entries"].update(garden=None)))
        self.assertIn("nowhere", change(lambda d: d.update(menu_location="nowhere")))
        self.assertIn("name", change(lambda d: d["entries"]["castle"].pop("name")))

    # F16
    def test_f16_a_record_that_is_not_utf8_is_a_named_refusal(self):
        self.world(locations=True)
        for rel in ("world.json", "characters/aa.json", "locations.json"):
            original = (self.s.root / rel).read_bytes()
            (self.s.root / rel).write_bytes(b"\xff\xfe{ bad" + original)
            with self.assertRaises(SystemExit, msg=rel) as cm:
                self.layout().art()
            self.assertIn(rel.split("/")[-1], str(cm.exception))
            (self.s.root / rel).write_bytes(original)

    # F20
    def test_f20_a_character_record_needs_schema_version_2(self):
        for value in (1, None):
            self.world()
            if value is None:
                del self.s.character["schema_version"]
            else:
                self.s.character["schema_version"] = value
            self.s.write()
            with self.assertRaises(SystemExit) as cm:
                self.layout().art()
            self.assertIn("schema_version", str(cm.exception))

    # F21
    def test_f21_a_scale_must_be_finite_and_in_range(self):
        for text in ("1e999", "10" + "0" * 400, "0", "-1", "11", "NaN"):
            self.world()
            self.s.write()
            path = self.s.root / "characters" / "aa.json"
            rec = json.loads(path.read_text(encoding="utf-8"))
            path.write_text(json.dumps({**rec, "scale": {"source": "x", "proposed": 1.0, "corrected": "@@"}}).replace('"@@"', text),
                            encoding="utf-8")
            with self.assertRaises(SystemExit, msg=text) as cm:
                self.layout().art()
            self.assertIn("scale", str(cm.exception), text)


class Tools(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    # F17
    def test_f17_a_damaged_game_document_is_a_named_refusal(self):
        wdir, s = tcp.layout_world(self.root)
        game = wdir / "adv"
        game.mkdir(exist_ok=True)
        good = {"characters": [{"name": "A", "spriteSets": [{"name": "d", "expressions": {"neutral": "art/x.png"}}]}], "locations": {}}
        for label, payload in (("invalid json", b"{ not json"), ("invalid utf8", b"\xff\xfe\x00bad"), ("null characters", json.dumps({"characters": None}).encode()),
                               ("numeric path", json.dumps({"characters": [{"name": "A", "spriteSets": [{"name": "d", "expressions": {"neutral": 5}}]}]}).encode()),
                               ("null path", json.dumps({"characters": [{"name": "A", "spriteSets": [{"name": "d", "expressions": {"neutral": None}}]}]}).encode()),
                               ("a list", b"[]")):
            (game / "world.json").write_bytes(payload)
            p = tcp.run("compare_packages.py", "pictures", "--world", str(wdir), "--game", "adv", "--unconverted")
            self.assertEqual(p.returncode, 1, label + p.stdout + p.stderr[-300:])
            self.assertNotIn("Traceback", p.stderr, label)

    # F18
    def test_f18_the_default_lists_the_packed_bytes_and_unconverted_lists_the_files(self):
        wdir, s = tcp.layout_world(self.root)
        p = tcp.run("build_world.py", "--world", str(wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        packed = dict(l.split("  ") for l in tcp.run("compare_packages.py", "pictures", "--world", str(wdir), "--game", "adv").stdout.splitlines())
        raw = dict(l.split("  ") for l in tcp.run("compare_packages.py", "pictures", "--world", str(wdir), "--game", "adv", "--unconverted").stdout.splitlines())
        address = next(a for a in raw if a.endswith("default--full/happy.png"))
        self.assertEqual(raw[address], tcp.digest_of(s.set_dir / "si_fullbody_happy.png"))
        out = self.root / "x.webp"
        wr.convert_to_webp(s.set_dir / "si_fullbody_happy.png", out)
        self.assertEqual(packed[address], tcp.digest_of(out))
        self.assertNotEqual(packed[address], raw[address])

    # F19
    def test_f19_collage_discovery_skips_the_sprite_folder(self):
        wdir, s = sf.make_world(self.root, folder="my art")
        with self.assertRaises(SystemExit) as cm:
            style_collage.main(["--world", str(wdir)])
        self.assertIn("no built world.json", str(cm.exception))
        game = wdir / "g"
        game.mkdir()
        (game / "world.json").write_text(json.dumps({"characters": [], "locations": {}}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            style_collage.main(["--world", str(wdir)])
        self.assertNotIn("my art", out.getvalue())

    # F25
    def test_f25_verify_loads_the_art_settings_once(self):
        wdir, s = sf.make_world(self.root, scale={"source": "x", "proposed": 1.0, "corrected": None})
        cfg = {"author": "a", "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
                                        "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}},
               "games": {"g": {"worldName": "Test World", "main": ["aa"]}}, sprite_layout.BLOCK: sf.block()}
        cards = {"Aa.png": {"name": "Aa", "description": "t"}, "Bb.png": {"name": "Bb", "description": "t"}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", EXPRS):
            draft, _ = build_world.build(wdir, "g", cfg, cards, [], [])
        real = build_world.load_art
        with mock.patch.object(build_world, "load_art", side_effect=real) as spy:
            build_world.verify(draft, cfg, cards, [], "g", wdir)
        self.assertEqual(spy.call_count, 1)


class ReleaseAndCollage(unittest.TestCase):
    """F2, F7 and F23: the release and the collage read the checked sets of a layout world."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = sf.make_world(self.root, exprs=KEYS, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})
        self.layout = sprite_layout.open_world(self.wdir)

    def world_file(self, with_sets=True):
        art = self.layout.art()
        sets = self.layout.sprite_sets("aa", build_world.STANDARD_EXPRESSIONS, fixture.IDENTITY) if with_sets else []
        draft = {"worldName": "Test World", "worldId": "test_world", "moods": [], "locations": {},
                 "settingSummary": "Test World is a kingdom where Aa lives, and the rest of this summary is long enough for the platform to start a game.", "calendarConfig": calendar_config(),
                 "stage": fullbody_build.stage_for(art, [("Aa", art["characters"]["aa"])]),
                 "characters": [{"name": "Aa", "lastName": "", "type": "main", "role": "r", "availableFromDay": 1, "appearance": fixture.IDENTITY,
                                 "baseProfile": "p", "spriteSets": sets, "image": "", "color": "text-red-300", "cardId": "aa"}]}
        build_world.fill_locations(self.wdir, art, draft, [])
        return draft

    # F2
    def test_f2_check_stale_reads_the_checked_sets(self):
        art = self.layout.art()
        draft = self.world_file()
        wr.check_stale(self.wdir, art, draft, "g/world.json")
        legacy = copy.deepcopy(draft)
        legacy["characters"][0]["spriteSets"][0]["expressions"]["happy"] = "art/expressions/aa/aa_happy.png"
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.check_stale(self.wdir, art, legacy, "g/world.json")
        self.assertIn("stale", str(cm.exception))
        self.assertIn("aa", str(cm.exception))
        none = self.world_file(with_sets=False)
        with self.assertRaises(wr.ReleaseError):
            wr.check_stale(self.wdir, art, none, "g/world.json")
        self.s.picture("sprites/aa/fullbody/aa_fullbody_sad.png")          # a sprite changed after the draft was made
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.check_stale(self.wdir, art, draft, "g/world.json")
        self.assertIn("hash", str(cm.exception))

    # F7
    def test_f7_the_collage_takes_its_pictures_from_the_checked_sets(self):
        from PIL import Image
        draft = self.world_file()
        legacy = copy.deepcopy(draft)
        Image.new("RGB", (6, 6), (255, 0, 0)).save(self.wdir / "legacy.png")
        for st in legacy["characters"][0]["spriteSets"]:
            st["expressions"] = {k: "legacy.png" for k in st["expressions"]}
        out = style_collage.write_collages(legacy, self.wdir, "g")
        self.assertEqual(out["sprite"]["sources"], ["art/sprites/aa/fullbody/aa_fullbody_neutral.png"])
        self.s.picture("sprites/aa/fullbody/aa_fullbody_neutral.png")
        with self.assertRaises(SystemExit) as cm:
            style_collage.write_collages(legacy, self.wdir, "g")
        self.assertIn("hash", str(cm.exception))

    # F23
    def test_f23_exchanged_records_change_exactly_two_references_in_the_release_archive(self):
        wdir, s = tcp.layout_world(self.root, name="rel")
        authored = json.loads((wdir / "adv" / "authored.json").read_text(encoding="utf-8"))
        authored["settingSummaryAppend"] = "Adventurer is a kingdom where Stand-in lives, and the rest of this summary is long enough for the platform to start a game."
        (wdir / "adv" / "authored.json").write_text(json.dumps(authored), encoding="utf-8")
        def build_archive(folder, tag):
            p = tcp.run("build_world.py", "--world", str(folder), "--game", "adv")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            plant_model_report(folder / "adv")
            (folder / "release.json").write_text(json.dumps(rb.release_settings(contents={"adv": {"world_file": "adv/world.json"}})), encoding="utf-8")
            return wr.build_release(folder, "adv", "packed", tag)
        before = build_archive(wdir, "t1")
        scratch = self.root / "scratch"
        shutil.copytree(wdir, scratch, ignore=shutil.ignore_patterns("exports"))
        sdir = scratch / "art" / "sprites" / "si" / "fullbody"
        prov = json.loads((sdir / "provenance.json").read_text(encoding="utf-8"))
        a, b = prov["production"]["happy"], prov["production"]["sad"]
        for f in ("sprite", "sha256"):
            a[f], b[f] = b[f], a[f]
        (sdir / "provenance.json").write_text(json.dumps(prov), encoding="utf-8")
        man = json.loads((sdir / "manifest.json").read_text(encoding="utf-8"))
        man["keys"]["happy"], man["keys"]["sad"] = man["keys"]["sad"], man["keys"]["happy"]
        man["entries"]["happy"]["full"], man["entries"]["sad"]["full"] = man["entries"]["sad"]["full"], man["entries"]["happy"]["full"]
        (sdir / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        after = build_archive(scratch, "t2")
        old, new = cp.digest_archive(before), cp.digest_archive(after)
        self.assertEqual(old["assets"], new["assets"])
        diffs = cp.json_differences(json.loads(old["world"]), json.loads(new["world"]))
        diffs = [d for d in diffs if "expressions" in d and ("happy" in d or "sad" in d)]
        self.assertEqual(len(diffs), 2, diffs)


class LayoutReleaseBuild(rb.Base):
    """F2: a release build of a layout world that has no old art folders; a stale sprite refuses the build."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir, self.s = sf.make_world(self.root, exprs=KEYS, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})
        layout = sprite_layout.open_world(self.wdir)
        art = layout.art()
        sets = layout.sprite_sets("aa", build_world.STANDARD_EXPRESSIONS, fixture.IDENTITY)
        chars = [{"name": n, "lastName": "", "type": "main", "role": "r", "availableFromDay": 1, "appearance": "a", "baseProfile": "p",
                  "spriteSets": sset, "image": "", "color": c, "cardId": cid}
                 for n, cid, sset, c in (("Aa", "aa", sets, "text-red-300"), ("Bb", "bb", [], "text-blue-400"), ("Cc", "cc", [], "text-green-300"))]
        chars[0]["appearance"] = fixture.IDENTITY
        draft = {"worldName": "Test World", "worldId": "test_world", "moods": [], "locations": {},
                 "settingSummary": "Test World is a kingdom where Aa and Bb live, and the rest of this summary is long enough for the platform to start a game.", "calendarConfig": calendar_config(),
                 "stage": fullbody_build.stage_for(art, [("Aa", art["characters"]["aa"])]), "characters": chars}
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

    def test_f2_the_release_builds_from_sets_the_reader_checked_with_no_old_art_folders(self):
        self.assertFalse((self.wdir / "art" / "neutrals").exists() or (self.wdir / "art" / "expressions").exists())
        path = self.build()
        z, _, world = self.open(path)
        self.assertEqual(len(world["characters"][0]["spriteSets"]), 4)

    def test_f2_a_sprite_changed_after_the_draft_refuses_the_build(self):
        self.s.picture("sprites/aa/fullbody/thigh/aa_fullbody_sad_thigh.png")
        self.assertIn("hash", self.refusal())
        self.assertFalse((self.wdir / "exports").exists())

    def test_f2_a_changed_shipped_source_makes_the_world_file_stale(self):
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        cfg["sprite_layout"]["shipped"] = {"thigh": "drawn"}
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.assertTrue(self.refusal())


if __name__ == "__main__":
    unittest.main()
