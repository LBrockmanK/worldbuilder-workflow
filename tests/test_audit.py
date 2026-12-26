"""Seam: the script audit. Each of the five checks fails on one planted fault and passes without it; the world's
own strip strings and a patterns file are flagged; names missing from a mood or a year context are reported; the
config's audit block silences a false positive; a segment mismatch names both lists; reports are new timestamped
files that open with the world file's digest. Temporary folders only."""
import json, subprocess, sys, tempfile, unicodedata, unittest
from datetime import datetime, timezone
from pathlib import Path

import fixture
from fixture import SEGMENTS, clean_world_json

import audit_world


def run(world, config=None, **kw):
    config = {"segments": SEGMENTS, **(config or {})}
    return {c.number: c for c in audit_world.script_checks(world, config, **kw)}


class Checks(unittest.TestCase):
    def test_a_clean_world_passes_every_check(self):
        checks = run(clean_world_json())
        for n, c in checks.items():
            self.assertEqual((n, c.status, c.lines), (n, "PASS", []))

    def test_genre_line_outside_the_genre_field_fails_naming_field_and_text(self):
        w = clean_world_json()
        w["characters"][0]["baseProfile"] += " [Genre: Dark Fantasy, Political Intrigue]"
        c = run(w)[1]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("characters[Aa].baseProfile", c.lines[0])
        self.assertIn("[Genre: Dark Fantasy", c.lines[0])
        self.assertEqual(run(clean_world_json())[1].status, "PASS")  # the genre field itself may hold the form

    def test_each_generic_bracketed_form_is_flagged(self):
        for marker in audit_world.GENRE_MARKERS:
            w = clean_world_json()
            w["settingSummary"] += f" {marker} something]"
            self.assertEqual(run(w)[1].status, "FAIL", marker)

    def test_a_game_scoped_remove_text_string_is_flagged_in_the_games_it_names(self):
        w = clean_world_json()
        w["loreEntries"][0]["content"] += " Realm lore for all cards."
        cfg = {"fixes": [{"kind": "remove_text", "text": "Realm lore for all cards.", "cards": ["Aa.png"], "count": 1,
                          "games": ["noble"]}]}
        self.assertEqual(run(w, cfg, game="noble")[1].status, "FAIL")
        self.assertEqual(run(w, cfg, game="adventurer")[1].status, "PASS")
        self.assertEqual(run(w, cfg)[1].status, "PASS")

    def test_the_event_keys_are_checked_on_the_tracked_file_not_on_the_shipped_one(self):
        w = clean_world_json()
        del w["storyTriggers"][0]["kind"]
        self.assertEqual(run(w)[5].status, "FAIL")
        self.assertEqual(run(w, event_keys=False)[5].status, "PASS")
        w["calendarConfig"]["daysPerSeason"] = 28  # every other calendar rule still applies to the shipped file
        self.assertEqual(run(w, event_keys=False)[5].status, "FAIL")

    def test_bespoke_string_named_by_a_remove_text_fix_is_flagged(self):
        w = clean_world_json()
        w["loreEntries"][0]["content"] += " Realm lore for all cards."
        self.assertEqual(run(w)[1].status, "PASS")
        cfg = {"fixes": [{"kind": "remove_text", "text": "Realm lore for all cards.", "cards": ["Aa.png"], "count": 1}]}
        c = run(w, cfg)[1]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("loreEntries[lore_castle].content", c.lines[0])

    def test_patterns_file_flags_the_same_for_a_file_with_no_fix_list(self):
        w = clean_world_json()
        w["characters"][1]["appearance"] += " (Setting: Realm)"
        with tempfile.TemporaryDirectory() as tmp:
            pat = Path(tmp) / "patterns.txt"
            pat.write_text("(Setting: Realm)\n\n", encoding="utf-8")
            patterns = audit_world.read_patterns(pat)
        self.assertEqual(patterns, ["(Setting: Realm)"])
        c = run(w, patterns=patterns)[1]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("characters[Bb].appearance", c.lines[0])

    def test_working_document_wording_fails_and_exemption_silences_it(self):
        w = clean_world_json()
        w["initialStoryArc"] = "Play the scene as her alternate greeting sets it."
        c = run(w)[2]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("initialStoryArc", c.lines[0])
        self.assertIn("alternate greeting", c.lines[0])
        exempt = {"audit": {"exempt_phrases": ["alternate greeting", "greeting"]}}
        self.assertEqual(run(w, exempt)[2].status, "PASS")

    def test_default_phrase_list_is_each_flagged_and_additions_are_added(self):
        for phrase in audit_world.DEFAULT_PHRASES:
            w = clean_world_json()
            w["settingSummary"] += f" Mind the {phrase} here."
            self.assertEqual(run(w)[2].status, "FAIL", phrase)
        w = clean_world_json()
        w["settingSummary"] += " The widget is described."
        self.assertEqual(run(w)[2].status, "PASS")
        self.assertEqual(run(w, {"audit": {"phrases": ["widget"]}})[2].status, "FAIL")

    def test_missing_name_in_a_mood_and_in_a_year_context_is_reported_not_failed(self):
        w = clean_world_json()
        w["moods"] = [{"name": "Dread", "description": "The air thickens when Zorblat walks in."}]
        w["yearContexts"] = {"1": "The year Queen Mavis arrived."}
        c = run(w)[3]
        text = "\n".join(c.lines)
        self.assertEqual(c.status, "REPORT")
        self.assertIn('"Zorblat" first in moods[Dread].description', text)
        self.assertIn("Mavis", text)
        self.assertIn("yearContexts.1", text)
        self.assertEqual(audit_world.failures(audit_world.script_checks(w, {"segments": SEGMENTS})), [])

    def test_known_names_exemption_and_cast_lore_matches_silence_a_name(self):
        w = clean_world_json()
        w["moods"] = [{"name": "Dread", "description": "The air thickens when Zorblat walks in near Cole."}]
        self.assertEqual(run(w)[3].status, "REPORT")
        silenced = run(w, {"audit": {"known_names": ["Zorblat"]}})[3]
        self.assertEqual((silenced.status, silenced.lines), ("PASS", []))

    def test_sentence_initial_common_words_are_not_names(self):
        w = clean_world_json()
        w["settingSummary"] += " The castle is old. Every guard knows it. Then the market opens."
        self.assertEqual(run(w)[3].status, "PASS")

    def test_colours_outside_the_range_or_repeated_fail(self):
        w = clean_world_json()
        w["characters"][0]["color"] = "text-red-500"  # defined by the platform, but outside shades 300 to 400
        c = run(w)[4]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("characters[Aa].color", c.lines[0])
        w["characters"][0]["color"] = "text-blue-400"  # now equal to Bb's
        c = run(w)[4]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("shared by Aa, Bb", c.lines[0])
        w["characters"][0]["color"] = "c"
        self.assertEqual(run(w)[4].status, "FAIL")

    def test_a_colour_class_the_platform_stylesheet_does_not_define_fails_naming_the_character(self):
        for undefined in ("text-neutral-400", "text-brown-300"):
            w = clean_world_json()
            w["characters"][0]["color"] = undefined
            c = run(w)[4]
            self.assertEqual(c.status, "FAIL", undefined)
            self.assertIn("characters[Aa].color", c.lines[0])
            self.assertIn(undefined, c.lines[0])
            self.assertIn("stylesheet", c.lines[0])
        for defined in ("text-blue-300", "text-yellow-400", "text-zinc-400", "text-emerald-300", "text-zinc-300", "text-neutral-300"):
            w = clean_world_json()
            w["characters"][0]["color"] = defined
            self.assertEqual(run(w)[4].status, "PASS", defined)

    def test_the_defined_classes_come_from_a_data_file_with_its_source_and_date(self):
        data = json.loads(audit_world.PLATFORM_COLOURS_FILE.read_text(encoding="utf-8"))
        self.assertTrue(data["source"].startswith("https://ainime-games.com/build/assets/app-"))
        self.assertRegex(data["read"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(data["classes"]["blue"], ["300", "400", "600"])
        self.assertIn("300", data["classes"]["zinc"])
        self.assertEqual(data["classes"]["neutral"], ["300"])
        self.assertEqual(data["additions"][0]["read"], "2026-11-16")
        self.assertEqual(data["additions"][0]["added"], ["text-zinc-300", "text-neutral-300"])
        self.assertEqual(audit_world.PLATFORM_COLOURS, {f"text-{h}-{s}" for h, shades in data["classes"].items() for s in shades})

    def test_a_colour_is_unique_across_the_whole_cast_of_the_config_not_only_this_games_file(self):
        cards = {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "color": "text-red-300"},
                 "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "color": "text-blue-400"},
                 "Only-in-the-other-game.png": {"as": "character", "id": "zz", "name": "Zz", "games": ["other"],
                                                "color": "text-red-300"},
                 "Fold.png": {"as": "fold", "into": "setting"}}
        def tracked():  # the tracked world file carries each character's cardId
            w = clean_world_json()
            for ch, cid in zip(w["characters"], ("aa", "bb")):
                ch["cardId"] = cid
            return w
        c = run(tracked(), {"cards": cards})[4]
        self.assertEqual(c.status, "FAIL")
        self.assertIn('colour "text-red-300" is shared by Aa, Zz', c.lines[0])
        cards["Only-in-the-other-game.png"]["color"] = "text-green-300"
        self.assertEqual(run(tracked(), {"cards": cards})[4].status, "PASS")
        cards["Only-in-the-other-game.png"]["color"] = "text-red-500"  # a card the world file does not hold is checked too
        self.assertEqual(run(tracked(), {"cards": cards})[4].status, "FAIL")

    def test_a_world_file_without_card_ids_is_checked_on_its_own_characters_only(self):
        cards = {"Only.png": {"as": "character", "id": "only", "name": "Only", "color": "text-red-500"},
                 "Other.png": {"as": "character", "id": "other", "name": "Other", "color": "text-green-300"}}
        w = clean_world_json()
        w["characters"][0].update(name="Only", color="text-green-300")  # no cardId: never merged into the card by name
        self.assertEqual(run(w, {"cards": cards})[4].status, "PASS")
        w["characters"][0]["cardId"] = "only"  # with the id the card's entry is replaced and shares green with Other's card
        self.assertEqual(run(w, {"cards": cards})[4].status, "FAIL")

    def test_two_characters_sharing_a_name_are_two_characters_for_the_colour_check(self):
        cards = {"Aa.png": {"as": "character", "id": "aa", "name": "Aa", "color": "text-red-300"},
                 "Bb.png": {"as": "character", "id": "bb", "name": "Bb", "color": "text-blue-400"},
                 "Aa-local.png": {"as": "character", "id": "aa2", "name": "Aa", "color": "text-red-300"}}
        w = clean_world_json()
        w["characters"].append({**w["characters"][0], "color": "text-red-300"})  # the world holds both Aa characters
        for ch, cid in zip(w["characters"], ("aa", "bb", "aa2")):
            ch["cardId"] = cid
        c = run(w, {"cards": cards})[4]
        self.assertEqual(c.status, "FAIL")
        self.assertIn('colour "text-red-300" is shared by Aa, Aa', c.lines[0])
        cards["Aa-local.png"]["color"] = "text-green-300"
        w["characters"][2]["color"] = "text-green-300"
        self.assertEqual(run(w, {"cards": cards})[4].status, "PASS")
        w2 = clean_world_json()  # no config cards: two same-name characters in the world file alone
        w2["characters"].append({**w2["characters"][0], "color": "text-red-300"})
        self.assertEqual(run(w2)[4].status, "FAIL")
        w2["characters"][2]["color"] = "text-green-300"
        self.assertEqual(run(w2)[4].status, "PASS")

    def test_a_game_that_exports_one_of_two_same_name_cards_is_matched_by_the_cards_id(self):
        cards = {"First.png": {"as": "character", "id": "first", "name": "Same", "color": "text-red-300"},
                 "Second.png": {"as": "character", "id": "second", "name": "Same", "color": "text-green-300", "games": ["g"]}}
        cards["First.png"]["games"] = ["other"]
        for colour, status in (("text-red-300", "FAIL"), ("text-green-300", "PASS")):
            w = clean_world_json()
            w["characters"] = [{**w["characters"][0], "name": "Same", "color": colour, "cardId": "second"}]
            c = run(w, {"cards": cards})[4]
            self.assertEqual(c.status, status, (colour, c.lines))

    def test_calendar_days_per_season_fails(self):
        w = clean_world_json()
        w["calendarConfig"]["daysPerSeason"] = 28
        c = run(w)[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("daysPerSeason", c.lines[0])

    def test_segment_mismatch_names_both_lists(self):
        w = clean_world_json()
        w["calendarConfig"]["daySegments"] = ["Morning", "Afternoon", "Evening", "Night"]
        c = run(w)[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("'Night'", c.lines[0])
        self.assertIn("'Morning', 'Afternoon', 'Evening']", c.lines[0])

    def test_coupled_fields_must_use_the_declared_keys(self):
        for edit in (lambda w: w["calendarConfig"]["weatherPools"]["Spring"].update(Night=["x"]),
                     lambda w: w["artStyle"]["background"]["time_contexts"].pop("evening"),
                     lambda w: w["locations"].update(Night=[])):
            w = clean_world_json()
            edit(w)
            self.assertEqual(run(w)[5].status, "FAIL")

    def test_malformed_missing_or_empty_coupled_structures_fail(self):
        edits = {
            "a weather pool that is a list": lambda w: w["calendarConfig"]["weatherPools"].update(Spring=["clear"]),
            "a season missing from the weather pools": lambda w: w["calendarConfig"]["weatherPools"].pop("Winter"),
            "no weather pools at all": lambda w: w["calendarConfig"].pop("weatherPools"),
            "time_contexts as a string": lambda w: w["artStyle"]["background"].update(time_contexts="light"),
            "time_contexts missing": lambda w: w["artStyle"]["background"].pop("time_contexts"),
            "locations as a list": lambda w: w.update(locations=[]),
            "locations empty": lambda w: w.update(locations={}),
            "locations missing": lambda w: w.pop("locations"),
        }
        for label, edit in edits.items():
            w = clean_world_json()
            edit(w)
            c = run(w)[5]
            self.assertEqual(c.status, "FAIL", label)

    def test_every_story_trigger_declares_a_kind_from_the_fixed_set(self):
        for kind in audit_world.TRIGGER_KINDS:
            w = clean_world_json()
            w["storyTriggers"][0]["kind"] = kind
            w["storyTriggers"][0]["justification"] = "It is an appointment made before the story starts."
            self.assertEqual(run(w)[5].status, "PASS", kind)
        self.assertEqual(sorted(audit_world.TRIGGER_KINDS), ["character", "opening", "quest", "world"])
        for label, edit in (("no kind", lambda t: t.pop("kind")), ("an unknown kind", lambda t: t.update(kind="side")),
                            ("an empty kind", lambda t: t.update(kind=""))):
            w = clean_world_json()
            edit(w["storyTriggers"][0])
            c = run(w)[5]
            self.assertEqual(c.status, "FAIL", label)
            self.assertIn("evt_market", c.lines[0])
            self.assertIn("kind", c.lines[0])

    def test_a_character_event_needs_its_justification(self):
        w = clean_world_json()
        w["storyTriggers"][0]["kind"] = "character"
        self.assertEqual(run(w)[5].status, "FAIL")
        w["storyTriggers"][0]["justification"] = "  "
        self.assertEqual(run(w)[5].status, "FAIL")

    def test_a_visible_event_needs_player_text_and_every_event_a_recurrence(self):
        for label, edit in (("no player text", lambda t: t.pop("playerBlurb")),
                            ("empty player text", lambda t: t.update(playerBlurb="")),
                            ("white space only", lambda t: t.update(playerBlurb=" "+chr(9)+chr(10)+" ")),
                            ("player text that is not text", lambda t: t.update(playerBlurb=["The market opens."])),
                            ("hidden flag that is not true", lambda t: (t.pop("playerBlurb"), t.update(hiddenFromPlayer="yes")))):
            w = clean_world_json()
            edit(w["storyTriggers"][0])
            c = run(w)[7]
            self.assertEqual(c.status, "FAIL", label)
            self.assertIn("evt_market", c.lines[0], label)
            self.assertIn("playerBlurb", c.lines[0], label)

    def test_player_text_of_only_invisible_characters_fails(self):
        for label, text in (("zero-width space", chr(0x200b)), ("control character", chr(7)),
                            ("mixed invisible", " " + chr(0x200b) + chr(0xfeff) + chr(7)),
                            ("variation selector", chr(0xfe0f)), ("combining grapheme joiner", chr(0x034f))):
            w = clean_world_json()
            w["storyTriggers"][0]["playerBlurb"] = text
            c = run(w)[7]
            self.assertEqual(c.status, "FAIL", label)
            self.assertIn("evt_market", c.lines[0], label)

    def test_a_hidden_event_needs_no_player_text(self):
        w = clean_world_json()
        t = w["storyTriggers"][0]
        t.pop("playerBlurb")
        t["hiddenFromPlayer"] = True
        self.assertEqual(run(w)[7].status, "PASS")

    def test_an_event_without_a_recurrence_fails_hidden_or_visible(self):
        for hidden in (False, True):
            w = clean_world_json()
            t = w["storyTriggers"][0]
            t.pop("recurrence")
            t["hiddenFromPlayer"] = hidden
            c = run(w)[7]
            self.assertEqual(c.status, "FAIL", hidden)
            self.assertIn("evt_market", c.lines[0])
            self.assertIn("recurrence", c.lines[0])

    def test_check_seven_runs_on_the_packaged_file_too(self):
        w = clean_world_json()
        w["storyTriggers"][0].pop("playerBlurb")
        self.assertEqual(run(w, event_keys=False)[7].status, "FAIL")
        self.assertEqual(run(clean_world_json(), event_keys=False)[7].status, "PASS")

    def world_with(self, own):
        w = clean_world_json()
        w["calendarConfig"]["daySegments"] = list(own)
        w["calendarConfig"]["weatherPools"] = {s: {seg: ["clear"] for seg in own} for s in w["calendarConfig"]["weatherPools"]}
        w["locations"] = {seg: [] for seg in own}
        w["artStyle"]["background"]["time_contexts"] = {seg.lower().replace(" ", "_"): "x" for seg in own}
        return w

    def test_a_world_declaring_four_segments_passes_the_calendar_check(self):
        own = ["Morning", "Afternoon", "Evening", "Night"]
        self.assertEqual({c.number: c for c in audit_world.script_checks(self.world_with(own), {"segments": own})}[5].status, "PASS")

    def test_a_world_declaring_two_segments_passes_the_calendar_check(self):
        own = ["Day", "Night"]
        self.assertEqual({c.number: c for c in audit_world.script_checks(self.world_with(own), {"segments": own})}[5].status, "PASS")

    def test_a_world_declaring_no_segments_fails_and_names_the_declaration(self):
        c = {x.number: x for x in audit_world.script_checks(clean_world_json(), {})}[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("declare", c.lines[0])
        self.assertIn('config.json "segments"', c.lines[0])
        self.assertEqual(run(clean_world_json(), segments=SEGMENTS)[5].status, "PASS")  # --segments stands in

    def test_a_world_file_differing_from_the_declaration_names_the_field_and_both_lists(self):
        own = ["Morning", "Afternoon", "Evening", "Night"]
        w = self.world_with(own)  # every coupled field matches the declaration; only daySegments differs
        w["calendarConfig"]["daySegments"] = ["Morning", "Afternoon", "Evening"]
        c = {x.number: x for x in audit_world.script_checks(w, {"segments": own})}[5]
        self.assertEqual(c.status, "FAIL")
        self.assertEqual(len(c.lines), 1)
        self.assertIn("calendarConfig.daySegments", c.lines[0])
        self.assertIn(str(["Morning", "Afternoon", "Evening"]), c.lines[0])
        self.assertIn(str(own), c.lines[0])

    def audit_by_command_line(self, world, names, config=None):
        """Run `audit_world.py script --file` as the command line does; returns (exit status, report text)."""
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "world.json").write_text(json.dumps(world), encoding="utf-8")
            args = [sys.executable, "-I", str(Path(audit_world.__file__).resolve()), "script", "--file", str(folder / "world.json")]
            if config is not None:
                (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
            if names:
                args += ["--segments", *names]
            r = subprocess.run(args, capture_output=True, text=True)
            return r.returncode, r.stdout + r.stderr

    def calendar_line(self, output):
        line = next((l for l in output.splitlines() if "calendar" in l and ("PASS" in l or "FAIL" in l)), None)
        if line is None:
            self.fail("no calendar result line in the audit output:" + chr(10) + output)
        return line

    def test_segments_option_takes_two_and_four_names_with_no_configuration(self):
        for own in (["Day", "Night"], ["Morning", "Afternoon", "Evening", "Night"]):
            _, out = self.audit_by_command_line(self.world_with(own), own)
            self.assertIn("PASS", self.calendar_line(out), (own, out))

    def test_segments_option_overrides_a_conflicting_configuration(self):
        for own in (["Day", "Night"], ["Morning", "Afternoon", "Evening", "Night"]):
            _, out = self.audit_by_command_line(self.world_with(own), own, {"segments": ["Other", "Names", "Here"]})
            self.assertIn("PASS", self.calendar_line(out), (own, out))

    def test_no_configuration_and_no_segments_option_fails_the_calendar_check(self):
        _, out = self.audit_by_command_line(self.world_with(SEGMENTS), None)
        self.assertIn("FAIL", self.calendar_line(out))
        self.assertIn("--segments", out)

    def test_a_weather_pool_keyed_by_another_name_still_fails(self):
        own = ["Morning", "Afternoon", "Evening", "Night"]
        w = self.world_with(own)
        w["calendarConfig"]["weatherPools"]["Spring"] = {"Morning": ["x"], "Afternoon": ["x"], "Evening": ["x"], "Dusk": ["x"]}
        c = {x.number: x for x in audit_world.script_checks(w, {"segments": own})}[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("weatherPools.Spring", c.lines[0])

    def test_time_contexts_are_keyed_by_the_segment_name_lowercased_with_underscores(self):
        own = ["Evening", "Night", "Blood Day"]
        w = self.world_with(own)
        w["artStyle"]["background"]["time_contexts"] = {"evening": "x", "night": "x", "blood_day": "x"}
        config = {"segments": own}
        self.assertEqual({c.number: c for c in audit_world.script_checks(w, config)}[5].status, "PASS")
        self.assertEqual(audit_world.time_context_key("Blood Day"), "blood_day")
        w["artStyle"]["background"]["time_contexts"] = {"Evening": "x", "Night": "x", "Blood Day": "x"}  # the display names are the old, wrong keys
        c = {c.number: c for c in audit_world.script_checks(w, config)}[5]
        self.assertEqual(c.status, "FAIL")
        self.assertIn("time_contexts", c.lines[0])

    def test_a_games_own_segments_override_the_worlds(self):
        own = ["Night", "Day", "Morning"]
        w = clean_world_json()
        w["calendarConfig"]["daySegments"] = own
        pools = {seg: ["clear"] for seg in own}
        w["calendarConfig"]["weatherPools"] = {s: dict(pools) for s in w["calendarConfig"]["weatherPools"]}
        w["artStyle"]["background"]["time_contexts"] = {seg.lower().replace(" ", "_"): "light" for seg in own}
        w["locations"] = {seg: [] for seg in own}
        config = {"segments": SEGMENTS, "games": {"g": {"segments": own}, "h": {}}}
        checks = {c.number: c for c in audit_world.script_checks(w, config, game="g")}
        self.assertEqual(checks[5].status, "PASS", checks[5].lines)
        self.assertEqual({c.number: c for c in audit_world.script_checks(w, config, game="h")}[5].status, "FAIL")  # no override: the world's list
        self.assertEqual({c.number: c for c in audit_world.script_checks(w, config)}[5].status, "FAIL")
        self.assertEqual(audit_world.declared_segments(config, "g"), own)
        self.assertEqual(audit_world.declared_segments(config, "h"), SEGMENTS)


ABSENT = object()  # the setting is not in the file at all; None means a present JSON null


def day_run(day, limit=ABSENT, world=None):
    """Check 5 of the clean world (a year of 56 days) with one event on `day` and, unless `limit` is ABSENT, that setting."""
    w = world if world is not None else clean_world_json()
    w["storyTriggers"][0]["triggerOnDay"] = day
    cfg = {} if limit is ABSENT else {"audit": {"trigger_day_limit_years": limit}}
    return run(w, cfg)[5]


INVALID_LIMITS = (0, -1, 2.5, "3", True, False, "", [], None)


class TriggerDayLimit(unittest.TestCase):
    def test_with_no_setting_the_limit_is_three_years(self):
        self.assertEqual(day_run(1).status, "PASS")
        self.assertEqual(day_run(168).status, "PASS")
        c = day_run(169)
        self.assertEqual(c.status, "FAIL")
        self.assertIn("evt_market", c.lines[0])
        self.assertIn("triggerOnDay", c.lines[0])
        self.assertIn("169", c.lines[0])
        self.assertIn("168", c.lines[0])
        self.assertIn("3 years", c.lines[0])

    def test_a_world_sets_its_own_limit_in_years(self):
        self.assertEqual(day_run(56, 1).status, "PASS")
        c = day_run(57, 1)
        self.assertEqual(c.status, "FAIL")
        self.assertIn("56", c.lines[0])
        self.assertIn("1 year", c.lines[0])
        self.assertEqual(day_run(560, 10).status, "PASS")
        self.assertEqual(day_run(561, 10).status, "FAIL")

    def test_day_zero_and_a_negative_day_fail_in_every_world(self):
        for day in (0, -1):
            for limit in (ABSENT, 1, 10):
                c = day_run(day, limit)
                self.assertEqual(c.status, "FAIL", (day, limit))
                self.assertIn("triggerOnDay", c.lines[0])
                self.assertIn("below 1", c.lines[0])

    def test_a_day_that_is_not_a_whole_number_still_fails(self):
        for day in ("3", 3.5, True, None):
            c = day_run(day)
            self.assertEqual(c.status, "FAIL", day)
            self.assertIn("not a whole number", c.lines[0])

    def test_an_invalid_setting_fails_naming_the_setting_and_never_falls_back(self):
        for bad in INVALID_LIMITS:
            w = clean_world_json()
            w["storyTriggers"][0]["triggerOnDay"] = 1000  # would fail at the default limit of 3 years; no comparison runs
            c = run(w, {"audit": {"trigger_day_limit_years": bad}})[5]
            self.assertEqual(c.status, "FAIL", bad)
            self.assertEqual(len(c.lines), 1, (bad, c.lines))
            self.assertIn("audit.trigger_day_limit_years", c.lines[0])
            self.assertIn(repr(bad), c.lines[0])
            self.assertIn("whole number of 1 or more", c.lines[0])

    def test_an_invalid_setting_leaves_the_day_tests_running(self):
        for bad in INVALID_LIMITS:
            c = day_run(0, bad)
            self.assertEqual(c.status, "FAIL", bad)
            self.assertTrue(any("below 1" in l for l in c.lines), (bad, c.lines))
            self.assertTrue(any("audit.trigger_day_limit_years" in l for l in c.lines), (bad, c.lines))
            c = day_run("x", bad)
            self.assertTrue(any("not a whole number" in l for l in c.lines), (bad, c.lines))

    def test_a_present_null_setting_is_invalid_and_only_an_absent_key_means_three(self):
        c = day_run(1, None)
        self.assertEqual(c.status, "FAIL")
        self.assertTrue(any("audit.trigger_day_limit_years: None" in l for l in c.lines), c.lines)
        self.assertEqual(day_run(168).status, "PASS")

    def test_a_missing_calendar_still_reports_the_setting_and_the_day_lines(self):
        w = clean_world_json()
        del w["calendarConfig"]
        c = day_run(0, 0, w)
        self.assertEqual(c.status, "FAIL")
        self.assertIn("calendarConfig: missing", c.lines)
        self.assertTrue(any("audit.trigger_day_limit_years" in l for l in c.lines), c.lines)
        self.assertTrue(any("triggerOnDay" in l and "below 1" in l for l in c.lines), c.lines)
        w = clean_world_json()
        del w["calendarConfig"]
        c = day_run("x", ABSENT, w)
        self.assertIn("calendarConfig: missing", c.lines)
        self.assertTrue(any("triggerOnDay" in l and "not a whole number" in l for l in c.lines), c.lines)

    def test_a_repeating_event_is_held_to_the_same_limit(self):
        for day, status in ((57, "PASS"), (168, "PASS"), (169, "FAIL")):
            w = clean_world_json()
            w["storyTriggers"][0].update({"recurring": True, "recurrence": "yearly"})
            self.assertEqual(day_run(day, ABSENT, w).status, status, day)

    def test_a_three_season_world_has_a_year_of_42_days(self):
        for day, status in ((126, "PASS"), (127, "FAIL")):
            w = clean_world_json()
            seasons = ["Spring", "Summer", "Autumn"]
            w["calendarConfig"]["seasons"] = seasons
            w["calendarConfig"]["weatherPools"] = {s: dict(w["calendarConfig"]["weatherPools"][s]) for s in seasons}
            c = day_run(day, ABSENT, w)
            self.assertEqual(c.status, status, (day, c.lines))

    def test_a_waiver_of_check_five_still_lists_each_new_fault(self):
        w = clean_world_json()
        w["calendarConfig"].update(baseYear=1400, startingYear=3025)
        w["storyTriggers"][0]["triggerOnDay"] = 0
        cfg = {"audit": {"trigger_day_limit_years": 0,
                         "waived_checks": [{"check": 5, "reason": "The platform reads this calendar as it stands."}]}}
        c = run(w, cfg)[5]
        self.assertEqual(c.status, "WAIVED")
        self.assertTrue(any("calendarConfig.baseYear" in l for l in c.lines), c.lines)
        self.assertTrue(any("below 1" in l for l in c.lines), c.lines)
        self.assertTrue(any("audit.trigger_day_limit_years" in l for l in c.lines), c.lines)


def influence_run(value=None, present=True):
    w = clean_world_json()
    if present:
        w["characters"][0]["startingInfluence"] = value
    return run(w)[8]


class StartingInfluence(unittest.TestCase):
    def test_absent_and_in_range_values_pass(self):
        self.assertEqual(influence_run(present=False).status, "PASS")
        for v in (-50, 0, 100, 37):
            self.assertEqual(influence_run(v).status, "PASS", v)

    def test_a_whole_number_outside_the_range_fails_naming_the_character_field_and_range(self):
        for v in (-51, 101):
            c = influence_run(v)
            self.assertEqual(c.status, "FAIL", v)
            self.assertIn("characters[Aa].startingInfluence", c.lines[0])
            self.assertIn(str(v), c.lines[0])
            self.assertIn("outside -50 to 100", c.lines[0])

    def test_a_value_that_is_not_a_whole_number_fails(self):
        for v in ("Auto", 2.5, True, False, "", None):
            c = influence_run(v)
            self.assertEqual(c.status, "FAIL", v)
            self.assertIn("characters[Aa].startingInfluence", c.lines[0])
            self.assertIn(repr(v), c.lines[0])
            self.assertIn("not a whole number", c.lines[0])

    def test_a_waiver_of_check_eight_turns_the_failure_into_a_waived_check(self):
        w = clean_world_json()
        w["characters"][0]["startingInfluence"] = 101
        cfg = {"audit": {"waived_checks": [{"check": 8, "reason": "The platform reads this influence as it stands."}]}}
        c = run(w, cfg)[8]
        self.assertEqual(c.status, "WAIVED")
        self.assertTrue(c.lines)
        self.assertEqual(audit_world.failures(audit_world.script_checks(w, {"segments": SEGMENTS, **cfg})), [])


def year_run(**fields):
    w = clean_world_json()
    w["calendarConfig"].update(fields)
    return run(w)[5]


class YearFields(unittest.TestCase):
    def test_neither_one_alone_or_two_equal_fields_pass(self):
        for fields in ({}, {"baseYear": 1400}, {"startingYear": 1400}, {"baseYear": 1400, "startingYear": 1400}):
            self.assertEqual(year_run(**fields).status, "PASS", fields)

    def test_a_present_field_that_is_not_a_whole_number_fails_naming_the_field(self):
        for name in ("baseYear", "startingYear"):
            for bad in (2.5, "1400", True, False, None, ""):
                c = year_run(**{name: bad})
                self.assertEqual(c.status, "FAIL", (name, bad))
                self.assertIn(f"calendarConfig.{name}", c.lines[0])
                self.assertIn(repr(bad), c.lines[0])
                self.assertIn("not a whole number", c.lines[0])

    def test_two_whole_numbers_that_differ_fail_naming_both_fields(self):
        c = year_run(baseYear=1400, startingYear=3025)
        self.assertEqual(c.status, "FAIL")
        self.assertEqual(len(c.lines), 1)
        self.assertIn("calendarConfig.baseYear", c.lines[0])
        self.assertIn("calendarConfig.startingYear", c.lines[0])
        self.assertIn("1400", c.lines[0])
        self.assertIn("3025", c.lines[0])
        self.assertIn("must agree when both are present", c.lines[0])


class Routes(unittest.TestCase):
    """A new failure stops every route the audit script's checks run on."""

    def faulty(self):
        w = clean_world_json()
        w["characters"][0]["startingInfluence"] = 101
        return w

    def test_the_script_command_exits_with_status_one(self):
        import subprocess, sys
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "world.json").write_text(json.dumps(self.faulty()), encoding="utf-8")
            (Path(d) / "config.json").write_text(json.dumps({"segments": SEGMENTS}), encoding="utf-8")
            p = subprocess.run([sys.executable, "-I", str(Path(audit_world.__file__)), "script", "--file", str(Path(d) / "world.json")],
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("FAIL 8", p.stdout)
        self.assertIn("startingInfluence", p.stdout)

    def test_the_build_check_reports_the_audit_as_failed(self):
        import build_world
        lines, ok = build_world.audit_lines(self.faulty(), {"segments": SEGMENTS})
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("FAIL 8") for l in lines), lines)

    def test_the_release_audit_gate_refuses_the_build(self):
        import world_release
        with tempfile.TemporaryDirectory() as d:
            data = json.dumps(self.faulty()).encode("utf-8")
            with self.assertRaises(world_release.ReleaseError) as cm:
                world_release.audit_gate(Path(d), data, {"segments": SEGMENTS}, "g", "label", self.at())
        self.assertIn("check 8", str(cm.exception))
        self.assertIn("startingInfluence", str(cm.exception))

    def test_the_release_audit_of_the_shipped_file_without_the_event_keys_refuses_it_too(self):
        import world_release
        w = self.faulty()
        for t in w["storyTriggers"]:
            t.pop("kind", None)  # the build strips the audit-only event keys
        with tempfile.TemporaryDirectory() as d:
            data = json.dumps(w).encode("utf-8")
            with self.assertRaises(world_release.ReleaseError) as cm:
                world_release.audit_shipped(Path(d), data, {"segments": SEGMENTS}, "g", "label", self.at())
        self.assertIn("check 8", str(cm.exception))
        self.assertNotIn("kind", str(cm.exception))

    def at(self):
        return datetime(2026, 10, 21, 12, 0, 1, tzinfo=timezone.utc)


class Waivers(unittest.TestCase):
    REASON = "The platform defines too few colour classes for this cast."

    def faulty(self):
        w = clean_world_json()
        w["characters"][0]["color"] = "c"  # a colour fault: check 4 fails
        return w

    def test_a_waived_failing_check_reports_waived_with_its_lines_and_does_not_fail(self):
        cfg = {"audit": {"waived_checks": [{"check": 4, "reason": self.REASON}]}}
        c = run(self.faulty(), cfg)[4]
        self.assertEqual(c.status, "WAIVED")
        self.assertTrue(c.lines)
        text = chr(10).join(c.render())
        self.assertTrue(text.startswith("WAIVED 4 "))
        self.assertIn(self.REASON, c.render()[0])
        self.assertIn("characters[Aa].color", text)
        checks = audit_world.script_checks(self.faulty(), {"segments": SEGMENTS, **cfg})
        self.assertEqual(audit_world.failures(checks), [])
        self.assertIn("RESULT: PASS", audit_world.render_report("d", "f", checks))

    def test_a_present_waiver_key_that_is_not_a_list_is_refused(self):
        for bad in (None, False, 0, "", {}):
            with self.subTest(value=bad), self.assertRaises(SystemExit):
                run(self.faulty(), {"audit": {"waived_checks": bad}})

    def test_an_empty_waiver_list_waives_nothing(self):
        self.assertEqual(run(self.faulty(), {"audit": {"waived_checks": []}})[4].status, "FAIL")

    def test_other_failing_checks_still_fail_with_a_waiver_present(self):
        w = self.faulty()
        w["calendarConfig"]["daysPerSeason"] = 28
        checks = run(w, {"audit": {"waived_checks": [{"check": 4, "reason": self.REASON}]}})
        self.assertEqual((checks[4].status, checks[5].status), ("WAIVED", "FAIL"))

    def test_a_missing_or_short_reason_is_refused(self):
        for entry in ({"check": 4}, {"check": 4, "reason": "ok"}, {"check": 4, "reason": "Too many characters for it"},
                      {"check": 4, "reason": "five words in this sentence."}):
            with self.assertRaises(SystemExit, msg=entry) as cm:
                run(self.faulty(), {"audit": {"waived_checks": [entry]}})
            self.assertIn("check 4", str(cm.exception))
            self.assertIn("reason", str(cm.exception))

    def test_an_unknown_report_only_or_malformed_check_is_refused(self):
        for n, word in ((11, "no such script check"), (3, "report-only"), ("4", "integer")):
            with self.assertRaises(SystemExit) as cm:
                run(clean_world_json(), {"audit": {"waived_checks": [{"check": n, "reason": self.REASON}]}})
            self.assertIn(word, str(cm.exception))

    def test_a_world_without_a_waiver_is_unchanged(self):
        self.assertEqual(run(self.faulty())[4].status, "FAIL")
        self.assertEqual(run(self.faulty(), {"audit": {"waived_checks": []}})[4].status, "FAIL")
        self.assertNotIn("waived", run(self.faulty())[4].render()[0])

    def test_the_packaging_gate_passes_a_waived_check(self):
        with tempfile.TemporaryDirectory() as d:
            game_dir = Path(d)
            data = (json.dumps(self.faulty()) + chr(10)).encode("utf-8")
            cfg = {"segments": SEGMENTS}
            with self.assertRaises(SystemExit):
                audit_world.require_script_audit(game_dir, data, cfg)
            cfg["audit"] = {"waived_checks": [{"check": 4, "reason": self.REASON}]}
            report = audit_world.require_script_audit(game_dir, data, cfg)
            self.assertIn("WAIVED 4", report.read_text(encoding="utf-8"))


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name) / "g"
        self.game.mkdir()
        self.data = json.dumps(clean_world_json()).encode("utf-8")

    def at(self, second):
        return datetime(2026, 10, 21, 12, 0, second, tzinfo=timezone.utc)

    def test_report_opens_with_the_digest_and_is_a_new_timestamped_file(self):
        _, path = audit_world.script_audit(self.game, self.data, {"segments": SEGMENTS}, now=self.at(1))
        self.assertEqual(path.name, "20261021T120001Z-script.txt")
        self.assertEqual(path.parent.name, "audit")
        first = path.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first, "world-file-sha256: " + audit_world.sha256(self.data))
        self.assertIn("RESULT: PASS", path.read_text(encoding="utf-8"))

    def test_two_runs_write_two_files_and_neither_is_overwritten(self):
        _, a = audit_world.script_audit(self.game, self.data, {"segments": SEGMENTS}, now=self.at(1))
        before = a.read_bytes()
        _, b = audit_world.script_audit(self.game, self.data, {"segments": SEGMENTS}, now=self.at(2))
        self.assertNotEqual(a, b)
        self.assertEqual(a.read_bytes(), before)
        with self.assertRaises(SystemExit) as cm:  # same second: refused
            audit_world.script_audit(self.game, self.data, {"segments": SEGMENTS}, now=self.at(2))
        self.assertIn("never overwritten", str(cm.exception))
        self.assertEqual(len(list((self.game / "audit").glob("*-script.txt"))), 2)

    def test_failing_report_names_the_check_and_the_field(self):
        w = clean_world_json()
        w["calendarConfig"]["daysPerSeason"] = 28
        checks, path = audit_world.script_audit(self.game, json.dumps(w).encode(), {"segments": SEGMENTS}, now=self.at(3))
        text = path.read_text(encoding="utf-8")
        self.assertIn("FAIL 5 calendar", text)
        self.assertIn("calendarConfig.daysPerSeason", text)
        self.assertIn("RESULT: FAIL (check 5)", text)

    def test_check_mode_without_writing(self):
        checks, path = audit_world.script_audit(self.game, self.data, {"segments": SEGMENTS}, write=False)
        self.assertIsNone(path)
        self.assertFalse((self.game / "audit").exists())


class BuildCheckHook(unittest.TestCase):
    """build_world.py --check runs the script audit on the draft and writes no report."""

    def test_clean_draft_passes_and_a_planted_fault_fails_with_the_check_named(self):
        import build_world
        cfg = {"segments": SEGMENTS}
        lines, ok = build_world.audit_lines(clean_world_json(), cfg)
        self.assertTrue(ok, lines)
        self.assertTrue(any(l.startswith("PASS 5") for l in lines))
        w = clean_world_json()
        w["calendarConfig"]["daysPerSeason"] = 28
        lines, ok = build_world.audit_lines(w, cfg)
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("FAIL 5") for l in lines))

    def test_a_long_names_report_is_shortened_not_hidden(self):
        import build_world
        w = clean_world_json()
        w["settingSummary"] += " " + " ".join(f"near Zorblat{chr(97 + i)}x" for i in range(10))
        lines, ok = build_world.audit_lines(w, {"segments": SEGMENTS})
        self.assertTrue(ok)  # names never fail
        self.assertTrue(any("more;" in l for l in lines))

    def test_the_check_writes_no_report_into_the_game_folder(self):
        import build_world
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "g"
            game.mkdir()
            lines, ok = build_world.audit_lines(clean_world_json(), {"segments": SEGMENTS}, "g", game)
            self.assertTrue(ok, lines)
            self.assertEqual(list(game.iterdir()), [])


