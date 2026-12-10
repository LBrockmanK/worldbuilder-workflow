"""Seam: the world-level events.json. Each event may carry a "games" list; the build reads the file into each game's
story triggers (an entry without "games" reaches every game); a world with both events.json and authored triggers
fails; a character event without a justification fails the audit. Temporary folders only."""
import copy, json, tempfile, unittest
from pathlib import Path

import fixture
from fixture import SEGMENTS, clean_world_json

import audit_world
import build_world

CARDS = {"Aa.png": {"name": "Aa", "description": "Aa text."}}
CFG = {"author": "a", "segments": SEGMENTS,
       "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "role": "r", "color": "c"}},
       "games": {"one": {"worldName": "One", "main": ["aa"]}, "two": {"worldName": "Two", "main": ["aa"]}}}
EVENTS = [
    {"id": "evt_all", "name": "Shared", "triggerOnDay": 3, "promptInjection": "Everyone.", "recurring": False},
    {"id": "evt_one", "name": "Only one", "triggerOnDay": 4, "promptInjection": "One.", "recurring": False,
     "games": ["one"]},
    {"id": "evt_both", "name": "Listed twice", "triggerOnDay": 5, "promptInjection": "Both.", "recurring": True,
     "games": ["one", "two"]},
]


class EventsFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wdir = Path(self._tmp.name) / "a world"   # not under a folder named "worlds"
        self.wdir.mkdir(parents=True)

    def events(self, events=EVENTS):
        (self.wdir / "events.json").write_text(json.dumps(events), encoding="utf-8")

    def build(self, game):
        draft, _ = build_world.build(self.wdir, game, copy.deepcopy(CFG), copy.deepcopy(CARDS), [], [])
        return draft

    def ids(self, game):
        return [t["id"] for t in self.build(game)["storyTriggers"]]

    def test_games_list_limits_an_event_and_no_list_reaches_every_game(self):
        self.events()
        self.assertEqual(self.ids("one"), ["evt_all", "evt_one", "evt_both"])
        self.assertEqual(self.ids("two"), ["evt_all", "evt_both"])

    def test_games_key_does_not_reach_the_world_file(self):
        self.events()
        self.assertTrue(all("games" not in t for t in self.build("one")["storyTriggers"]))

    def test_unknown_game_in_an_event_fails(self):
        self.events([{**EVENTS[0], "games": ["three"]}])
        with self.assertRaises(SystemExit) as e:
            self.build("one")
        self.assertIn("evt_all", str(e.exception))
        self.assertIn("three", str(e.exception))

    def test_events_file_and_authored_triggers_together_fail(self):
        self.events()
        (self.wdir / "one").mkdir()
        (self.wdir / "one" / "authored.json").write_text(json.dumps({"storyTriggers": [EVENTS[0]]}), encoding="utf-8")
        with self.assertRaises(SystemExit) as e:
            self.build("one")
        self.assertIn("storyTriggers", str(e.exception))
        self.assertEqual(self.ids("two"), ["evt_all", "evt_both"])  # the other game has none of its own

    def test_authored_triggers_still_work_without_an_events_file(self):
        (self.wdir / "one").mkdir()
        (self.wdir / "one" / "authored.json").write_text(json.dumps({"storyTriggers": [EVENTS[0]]}), encoding="utf-8")
        self.assertEqual(self.ids("one"), ["evt_all"])

    def test_a_malformed_events_file_fails(self):
        (self.wdir / "events.json").write_text(json.dumps({"events": []}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.build("one")


def audit(world):
    return {c.number: c for c in audit_world.script_checks(world, {"segments": SEGMENTS})}


class Justification(unittest.TestCase):
    def world(self, **extra):
        w = clean_world_json()
        w["storyTriggers"].append({"id": "evt_caralynn", "name": "A headache", "triggerOnDay": 6,
                                   "promptInjection": "x", "recurring": False, "kind": "character", **extra})
        return w

    def test_a_character_event_without_a_justification_fails_naming_it(self):
        c = audit(self.world())[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("evt_caralynn", c.lines[0])
        self.assertIn("justification", c.lines[0])

    def test_blank_justification_fails(self):
        self.assertEqual(audit(self.world(justification="  "))[5].status, "FAIL")

    def test_a_justification_passes(self):
        self.assertEqual(audit(self.world(justification="The Fiends decide, not the player."))[5].status, "PASS")

    def test_an_event_that_is_not_a_character_event_needs_none(self):
        self.assertEqual(audit(clean_world_json())[5].status, "PASS")


class Shape(unittest.TestCase):
    def test_the_reference_shape_accepts_the_justification_and_kind_keys(self):
        ref = json.loads((build_world.REFERENCE_SHAPE).read_text(encoding="utf-8"))
        self.assertIn("storyTrigger", ref["optional"])
        self.assertLessEqual({"justification", "kind"}, set(ref["optional"]["storyTrigger"]))
        w = clean_world_json()
        w["storyTriggers"][0].update(kind="character", justification="Because.")
        self.assertEqual([l for l in build_world.shape_report(w) if "story trigger" in l], [])
        w["storyTriggers"][0]["mystery"] = 1
        self.assertTrue(any("mystery" in l for l in build_world.shape_report(w)))

    def test_the_reference_shape_accepts_playerBlurb_as_an_optional_text_key_of_a_story_trigger(self):
        w = clean_world_json()
        w["storyTriggers"][0]["playerBlurb"] = "The market opens on the square."
        self.assertEqual([l for l in build_world.shape_report(w) if "story trigger" in l], [])
        w["storyTriggers"][0]["playerBlurb"] = 5       # a value that is not text is still reported
        self.assertTrue(any("playerBlurb" in l and "str" in l for l in build_world.shape_report(w)))

    def test_the_scene_style_section_accepts_a_style_reference_and_does_not_need_one(self):
        w = clean_world_json()
        w["artStyle"]["vnScene"] = {"enabled": True, "style_prefix": "p", "style_suffix": "s", "negative_prompt": "n",
                                    "style_reference": "art/style/scene.png"}
        self.assertEqual([l for l in build_world.shape_report(w) if "vnScene" in l], [])
        del w["artStyle"]["vnScene"]["style_reference"]
        self.assertEqual([l for l in build_world.shape_report(w) if "vnScene" in l], [])
        w["artStyle"]["vnScene"]["style_reference"] = 5      # a value that is not text is reported
        self.assertTrue(any("vnScene" in l and "style_reference" in l and "str" in l for l in build_world.shape_report(w)))

    def test_the_scene_style_section_is_checked_against_its_reference_shape(self):
        w = clean_world_json()
        w["artStyle"]["vnScene"] = {"enabled": True, "style_prefix": "p", "style_suffix": "s", "negative_prompt": "n"}
        self.assertEqual([l for l in build_world.shape_report(w) if "vnScene" in l], [])
        w["artStyle"]["vnScene"]["enabled"] = "yes"
        self.assertTrue(any("vnScene" in l and "enabled" in l for l in build_world.shape_report(w)))
        w["artStyle"]["vnScene"] = {"enabled": True, "style_prefix": "p", "mystery": 1}
        text = " ".join(build_world.shape_report(w))
        self.assertIn("mystery", text)
        self.assertIn("style_suffix", text)


class Recurrence(unittest.TestCase):
    """The platform's recurrence field: "recurrence" is once, yearly, seasonal, weekly or interval, and "recurring" is
    true exactly for yearly (ainime-games.com script bundle)."""

    def world(self, **extra):
        w = clean_world_json()
        w["storyTriggers"][0].update(kind="world", **extra)
        return w

    def test_the_recurrence_keys_reach_the_world_file_unchanged(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        wdir = Path(tmp.name) / "a world"
        wdir.mkdir(parents=True)
        events = [{"id": "evt_w", "name": "Weekly", "triggerOnDay": 3, "promptInjection": "x", "recurring": False,
                   "recurrence": "weekly"},
                  {"id": "evt_y", "name": "Yearly", "triggerOnDay": 4, "promptInjection": "y", "recurring": True,
                   "recurrence": "yearly"}]
        (wdir / "events.json").write_text(json.dumps(events), encoding="utf-8")
        draft, _ = build_world.build(wdir, "one", copy.deepcopy(CFG), copy.deepcopy(CARDS), [], [])
        self.assertEqual([(t["recurrence"], t["recurring"]) for t in draft["storyTriggers"]],
                         [("weekly", False), ("yearly", True)])
        self.assertEqual([l for l in build_world.shape_report(draft) if "story trigger" in l], [])

    def test_every_platform_value_passes_with_its_matching_recurring_flag(self):
        for rec in ("once", "yearly", "seasonal", "weekly"):
            self.assertEqual(audit(self.world(recurrence=rec, recurring=(rec == "yearly")))[5].status, "PASS", rec)
        self.assertEqual(audit(self.world(recurrence="interval", recurring=False, recurrenceIntervalDays=3))[5].status,
                         "PASS")

    def test_an_event_without_the_field_still_passes(self):
        self.assertEqual(audit(self.world())[5].status, "PASS")

    def test_an_unknown_value_fails_naming_it(self):
        c = audit(self.world(recurrence="monthly", recurring=False))[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("monthly", " ".join(c.lines))

    def test_recurring_must_agree_with_the_recurrence(self):
        self.assertEqual(audit(self.world(recurrence="yearly", recurring=False))[5].status, "FAIL")
        self.assertEqual(audit(self.world(recurrence="seasonal", recurring=True))[5].status, "FAIL")

    def test_interval_needs_a_day_count_and_no_other_value_takes_one(self):
        self.assertEqual(audit(self.world(recurrence="interval", recurring=False))[5].status, "FAIL")
        self.assertEqual(audit(self.world(recurrence="weekly", recurring=False, recurrenceIntervalDays=7))[5].status,
                         "FAIL")


if __name__ == "__main__":
    unittest.main()
