"""Seam: what the release command's `build` has beyond writing an archive: the audit gate, the stale check, subset
packages for a trial import, the package report, release settings with no host, pictures packed as they are, a
character's own picture, and a field that already holds an asset reference. The first four are the old packer's, moved
here with its tests; the other four are new. Temporary folders only; no model run (a model report is written as a file,
or a stand-in runner answers)."""
import io, json, re, tempfile, unittest, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fixture
from fixture import calendar_config, make_character, make_world, plant_model_report, with_coupled_fields

import audit_world, build_world
import world_release as wr

REF = re.compile(r"asset://sandboxWorldAssets/([0-9a-f-]+)")
NOW = datetime(2026, 10, 21, 12, 0, 5, tzinfo=timezone.utc)


def release_settings(**extra):
    return {"name": "Test-World", "contents": {"g": {"world_file": "g/world.json"}}, **extra}


class Base(unittest.TestCase):
    """A world folder with a game `g`: three characters (two with sprites), two locations in three segments."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.wdir = make_world(self.root)
        art = json.loads((self.wdir / "art.json").read_text(encoding="utf-8"))
        draft = {"worldName": "Test World", "worldId": "test_world", "moods": [], "locations": {},
                 "settingSummary": "Test World is a kingdom where Aa and Bb live, and the rest of this summary is long enough for the platform to start a game.",
                 "calendarConfig": calendar_config(),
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
        self.write_settings(release_settings())
        plant_model_report(self.wdir / "g")
        self.count = 0

    def write_settings(self, settings):
        (self.wdir / "release.json").write_text(json.dumps(settings), encoding="utf-8")

    def build(self, **kw):
        self.count += 1
        kw.setdefault("tag", None if "characters" in kw or "locations" in kw else f"t{self.count}")
        return wr.build_release(self.wdir, "g", kw.pop("pictures", "packed"), kw.pop("tag"), **kw)

    def open(self, path):
        z = zipfile.ZipFile(path)
        self.addCleanup(z.close)
        return z, json.loads(z.read("manifest.json")), json.loads(z.read("world.json"))

    def write_world(self, mutate, report=True):
        path = self.wdir / "g" / "world.json"
        w = json.loads(path.read_text(encoding="utf-8"))
        mutate(w)
        path.write_text(json.dumps(w), encoding="utf-8")
        if report:
            plant_model_report(self.wdir / "g")

    def refusal(self, **kw):
        with self.assertRaises(wr.ReleaseError) as cm:
            self.build(**kw)
        return str(cm.exception)

    def audit_files(self, pattern):
        return sorted((self.wdir / "g" / "audit").glob(pattern))


class AuditGate(Base):
    """The packer's gate: both audit parts pass on the world file as it ships before anything is written."""

    def test_a_failing_script_audit_refuses_the_build_naming_the_check(self):
        self.write_world(lambda w: w["calendarConfig"].update(daysPerSeason=28))
        text = self.refusal()
        self.assertIn("check 5", text)
        self.assertIn("daysPerSeason", text)
        self.assertFalse((self.wdir / "exports").exists())

    def test_a_colour_outside_the_range_refuses_the_build(self):
        self.write_world(lambda w: w["characters"][0].update(color="text-red-500"))
        self.assertIn("check 4", self.refusal())

    def test_no_model_report_refuses_the_build(self):
        for p in self.audit_files("*-model.txt"):
            p.unlink()
        self.assertIn("no model report", self.refusal())

    def test_a_stale_model_report_refuses_the_build(self):
        self.write_world(lambda w: w.update(worldName="Changed World"), report=False)
        self.assertIn("stale", self.refusal())

    def test_a_waived_check_passes(self):
        self.write_world(lambda w: w["characters"][0].update(color="text-red-500"))
        (self.wdir / "config.json").write_text(json.dumps({**fixture.CONFIG, "audit": {"waived_checks": [
            {"check": 4, "reason": "The colour stays because the card names it and the world keeps it."}]}}), encoding="utf-8")
        self.assertTrue(self.build().is_file())

    def test_the_settings_are_read_from_beside_the_world_file_when_the_world_folder_has_none(self):
        (self.wdir / "config.json").rename(self.wdir / "g" / "config.json")
        self.write_world(lambda w: w["characters"][0].update(color="text-red-500"))
        (self.wdir / "g" / "config.json").write_text(json.dumps({**fixture.CONFIG, "audit": {"waived_checks": [
            {"check": 4, "reason": "The colour stays because the card names it and the world keeps it."}]}}), encoding="utf-8")
        self.assertTrue(self.build().is_file())

    def test_an_empty_setting_summary_refuses_the_build_before_anything_is_staged(self):
        self.write_world(lambda w: w.update(settingSummary=""))
        self.assertIn("settingSummary", self.refusal())
        self.assertFalse((self.wdir / "exports").exists())

    def test_a_full_body_world_without_its_stage_fields_refuses_the_build_before_anything_is_staged(self):
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        art["sprite_type"] = "full_body"
        art_path.write_text(json.dumps(art), encoding="utf-8")
        text = self.refusal()
        for field in ("stage.mode", "stage.spriteFraming", "stage.spriteShape"):
            self.assertIn(field, text)
        self.assertFalse((self.wdir / "exports").exists())

    def test_the_shipped_world_file_is_script_audited_and_its_digest_recorded(self):
        path = self.build(now=NOW)
        z, _, world = self.open(path)
        digest = audit_world.sha256(z.read("world.json"))
        report = self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8")
        self.assertIn(f"shipped-world-sha256: {digest}", report)
        scripts = [r for r in self.audit_files("*-script*.txt")
                   if r.read_text(encoding="utf-8").startswith(f"world-file-sha256: {digest}")]
        self.assertEqual(len(scripts), 1)
        self.assertIn(f"shipped-script-report: {scripts[0].name} sha256", report)
        self.assertNotIn("kind", world["storyTriggers"][0])  # stripped by design, and the shipped audit still passes

    def test_the_audited_file_is_the_tracked_files_bytes_as_they_are_on_disk(self):
        path = self.wdir / "g" / "world.json"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n") if b"\n" in path.read_bytes() else path.read_bytes() + b"\r\n")
        plant_model_report(self.wdir / "g")
        self.build(now=NOW)
        digest = audit_world.sha256(path.read_bytes())
        self.assertIn(f"world-file-sha256: {digest}", self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8"))

    def test_the_shipped_file_may_differ_from_the_audited_one_only_by_the_event_keys_and_image_references(self):
        audited = json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8"))
        shipped = json.loads(json.dumps(audited))
        for t in shipped["storyTriggers"]:
            t.pop("kind"), t.pop("justification")
        shipped["characters"][0].pop("cardId")
        shipped["characters"][0]["image"] = "asset://sandboxWorldAssets/x"
        shipped["characters"][0]["spriteSets"][0]["expressions"]["happy"] = "asset://sandboxWorldAssets/y"
        self.assertEqual(wr.shipped_differences(audited, shipped), [])
        shipped["characters"][0]["baseProfile"] = "changed"
        shipped["worldName"] = "Other"
        shipped["storyTriggers"][0]["promptInjection"] = "changed"
        shipped["characters"][1]["spriteSets"][0]["expressions"]["happy"] = "art/not/an/asset.png"
        text = " ".join(wr.shipped_differences(audited, shipped))
        for part in ("characters[0].baseProfile", "worldName", "promptInjection", "expressions"):
            self.assertIn(part, text)

    def test_a_shipped_file_that_differs_by_more_refuses_the_build_and_writes_nothing(self):
        saved = wr.shipped_differences
        try:
            wr.shipped_differences = lambda audited, shipped: ["worldName: audited 'a', shipped 'b'"]
            text = self.refusal()
        finally:
            wr.shipped_differences = saved
        self.assertIn("differs from the audited", text)
        self.assertFalse(list((self.wdir / "exports").rglob("*.sbworld")))

    def test_a_game_exporting_one_of_two_same_name_cards_passes_the_post_strip_audit(self):
        cards = {"First.png": {"as": "character", "id": "first", "name": "Same", "color": "text-red-300", "games": ["other"]},
                 "Second.png": {"as": "character", "id": "second", "name": "Same", "color": "text-green-300"}}
        cfg_path = self.wdir / "config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["cards"] = cards
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

        def only_second(w):
            w["characters"] = [{**make_character(self.wdir, "second", "Same", sprites=False, color="text-green-300"),
                                "cardId": "second"}]
        self.write_world(only_second)
        path = self.build()
        _, _, world = self.open(path)
        self.assertNotIn("cardId", world["characters"][0])
        self.assertIn("cardId", (self.wdir / "g" / "world.json").read_text(encoding="utf-8"))


class StaleCheck(Base):
    def test_a_stale_world_file_is_refused_naming_what_is_missing(self):
        self.write_world(lambda w: w["locations"]["Evening"].pop())
        text = self.refusal()
        self.assertIn("garden_evening", text)
        self.assertIn("build_world.py", text)
        self.assertFalse((self.wdir / "exports").exists())

    def test_the_menu_image_entry_is_what_the_built_file_is_checked_against(self):
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        art["locations"]["menu_image"] = "art/locations/castle_night.png"
        art_path.write_text(json.dumps(art), encoding="utf-8")
        self.assertIn("mainMenuBackground", self.refusal())
        self.write_world(lambda w: w.update(mainMenuBackground="art/locations/castle_night.png"))
        self.assertTrue(self.build().is_file())

    def test_an_absolute_menu_image_is_refused(self):
        outside = self.root / "outside.png"
        outside.write_bytes(b"x")
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        art["locations"]["menu_image"] = str(outside)
        art_path.write_text(json.dumps(art), encoding="utf-8")
        self.assertIn("menu_image", self.refusal())

    def test_a_menu_image_link_leading_outside_the_world_folder_is_refused(self):
        outside = self.root / "outside.png"
        outside.write_bytes(b"x")
        link = self.wdir / "linked.png"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not permitted here")
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        art["locations"]["menu_image"] = "linked.png"
        art_path.write_text(json.dumps(art), encoding="utf-8")
        self.write_world(lambda w: w.update(mainMenuBackground="linked.png"))
        self.assertIn("outside the world folder", self.refusal())

    def test_a_missing_menu_background_is_refused(self):
        self.write_world(lambda w: w.update(mainMenuBackground=""))
        self.assertIn("mainMenuBackground", self.refusal())

    def test_a_subset_is_checked_against_the_full_block(self):
        self.write_world(lambda w: w["locations"]["Morning"].pop(0))
        self.assertIn("castle_morning", self.refusal(locations=["garden"]))

    def test_a_world_file_pointing_at_another_existing_image_is_refused(self):
        self.write_world(lambda w: w["locations"]["Morning"][1].update(url="art/locations/castle_day.png"))
        self.assertIn("garden_morning", self.refusal())
        self.write_world(lambda w: w["locations"]["Morning"][1].update(url="art/locations/garden_day.png"))
        self.write_world(lambda w: w.update(mainMenuBackground="art/locations/garden_day.png"))
        self.assertIn("mainMenuBackground", self.refusal())
        self.write_world(lambda w: w.update(mainMenuBackground="art/locations/castle_day.png",
                                            mainMenuBackgroundThumbnail="art/locations/castle_night.png"))
        self.assertIn("mainMenuBackgroundThumbnail", self.refusal())

    def test_duplicate_or_extra_entries_are_refused(self):
        night = "art/locations/castle_night.png"
        self.write_world(lambda w: w["locations"]["Morning"].append({"name": "castle_morning", "url": night, "prompt": "x"}))
        self.assertIn("Morning", self.refusal())
        self.write_world(lambda w: w["locations"]["Morning"].pop())
        self.write_world(lambda w: w["locations"]["Morning"].append({"name": "extra_morning", "url": night, "prompt": "x"}))
        self.assertIn("extra_morning", self.refusal())
        self.write_world(lambda w: w["locations"]["Morning"].pop())
        self.write_world(lambda w: w["locations"].update(Dusk=[]))
        self.assertIn("Dusk", self.refusal())

    def test_a_world_with_no_locations_block_builds_and_checks(self):
        root = self.root / "plain"
        root.mkdir()
        wdir = make_world(root, with_locations=False)
        art = json.loads((wdir / "art.json").read_text(encoding="utf-8"))
        draft = {"worldName": "Test World", "worldId": "test_world", "moods": [], "locations": {}, "settingSummary": "A kingdom, with the rest of this summary long enough for the platform to start a game on it, twenty words.",
                 "mainMenuBackground": "", "mainMenuBackgroundThumbnail": "", "calendarConfig": calendar_config(),
                 "characters": [make_character(wdir, "aa", "Aa", color="text-red-300")]}
        build_world.fill_locations(wdir, art, draft, [])
        with_coupled_fields(draft)
        (wdir / "g").mkdir()
        (wdir / "g" / "world.json").write_text(json.dumps(draft), encoding="utf-8")
        (wdir / "release.json").write_text(json.dumps(release_settings()), encoding="utf-8")
        plant_model_report(wdir / "g")
        path = wr.build_release(wdir, "g", "packed", "v1")
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])
        manifest = self.open(path)[1]
        self.assertEqual({a["kind"] for a in manifest["bundledAssets"]}, {"character_sprite"})


