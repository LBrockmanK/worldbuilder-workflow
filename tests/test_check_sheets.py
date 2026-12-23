"""Tests for check_sheets.py (the sheet tool). Run: python -m pytest tests -q

Every input is a small world written in a temporary folder, with invented names, sources and lines, its own settings file and,
where a test needs one, a rules module the test writes. Japanese text appears only where a test is about Japanese handling (the
corner-bracket quotes, the Japanese values of the rendering check, the token estimate).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_sheets as cs  # noqa: E402

SCRIPT = SCRIPTS / "check_sheets.py"

STEM = "ann"
WORLD_FILES = ("world 1 town", "world 2 customs", "world 3 seasons", "world 4 catalogues")
SETTINGS = {
    "size_limit": 300000,
    "character_topics": ["Background", "Speech", "Work", "Stories"],
    "story_topic": "Stories",
    "world_topics": ["The town", "Places", "Customs", "Seasons"],
    "world_sections": ["Facts", "Festivals", "Items", "Connections", "Contradictions", "Provenance"],
    "world_catalogues": [{"section": "Festivals", "field_prefix": "Festival"}, {"section": "Items", "field_prefix": None}],
    "world_files": [
        {"name": WORLD_FILES[0], "sections": ["Facts", "Connections", "Contradictions", "Provenance"], "topics": ["The town", "Places"],
         "description": "World facts, part 1: the town and places."},
        {"name": WORLD_FILES[1], "sections": ["Facts"], "topics": ["Customs"], "description": "World facts, part 2: customs."},
        {"name": WORLD_FILES[2], "sections": ["Facts"], "topics": ["Seasons"], "description": "World facts, part 3: seasons."},
        {"name": WORLD_FILES[3], "sections": ["Festivals", "Items"], "topics": [], "description": "World facts, part 4: the catalogues."}],
    "provenance_labels": ["Extraction file", "Batches", "Facts", "Ruled gaps", "Sheet size"],
    "renderings": {"generic_phrases": ["see the original", "text of the source", "a line of dialogue"],
                   "name_field_pattern": "(?i)name|voice", "foreign_name_field_pattern": "(?i)_(?:zh|ko)"},
    "characters": [STEM],
    "ruling_file": "notes/Rulings.md",
    "standing_rulings": {"7": "A festival held twice in one year is two festivals, never a contradiction."},
    "rules_module": "rules/world_rules.py",
}
# The fixture world's rules module: batch 005 is the one trusted sweep batch, so 004 is lower confidence.
RULES = '''
def lower_batches(world_root, batches):
    return {b for b in batches if b != "005"}
'''

EXTRACTION = """---
type: reference
title: "ann"
description: "Facts about Ann."
tags: []
created: "[[2026-10-24]]"
resources: ["Batch record.md"]
---

## Structured facts

| Field | Value | Source |
|---|---|---|
| Profile: Home town | 北町 | raw/alpha/card/1.txt |
| Profile: Birthday | 5月2日 | raw/alpha/card/1.txt |
| Self-introduction | 私はテストです。 | raw/alpha/card/1.txt |

## Facts

### Launch batch 03

- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt)
- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt)

### Sweep batch 004

- 「See you」 — Annie — says see you (source: raw/alpha/log/2.txt; raw/alpha/log/3.txt)

### Sweep batch 005

- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt)

## Occupations

| Occupation | Source | Batch |
|---|---|---|
| baker | raw/alpha/log/1.txt | launch 03 |

## Connections

| Kind | From | To | Fact | Source | Batch |
|---|---|---|---|---|---|
| roommate | Ann | Bo | 「Same room」 she is the roommate | raw/alpha/log/1.txt | launch 03 |
| friend | Ann | Bo | 「Friends」 they are friends | raw/alpha/log/2.txt | sweep 004 |

## Discrepancies

| Fact | Side A | Source A | Side B | Source B | Batch |
|---|---|---|---|---|---|
| Her height | 「tall」 tall | raw/alpha/log/1.txt | 「short」 short | raw/alpha/log/2.txt | launch 03 |
"""

SHEET = """---
type: reference
title: "ann"
description: "Reference sheet of Ann."
tags: []
created: "[[2026-10-30]]"
resources: ["ann.md"]
---

## Profile

- Profile: Home town: North Town (北町) (source: raw/alpha/card/1.txt) [P0001]
- Profile: Birthday: 2 May (5月2日) (source: raw/alpha/card/1.txt) [P0002]
- Self-introduction: I am a test. (私はテストです。) (source: raw/alpha/card/1.txt) [P0003]

## Facts

### Background

- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0001]
- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]

### Speech

- 「See you」 — Annie — says see you (source: raw/alpha/log/2.txt; raw/alpha/log/3.txt) [batch 004, lower confidence] [F0003]
- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]

## Occupations

| Occupation | Source | Ids |
|---|---|---|
| baker | raw/alpha/log/1.txt | O0001 |

## Connections

| Kind | From | To | Fact | Source | Ids |
|---|---|---|---|---|---|
| roommate | Ann | Bo | 「Same room」 she is the roommate | raw/alpha/log/1.txt | C0001 |
| friend | Ann | Bo | 「Friends」 they are friends | raw/alpha/log/2.txt | C0002 |

## Contradictions

| Fact | Side A | Source A | Side B | Source B | Settled reading | Reason | Ids |
|---|---|---|---|---|---|---|---|
| Her height | 「tall」 tall | raw/alpha/log/1.txt | 「short」 short | raw/alpha/log/2.txt | Both stand | Two stories differ. | D0001 |

## Asset inventory

None recorded.

## Provenance

Extraction file: ann.md
Batches: launch 03; sweep 004; sweep 005
Facts: 4 facts; 1 lower-confidence
Ruled gaps: none
Sheet size: 0 bytes
"""

# The sheet as a world with no settings file writes it: no lower-confidence mark (no rules module), no `Ruled gaps` line (default labels).
BARE_SHEET = SHEET.replace(" [batch 004, lower confidence]", "").replace("Facts: 4 facts; 1 lower-confidence", "Facts: 4 facts; 0 lower-confidence").replace(
    "Ruled gaps: none\n", "")

WORLD_EXTRACTION = """---
type: reference
title: "world"
description: "World facts."
tags: []
created: "[[2026-10-24]]"
resources: ["Batch record.md"]
---

## Structured facts

| Field | Value | Source |
|---|---|---|
| Festival 1 | 春祭り | raw/alpha/festivals.txt |
| Item 7 | 光る石 | raw/alpha/items/7.txt |

## Facts

### Sweep batch 005

- 「The town」 — narration — the town (source: raw/alpha/log/4.txt)

## Occupations

None recorded.

## Connections

None recorded.

## Discrepancies

None recorded.
"""

WORLD_SHEET = """---
type: reference
title: "world"
description: "World sheet."
tags: []
created: "[[2026-10-30]]"
resources: ["world.md"]
---

## Facts

### The town

- 「The town」 — narration — the town (source: raw/alpha/log/4.txt) [F0001]

## Festivals

- Festival 1: spring festival (春祭り) (source: raw/alpha/festivals.txt) [P0001]

## Items

- Item 7: glowing stone (光る石) (source: raw/alpha/items/7.txt) [P0002]

## Connections

None recorded.

## Contradictions

None recorded.

## Provenance

