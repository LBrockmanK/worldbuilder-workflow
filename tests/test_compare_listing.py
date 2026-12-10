"""compare_packages lists each differing JSON path of the packaged world file and manifest."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import compare_packages as cp


def side(world, manifest=None):
    return {"built": {}, "package": {"world": json.dumps(world), "manifest": json.dumps(manifest or {"a": 1}), "assets": []}}


class Listing(unittest.TestCase):
    def test_equal_packages_list_nothing(self):
        w = {"authorCredit": "x", "storyTriggers": [{"id": "e1", "name": "N"}]}
        self.assertEqual(cp.difference_listing(side(w), side(w)), [])

    def test_a_changed_field_is_listed_with_its_path_and_both_values(self):
        old = {"authorCredit": "adapted", "storyTriggers": [{"id": "e1", "hiddenFromPlayer": False}]}
        new = {"authorCredit": "ported", "storyTriggers": [{"id": "e1", "hiddenFromPlayer": True, "playerBlurb": "Open."}]}
        text = "\n".join(cp.difference_listing(side(old), side(new)))
        self.assertIn('authorCredit: "adapted" -> "ported"', text)
        self.assertIn("storyTriggers[e1].hiddenFromPlayer: false -> true", text)
        self.assertIn('storyTriggers[e1].playerBlurb: <absent> -> "Open."', text)

    def test_an_added_or_removed_list_element_is_listed_and_a_manifest_difference_too(self):
        old = {"storyTriggers": [{"id": "a"}]}
        new = {"storyTriggers": [{"id": "a"}, {"id": "b"}]}
        text = "\n".join(cp.difference_listing(side(old, {"v": 1}), side(new, {"v": 2})))
        self.assertIn("storyTriggers[b]: <absent> -> ", text)
        self.assertIn("manifest: 1 differing path(s)", text)
        self.assertIn("v: 1 -> 2", text)

    def test_a_long_value_is_cut(self):
        text = "\n".join(cp.difference_listing(side({"k": "x" * 500}), side({"k": "y"})))
        self.assertIn("...", text)
        self.assertLess(max(len(l) for l in text.splitlines()), 400)

    def test_long_strings_sharing_a_start_show_where_they_differ(self):
        base = "a" * 117
        old, new = {"authorCredit": base}, {"authorCredit": base + "; ported to Ainime by @CaptainBetty"}
        (line,) = cp.json_differences(old, new)
        left, right = line.split(" -> ")
        self.assertNotEqual(left.split(": ", 1)[1], right)
        self.assertIn("ported to Ainime", right)
        self.assertIn("...", right)

    def test_a_reordered_uniquely_labelled_list_names_the_order_change(self):
        old, new = [{"id": "a"}, {"id": "b"}], [{"id": "b"}, {"id": "a"}]
        self.assertEqual(cp.json_differences({"l": old}, {"l": new}), ["l: order changed: [a, b] -> [b, a]"])
        self.assertEqual(cp.json_differences({"l": old}, {"l": old}), [])

    def test_an_order_change_is_named_even_when_elements_are_added(self):
        ids = lambda *x: {"l": [{"id": i} for i in x]}
        moved = cp.json_differences(ids("a", "b"), ids("b", "c", "a"))
        self.assertEqual(len(moved), 2)
        self.assertTrue(any(l.startswith("l[c]: <absent>") for l in moved))
        self.assertTrue(any("order changed" in l for l in moved))
        kept = cp.json_differences(ids("a", "b"), ids("a", "c", "b"))
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].startswith("l[c]: <absent>"))

    def test_a_long_order_change_shows_where_the_sequences_differ(self):
        names = [f"label{i:02d}" for i in range(40)]
        swapped = names[:-2] + [names[-1], names[-2]]
        old, new = {"l": [{"id": n} for n in names]}, {"l": [{"id": n} for n in swapped]}
        (line,) = cp.json_differences(old, new)
        left, right = line.split("order changed: ", 1)[1].split(" -> ")
        self.assertNotEqual(left, right)
        self.assertTrue(left.startswith("...") and right.startswith("..."))
        self.assertIn("label39", left)

    def _order_sides(self, names, swapped):
        old, new = {"l": [{"id": n} for n in names]}, {"l": [{"id": n} for n in swapped]}
        (line,) = cp.json_differences(old, new)
        return line.split("order changed: ", 1)[1].split(" -> ")

    def test_long_realistic_labels_still_show_different_text_on_both_sides(self):
        names = [f"lore_{w}_of_boher_merryn_ythala_{i:02d}" for i, w in enumerate(["high_saintess"] * 40)]
        names[30], names[31] = "lore_alurine_of_helioth_adventurer", "lore_high_saint_of_boher_myron_ythala"
        swapped = list(names)
        swapped[36], swapped[37] = swapped[37], swapped[36]
        left, right = self._order_sides(names, swapped)
        self.assertNotEqual(left, right)
        self.assertIn(names[36], left)
        self.assertIn(names[37], right)
        self.assertLessEqual(max(len(left), len(right)), cp.CUT + 3)

    def test_labels_longer_than_the_context_budget_are_cut_after_the_difference_never_before(self):
        names = [f"{i:02d}_" + "x" * 50 for i in range(10)]
        swapped = list(names)
        swapped[5], swapped[6] = swapped[6], swapped[5]
        left, right = self._order_sides(names, swapped)
        self.assertNotEqual(left, right)
        self.assertIn(names[5], left)
        self.assertIn(names[6], right)
        huge = ["a" * 300, "b" * 300, "c" * 300]
        left, right = self._order_sides(huge, [huge[0], huge[2], huge[1]])
        self.assertNotEqual(left, right)
        self.assertIn(huge[1], left)
        self.assertIn(huge[2], right)

    def test_a_difference_hidden_by_json_escapes_is_still_shown(self):
        old = {"k": "a" * 200 + "\x00" * 20 + "X"}
        new = {"k": "a" * 200 + "\x00" * 20 + "Y"}
        (line,) = cp.json_differences(old, new)
        left, right = line.split(": ", 1)[1].split(" -> ")
        self.assertNotEqual(left, right)
        self.assertIn("X", left)
        self.assertIn("Y", right)


if __name__ == "__main__":
    unittest.main()