class Subset(Base):
    def subset_bytes(self, characters, locations=None):
        full = json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8"))
        art = audit_world.read_art(self.wdir)
        return wr.audit_bytes(wr.select(self.wdir, full, art, characters, locations, strip=False))

    def plant_subset_report(self, characters, locations=None, name="20260103T000000Z-model.txt"):
        digest = audit_world.sha256(self.subset_bytes(characters, locations))
        path = self.wdir / "g" / "audit" / name
        path.write_text(chr(10).join([f"world-file-sha256: {digest}", "file: subset", "role: auditor", "", "NO FINDINGS", ""]),
                        encoding="utf-8")
        return path

    def test_a_subset_of_characters_and_locations_holds_only_those(self):
        self.plant_subset_report(["aa"], ["garden"])
        path = self.build(characters=["aa"], locations=["garden"])
        _, manifest, world = self.open(path)
        self.assertEqual([c["name"] for c in world["characters"]], ["Aa"])
        self.assertEqual(manifest["counts"]["characters"], 1)
        self.assertEqual({e["name"] for seg in world["locations"].values() for e in seg},
                         {f"garden_{s}" for s in ("morning", "afternoon", "evening")})
        self.assertEqual(sorted(world["locations"]), ["Afternoon", "Evening", "Morning"])
        self.assertTrue(world["mainMenuBackground"].startswith("asset://"))
        self.assertTrue(world["mainMenuBackgroundThumbnail"].startswith("asset://"))
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])

    def test_an_unknown_character_or_location_is_refused_not_ignored(self):
        self.assertIn("zz", self.refusal(characters=["zz"]))
        self.assertIn("nowhere", self.refusal(locations=["nowhere"]))

    def test_a_subset_is_refused_while_only_the_full_world_has_a_model_read(self):
        text = self.refusal(characters=["aa"])
        self.assertIn("stale", text)
        self.assertIn("subset", text)
        self.assertFalse(list((self.wdir / "exports").rglob("*.sbworld")) if (self.wdir / "exports").exists() else [])

    def test_a_subset_with_a_model_read_of_its_own_bytes_builds_and_is_script_audited_as_shipped(self):
        digest = audit_world.sha256(self.subset_bytes(["aa"]))
        self.plant_subset_report(["aa"])
        self.build(characters=["aa"])
        self.assertTrue(any(r.read_text(encoding="utf-8").startswith(f"world-file-sha256: {digest}")
                            for r in self.audit_files("*-script.txt")))
        self.assertTrue(self.build().is_file())  # the full world's read still serves the full build

    def test_a_subset_runs_the_model_read_itself_when_given_a_fleet_folder(self):
        calls = []

        def runner(cmd, brief, timeout):
            calls.append(Path(brief).read_text(encoding="utf-8"))
            return "NO FINDINGS", ""
        fleet = self.root / "fleet"
        (fleet / "scripts").mkdir(parents=True)
        (fleet / "scripts" / "role_runner.py").write_text("", encoding="utf-8")
        self.build(characters=["aa"], fleet=fleet, model_runner=runner)
        self.assertEqual(len(calls), 1)
        self.assertIn('"name": "Aa"', calls[0])
        self.assertNotIn('"name": "Bb"', calls[0])  # the model read saw the subset, not the full world

    def test_a_subset_lies_in_the_trial_folder_with_no_record_file(self):
        self.plant_subset_report(["aa"])
        path = self.build(characters=["aa"], now=NOW)
        self.assertEqual(path.parent, self.wdir / "exports" / "trial")
        self.assertFalse((self.wdir / "exports" / "releases").exists())
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])
        self.assertFalse(list(self.wdir.rglob("*.record.json")))

    def test_a_subset_with_linked_pictures_or_with_a_tag_is_refused(self):
        self.plant_subset_report(["aa"])
        self.assertIn("packed", self.refusal(characters=["aa"], pictures="linked"))
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.build_release(self.wdir, "g", "packed", "v1", characters=["aa"])
        self.assertIn("no tag", str(cm.exception))

    def test_a_subset_refused_twice_over_a_second_file_name(self):
        self.plant_subset_report(["aa"])
        first = self.build(characters=["aa"], now=NOW)
        with self.assertRaises(wr.ReleaseError):
            self.build(characters=["aa"], now=NOW)
        self.assertTrue(first.is_file())

    def test_a_character_is_named_by_the_card_id_of_the_tracked_file(self):
        text = self.refusal(characters=["Bb"])  # the name is not the id
        self.assertIn("known", text)
        self.assertIn("bb", text)

    def test_a_subset_follows_the_membership_the_builder_wrote_into_the_file(self):
        world = {"characters": [{"name": "Aa", "cardId": "aa"}, {"name": "Stand-in", "cardId": "si"}]}
        other = {"characters": [{"name": "Aa", "cardId": "aa"}]}  # a game the stand-in's card is not in
        out = wr.select(self.wdir, world, {}, ["aa", "si"], None)
        self.assertEqual(sorted(c["name"] for c in out["characters"]), ["Aa", "Stand-in"])
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.select(self.wdir, other, {}, ["si"], None)
        self.assertIn("si", str(cm.exception))

    def test_the_cut_leaves_the_audit_keys_out_and_keeps_them_in_the_original(self):
        w = {"storyTriggers": [{"id": "e", "kind": "character", "justification": "Because."}]}
        out = wr.select(self.wdir, w, {}, None, None)
        self.assertEqual(set(out["storyTriggers"][0]), {"id"})
        self.assertIn("justification", w["storyTriggers"][0])

    def test_a_cut_world_has_no_audit_keys_in_the_package_and_the_audit_reads_them_in_the_cut(self):
        full = json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8"))
        art = audit_world.read_art(self.wdir)
        self.assertIn("cardId", wr.select(self.wdir, full, art, ["aa"], None, strip=False)["characters"][0])
        stripped = wr.select(self.wdir, full, art, ["aa"], None)
        self.assertNotIn("cardId", stripped["characters"][0])
        self.assertNotIn("kind", stripped["storyTriggers"][0])


