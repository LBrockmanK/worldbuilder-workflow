"""Seam: the comparison tool's two commands. `archives` compares two archive files by content (asset references replaced
by the digest of the asset's bytes, export time and asset ids left out). `checkouts` builds each side's world in a scratch
copy with that side's plugin tools, runs the builder's check, and compares the built files; it writes to neither checkout
and has no packing step. Fixture worlds in temporary folders only; the real builder is run as a subprocess."""
import contextlib, hashlib, io, json, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

import fixture  # puts scripts/ on sys.path

import compare_packages as cp

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TOOL = SCRIPTS / "compare_packages.py"
PREFIX = "asset://sandboxWorldAssets/"


def make_archive(path: Path, assets: dict, ids: dict, world_extra=None, manifest_extra=None, exported="2026-01-01T00:00:00.000Z"):
    """An archive with one asset per name in `assets` (bytes), under the ids in `ids`."""
    world = {"worldName": "W", "image": PREFIX + ids["a"], "thumb": PREFIX + ids["b"], **(world_extra or {})}
    entries = [{"id": ids[n], "path": f"assets/{n}.png", "kind": "k", "mime": "image/png"} for n in assets]
    manifest = {"worldId": "w", "exportedAt": exported, "bundledAssets": entries, **(manifest_extra or {})}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr("world.json", json.dumps(world))
        for n, data in assets.items():
            z.writestr(f"assets/{n}.png", data)
    return path


def run_tool(*args, cwd=None):
    return subprocess.run([sys.executable, "-I", "-B", str(TOOL), *args], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd or SCRIPTS.parent, timeout=60)


class Archives(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def pair(self, new_assets=None, **new_kwargs):
        assets = {"a": b"one", "b": b"two"}
        old = make_archive(self.root / "old.sbworld", assets, {"a": "11111111-aaaa", "b": "22222222-bbbb"})
        new = make_archive(self.root / "new.sbworld", new_assets or assets, {"a": "99999999-cccc", "b": "88888888-dddd"},
                           exported="2027-05-05T05:05:05.000Z", **new_kwargs)
        return old, new

    def test_same_content_with_other_ids_and_export_time_is_the_same(self):
        old, new = self.pair()
        p = run_tool("archives", str(old), str(new))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SAME", p.stdout)

    def test_a_changed_asset_is_named_and_exits_one(self):
        old, new = self.pair({"a": b"one", "b": b"CHANGED"})
        p = run_tool("archives", str(old), str(new))
        self.assertEqual(p.returncode, 1)
        self.assertIn("DIFFERENT", p.stdout)
        self.assertIn("assets", p.stdout)

    def test_a_changed_world_field_is_listed_with_its_path_and_both_values(self):
        old, new = self.pair(world_extra={"worldName": "Other"})
        p = run_tool("archives", str(old), str(new))
        self.assertEqual(p.returncode, 1)
        self.assertIn('worldName: "W" -> "Other"', p.stdout)

    def test_a_changed_manifest_field_is_listed(self):
        old, new = self.pair(manifest_extra={"worldId": "other"})
        p = run_tool("archives", str(old), str(new))
        self.assertEqual(p.returncode, 1)
        self.assertIn("worldId: \"w\" -> \"other\"", p.stdout)

    def test_digest_ignores_ids_and_export_time_but_not_bytes(self):
        old, new = self.pair()
        self.assertEqual(cp.digest_archive(old), cp.digest_archive(new))

    def test_a_missing_file_is_refused(self):
        p = run_tool("archives", str(self.root / "none.sbworld"), str(self.root / "none2.sbworld"))
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)


CONFIG = {"author": "a", "source_dir": "source", "lorebook": "book.json", "segments": ["Morning", "Afternoon", "Evening"],
          "cards": {"standin": {"file": "cards/standin.json", "as": "character", "id": "si", "name": "Stand-in",
                                "role": "r", "color": "text-red-300"}},
          "games": {"adv": {"worldName": "Adventurer", "main": ["si"]}}}