Extraction file: world.md
Batches: sweep 005
Facts: 1 facts; 0 lower-confidence
Ruled gaps: none
Sheet size: 0 bytes
"""


def pad(text, target, marker="\n## Provenance\n"):
    """The text with ASCII filler added to its Provenance section so that it is exactly target bytes."""
    text = text.replace("Sheet size: 0 bytes", "Sheet size: %d bytes" % target)
    head = "Condensation: "
    need = target - len(text.encode("utf-8")) - len(head)
    assert need >= 0
    return text + head + "x" * need


def sized(text):
    """The text with a placeholder `Sheet size: 0 bytes` line holding the real UTF-8 size of the text (a fixed point)."""
    if "Sheet size: 0 bytes" not in text:
        return text
    n = 0
    for _ in range(6):
        out = text.replace("Sheet size: 0 bytes", "Sheet size: %d bytes" % n, 1)
        m = len(out.encode("utf-8"))
        if m == n:
            return out
        n = m
    return out


def settings(**changes):
    d = json.loads(json.dumps(SETTINGS))
    d.update(changes)
    return cs.Settings(**d)


class Fixture(unittest.TestCase):
    settings_data = SETTINGS
    rules = RULES

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in ("reference/extraction", "reference/sheets/entries"):
            (self.root / d).mkdir(parents=True)
        self.put("reference/extraction/%s.md" % STEM, EXTRACTION)
        self.put("reference/extraction/world.md", WORLD_EXTRACTION)
        if self.settings_data is not None:
            self.put("reference/source-checks.json", json.dumps(self.settings_data, ensure_ascii=False))
        if self.rules is not None:
            self.put("rules/world_rules.py", self.rules)
        self.ctx = cs.Context(self.root)

    def put(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
        return p

    def check(self, sheet=SHEET, stem=STEM):
        p = self.put("reference/sheets/%s.md" % stem, sized(sheet))
        return cs.check_sheet(p, self.ctx)

    def assertFails(self, report, *needles):
        self.assertTrue(report.fails, "expected a FAIL, got none")
        blob = "\n".join(report.fails)
        for n in needles:
            self.assertIn(n, blob)

    def mutated(self, old, new, count=1):
        self.assertIn(old, SHEET)
        return SHEET.replace(old, new, count)


class CleanSheetTests(Fixture):
    def test_a_crlf_checkout_gives_the_same_size_and_verdict_as_the_lf_form(self):
        # a checkout with core.autocrlf true gives CRLF line ends; sizes and `Sheet size:` figures are the LF form's
        lf = self.check()
        crlf_sheet = self.put("reference/sheets/%s.md" % STEM, sized(SHEET).replace("\n", "\r\n"))
        crlf = cs.check_sheet(crlf_sheet, self.ctx)
        self.assertEqual(lf.fails, [])
        self.assertEqual(crlf.fails, [])
        self.assertEqual(crlf.bytes, lf.bytes)
        self.assertEqual(crlf.counts, lf.counts)

    def test_a_correct_sheet_and_entry_pass_with_counts(self):
        # the entry file is a world's own check (its rules module); here the sheet alone passes with its counts
        r = self.check()
        self.assertEqual(r.fails, [])
        self.assertEqual(r.counts, {"P": (3, 3), "F": (4, 4), "O": (1, 1), "C": (2, 2), "D": (1, 1)})
        self.assertGreater(r.tokens, 0)

    def test_the_world_sheet_passes_and_needs_no_entry_file(self):
        r = self.check(sheet=WORLD_SHEET, stem="world")
        self.assertEqual(r.fails, [])
        self.assertEqual(r.counts["P"], (2, 2))


class SizeTests(Fixture):
    def test_a_character_sheet_at_the_limit_passes_and_one_byte_over_fails(self):
        self.assertEqual(self.check(sheet=pad(SHEET, 250000)).fails, [])
        self.assertEqual(self.check(sheet=pad(SHEET, 300000)).fails, [])
        self.assertFails(self.check(sheet=pad(SHEET, 300001)), "300001", "300000")

    def test_the_world_sheet_has_the_same_limit_of_300000(self):
        self.assertEqual(self.check(sheet=pad(WORLD_SHEET, 250000), stem="world").fails, [])
        self.assertFails(self.check(sheet=pad(WORLD_SHEET, 300001), stem="world"), "300001", "300000")

    def test_the_token_estimate_counts_japanese_characters_once_and_other_bytes_by_four(self):
        self.assertEqual(cs.estimate_tokens("あい" + "abcd" * 2), 2 + 2)


class SourceTests(Fixture):
    def test_a_bullet_without_a_source_fails(self):
        s = self.mutated(" (source: raw/alpha/log/4.txt) [F0004]", " [F0004]")
        self.assertFails(self.check(sheet=s), "F0004")

    def test_an_occupations_row_without_a_source_fails(self):
        s = self.mutated("| baker | raw/alpha/log/1.txt | O0001 |", "| baker |  | O0001 |")
        self.assertFails(self.check(sheet=s), "O0001")

    def test_a_contradictions_row_with_one_source_fails(self):
        s = self.mutated("| 「short」 short | raw/alpha/log/2.txt |", "| 「short」 short |  |")
        self.assertFails(self.check(sheet=s), "D0001")

    def test_a_cited_path_absent_from_the_extraction_file_fails(self):
        s = self.mutated("raw/alpha/log/4.txt) [F0004]", "raw/alpha/log/99.txt) [F0004]")
        self.assertFails(self.check(sheet=s), "raw/alpha/log/99.txt")


class QuoteTests(Fixture):
    def test_a_quote_not_in_the_extraction_file_fails(self):
        s = self.mutated("「Over here」 — narration", "「Not here」 — narration")
        self.assertFails(self.check(sheet=s), "Not here")

    def test_a_quote_in_a_settled_reading_must_also_exist(self):
        s = self.mutated("| Both stand |", "| 「Made up」 |")
        self.assertFails(self.check(sheet=s), "Made up")


class AccountingTests(Fixture):
    def test_a_sheet_that_omits_one_fact_id_fails(self):
        s = self.mutated("- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]\n", "")
        self.assertFails(self.check(sheet=s), "F0004", "missing")

    def test_two_extraction_bullets_with_the_same_quote_and_source_need_two_ids(self):
        s = self.mutated("- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]\n", "")
        self.assertFails(self.check(sheet=s), "F0002")

    def test_a_merged_bullet_carrying_both_ids_passes(self):
        s = self.mutated("log/1.txt) [F0001]\n- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]",
                         "log/1.txt) [F0001; F0002]")
        self.assertEqual(self.check(sheet=s).fails, [])

    def test_a_bullet_that_drops_the_quote_but_keeps_speaker_gloss_source_and_id_passes(self):
        s = self.mutated("- 「Over here」 — narration — she is here", "- narration — she is here")
        s = pad(s, 299995)   # with the omitted quote put back the sheet would pass the 300,000-byte limit: rung 3 was needed
        self.assertEqual(self.check(sheet=s).fails, [])

    def test_a_bullet_with_a_wrong_quote_among_merged_ids_fails(self):
        s = self.mutated("- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]",
                         "- 「See you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]")
        self.assertFails(self.check(sheet=s), "F0002")

    def test_an_id_on_two_lines_fails(self):
        s = self.mutated("[F0004]", "[F0004]\n- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]")
        self.assertFails(self.check(sheet=s), "F0004", "more than one")

    def test_an_id_in_the_wrong_section_fails(self):
        s = self.mutated("(source: raw/alpha/card/1.txt) [P0002]", "(source: raw/alpha/card/1.txt) [F0004]")
        self.assertFails(self.check(sheet=s), "F0004")

    def test_an_unknown_id_fails(self):
        s = self.mutated("[F0004]", "[F0004; F0099]")
        self.assertFails(self.check(sheet=s), "F0099")

    def test_a_profile_line_whose_japanese_value_differs_fails(self):
        s = self.mutated("(5月2日)", "(5月3日)")
        self.assertFails(self.check(sheet=s), "P0002")

    def test_a_profile_line_whose_field_differs_fails(self):
        s = self.mutated("- Profile: Birthday: 2 May", "- Profile: Birth day: 2 May")
        self.assertFails(self.check(sheet=s), "P0002")

    def test_a_bullet_whose_speaker_differs_fails(self):
        s = self.mutated("— narration — she is here", "— Narrator — she is here")
        self.assertFails(self.check(sheet=s), "F0004")

    def test_a_bullet_whose_gloss_differs_fails(self):
        s = self.mutated("— narration — she is here", "— narration — she is there")
        self.assertFails(self.check(sheet=s), "F0004")

    def test_a_merged_bullet_missing_one_merged_gloss_fails(self):
        s = self.mutated("- 「Thank you」 — Ann — says thanks (source: raw/alpha/log/1.txt) [F0002]\n", "")
        s = s.replace("says thanks (source: raw/alpha/log/1.txt) [F0001]",
                      "says thanks (source: raw/alpha/log/1.txt) [F0001]\n- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0002; F0004]")
        s = s.replace("- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]\n", "")
        self.assertFails(self.check(sheet=s), "F0002")

    def test_a_bullet_that_drops_a_source_path_fails(self):
        s = self.mutated("(source: raw/alpha/log/2.txt; raw/alpha/log/3.txt)", "(source: raw/alpha/log/2.txt)")
        self.assertFails(self.check(sheet=s), "F0003")

    def test_a_lower_confidence_mark_after_the_id_list_fails(self):
        s = self.mutated("[batch 004, lower confidence] [F0003]", "[F0003] [batch 004, lower confidence]")
        self.assertFails(self.check(sheet=s), "F0003")

    def test_a_missing_lower_confidence_mark_fails(self):
        s = self.mutated("[batch 004, lower confidence] [F0003]", "[F0003]")
        self.assertFails(self.check(sheet=s), "F0003", "lower")

    def test_a_merged_line_needs_a_mark_for_every_lower_confidence_batch_its_ids_come_from(self):
        ext = EXTRACTION.replace("- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt)\n",
                                 "- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt)\n\n### Sweep batch 006\n\n"
                                 "- 「Later」 — Ann — says later (source: raw/alpha/log/2.txt)\n")
        self.assertIn("batch 006", ext)
        self.put("reference/extraction/%s.md" % STEM, ext)
        base = self.mutated("- 「See you」 — Annie — says see you (source: raw/alpha/log/2.txt; raw/alpha/log/3.txt) [batch 004, lower confidence] [F0003]",
                            "- 「See you」 — Annie — says see you; 「Later」 — Ann — says later (source: raw/alpha/log/2.txt; raw/alpha/log/3.txt) %s [F0003; F0005]")
        both = self.check(sheet=base % "[batch 004, lower confidence] [batch 006, lower confidence]")
        self.assertNotIn("lower-confidence mark", "\n".join(both.fails))
        one = self.check(sheet=base % "[batch 004, lower confidence]")
        self.assertFails(one, "F0003", "batch 006")

    def test_a_lower_confidence_mark_on_a_trusted_batch_fails(self):
        s = self.mutated("(source: raw/alpha/log/4.txt) [F0004]", "(source: raw/alpha/log/4.txt) [batch 005, lower confidence] [F0004]")
        self.assertFails(self.check(sheet=s), "F0004", "lower")

    def test_a_connections_row_whose_fact_differs_fails(self):
        s = self.mutated("they are friends", "they are rivals")
        self.assertFails(self.check(sheet=s), "C0002")

    def test_a_contradictions_row_whose_side_b_differs_fails(self):
        s = self.mutated("「short」 short", "「short」 very short")
        self.assertFails(self.check(sheet=s), "D0001")

    def test_a_missing_occupation_id_fails(self):
        s = self.mutated("| baker | raw/alpha/log/1.txt | O0001 |\n", "")
        self.assertFails(self.check(sheet=s), "O0001")


class ShapeTests(Fixture):
    def test_a_heading_outside_the_topic_menu_fails(self):
        s = self.mutated("### Speech", "### Gossip")
        self.assertFails(self.check(sheet=s), "Gossip")

    def test_a_missing_section_fails(self):
        s = self.mutated("## Occupations\n\n| Occupation | Source | Ids |\n|---|---|---|\n| baker | raw/alpha/log/1.txt | O0001 |\n\n", "")
        self.assertFails(self.check(sheet=s), "Occupations")

    def test_sections_out_of_order_fail(self):
        s = self.mutated("## Provenance\n\nExtraction file: ann.md\nBatches: launch 03; sweep 004; sweep 005\nFacts: 4 facts; 1 lower-confidence\nRuled gaps: none\nSheet size: 0 bytes\n", "")
        s = s.replace("## Profile", "## Provenance\n\nx\n\n## Profile")
        self.assertFails(self.check(sheet=s), "order")

    def test_a_wrong_table_column_fails(self):
        s = self.mutated("| Kind | From | To | Fact | Source | Ids |", "| Kind | From | To | Statement | Source | Ids |")
        self.assertFails(self.check(sheet=s), "Connections")

    def test_a_missing_frontmatter_key_fails(self):
        s = self.mutated('resources: ["ann.md"]\n', "")
        self.assertFails(self.check(sheet=s), "resources")

    def test_a_sheet_that_pairs_with_no_extraction_file_fails(self):
        r = self.check(sheet=SHEET, stem="nobody")
        self.assertFails(r, "extraction file")

    def test_a_facts_bullet_outside_a_topic_heading_fails(self):
        s = self.mutated("### Background\n\n", "")
        self.assertFails(self.check(sheet=s), "topic")

    def test_a_level_four_heading_stands_only_under_the_story_topic(self):
        s = self.mutated("### Speech\n\n", "### Speech\n\n#### A scene\n\n")
        self.assertFails(self.check(sheet=s), "only under `### Stories`")
        s = self.mutated("### Speech\n\n", "### Stories\n\n#### A scene\n\n")
        self.assertEqual(self.check(sheet=s).fails, [])


class ExtractionOddityTests(Fixture):
    """Rows the extraction file holds in a shape the sweep left: a source cell with no path, a bullet with no quote."""

    def test_a_row_the_extraction_gives_no_path_is_carried_verbatim_and_passes(self):
        ex = EXTRACTION.replace("| baker | raw/alpha/log/1.txt |", "| baker | self-described |")
        self.put("reference/extraction/%s.md" % STEM, ex)
        s = SHEET.replace("| baker | raw/alpha/log/1.txt | O0001 |", "| baker | self-described | O0001 |")
        self.assertEqual(self.check(sheet=s).fails, [])
        s = SHEET.replace("| baker | raw/alpha/log/1.txt | O0001 |", "| baker | said by others | O0001 |")
        self.assertFails(self.check(sheet=s), "O0001")

    def test_a_bullet_the_extraction_wrote_with_no_quote_needs_speaker_and_gloss(self):
        ex = EXTRACTION.replace("- 「Over here」 — narration", "-  — narration")
        self.put("reference/extraction/%s.md" % STEM, ex)
        s = SHEET.replace("- 「Over here」 — narration", "- narration")
        self.assertEqual(self.check(sheet=s).fails, [])
        s = SHEET.replace("- 「Over here」 — narration — she is here", "- narration — she is gone")
        self.assertFails(self.check(sheet=s), "F0004")


class OpenRowTests(Fixture):
    def test_an_open_row_is_a_hold_not_a_failure(self):
        s = self.mutated("| Both stand |", "| OPEN |")
        r = self.check(sheet=s)
        self.assertEqual(r.fails, [])
        self.assertEqual(r.holds, 1)


class SetTests(Fixture):
    def test_a_folder_with_a_sheet_for_an_unknown_name_fails(self):
        self.put("reference/sheets/zzz.md", SHEET)
        reports, set_fails = cs.check_folder(self.ctx)
        self.assertTrue(any("zzz" in f for f in set_fails), set_fails)

    def test_a_complete_check_lists_the_missing_sheets(self):
        reports, set_fails = cs.check_folder(self.ctx, require_complete=True)
        self.assertTrue(any("ann" in f and "missing" in f for f in set_fails), set_fails)
        self.assertTrue(any("world" in f and "missing" in f for f in set_fails), set_fails)


class RenderingCheckTests(unittest.TestCase):
    def setUp(self):
        self.settings = settings()

    def fails(self, *pairs):
        return dict(cs.check_renderings([("P%04d" % (i + 1),) + p for i, p in enumerate(pairs)], self.settings))

    def test_a_correct_file_passes(self):
        self.assertEqual(self.fails(("北町", "North Town"), ("4月10日", "10 April"), ("true", "true")), {})

    def test_an_empty_rendering_fails(self):
        self.assertIn("P0001", self.fails(("北町", "  ")))

    def test_one_katakana_character_fails(self):
        self.assertIn("P0001", self.fails(("北町", "North ス Town")))

    def test_two_different_long_values_with_one_rendering_fail(self):
        f = self.fails(("私はテストです。", "I am a test"), ("僕はテストでした。", "i am a test"))
        self.assertEqual(sorted(f), ["P0001", "P0002"])

    def test_values_that_differ_only_in_a_fullwidth_space_may_share_a_rendering(self):
        self.assertEqual(self.fails(("私は　テストです。", "I am a test"), ("私はテストです。", "I am a test")), {})

    def test_an_english_value_and_its_japanese_original_may_share_a_rendering(self):
        pairs = [("P0001", "Yamada Hanako", "Yamada Hanako", "Official name (en)"), ("P0002", "山田花子", "Yamada Hanako", "Official name (ja)"),
                 ("P0003", "Taro Sato", "Taro Sato", "Voice (en)")]
        self.assertEqual(cs.check_renderings(pairs, self.settings), [])
        # with no name field pattern no Field is a name row, so the Japanese value may not take the English value's rendering
        # (the English value repeats itself, which is never a reuse)
        self.assertEqual(sorted(dict(cs.check_renderings(pairs, settings(renderings={})))), ["P0002"])

    def test_each_listed_placeholder_fails(self):
        for phrase in ("See the original.", "Text of the source", "A line of dialogue"):
            with self.subTest(phrase):
                self.assertIn("P0001", self.fails(("北町", phrase)))

    def test_a_thirty_character_value_rendered_in_ten_characters_fails(self):
        self.assertIn("P0001", self.fails(("あ" * 30, "ten chars.")))
        self.assertEqual(self.fails(("あ" * 30, "x" * 16)), {})

    def test_a_date_rendered_without_its_day_fails(self):
        self.assertIn("P0001", self.fails(("4月10日", "April")))
        self.assertEqual(self.fails(("4月10日", "April 10")), {})

    def test_a_code_value_must_be_rendered_as_itself(self):
        self.assertIn("P0001", self.fails(("st", "speed")))
        self.assertEqual(self.fails(("st", "st")), {})

    def test_a_numeric_value_is_not_a_literal_code(self):
        self.assertEqual(self.fails(("5", "five"), ("10:30", "half past ten, 10:30")), {})
        self.assertIn("P0001", self.fails(("5", "six")))

    def test_a_foreign_locale_name_may_share_the_rendering_of_a_japanese_name(self):
        pairs = [("P0001", "山田花子", "Yamada Hanako", "Name (ja)"), ("P0002", "山田花子", "Yamada Hanako", "Name_zh_tw"),
                 ("P0003", "야마다 하나코", "Yamada Hanako", "Name_ko")]
        self.assertEqual(cs.check_renderings(pairs, self.settings), [])


class RenderFileTests(unittest.TestCase):
    IDS = ["P0001", "P0002", "P0003"]

    def parse(self, text):
        return cs.parse_render_file(text, self.IDS)

    def test_a_correct_file_parses(self):
        got, fails = self.parse("P0001: one\nP0002: two\nP0003: three\n")
        self.assertEqual((got["P0002"], fails), ("two", []))

    def test_a_missing_id_is_listed(self):
        self.assertEqual(self.parse("P0001: one\nP0003: three\n")[1], [("P0002", "the id is missing")])

    def test_a_duplicated_id_is_listed(self):
        self.assertIn("P0002", [i for i, _ in self.parse("P0001: one\nP0002: two\nP0002: again\nP0003: three\n")[1]])

    def test_an_unknown_id_is_listed(self):
        self.assertIn("P0009", [i for i, _ in self.parse("P0001: one\nP0002: two\nP0003: three\nP0009: x\n")[1]])

    def test_a_malformed_line_is_listed(self):
        self.assertIn("line 2", [i for i, _ in self.parse("P0001: one\nthis is not it\nP0002: two\nP0003: three\n")[1]])

    def test_an_out_of_order_file_is_listed(self):
        f = self.parse("P0002: two\nP0001: one\nP0003: three\n")[1]
        self.assertEqual({i for i, _ in f}, {"P0001", "P0002"})


class InjectedSectionTests(Fixture):
    def sections(self, stem=STEM):
        ex = self.ctx.extraction(stem)
        rend = {r.id: "r%s" % r.id for r in ex.profile}
        return ex, cs.profile_sections(ex, rend, stem == "world", self.ctx.settings)

    def test_a_sheet_whose_profile_equals_the_built_section_passes(self):
        ex, sec = self.sections()
        sheet = cs.inject_section(SHEET, "Profile", sec["Profile"])
        self.assertEqual(cs.injected_fails(sheet, sec), [])

    def test_a_profile_that_differs_by_one_byte_fails(self):
        ex, sec = self.sections()
        sheet = cs.inject_section(SHEET, "Profile", sec["Profile"]).replace("rP0001", "rP0001 ", 1)
        self.assertEqual(len(cs.injected_fails(sheet, sec)), 1)

    def test_a_world_sheet_whose_catalogue_differs_fails(self):
        ex, sec = self.sections("world")
        self.assertEqual(list(sec), ["Festivals", "Items"])
        sheet = cs.inject_section(cs.inject_section(WORLD_SHEET, "Festivals", sec["Festivals"]), "Items", sec["Items"])
        self.assertEqual(cs.injected_fails(sheet, sec), [])
        self.assertEqual(len(cs.injected_fails(sheet.replace("rP0002", "rP0002!"), sec)), 1)

    def test_the_sheet_check_runs_the_rendering_check_over_the_profile_lines(self):
        r = self.check(sheet=self.mutated("I am a test.", "See the original"))
        self.assertFails(r, "rendering: P0003")
        self.assertEqual(r.addrs[0], "P0003")
        self.assertEqual(self.check().renderings_passed, 3)

    def test_failures_carry_the_address_a_patch_can_name(self):
        r = self.check(sheet=self.mutated("says thanks", "says THANKS", 1))
        self.assertIn("F0001", r.addrs)


class NumberingTests(unittest.TestCase):
    def test_ids_run_in_file_order_per_kind(self):
        ex = cs.parse_extraction(EXTRACTION, settings())
        self.assertEqual([r.id for r in ex.profile], ["P0001", "P0002", "P0003"])
        self.assertEqual([r.id for r in ex.facts], ["F0001", "F0002", "F0003", "F0004"])
        self.assertEqual([r.id for r in ex.occupations], ["O0001"])
        self.assertEqual([r.id for r in ex.connections], ["C0001", "C0002"])
        self.assertEqual([r.id for r in ex.discrepancies], ["D0001"])
        self.assertEqual(ex.facts[2].batch, "004")
        self.assertEqual(ex.facts[0].batch, None)

    def test_the_numbered_copy_carries_every_id_and_parses_back(self):
        text = cs.number_extraction(EXTRACTION, settings())
        for i in ("P0001", "P0003", "F0001", "F0004", "O0001", "C0002", "D0001"):
            self.assertIn(i, text)
        back = cs.parse_extraction(text, settings())
        orig = cs.parse_extraction(EXTRACTION, settings())
        for kind in ("profile", "facts", "occupations", "connections", "discrepancies"):
            with self.subTest(kind):
                self.assertEqual([(r.id, r.cells) for r in getattr(back, kind)], [(r.id, r.cells) for r in getattr(orig, kind)])


class WorldSetTests(Fixture):
    """The world sheet delivered as the files the settings name, checked as one set."""

    def put_world(self, parts=None):
        parts = parts if parts is not None else cs.split_world(sized(WORLD_SHEET), self.ctx.settings)
        for name, text in parts.items():
            self.put("reference/sheets/%s.md" % name, text)
        return parts

    def test_the_split_gives_the_four_named_files_in_order(self):
        parts = cs.split_world(sized(WORLD_SHEET), self.ctx.settings)
        self.assertEqual(list(parts), list(WORLD_FILES))
        self.assertIn("### The town", parts[WORLD_FILES[0]])
        self.assertIn("## Connections", parts[WORLD_FILES[0]])
        self.assertIn("## Provenance", parts[WORLD_FILES[0]])
        self.assertIn("## Festivals", parts[WORLD_FILES[3]])
        self.assertIn("## Items", parts[WORLD_FILES[3]])
        self.assertNotIn("## Facts", parts[WORLD_FILES[3]])
        self.assertIn('description: "World facts, part 2: customs."', parts[WORLD_FILES[1]])
        for text in parts.values():
            self.assertIn('resources: ["world.md"]', text)

    def test_the_split_refuses_text_before_the_first_section(self):
        sheet = sized(WORLD_SHEET)
        stray = sheet.replace("\n---\n", "\n---\n\nA stray line the parts would not carry.\n", 1)
        self.assertNotEqual(stray, sheet)
        with self.assertRaises(ValueError) as caught:
            cs.split_world(stray, self.ctx.settings)
        self.assertIn("A stray line", str(caught.exception))

    def test_the_split_refuses_a_repeated_known_section(self):
        dup = sized(WORLD_SHEET).rstrip("\n") + "\n\n## Connections\n\n- a second Connections section\n"
        with self.assertRaises(ValueError) as caught:
            cs.split_world(dup, self.ctx.settings)
        self.assertIn("Connections", str(caught.exception))

    def test_the_split_keeps_every_line_of_the_sheet_once(self):
        sheet = sized(WORLD_SHEET)
        parts = cs.split_world(sheet, self.ctx.settings)
        body = lambda t: [l for l in t.split("---\n", 2)[2].splitlines() if l.strip()]
        got = sorted(l for t in parts.values() for l in body(t) if not l.startswith("## Facts") and not l.startswith("Sheet size"))
        want = sorted(l for l in body(sheet) if not l.startswith("## Facts") and not l.startswith("Sheet size"))
        self.assertEqual(got, want)

    def test_the_provenance_size_line_is_the_size_of_the_file_that_holds_it(self):
        t = cs.split_world(sized(WORLD_SHEET), self.ctx.settings)[WORLD_FILES[0]]
        self.assertIn("Sheet size: %d bytes" % len(t.encode("utf-8")), t)

    def test_the_four_files_pass_as_one_set_with_the_ids_counted_across_them(self):
        self.put_world()
        reports, set_fails = cs.check_folder(self.ctx)
        self.assertEqual([f for f in set_fails if "ann" not in f and "missing" not in f], [])
        world = [r for r in reports if r.name == "world"]
        self.assertEqual(len(world), 1)
        self.assertEqual(world[0].fails, [])
        self.assertEqual(world[0].counts["P"], (2, 2))
        self.assertEqual(world[0].counts["F"], (1, 1))
        for r in reports:
            if r.name in WORLD_FILES:
                self.assertEqual(r.fails, [], r.name)

    def test_an_id_missing_from_every_file_fails_the_set(self):
        parts = self.put_world()
        k = WORLD_FILES[3]
        self.put_world({k: parts[k].replace("- Item 7: glowing stone (光る石) (source: raw/alpha/items/7.txt) [P0002]\n", "")})
        reports, _ = cs.check_folder(self.ctx)
        w = next(r for r in reports if r.name == "world")
        self.assertTrue(any("P0002" in f and "missing" in f for f in w.fails), w.fails)

    def test_naming_one_world_file_still_checks_the_ids_across_all_four(self):
        parts = self.put_world()
        k = WORLD_FILES[3]
        self.put_world({k: parts[k].replace("- Item 7: glowing stone (光る石) (source: raw/alpha/items/7.txt) [P0002]\n", "")})
        only = [self.root / "reference" / "sheets" / (WORLD_FILES[0] + ".md")]
        reports, _ = cs.check_folder(self.ctx, only=only)
        w = [r for r in reports if r.name == "world"]
        self.assertEqual(len(w), 1)
        self.assertTrue(any("P0002" in f and "missing" in f for f in w[0].fails), w[0].fails)
        self.assertEqual([r.name for r in reports if r.name in WORLD_FILES], [WORLD_FILES[0]])

    def test_an_id_on_two_files_fails_the_set(self):
        parts = self.put_world()
        k = WORLD_FILES[1]
        extra = "## Facts\n\n### Customs\n\n- 「The town」 — narration — the town (source: raw/alpha/log/4.txt) [F0001]\n"
        self.put_world({k: parts[k].rstrip("\n").split("\n---\n", 1)[0] + "\n---\n\n" + extra})
        reports, _ = cs.check_folder(self.ctx)
        w = next(r for r in reports if r.name == "world")
        self.assertTrue(any("F0001" in f and "more than one" in f for f in w.fails), w.fails)

    def test_each_file_is_held_to_the_limit_on_its_own(self):
        parts = cs.split_world(sized(WORLD_SHEET), self.ctx.settings)
        k = WORLD_FILES[1]
        parts[k] = parts[k] + "x" * (300000 + 1 - len(parts[k].encode("utf-8")))
        self.put_world(parts)
        reports, _ = cs.check_folder(self.ctx)
        self.assertTrue(any("exceeds the limit of 300000" in f for f in next(r for r in reports if r.name == k).fails))
        self.assertEqual(next(r for r in reports if r.name == WORLD_FILES[0]).fails, [])

    def test_a_world_md_beside_the_four_files_fails_the_set_check(self):
        self.put_world()
        self.put("reference/sheets/world.md", sized(WORLD_SHEET))
        _, set_fails = cs.check_folder(self.ctx)
        self.assertTrue(any("world.md" in f and "the four files" in f for f in set_fails), set_fails)

    def test_a_missing_world_file_fails_the_set_check(self):
        self.put_world()
        (self.root / "reference" / "sheets" / (WORLD_FILES[2] + ".md")).unlink()
        _, set_fails = cs.check_folder(self.ctx)
        self.assertTrue(any(WORLD_FILES[2] in f and "missing" in f for f in set_fails), set_fails)

    def test_a_complete_check_names_the_four_files_and_not_world_md(self):
        _, set_fails = cs.check_folder(self.ctx, require_complete=True)
        for n in WORLD_FILES:
            self.assertTrue(any(n in f and "missing" in f for f in set_fails), (n, set_fails))
        self.assertFalse(any("sheet for world is missing" in f for f in set_fails))

    def test_a_world_file_with_a_wrong_section_fails_its_shape(self):
        parts = cs.split_world(sized(WORLD_SHEET), self.ctx.settings)
        k = WORLD_FILES[3]
        parts[k] = parts[k].replace("## Items", "## Connections")
        self.put_world(parts)
        reports, _ = cs.check_folder(self.ctx)
        self.assertTrue(any("sections are not these" in f for f in next(r for r in reports if r.name == k).fails))


# ---------------------------------------------------------------------------------------------- the settings defaults
class DefaultsTests(Fixture):
    """A world with no settings file gets every default: no size limit, no topic menu, no scope, one world file, no rendering check."""
    settings_data = None
    rules = None

    def test_no_settings_file_gives_every_default(self):
        s = self.ctx.settings
        self.assertEqual((s.source_prefix, s.rules_module, s.size_limit, s.character_topics, s.story_topic, s.world_topics),
                         ("raw/", None, None, None, None, None))
        self.assertEqual(s.world_sections, ["Facts", "Connections", "Contradictions", "Provenance"])
        self.assertEqual((s.world_catalogues, s.world_files, s.renderings, s.characters, s.ruling_file, s.standing_rulings),
                         ([], None, None, None, None, {}))
        self.assertEqual(s.provenance_labels, ["Extraction file", "Batches", "Facts", "Sheet size"])
        self.assertIsNone(self.ctx.rules)
        self.assertIsNone(self.ctx.scope)

    def test_with_no_size_limit_the_size_is_printed_and_not_checked(self):
        s = pad(BARE_SHEET, 300001)
        r = self.check(sheet=s)
        self.assertIsNone(r.limit)
        self.assertFalse(any(f.startswith("size") for f in r.fails), r.fails)

    def test_with_no_size_limit_a_dropped_quote_is_never_justified(self):
        s = BARE_SHEET.replace("- 「Over here」 — narration — she is here", "- narration — she is here")
        self.assertFails(self.check(sheet=s), "no size limit")

    def test_with_no_topic_menu_any_topic_heading_passes(self):
        s = BARE_SHEET.replace("### Speech", "### Gossip").replace("### Background\n\n", "### Anything\n\n#### A scene\n\n")
        self.assertEqual(self.check(sheet=s).fails, [])

    def test_the_default_provenance_labels_have_no_ruled_gaps_line(self):
        self.assertEqual(self.check(sheet=BARE_SHEET).fails, [])
        self.assertFails(self.check(sheet=SHEET), "Ruled gaps")

    def test_with_no_renderings_setting_the_rendering_check_does_not_run(self):
        s = BARE_SHEET.replace("I am a test.", "")
        r = self.check(sheet=s)
        self.assertEqual(r.fails, [])
        self.assertEqual(r.renderings_passed, 0)

    def test_with_no_lower_batches_function_no_batch_is_lower_confidence(self):
        s = SHEET.replace("Ruled gaps: none\n", "")
        self.assertFails(self.check(sheet=s), "F0003", "none of its batches is lower confidence")
        self.assertEqual(self.ctx.lower_batches(self.ctx.extraction(STEM)), set())

    def test_with_no_world_files_setting_the_world_sheet_is_one_file_world_md(self):
        world = WORLD_SHEET.replace("Ruled gaps: none\n", "").replace("## Festivals\n\n- Festival 1: spring festival (春祭り) (source: raw/alpha/festivals.txt) [P0001]\n\n", "")
        world = world.replace("## Items\n\n- Item 7: glowing stone (光る石) (source: raw/alpha/items/7.txt) [P0002]\n\n", "")
        self.put("reference/extraction/world.md", WORLD_EXTRACTION.replace("| Festival 1 | 春祭り | raw/alpha/festivals.txt |\n", "").replace(
            "| Item 7 | 光る石 | raw/alpha/items/7.txt |\n", ""))
        r = self.check(sheet=world, stem="world")
        self.assertEqual(r.fails, [])
        self.assertEqual(r.counts["F"], (1, 1))
        _, set_fails = cs.check_folder(self.ctx)
        self.assertEqual(set_fails, [])
        _, set_fails = cs.check_folder(self.ctx, require_complete=True)
        self.assertEqual(set_fails, [])   # no scope: no character sheet is asked for; world.md stands
        self.assertEqual(list(cs.split_world(sized(world), self.ctx.settings)), ["world"])

    def test_with_no_scope_any_sheet_name_is_accepted(self):
        self.put("reference/sheets/zzz.md", SHEET)
        _, set_fails = cs.check_folder(self.ctx)
        self.assertFalse(any("not a character in scope" in f for f in set_fails), set_fails)

    def test_the_characters_setting_is_the_scope_when_no_rules_module_gives_one(self):
        self.put("reference/source-checks.json", json.dumps({"characters": ["bo"]}))
        ctx = cs.Context(self.root)
        self.assertEqual(ctx.scope, {"bo"})
        p = self.put("reference/sheets/ann.md", sized(SHEET))
        self.assertFails(cs.check_sheet(p, ctx), "ann is not a character in scope")

    def test_a_settings_file_with_an_unknown_key_or_a_wrong_type_is_an_error(self):
        self.put("reference/source-checks.json", json.dumps({"size_limt": 5}))
        with self.assertRaises(cs.SettingsError):
            cs.Context(self.root)
        self.put("reference/source-checks.json", json.dumps({"size_limit": "big"}))
        with self.assertRaises(cs.SettingsError):
            cs.Context(self.root)


# ---------------------------------------------------------------------------------------------- the rules module
class RulesModuleTests(Fixture):
    """Each of the four functions of a rules module the test writes, and the failures of a rules module."""

    def use_rules(self, text):
        self.put("rules/world_rules.py", text)
        self.ctx = cs.Context(self.root)

    def test_the_scope_function_gives_the_scope_over_the_characters_setting(self):
        self.use_rules(RULES + "\ndef scope(world_root):\n    return {'ann', 'bo'}\n")
        self.assertEqual(self.ctx.scope, {"ann", "bo"})
        _, set_fails = cs.check_folder(self.ctx, require_complete=True)
        self.assertTrue(any("the sheet for bo is missing" in f for f in set_fails), set_fails)

    def test_the_lower_batches_function_is_given_the_sweep_batches_of_the_extraction_file(self):
        self.use_rules("SEEN = []\ndef lower_batches(world_root, batches):\n    SEEN.append(set(batches))\n    return set(batches)\n")
        r = self.check()
        self.assertEqual(self.ctx.rules.SEEN, [{"004", "005"}])
        self.assertFails(r, "F0004", "lower-confidence batch")

    def test_the_rulings_function_gives_the_rows_settled_by_a_ruling(self):
        self.use_rules(RULES + "\ndef rulings(world_root, sheet_name):\n    return {'D0001': 3} if sheet_name == 'ann' else {}\n")
        self.assertFails(self.check(), "D0001 is settled by a recorded ruling (question 3)", "ruling: notes/Rulings.md question 3")
        s = self.mutated("Two stories differ. |", "Two stories differ; ruling: notes/Rulings.md question 3 |")
        self.assertEqual(self.check(sheet=s).fails, [])
        s = self.mutated("Two stories differ. |", "Two stories differ; ruling: notes/Rulings.md question 4 |")
        self.assertFails(self.check(sheet=s), "which no recorded ruling gives")

    def test_a_standing_ruling_may_be_cited_by_any_row(self):
        s = self.mutated("Two stories differ. |", "Held twice; ruling: notes/Rulings.md question 7 |")
        self.assertEqual(self.check(sheet=s).fails, [])
        s = self.mutated("Two stories differ. |", "Held twice; ruling: notes/Rulings.md question 8 |")
        self.assertFails(self.check(sheet=s), "which no recorded ruling gives")

    def test_the_sheet_checks_function_adds_its_lines_to_a_character_sheet_only(self):
        self.use_rules(RULES + "\nCALLS = []\ndef sheet_checks(world_root, sheet_path, sheet_name, extraction):\n"
                       "    CALLS.append((sheet_path.name, sheet_name, len(extraction.facts)))\n"
                       "    return [('entry: the entry of %s is missing' % sheet_name, 'entry:Name'), ('note: a second line', None)]\n")
        r = self.check()
        self.assertEqual(r.fails[-2:], ["entry: the entry of ann is missing", "note: a second line"])
        self.assertEqual(r.addrs[-2:], ["entry:Name", None])
        self.assertEqual(self.ctx.rules.CALLS, [("ann.md", "ann", 4)])
        self.assertEqual(self.check(sheet=WORLD_SHEET, stem="world").fails, [])
        self.assertEqual(len(self.ctx.rules.CALLS), 1)

    def test_a_missing_rules_module_is_an_error(self):
        (self.root / "rules" / "world_rules.py").unlink()
        with self.assertRaises(cs.RulesError) as caught:
            cs.Context(self.root)
        self.assertIn("world_rules.py", str(caught.exception))

    def test_a_rules_module_that_cannot_be_imported_is_an_error(self):
        with self.assertRaises(cs.RulesError) as caught:
            self.use_rules("def scope(:\n")
        self.assertIn("cannot be imported", str(caught.exception))

    def test_a_function_that_raises_is_an_error_naming_the_file_and_the_function(self):
        self.use_rules("def rulings(world_root, sheet_name):\n    raise KeyError('x')\n")
        with self.assertRaises(cs.RulesError) as caught:
            self.check()
        self.assertIn("world_rules.py", str(caught.exception))
        self.assertIn("rulings", str(caught.exception))

    def test_a_rulings_mapping_needs_row_id_keys_and_non_negative_whole_numbers(self):
        for bad in ("{'DOOO1': 1}", "{'D0001': -1}", "{'D1': 1}", "{'D0001': 1.5}", "{'D0001': True}", "{'P0001': 1}", "{'F0001': 1}", "{'O0001': 1}", "{'C0001': 1}"):
            with self.subTest(bad):
                with self.assertRaises(cs.RulesError) as caught:
                    self.use_rules("def rulings(world_root, sheet_name):\n    return %s\n" % bad)
                    self.check()
                self.assertIn("rulings", str(caught.exception))
        self.use_rules("def rulings(world_root, sheet_name):\n    return {'D0001': 0, 'D0099': 3}\n")
        self.check()          # an id the extraction does not hold is not this check's concern

    def test_a_function_that_returns_another_shape_is_an_error(self):
        cases = {"scope": "def scope(world_root):\n    return ['ann']\n",
                 "lower_batches": "def lower_batches(world_root, batches):\n    return {'999'}\n",
                 "rulings": "def rulings(world_root, sheet_name):\n    return {'D0001': '3'}\n",
                 "sheet_checks": "def sheet_checks(world_root, sheet_path, sheet_name, extraction):\n    return ['one line']\n"}
        for name, text in cases.items():
            with self.subTest(name):
                with self.assertRaises(cs.RulesError) as caught:
                    self.use_rules(text)
                    self.check()
                self.assertIn(name, str(caught.exception))


# ---------------------------------------------------------------------------------------------- the command
class CommandTests(Fixture):
    def run_tool(self, *args, root=None):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT)] + list(args) + ["--world-root", str(root or self.root)],
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(root or self.root))

    def test_a_clean_folder_exits_0_and_a_failing_one_exits_1(self):
        self.put("reference/sheets/ann.md", sized(SHEET))
        p = self.run_tool()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("OK ann: ", p.stdout)
        self.assertIn("1 sheet(s) checked, 0 FAIL line(s), 0 open contradiction(s)", p.stdout)
        self.put("reference/sheets/ann.md", sized(SHEET.replace("[F0004]", "[F0004; F0099]")))
        p = self.run_tool()
        self.assertEqual(p.returncode, 1)
        self.assertIn("  FAIL ann: accounting: line", p.stdout)

    def test_a_settings_error_exits_2(self):
        self.put("reference/source-checks.json", json.dumps({"unknown_key": 1}))
        p = self.run_tool()
        self.assertEqual(p.returncode, 2)
        self.assertIn("unknown_key", p.stderr)
        p = self.run_tool("--settings", str(self.root / "no-such-file.json"))
        self.assertEqual(p.returncode, 2)

    def test_a_rules_error_exits_2(self):
        self.put("rules/world_rules.py", "def scope(world_root):\n    return 5\n")
        p = self.run_tool()
        self.assertEqual(p.returncode, 2)
        self.assertIn("scope", p.stderr)

    def test_the_settings_option_names_another_file(self):
        other = self.put("elsewhere.json", json.dumps({"size_limit": 10}))
        self.put("reference/sheets/ann.md", sized(SHEET))
        p = self.run_tool("--settings", str(other))
        self.assertEqual(p.returncode, 1)
        self.assertIn("exceeds the limit of 10", p.stdout)


class BareWorldCommandTests(unittest.TestCase):
    """The command run on an invented world with no settings file, no rules module and no script of the world's own."""

    def bare_world(self, d, sheet):
        w = Path(d)
        for rel, text in (("reference/extraction/ann.md", EXTRACTION), ("reference/sheets/ann.md", sized(sheet))):
            (w / rel).parent.mkdir(parents=True, exist_ok=True)
            (w / rel).write_bytes(text.encode("utf-8"))
        return w

    def command(self, w):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "--world-root", str(w), "--complete"],
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(w))

    BARE = BARE_SHEET

    def test_a_correct_sheet_passes(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.bare_world(d, self.BARE)
            self.assertFalse((w / "reference" / "source-checks.json").exists())
            self.assertEqual([p.suffix for p in w.rglob("*.py")], [])
            p = self.command(w)
            # --complete asks for the world sheet, world.md, which this world has not written; nothing else fails
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertEqual([l for l in p.stdout.splitlines() if "FAIL" in l and "FAIL line(s)" not in l], ["FAIL set: the world file world is missing"])
            self.assertIn("OK ann: ", p.stdout)
            self.assertIn("bytes, no limit", p.stdout)
            (w / "reference" / "extraction" / "world.md").write_bytes(WORLD_EXTRACTION.encode("utf-8"))
            world = WORLD_SHEET.replace("Ruled gaps: none\n", "").replace("## Festivals\n\n- Festival 1: spring festival (春祭り) (source: raw/alpha/festivals.txt) [P0001]\n\n", "")
            world = world.replace("## Items\n\n- Item 7: glowing stone (光る石) (source: raw/alpha/items/7.txt) [P0002]\n\n", "")
            (w / "reference" / "extraction" / "world.md").write_bytes(WORLD_EXTRACTION.replace("| Festival 1 | 春祭り | raw/alpha/festivals.txt |\n", "").replace(
                "| Item 7 | 光る石 | raw/alpha/items/7.txt |\n", "").encode("utf-8"))
            (w / "reference" / "sheets" / "world.md").write_bytes(sized(world).encode("utf-8"))
            p = self.command(w)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("2 sheet(s) checked, 0 FAIL line(s)", p.stdout)

    def test_a_sheet_with_a_missing_row_fails(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.bare_world(d, self.BARE.replace("| baker | raw/alpha/log/1.txt | O0001 |\n", ""))
            p = self.command(w)
            self.assertEqual(p.returncode, 1)
            self.assertIn("  FAIL ann: accounting: O0001 is missing from the sheet", p.stdout)


# ---------------------------------------------------------------------------------------------- the prose rule
class ProseTests(Fixture):
    """In a sheet's Profile, Facts and catalogue sections every non-blank line is a heading, a table row, a bullet, a continuation of a
    bullet (an indented line directly under a bullet or another continuation) or a paragraph line. A paragraph (a run of paragraph lines)
    with no extraction id of the paired extraction file fails under `prose:`; the other sections are not read by this rule."""

    PROFILE_END = "(source: raw/alpha/card/1.txt) [P0003]\n"
    FACTS_END = "(source: raw/alpha/log/4.txt) [F0004]\n"
    ITEMS_END = "(source: raw/alpha/items/7.txt) [P0002]\n"
    FESTIVALS_END = "(source: raw/alpha/festivals.txt) [P0001]\n"

    def with_after(self, marker, extra, sheet=SHEET):
        self.assertIn(marker, sheet)
        return sheet.replace(marker, marker + extra, 1)

    def prose_fails(self, report):
        return [f for f in report.fails if f.startswith("prose:")]

    def test_an_uncited_paragraph_fails_in_each_of_the_three_kinds_of_section(self):
        cases = [("Profile", self.with_after(self.PROFILE_END, "\nA loose paragraph with no id.\n"), "ann"),
                 ("Facts", self.with_after(self.FACTS_END, "\nA loose paragraph with no id.\n"), "ann"),
                 ("catalogue", self.with_after(self.ITEMS_END, "\nA loose paragraph with no id.\n", WORLD_SHEET), "world")]
        for kind, sheet, stem in cases:
            with self.subTest(kind):
                r = self.check(sheet=sheet, stem=stem)
                self.assertEqual(len(self.prose_fails(r)), 1, r.fails)
                self.assertIn("A loose paragraph", self.prose_fails(r)[0])
                self.assertEqual(r.fails, self.prose_fails(r))
                self.assertTrue(r.addrs[0].startswith("line:"), r.addrs)

    def test_a_catalogue_that_is_not_the_last_catalogue_is_read_too(self):
        r = self.check(sheet=self.with_after(self.FESTIVALS_END, "\nA loose paragraph with no id.\n", WORLD_SHEET), stem="world")
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)

    def test_a_paragraph_that_cites_an_extraction_id_passes(self):
        for kind, marker, sheet, stem in (("Profile", self.PROFILE_END, SHEET, "ann"), ("Facts", self.FACTS_END, SHEET, "ann"),
                                          ("catalogue", self.ITEMS_END, WORLD_SHEET, "world")):
            with self.subTest(kind):
                r = self.check(sheet=self.with_after(marker, "\nShe is the one who is here, as the line above says [F0001].\n", sheet), stem=stem)
                self.assertEqual(r.fails, [])

    def test_a_paragraph_that_names_an_id_the_extraction_file_does_not_hold_fails(self):
        r = self.check(sheet=self.with_after(self.FACTS_END, "\nA claim [F0099].\n"))
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)

    def test_a_bullet_wrapped_over_two_indented_lines_passes(self):
        wrapped = ("- 「Over here」 — narration —\n  she is here\n    (source: raw/alpha/log/4.txt)\n  [F0004]\n")
        s = self.mutated("- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]\n", wrapped)
        r = self.check(sheet=s)
        self.assertEqual(r.fails, [])
        self.assertEqual(r.counts["F"], (4, 4))

    def test_a_wrapped_profile_bullet_is_read_with_its_continuation(self):
        wrapped = "- Profile: Birthday: 2 May (5月2日)\n  (source: raw/alpha/card/1.txt) [P0002]\n"
        s = self.mutated("- Profile: Birthday: 2 May (5月2日) (source: raw/alpha/card/1.txt) [P0002]\n", wrapped)
        r = self.check(sheet=s)
        self.assertEqual(r.fails, [])
        self.assertEqual(r.renderings_passed, 3)

    def test_an_unindented_uncited_line_directly_under_a_bullet_fails_as_a_paragraph(self):
        s = self.with_after(self.FACTS_END, "this line wraps without an indent\n")
        r = self.check(sheet=s)
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)
        self.assertIn("this line wraps", self.prose_fails(r)[0])

    def test_star_plus_and_numbered_items_are_bullets_that_need_a_citation(self):
        item = "narration — she is here (source: raw/alpha/log/4.txt) [F0004]"
        for marker in ("*", "+", "1.", "1)"):
            with self.subTest(marker):
                s = self.mutated("- 「Over here」 — " + item, marker + " 「Over here」 — " + item)
                self.assertEqual(self.check(sheet=s).fails, [])
                wrapped = self.mutated("- 「Over here」 — " + item,
                                       marker + " 「Over here」 — narration —\n   she is here (source: raw/alpha/log/4.txt)\n   [F0004]")
                self.assertEqual(self.check(sheet=wrapped).fails, [])

    def test_an_uncited_numbered_or_star_item_fails_as_an_uncited_bullet_not_as_prose(self):
        for marker in ("*", "1."):
            with self.subTest(marker):
                s = self.mutated("- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0004]",
                                 marker + " 「Over here」 — narration — she is here")
                r = self.check(sheet=s)
                self.assertEqual(self.prose_fails(r), [])
                self.assertFails(r, "has no id list as its last item")

    def test_bold_text_at_the_start_of_a_line_is_a_paragraph_not_a_bullet(self):
        s = self.with_after(self.FACTS_END, "\n**Bold** words with no id\n")
        self.assertEqual(len(self.prose_fails(self.check(sheet=s))), 1)

    def test_an_unindented_line_under_a_bullet_that_cites_an_id_passes(self):
        s = self.with_after(self.FACTS_END, "this line wraps without an indent [F0004]\n")
        self.assertEqual(self.check(sheet=s).fails, [])

    def test_an_indented_line_after_a_blank_line_is_a_paragraph_line(self):
        s = self.with_after(self.FACTS_END, "\n  an indented line after a blank line\n")
        self.assertEqual(len(self.prose_fails(self.check(sheet=s))), 1)

    def test_an_indented_line_directly_under_a_heading_is_a_paragraph_line(self):
        s = self.mutated("### Speech\n\n", "### Speech\n  indented under a heading\n\n")
        self.assertEqual(len(self.prose_fails(self.check(sheet=s))), 1)

    def test_a_run_of_paragraph_lines_is_one_paragraph_cited_by_any_of_its_lines(self):
        run = "\nline one of a paragraph\nline two of the paragraph\nline three cites an id [F0001]\n"
        self.assertEqual(self.check(sheet=self.with_after(self.FACTS_END, run)).fails, [])
        uncited = "\nline one of a paragraph\nline two of the paragraph\nline three of the paragraph\n"
        r = self.check(sheet=self.with_after(self.FACTS_END, uncited))
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)   # one paragraph, one failure
        self.assertIn("line one of a paragraph", self.prose_fails(r)[0])

    def test_two_paragraphs_separated_by_a_blank_line_are_judged_apart(self):
        s = self.with_after(self.FACTS_END, "\nthis one cites an id [F0001]\n\nthis one does not\n")
        r = self.check(sheet=s)
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)
        self.assertIn("this one does not", self.prose_fails(r)[0])

    def test_a_paragraph_in_another_section_is_ignored(self):
        s = self.with_after("| baker | raw/alpha/log/1.txt | O0001 |\n", "\nA note about the occupations with no id.\n")
        self.assertEqual(self.check(sheet=s).fails, [])
        s = self.mutated("## Asset inventory\n\nNone recorded.\n", "## Asset inventory\n\nNone recorded. Some other words with no id.\n")
        self.assertEqual(self.check(sheet=s).fails, [])

    def test_the_placeholder_line_of_an_empty_section_is_not_a_claim(self):
        # the driver writes `None recorded.` into a Profile with no rows; the missing ids fail the accounting, but not the prose rule
        start, end = SHEET.index("- Profile: Home town"), SHEET.index("## Facts")
        s = SHEET[:start] + "None recorded.\n\n" + SHEET[end:]
        r = self.check(sheet=s)
        self.assertEqual(self.prose_fails(r), [])
        self.assertTrue(any("P0001 is missing" in f for f in r.fails), r.fails)