class BuiltInKnownNames(unittest.TestCase):
    def test_captain_betty_is_the_first_built_in_known_name(self):
        self.assertEqual(audit_world.KNOWN_NAMES[0], "CaptainBetty")

    def test_the_author_credit_gets_no_line_from_check_3(self):
        w = clean_world_json()
        w["authorCredit"] = "Written by CaptainBetty"
        c = run(w)[3]
        self.assertEqual((c.status, c.lines), ("PASS", []))
        w["authorCredit"] = "Written by SomebodyElse"
        self.assertEqual(run(w)[3].status, "REPORT")  # only the listed names are exempt


def lore_world(*entries):
    w = clean_world_json()
    w["loreEntries"] = [{"id": f"lore_{i}", "keywords": kws, "content": "x", "availableFromDay": 1, "enabled": True}
                        for i, (kws, _) in enumerate(entries)]
    w["eventCalendarSummary"] = " ".join(text for _, text in entries)
    return w


class KeywordMatcher(unittest.TestCase):
    def test_a_keyword_matches_only_as_a_whole_word_ignoring_case(self):
        self.assertFalse(audit_world.keyword_matches("ash", "She went to wash"))
        self.assertTrue(audit_world.keyword_matches("ash", "grey ASH, falling"))
        self.assertTrue(audit_world.keyword_matches("ash", "ash"))

    def test_apostrophes_and_hyphens_are_word_characters(self):
        self.assertTrue(audit_world.keyword_matches("half-elf", "a half-elf sings"))
        self.assertFalse(audit_world.keyword_matches("elf", "a half-elf sings"))
        self.assertFalse(audit_world.keyword_matches("king", "the king's guard"))
        self.assertFalse(audit_world.keyword_matches("king", "the king’s guard"))

    def test_a_japanese_keyword_matches_inside_a_longer_run(self):
        self.assertTrue(audit_world.keyword_matches("魔法", "大いなる魔法使い"))
        self.assertTrue(audit_world.keyword_matches("まほう", "だいまほうし"))

    def test_no_character_inside_a_keyword_has_a_special_meaning(self):
        self.assertTrue(audit_world.keyword_matches("a+b", "the a+b sign"))
        self.assertFalse(audit_world.keyword_matches("a+b", "aab"))
        self.assertTrue(audit_world.keyword_matches("a.b", "see a.b here"))
        self.assertFalse(audit_world.keyword_matches("a.b", "see axb here"))


