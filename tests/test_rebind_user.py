"""Seam: the rebind_user fix. In the named game only, a literal {{user}} in the named cards' text becomes the `to`
text; other cards, other games and the lore are untouched; the fidelity check accepts exactly that substitution."""
import copy, json, unittest
from pathlib import Path

import fixture  # puts scripts/ on the path

import build_world

FIX = {"kind": "rebind_user", "game": "adv", "cards": ["Aa.png"], "to": "Brenna"}
CFG = {
    "author": "a",
    "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"},
              "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "role": "r", "color": "c"}},
    "games": {"adv": {"worldName": "A", "main": ["aa"]}, "other": {"worldName": "O", "main": ["aa"]}},
    "fixes": [FIX],
}
RAW = {"Aa.png": {"name": "Aa", "description": "Aa meets {{user}}.", "scenario": "{{user}} arrives.",
                  "first_mes": "Hi {{user}}", "alternate_greetings": ["Yo {{user}}"]},
       "Bb.png": {"name": "Bb", "description": "Bb meets {{user}}."}}
LORE = [{"comment": "L", "key": ["k"], "content": "{{user}} lore", "uid": 1}]


def run(cfg, game):
    cards, lore, report = copy.deepcopy(RAW), copy.deepcopy(LORE), []
    lore = build_world.apply_fixes(cards, lore, cfg["fixes"], report, game, cfg["games"])
    draft, extract = build_world.build(Path("nonexistent-world"), game, cfg, cards, lore, report)
    return draft, extract, build_world.verify(draft, cfg, RAW, LORE, game)


class RebindUser(unittest.TestCase):
    def test_named_game_and_card_only(self):
        draft, extract, problems = run(CFG, "adv")
        by = {c["name"]: c for c in draft["characters"]}
        self.assertEqual(by["Aa"]["baseProfile"], "Aa meets Brenna.\n\nBrenna arrives.")
        self.assertEqual(extract["characters"]["aa"]["first_mes"], "Hi Brenna")
        self.assertEqual(extract["characters"]["aa"]["alternate_greetings"], ["Yo Brenna"])
        self.assertEqual(by["Bb"]["baseProfile"], "Bb meets {{user}}.")
        self.assertEqual(draft["loreEntries"][0]["content"], "{{user}} lore")
        self.assertEqual(problems, [])

    def test_other_game_keeps_the_placeholder(self):
        draft, _, problems = run(CFG, "other")
        self.assertIn("{{user}}", draft["characters"][0]["baseProfile"])
        self.assertEqual(problems, [])

    def test_fidelity_fails_on_any_other_difference(self):
        draft, _, _ = run(CFG, "adv")
        draft["characters"][0]["baseProfile"] += "!"
        self.assertTrue(any("profile differs" in p for p in build_world.verify(draft, CFG, RAW, LORE, "adv")))
        draft, _, _ = run(CFG, "adv")  # a shipped file that kept the placeholder is not what the fix declares
        draft["characters"][0]["baseProfile"] = "Aa meets {{user}}.\n\n{{user}} arrives."
        self.assertTrue(any("profile differs" in p for p in build_world.verify(draft, CFG, RAW, LORE, "adv")))

    def test_unknown_game_or_card_fails(self):
        for bad, word in (({"game": "nope"}, "nope"), ({"cards": ["Zz.png"]}, "Zz.png")):
            cfg = copy.deepcopy(CFG)
            cfg["fixes"] = [dict(FIX, **bad)]
            with self.assertRaises(SystemExit) as cm:
                run(cfg, "adv")
            self.assertIn(word, str(cm.exception))

    def test_rebind_and_replace_word_agree_in_both_orders(self):
        raw = {"Aa.png": {"name": "Aa", "description": "Brenna meets {{user}}."},
               "Bb.png": {"name": "Bb", "description": "Bb."}}
        word = {"kind": "replace_word", "from": "Brenna", "to": "Alice"}
        expected = {0: "Alice meets Brenna.", 1: "Alice meets Alice."}  # word first / rebind first
        for order, fixes in enumerate(([word, FIX], [FIX, word])):
            cfg = dict(copy.deepcopy(CFG), fixes=fixes)
            cards, report = copy.deepcopy(raw), []
            lore = build_world.apply_fixes(cards, [], fixes, report, "adv", cfg["games"])
            draft, _ = build_world.build(Path("nonexistent-world"), "adv", cfg, cards, lore, report)
            built = draft["characters"][0]["baseProfile"]
            self.assertEqual(built, expected[order], f"order {order}")
            self.assertEqual(build_world.verify(draft, cfg, raw, [], "adv"), [], f"order {order}")
            draft["characters"][0]["baseProfile"] = expected[1 - order]  # the other order's text must be rejected
            self.assertTrue(build_world.verify(draft, cfg, raw, [], "adv"), f"order {order}")


if __name__ == "__main__":
    unittest.main()