class ProseEdgeTests(Fixture):
    """Review round 10: the quotation check reads wrapped bullets whole; a list item is a bullet at any indent; a pipe-led line
    is a table row only with two cells between pipes; the placeholder stands only alone in its section."""

    FACTS_END = ProseTests.FACTS_END
    with_after = ProseTests.with_after
    prose_fails = ProseTests.prose_fails

    def test_a_quotation_split_over_a_continuation_is_checked(self):   # R10.F1
        s = self.mutated("(北町) (source: raw/alpha/card/1.txt) [P0001]",
                         "(北町) 「made up\n  words zzz」 (source: raw/alpha/card/1.txt) [P0001]")
        self.assertFails(self.check(sheet=s), "quote:", "made up")

    def test_the_same_quotation_on_one_line_fails_once(self):   # R10.F1
        s = self.mutated("(北町) (source: raw/alpha/card/1.txt) [P0001]",
                         "(北町) 「made up words zzz」 (source: raw/alpha/card/1.txt) [P0001]")
        self.assertEqual(len([f for f in self.check(sheet=s).fails if f.startswith("quote:")]), 1)

    def test_an_indented_list_item_after_an_uncited_line_is_a_bullet_not_a_citation(self):   # R10.F2
        for marker in ("-", "*", "1."):
            with self.subTest(marker):
                s = self.with_after(self.FACTS_END, "\nan uncited paragraph line\n  %s b [F0001]\n" % marker)
                r = self.check(sheet=s)
                self.assertEqual(len(self.prose_fails(r)), 1, r.fails)
                self.assertIn("an uncited paragraph line", self.prose_fails(r)[0])

    def test_a_pipe_led_line_that_is_no_table_row_is_a_paragraph_line(self):   # R10.F3
        for line in ("| This is a claim without an id.", "| a | b", "|"):
            with self.subTest(line):
                s = self.with_after(self.FACTS_END, "\n%s\n" % line)
                self.assertEqual(len(self.prose_fails(self.check(sheet=s))), 1)

    def test_a_marker_alone_on_its_line_is_a_list_item(self):   # R11.F2
        s = self.with_after(self.FACTS_END, "\n  +\n    A separate claim\nunrelated paragraph [F0001]\n")
        self.assertTrue(self.check(sheet=s).fails)
        lines = cs.sheet_lines([(1, "  +"), (2, "    A separate claim")])
        self.assertEqual([(k, t) for _, k, t in lines], [("bullet", "- A separate claim")])   # R12.F4: one space, no normalisation

    def test_a_row_ending_in_an_escaped_pipe_is_not_a_table_row(self):   # R11.F3
        s = self.with_after(self.FACTS_END, "\n| first | an uncited claim \\|\n")
        self.assertEqual(len(self.prose_fails(self.check(sheet=s))), 1)

    def test_the_placeholder_after_other_content_of_its_section_fails(self):   # R10.F16
        s = self.with_after(self.FACTS_END, "\nNone recorded.\n")
        r = self.check(sheet=s)
        self.assertEqual(len(self.prose_fails(r)), 1, r.fails)
        self.assertIn("None recorded.", self.prose_fails(r)[0])


