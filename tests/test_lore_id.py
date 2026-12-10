"""Seam: a lore entry's id comes from its comment, or from its name when the comment is empty; the check fails and
names the entries when two derive one id or an id is empty; a fix addressed by the name finds the entry."""
import copy, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

CFG = {"author": "a", "cards": {}, "games": {"g": {"worldName": "W", "main": []}}}


def entry(uid, comment="", name="", **kw):
    return {"uid": uid, "comment": comment, "name": name, "key": [f"k{uid}"], "content": f"text {uid}", **kw}


def run(lore, fixes=()):
    cfg = {**CFG, "fixes": list(fixes)}
    report = []
    built = build_world.apply_fixes({}, copy.deepcopy(lore), cfg["fixes"], report, "g", cfg["games"])
    draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, built, report)
    return draft, build_world.verify(draft, cfg, {}, lore, "g")


class LoreId(unittest.TestCase):
    def test_empty_comments_use_names(self):
        draft, problems = run([entry(1, name="Character/Ref/Gwynn"), entry(2, name="Character/Ref/Aoife")])
        self.assertEqual([e["id"] for e in draft["loreEntries"]],
                         ["lore_character_ref_gwynn", "lore_character_ref_aoife"])
        self.assertEqual(problems, [])

    def test_same_derived_id_fails_and_names_both(self):
        _, problems = run([entry(1, name="Ref/A b"), entry(2, name="ref a-b")])
        self.assertEqual(len(problems), 1)
        self.assertIn("'Ref/A b'", problems[0])
        self.assertIn("'ref a-b'", problems[0])

    def test_empty_id_fails(self):
        _, problems = run([entry(1, name="///"), entry(2, name="ok")])
        self.assertTrue(any("empty id" in p and "'///'" in p for p in problems))

    def test_filled_comments_unchanged(self):
        draft, problems = run([entry(1, comment="The Coven", name="ignored"), entry(2, comment="Philia")])
        self.assertEqual([e["id"] for e in draft["loreEntries"]], ["lore_the_coven", "lore_philia"])
        self.assertEqual(problems, [])

    def test_fix_addressed_by_name(self):
        lore = [entry(1, name="Keep"), entry(2, name="Drop me"), entry(3, name="Retag")]
        fixes = [{"kind": "drop_lore_entry", "entry": "Drop me"},
                 {"kind": "remove_lore_keys", "entry": "Keep", "keys": ["k1"]}]
        draft, problems = run(lore, fixes)
        self.assertEqual([e["id"] for e in draft["loreEntries"]], ["lore_keep", "lore_retag"])
        self.assertEqual(draft["loreEntries"][0]["keywords"], [])
        self.assertEqual(problems, [])

    def test_disabled_entry_does_not_shadow_active_one(self):
        lore = [entry(1, comment="Foo"), entry(2, name="foo", disable=True)]
        cfg = {**CFG, "fixes": []}
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, copy.deepcopy(lore), [])
        self.assertEqual(build_world.verify(draft, cfg, {}, lore, "g"), [])
        draft["loreEntries"][0]["content"] = "changed"
        problems = build_world.verify(draft, cfg, {}, lore, "g")
        self.assertTrue(any("lore_foo: content differs" in p for p in problems))

    def test_availability_by_name(self):
        cfg = {**CFG, "lore_available_from_day": {"Late": 5}}
        draft, _ = build_world.build(Path("nonexistent-world"), "g", cfg, {}, [entry(1, name="Late")], [])
        self.assertEqual(draft["loreEntries"][0]["availableFromDay"], 5)


if __name__ == "__main__":
    unittest.main()
