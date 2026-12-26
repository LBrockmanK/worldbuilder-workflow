"""Quick Worlds move, Part 5, fix wave 2: one test (or more) per finding of the second review round (R19.F1 to F18), plus the faults
found on reading the release, collage and picture-list paths again. Every test but two fails on c84e646b for the reason its finding
names. The two exceptions only strengthen weak tests and pass on c84e646b, because the behaviour was already right there: the
tightened archive test (R19.F17) and the changed-source release test (R19.F18, `ReleaseSource`)."""
import copy, json, shutil, tempfile, unittest
from pathlib import Path

import fixture
import shared_layout_fixture as sf
import test_compare_pictures as tcp
import test_release_build as rb
import test_sprite_layout as tsl
from fixture import calendar_config, plant_model_report, with_coupled_fields
from PIL import Image

import build_world, compare_packages as cp, fullbody_build, sprite_layout, style_collage
import world_release as wr

KEYS = list(sprite_layout.STANDARD_19)


class Reader(tsl.Case):
    def test_f3_a_backdrop_lock_is_a_second_locked_chest_picture(self):
        self.world(chest="backdrop")
        self.refused("chest", "neutral", "backdrop")

    def test_f5_the_values_of_each_stage_override_are_checked_by_type(self):
        for stage in ({"phone": {"spriteFraming": False}}, {"mode": 3}, {"spriteShape": ""}, {"phone": "x"}, {"vnReferenceFraming": None}):
            self.world(block_settings={"fullbody": {"stage": stage}})
            with self.assertRaises(SystemExit, msg=str(stage)) as cm:
                sprite_layout.open_world(self.wdir)
            self.assertIn("stage", str(cm.exception))
        self.world(block_settings={"fullbody": {"stage": {"phone": {"spriteFraming": "bust"}, "mode": "portraits"}}})
        sprite_layout.open_world(self.wdir)

    def test_f6_a_supplied_menu_image_and_menu_location_are_validated_as_given(self):
        def change(fn):
            self.world(locations=True)
            data = json.loads((self.s.root / "locations.json").read_text(encoding="utf-8"))
            fn(data)
            (self.s.root / "locations.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                self.layout().art()
            return str(cm.exception)
        for bad in ([], False, 0, "", ["a.png"], "/abs.png", "../x.png"):
            self.assertIn("menu_image", change(lambda d: d.update(menu_image=bad)), repr(bad))
        self.assertIn("nowhere", change(lambda d: d.update(menu_image="key.png", menu_location="nowhere")))
        self.assertIn("menu_location", change(lambda d: d.update(menu_location=[])))

    def test_f12_a_drawn_chest_key_needs_no_full_body_lock(self):
        self.world(chest="both", types=("full", "chest"))
        for k in ("neutral", "happy"):
            self.s.manifest["crops"]["chest"].pop(k)
            self.s.prov["production"][k]["crops"].pop("chest")
        self.s.manifest["drawn"]["chest"].pop("sad")
        self.s.prov["drawn"]["chest"].pop("sad")
        self.s.prov["production"].pop("happy")
        self.s.manifest["keys"].pop("happy")
        self.s.write()
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        del cfg["sprite_layout"]["sprite_type"]
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        sets = self.sets()
        bust = sets[0]["expressions"]
        self.assertIn("/chest/drawn/", bust["happy"])
        self.assertIn("/chest/drawn/", bust["neutral"])
        self.assertNotIn("/drawn/", bust["sad"])
        self.assertEqual(set(sets[0]["expressionPrompts"]), {"sad"})

    def test_f13_empty_per_type_containers_are_not_locked_pictures(self):
        self.world(chest="drawn", types=("full", "chest"))
        self.s.prov["production"].clear()
        self.s.prov["drawn"] = {"chest": {}}
        self.s.manifest.update(keys={}, crops={}, drawn={"chest": {}})
        self.s.write()
        self.assertEqual(self.sets(), [])

    def test_f14_a_manifest_entry_missing_its_full_field_is_refused(self):
        self.world(chest="drawn", types=("full", "chest"))
        self.s.prov["production"].clear()
        self.s.manifest["keys"].clear()
        self.s.write()
        self.s.edit_manifest(lambda m: m["entries"]["happy"].pop("full"), rederive=False)
        self.refused("entries", "happy", "full")

    def test_f15_a_picture_size_that_is_not_a_finite_number_is_refused_by_name(self):
        self.world(sizes={"happy": 0.96})
        self.s.character["sets"]["fullbody"]["picture_sizes"]["happy"] = int("1" + "0" * 400)
        self.s.write()
        self.refused("size", "happy")
        self.world(sizes={"happy": 0.96})
        self.s.edit_prov(lambda p: p["production"]["happy"]["normalisation"].update(picture_size=int("1" + "0" * 400)))
        self.refused("size", "happy")

    def test_f16_sprite_types_is_validated_as_given_and_only_an_absent_setting_defaults(self):
        for bad in (False, "chest", {}, 0):
            self.world()
            self.s.world["sprite_types"] = bad
            self.s.write()
            with self.assertRaises(SystemExit, msg=repr(bad)) as cm:
                sprite_layout.open_world(self.wdir)
            self.assertIn("sprite_types", str(cm.exception))
        self.world()
        del self.s.world["sprite_types"]
        self.s.write()
        self.assertEqual(sprite_layout.open_world(self.wdir).types, ["full"])


class View(unittest.TestCase):
    """The one checked view the release check, the collage and the picture list read."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()          # the tool names resolved paths; a Windows temp path may hold an 8.3 short name
        self.wdir, self.s = sf.make_world(self.root, exprs=KEYS, locations=True, scale={"source": "x", "proposed": 1.0, "corrected": None})

    def doc(self, **more):
        layout = sprite_layout.open_world(self.wdir)
        art = layout.art()
        draft = {"worldName": "W", "worldId": "w", "moods": [], "locations": {}, "calendarConfig": calendar_config(),
                 "stage": fullbody_build.stage_for(art, [("Aa", art["characters"]["aa"])]),
                 "characters": [{"name": "Aa", "lastName": "", "type": "main", "role": "r", "availableFromDay": 1, "appearance": fixture.IDENTITY,
                                 "baseProfile": "p", "image": "", "color": "text-red-300", "cardId": "aa",
                                 "spriteSets": layout.sprite_sets("aa", build_world.STANDARD_EXPRESSIONS, fixture.IDENTITY)}]}
        build_world.fill_locations(self.wdir, art, draft, [])
        draft.update(more)
        return draft

    def refused(self, world, *needles, game=None):
        with self.assertRaises(SystemExit) as cm:
            sprite_layout.checked_view(self.wdir, world, game=game)
        for n in needles:
            self.assertIn(n, str(cm.exception))

    def test_f1_a_card_derived_character_without_a_card_id_is_refused_and_an_authored_extra_is_not(self):
        doc = self.doc()
        for bad in (None, 5, ""):
            w = copy.deepcopy(doc)
            if bad is None:
                del w["characters"][0]["cardId"]
            else:
                w["characters"][0]["cardId"] = bad
            self.refused(w, "Aa", "cardId")
        extra = copy.deepcopy(doc)
        extra["characters"].append({"name": "Extra", "type": "side", "spriteSets": []})
        sprite_layout.checked_view(self.wdir, extra)                     # an authored extra with no sets and no id is legal
        extra["characters"][1]["spriteSets"] = [{"name": "default", "expressions": {"neutral": "art/neutrals/x.png"}}]
        self.refused(extra, "Extra", "sprite")
        w = copy.deepcopy(doc)
        del w["characters"][0]["cardId"]
        w["characters"][0]["spriteSets"] = []
        self.refused(w, "Aa", "cardId", game="g")                       # the game's configured card `aa` lost its id: the association is lost

    def test_f1_the_release_check_and_the_collage_refuse_it_too(self):
        doc = self.doc()
        del doc["characters"][0]["cardId"]
        with self.assertRaises(wr.ReleaseError):
            wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")
        with self.assertRaises(SystemExit):
            style_collage.write_collages(doc, self.wdir, "g")

    def test_extra_a_card_derived_character_with_its_own_image_path_is_refused_and_an_authored_extra_may_keep_one(self):
        doc = self.doc()
        doc["characters"][0]["image"] = "art/legacy.png"
        self.refused(doc, "image", "Aa")
        doc["characters"][0]["image"] = ""
        doc["characters"].append({"name": "Extra", "type": "side", "spriteSets": [], "image": "art/own.png"})
        sprite_layout.checked_view(self.wdir, doc)

    def test_f2_missing_locations_json_is_refused_where_the_document_holds_locations(self):
        doc = self.doc()
        (self.s.root / "locations.json").unlink()
        self.refused(doc, "locations")
        bare = copy.deepcopy(doc)
        bare["locations"] = {}
        bare.pop("mainMenuBackground"); bare.pop("mainMenuBackgroundThumbnail")
        sprite_layout.checked_view(self.wdir, bare)                      # authored with no locations: legal
        with self.assertRaises(wr.ReleaseError):
            wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), doc, "g/world.json")

    def test_f4_the_collage_opens_the_checked_path_as_given(self):
        wdir, s = sf.make_world(self.root, name="w4", folder="worlds/foo/art", exprs=KEYS, locations=True,
                                scale={"source": "x", "proposed": 1.0, "corrected": None})
        layout = sprite_layout.open_world(wdir)
        art = layout.art()
        doc = {"stage": {}, "locations": {}, "characters": [{"name": "Aa", "type": "main", "cardId": "aa", "appearance": fixture.IDENTITY,
                                                         "spriteSets": []}]}
        out = style_collage.write_collages(doc, wdir, "g")
        real = "worlds/foo/art/sprites/aa/fullbody/aa_fullbody_neutral.png"
        self.assertEqual(out["sprite"]["sources"], [real])
        decoy = wdir / "art" / "sprites" / "aa" / "fullbody" / "aa_fullbody_neutral.png"
        decoy.parent.mkdir(parents=True)
        Image.new("RGB", (6, 6), (255, 0, 0)).save(decoy)
        out = style_collage.write_collages(doc, wdir, "g")
        with Image.open(wdir / out["sprite"]["path"]) as im:
            self.assertNotEqual(im.convert("RGB").getpixel((im.width // 2, im.height // 2)), (255, 0, 0))

    def test_f8_the_full_body_fact_comes_from_the_layout_not_the_draft_stage(self):
        doc = self.doc()
        first = style_collage.write_collages(doc, self.wdir, "g")
        self.assertIn("sprite", first)
        no_stage = copy.deepcopy(doc)
        del no_stage["stage"]
        again = style_collage.write_collages(no_stage, self.wdir, "g")
        self.assertIn("sprite", again)
        self.assertTrue((self.wdir / again["sprite"]["path"]).is_file())

    def test_f9_a_missing_or_unreadable_background_is_a_named_refusal(self):
        doc = self.doc()
        pic = self.s.root / "backgrounds" / "castle_day.png"
        pic.write_bytes(b"")
        self.refused(doc, "castle_day.png")
        with self.assertRaises(SystemExit):
            style_collage.write_collages(doc, self.wdir, "g")
        pic.unlink()
        self.refused(doc, "castle_day.png", "missing")

    def test_f10_a_layout_beside_the_game_file_is_refused_by_name(self):
        gdir = self.wdir / "g"
        gdir.mkdir()
        shutil.move(str(self.s.root), str(gdir / "art"))
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        block = cfg.pop("sprite_layout")
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (gdir / "config.json").write_text(json.dumps({"sprite_layout": block}), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:          # the layout settings sit in the world folder: beside a game file they are refused
            sprite_layout.refuse_game_local(self.wdir, gdir)
        self.assertIn("beside the game", str(cm.exception))
        # the refusal opens with the resolved path: a temporary folder in a short form (RUNNER~1 on a hosted Windows runner) resolves to
        # its long form; the whole refusal is compared, so a refusal naming config.json.bak or any other file fails
        expected = (f"{(gdir / 'config.json').resolve()} holds the {sprite_layout.BLOCK!r} block beside the game file: for a world of "
                    f"the shared sprite layout the block (and the sprite folder it names) sits in the world folder's config.json "
                    f"{self.wdir.resolve() / 'config.json'}, so every tool reads one origin. Move the block and the sprite folder to "
                    f"the world folder")
        self.assertEqual(str(cm.exception), expected)

    def test_f11_a_malformed_characters_value_is_a_named_refusal(self):
        for bad in (None, {}, "x", [None], [3]):
            w = copy.deepcopy(self.doc())
            w["characters"] = bad
            self.refused(w, "characters")
            with self.assertRaises(wr.ReleaseError, msg=repr(bad)):
                wr.check_stale(self.wdir, sprite_layout.read_art(self.wdir), w, "g/world.json")
            with self.assertRaises(SystemExit):
                style_collage.write_collages(w, self.wdir, "g")


class Pictures(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = tcp.layout_world(self.root)
        p = tcp.run("build_world.py", "--world", str(self.wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.path = self.wdir / "adv" / "world.json"
        self.world = json.loads(self.path.read_text(encoding="utf-8"))

    def run_pictures(self, game="adv"):
        return tcp.run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", game, "--unconverted")

    def test_f7_a_document_missing_required_structures_is_refused(self):
        for label, change in (("no characters", lambda w: w.pop("characters")),
                              ("a set without expressions", lambda w: w["characters"][0]["spriteSets"][1].pop("expressions")),
                              ("a set without a name", lambda w: w["characters"][0]["spriteSets"][1].pop("name")),
                              ("no spriteSets", lambda w: w["characters"][0].pop("spriteSets")),
                              ("no locations", lambda w: w.pop("locations"))):
            w = copy.deepcopy(self.world)
            change(w)
            self.path.write_text(json.dumps(w), encoding="utf-8")
            p = self.run_pictures()
            self.assertEqual(p.returncode, 1, label + p.stdout)
            self.assertNotIn("Traceback", p.stderr, label)
        self.path.write_text(json.dumps(self.world), encoding="utf-8")
        self.assertEqual(self.run_pictures().returncode, 0)

    def test_f7_the_sprite_folder_is_not_a_game(self):
        p = self.run_pictures("art")
        self.assertEqual(p.returncode, 1)
        self.assertIn("sprite folder", p.stdout + p.stderr)

    def test_the_picture_list_takes_its_paths_from_the_checked_view(self):
        """A built document whose sprite paths are legacy ones lists the layout's checked pictures, and a damaged record refuses."""
        w = copy.deepcopy(self.world)
        for st in w["characters"][0]["spriteSets"]:
            st["expressions"] = {k: "art/legacy.png" for k in st["expressions"]}
        self.path.write_text(json.dumps(w), encoding="utf-8")
        listing = dict(l.split("  ") for l in self.run_pictures().stdout.splitlines())
        self.assertTrue(any(a.endswith("default--full/happy.png") for a in listing))
        self.s.picture("sprites/si/fullbody/si_fullbody_happy.png")
        p = self.run_pictures()
        self.assertEqual(p.returncode, 1)
        self.assertIn("hash", p.stdout + p.stderr)


class Archive(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_f17_the_archive_differs_at_exactly_the_two_full_body_references_with_the_hashes_exchanged(self):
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
        self.assertEqual(old["manifest"], new["manifest"])
        ow, nw = json.loads(old["world"]), json.loads(new["world"])
        diffs = cp.json_differences(ow, nw)
        self.assertEqual(len(diffs), 2, diffs)
        self.assertTrue(all("default--full" in d for d in diffs), diffs)
        full = lambda w: next(s for s in w["characters"][0]["spriteSets"] if s["name"] == "default--full")["expressions"]
        self.assertEqual((full(nw)["happy"], full(nw)["sad"]), (full(ow)["sad"], full(ow)["happy"]))


class ReleaseSource(rb.Base):
    """F18: switching between two complete locked sources leaves an old world file stale."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir, self.s = sf.make_world(self.root, exprs=KEYS, locations=True, chest="both", block_settings={"shipped": {"chest": "cropped"}},
                                          scale={"source": "x", "proposed": 1.0, "corrected": None})
        layout = sprite_layout.open_world(self.wdir)
        art = layout.art()
        chars = [{"name": n, "lastName": "", "type": "main", "role": "r", "availableFromDay": 1, "appearance": "a", "baseProfile": "p",
                  "spriteSets": sset, "image": "", "color": c, "cardId": cid}
                 for n, cid, sset, c in (("Aa", "aa", layout.sprite_sets("aa", build_world.STANDARD_EXPRESSIONS, fixture.IDENTITY), "text-red-300"),
                                         ("Bb", "bb", [], "text-blue-400"), ("Cc", "cc", [], "text-green-300"))]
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

    def test_f18_a_valid_switch_between_two_locked_sources_makes_the_world_file_stale(self):
        self.assertTrue(self.build().is_file())
        cfg = json.loads((self.wdir / "config.json").read_text(encoding="utf-8"))
        cfg["sprite_layout"]["shipped"] = {"chest": "drawn"}
        (self.wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.assertIn("stale", self.refusal())


if __name__ == "__main__":
    unittest.main()
