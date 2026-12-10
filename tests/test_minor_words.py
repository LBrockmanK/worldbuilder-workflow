"""Seam: script check 6, no minor word in the same sentence as the player (standard 11). A flagged case, an exempt case
and a clean case, plus the cases that must not flag."""
import unittest

import fixture
from fixture import SEGMENTS, clean_world_json

import audit_world


def check6(world, **audit):
    checks = {c.number: c for c in audit_world.script_checks(world, {"segments": SEGMENTS, "audit": audit})}
    return checks[6]


def world_with(text):
    w = clean_world_json()
    w["characters"][0]["baseProfile"] = text
    return w


class MinorWords(unittest.TestCase):
    def test_a_clean_world_passes(self):
        self.assertEqual(check6(clean_world_json()).status, "PASS")

    def test_a_minor_word_beside_the_player_is_flagged_naming_the_field_and_text(self):
        for text in ("Aa guards {{user}}, the adopted child of the house.",
                     "The player is her little brother.",
                     "Aa remembers when the player was young.",
                     "Aa teaches the Player's party, and the kids learn fast."):
            c = check6(world_with(text))
            self.assertEqual(c.status, "FAIL", text)
            self.assertIn("characters[Aa].baseProfile", c.lines[0])

    def test_a_minor_word_in_another_sentence_is_not_flagged(self):
        self.assertEqual(check6(world_with("Aa was a child once. She guards the player now.")).status, "PASS")

    def test_whole_words_only(self):
        self.assertEqual(check6(world_with("Aa walks with the player past the childhood home and the minority.")).status,
                         "PASS")

    def test_an_exempt_sentence_is_skipped_and_only_that_sentence(self):
        sentence = "If the player listens, Aa says that no child goes hungry."
        self.assertEqual(check6(world_with(sentence), minor_exempt=[sentence]).status, "PASS")
        self.assertEqual(check6(world_with(sentence + " The player is a child."), minor_exempt=[sentence]).status, "FAIL")
        self.assertEqual(check6(world_with(sentence)).status, "FAIL")

    def test_an_exemption_matches_the_whole_sentence_only(self):
        sentence = "If the player listens, Aa says that no child goes hungry."
        self.assertEqual(check6(world_with(sentence), minor_exempt=["no child goes hungry"]).status, "FAIL")
        self.assertEqual(check6(world_with(sentence), minor_exempt=[""]).status, "FAIL")
        self.assertEqual(check6(world_with(sentence), minor_exempt=["  " + sentence.replace(" ", "  ") + " "]).status, "PASS")

    def test_a_closing_quote_or_bracket_ends_the_sentence(self):
        self.assertEqual(check6(world_with('"A child left." You arrive.')).status, "PASS")
        self.assertEqual(check6(world_with("(A child left.) The player arrives.")).status, "PASS")
        self.assertEqual(check6(world_with('"A child left." The player arrived as a child.')).status, "FAIL")

    def test_a_title_abbreviation_does_not_end_the_sentence(self):
        for text in ("Dr. Aa tends the player, a young adventurer.", "St. Aa greets the player, a child of the town."):
            self.assertEqual(check6(world_with(text)).status, "FAIL", text)
        self.assertEqual(check6(world_with("Mr. Aa and Mrs. Bb meet the player. A child waits.")).status, "PASS")

    def test_a_second_person_reference_counts_as_the_player(self):
        for text in ("You were adopted as a child.", "Aa raised your sister, a kid.", "The house is yours, a young heir's gift.",
                     "Aa sees yourself as a minor noble."):
            c = check6(world_with(text))
            self.assertEqual(c.status, "FAIL", text)
            self.assertIn("characters[Aa].baseProfile", c.lines[0])

    def test_boy_girl_and_little_one_are_minor_words(self):
        for text in ("{{user}} is a boy of the village.", "The player was a girl of the guild.", "Aa calls the player boys' friend.",
                     "Aa says the girls follow the player.", "Aa calls the player her little one."):
            self.assertEqual(check6(world_with(text)).status, "FAIL", text)

    def test_a_bare_little_beside_the_player_is_not_flagged(self):
        for text in ("The player looks a little tired.", "You are a little late."):
            self.assertEqual(check6(world_with(text)).status, "PASS", text)

    def test_second_person_words_are_whole_words_only(self):
        self.assertEqual(check6(world_with("Aa and the youth of Yourtown were a child once.")).status, "PASS")


if __name__ == "__main__":
    unittest.main()