class KeywordMatcherEdges(unittest.TestCase):
    def test_other_numeric_characters_are_boundaries(self):  # R10.F6
        self.assertTrue(audit_world.keyword_matches("dragons", "½dragons"))
        self.assertFalse(audit_world.keyword_matches("dragons", "7dragons"))

    def test_supplementary_han_and_halfwidth_hangul_match_anywhere(self):  # R10.F9
        self.assertTrue(audit_world.keyword_matches("\U00020bb7", "a\U00020bb7b"))
        self.assertTrue(audit_world.keyword_matches("ﾡ", "aﾡb"))
        self.assertTrue(audit_world.keyword_matches("ힰ", "aힰb"))


class KeywordMatcherRound11(unittest.TestCase):
    def test_a_rejected_occurrence_does_not_hide_an_overlapping_valid_one(self):   # R11.F1
        self.assertTrue(audit_world.keyword_matches("red red", "infrared red red"))
        self.assertTrue(audit_world.keyword_matches("dragons dragons", "seadragons dragons dragons"))
        self.assertFalse(audit_world.keyword_matches("red red", "infrared redred"))

    def test_plane_three_han_and_kana_supplement_match_anywhere(self):   # R11.F4
        for ch in ("\U00030000", "\U00031350", "\U000323af", "\U0001b001", "\U0001aff0", "\U0001b167"):   # R12.F1: U+1B167 is the last assigned small kana; the class now follows assignment
            self.assertTrue(audit_world.keyword_matches(ch, "a" + ch + "b"), hex(ord(ch)))

    def test_the_audit_lists_the_plural_of_a_plain_keyword_that_follows_plane_three_han_no_more(self):   # R11.F4
        w = lore_world((["\U00030000dragon"], "\U00030000dragons"))
        self.assertEqual(run(w)[9].status, "PASS")
        w = lore_world((["\U0001b001dragon"], "\U0001b001dragons"))
        self.assertEqual(run(w)[9].status, "PASS")

    EXTENSION_J = "\U000323b0"   # CJK Extension J, Unicode 17

    @unittest.skipUnless(unicodedata.name("\U000323b0", ""), "this Python's Unicode database (%s) predates Unicode 17 and does not know U+323B0" % unicodedata.unidata_version)
    def test_extension_j_han_matches_anywhere_and_gets_no_plural(self):   # R12.F1
        ch = self.EXTENSION_J
        self.assertTrue(audit_world.keyword_matches(ch, "a" + ch + "b"))
        w = lore_world(([ch + "dragon"], ch + "dragons"))
        self.assertEqual(run(w)[9].status, "PASS")

    def test_the_class_is_read_from_the_unicode_database_and_covers_halfwidth_forms(self):   # R12.F1
        for ch in ("あ", "ア", "一", "豈", "한", "ｦ", "ﾟ", "ﾡ", "ￜ", "\U00020bb7", "\U0001b001"):
            self.assertTrue(audit_world.has_cjk(ch), hex(ord(ch)))
        for ch in ("a", "Z", "5", "-", "é", "Ж"):
            self.assertFalse(audit_world.has_cjk(ch), hex(ord(ch)))

    def test_the_audit_finds_the_second_overlapping_occurrence(self):   # R11.F1
        w = lore_world((["dragons dragon"], "seadragons dragons dragons"))
        self.assertEqual(run(w)[9].status, "REPORT")