class PackageReport(Base):
    def test_the_report_records_the_archive_digests_and_sprite_sources_in_a_new_file(self):
        path = self.build(now=NOW)
        reports = self.audit_files("*-package.txt")
        self.assertEqual([r.name for r in reports], ["20261021T120005Z-package.txt"])
        text = reports[0].read_text(encoding="utf-8")
        world_digest = audit_world.sha256((self.wdir / "g" / "world.json").read_bytes())
        script = self.audit_files("*-script.txt")[-1]
        model = self.wdir / "g" / "audit" / "20260101T000000Z-model.txt"
        self.assertIn(f"archive: {path.name}", text)
        self.assertIn("exported-at: ", text)
        self.assertIn(f"world-file-sha256: {world_digest}", text)
        self.assertIn(f"script-report: {script.name} sha256 {audit_world.sha256(script.read_bytes())}", text)
        self.assertIn(f"model-report: {model.name} sha256 {audit_world.sha256(model.read_bytes())}", text)
        self.assertIn("Aa / default / neutral: art/neutrals/aa/aa_neutral.png", text)
        self.assertIn("Bb / default / happy: art/expressions/bb/bb_happy.png", text)
        self.assertIn("Cc: no sprites", text)
        before = reports[0].read_bytes()
        self.build(now=NOW)  # the same second: a new numbered file, not an overwrite
        self.assertEqual(reports[0].read_bytes(), before)
        self.assertEqual(len(self.audit_files("*-package*.txt")), 2)

    def test_a_repeated_build_reuses_the_passing_script_report_for_the_same_file(self):
        self.build(now=NOW)
        self.build(now=NOW + timedelta(seconds=1))
        audited = [f for f in self.audit_files("*-script*.txt") if "as packaged" not in f.read_text(encoding="utf-8").splitlines()[1]]
        self.assertEqual(len(audited), 1)


