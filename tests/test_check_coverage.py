"""Tests for check_coverage.py. Run: python tests/test_check_coverage.py

The checker reads a world (character notes with coverage ledgers, and the
reference sheet) and reports what a script can check. These tests build a
small passing world in a temporary directory, change one thing per test, and
assert on the checker's exit code and report lines.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'check_coverage.py')

NOTE = """---
type: character
title: {name}
tags: []
---

## Design Notes

### Coverage ledger

| Section | Entry | Claim | Source | Derived copies |
|---|---|---|---|---|
{ledger}

## Background

{background}

## Body

{preamble}

{body}

## Soul

{soul}

## Relationships

{relationships}

## Voice / Dialogue

{voice}

## Story Seeds

{seeds}
"""

ALICE_LEDGER = """| Background | 1 | claim | alice-source.md | |
| Body | preamble 1 | claim | alice-source.md#looks | appearance |
| Body | preamble 2 | claim | alice-source.md#looks | appearance |
| Body | 1 | claim | alice-source.md | |
| Soul | 1 | claim | alice-source.md | |
| Soul | 2 | claim | alice-source.md; bob-source.md | |
| Relationships | 1 | claim | bob-source.md | |
| Voice / Dialogue | 1 | claim | alice-source.md | |
| Story Seeds | 1 | claim | alice-source.md | |"""

BOB_LEDGER = """| Background | 1 | claim | bob-source.md | |
| Soul | 1 | claim | bob-source.md | |
| Relationships | 1 | claim | alice-source.md | |"""

OCC_HEAD = "| Occupation | Source | Ids |\n|---|---|---|"
CONN_HEAD = "| Kind | From | To | Fact | Source | Ids |\n|---|---|---|---|---|---|"
CONTRA_HEAD = ("| Fact | Side A | Source A | Side B | Source B | Settled reading "
               "| Reason | Ids |\n|---|---|---|---|---|---|---|---|")
ASSET_HEAD = "| Set | File | Hash | Ids |\n|---|---|---|---|"


def char_sheet(name, facts="", occupations="", connections="",
               contradictions="", assets="", aliases=None):
    front = f"type: reference\ntitle: {name}\ndescription: x\n"
    if aliases is not None:
        front += "aliases: [" + ", ".join(aliases) + "]\n"
    return (f"---\n{front}tags: []\n---\n\n## Profile\n\n- Name: {name}\n\n"
            f"## Facts\n\n{facts}\n\n"
            f"## Occupations\n\n{occupations}\n\n"
            f"## Connections\n\n{connections}\n\n"
            f"## Contradictions\n\n{contradictions}\n\n"
            f"## Asset inventory\n\n{assets}\n\n"
            "## Provenance\n\n- none\n")


ALICE_SHEET = char_sheet(
    'Alice', facts="- Alice keeps goats (source: alice-source.md)",
    occupations=OCC_HEAD + "\n| gardener | alice-source.md | 1 |"
                "\n| General Store | alice-source.md | 2 |",
    connections=CONN_HEAD + "\n| friend | Alice | Bob | Alice and Bob are "
                "friends | alice-source.md | 1 |",
    contradictions=CONTRA_HEAD + "\n| Alice's age | 20 | alice-source.md | 21 "
                   "| bob-source.md | 21 | newer file | 1 |")

BOB_SHEET = char_sheet(
    'Bob', facts="- Bob owns a dog called Rex (source: bob-source.md)",
    occupations=OCC_HEAD + "\n| smith | bob-source.md | 1 |",
    connections=CONN_HEAD + "\n| ownership | Bob | Rex | Bob owns Rex "
                "| bob-source.md | 1 |")

REX_SHEET = char_sheet(
    'Rex', facts="- Rex is a dog (source: bob-source.md)",
    occupations=OCC_HEAD,
    assets=ASSET_HEAD + "\n| spring | rex/spring/a.png | h1 | 1 |"
           "\n| spring | rex/spring/b.png | h2 | 1 |"
           "\n| winter | rex/winter/a.png | h3 | 1 |"
           "\n| winter | rex/winter/b.png | h4 | 1 |")

WORLD_SHEET = ("---\ntype: reference\ntitle: world 1\ndescription: x\n"
               "tags: []\n---\n\n## Facts\n\n- The town is small.\n")


def alice_note(ledger=ALICE_LEDGER, soul="- Soul one.\n- Soul two.",
               relationships="- **Bob:** She trusts him.",
               preamble="Red hair. Green eyes.",
               seeds="**Introduction**\n\nCondition: arrival. She waves."):
    return NOTE.format(
        name='Alice', ledger=ledger, background="- Fact one.",
        preamble=preamble, body="- Body one.", soul=soul,
        relationships=relationships, voice="- Snippet.", seeds=seeds)


def bob_note(ledger=BOB_LEDGER, relationships="- **Alice — Friend:** He waves."):
    return NOTE.format(
        name='Bob', ledger=ledger, background="- Fact.", preamble="",
        body="", soul="- Soul.", relationships=relationships,
        voice="", seeds="")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


class CheckerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.put('notes/Alice.md', alice_note())
        self.put('notes/Bob.md', bob_note())
        self.put('reference/sheets/1001 Alice.md', ALICE_SHEET)
        self.put('reference/sheets/1002 Bob.md', BOB_SHEET)
        self.put('reference/sheets/Rex.md', REX_SHEET)
        self.put('reference/sheets/world 1 town.md', WORLD_SHEET)
        self.put('reference/alice-source.md', 'alice\n')
        self.put('reference/bob-source.md', 'bob\n')

    def put(self, rel, text):
        write(os.path.join(self.root, *rel.split('/')), text)

    def world(self):
        return subprocess.run(
            [sys.executable, SCRIPT, 'world', '--world-root', self.root],
            capture_output=True, text=True)

    def export(self, characters):
        path = os.path.join(self.root, 'world.json')
        write(path, json.dumps({'characters': characters}))
        return subprocess.run(
            [sys.executable, SCRIPT, 'export', '--world-root', self.root,
             '--world-json', path],
            capture_output=True, text=True)

    def fails(self, result):
        return [l for l in result.stdout.splitlines() if l.startswith('FAIL')]


class WorldModeTests(CheckerCase):
    def test_a_complete_world_passes(self):
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.fails(result), [])

    def test_a_note_without_a_ledger_fails(self):
        self.put('notes/Alice.md', alice_note().replace(
            '### Coverage ledger', '### Something else'))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Alice' in l and 'ledger' in l
                            for l in self.fails(result)), result.stdout)
        self.assertFalse(any('Bob' in l for l in self.fails(result)))

    def test_an_entry_with_no_row_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 2 | claim | alice-source.md; bob-source.md | |\n', '')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Soul 2' in l for l in self.fails(result)),
                        result.stdout)

    def test_an_intimate_dynamics_entry_with_no_row_fails(self):
        text = alice_note() + "\n## Intimate Dynamics\n\n- Entry one.\n"
        self.put('notes/Alice.md', text)
        result = self.world()
        self.assertTrue(any('Intimate Dynamics 1' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_body_preamble_clause_with_no_row_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Body | preamble 2 | claim | alice-source.md#looks | appearance |\n',
            '')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertTrue(any('preamble 2' in l for l in self.fails(result)),
                        result.stdout)

    def test_a_story_seed_block_with_no_row_fails(self):
        seeds = ("**Introduction**\n\nCondition: arrival. She waves.\n\n"
                 "**The market**\n\nCondition: market day. She haggles.")
        self.put('notes/Alice.md', alice_note(seeds=seeds))
        result = self.world()
        self.assertTrue(any('Story Seeds 2' in l for l in self.fails(result)),
                        result.stdout)
        self.assertFalse(any('Story Seeds 1' in l for l in self.fails(result)))

    def test_several_rows_may_cover_one_entry(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md | |',
            '| Soul | 1.a | first claim | alice-source.md | |\n'
            '| Soul | 1.b | second claim | bob-source.md | |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_duplicate_claim_key_fails(self):
        ledger = ALICE_LEDGER + "\n| Soul | 1 | claim again | alice-source.md | |"
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertTrue(any('Soul 1' in l and 'twice' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_row_naming_an_entry_the_note_lacks_fails(self):
        ledger = ALICE_LEDGER + "\n| Soul | 3 | claim | alice-source.md | |"
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertTrue(any('Soul 3' in l and 'no such entry' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_row_whose_source_does_not_exist_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | missing.md |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertTrue(any('missing.md' in l for l in self.fails(result)),
                        result.stdout)

    def test_a_source_outside_reference_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | ../notes/Bob.md |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertTrue(any('Bob.md' in l and 'reference/' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_source_on_another_drive_is_reported_not_a_crash(self):
        drive = os.path.splitdrive(os.path.abspath(self.root))[0].upper()
        other = 'D:' if drive == 'C:' else 'C:'
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | ' + other + chr(92) + 'source.md |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertTrue(any('source.md' in l and 'reference/' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_unwritten_flagged_claim_is_listed_and_does_not_fail(self):
        ledger = ALICE_LEDGER + (
            "\n| Soul | unwritten | She fears water | flagged | |")
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        flagged = [l for l in result.stdout.splitlines()
                   if l.startswith('FLAGGED')]
        self.assertEqual(len(flagged), 1)
        self.assertIn('She fears water', flagged[0])

    def test_a_flagged_claim_that_is_written_into_the_card_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | flagged |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Soul 1' in l and 'flagged' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_contradiction_with_one_source_fails(self):
        self.put('reference/sheets/1001 Alice.md', ALICE_SHEET.replace(
            '| 21 | bob-source.md |', '| 21 |  |'))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Contradictions' in l and "Alice's age" in l
                            for l in self.fails(result)), result.stdout)

    def test_two_sets_with_identical_hashes_fail(self):
        self.put('reference/sheets/Rex.md', REX_SHEET.replace(
            '| winter | rex/winter/a.png | h3 | 1 |\n| winter | rex/winter/b.png | h4 | 1 |',
            '| winter | rex/winter/a.png | h1 | 1 |\n| winter | rex/winter/b.png | h2 | 1 |'))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Rex' in l and 'spring' in l and 'winter' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_one_sided_relationship_passes(self):
        self.put('notes/Bob.md', bob_note(
            ledger="| Background | 1 | claim | bob-source.md | |\n"
                   "| Soul | 1 | claim | bob-source.md | |",
            relationships=""))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.fails(result), [])

    def test_a_relationship_with_a_cast_member_who_has_no_note_is_not_pending(self):
        self.put('notes/Alice.md', alice_note(
            relationships="- **Bob:** She trusts him.\n- **Rex:** She pats him."
        ).replace('| Relationships | 1 | claim | bob-source.md | |',
                  '| Relationships | 1 | claim | bob-source.md | |\n'
                  '| Relationships | 2 | claim | bob-source.md | |'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([l for l in result.stdout.splitlines()
                          if l.startswith('PENDING')], [])

    def test_an_inferred_row_on_a_written_entry_is_a_written_claim(self):
        evidence = ('inferred: alice sheet Facts; anime ep 3 02:10 # scene; '
                    'manga ch 5 p 12')
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            f'| Soul | 1 | claim | {evidence} |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.fails(result), [])
        self.assertEqual([l for l in result.stdout.splitlines()
                          if l.startswith('FLAGGED')], [])

    def test_an_inferred_row_on_an_unwritten_entry_fails(self):
        ledger = ALICE_LEDGER + (
            "\n| Soul | unwritten | She fears water | inferred: a sheet fact "
            "| |")
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('unwritten' in l and 'must have Source flagged' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_inferred_cell_with_no_evidence_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | inferred:   |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Soul 1' in l and 'inferred' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_capitalised_inferred_cell_is_accepted(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | Inferred: Alice keeps goats (alice sheet Facts); anime ep 3 02:10 |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.fails(result), [])

    def test_an_invented_story_seed_row_is_a_written_claim(self):
        for cell in ('invented', 'Invented'):
            with self.subTest(cell=cell):
                ledger = ALICE_LEDGER.replace(
                    '| Story Seeds | 1 | claim | alice-source.md |',
                    f'| Story Seeds | 1 | claim | {cell} |')
                self.put('notes/Alice.md', alice_note(ledger=ledger))
                result = self.world()
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn('0 failure(s), 0 flagged, 0 pending',
                              result.stdout)

    def test_invented_outside_story_seeds_fails(self):
        ledger = ALICE_LEDGER.replace(
            '| Soul | 1 | claim | alice-source.md |',
            '| Soul | 1 | claim | invented |')
        self.put('notes/Alice.md', alice_note(ledger=ledger))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Soul 1' in l and 'only a Story Seeds row' in l
                            for l in self.fails(result)), result.stdout)

    def struck_seed_world(self, later_entry):
        """Three seeds with the second struck: its two rows are gone, and the
        third seed's row carries `later_entry`."""
        seeds = ("**Introduction**\n\nCondition: arrival. She waves.\n\n"
                 "**The well**\n\nCondition: drought. She draws water.")
        ledger = ALICE_LEDGER + (
            f"\n| Story Seeds | {later_entry} | claim | alice-source.md | |")
        self.put('notes/Alice.md', alice_note(ledger=ledger, seeds=seeds))
        return self.world()

    def test_a_struck_seed_with_its_rows_removed_and_renumbered_passes(self):
        result = self.struck_seed_world('2')
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_struck_seed_with_the_later_rows_not_renumbered_fails(self):
        result = self.struck_seed_world('3')
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Story Seeds 3' in l and 'no such entry' in l
                            for l in self.fails(result)), result.stdout)
        self.assertTrue(any('Story Seeds 2 has no ledger row' in l
                            for l in self.fails(result)), result.stdout)

    def three_seed_world(self, seeds, rows):
        """Alice's note with `seeds` and one ledger row per key in `rows`."""
        ledger = ALICE_LEDGER
        for key in rows:
            ledger += f"\n| Story Seeds | {key} | claim | alice-source.md | |"
        base = ALICE_LEDGER.count('| Story Seeds |')
        self.assertEqual(base, 1, 'the base ledger holds the first seed only')
        self.put('notes/Alice.md', alice_note(ledger=ledger, seeds=seeds))
        return self.world()

    def introduction_world(self, seeds, rows):
        """Alice's note with `seeds` and the Story Seeds ledger rows `rows`,
        each an (entry key, source) pair."""
        ledger = ALICE_LEDGER.replace(
            '| Story Seeds | 1 | claim | alice-source.md | |',
            '\n'.join(f'| Story Seeds | {key} | claim | {source} | |'
                      for key, source in rows))
        self.put('notes/Alice.md', alice_note(ledger=ledger, seeds=seeds))
        return self.world()

    def check_alice(self, *args):
        return subprocess.run(
            [sys.executable, '-X', 'utf8',
             os.path.join(ROOT, 'scripts', 'check_notes.py'),
             '--world-root', self.root, *args,
             os.path.join(self.root, 'notes', 'Alice.md')],
            capture_output=True, text=True, encoding='utf-8')

    INVENTED = ("**Introduction** *(invented)*\n\nCondition: arrival. She "
                "waves.")
    LATER = "**The well**\n\nCondition: drought. She draws water."
    INVENTED_ROWS = (('1.a', 'invented'), ('1.b', 'invented'),
                     ('2', 'alice-source.md'))

    def assert_passes(self, result):
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_struck_invented_introduction_that_is_replaced(self):
        before = self.introduction_world(
            f'{self.INVENTED}\n\n{self.LATER}', self.INVENTED_ROWS)
        self.assert_passes(before)
        self.assert_passes(self.check_alice())
        replaced = self.introduction_world(
            "**Introduction**\n\nCondition: the first morning. She calls her "
            f"price.\n\n{self.LATER}",
            (('1', 'alice-source.md'), ('2', 'alice-source.md')))
        self.assert_passes(replaced)
        self.assert_passes(self.check_alice())

    def test_a_struck_invented_introduction_under_the_waiver(self):
        rows = (('1', 'alice-source.md'),)
        self.assert_passes(self.introduction_world(self.LATER, rows))
        unwaived = self.check_alice()
        self.assertEqual(unwaived.returncode, 1, unwaived.stdout)
        self.assertIn('Story Seeds has no Introduction entry', unwaived.stdout)
        self.assert_passes(self.check_alice('--waive', 'introduction'))
        stale = self.introduction_world(self.LATER, self.INVENTED_ROWS)
        self.assertEqual(stale.returncode, 1, stale.stdout)

    def test_striking_a_seed_with_several_rows(self):
        first = "**Introduction**\n\nCondition: arrival. She waves."
        struck = "**The well**\n\nCondition: drought. She draws water."
        third = "**The fair**\n\nCondition: autumn. She sells cheese."
        before = self.three_seed_world(
            "\n\n".join((first, struck, third)), ('2.a', '2.b', '3'))
        self.assertEqual(before.returncode, 0, before.stdout)
        kept = "\n\n".join((first, third))
        renumbered = self.three_seed_world(kept, ('2',))
        self.assertEqual(renumbered.returncode, 0, renumbered.stdout)
        stale = self.three_seed_world(kept, ('3',))
        self.assertEqual(stale.returncode, 1)
        self.assertTrue(any('Story Seeds 2 has no ledger row' in line
                            for line in self.fails(stale)), stale.stdout)

    def test_a_clean_world_with_a_one_sided_relationship_has_a_zero_summary(self):
        self.put('notes/Bob.md', bob_note(
            ledger="| Background | 1 | claim | bob-source.md | |\n"
                   "| Soul | 1 | claim | bob-source.md | |",
            relationships=""))
        result = self.world()
        self.assertIn('0 failure(s), 0 flagged, 0 pending', result.stdout)


