"""Seam: the stored-path rule of the world builder. A path the world's settings store (the source folder, a rewrite, a
sprite manifest, a picture) that starts with `worlds/<name>/` is read inside the world folder with that prefix dropped,
any other relative path is read inside the world folder, and an absolute path or one that leaves the world folder is
refused. The world folder may sit under any name and in any folder."""
import contextlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import fixture  # puts scripts/ on the path

import build_world
import fullbody_build


class SourceDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wdir = Path(tmp.name) / "any folder"      # not under a folder named "worlds"
        self.wdir.mkdir()

    def test_the_worlds_prefix_is_dropped_and_the_path_is_read_inside_the_world_folder(self):
        self.assertEqual(build_world.resolve_source_dir(self.wdir, "worlds/w/source"), self.wdir / "source")
        self.assertEqual(build_world.resolve_source_dir(self.wdir, "worlds/another-name/source"), self.wdir / "source")

    def test_a_relative_path_without_the_prefix_is_read_inside_the_world_folder(self):
        self.assertEqual(build_world.resolve_source_dir(self.wdir, "source"), self.wdir / "source")
        self.assertEqual(build_world.resolve_source_dir(self.wdir, "./a/b"), self.wdir / "a" / "b")

    def test_absolute_is_refused(self):
        for value in (Path(self.wdir).anchor + "elsewhere" + "/src", "/elsewhere/src", "C:/elsewhere/src", "\\\\host\\share\\x"):
            with self.assertRaises(SystemExit, msg=value) as cm:
                build_world.resolve_source_dir(self.wdir, value)
            self.assertIn("absolute", str(cm.exception))

    def test_a_path_that_leaves_the_world_folder_is_refused(self):
        for value in ("../outside/source", "worlds/../../outside", "worlds/w/../../../x", "worlds/w/..", "a/../../x"):
            with self.assertRaises(SystemExit, msg=value) as cm:
                build_world.resolve_source_dir(self.wdir, value)
            self.assertIn("leaves the world folder", str(cm.exception))

    def test_dots_that_stay_inside_are_fine(self):
        self.assertEqual(build_world.resolve_source_dir(self.wdir, "a/../source"), self.wdir / "source")

    def test_a_link_that_resolves_outside_the_world_folder_is_refused(self):
        outside = self.wdir.parent / "outside"
        outside.mkdir()
        try:
            os.symlink(outside, self.wdir / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this machine may not create symbolic links")
        with self.assertRaises(SystemExit) as cm:
            fullbody_build.stored_path(self.wdir, "link/picture.png", "a picture")
        self.assertIn("a picture", str(cm.exception))
        self.assertIn("outside the world folder", str(cm.exception))

    def test_the_refusal_names_what_the_path_was_for(self):
        with self.assertRaises(SystemExit) as cm:
            fullbody_build.stored_path(self.wdir, "/x", "the manifest's neutral")
        self.assertIn("the manifest's neutral", str(cm.exception))

    def test_a_missing_or_empty_path_is_refused(self):
        for value in ("", "  ", None, 3):
            with self.assertRaises(SystemExit):
                fullbody_build.stored_path(self.wdir, value, "a picture")


class WorldFolderAnywhere(unittest.TestCase):
    """A world folder that does not sit under a folder named `worlds` builds, through the command line."""

    def test_main_builds_a_world_folder_under_another_name_and_check_reads_it_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            wdir = Path(tmp) / "my-game-world"
            (wdir / "source").mkdir(parents=True)
            (wdir / "source" / "book.json").write_text(json.dumps(
                {"entries": {"1": {"uid": 1, "comment": "Rule", "name": "", "key": ["k"], "content": "The law.", "constant": True}}}),
                encoding="utf-8")
            cfg = {"author": "a", "source_dir": "source", "lorebook": "book.json", "cards": {},
                   "games": {"g": {"worldName": "W", "main": []}}}
            (wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["build_world.py", "--world", str(wdir)]), contextlib.redirect_stdout(out):
                build_world.main()
            self.assertIn("0 problems", out.getvalue())
            self.assertIn("my-game-world/g:", out.getvalue())
            self.assertTrue((wdir / "g" / "world.json").is_file())
            self.assertTrue((wdir / "g" / "build-report.txt").is_file())

    def test_main_refuses_a_folder_with_no_config(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sys, "argv", ["build_world.py", "--world", tmp]):
            with self.assertRaises(SystemExit) as cm:
                build_world.main()
            self.assertIn("config.json", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