class LoreKeywordEdges(unittest.TestCase):
    def check(self, *entries):
        return run(lore_world(*entries))[9]

    def test_keywords_are_read_as_written_without_trimming(self):  # R10.F4
        c = self.check((["dragon", "dragons "], "Two dragons sleep."))
        self.assertEqual(c.status, "REPORT")

    def test_the_plural_changes_the_last_word_and_keeps_trailing_characters(self):  # R10.F5
        c = self.check((["(city)"], "The (cities) burn."))
        self.assertEqual(c.status, "REPORT")
        self.assertIn('"(cities)"', c.lines[0])
        c = self.check((["city!"], "The cities! burn."))
        self.assertEqual(c.status, "REPORT")
        self.assertIn('"cities!"', c.lines[0])

    def test_a_fraction_before_the_plural_is_a_boundary(self):  # R10.F6
        self.assertEqual(self.check((["dragon"], "½dragons")).status, "REPORT")

    def test_no_match_is_made_across_a_field_boundary(self):  # R10.F8
        w = {"first": "sea", "second": "dragons", "loreEntries": [{"id": "x", "keywords": ["sea\ndragon"]}]}
        c = audit_world.check_lore_keywords(w)
        self.assertEqual((c.status, c.lines), ("PASS", []))

    def test_a_cjk_looking_supplementary_keyword_gets_no_plural(self):  # R10.F9
        self.assertEqual(self.check((["\U00020bb7dragon"], "\U00020bb7dragons")).status, "PASS")

    def test_listed_plural_is_compared_under_the_matchers_case_rule(self):  # R10.F10
        c = self.check((["city", "CİTİES"], "CİTİES"))
        self.assertEqual((c.status, c.lines), ("PASS", []))


