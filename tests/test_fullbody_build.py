"""The build half of full-body mode: the sprite sets, the version sets and the stage block of the world build, read from
files the sprite tool left in the world folder (prompt records, normalisation records, cut pictures, square manifests).
Every fixture is a file written by tests/fixture.py; no drawing code runs and no image library beyond Pillow is needed."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture
from fixture import png

import build_world, fullbody_build

STAGE = {"mode": "stage", "spriteFraming": "full", "spriteShape": "portrait", "vnReferenceFraming": "full",
         "phone": {"spriteFraming": "full"}}
DEFAULT_STAGE = {**STAGE, "spriteShape": "tall"}      # what the build writes when the art settings set no stage override


class Build(unittest.TestCase):
    """sprite sets, version sets and the stage scale, with the existing tiny fixture."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.wdir = fixture.make_world(self.root, with_locations=False)
        self.exprs = ["neutral", "happy", "sad"]
        made = fixture.make_full_body_character(self.wdir, "aa", self.exprs)
        self.rolls, neutral = made["rolls"], made["neutral"]
        self.art_char = {"name": "Aa", "identity": fixture.IDENTITY, "neutral": neutral,
                         "scale": {"source": "tall", "proposed": 1.05, "corrected": 0.97}}
        self.art = {"source_dir": "src", "sprite_type": "full_body", "picked_style": "s",
                    "styles": {"s": {"text": fixture.STYLE_TEXT}}, "characters": {"aa": self.art_char}, "framing": "f",
                    "fullbody": {"bust_source": "crops"}}
        self.drawn = {e: (fixture.LOOK, fixture.acting_for(e)) for e in self.exprs}

    def record(self, e):
        return (self.wdir / self.rolls[e].split("worlds/w/", 1)[1]).with_suffix(".prompt.txt")

    def sidecar_path(self, e):
        return self.wdir / "art" / "normalised" / "aa" / f"aa_{e}_norm.json"

    def read_sidecar(self, e):
        return json.loads(self.sidecar_path(e).read_text(encoding="utf-8"))

    def write_sidecar(self, e, side):
        self.sidecar_path(e).write_text(json.dumps(side), encoding="utf-8")

    def sets(self, art=None):
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            return build_world.sprite_sets(self.wdir, "aa", self.art_char, art or self.art)

    def test_default_set_is_unchanged_and_version_sets_follow(self):
        sets = self.sets()
        self.assertEqual(len(self.sets({k: v for k, v in self.art.items() if k != "sprite_type"})), 1)
        bust = sets[0]
        self.assertEqual((bust["name"], bust["framing"], "versionOf" in bust), ("default", "bust", False))
        self.assertEqual(bust["appearance"], sets[1]["appearance"])
        self.assertEqual(bust["expressionPrompts"], sets[1]["expressionPrompts"])
        self.assertEqual(bust["expressions"]["happy"], "art/crops/aa/aa_happy_chest.png")      # never the raw roll
        self.assertEqual(bust["baseImage"], bust["expressions"]["neutral"])
        self.assertEqual(set(bust["expressions"]), set(self.exprs))
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        for s in sets[1:]:
            self.assertEqual(s["versionOf"], "default")
            self.assertIn(s["framing"], ("thigh", "ankle", "full"))
            self.assertEqual(s["appearance"], fixture.LOOK)
            self.assertEqual(set(s["expressionPrompts"]), set(self.exprs))
            self.assertEqual(s["expressionPrompts"]["neutral"], fixture.NEUTRAL_ACTING)
            self.assertTrue(s["expressions"]["happy"].endswith("_happy_" + {"thigh": "thigh", "ankle": "ankle", "full": "full"}[s["framing"]] + ".png"))
        self.assertFalse(any("chest" in s["name"] for s in sets[1:]))

    def test_build_fields_equal_the_parts_the_prompt_was_drawn_from(self):
        look, acting = self.drawn["sad"]
        s = self.sets()[1]
        self.assertEqual((s["appearance"], s["expressionPrompts"]["sad"]), (look, acting))

    def test_changing_the_configuration_after_drawing_does_not_change_the_built_fields(self):
        before = self.sets()
        self.art["styles"]["s"]["text"] = "a completely different style."
        self.art_char["identity"] = "now in a red dress"
        self.art_char["expression_face"] = {"happy": "a different smile"}
        after = self.sets()
        self.assertEqual(before, after)
        self.assertEqual(after[1]["appearance"], self.drawn["neutral"][0])
        self.assertEqual(after[1]["expressionPrompts"]["happy"], self.drawn["happy"][1])
        self.assertNotIn("completely different", after[1]["appearance"])

    def test_the_stored_paths_may_be_plain_relative_paths(self):
        # the records and the manifest name their pictures with the legacy `worlds/<name>/` prefix; a world that stores
        # plain relative paths builds the same sets
        prefixed = self.sets()
        strip = lambda text: text.replace("worlds/w/", "")
        for e in self.exprs:
            self.write_sidecar(e, json.loads(strip(json.dumps(self.read_sidecar(e)))))
        mpath = self.wdir / "art" / "expressions" / "aa" / "manifest.json"
        mpath.write_text(strip(mpath.read_text(encoding="utf-8")), encoding="utf-8")
        self.art_char["neutral"] = strip(self.art_char["neutral"])
        self.assertEqual(self.sets(), prefixed)

    def test_a_world_folder_under_any_name_builds(self):
        elsewhere = self.root / "somewhere else"
        self.wdir.rename(elsewhere)
        self.wdir = elsewhere
        # the stored paths still say worlds/w/...: the prefix is dropped, whatever the folder is called
        self.assertEqual(len(self.sets()), 4)

    def test_a_neutral_drawn_in_a_worded_style_matches_expressions_drawn_without_it(self):
        # a neutral drawn in a style with words (e.g. from the card art) while the expressions carry the bare identity
        for e in ("happy", "sad"):
            p = self.record(e)
            p.write_text(p.read_text(encoding="utf-8").replace("Subject: inked. ", "Subject: "), encoding="utf-8")
        s = self.sets()[1]
        self.assertEqual(s["appearance"], self.drawn["neutral"][0].removeprefix("inked. "))

    def rewrite_subject(self, e, subject):
        f = self.record(e)
        lines = [("Subject: " + subject) if l.startswith("Subject: ") else l
                 for l in f.read_text(encoding="utf-8").splitlines()]
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_a_neutral_in_another_style_ships_the_expressions_look(self):
        # a card-style neutral is kept, and the expressions' look ships
        self.rewrite_subject("neutral", "the source card art: glossy. a tall woman")
        for s in self.sets()[1:]:
            self.assertEqual(s["appearance"], self.drawn["sad"][0])

    def test_expressions_drawn_with_different_looks_are_refused(self):
        self.rewrite_subject("sad", "another style. a tall woman")
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("different look preamble", str(cm.exception))

    def test_a_set_with_no_prompt_record_is_refused(self):
        self.record("sad").unlink()
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("prompt record", str(cm.exception))

    def test_a_prompt_record_without_its_two_lines_is_refused(self):
        self.record("sad").write_text("Subject: only the one line\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("Pose and expression", str(cm.exception))

    def redraw_sad_with_another_look(self):
        acting = fixture.acting_for("sad")
        self.record("sad").write_text(fixture.prompt_record("an earlier style. a tall woman.", acting, "sad"), encoding="utf-8")
        return acting

    def test_a_kept_roll_is_left_out_of_the_look_comparison(self):
        acting = self.redraw_sad_with_another_look()
        self.art_char["kept_from_earlier_neutral"] = {
            "sad": {"file": "aa_sad_a-r1.png", "neutral": "worlds/w/art/neutrals/aa/aa_earlier.png"}}
        s = self.sets()[1]
        self.assertEqual(s["appearance"], self.drawn["neutral"][0])        # still the neutral's look preamble
        self.assertEqual(s["expressionPrompts"]["sad"], acting)            # the kept roll's own acting text

    def test_a_differing_look_on_a_roll_the_map_does_not_name_is_refused(self):
        self.redraw_sad_with_another_look()
        self.art_char["kept_from_earlier_neutral"] = {"sad": {"file": "aa_sad_a-r2.png", "neutral": "n.png"}}
        with self.assertRaises(SystemExit) as cm:                           # another roll of the same expression named
            self.sets()
        self.assertIn("different look preamble", str(cm.exception))

    def test_a_roll_the_map_does_not_name_is_still_compared(self):
        # another expression named: sad is not left out, so its look is the one compared and shipped (the expressions'
        # look ships, never the neutral's when they differ)
        self.redraw_sad_with_another_look()
        self.art_char["kept_from_earlier_neutral"] = {"happy": {"file": "aa_happy_a-r1.png", "neutral": "n.png"}}
        s = self.sets()[1]
        self.assertNotEqual(s["appearance"], self.drawn["neutral"][0])
        self.assertTrue(s["appearance"].startswith("an earlier style."))

    def test_the_head_record_never_blocks_a_build(self):
        # the record is advisory now, whatever it says
        for status in ("recorded", "unmeasured", "fail", None):
            side = self.read_sidecar("happy")
            side["head_check"] = {"status": status}
            self.write_sidecar("happy", side)
            self.assertEqual(len(self.sets()), 4, status)

    def test_a_crop_set_made_from_another_roll_is_refused(self):
        side = self.read_sidecar("sad")
        side["roll"] = "worlds/w/art/expressions/aa/aa_sad_a-r2.png"
        self.write_sidecar("sad", side)
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("accepted", str(cm.exception))
        self.sidecar_path("sad").unlink()
        with self.assertRaises(SystemExit):
            self.sets()

    def test_a_record_that_names_an_absolute_roll_or_one_outside_the_folder_is_refused(self):
        for bad in (str(self.root / "elsewhere.png"), "../elsewhere.png"):
            side = self.read_sidecar("sad")
            side["roll"] = bad
            self.write_sidecar("sad", side)
            with self.assertRaises(SystemExit, msg=bad) as cm:
                self.sets()
            self.assertIn("sad", str(cm.exception))

    def test_a_sidecar_whose_size_differs_from_the_settings_is_refused_and_one_that_matches_is_accepted(self):
        def settings(sizes):
            chars = {"aa": {**self.art_char, "sizes": sizes}}
            (self.wdir / "art.json").write_text(json.dumps({**self.art, "characters": chars}), encoding="utf-8")
        settings({})
        self.assertEqual(len(self.sets()), 4)                               # no size in either: 1.0 and 1.0
        settings({"happy": 0.969})                                          # the settings changed after the post-processing
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("aa happy", str(cm.exception))
        self.assertIn("0.969", str(cm.exception))
        side = self.read_sidecar("happy")
        side["size"] = 0.969
        self.write_sidecar("happy", side)
        self.assertEqual(len(self.sets()), 4)                               # the recorded size matches the settings
        del side["size"]                                                    # an older record without a size counts as 1.0
        self.write_sidecar("happy", side)
        with self.assertRaises(SystemExit):
            self.sets()

    def test_an_expression_normalised_to_another_neutral_than_the_one_built_with_is_refused(self):
        side = self.read_sidecar("happy")
        side["neutral"]["sidecar"] = "worlds/w/art/normalised/aa/aa_neutral_norm_alt.json"
        self.write_sidecar("happy", side)
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("normalised to the neutral", str(cm.exception))

    def test_a_neutral_whose_measure_changed_after_the_expression_was_normalised_is_refused(self):
        neutral = self.read_sidecar("neutral")
        neutral["final"]["head_top_row"] += 7
        self.write_sidecar("neutral", neutral)
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("changed", str(cm.exception))

    def test_an_expression_record_that_names_no_neutral_is_refused(self):
        side = self.read_sidecar("happy")
        del side["neutral"]
        self.write_sidecar("happy", side)
        with self.assertRaises(SystemExit) as cm:
            self.sets()
        self.assertIn("does not name the neutral", str(cm.exception))

    def test_missing_crop_is_an_error(self):
        (self.wdir / "art" / "crops" / "aa" / "aa_happy_ankle.png").unlink()
        with self.assertRaises(SystemExit):
            self.sets()

    def test_framing_names_come_from_the_world(self):
        art = {**self.art, "fullbody": {**self.art["fullbody"], "framing_names": {"thigh": "waist"}}}
        self.assertEqual([s.get("framing") for s in self.sets(art)], ["bust", "waist", "ankle", "full"])

    def test_a_full_body_world_without_bust_source_is_an_error(self):
        for fb in ({}, {"bust_source": "rolls"}):
            with self.assertRaises(SystemExit) as cm:
                self.sets({**self.art, "fullbody": fb})
            self.assertIn("bust_source", str(cm.exception))

    def test_a_missing_chest_crop_is_an_error_not_a_fall_back_to_the_rolls(self):
        (self.wdir / "art" / "crops" / "aa" / "aa_happy_chest.png").unlink()
        with self.assertRaises(SystemExit):
            self.sets()

    def _square_manifest(self, drop=None):
        sq = self.wdir / "art" / "square" / "aa"
        png(sq / "aa_neutral.png", size=(6, 6))
        files = {}
        for e in self.exprs[1:]:
            if e != drop:
                png(sq / f"aa_{e}.png", size=(6, 6))
                files[e] = {"file": f"aa_{e}.png"}
        (sq / "manifest.json").write_text(json.dumps({"neutral": "worlds/w/art/square/aa/aa_neutral.png",
                                                      "expressions": files}), encoding="utf-8")
        return {**self.art, "fullbody": {"bust_source": "square"},
                "characters": {"aa": {**self.art_char, "square_manifest": "worlds/w/art/square/aa/manifest.json"}}}

    def test_square_bust_source_uses_the_square_pictures_and_the_identity(self):
        art = self._square_manifest()
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            sets = build_world.sprite_sets(self.wdir, "aa", art["characters"]["aa"], art)
        bust = sets[0]
        self.assertEqual((bust["framing"], bust["appearance"]), ("bust", fixture.IDENTITY))
        self.assertEqual(bust["expressions"]["happy"], "art/square/aa/aa_happy.png")
        self.assertEqual(bust["baseImage"], "art/square/aa/aa_neutral.png")
        self.assertNotIn("expressionPrompts", bust)
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])

    def test_square_bust_source_needs_a_complete_manifest_of_its_own(self):
        art = self._square_manifest(drop="sad")
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs), self.assertRaises(SystemExit):
            build_world.sprite_sets(self.wdir, "aa", art["characters"]["aa"], art)

    def _no_manifest(self, backdrop=None, files=True):
        """A bust_source 'square' world whose character has no square_manifest: its chest-up crops stand in."""
        char = {**self.art_char, "backdrop": {"top": "pink", "bottom": "cream", "top_rgb": [250, 222, 226],
                                              "bottom_rgb": [254, 248, 234], **(backdrop or {})}}
        char = {k: v for k, v in char.items() if v is not None}
        if backdrop:
            char["backdrop"] = {k: v for k, v in char["backdrop"].items() if v is not None}
        art = {**self.art, "fullbody": {"bust_source": "square"}, "characters": {"aa": char}}
        if files:
            for e in self.exprs:
                png(self.wdir / "art" / "crops" / "aa" / f"aa_{e}_chest_backdrop.png", size=(6, 6))
        return art, char

    def test_square_bust_source_without_a_manifest_uses_the_backdrop_chest_up_crops(self):
        art, char = self._no_manifest()
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            sets = build_world.sprite_sets(self.wdir, "aa", char, art)
        bust = sets[0]
        self.assertEqual((bust["name"], bust["framing"]), ("default", "bust"))
        self.assertEqual(bust["expressions"]["happy"], "art/crops/aa/aa_happy_chest_backdrop.png")   # never the transparent crop
        self.assertEqual(bust["baseImage"], "art/crops/aa/aa_neutral_chest_backdrop.png")
        self.assertEqual(bust["appearance"], sets[1]["appearance"])             # the version sets' appearance, not the identity
        self.assertEqual(bust["expressionPrompts"], sets[1]["expressionPrompts"])
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])

    def test_square_bust_source_without_a_manifest_needs_both_backdrop_colours(self):
        art, char = self._no_manifest(files=False)          # the backdrop pictures are not written yet
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs), self.assertRaises(SystemExit) as cm:
            build_world.sprite_sets(self.wdir, "aa", char, art)
        self.assertIn("chest_backdrop", str(cm.exception))
        for gone in ("top_rgb", "bottom_rgb"):
            art, char = self._no_manifest(backdrop={gone: None})
            with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs), self.assertRaises(SystemExit) as cm:
                build_world.sprite_sets(self.wdir, "aa", char, art)
            self.assertIn(gone, str(cm.exception))

    def test_a_manifest_still_wins_over_the_backdrop_crops(self):
        art = self._square_manifest()
        for e in self.exprs:
            png(self.wdir / "art" / "crops" / "aa" / f"aa_{e}_chest_backdrop.png", size=(6, 6))
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            sets = build_world.sprite_sets(self.wdir, "aa", art["characters"]["aa"], art)
        self.assertEqual(sets[0]["expressions"]["happy"], "art/square/aa/aa_happy.png")

    def test_a_square_manifest_that_names_an_absolute_neutral_or_one_outside_the_folder_is_refused(self):
        art = self._square_manifest()
        mpath = self.wdir / "art" / "square" / "aa" / "manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        for bad in (str(self.root / "elsewhere.png"), "../elsewhere.png"):
            m["neutral"] = bad
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs), self.assertRaises(SystemExit, msg=bad) as cm:
                build_world.sprite_sets(self.wdir, "aa", art["characters"]["aa"], art)
            self.assertIn("neutral", str(cm.exception))

    def _edit_manifest(self, folder, **changes):
        mpath = self.wdir / "art" / folder / "aa" / "manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["expressions"]["happy"]["file"] = changes["happy"]
        mpath.write_text(json.dumps(m), encoding="utf-8")

    def test_an_expression_path_outside_the_folder_is_refused_in_both_manifests_and_never_opened_or_written(self):
        png(self.root / "elsewhere.png", size=(6, 6))
        png(self.root / "worlds" / "elsewhere.png", size=(6, 6))
        art = self._square_manifest()
        flat = {k: v for k, v in self.art.items() if k != "sprite_type"}
        originals = {f: (self.wdir / "art" / f / "aa" / "manifest.json").read_text(encoding="utf-8") for f in ("square", "expressions")}
        for bad in (str(self.root / "elsewhere.png"), "../../../../elsewhere.png"):
            for folder, kind, message in (("square", art, "the square manifest's picture"), ("expressions", flat, "the manifest's picture")):
                for f, text in originals.items():     # each case starts from both manifests as built: an earlier edit never stands in
                    (self.wdir / "art" / f / "aa" / "manifest.json").write_text(text, encoding="utf-8")
                self._edit_manifest(folder, happy=bad)
                with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs), \
                        mock.patch("PIL.Image.open", side_effect=AssertionError("opened")):
                    with self.assertRaises(SystemExit, msg=f"{folder} {bad}") as cm:
                        build_world.sprite_sets(self.wdir, "aa", kind["characters"]["aa"], kind)
                self.assertIn(message, str(cm.exception), f"{folder} {bad}")
                self.assertNotIn("AssertionError", str(cm.exception))

    def test_a_manifest_folder_that_resolves_outside_the_world_folder_is_a_named_refusal(self):
        wdir, other = self.root / "w", self.root / "other"
        wdir.mkdir(exist_ok=True)
        other.mkdir()
        with self.assertRaises(SystemExit) as cm:       # not a bare ValueError from relative_to
            fullbody_build.manifest_file(wdir, other, "a.png", "aa happy: the manifest's picture")
        self.assertIn("aa happy: the manifest's picture", str(cm.exception))
        self.assertIn("outside the world folder", str(cm.exception))

    def test_an_expression_path_inside_the_folder_is_still_built(self):
        art = self._square_manifest()
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            sets = build_world.sprite_sets(self.wdir, "aa", art["characters"]["aa"], art)
        self.assertEqual(sets[0]["expressions"]["sad"], "art/square/aa/aa_sad.png")

    def test_appearance_replacements_reword_the_built_appearance_only(self):
        for e in self.exprs:
            f = self.record(e)
            f.write_text(f.read_text(encoding="utf-8").replace("inked.", "inked of the Viralys cast:"), encoding="utf-8")
        plain = self.sets()
        self.assertIn("Viralys", plain[1]["appearance"])
        art = {**self.art, "fullbody": {**self.art["fullbody"], "appearance_replacements": {" of the Viralys cast:": ":"}}}
        sets = self.sets(art)
        for s in sets:
            self.assertNotIn("Viralys", s["appearance"])
            self.assertIn("inked:", s["appearance"])
        self.assertEqual(sets[1]["expressionPrompts"], plain[1]["expressionPrompts"])
        self.assertIn("Viralys", self.record("neutral").read_text(encoding="utf-8"))
        again = self.sets({**self.art, "fullbody": dict(self.art["fullbody"])})    # no setting: unchanged
        self.assertEqual(again, plain)

    def test_a_bad_appearance_replacements_setting_is_refused(self):
        for bad in ([], {"": "x"}, {"a": 3}):
            with self.assertRaises(SystemExit):
                self.sets({**self.art, "fullbody": {**self.art["fullbody"], "appearance_replacements": bad}})

    def test_stage_scale_prefers_the_corrected_value(self):
        self.assertEqual(fullbody_build.character_scale(self.art_char), 0.97)
        self.assertEqual(fullbody_build.character_scale({**self.art_char, "scale": {"proposed": 1.05, "corrected": None}}), 1.05)
        with self.assertRaises(SystemExit):
            fullbody_build.character_scale({"name": "X"})
        self.assertEqual(fullbody_build.stage_for(self.art, [("Aa", self.art_char)]), {"characters": {"Aa": {"scale": 0.97}}, **DEFAULT_STAGE})
        art = {**self.art, "fullbody": {"stage": {"spriteShape": "portrait"}}}
        self.assertEqual(fullbody_build.stage_for(art, [("Aa", self.art_char)])["spriteShape"], "portrait")
        self.assertEqual(fullbody_build.stage_for(self.art, [("Aa", self.art_char)])["mode"], "stage")
        self.assertIn("mode", fullbody_build.STAGE_OVERRIDE_KEYS)

    def test_world_build_writes_sets_and_stage_and_passes_the_shape_check(self):
        cfg = self._cfg()
        (self.wdir / "art.json").write_text(json.dumps(self.art), encoding="utf-8")
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            draft, _ = build_world.build(self.wdir, "g", cfg, cards, [], [])
        self.assertEqual(draft["stage"], {"characters": {"Aa": {"scale": 0.97}}, **DEFAULT_STAGE})
        self.assertEqual(len(draft["characters"][0]["spriteSets"]), 4)
        problems = [l for l in build_world.shape_report(draft) if l.startswith("PROBLEM")]
        self.assertEqual(problems, [])
        # a square world has no stage key at all
        (self.wdir / "art.json").write_text(json.dumps({k: v for k, v in self.art.items() if k != "sprite_type"}), encoding="utf-8")
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            draft, _ = build_world.build(self.wdir, "g", cfg, cards, [], [])
        self.assertNotIn("stage", draft)
        self.assertEqual(len(draft["characters"][0]["spriteSets"]), 1)

    def test_shape_check_knows_the_stage_keys_and_flags_others(self):
        base = {"characters": [], "loreEntries": []}
        ok = {**base, "stage": {"characters": {}, **STAGE}}
        self.assertEqual([l for l in build_world.shape_report(ok) if l.startswith("PROBLEM stage")], [])
        bad = {**base, "stage": {"bogus": "stage"}}
        self.assertTrue(any("bogus" in l for l in build_world.shape_report(bad) if l.startswith("PROBLEM stage")))

    def _cfg(self):
        return {"author": "a", "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
                "games": {"g": {"worldName": "Test World", "main": ["aa"]}}}

    def _build(self, art=None):
        (self.wdir / "art.json").write_text(json.dumps(art or self.art), encoding="utf-8")
        cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            return build_world.build(self.wdir, "g", self._cfg(), cards, [], [])

    def test_stage_override_may_set_only_the_five_stage_settings(self):
        for bad in ({"characters": {"Aa": {"scale": 9}}}, {"bogus": "stage"}):
            art = {**self.art, "fullbody": {"bust_source": "crops", "stage": bad}}
            with self.assertRaises(SystemExit) as cm:
                fullbody_build.stage_for(art, [("Aa", self.art_char)])
            self.assertIn(next(iter(bad)), str(cm.exception))
        art = {**self.art, "fullbody": {"bust_source": "crops", "stage": {"spriteShape": "tall", "phone": {"spriteFraming": "bust"}, "mode": "portraits"}}}
        st = fullbody_build.stage_for(art, [("Aa", self.art_char)])
        self.assertEqual(st["mode"], "portraits")
        self.assertEqual((st["spriteShape"], st["phone"], st["characters"]), ("tall", {"spriteFraming": "bust"}, {"Aa": {"scale": 0.97}}))

    def test_authored_stage_key_stops_a_full_body_build(self):
        cfg = self._cfg()
        with mock.patch.object(build_world, "load_authored", return_value=({"stage": {"characters": {}}}, [])):
            with self.assertRaises(SystemExit) as cm:
                (self.wdir / "art.json").write_text(json.dumps(self.art), encoding="utf-8")
                cards = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
                with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
                    build_world.build(self.wdir, "g", cfg, cards, [], [])
        self.assertIn("stage", str(cm.exception))

    def test_full_body_shape_check_requires_the_five_settings_and_their_types(self):
        base = {"characters": [], "loreEntries": []}
        ok = {**base, "stage": {"characters": {}, **STAGE}}
        self.assertEqual([l for l in build_world.shape_report(ok, full_body=True) if l.startswith("PROBLEM stage")], [])
        for k in ("mode", "spriteFraming", "spriteShape", "vnReferenceFraming", "phone"):
            bad = {**base, "stage": {"characters": {}, **{a: b for a, b in STAGE.items() if a != k}}}
            self.assertTrue(any(k in l for l in build_world.shape_report(bad, full_body=True) if l.startswith("PROBLEM stage")), k)
        wrong = {**base, "stage": {"characters": {}, **STAGE, "spriteShape": 3}}
        self.assertTrue(any("spriteShape" in l for l in build_world.shape_report(wrong, full_body=True) if l.startswith("PROBLEM")))
        self.assertTrue(any("stage" in l for l in build_world.shape_report(base, full_body=True) if l.startswith("PROBLEM")))
        partial = {**base, "stage": {"characters": {}}}      # square-style permissive check stays
        self.assertEqual([l for l in build_world.shape_report(partial) if l.startswith("PROBLEM stage")], [])

    def test_a_full_body_world_with_no_sized_character_still_writes_the_stage(self):
        self.assertEqual(fullbody_build.stage_for(self.art, []), {"characters": {}, **DEFAULT_STAGE})
        (self.wdir / "art" / "expressions" / "aa" / "manifest.json").unlink()      # no completed sprite sets
        draft, _ = self._build()
        self.assertEqual(draft["stage"], {"characters": {}, **DEFAULT_STAGE})

    def test_a_world_whose_art_settings_set_portrait_still_builds_portrait(self):
        art = {**self.art, "fullbody": {**self.art["fullbody"], "stage": {"spriteShape": "portrait"}}}
        draft, _ = self._build(art)
        self.assertEqual(draft["stage"]["spriteShape"], "portrait")
        self.assertEqual(draft["stage"], {"characters": {"Aa": {"scale": 0.97}}, **STAGE})

    def test_square_bust_source_refuses_a_full_body_roll_and_a_non_square_picture(self):
        art = self._square_manifest()
        def run(a=art):
            with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
                return build_world.sprite_sets(self.wdir, "aa", a["characters"]["aa"], a)
        self.assertEqual(len(run()), 4)                 # square 1x1 pictures pass
        sq = self.wdir / "art" / "square" / "aa"
        png(sq / "aa_happy.png", size=(4, 6))
        with self.assertRaises(SystemExit) as cm:
            run()
        self.assertIn("square", str(cm.exception))
        png(sq / "aa_happy.png", size=(6, 6))
        # a square-manifest picture that is a full-body roll
        mpath = self.wdir / "art" / "square" / "aa" / "manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["neutral"] = self.rolls["neutral"]
        mpath.write_text(json.dumps(m), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            run()
        self.assertIn("roll", str(cm.exception))
        m["neutral"] = "worlds/w/art/square/aa/aa_neutral.png"
        m["expressions"]["happy"] = {"file": "../../expressions/aa/aa_happy_a-r1.png"}
        mpath.write_text(json.dumps(m), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            run()
        self.assertIn("roll", str(cm.exception))

    def test_bust_source_is_checked_before_any_character_is_ready(self):
        (self.wdir / "art" / "expressions" / "aa" / "manifest.json").unlink()      # nobody ready
        for fb in ({}, {"bust_source": "rolls"}):
            with self.assertRaises(SystemExit) as cm:
                self._build({**self.art, "fullbody": fb})
            self.assertIn("bust_source", str(cm.exception))
        self._build()                                                               # valid and nobody ready: fine

    def test_shape_check_flags_a_bad_set_key_type(self):
        draft = {"characters": [{"name": "A", "spriteSets": [{"name": "d", "description": "", "expressions": {}, "appearance": "",
                                                              "baseImage": "", "framing": 3}]}], "loreEntries": []}
        self.assertTrue(any("framing" in l for l in build_world.shape_report(draft) if l.startswith("PROBLEM")))


class HandOverFromDrawing(unittest.TestCase):
    """The hand-over from sprite drawing to world build: the acting-text fields come from the prompt record saved when the
    roll was accepted, not from the settings as they stand at build time. Here the saved record differs from the current
    art settings in every part the build exports, and the expected values are written out as literals."""

    SAVED_LOOK = "moonlit watercolour. Vael, a tall woman with a silver braid."
    SAVED_ACTING = {
        "neutral": "standing under a lantern, hands clasped; a quiet smile.",
        "happy": "Face: a beaming grin, eyes crinkled. Body language: arms thrown wide.",
        "sad": "Face: tears at the corners of her eyes. Body language: shoulders hunched, head down.",
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wdir = fixture.make_world(Path(tmp.name), with_locations=False)
        self.exprs = list(self.SAVED_ACTING)
        made = fixture.make_full_body_character(self.wdir, "aa", self.exprs)
        for e, rel in made["rolls"].items():
            record = (self.wdir / rel.split("worlds/w/", 1)[1]).with_suffix(".prompt.txt")
            record.write_text(fixture.prompt_record(self.SAVED_LOOK, self.SAVED_ACTING[e], e), encoding="utf-8")
        # the settings now: another style, another identity, other expression wording, and a replacement that applies
        char = {"name": "Aa", "identity": "a short man in a green coat", "neutral": made["neutral"],
                "expression_face": {"happy": "a smirk", "sad": "a frown"},
                "scale": {"source": "tall", "proposed": 1.05, "corrected": 0.97}}
        self.art = {"source_dir": "src", "sprite_type": "full_body", "picked_style": "s",
                    "styles": {"s": {"text": "flat cartoon."}}, "characters": {"aa": char}, "framing": "f",
                    "fullbody": {"bust_source": "crops", "appearance_replacements": {"Vael": "Valerie"}}}
        self.char = char

    def sets(self):
        with mock.patch.object(build_world, "STANDARD_EXPRESSIONS", self.exprs):
            return build_world.sprite_sets(self.wdir, "aa", self.char, self.art)

    def test_build_fields_equal_the_parts_the_prompt_was_drawn_from(self):
        sets = self.sets()
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        for s in sets:
            # the saved Subject line with the replacement applied; nothing of the current style or identity
            self.assertEqual(s["appearance"], "moonlit watercolour. Valerie, a tall woman with a silver braid.")
            # the saved Pose and expression lines with the fixed expression suffix removed
            self.assertEqual(s["expressionPrompts"], {
                "neutral": "standing under a lantern, hands clasped; a quiet smile.",
                "happy": "Face: a beaming grin, eyes crinkled. Body language: arms thrown wide.",
                "sad": "Face: tears at the corners of her eyes. Body language: shoulders hunched, head down.",
            })


class OnlyPillow(unittest.TestCase):
    """The build half needs Pillow only: it imports none of the drawing code or its numeric libraries."""

    def test_the_build_modules_import_neither_the_drawing_code_nor_numpy(self):
        import subprocess, sys
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import build_world, fullbody_build; "
                "bad = [m for m in ('numpy', 'scipy', 'cv2', 'figure', 'fullbody', 'sprite_gen', 'sprite_post') if m in sys.modules]; "
                "print(bad); sys.exit(1 if bad else 0)")
        scripts = str(Path(__file__).resolve().parents[1] / "scripts")
        p = subprocess.run([sys.executable, "-I", "-c", code, scripts], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
