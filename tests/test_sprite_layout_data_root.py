"""Quick Worlds move, Part 5 data-root fix: world.json `data_root` may leave the sprite folder but not the world folder."""
import json, tempfile, unittest
from unittest import mock
from pathlib import Path

import shared_layout_fixture as sf
import fixture
import sprite_layout


class DataRoot(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.wdir, self.s = sf.make_world(Path(t.name), exprs=["happy"])

    def open_with(self, data_root):
        w = self.s.root / "world.json"
        doc = json.loads(w.read_text(encoding="utf-8"))
        if data_root is None:
            doc.pop("data_root", None)
        else:
            doc["data_root"] = data_root
        w.write_text(json.dumps(doc), encoding="utf-8")
        return sprite_layout.open_world(self.wdir)

    def test_dotdot_to_the_world_folder_is_accepted_and_paths_resolve_against_it(self):
        lay = self.open_with("..")
        self.assertEqual(lay.data_root, self.wdir.resolve())
        self.assertEqual(lay._inside(lay.data_root, "art/x.png", "t"), (self.wdir / "art" / "x.png").resolve())

    def test_a_record_path_cannot_leave_the_data_root(self):
        lay = self.open_with("..")
        with self.assertRaises(SystemExit):
            lay._inside(lay.data_root, "../x.png", "t")

    def test_leaving_the_world_folder_is_a_named_refusal(self):
        for bad in ("../..", "../../x"):
            with self.assertRaises(SystemExit, msg=bad) as cm:
                self.open_with(bad)
            self.assertIn("data_root", str(cm.exception))
            self.assertIn("world folder", str(cm.exception))

    def test_absolute_and_drive_paths_are_refused_by_name(self):
        for bad in ("/abs", "C:/x", "C:x", chr(92) + "abs"):
            with self.assertRaises(SystemExit, msg=bad) as cm:
                self.open_with(bad)
            self.assertIn("data_root", str(cm.exception))

    def test_a_drive_qualified_path_is_named_as_such(self):
        for bad in ("/abs", "C:x"):
            with self.assertRaises(SystemExit, msg=bad) as cm:
                self.open_with(bad)
            self.assertIn("an absolute or drive-qualified path", str(cm.exception))

    def test_a_data_root_that_is_not_an_existing_folder_is_a_named_refusal(self):
        (self.wdir / "afile.txt").write_text("x", encoding="utf-8")
        for bad in ("../missing-folder", "../afile.txt"):
            with self.assertRaises(SystemExit, msg=bad) as cm:
                self.open_with(bad)
            self.assertIn("data_root", str(cm.exception))
            self.assertIn("not an existing folder", str(cm.exception))

    def test_a_data_root_that_path_resolution_rejects_is_a_named_refusal(self):
        nul = json.loads('"\\u0000"')
        for bad in ("..\\u0000".replace("\\u0000", nul), "..\\u0000/..".replace("\\u0000", nul),
                    "characters\\u0000/..".replace("\\u0000", nul)):
            with self.assertRaises(SystemExit, msg=repr(bad)) as cm:
                self.open_with(bad)
            self.assertIn("data_root", str(cm.exception))
            self.assertIn("NUL", str(cm.exception))

    def test_a_directory_check_that_raises_is_a_named_refusal(self):
        with mock.patch.object(Path, "is_dir", side_effect=PermissionError("denied")):
            with self.assertRaises(SystemExit) as cm:
                self.open_with("..")
        self.assertIn("data_root", str(cm.exception))
        self.assertIn("cannot be inspected", str(cm.exception))

    def test_a_base_given_in_another_spelling_is_not_refused(self):
        lay = self.open_with("..")
        base = lay.folder / "sprites" / ".."          # the same folder, spelled with a parent step
        self.assertEqual(lay._inside(base, "art/x.png", "t"), (lay.folder / "art" / "x.png").resolve())

    def test_a_path_leaving_the_base_but_not_the_world_hits_the_base_check(self):
        lay = self.open_with(".")
        with self.assertRaises(SystemExit) as cm:
            lay._inside(lay.data_root, "../x.png", "t")
        self.assertIn("outside its base folder", str(cm.exception))

    def test_the_default_is_the_sprite_folder(self):
        for v in (None, "."):
            self.assertEqual(self.open_with(v).data_root, self.s.root.resolve())


class DataRootBuild(unittest.TestCase):
    """A world whose data_root is ".." (the form the converter writes): a provenance `sprite` and a manifest file name are read against the
    sprite folder and the set folder, as the shared tool reads them (lock.py: a `sprite` field is relative to the world folder, i.e. the
    sprite folder); every other record path (rolls, inputs) is only compared as text by the reader, and is relative to the data root."""
    EXPRS = ["neutral", "happy"]

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.wdir, self.s = sf.make_world(Path(t.name), exprs=self.EXPRS)

    def sets(self, data_root):
        w = self.s.root / "world.json"
        doc = json.loads(w.read_text(encoding="utf-8"))
        doc["data_root"] = data_root
        w.write_text(json.dumps(doc), encoding="utf-8")
        return sprite_layout.open_world(self.wdir).sprite_sets("aa", self.EXPRS, None)

    def test_the_default_world_builds(self):
        self.assertTrue(self.sets("."))

    def test_the_same_world_builds_with_the_data_root_at_the_world_folder(self):
        self.assertEqual(self.sets(".."), self.sets("."))

    def test_a_missing_sprite_is_still_named_with_the_data_root_above(self):
        self.sets("..")
        for p in (self.s.root / "sprites").rglob("*_happy.png"):
            p.unlink()
        with self.assertRaises(SystemExit) as cm:
            self.sets("..")
        self.assertIn("missing", str(cm.exception))


class DataRootDrawnNeutral(unittest.TestCase):
    """A drawn expression's `input_images` name the drawn neutral relative to the data root (`art/sprites/...` for data_root ".."), while
    the neutral's own `sprite` field is relative to the sprite folder (`sprites/...`); the reader compares them as the shared tool does."""
    EXPRS = ["neutral", "happy"]

    def build(self, input_form, root=".."):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        wdir, s = sf.make_world(Path(t.name), exprs=self.EXPRS, chest="drawn")
        w = s.root / "world.json"
        doc = json.loads(w.read_text(encoding="utf-8"))
        doc["data_root"] = root
        w.write_text(json.dumps(doc), encoding="utf-8")

        def change(prov):
            for key, e in prov["drawn"]["chest"].items():
                if key != "neutral":
                    e["input_images"] = [input_form(e["input_images"][0])]
        s.edit_prov(change)
        return sprite_layout.open_world(wdir).sprite_sets("aa", self.EXPRS, None)

    def test_inputs_named_from_the_data_root_match_the_neutral(self):
        self.assertTrue(self.build(lambda sprite: "art/" + sprite))

    def test_inputs_named_from_the_sprite_folder_do_not_match_when_the_data_root_is_above(self):
        with self.assertRaises(SystemExit) as cm:
            self.build(lambda sprite: sprite)
        self.assertIn("do not name", str(cm.exception))

    def test_a_neutral_outside_the_data_root_is_a_named_refusal(self):
        with self.assertRaises(SystemExit) as cm:
            self.build(lambda sprite: sprite, root="characters")
        self.assertIn("data root", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