class ExportModeTests(CheckerCase):
    def setUp(self):
        super().setUp()
        self.put('notes/Rex.md', NOTE.format(
            name='Rex', ledger='', background='', preamble='', body='',
            soul='', relationships='', voice='', seeds=''))

    def good(self):
        return [
            {'name': 'Alice', 'role': 'Gardener and General Store clerk',
             'appearance': 'Red hair.  Green eyes.',
             'spriteSets': [{'name': 'default', 'description': 'Alice at rest'}]},
            {'name': 'Bob', 'role': 'Village smith', 'appearance': '',
             'spriteSets': []},
            {'name': 'Rex', 'role': 'A dog', 'appearance': '',
             'spriteSets': [{'name': 'default',
                             'description': "Bob's dog, sitting"}]},
        ]

    def test_a_faithful_export_passes(self):
        result = self.export(self.good())
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_role_missing_an_occupation_fails(self):
        chars = self.good()
        chars[0]['role'] = 'Gardener'
        result = self.export(chars)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('Alice' in l and 'General Store' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_occupation_inside_another_word_does_not_count(self):
        chars = self.good()
        chars[1]['role'] = 'A wordsmith'
        result = self.export(chars)
        self.assertTrue(any('Bob' in l and 'smith' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_set_description_naming_a_wrong_owner_fails(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = "Alice's dog, sitting"
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'Alice' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_owner_outside_the_cast_fails(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = "Owned by Holt, sitting"
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'Holt' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_owner_named_where_the_table_lists_none_fails(self):
        chars = self.good()
        chars[0]['spriteSets'][0]['description'] = 'Pet of Bob, at rest'
        result = self.export(chars)
        self.assertTrue(any('Alice' in l and 'Bob' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_card_with_no_sheet_subsection_is_reported(self):
        self.put('notes/Dave.md', alice_note().replace(
            'title: Alice', 'title: Dave'))
        chars = self.good() + [{'name': 'Dave', 'role': 'x',
                                'appearance': 'Red hair. Green eyes.'}]
        result = self.export(chars)
        self.assertTrue(any('Dave' in l and 'sheet' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_multi_word_owner_name_is_read_whole(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = (
            "Mary Jane Watson's dog, sitting")
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'Mary Jane Watson' in l
                            for l in self.fails(result)), result.stdout)

    def know_mary(self):
        self.put('reference/sheets/1002 Bob.md', BOB_SHEET.replace(
            '| ownership | Bob | Rex | Bob owns Rex | bob-source.md | 1 |',
            '| ownership | Bob | Rex | Bob owns Rex | bob-source.md | 1 |\n'
            '| friend | Mary | Bob | Mary knows Bob | bob-source.md | 2 |'))

    def test_owned_by_matches_a_known_name_in_any_case(self):
        self.know_mary()
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = 'owned by mary, sitting'
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'mary' in l
                            for l in self.fails(result)), result.stdout)

    def test_owned_by_nobody_is_not_an_owner(self):
        self.know_mary()
        for text in ('not owned by anyone, sitting', 'owned by no one',
                     'belongs to nobody', 'owned by a farmer'):
            chars = self.good()
            chars[2]['spriteSets'][0]['description'] = text
            result = self.export(chars)
            self.assertEqual(result.returncode, 0, text + result.stdout)

    def test_a_capital_letter_in_another_script_starts_a_name(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = "Élodie's goat, sitting"
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'lodie as owner' in l
                            for l in self.fails(result)), result.stdout)

    def test_both_a_wrong_appearance_and_a_missing_subsection_are_reported(self):
        self.put('notes/Dave.md', alice_note().replace(
            'title: Alice', 'title: Dave'))
        chars = self.good() + [{'name': 'Dave', 'role': 'x',
                                'appearance': 'Wrong.'}]
        result = self.export(chars)
        fails = self.fails(result)
        self.assertTrue(any('Dave' in l and 'appearance' in l
                            for l in fails), result.stdout)
        self.assertTrue(any('Dave' in l and 'sheet' in l
                            for l in fails), result.stdout)

    def test_a_farm_animal_word_counts_as_a_pet_word(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = "Holt's goat, sitting"
        result = self.export(chars)
        self.assertTrue(any('Rex' in l and 'Holt' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_appearance_that_differs_from_the_preamble_fails(self):
        chars = self.good()
        chars[0]['appearance'] = 'Brown hair. Green eyes.'
        result = self.export(chars)
        self.assertTrue(any('Alice' in l and 'appearance' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_empty_appearance_against_a_preamble_fails(self):
        chars = self.good()
        chars[0]['appearance'] = ''
        result = self.export(chars)
        self.assertTrue(any('Alice' in l and 'appearance' in l
                            for l in self.fails(result)), result.stdout)

    def test_an_exported_character_with_no_note_fails(self):
        chars = self.good() + [{'name': 'Zed', 'role': 'x'}]
        result = self.export(chars)
        self.assertTrue(any('Zed' in l and 'no character note' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_last_name_is_part_of_the_identity(self):
        self.put('notes/Carol Smith.md', alice_note().replace(
            'title: Alice', 'title: Carol Smith'))
        self.put('reference/sheets/1003 Carol Smith.md', char_sheet(
            'Carol Smith', occupations=OCC_HEAD + '\n| baker | alice-source.md | 1 |'))
        chars = self.good() + [{'name': 'Carol', 'lastName': 'Smith',
                                'role': 'Cook',
                                'appearance': 'Red hair. Green eyes.'}]
        result = self.export(chars)
        self.assertTrue(any('Carol Smith' in l and 'baker' in l
                            for l in self.fails(result)), result.stdout)


WORLD_TWO = ("---\ntype: reference\ntitle: world 2\ndescription: x\n"
             "tags: []\n---\n\n## Facts\n\n- A fact.\n\n"
             "## Connections\n\n" + CONN_HEAD +
             "\n| ownership | Mary | Rex | Mary owns Rex | bob-source.md | 1 |"
             "\n| friend | Nobody | Alice | Nobody likes Alice "
             "| alice-source.md | 2 |\n\n"
             "## Contradictions\n\n" + CONTRA_HEAD +
             "\n| Town size | big | alice-source.md | small |  | small "
             "| newer | 1 |\n")


class SheetFolderTests(CheckerCase):
    def test_a_missing_sheet_folder_gives_one_line_in_world_mode(self):
        shutil.rmtree(os.path.join(self.root, 'reference', 'sheets'))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        fails = self.fails(result)
        self.assertEqual(len(fails), 1, result.stdout)
        self.assertIn('reference/sheets/', fails[0])

    def test_a_missing_sheet_folder_gives_one_line_in_export_mode(self):
        shutil.rmtree(os.path.join(self.root, 'reference', 'sheets'))
        result = self.export([{'name': 'Alice', 'role': 'x'}])
        self.assertEqual(result.returncode, 1)
        fails = self.fails(result)
        self.assertEqual(len(fails), 1, result.stdout)
        self.assertIn('reference/sheets/', fails[0])

    def test_a_subfolder_and_a_stray_merged_sheet_change_nothing(self):
        self.put('reference/sheets/checks/9999 Zed.md', char_sheet(
            'Zed', contradictions=CONTRA_HEAD +
            "\n| Bad | a | s |  |  | a | r | 1 |"))
        self.put('reference/' + 'Reference ' + 'sheet.md',
                 '## Characters\n\n### Zed\n\n#### Occupations\n\n'
                 '| Occupation | Source |\n|---|---|\n| king | x |\n')
        self.put('notes/Alice.md', alice_note(
            relationships="- **Bob:** She trusts him.\n- **Zed:** Hm.")
            .replace('| Relationships | 1 | claim | bob-source.md | |',
                     '| Relationships | 1 | claim | bob-source.md | |\n'
                     '| Relationships | 2 | claim | bob-source.md | |'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn('Zed', result.stdout)

    def test_a_world_file_with_only_facts_and_empty_sections_read_fine(self):
        self.put('reference/sheets/1004 Dee.md',
                 '---\ntype: reference\n---\n\n## Facts\n\n- Dee exists.\n')
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_world_file_contradiction_with_one_source_fails_naming_it(self):
        self.put('reference/sheets/world 2 more.md', WORLD_TWO)
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('world 2 more.md' in l and 'Town size' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_contradiction_fail_names_the_character_sheet_file(self):
        self.put('reference/sheets/1001 Alice.md', ALICE_SHEET.replace(
            '| 21 | bob-source.md |', '| 21 |  |'))
        result = self.world()
        self.assertTrue(any('1001 Alice.md' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_world_file_adds_no_cast_member(self):
        self.put('reference/sheets/world 2 more.md',
                 WORLD_TWO.replace('| Town size | big | alice-source.md '
                                   '| small |  |', '| Town size | big | a '
                                   '| small | b |'))
        self.put('notes/Alice.md', alice_note(
            relationships="- **Bob:** She trusts him.\n- **Nobody:** Hm.")
            .replace('| Relationships | 1 | claim | bob-source.md | |',
                     '| Relationships | 1 | claim | bob-source.md | |\n'
                     '| Relationships | 2 | claim | bob-source.md | |'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([l for l in result.stdout.splitlines()
                          if l.startswith('PENDING')], [])

    def test_the_same_asset_sets_in_two_sheets_do_not_fail(self):
        self.put('reference/sheets/Fido.md', char_sheet(
            'Fido', assets=ASSET_HEAD + "\n| spring | f/a.png | h1 | 1 |"
                          "\n| spring | f/b.png | h2 | 1 |"))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_two_sheets_claiming_one_name_fail_naming_both_files(self):
        self.put('reference/sheets/2001 Alice.md', char_sheet('Alice'))
        result = self.world()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any('1001 Alice.md' in l and '2001 Alice.md' in l
                            for l in self.fails(result)), result.stdout)


class WorldFileNameTests(CheckerCase):
    """The sheet tool's default world sheet is `world.md`; the numbered files `world <n> <topic>.md` are the other form."""

    def test_both_forms_of_world_file_are_recognised_and_ordinary_names_are_not(self):
        sys.path.insert(0, os.path.join(ROOT, 'scripts'))
        try:
            import check_coverage
        finally:
            sys.path.pop(0)
        for name, expected in (('world.md', True), ('world 1 town.md', True), ('world 12 the long topic.md', True),
                               ('Alice.md', False), ('1001 Alice.md', False), ('worldly.md', False), ('world.md.bak', False),
                               ('world-notes.md', False)):
            with self.subTest(name):
                self.put('reference/sheets/' + name, WORLD_SHEET)
                sheet = check_coverage.SheetFile(os.path.join(self.root, 'reference', 'sheets', name))
                self.assertEqual(sheet.is_world, expected)
                self.assertEqual(sheet.name is None, expected)

    def test_a_folder_with_world_md_and_one_with_numbered_world_files_check_alike(self):
        self.put('reference/sheets/world 1 town.md', WORLD_TWO)
        numbered = self.world()
        os.remove(os.path.join(self.root, 'reference', 'sheets', 'world 1 town.md'))
        self.put('reference/sheets/world.md', WORLD_TWO)
        single = self.world()
        self.assertEqual(numbered.returncode, single.returncode)
        self.assertEqual([l.replace('world.md', 'WORLD') for l in single.stdout.splitlines()],
                         [l.replace('world 1 town.md', 'WORLD') for l in numbered.stdout.splitlines()])
        self.assertTrue(any('Town size' in l and 'world.md' in l for l in self.fails(single)), single.stdout)

    def test_world_md_adds_no_cast_member(self):
        self.put('reference/sheets/world.md', WORLD_TWO.replace(
            '| Town size | big | alice-source.md | small |  |', '| Town size | big | a | small | b |'))
        self.put('notes/Alice.md', alice_note(
            relationships="- **Bob:** She trusts him.\n- **Nobody:** Hm.")
            .replace('| Relationships | 1 | claim | bob-source.md | |',
                     '| Relationships | 1 | claim | bob-source.md | |\n'
                     '| Relationships | 2 | claim | bob-source.md | |'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([l for l in result.stdout.splitlines() if l.startswith('PENDING')], [])


class AliasTests(CheckerCase):
    def setUp(self):
        super().setUp()
        self.put('reference/sheets/1001 Alice.md',
                 ALICE_SHEET.replace('description: x\n',
                                     'description: x\naliases: [Allie, '
                                     'Alice Liddell]\n'))
        self.put('reference/sheets/1002 Bob.md',
                 BOB_SHEET.replace('description: x\n',
                                   'description: x\naliases: [Robert]\n'))

    def card_names(self, rel, bob=None):
        if bob is not None:
            self.put('notes/Bob.md', bob_note(relationships=bob))
        self.put('notes/Alice.md', alice_note(relationships=rel))

    def test_a_one_sided_relationship_under_an_alias_passes(self):
        self.card_names("- **ROBERT:** She trusts him.")
        self.put('notes/Bob.md', bob_note(
            ledger="| Background | 1 | claim | bob-source.md | |\n"
                   "| Soul | 1 | claim | bob-source.md | |",
            relationships=""))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.fails(result), [])
        self.assertEqual([l for l in result.stdout.splitlines()
                          if l.startswith('PENDING')], [])

    def test_a_mirror_written_under_an_alias_satisfies_the_check(self):
        self.card_names("- **Bob:** She trusts him.",
                        bob="- **allie — Friend:** He waves.")
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_relationship_under_an_alias_with_a_mirror_passes(self):
        self.card_names("- **Robert:** She trusts him.",
                        bob="- **Alice Liddell:** He waves.")
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_card_filed_under_an_alias_is_mirrored_by_canonical_names(self):
        os.remove(os.path.join(self.root, 'notes', 'Alice.md'))
        self.put('notes/Allie.md', alice_note().replace(
            'title: Alice', 'title: Allie'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual([l for l in result.stdout.splitlines()
                          if l.startswith('PENDING')], [])


class ExportIdentityTests(CheckerCase):
    good = ExportModeTests.good

    def setUp(self):
        super().setUp()
        self.put('notes/Rex.md', NOTE.format(
            name='Rex', ledger='', background='', preamble='', body='',
            soul='', relationships='', voice='', seeds=''))
        self.put('reference/sheets/1002 Bob.md',
                 BOB_SHEET.replace('description: x\n',
                                   'description: x\naliases: [Robert]\n'))

    def test_an_exported_alias_resolves_to_the_card_and_the_sheet(self):
        chars = self.good()
        chars[1]['name'] = 'robert'
        self.assertEqual(self.export(chars).returncode, 0)
        chars[1]['role'] = 'Village baker'
        result = self.export(chars)
        self.assertTrue(any('smith' in l for l in self.fails(result)),
                        result.stdout)

    def test_a_single_string_alias_resolves_in_export_mode(self):
        self.put('reference/sheets/1002 Bob.md',
                 BOB_SHEET.replace('description: x\n',
                                   'description: x\naliases: Robert\n'))
        chars = self.good()
        chars[1]['name'] = 'robert'
        self.assertEqual(self.export(chars).returncode, 0)
        chars[1]['role'] = 'Village baker'
        result = self.export(chars)
        self.assertTrue(any('smith' in l for l in self.fails(result)),
                        result.stdout)

    def test_a_sheet_name_loses_only_its_leading_number(self):
        self.put('reference/sheets/1076 Sakura Laurel.md',
                 char_sheet('Sakura Laurel'))
        self.put('notes/Sakura Laurel.md', alice_note().replace(
            'title: Alice', 'title: Sakura Laurel'))
        chars = self.good() + [{'name': 'Sakura Laurel', 'role': '',
                                'appearance': 'Red hair. Green eyes.'}]
        result = self.export(chars)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn('no character sheet', result.stdout)

    def test_an_owner_written_under_an_alias_passes(self):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = 'Pet of Robert, sitting'
        result = self.export(chars)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_an_ownership_row_in_a_world_file_counts_as_an_owner(self):
        self.put('reference/sheets/world 2 more.md', WORLD_TWO.replace(
            '| small |  |', '| small | b |'))
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = 'Pet of Mary, sitting'
        result = self.export(chars)
        self.assertEqual(result.returncode, 0, result.stdout)


LEDGER_TABLE = ('| Section | Entry | Claim | Source | Derived copies |\n'
                '|---|---|---|---|---|\n' + ALICE_LEDGER + '\n')


class RepeatedHeadingTests(CheckerCase):
    def assert_repeat(self, result, file, heading):
        self.assertEqual(result.returncode, 1, result.stdout)
        lines = self.fails(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn(file, lines[0])
        self.assertIn(heading, lines[0])

    def test_a_repeated_card_section_fails_and_the_ledger_is_not_checked(self):
        self.put('notes/Alice.md', alice_note() + '\n## Soul\n\n- Other.\n')
        result = self.world()
        self.assert_repeat(result, 'notes/Alice.md', '## Soul')
        self.assertIn('ledger', self.fails(result)[0])

    def test_a_repeated_design_notes_fails(self):
        self.put('notes/Alice.md', alice_note() + '\n## Design Notes\n\n'
                 '### Coverage ledger\n\n' + LEDGER_TABLE)
        self.assert_repeat(self.world(), 'notes/Alice.md', '## Design Notes')

    def test_a_repeated_coverage_ledger_fails(self):
        self.put('notes/Alice.md', alice_note().replace(
            '## Background',
            '### Coverage ledger\n\n' + LEDGER_TABLE + '\n## Background'))
        self.assert_repeat(self.world(), 'notes/Alice.md',
                           '### Coverage ledger')

    def test_a_repeated_table_section_of_a_sheet_fails(self):
        for title in ('Occupations', 'Connections', 'Contradictions',
                      'Asset inventory'):
            with self.subTest(title=title):
                self.put('reference/sheets/1001 Alice.md',
                         ALICE_SHEET + '\n## ' + title + '\n')
                self.assert_repeat(self.world(), '1001 Alice.md',
                                   '## ' + title)


class UnreadableFrontmatterTests(CheckerCase):
    BROKEN = {
        'invalid': ('---\ntype: [character\ntags: []\n---\n', 'not valid YAML'),
        'unclosed': ('---\ntype: character\ntags: []\n', 'never closed'),
        'list': ('---\n- character\n---\n', 'not a list of properties'),
        'longer run': ('---\ntype: character\n----\n', 'never closed'),
    }

    def broken_note(self, front, mark=''):
        text = alice_note()
        rest = text[text.index('## Design Notes'):]
        self.put('notes/Alice.md', mark + front + rest)

    def assert_unreadable(self, result, file, reason):
        self.assertEqual(result.returncode, 1, result.stdout)
        lines = self.fails(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn(file, lines[0])
        self.assertIn(reason, lines[0])

    def test_unreadable_frontmatter_of_a_note_fails(self):
        for mark in ('', '\ufeff'):
            for case, (front, reason) in self.BROKEN.items():
                with self.subTest(case=case, mark=bool(mark)):
                    self.broken_note(front, mark)
                    self.assert_unreadable(self.world(), 'notes/Alice.md',
                                           reason)

    def test_unreadable_frontmatter_fails_in_export_mode_too(self):
        self.broken_note(self.BROKEN['invalid'][0])
        result = self.export([{'name': 'Alice', 'role': 'x'}])
        self.assert_unreadable(result, 'notes/Alice.md', 'not valid YAML')

    def test_unreadable_frontmatter_of_a_sheet_fails(self):
        self.put('reference/sheets/Rex.md', REX_SHEET.replace(
            'type: reference', 'type: [reference'))
        self.assert_unreadable(self.world(), 'reference/sheets/Rex.md',
                               'not valid YAML')

    def test_a_note_with_a_byte_order_mark_is_checked(self):
        self.put('notes/Alice.md', '\ufeff' + alice_note(ledger=''))
        result = self.world()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertTrue(any('Alice: Soul 1 has no ledger row' in l
                            for l in self.fails(result)), result.stdout)

    def test_control_white_space_after_the_dashes_is_allowed(self):
        self.put('notes/Alice.md', alice_note().replace('---\n', '---  \n'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)


class FrontmatterShapeTests(CheckerCase):
    def note_with(self, front):
        self.put('notes/Alice.md', alice_note().replace(
            'type: character\ntitle: Alice\ntags: []', front))
        return self.world()

    def test_a_repeated_key_fails_and_is_named(self):
        for front, key in (('type: character\ntype: event', 'type'),
                           ('type: character\nextra:\n  - mood: a\n    mood: b', 'mood'),
                           ('base: &b {x: 1, x: 2}\n<<: *b\ntype: character', 'x')):
            with self.subTest(front=front):
                result = self.note_with(front)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertTrue(any('notes/Alice.md' in l and 'not valid YAML' in l
                                    and f'"{key}"' in l for l in self.fails(result)), result.stdout)

    def test_a_value_that_is_no_mapping_fails(self):
        for front in ('null', '~', '[a]', 'text'):
            with self.subTest(front=front):
                result = self.note_with(front)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertTrue(any('notes/Alice.md' in l and 'not a list of properties' in l
                                    for l in self.fails(result)), result.stdout)

    def test_control_an_empty_block_is_an_empty_mapping(self):
        for front in ('', '# only a comment'):
            with self.subTest(front=front):
                result = self.note_with(front)
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_control_merge_keys_keep_working(self):
        result = self.note_with('a: &a {type: event, k: 1}\nb: &b\n  <<: *a\n  k: 2\n<<: *b\ntype: character')
        self.assertEqual(result.returncode, 0, result.stdout)


class UnreadSheetTests(CheckerCase):
    """A sheet with unreadable frontmatter supplies no fact, and what cannot
    be settled without it is not reported."""

    ALICE = {'name': 'Alice', 'appearance': 'Red hair. Green eyes.', 'role': 'none of them'}

    def break_sheet(self, rel, text):
        self.put(rel, text.replace('type: reference', 'type: reference\nbad: [', 1))

    def only_the_sheet_fails(self, result, file):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(len(self.fails(result)), 1, result.stdout)
        self.assertIn(file, self.fails(result)[0])

    def test_its_occupations_are_not_used(self):
        self.break_sheet('reference/sheets/1001 Alice.md', ALICE_SHEET)
        self.only_the_sheet_fails(self.export([self.ALICE]), '1001 Alice.md')

    def test_a_name_it_may_hold_is_not_called_unknown(self):
        self.break_sheet('reference/sheets/1001 Alice.md', ALICE_SHEET)
        self.only_the_sheet_fails(self.export([{'name': 'Ally'}]), '1001 Alice.md')

    def test_an_owner_it_may_list_is_not_reported(self):
        self.break_sheet('reference/sheets/1002 Bob.md', BOB_SHEET)
        rex = {'name': 'Rex', 'spriteSets': [{'name': 's', 'description': 'A dog owned by Bob.'}]}
        self.put('notes/Rex.md', bob_note().replace('title: Bob', 'title: Rex'))
        self.only_the_sheet_fails(self.export([rex]), '1002 Bob.md')

    def test_its_name_claim_is_not_counted(self):
        self.break_sheet('reference/sheets/Rex.md',
                         char_sheet('Rex', aliases=['Bob']))
        result = self.world()
        self.only_the_sheet_fails(result, 'Rex.md')

    def test_control_readable_sheets_still_report_the_role(self):
        self.break_sheet('reference/sheets/Rex.md', REX_SHEET)
        result = self.export([self.ALICE])
        self.assertTrue(any('occupation "gardener"' in l for l in self.fails(result)), result.stdout)

    def test_control_an_unread_world_file_hides_no_unknown_name(self):
        self.break_sheet('reference/sheets/world 1 town.md', WORLD_SHEET)
        result = self.export([{'name': 'Nobody'}])
        self.assertTrue(any('Nobody' in l and 'no character note' in l
                            for l in self.fails(result)), result.stdout)


class MarkdownFormTests(CheckerCase):
    def test_a_repeated_merge_key_fails(self):
        self.put('notes/Alice.md', alice_note().replace(
            'type: character', '<<: {type: character}\n<<: {type: event}'))
        result = self.world()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('"<<" stands twice', self.fails(result)[0])

    def test_every_spelling_of_a_heading_is_the_same_heading(self):
        for again in ('## Soul ##', '##  Soul', '##\tSoul', '  ## Soul  ', 'Soul\n---'):
            with self.subTest(again=again):
                self.put('notes/Alice.md', alice_note() + f'\n{again}\n\n- Other.\n')
                result = self.world()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertTrue(any('"## Soul" stands twice' in l for l in self.fails(result)),
                                result.stdout)

    def test_control_a_heading_in_a_fenced_block_is_text(self):
        for block in ('```\n## Soul\n```', '~~~~md\n## Soul\n~~~~', '- ```\n  ## Soul\n  ```'):
            with self.subTest(block=block):
                self.put('notes/Alice.md', alice_note() + f'\n## Extra\n\n{block}\n')
                result = self.world()
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_two_notes_of_one_cast_member_fail_in_both_modes(self):
        self.put('reference/sheets/1001 Alice.md',
                 ALICE_SHEET.replace('title: Alice\n', 'title: Alice\naliases: [Al]\n'))
        self.put('notes/Al.md', alice_note(ledger=''))
        for result in (self.world(), self.export([])):
            lines = [l for l in self.fails(result) if 'notes/Al.md' in l and 'notes/Alice.md' in l]
            self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn('Al: Soul 1 has no ledger row', self.world().stdout)

    def test_a_value_that_cannot_be_constructed_fails(self):
        for value in ('!!bool xyz', '!!timestamp no', '!!int ""', '!!float ""', '!!int x'):
            with self.subTest(value=value):
                self.put('notes/Alice.md', alice_note().replace(
                    'type: character', f'type: character\nbad: {value}'))
                result = self.world()
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(len(self.fails(result)), 1, result.stdout)
                self.assertIn('not valid YAML', self.fails(result)[0])

    def test_an_unread_sheet_gives_one_line_and_no_owner_reading(self):
        self.put('reference/sheets/1002 Bob.md', BOB_SHEET.replace(
            'type: reference', 'type: reference\nbad: [', 1) + '\n## Connections\n')
        self.put('reference/sheets/Little.md', char_sheet('Little'))
        self.put('notes/Rex.md', bob_note().replace('title: Bob', 'title: Rex'))
        result = self.export([{'name': 'Rex', 'spriteSets': [
            {'name': 's', 'description': "Little Rose's dog."}]}])
        self.assertEqual(len(self.fails(result)), 1, result.stdout)
        self.assertNotIn('PENDING', result.stdout)


class SemicolonPreambleTests(CheckerCase):
    PREAMBLE = 'Red hair; long. Green eyes.'

    def test_a_semicolon_does_not_end_a_sentence(self):
        self.put('notes/Alice.md', alice_note(preamble=self.PREAMBLE))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_row_for_the_part_after_a_semicolon_has_no_entry(self):
        ledger = (ALICE_LEDGER
                  + '\n| Body | preamble 3 | claim | alice-source.md | |')
        self.put('notes/Alice.md',
                 alice_note(ledger=ledger, preamble=self.PREAMBLE))
        lines = self.fails(self.world())
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('preamble 3: no such entry', lines[0])

    def test_control_two_sentences_with_one_row_each_pass(self):
        self.put('notes/Alice.md',
                 alice_note(preamble='Red hair, long. Green eyes.'))
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)


class EmptyClaimTests(CheckerCase):
    def test_an_empty_claim_cell_fails_naming_the_row(self):
        self.put('notes/Alice.md', alice_note(ledger=ALICE_LEDGER.replace(
            '| Soul | 1 | claim |', '| Soul | 1 |  |')))
        result = self.world()
        self.assertEqual(result.returncode, 1, result.stdout)
        lines = self.fails(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn('Soul 1', lines[0])
        self.assertIn('empty Claim', lines[0])


class OwnerReadingTests(CheckerCase):
    good = ExportModeTests.good

    def setUp(self):
        super().setUp()
        self.put('notes/Rex.md', NOTE.format(
            name='Rex', ledger='', background='', preamble='', body='',
            soul='', relationships='', voice='', seeds=''))

    def owners(self, *names):
        """Make `names` the owners the Connections tables list for Rex."""
        rows = '\n'.join(f'| ownership | {n} | Rex | owns Rex | bob-source.md '
                         '| 1 |' for n in names)
        self.put('reference/sheets/1002 Bob.md', BOB_SHEET.replace(
            '| ownership | Bob | Rex | Bob owns Rex | bob-source.md | 1 |',
            rows))

    def cast(self, *names):
        for i, name in enumerate(names):
            self.put(f'reference/sheets/{2000 + i} {name}.md',
                     char_sheet(name))

    def run_owner(self, description):
        chars = self.good()
        chars[2]['spriteSets'][0]['description'] = description
        result = self.export(chars)
        pending = [l for l in result.stdout.splitlines()
                   if l.startswith('PENDING')]
        self.assertIn(f'{len(pending)} pending', result.stdout)
        return result, pending

    def left_out(self, owner, word):
        return (f'PENDING Rex: sprite set "default": owner read as {owner}; '
                f'the word "{word}" is left out as the first word of a '
                'sentence; confirm that it is not part of the name')

    def both(self, owner, other, word):
        return (f'PENDING Rex: sprite set "default": owner read as {owner}, '
                f'and {other} is a known name too; confirm that "{word}" is '
                'part of the name')

    def assert_pass(self, result):
        self.assertEqual(result.returncode, 0, result.stdout)

    def assert_owner_fail(self, result, owner):
        self.assertEqual(result.returncode, 1, result.stdout)
        lines = self.fails(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn(f'names {owner} as owner', lines[0])

    def test_first_word_left_out_when_only_the_rest_is_known(self):
        self.cast('Celine')
        for text in ("Meet Celine's dog", "Sits. Meet Celine's dog",
                     "Why? Meet Celine's dog", '"Meet Celine\'s dog'):
            with self.subTest(text=text):
                self.owners('Celine')
                result, pending = self.run_owner(text)
                self.assert_pass(result)
                self.assertEqual(pending, [self.left_out('Celine', 'Meet')])
                self.owners('Bob')
                result, pending = self.run_owner(text)
                self.assert_owner_fail(result, 'Celine')
                self.assertEqual(pending, [self.left_out('Celine', 'Meet')])

    def test_one_word_at_most_is_left_out_with_a_mark_in_front(self):
        self.cast('Watson')
        self.owners('Watson')
        for mark in ('"', '(', '*'):
            with self.subTest(mark=mark):
                result, pending = self.run_owner(
                    mark + "Mary Jane Watson's dog")
                self.assert_owner_fail(result, 'Mary Jane Watson')
                self.assertEqual(pending, [])

    def test_control_one_word_at_most_is_left_out_with_no_mark(self):
        self.cast('Watson')
        self.owners('Watson')
        result, pending = self.run_owner("Mary Jane Watson's dog")
        self.assert_owner_fail(result, 'Mary Jane Watson')
        self.assertEqual(pending, [])

    def test_shorter_reading_known_with_and_without_a_mark_in_front(self):
        self.cast('Jane Watson')
        self.owners('Jane Watson')
        for mark in ('', '"', '(', '*'):
            with self.subTest(mark=mark):
                result, pending = self.run_owner(
                    mark + "Mary Jane Watson's dog")
                self.assert_pass(result)
                self.assertEqual(pending,
                                 [self.left_out('Jane Watson', 'Mary')])

    def test_mark_in_front_of_the_possessive_word_keeps_the_whole_name(self):
        self.owners('Mary Jane')
        result, pending = self.run_owner('Mary "Jane\'s dog')
        self.assert_pass(result)
        self.assertEqual(pending, [])

    def test_mark_in_front_of_the_possessive_word_with_the_rest_known(self):
        self.cast('Jane')
        self.owners('Jane')
        result, pending = self.run_owner('Mary "Jane\'s dog')
        self.assert_pass(result)
        self.assertEqual(pending, [self.left_out('Jane', 'Mary')])

    def test_two_known_readings_keep_the_whole_name_and_say_so(self):
        self.cast('Little Rose', 'Rose')
        line = self.both('Little Rose', 'Rose', 'Little')
        self.owners('Little Rose')
        result, pending = self.run_owner("Little Rose's dog")
        self.assert_pass(result)
        self.assertEqual(pending, [line])
        self.owners('Rose')
        result, pending = self.run_owner("Little Rose's dog")
        self.assert_owner_fail(result, 'Little Rose')
        self.assertEqual(pending, [line])

    def test_control_one_known_whole_name_adds_no_line(self):
        self.cast('Little Rose')
        self.owners('Little Rose')
        result, pending = self.run_owner("Little Rose's dog")
        self.assert_pass(result)
        self.assertEqual(pending, [])

    def test_control_a_word_in_mid_sentence_is_never_left_out(self):
        self.cast('Celine')
        self.owners('Celine')
        result, pending = self.run_owner("Today, Old Celine's dog")
        self.assert_owner_fail(result, 'Old Celine')
        self.assertEqual(pending, [])


class MissingPyYAMLTests(unittest.TestCase):
    """A stand-in yaml module that fails to import is found before the real one."""

    def test_a_missing_pyyaml_is_one_error_line_and_exit_2(self):
        with tempfile.TemporaryDirectory() as stand_in:
            write(os.path.join(stand_in, 'yaml.py'),
                  "raise ImportError('stand-in: no yaml')\n")
            env = dict(os.environ, PYTHONPATH=stand_in,
                       PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run(
                [sys.executable, SCRIPT, 'world', '--world-root', stand_in],
                env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            'ERROR PyYAML is not installed; install it with: '
            'python -m pip install --user pyyaml'])


class HeadingRuleTests(CheckerCase):
    def assert_second_soul_fails(self, between):
        note = alice_note().replace(
            '## Design Notes', between + '\n\n- Uncovered.\n\n## Design Notes')
        self.put('notes/Alice.md', note)
        result = self.world()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertTrue(any('"## Soul" stands twice' in l
                            for l in self.fails(result)), result.stdout)

    def test_a_repeated_heading_with_a_comment_fails(self):
        self.assert_second_soul_fails('## Soul <!-- revision -->')

    def test_a_fence_under_a_list_item_hides_no_later_heading(self):
        self.assert_second_soul_fails('- item\n\n  ```\n  x\n    ```\n\n## Soul')


class TableThenRuleTests(CheckerCase):
    def test_control_a_rule_right_under_a_table_drops_no_row(self):
        self.put('notes/Alice.md', alice_note().rstrip('\n') + '\n---\n')
        result = self.world()
        self.assertEqual(result.returncode, 0, result.stdout)


class UndecodableFileTests(CheckerCase):
    def spoil(self, rel):
        with open(os.path.join(self.root, *rel.split('/')), 'wb') as f:
            f.write(b'---\ntype: character\ntitle: \xff\n---\n')

    def assert_one_line(self, result, rel, reason):
        self.assertNotIn('Traceback', result.stderr)
        lines = [l for l in self.fails(result) if rel in l]
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertIn(reason, lines[0])

    def test_a_note_or_sheet_that_is_not_utf8_is_one_line_in_both_modes(self):
        self.spoil('notes/Alice.md')
        self.spoil('reference/sheets/Rex.md')
        self.put('notes/Bob.md', bob_note(ledger=''))
        world = self.world()
        for result in (world, self.export([{'name': 'Alice', 'role': 'x'}])):
            self.assert_one_line(result, 'notes/Alice.md', 'not valid UTF-8')
            self.assert_one_line(result, 'reference/sheets/Rex.md', 'not valid UTF-8')
        self.assertIn('Bob:', world.stdout)  # the other files are still checked

    def test_a_note_that_cannot_be_read_is_one_line(self):
        os.makedirs(os.path.join(self.root, 'notes', 'Folder.md'))
        self.assert_one_line(self.world(), 'notes/Folder.md', 'cannot be read')


class ValueKeyTests(CheckerCase):
    def test_the_value_key_is_read_as_safe_load_reads_it(self):
        for front in ('type: character\n=: foo', 'type: character\nx:\n  =: foo'):
            with self.subTest(front=front):
                self.put('notes/Alice.md', alice_note().replace(
                    'type: character\ntitle: Alice\ntags: []', front))
                result = self.world()
                self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
