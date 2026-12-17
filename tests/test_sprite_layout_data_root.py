"""Quick Worlds move, Part 5 data-root fix: world.json `data_root` may leave the sprite folder but not the world folder."""
import json, tempfile, unittest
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

    def test_the_default_is_the_sprite_folder(self):
        for v in (None, "."):
            self.assertEqual(self.open_with(v).data_root, self.s.root.resolve())


if __name__ == "__main__":
    unittest.main()
