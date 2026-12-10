"""Seam: a card folded into a lore entry takes its start day from the card's config entry, and is available from day 1 without one."""
import unittest
from pathlib import Path

import fixture  # noqa: F401  (puts scripts/ on the path)
import build_world


class FoldedCardDay(unittest.TestCase):
    def build(self, fold_spec):
        cfg = {"cards": {"Fold.png": dict({"as": "fold", "keywords": ["Fold"]}, **fold_spec)},
               "author": "t", "games": {"g": {"worldName": "Test World", "main": []}}}
        cards = {"Fold.png": {"name": "Fold", "description": "A folded card."}}
        world, _ = build_world.build(Path("nonexistent-world"), "g", cfg, cards, [], [])
        return [e for e in world["loreEntries"] if e["id"] == "card_fold"][0]

    def test_availableFromDay_in_the_config_entry_is_used(self):
        self.assertEqual(self.build({"availableFromDay": 21})["availableFromDay"], 21)

    def test_default_is_day_one(self):
        self.assertEqual(self.build({})["availableFromDay"], 1)


if __name__ == "__main__":
    unittest.main()
