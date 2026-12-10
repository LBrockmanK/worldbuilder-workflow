"""Seam: the export standard's required fields. audit_world.require_export_fields refuses a world whose settingSummary is
empty or missing, and a full-body world whose stage block lacks mode, spriteFraming or spriteShape; the refusal names the
world and the field. A square world is not asked for a stage block. The release command and `audit_world.py script`
call it, so a refused world is never packaged. Temporary folders only."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

import fixture
from fixture import clean_world_json

import audit_world

FULL_BODY = {"sprite_type": "full_body"}
STAGE_FIELDS = ("mode", "spriteFraming", "spriteShape")
STAGE = {"mode": "stage", "spriteFraming": "full", "spriteShape": "portrait"}


def complete_world() -> dict:
    return {**clean_world_json(), "stage": dict(STAGE)}


class RequiredFields(unittest.TestCase):
    def refusal(self, world, art):
        with self.assertRaises(SystemExit) as cm:
            audit_world.require_export_fields(world, "worlds/w/g/world.json", art)
        return str(cm.exception)

    def test_a_complete_full_body_world_passes(self):
        audit_world.require_export_fields(complete_world(), "worlds/w/g/world.json", FULL_BODY)

    def test_an_empty_setting_summary_is_refused_naming_world_and_field(self):
        for value in ("", "  \n"):
            w = complete_world()
            w["settingSummary"] = value
            text = self.refusal(w, FULL_BODY)
            self.assertIn("worlds/w/g/world.json", text)
            self.assertIn("settingSummary", text)

    def test_a_missing_setting_summary_is_refused_for_a_square_world_too(self):
        w = clean_world_json()
        del w["settingSummary"]
        self.assertIn("settingSummary", self.refusal(w, {}))

    def test_the_required_stage_fields_are_the_three_the_standard_names(self):
        self.assertEqual(tuple(audit_world.STAGE_REQUIRED), STAGE_FIELDS)

    def test_each_missing_stage_field_is_refused_naming_it(self):
        for field in STAGE_FIELDS:
            w = complete_world()
            del w["stage"][field]
            text = self.refusal(w, FULL_BODY)
            self.assertIn(f"stage.{field}", text)
            self.assertIn("worlds/w/g/world.json", text)
            others = [f for f in STAGE_FIELDS if f != field]
            for other in others:
                self.assertNotIn(f"stage.{other} is missing", text)

    def test_a_full_body_world_with_no_stage_block_is_refused_for_all_three(self):
        w = clean_world_json()
        text = self.refusal(w, FULL_BODY)
        for field in STAGE_FIELDS:
            self.assertIn(f"stage.{field}", text)

    def test_a_square_world_without_a_stage_block_passes(self):
        audit_world.require_export_fields(clean_world_json(), "worlds/w/g/world.json", {})


class StandaloneFileAudit(unittest.TestCase):
    """`audit_world.py script --file` finds art.json beside the file first, then one level up."""
    TOOL = Path(audit_world.__file__).resolve()

    def run_script(self, folder):
        return subprocess.run([sys.executable, "-I", str(self.TOOL), "script", "--file", str(folder / "world.json")],
                              capture_output=True, text=True)

    def standalone(self, art_in_file_folder):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        folder = root / "game"
        folder.mkdir()
        (folder / "world.json").write_text(json.dumps(clean_world_json()), encoding="utf-8")
        (folder if art_in_file_folder else root).joinpath("art.json").write_text(json.dumps(FULL_BODY), encoding="utf-8")
        return folder

    def test_a_world_folder_with_a_game_is_audited_with_its_art_beside_the_config(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "g").mkdir()
        (root / "config.json").write_text(json.dumps({"games": {"g": {}}}), encoding="utf-8")
        (root / "art.json").write_text(json.dumps(FULL_BODY), encoding="utf-8")
        (root / "g" / "world.json").write_text(json.dumps(clean_world_json()), encoding="utf-8")
        p = subprocess.run([sys.executable, "-I", str(self.TOOL), "script", "--world", str(root), "--game", "g"],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("stage.mode", p.stderr)

    def test_a_standalone_full_body_world_missing_its_stage_fields_is_refused_with_art_beside_the_file(self):
        p = self.run_script(self.standalone(True))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("stage.mode", p.stderr)

    def test_the_same_refusal_with_art_one_level_up(self):
        p = self.run_script(self.standalone(False))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("stage.mode", p.stderr)


if __name__ == "__main__":
    unittest.main()
