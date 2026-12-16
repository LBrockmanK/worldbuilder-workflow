"""Quick Worlds move, Part 5: the `pictures` mode of compare_packages.py (each picture's address in the package with the hash of its
bytes, for one game) and the real builder run on a world of the shared sprite layout. Fixture worlds in temporary folders; the
builder and the tool run as subprocesses under `python -I`."""
import hashlib, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

import fixture
import shared_layout_fixture as sf
import test_compare_commands as tcc

import compare_packages as cp
import sprite_layout

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
KEYS = list(sprite_layout.STANDARD_19)


def run(script, *args):
    return subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / script), *args], capture_output=True, text=True, encoding="utf-8",
                          cwd=SCRIPTS.parent, timeout=120)


def layout_world(root: Path, name="w") -> tuple[Path, sf.Sprites]:
    """A world the real builder builds: one local card (id si) whose character holds a full 19-expression set in the layout."""
    wdir = tcc.make_buildable_world(root / name)
    (wdir / "art.json").unlink()
    cfg = json.loads((wdir / "config.json").read_text(encoding="utf-8"))
    cfg["sprite_layout"] = sf.block()
    (wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    s = sf.Sprites(wdir, cid="si", exprs=KEYS, scale={"source": "small", "proposed": 0.9, "corrected": None}).write()
    return wdir, s


def digest_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PictureList(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.wdir, self.s = layout_world(self.root)

    def build(self, wdir=None):
        wdir = wdir or self.wdir
        p = run("build_world.py", "--world", str(wdir), "--game", "adv")
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])
        p = run("build_world.py", "--world", str(wdir), "--game", "adv", "--check")
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])

    def listing(self, wdir=None):
        p = run("compare_packages.py", "pictures", "--world", str(wdir or self.wdir), "--game", "adv", "--unconverted")
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])
        return dict(line.split("  ") for line in p.stdout.splitlines())

    def test_the_real_builder_builds_a_layout_world_and_its_check_passes(self):
        self.build()
        world = json.loads((self.wdir / "adv" / "world.json").read_text(encoding="utf-8"))
        sets = world["characters"][0]["spriteSets"]
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        self.assertEqual(world["stage"]["characters"], {"Stand-in": {"scale": 0.9}})
        self.assertEqual(len(sets[3]["expressions"]), 19)

    def test_one_line_per_picture_with_its_address_and_the_hash_of_its_bytes(self):
        self.build()
        lines = self.listing()
        self.assertEqual(len(lines), 4 * 19)
        full_happy = [a for a in lines if a.endswith("default--full/happy.png")]
        self.assertEqual(len(full_happy), 1)
        self.assertEqual(lines[full_happy[0]], digest_of(self.s.set_dir / "si_fullbody_happy.png"))
        thigh = [a for a in lines if a.endswith("default--thigh/sad.png")]
        self.assertEqual(lines[thigh[0]], digest_of(self.s.set_dir / "thigh" / "si_fullbody_sad_thigh.png"))
        p = run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", "adv", "--unconverted")
        addresses = [l.split("  ")[0] for l in p.stdout.splitlines()]
        self.assertEqual(addresses, sorted(addresses))                         # address order

    def test_a_picture_exchanged_in_the_records_shows_at_exactly_its_two_addresses(self):
        """The check of criterion 2: in a scratch copy, the manifest and provenance entries of two full-body pictures are exchanged
        (every other entry of the two keys left alone); the build then ships the two pictures at each other's addresses."""
        self.build()
        before = self.listing()
        scratch = self.root / "scratch"
        shutil.copytree(self.wdir, scratch)
        sdir = scratch / "art" / "sprites" / "si" / "fullbody"

        def swap(prov):
            a, b = prov["production"]["happy"], prov["production"]["sad"]
            for field in ("sprite", "sha256"):
                a[field], b[field] = b[field], a[field]
        for name, change in (("provenance.json", swap),):
            data = json.loads((sdir / name).read_text(encoding="utf-8"))
            change(data)
            (sdir / name).write_text(json.dumps(data), encoding="utf-8")
        manifest = json.loads((sdir / "manifest.json").read_text(encoding="utf-8"))
        manifest["keys"]["happy"], manifest["keys"]["sad"] = manifest["keys"]["sad"], manifest["keys"]["happy"]
        manifest["entries"]["happy"]["full"], manifest["entries"]["sad"]["full"] = manifest["entries"]["sad"]["full"], manifest["entries"]["happy"]["full"]
        (sdir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.build(scratch)
        after = self.listing(scratch)
        changed = sorted(a for a in before if before[a] != after.get(a))
        self.assertEqual(len(changed), 2, changed)
        self.assertTrue(all(a.endswith("default--full/happy.png") or a.endswith("default--full/sad.png") for a in changed))
        self.assertEqual({before[changed[0]], before[changed[1]]}, {after[changed[0]], after[changed[1]]})
        self.assertEqual(set(before), set(after))

    def test_a_picture_the_world_file_names_and_the_folder_lacks_is_refused(self):
        self.build()
        (self.s.set_dir / "si_fullbody_happy.png").unlink()
        p = run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", "adv")
        self.assertEqual(p.returncode, 1)
        self.assertIn("missing", p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_a_game_that_is_not_built_or_has_an_unsafe_name_is_refused_and_nothing_is_written(self):
        before = sorted(p.relative_to(self.wdir).as_posix() for p in self.wdir.rglob("*"))
        for game in ("adv", "../x", "a b"):
            p = run("compare_packages.py", "pictures", "--world", str(self.wdir), "--game", game)
            self.assertNotEqual(p.returncode, 0, game)
            self.assertNotIn("Traceback", p.stderr, game)
        self.assertEqual(before, sorted(p.relative_to(self.wdir).as_posix() for p in self.wdir.rglob("*")))

    def test_two_worlds_with_the_same_pictures_print_the_same_lines(self):
        self.build()
        other = self.root / "other"
        shutil.copytree(self.wdir, other)
        self.assertEqual(self.listing(), self.listing(other))

    def test_a_world_with_two_fields_for_one_address_and_one_picture_counts_it_once(self):
        world = {"characters": [], "locations": {"Day": [{"name": "A castle", "url": "a.png"}, {"name": "A castle", "url": "a.png"}]}}
        (self.root / "a.png").write_bytes(b"x")
        self.assertEqual(len(cp.picture_list(world, self.root, unconverted=True)), 1)


if __name__ == "__main__":
    unittest.main()