class PluralForms(unittest.TestCase):
    def test_one_plural_per_word_by_its_ending(self):
        for word, plural in [("dragon", "dragons"), ("city", "cities"), ("box", "boxes"), ("bus", "buses"), ("quiz", "quizes"),
                             ("church", "churches"), ("dish", "dishes"), ("day", "days"), ("Sea Dragon", "Sea Dragons"),
                             ("Lady", "Ladies")]:
            self.assertEqual(audit_world.plural_of(word), plural, word)


class LoreKeywords(unittest.TestCase):
    def check(self, *entries):
        return run(lore_world(*entries))[9]

    def test_a_plural_in_the_text_with_no_plural_keyword_is_listed(self):
        for kw, text, plural in [("dragon", "Two dragons sleep.", "dragons"), ("city", "The cities burn.", "cities"),
                                 ("box", "Three boxes stand.", "boxes"), ("car", "two cars pass", "cars")]:
            c = self.check(([kw], text))
            self.assertEqual(c.status, "REPORT", kw)
            self.assertIn(f'"{kw}"', c.lines[0])
            self.assertIn(f'"{plural}"', c.lines[0])

    def test_check_9_never_fails(self):
        w = lore_world((["dragon"], "Two dragons sleep."))
        self.assertEqual(audit_world.failures(audit_world.script_checks(w, {"segments": SEGMENTS})), [])

    def test_a_word_that_only_contains_the_plural_is_not_a_match(self):
        c =self.check((["car"], "She cares about him."))
        self.assertEqual((c.status, c.lines), ("PASS", []))

    def test_an_entry_that_lists_both_forms_gets_no_line(self):
        c = self.check((["dragon", "Dragons"], "Two dragons sleep."))
        self.assertEqual((c.status, c.lines), ("PASS", []))

    def test_both_forms_in_another_entry_do_not_silence_the_line(self):
        c = self.check((["dragon"], "Two dragons sleep."), (["Dragons"], "x"))
        self.assertEqual(c.status, "REPORT")

    def test_the_keyword_lists_are_not_part_of_the_text(self):
        w = lore_world((["dragon"], ""), (["dragons"], ""))
        w["loreEntries"][0]["content"] = "Nothing here."
        self.assertEqual(run(w)[9].status, "PASS")  # "dragons" stands only in another entry's keyword list

    def test_a_japanese_keyword_gets_no_plural(self):
        c = self.check((["魔法"], "魔法s are here"))
        self.assertEqual((c.status, c.lines), ("PASS", []))

    def test_a_keyword_with_a_plus_is_not_split_and_every_entry_is_read(self):
        w = lore_world((["dragon+egg"], "A dragon and an egg."), (["dragon"], "Two dragons sleep."))
        w["loreEntries"][1]["alwaysOn"] = True
        w["loreEntries"][1]["dice"] = {"sides": 6}
        lines = run(w)[9].lines
        self.assertEqual(len(lines), 1)  # the alwaysOn and dice entry is read; "dragon+egg" is not split, so it lists nothing
        self.assertIn('"dragon"', lines[0])