def make_buildable_world(folder: Path, description="A girl.") -> Path:
    """A world folder the real builder builds and checks: one local card, an empty lorebook, an authored calendar."""
    for sub in ("cards", "source", "adv"):
        (folder / sub).mkdir(parents=True)
    (folder / "cards" / "standin.json").write_text(json.dumps(
        {"spec": "chara_card_v2", "data": {"name": "Stand-in", "description": description, "appearance": "a small girl"}}),
        encoding="utf-8")
    (folder / "source" / "book.json").write_text('{"entries": {}}', encoding="utf-8")
    (folder / "config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    (folder / "art.json").write_text('{"characters": {}}', encoding="utf-8")
    w = fixture.with_coupled_fields(fixture.clean_world_json())
    (folder / "adv" / "authored.json").write_text(json.dumps(
        {k: w[k] for k in ("calendarConfig", "artStyle", "locations", "eventCalendarSummary", "storyTriggers")}), encoding="utf-8")
    fixture.png(folder / "art" / "x.png")   # a picture, to be linked not copied
    return folder


def tree(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def stub_plugin(folder: Path, log: Path, writes=True) -> Path:
    """A plugin folder whose build_world.py records its arguments and (optionally) writes the three built files."""
    (folder / "scripts").mkdir(parents=True)
    body = ["import sys, json", "from pathlib import Path",
            f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + chr(10))",
            "a = sys.argv; w = Path(a[a.index('--world') + 1]); g = a[a.index('--game') + 1]"]
    if writes:
        body += ["if '--check' not in a:",
                 "    (w / g).mkdir(exist_ok=True)",
                 "    for f in ('world.json', 'source-extract.json', 'build-report.txt'): (w / g / f).write_text('{}')"]
    (folder / "scripts" / "build_world.py").write_text("\n".join(body) + "\n", encoding="utf-8")
    return folder


class Checkouts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = make_buildable_world(self.root / "old world")
        (self.old / "exports").mkdir()
        (self.old / "exports" / "keep.sbworld").write_bytes(b"x")
        self.scratch = self.root / "scratch"

    def run_checkouts(self, new, *extra):
        return run_tool("checkouts", "--old", str(self.old), "--new", str(new), "--scratch", str(self.scratch), "--keep", *extra)

    def test_identical_worlds_are_the_same_and_neither_checkout_is_written(self):
        new = make_buildable_world(self.root / "new world")
        before = (tree(self.old), tree(new))
        p = self.run_checkouts(new)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("adv: SAME", p.stdout)
        self.assertEqual((tree(self.old), tree(new)), before)
        self.assertFalse((self.old / "adv" / "world.json").exists())

    def test_the_scratch_copy_leaves_out_exports_and_built_files_and_links_pictures(self):
        new = make_buildable_world(self.root / "new world")
        (self.old / "adv" / "world.json").write_text("stale", encoding="utf-8")
        self.run_checkouts(new)
        side = self.scratch / "old" / "old world"
        self.assertFalse((side / "exports").exists())
        self.assertNotEqual((side / "adv" / "world.json").read_text(encoding="utf-8"), "stale")  # rebuilt, not copied
        self.assertTrue((side / "art" / "x.png").samefile(self.old / "art" / "x.png"))

    def test_a_changed_card_text_is_a_difference_with_its_json_path_and_both_values(self):
        new = make_buildable_world(self.root / "new world", description="A tall woman.")
        p = self.run_checkouts(new)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("adv: DIFFERENT", p.stdout)
        self.assertIn("built:world.json", p.stdout)
        self.assertIn("A girl.", p.stdout)
        self.assertIn("A tall woman.", p.stdout)

    def test_each_side_runs_its_own_builder_then_its_check_and_no_packer(self):
        new = make_buildable_world(self.root / "new world")
        log_old, log_new = self.root / "old.log", self.root / "new.log"
        old_plugin, new_plugin = stub_plugin(self.root / "po", log_old), stub_plugin(self.root / "pn", log_new)
        p = self.run_checkouts(new, "--old-plugin", str(old_plugin), "--new-plugin", str(new_plugin))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for log in (log_old, log_new):
            calls = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(calls), 2, calls)
            self.assertIn("--game adv", calls[0])
            self.assertNotIn("--check", calls[0])
            self.assertIn("--check", calls[1])

    def test_a_builder_that_writes_nothing_is_reported_as_a_difference(self):
        new = make_buildable_world(self.root / "new world")
        log = self.root / "log"
        silent = stub_plugin(self.root / "silent", log, writes=False)
        p = self.run_checkouts(new, "--new-plugin", str(silent))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("DIFFERENT", p.stdout)
        self.assertIn("not written", p.stdout)

    def test_a_builder_that_writes_nothing_on_both_sides_is_a_difference(self):
        new = make_buildable_world(self.root / "new world")
        silent_old = stub_plugin(self.root / "so", self.root / "log-o", writes=False)
        silent_new = stub_plugin(self.root / "sn", self.root / "log-n", writes=False)
        p = self.run_checkouts(new, "--old-plugin", str(silent_old), "--new-plugin", str(silent_new))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("DIFFERENT", p.stdout)
        self.assertIn("built:world.json", p.stdout)
        self.assertEqual(cp.compare_built({"built": {}}, {"built": {}}), [f"built:{f}" for f in cp.BUILT_FILES])

    def test_a_relative_scratch_path_is_made_absolute(self):
        new = make_buildable_world(self.root / "new world")
        p = run_tool("checkouts", "--old", str(self.old), "--new", str(new), "--scratch", "rel scratch", "--keep", cwd=self.root)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((self.root / "rel scratch" / "old" / "old world" / "adv" / "world.json").is_file())

    def test_a_scratch_inside_a_world_folder_or_a_plugin_checkout_is_refused_before_anything_is_created(self):
        new = make_buildable_world(self.root / "new world")
        po, pn = stub_plugin(self.root / "po", self.root / "lo"), stub_plugin(self.root / "pn", self.root / "ln")
        for inside in (self.old / "scr", new / "deep" / "scr", po / "scr", pn / "scr"):
            p = run_tool("checkouts", "--old", str(self.old), "--new", str(new), "--old-plugin", str(po),
                         "--new-plugin", str(pn), "--scratch", str(inside), "--keep")
            self.assertEqual(p.returncode, 1, (inside, p.stdout, p.stderr))
            self.assertNotIn("Traceback", p.stderr)
            self.assertIn("inside", p.stdout + p.stderr)
            self.assertFalse(inside.exists(), inside)
            self.assertFalse(inside.parent.name == "deep" and inside.parent.exists())

    def test_a_game_name_that_is_not_plain_is_refused_before_the_scratch_folder_is_made(self):
        new = make_buildable_world(self.root / "new world")
        cfg = json.loads((new / "config.json").read_text(encoding="utf-8"))
        cfg["games"]["../../victim"] = {"worldName": "V", "main": []}
        (new / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        p = self.run_checkouts(new)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("plain", p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertFalse(self.scratch.exists())
        clean = make_buildable_world(self.root / "clean world")
        p = self.run_checkouts(clean, "--game", "../../victim")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("plain", p.stdout + p.stderr)
        self.assertFalse(self.scratch.exists())

    def test_a_game_that_is_not_in_the_world_is_refused(self):
        new = make_buildable_world(self.root / "new world")
        p = self.run_checkouts(new, "--game", "nope")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)

    def test_an_existing_scratch_folder_is_refused_and_a_world_folder_without_config_is_refused(self):
        new = make_buildable_world(self.root / "new world")
        self.scratch.mkdir()
        self.assertEqual(self.run_checkouts(new).returncode, 1)
        empty = self.root / "empty"
        empty.mkdir()
        p = run_tool("checkouts", "--old", str(empty), "--new", str(new))
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)

    def test_the_module_calls_no_packer(self):
        text = TOOL.read_text(encoding="utf-8")
        self.assertNotIn("package_world", text)
        self.assertNotIn("zipfile.ZipFile(path, \"w\"", text)


if __name__ == "__main__":
    unittest.main()