REASON = "The owner decided that these packages are built without a passing read."


class WithoutModelRead(Base):
    """`without_model_read` puts a recorded reason in place of the model read, and of nothing else."""

    def assert_built_without_model_read(self, path):
        """The contract of a build with the option: one report line with the reason in full, no model report named, and
        the shipped digest that of the world file inside the archive."""
        text = self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertEqual([x for x in lines if x.startswith("model-read:")],
                         [f"model-read: the build did not rely on a model read; reason: {REASON}"])
        self.assertNotIn("model-report:", text)
        z, _, _ = self.open(path)
        self.assertIn(f"shipped-world-sha256: {audit_world.sha256(z.read('world.json'))}", lines)

    def remove_reports(self):
        for p in self.audit_files("*-model.txt"):
            p.unlink()

    def tree(self):
        """The two output roots and everything under them: a file's bytes, None for a folder."""
        return {str(p): p.read_bytes() if p.is_file() else None
                for d in (self.wdir / "g" / "audit", self.wdir / "exports") if d.exists() for p in [d, *d.rglob("*")]}

    def test_no_report_is_refused_without_the_option_and_builds_with_it(self):
        self.remove_reports()
        self.assertIn("no model report", self.refusal())
        self.assert_built_without_model_read(self.build(without_model_read=REASON))

    def test_a_stale_report_builds_with_the_option(self):
        self.write_world(lambda w: w.update(worldName="Changed World"), report=False)
        self.assertIn("stale", self.refusal())
        self.assert_built_without_model_read(self.build(without_model_read=REASON))

    def test_a_report_with_an_open_finding_builds_with_the_option(self):
        plant_model_report(self.wdir / "g", message='1. worldName: "Test World" contradicts the summary.')
        self.assertIn("no disposition", self.refusal())
        self.assert_built_without_model_read(self.build(without_model_read=REASON))

    def test_the_package_report_gives_the_reason_and_names_no_model_report_even_with_a_passing_one(self):
        self.assert_built_without_model_read(self.build(without_model_read=REASON))

    def test_the_exception_lasts_for_one_build_and_leaves_the_settings_alone(self):
        self.remove_reports()
        config = self.wdir / "config.json"
        before = config.read_bytes()
        self.build(without_model_read=REASON)
        self.assertIn("no model report", self.refusal())
        self.assertEqual(config.read_bytes(), before)

    def test_a_reason_that_is_no_full_sentence_is_refused_writing_nothing(self):
        before = self.tree()
        for reason in ("", "ok", "Too short a reason.", "six words are here without any stop"):
            with self.subTest(reason=reason):
                self.assertIn("full sentence", self.refusal(without_model_read=reason))
        self.assertEqual(self.tree(), before)

    def test_a_reason_with_a_line_break_of_any_kind_is_refused_writing_nothing(self):
        before = self.tree()
        for code in (10, 13, 11, 12, 28, 29, 30, 133, 8232, 8233):
            for reason in (REASON.replace(" that ", chr(code)), REASON + chr(code)):
                with self.subTest(code=code, reason=reason):
                    self.assertIn("one line", self.refusal(without_model_read=reason))
        self.assertEqual(self.tree(), before)

    def test_a_reason_that_cannot_be_written_as_utf8_is_refused_writing_nothing(self):
        before = self.tree()
        reason = REASON.replace("owner", "own" + chr(0xDCE9))  # an undecodable argument byte arrives as this
        self.assertIn("UTF-8", self.refusal(without_model_read=reason))
        self.assertEqual(self.tree(), before)

    def test_a_subset_with_the_option_is_refused_with_and_without_a_fleet_folder(self):
        calls = []
        fleet = self.root / "fleet"
        (fleet / "scripts").mkdir(parents=True)
        (fleet / "scripts" / "role_runner.py").write_text("", encoding="utf-8")
        before = self.tree()
        for kw in ({}, {"fleet": fleet, "model_runner": lambda c, b, t: calls.append(1) or ("NO FINDINGS", "")}):
            for cut in ({"characters": ["aa"]}, {"locations": ["garden"]}):
                with self.subTest(kw=list(kw), cut=cut):
                    self.assertIn("subset", self.refusal(without_model_read=REASON, **kw, **cut))
        self.assertEqual(self.tree(), before)
        self.assertEqual(calls, [])

    def test_a_missing_required_field_still_refuses_the_build(self):
        self.write_world(lambda w: w.update(settingSummary=""), report=False)
        self.assertIn("settingSummary", self.refusal(without_model_read=REASON))

    def test_a_stale_world_file_still_refuses_the_build(self):
        self.write_world(lambda w: w["locations"]["Evening"].pop(), report=False)
        self.assertIn("garden_evening", self.refusal(without_model_read=REASON))

    def test_a_failing_script_check_still_refuses_the_build(self):
        self.write_world(lambda w: w["characters"][0].update(color="text-red-500"), report=False)
        self.assertIn("check 4", self.refusal(without_model_read=REASON))

    def test_a_failing_check_of_the_shipped_file_still_refuses_the_build(self):
        saved = audit_world.require_script_audit

        def fail_shipped(*a, **kw):
            if kw.get("event_keys") is False:
                raise SystemExit("check 4 failed on the shipped file")
            return saved(*a, **kw)
        audit_world.require_script_audit = fail_shipped
        try:
            text = self.refusal(without_model_read=REASON)
        finally:
            audit_world.require_script_audit = saved
        self.assertIn("shipped file", text)
        self.assertFalse(list((self.wdir / "exports").rglob("*.sbworld")))

    def test_the_command_line_takes_the_option(self):
        self.remove_reports()
        code = wr.main(["build", "--world", str(self.wdir), "--content", "g", "--pictures", "packed", "--tag", "v1",
                        "--without-model-read", REASON])
        self.assertEqual(code, 0)
        self.assertIn(REASON, self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8"))

    def test_a_build_without_the_option_writes_the_same_report_lines_as_before(self):
        path = self.build(now=NOW)
        text = self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8")
        z, _, _ = self.open(path)
        audit = self.wdir / "g" / "audit"
        world = audit_world.sha256((self.wdir / "g" / "world.json").read_bytes())
        shipped = audit_world.sha256(z.read("world.json"))

        def named(digest):  # the one script report of the file with this digest
            found = [p for p in self.audit_files("*-script*.txt")
                     if p.read_text(encoding="utf-8").startswith(f"world-file-sha256: {digest}")]
            self.assertEqual(len(found), 1)
            return f"{found[0].name} sha256 {audit_world.sha256(found[0].read_bytes())}"
        model = audit / "20260101T000000Z-model.txt"
        sprites = [f"  {name} / default / {e}: art/{kind}/{name.lower()}/{name.lower()}_{e}.png"
                   for name in ("Aa", "Bb")
                   for e, kind in (("neutral", "neutrals"), ("happy", "expressions"), ("sad", "expressions"))]
        self.assertEqual(text, chr(10).join([
            "archive: Test-World_g_packed_t1.sbworld",
            "exported-at: 2026-10-21T12:00:05.000Z",
            f"world-file-sha256: {world}",
            f"script-report: {named(world)}",
            f"model-report: {model.name} sha256 {audit_world.sha256(model.read_bytes())}",
            f"shipped-world-sha256: {shipped}",
            f"shipped-script-report: {named(shipped)}",
            "shipped differs from the audited file only by: the event keys kind and justification, the character key "
            "cardId, picture paths replaced by asset references or links, and an `image` added to a character that had "
            "none, equal to the first sprite set's neutral (asserted before the build)",
            "sprites:", *sprites, "  Cc: no sprites"]) + chr(10))


class NoHost(Base):
    """Release settings with only a name and the content versions build packed; each command that needs a block says which."""

    def test_settings_with_only_a_name_and_content_versions_are_accepted(self):
        s = wr.load_settings(self.wdir)
        self.assertEqual(s["name"], "Test-World")
        self.assertNotIn("host", s)

    def test_a_packed_build_needs_no_host_pictures_or_releases_block(self):
        path = self.build()
        self.assertEqual(path.name, "Test-World_g_packed_t1.sbworld")
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])

    def test_a_linked_build_names_the_missing_block(self):
        self.assertIn('"host"', self.refusal(pictures="linked"))
        self.assertFalse((self.wdir / "exports").exists())

    def test_readme_pictures_and_publish_name_the_missing_block(self):
        for call in (lambda: wr.cmd_readme(self.wdir), lambda: wr.cmd_pictures(self.wdir),
                     lambda: wr.publish_release(self.wdir, "v1", None)):
            with self.assertRaises(wr.ReleaseError) as cm:
                call()
            self.assertIn('"host"', str(cm.exception))

    def test_a_host_block_present_is_still_checked(self):
        self.write_settings(release_settings(host={"kind": "other"}))
        with self.assertRaises(wr.ReleaseError):
            wr.load_settings(self.wdir)


