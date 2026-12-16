"""Quick Worlds move, Part 5: the plugin's reader and the shared sprite tool read one documented layout the same way.

tests/shared_layout_samples/ holds three sprite folders that the shared tool itself wrote (see its README.txt): the set's manifest,
provenance record and pictures with real hashes, the character record and world.json. The reader must accept each of them whole, with
every check passing, and must stop at the same facts the tool's own checks stop at when one of them is broken. The tool is not
imported: only the files it wrote are read."""
import json, shutil, tempfile, unittest
from pathlib import Path

import fixture  # puts scripts/ on sys.path

import sprite_layout

SAMPLES = Path(__file__).resolve().parent / "shared_layout_samples"
EXPRS = ["neutral", "happy"]
STAY = " The character stays the same size as in Image 1, standing on the same ground line."


class Samples(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def copy(self, name, shipped=None, into=None):
        """A copy of one sample in a temporary world folder; each full-body prompt gets the line a method prompt has."""
        into = into or name
        shutil.copytree(SAMPLES / name, self.root / into)
        self.prov_path = self.root / into / "sprites" / "mira" / "default" / "provenance.json"
        prov = json.loads(self.prov_path.read_text(encoding="utf-8"))
        for key, entry in prov["production"].items():
            entry["prompt"] = f"Use case: x\nSubject: a tall woman.\nPose and expression: pose of {key}{'' if key == 'neutral' else STAY}\nStyle: y\n"
        self.prov_path.write_text(json.dumps(prov), encoding="utf-8")
        block = {"folder": into, "sprite_type": "full_body", **({"shipped": shipped} if shipped else {})}
        self.layout = sprite_layout.open_world(self.root, {sprite_layout.BLOCK: block})
        return self.layout

    def edit(self, change):
        prov = json.loads(self.prov_path.read_text(encoding="utf-8"))
        change(prov)
        self.prov_path.write_text(json.dumps(prov), encoding="utf-8")

    def test_a_set_with_a_drawn_chest_source_is_read_whole(self):
        sets = self.copy("drawn", {"chest": "drawn"}).sprite_sets("mira", EXPRS)
        self.assertEqual([s["name"] for s in sets], ["default", "default--thigh", "default--ankle", "default--full"])
        self.assertEqual(sets[0]["expressions"]["happy"], "drawn/sprites/mira/default/chest/drawn/mira_default_happy_chest.png")
        self.assertEqual(sets[3]["expressions"]["neutral"], "drawn/sprites/mira/default/mira_default_neutral.png")
        self.assertEqual(sets[0]["appearance"], "a tall woman with green hair")        # the character's identity line
        self.assertEqual(sets[1]["expressionPrompts"]["happy"], "pose of happy")

    def test_a_set_with_a_backdrop_picture_ships_either_chest_picture(self):
        sets = self.copy("backdrop", {"chest": "backdrop"}).sprite_sets("mira", EXPRS)
        self.assertEqual(sets[0]["expressions"]["neutral"], "backdrop/sprites/mira/default/chest/backdrop/mira_default_neutral_chest.png")
        self.assertEqual(sets[0]["appearance"], "a tall woman.")
        sets = self.copy("backdrop", {"chest": "cropped"}, into="cropped-copy").sprite_sets("mira", EXPRS)
        self.assertEqual(sets[0]["expressions"]["neutral"], "cropped-copy/sprites/mira/default/chest/mira_default_neutral_chest.png")

    def test_the_tools_own_edits_of_a_record_are_stopped_by_the_same_checks(self):
        self.copy("drawn", {"chest": "drawn"})
        self.edit(lambda p: p["production"]["happy"]["normalisation"].update(roll="diagnostics/other.png"))
        with self.assertRaises(SystemExit) as cm:
            self.layout.sprite_sets("mira", EXPRS)
        self.assertIn("roll", str(cm.exception))
        self.edit(lambda p: p["production"]["happy"]["normalisation"].update(roll=p["production"]["happy"]["source_roll"]))
        self.edit(lambda p: p["production"]["happy"]["normalisation"]["neutral"].update(digest="d" * 64))
        with self.assertRaises(SystemExit) as cm:
            self.layout.sprite_sets("mira", EXPRS)
        self.assertIn("neutral", str(cm.exception))

    def test_a_drawn_expression_names_the_drawn_neutral_in_the_tools_own_records(self):
        self.copy("drawn", {"chest": "drawn"})
        self.edit(lambda p: p["drawn"]["chest"]["happy"].update(input_sha256=["0" * 64]))
        with self.assertRaises(SystemExit) as cm:
            self.layout.sprite_sets("mira", EXPRS)
        self.assertIn("neutral", str(cm.exception))

    def test_an_expression_kept_from_an_earlier_neutral_passes_and_a_broken_map_stops(self):
        layout = self.copy("kept")
        rec = layout.character("mira")
        s = sprite_layout._Set(layout, "mira", "default", rec, layout.folder / "sprites" / "mira" / "default")
        for key in EXPRS:
            layout._check_full(s, key)
        for change, needle in ((lambda p: p["production"]["neutral"]["kept_from_earlier_neutral"]["happy"].update(position=1), "earlier"),
                               (lambda p: p["production"]["happy"]["normalisation"]["neutral"].update(record="x/other.norm.json"), "neutral")):
            original = self.prov_path.read_text(encoding="utf-8")
            self.edit(change)
            s = sprite_layout._Set(layout, "mira", "default", rec, layout.folder / "sprites" / "mira" / "default")
            with self.assertRaises(SystemExit) as cm:
                layout._check_full(s, "happy")
            self.assertIn(needle, str(cm.exception))
            self.prov_path.write_text(original, encoding="utf-8")

    def test_a_picture_the_tool_locked_is_stopped_when_its_bytes_change(self):
        self.copy("drawn", {"chest": "drawn"})
        picture = self.root / "drawn" / "sprites" / "mira" / "default" / "thigh" / "mira_default_happy_thigh.png"
        picture.write_bytes(picture.read_bytes() + b"x")
        with self.assertRaises(SystemExit) as cm:
            self.layout.sprite_sets("mira", EXPRS)
        self.assertIn("hash", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