def directive_world(top=None, cal=None):
    w = clean_world_json()
    if top is not None:
        w["dailyPlannerDirective"] = top
    if cal is not None:
        w["calendarConfig"]["dailyPlannerDirective"] = cal
    return w


class DirectivePlacement(unittest.TestCase):
    def test_a_directive_only_under_calendar_config_gets_one_line(self):
        c = run(directive_world(cal="Plan the day."))[10]
        self.assertEqual(c.status, "REPORT")
        self.assertEqual(len(c.lines), 1)
        self.assertIn("calendarConfig.dailyPlannerDirective", c.lines[0])
        self.assertIn("top level", c.lines[0])
        self.assertIn("ignored", c.lines[0])

    def test_a_directive_in_both_places_gets_one_line_naming_the_value_in_force(self):
        c = run(directive_world(top="Top value.", cal="Nested value."))[10]
        self.assertEqual(len(c.lines), 1)
        self.assertIn("calendarConfig.dailyPlannerDirective", c.lines[0])
        self.assertIn("top-level", c.lines[0])
        self.assertIn("differ", c.lines[0])
        same = run(directive_world(top="Same.", cal="Same."))[10]
        self.assertEqual(len(same.lines), 1)
        self.assertNotIn("differ", same.lines[0])
        self.assertIn("same", same.lines[0])

    def test_a_directive_only_at_the_top_level_or_nowhere_gets_no_line(self):
        for w in (directive_world(top="Top value."), directive_world()):
            c = run(w)[10]
            self.assertEqual((c.status, c.lines), ("PASS", []))

    def test_check_10_never_fails(self):
        w = directive_world(cal="Plan the day.")
        self.assertEqual(audit_world.failures(audit_world.script_checks(w, {"segments": SEGMENTS})), [])


class SummaryLengthAndSceneEndings(unittest.TestCase):
    def refused(self, words):
        w = clean_world_json()
        w["settingSummary"] = " ".join(["word"] * words)
        try:
            audit_world.require_export_fields(w, "worlds/w/g/world.json", {})
        except SystemExit as e:
            return str(e)
        return None

    def test_19_words_are_refused_with_the_count_and_20_pass(self):
        text = self.refused(19)
        self.assertIsNotNone(text)
        self.assertIn("19", text)
        self.assertIn("settingSummary", text)
        self.assertIsNone(self.refused(20))

    def test_the_minimum_is_the_named_constant(self):
        self.assertEqual(audit_world.MIN_SETTING_SUMMARY_WORDS, 20)

    def test_no_script_check_holds_an_expectation_of_scene_ending_values(self):
        for values in ((5, 8, 12), (6, 10, 16)):
            w = clean_world_json()
            w["calendarConfig"].update(earliestClosePrompts=values[0], minPromptsBeforeTransition=values[1], usualMaxPrompts=values[2])
            for n, c in run(w).items():
                self.assertEqual((n, c.status, c.lines), (n, "PASS", []))


if __name__ == "__main__":
    unittest.main()