class Unconverted(Base):
    def test_a_png_picture_is_packed_with_its_own_bytes_and_type(self):
        path = self.build(unconverted=True)
        z, manifest, _ = self.open(path)
        for a in manifest["bundledAssets"]:
            self.assertEqual((a["mime"], Path(a["path"]).suffix), ("image/png", ".png"))
            self.assertTrue(z.read(a["path"]).startswith(b"\x89PNG"))
        source = (self.wdir / "art" / "neutrals" / "aa" / "aa_neutral.png").read_bytes()
        self.assertIn(source, [z.read(a["path"]) for a in manifest["bundledAssets"]])
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])

    def test_the_default_converts_to_webp(self):
        _, manifest, _ = self.open(self.build())
        self.assertTrue(all(a["mime"] == "image/webp" for a in manifest["bundledAssets"]))

    def test_a_webp_source_stays_webp(self):
        from PIL import Image
        Image.new("RGB", (8, 6), (1, 2, 3)).save(self.wdir / "art" / "neutrals" / "aa" / "aa_neutral.webp", "WEBP")
        self.write_world(lambda w: w["characters"][0]["spriteSets"][0].update(
            expressions={**w["characters"][0]["spriteSets"][0]["expressions"], "neutral": "art/neutrals/aa/aa_neutral.webp"},
            baseImage="art/neutrals/aa/aa_neutral.webp"))
        _, manifest, _ = self.open(self.build(unconverted=True))
        self.assertIn("image/webp", {a["mime"] for a in manifest["bundledAssets"]})

    def test_the_option_is_refused_with_linked_pictures(self):
        self.assertIn("packed", self.refusal(pictures="linked", unconverted=True))

    def test_the_sources_are_left_untouched(self):
        before = {p: p.read_bytes() for p in (self.wdir / "art").rglob("*.png")}
        self.build(unconverted=True)
        self.build()
        self.assertEqual({p: p.read_bytes() for p in (self.wdir / "art").rglob("*.png")}, before)