class WorldSetSummaryTests(Fixture):
    """The summary line counts sheets, not the aggregate report of the world files, and counts a world's OPEN contradictions once."""
    settings_data = dict(SETTINGS, world_files=[
        {"name": "world 1 town", "sections": ["Facts", "Festivals", "Items", "Connections", "Contradictions", "Provenance"],
         "topics": ["The town", "Places", "Customs", "Seasons"], "description": "World facts, part 1."},
        {"name": "world 2 empty", "sections": ["Facts"], "topics": [], "description": "World facts, part 2."}])

    EXTRACTION = WORLD_EXTRACTION.rstrip("\n").replace(
        "## Discrepancies\n\nNone recorded.",
        "## Discrepancies\n\n| Fact | Side A | Source A | Side B | Source B | Batch |\n|---|---|---|---|---|---|\n"
        "| Town size | 「big」 big | raw/alpha/log/4.txt | 「small」 small | raw/alpha/log/4.txt | sweep 005 |") + "\n"
    SHEET = WORLD_SHEET.replace(
        "## Contradictions\n\nNone recorded.",
        "## Contradictions\n\n| Fact | Side A | Source A | Side B | Source B | Settled reading | Reason | Ids |\n"
        "|---|---|---|---|---|---|---|---|\n"
        "| Town size | 「big」 big | raw/alpha/log/4.txt | 「small」 small | raw/alpha/log/4.txt | OPEN | Not settled. | D0001 |")

    def run_tool(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "--world-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.root))

    def test_two_world_files_with_one_open_contradiction_give_two_sheets_and_one_contradiction(self):
        self.assertIn("D0001", self.SHEET)
        self.put("reference/extraction/world.md", self.EXTRACTION)
        for name, text in cs.split_world(sized(self.SHEET), self.ctx.settings).items():
            self.put("reference/sheets/%s.md" % name, text)
        p = self.run_tool()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(lines[-1], "2 sheet(s) checked, 0 FAIL line(s), 1 open contradiction(s)", p.stdout)
        self.assertIn("accounting over 2 sheet(s)", p.stdout)

    def test_a_filtered_run_keeps_the_worlds_open_contradiction_in_the_summary(self):   # R10.F11
        self.put("reference/extraction/world.md", self.EXTRACTION)
        for name, text in cs.split_world(sized(self.SHEET), self.ctx.settings).items():
            self.put("reference/sheets/%s.md" % name, text)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "--world-root", str(self.root),
                            str(self.root / "reference" / "sheets" / "world 2 empty.md")],
                           capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.root))
        self.assertEqual(p.stdout.splitlines()[-1], "1 sheet(s) checked, 0 FAIL line(s), 1 open contradiction(s)", p.stdout)

    def test_the_aggregate_report_is_still_printed_with_its_own_line(self):
        self.put("reference/extraction/world.md", self.EXTRACTION)
        for name, text in cs.split_world(sized(self.SHEET), self.ctx.settings).items():
            self.put("reference/sheets/%s.md" % name, text)
        out = self.run_tool().stdout
        self.assertEqual(len([l for l in out.splitlines() if l.startswith(("OK ", "HOLD ", "FAIL ")) and ": " in l and " bytes" in l]), 3, out)


if __name__ == "__main__":
    unittest.main()