class OwnPicture(Base):
    def give_picture(self, value="art/portraits/aa.png", make=True):
        if make:
            fixture.png(self.wdir / value, (12, 12), (90, 60, 30))
        self.write_world(lambda w: w["characters"][0].update(image=value))

    def test_a_characters_own_picture_is_packed_as_a_sprite_and_kept(self):
        self.give_picture()
        path = self.build()
        _, manifest, world = self.open(path)
        aa = world["characters"][0]
        own = aa["image"]
        self.assertRegex(own, r"^asset://sandboxWorldAssets/[0-9a-f-]+$")
        self.assertNotEqual(own, aa["spriteSets"][0]["expressions"]["neutral"])
        entry = next(a for a in manifest["bundledAssets"] if a["id"] == own[len(wr.PREFIX):])
        self.assertEqual(entry["kind"], "character_sprite")
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])

    def test_the_own_picture_is_packed_in_a_linked_build_too_and_never_linked(self):
        self.give_picture()
        self.write_settings(release_settings(
            host={"kind": "huggingface", "repository": "someowner/the-world-test", "branch": "main", "mature": False},
            pictures={"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]}, releases={"prefix": "releases"}))
        slots = wr.picture_slots(json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8")), self.wdir)
        own = [s for s in slots if s.locator == ("characters", 0, "image")]
        self.assertEqual(len(own), 1)
        self.assertNotIn(own[0].kind, wr.KINDS)
        self.assertNotIn(own[0].address, {s.address for s in wr.all_slots(self.wdir, wr.load_settings(self.wdir))})

    def test_the_package_report_names_the_source_of_a_characters_own_picture(self):
        self.give_picture()
        self.build()
        report = self.audit_files("*-package.txt")[-1].read_text(encoding="utf-8")
        self.assertIn("  Aa / image: art/portraits/aa.png", report)
        self.assertNotIn("Bb / image:", report)

    def test_an_empty_image_takes_the_first_sets_neutral(self):
        _, _, world = self.open(self.build())
        for c in world["characters"]:
            if c["spriteSets"]:
                self.assertEqual(c["image"], c["spriteSets"][0]["expressions"]["neutral"])
            else:
                self.assertEqual(c["image"], "")

    def test_a_character_with_no_image_key_is_built_and_the_shipped_image_is_the_first_sets_neutral(self):
        self.write_world(lambda w: [c.pop("image") for c in w["characters"]])
        self.assertTrue(all("image" not in c for c in json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8"))["characters"]))
        _, _, world = self.open(self.build())
        for c in world["characters"]:
            self.assertEqual(c.get("image", ""), c["spriteSets"][0]["expressions"]["neutral"] if c["spriteSets"] else "")

    def test_a_shipped_image_that_is_not_the_first_sets_neutral_is_still_a_difference_when_the_audited_file_has_none(self):
        audited = json.loads((self.wdir / "g" / "world.json").read_text(encoding="utf-8"))
        for c in audited["characters"]:
            c.pop("image")
        shipped = json.loads(json.dumps(audited))
        shipped["characters"][0].pop("cardId")
        shipped["characters"][0]["spriteSets"][0]["expressions"]["neutral"] = "asset://sandboxWorldAssets/n"
        shipped["characters"][0]["image"] = "asset://sandboxWorldAssets/n"
        self.assertEqual([p for p in wr.shipped_differences(audited, shipped) if "image" in p], [])
        shipped["characters"][0]["image"] = "asset://sandboxWorldAssets/other"
        self.assertTrue(any("characters[0].image" in p for p in wr.shipped_differences(audited, shipped)))

    def test_a_missing_own_picture_is_refused_naming_it(self):
        self.give_picture("art/portraits/gone.png", make=False)
        self.assertIn("gone.png", self.refusal())

    def test_the_archive_check_refuses_an_image_that_is_neither_the_neutral_nor_a_packed_picture(self):
        path = self.build()
        bad = path.with_name("bad.sbworld")
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(bad, "w", zipfile.ZIP_STORED) as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "world.json":
                    w = json.loads(data)
                    w["characters"][0]["image"] = "somewhere else"
                    data = json.dumps(w).encode()
                dst.writestr(info, data)
        problems = wr.check_release_archive(bad, "packed", "")
        self.assertTrue(any("not a packed picture" in p for p in problems), problems)


class CarriedReference(Base):
    GONE = "asset://sandboxWorldAssets/11111111-2222-3333-4444-555555555555"

    def test_a_field_already_holding_an_asset_reference_is_unchanged_and_counted_missing(self):
        self.write_world(lambda w: w["locations"]["Morning"][0].update(url=self.GONE))
        # the stale check wants the configured picture; take the block away so only the carried field is under test
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        del art["locations"]
        art_path.write_text(json.dumps(art), encoding="utf-8")
        self.write_world(lambda w: w.update(mainMenuBackground="", mainMenuBackgroundThumbnail=""))
        path = self.build()
        _, manifest, world = self.open(path)
        self.assertEqual(world["locations"]["Morning"][0]["url"], self.GONE)
        self.assertEqual(manifest["missingAssets"], 1)
        self.assertNotIn(self.GONE[len(wr.PREFIX):], [a["id"] for a in manifest["bundledAssets"]])
        self.assertEqual(wr.check_release_archive(path, "packed", ""), [])

    def test_the_missing_number_is_zero_when_every_reference_is_packed(self):
        _, manifest, _ = self.open(self.build())
        self.assertEqual(manifest["missingAssets"], 0)

    def test_the_archive_check_refuses_a_reference_with_no_entry_that_the_manifest_does_not_count(self):
        path = self.build()
        bad = path.with_name("bad.sbworld")
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(bad, "w", zipfile.ZIP_STORED) as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "world.json":
                    w = json.loads(data)
                    w["characters"][0]["spriteSets"][0]["expressions"]["happy"] = self.GONE
                    data = json.dumps(w).encode()
                dst.writestr(info, data)
        self.assertTrue(any("no manifest entry" in p for p in wr.check_release_archive(bad, "packed", "")))


if __name__ == "__main__":
    unittest.main()


class LocationNames(Base):
    """A location entry name that is not plain keeps its name in the world file; its picture address is made from it."""

    def test_a_linked_address_replaces_each_run_of_other_characters_with_one_hyphen(self):
        world = {"locations": {"Day": [{"name": "kalatath_blood day", "url": "art/locations/a.png"},
                                       {"name": "Blood Day", "url": "art/locations/b.png"},
                                       {"name": "  odd --  name!! ", "url": "art/locations/c.png"},
                                       {"name": "foyer_day", "url": "art/locations/d.png"}]}}
        addresses = [s.address for s in wr.picture_slots(world)]
        self.assertEqual(addresses, ["locations/kalatath_blood-day.png", "locations/Blood-Day.png",
                                     "locations/odd----name.png", "locations/foyer_day.png"])

    def test_two_names_giving_one_address_are_refused_naming_both(self):
        world = {"locations": {"Day": [{"name": "Blood Day", "url": "a.png"}, {"name": "Blood  Day", "url": "b.png"}]}}
        with self.assertRaises(wr.ReleaseError) as cm:
            wr.picture_slots(world)
        self.assertIn("'Blood Day'", str(cm.exception))
        self.assertIn("'Blood  Day'", str(cm.exception))

    def test_an_address_still_not_plain_is_refused(self):
        with self.assertRaises(wr.ReleaseError):
            wr.picture_slots({"locations": {"Day": [{"name": "!!!", "url": "a.png"}]}})

    def test_a_packed_build_packs_a_location_named_blood_day(self):
        art_path = self.wdir / "art.json"
        art = json.loads(art_path.read_text(encoding="utf-8"))
        del art["locations"]  # no locations block: the stale check has nothing to compare
        art_path.write_text(json.dumps(art), encoding="utf-8")

        def rename(w):
            w["locations"]["Morning"][0]["name"] = "Blood Day"
        self.write_world(rename)
        z, manifest, world = self.open(self.build())
        self.assertEqual(world["locations"]["Morning"][0]["name"], "Blood Day")
        self.assertEqual(manifest["missingAssets"], 0)
