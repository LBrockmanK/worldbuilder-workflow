"""Tests for check_notes.py. Run: python -m pytest tests/test_check_notes.py -q

The script reads drafted world notes and fails those that lack what their
format documents require and a script can decide. Each test writes a small
world (notes/ and project/) into a temporary folder, runs the script in a
subprocess and asserts on the exit code and on the FAIL, WAIVED, SKIPPED and
NOTE lines. One note builder per type varies one thing per test.
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'check_notes.py')

CHAR = """---
type: character
title: {name}
description: "A short description."
---

## Design Notes

{design}

## Background

{background}

## Body

{body}

## Soul

{soul}

## Relationships

{relationships}

## Voice / Dialogue

{voice}

{seeds_section}"""

SEEDS = """## Story Seeds

{seeds}
"""


def character(name='Alice', design='Notes for the writer.',
              background='- She grew up here.', body='- Tall.',
              soul='- Kind.', relationships='- Friends with Bob.',
              voice='**Greeting** — "Hi {{user}}."',
              seeds='**Introduction** — The academy course before dawn.\n'
                    'The player sees her running.',
              front_type='type: character', seeds_section=None):
    text = CHAR.format(
        name=name, design=design, background=background, body=body,
        soul=soul, relationships=relationships, voice=voice,
        seeds_section=(SEEDS.format(seeds=seeds)
                       if seeds_section is None else seeds_section))
    if front_type != 'type: character':
        text = text.replace('type: character', front_type, 1)
    return text


def story(scope='arc', up='"[direction](../project/direction.md)"',
          extra='', design='Notes.', front_extra=''):
    return f"""---
type: story
scope: {scope}
up: {up}
{front_extra}---

## Design Notes

{design}

## Situation

Something happens.

## Story Possibilities

- It goes on.
{extra}"""


def event(sections='## What Happens\n\nIt happens.\n\n## Scene Effects\n\n- Mood.\n'):
    return f"""---
type: event
---

## Design Notes

Notes.

{sections}"""


def concept(layer='layer: surface', aliases='aliases: [Hello, Hi]',
            description='description: "A thing."'):
    front = '\n'.join(x for x in (layer, aliases, description) if x)
    return f"""---
type: concept
{front}
---

## Design Notes

Notes.

## Lore

Facts.
"""


def faction(extra=''):
    return f"""---
type: faction
---

## Design Notes

Notes.

## Collective Behavior

### Shared behavioral tendencies

> When a stranger asks, members answer because of pride.
{extra}"""


def location(sections='## Form & History\n\nOld.\n\n## Presence\n\nQuiet.\n'):
    return f"""---
type: location
---

## Design Notes

Notes.

{sections}"""


class CheckerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, 'notes'))
        os.makedirs(os.path.join(self.root, 'project'))
        self.write('project/direction.md',
                   '---\ntype: direction\n---\n\n# Direction\n')

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split('/'))
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        return path

    def note(self, name, text):
        return self.write(f'notes/{name}.md', text)

    def names(self, *names, header='## Forbidden player names'):
        body = '\n'.join(f'- {n}' for n in names)
        self.write('project/foundation.md',
                   f'---\ntype: foundation\n---\n\n# Foundation\n\n'
                   f'{header}\n\n{body}\n')

    def run_script(self, paths, *args, root=None):
        cmd = [sys.executable, SCRIPT, '--world-root', root or self.root,
               *args, *paths]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8')
        return r.returncode, r.stdout.splitlines()

    def check(self, name, text, *args):
        return self.run_script([self.note(name, text)], *args)

    @staticmethod
    def fails(lines):
        return [l for l in lines if l.startswith('FAIL ')]

    def assertFails(self, lines, *fragments):
        fails = self.fails(lines)
        self.assertTrue(any(all(f in l for f in fragments) for l in fails),
                        f'no FAIL line with {fragments}: {lines}')

    def assertClean(self, code, lines):
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.fails(lines), [])


class CharacterChecks(CheckerCase):
    def test_a_complete_character_passes(self):
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertIn('1 note(s) checked, 0 failure(s)', lines)

    def test_a_missing_section_fails_and_is_named(self):
        text = character().replace('## Soul\n\n- Kind.\n\n', '')
        code, lines = self.check('Alice', text)
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Soul is missing')

    def test_an_empty_body_section_fails(self):
        code, lines = self.check('Alice', character(body=''))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Body has no entry')

    def test_a_template_placeholder_is_no_entry(self):
        code, lines = self.check('Alice', character(background='-'))
        self.assertFails(lines, 'section Background has no entry')

    def test_every_empty_section_is_named(self):
        code, lines = self.check('Alice', character(background='', soul=''))
        self.assertFails(lines, 'Background')
        self.assertFails(lines, 'Soul')

    def test_a_second_body_section_does_not_hide_an_entry(self):
        text = character() + '\n## Body\n\n'
        code, lines = self.check('Alice', text)
        self.assertClean(code, lines)

    def test_a_missing_story_seeds_section_fails(self):
        code, lines = self.check('Alice', character(seeds_section=''))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'Story Seeds is missing', 'Introduction')

    def test_story_seeds_without_an_introduction_fails(self):
        code, lines = self.check(
            'Alice', character(seeds='**Rainy day** — She waits.'))
        self.assertFails(lines, 'no Introduction entry')

    def test_an_introduction_title_with_no_text_is_no_entry(self):
        code, lines = self.check('Alice', character(seeds='**Introduction**'))
        self.assertFails(lines, 'no Introduction entry')

    def test_an_introduction_with_a_lone_marker_and_another_entry_fails(self):
        seeds = '#### Introduction\n\n-\n\n#### Other\n\nText here.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    def test_a_heading_form_introduction_passes(self):
        seeds = '#### Introduction\n\nThe player arrives.'
        self.assertClean(*self.check('Alice', character(seeds=seeds)))

    def test_a_bullet_introduction_passes(self):
        seeds = '- Introduction — The player arrives.'
        self.assertClean(*self.check('Alice', character(seeds=seeds)))

    def test_a_bullet_introduction_with_text_below_passes(self):
        seeds = '- Introduction\n  The player arrives.'
        self.assertClean(*self.check('Alice', character(seeds=seeds)))

    def test_an_introduction_title_with_more_words_passes(self):
        seeds = '**Introduction, a nap in the sun** — She sleeps.'
        self.assertClean(*self.check('Alice', character(seeds=seeds)))

    def test_a_longer_word_is_not_an_introduction(self):
        seeds = '**Introductions** — She greets everyone.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    def test_an_introduction_in_the_first_of_two_seed_sections_passes(self):
        text = character() + '\n## Story Seeds\n\n**Other** — Text.\n'
        self.assertClean(*self.check('Alice', text))

    def test_user_in_voice_dialogue_passes(self):
        self.assertClean(*self.check(
            'Alice', character(voice='**Hello** — "Hi {{user}}."')))

    def test_user_in_relationships_fails(self):
        code, lines = self.check(
            'Alice', character(relationships='- Loves {{user}}.'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Relationships', '{{user}}')

    def test_user_in_background_body_and_soul_fails(self):
        for section in ('background', 'body', 'soul'):
            code, lines = self.check(
                'Alice', character(**{section: '- Waits for {{user}}.'}))
            self.assertFails(lines, f'section {section.capitalize()}',
                             '{{user}}')

    def test_a_second_body_section_cannot_hide_user_in_the_first(self):
        text = character(body='- Likes {{user}}.') + '\n## Body\n\n- Fine.\n'
        code, lines = self.check('Alice', text)
        self.assertFails(lines, 'section Body', '{{user}}')

    def test_user_in_design_notes_passes(self):
        self.assertClean(*self.check(
            'Alice', character(design='Use {{user}} in dialogue.')))


class StoryChecks(CheckerCase):
    def test_a_complete_arc_passes(self):
        self.assertClean(*self.check('Arc - A', story()))

    def test_a_bad_scope_fails(self):
        code, lines = self.check('Arc - A', story(scope='chapter'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'scope', 'chapter')

    def test_a_missing_scope_fails(self):
        text = story().replace('scope: arc\n', '')
        code, lines = self.check('Arc - A', text)
        self.assertFails(lines, 'scope', 'missing')

    def test_up_that_is_not_a_link_fails(self):
        code, lines = self.check('Arc - A', story(up='"[[direction]]"'))
        self.assertFails(lines, 'up', 'not a link')

    def test_a_missing_up_fails(self):
        text = story().replace('up: "[direction](../project/direction.md)"\n',
                               '')
        code, lines = self.check('Arc - A', text)
        self.assertFails(lines, 'up', 'not a link')

    def test_an_arc_pointing_at_a_character_note_fails(self):
        self.note('Alice', character())
        code, lines = self.check('Arc - A', story(up='"[Alice](Alice.md)"'))
        self.assertFails(lines, 'up', 'direction document')

    def test_an_arc_with_an_encoded_direction_link_and_fragment_passes(self):
        self.assertClean(*self.check(
            'Arc - A', story(up='"[d](../project/direction.md#top)"')))

    def test_an_intention_pointing_at_an_arc_passes(self):
        self.note('Arc - A', story())
        self.assertClean(*self.check(
            'Int B', story(scope='intention',
                           up='"[Arc - A](Arc%20-%20A.md)"')))

    def test_an_intention_pointing_at_a_missing_file_fails(self):
        code, lines = self.check(
            'Int B', story(scope='intention', up='"[x](Nowhere.md)"'))
        self.assertFails(lines, 'up', 'cannot be found')

    def test_an_intention_pointing_at_another_intention_fails(self):
        self.note('Arc - A', story())
        self.note('Int C', story(scope='intention',
                                 up='"[Arc - A](Arc%20-%20A.md)"'))
        code, lines = self.check(
            'Int B', story(scope='intention', up='"[c](Int%20C.md)"'))
        self.assertFails(lines, 'up', 'does not point to an arc')

    def test_an_introduction_checks_only_that_up_is_a_link(self):
        self.assertClean(*self.check(
            'Intro', story(scope='introduction', up='"[x](Anything.md)"')))

    def test_an_introduction_with_a_text_up_fails(self):
        code, lines = self.check(
            'Intro', story(scope='introduction', up='plain'))
        self.assertFails(lines, 'up', 'not a link')

    def test_an_extra_second_level_heading_fails_and_is_named(self):
        code, lines = self.check('Arc - A', story(extra='\n## Arc\n\nText.\n'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'heading "Arc"')

    def test_a_fenced_heading_is_no_heading(self):
        self.assertClean(*self.check(
            'Arc - A', story(extra='\n```\n## Arc\n```\n')))

    def test_an_indented_heading_counts(self):
        code, lines = self.check('Arc - A', story(extra='\n  ## Extra\n'))
        self.assertFails(lines, 'heading "Extra"')

    def test_a_heading_with_closing_hashes_is_read(self):
        text = story().replace('## Story Possibilities',
                               '## Story Possibilities ##')
        self.assertClean(*self.check('Arc - A', text))

    def test_third_level_headings_are_not_checked(self):
        self.assertClean(*self.check(
            'Arc - A', story(extra='\n### Detail\n\nMore.\n')))

    def test_an_unquoted_up_link_fails_as_frontmatter_and_other_checks_run(self):
        text = story(up='[direction](../project/direction.md)',
                     extra='\n## Extra\n')
        code, lines = self.check('Arc - A', text)
        self.assertEqual(code, 1)
        self.assertFails(lines, 'frontmatter does not parse as YAML')
        self.assertFails(lines, 'heading "Extra"')
        self.assertEqual(
            [l for l in self.fails(lines) if 'up' in l and 'link' in l], [])


class EventChecks(CheckerCase):
    def test_a_complete_event_passes(self):
        self.assertClean(*self.check('Fest', event()))

    def test_a_missing_scene_effects_section_fails(self):
        code, lines = self.check(
            'Fest', event(sections='## What Happens\n\nIt happens.\n'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Scene Effects is missing')

    def test_scene_effects_only_inside_a_fence_fails(self):
        text = event(sections='## What Happens\n\nX.\n').replace(
            'Notes.', 'Notes.\n\n```\n## Scene Effects\n```')
        code, lines = self.check('Fest', text)
        self.assertFails(lines, 'Scene Effects')


class ConceptChecks(CheckerCase):
    def test_a_complete_concept_passes(self):
        self.assertClean(*self.check('Idea', concept()))

    def test_a_missing_layer_fails(self):
        code, lines = self.check('Idea', concept(layer=''))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'property layer is empty')

    def test_an_empty_layer_fails(self):
        code, lines = self.check('Idea', concept(layer='layer: ""'))
        self.assertFails(lines, 'property layer is empty')

    def test_a_layer_with_another_value_fails(self):
        code, lines = self.check('Idea', concept(layer='layer: shallow'))
        self.assertFails(lines, 'property layer', 'shallow')

    def test_a_missing_aliases_key_fails(self):
        code, lines = self.check('Idea', concept(aliases=''))
        self.assertFails(lines, 'property aliases is empty')

    def test_an_aliases_list_of_blank_entries_fails(self):
        code, lines = self.check('Idea', concept(aliases='aliases: [""]'))
        self.assertFails(lines, 'property aliases is empty')
        code, lines = self.check('Idea', concept(aliases='aliases: ["  "]'))
        self.assertFails(lines, 'property aliases is empty')

    def test_an_empty_aliases_list_fails(self):
        code, lines = self.check('Idea', concept(aliases='aliases: []'))
        self.assertFails(lines, 'property aliases is empty')

    def test_a_text_aliases_value_counts_as_one_alias(self):
        self.assertClean(*self.check('Idea', concept(aliases='aliases: Hi')))

    def test_a_missing_description_fails(self):
        code, lines = self.check('Idea', concept(description=''))
        self.assertFails(lines, 'property description is empty')

    def test_every_layer_value_passes(self):
        for value in ('surface', 'mid', 'deep'):
            self.assertClean(*self.check('Idea',
                                         concept(layer=f'layer: {value}')))


class FactionChecks(CheckerCase):
    def test_a_faction_without_storylines_passes(self):
        self.assertClean(*self.check('House', faction()))

    def test_a_storylines_section_fails_and_is_named(self):
        code, lines = self.check('House',
                                 faction(extra='\n## Storylines\n\n- X.\n'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'heading "Storylines"')

    def test_a_storylines_heading_under_design_notes_fails(self):
        text = faction().replace('Notes.', 'Notes.\n\n### Storylines\n\nX.')
        code, lines = self.check('House', text)
        self.assertFails(lines, 'heading "Storylines"')

    def test_the_tendency_count_is_not_checked(self):
        text = faction().replace('> When a stranger asks, members answer '
                                 'because of pride.', '')
        self.assertClean(*self.check('House', text))


class LocationChecks(CheckerCase):
    def test_a_complete_location_passes(self):
        self.assertClean(*self.check('Hill', location()))

    def test_a_missing_form_and_history_fails(self):
        code, lines = self.check(
            'Hill', location(sections='## Presence\n\nQuiet.\n'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Form & History is missing')

    def test_a_missing_presence_fails(self):
        code, lines = self.check(
            'Hill', location(sections='## Form & History\n\nOld.\n'))
        self.assertFails(lines, 'section Presence is missing')


class PlayerNameChecks(CheckerCase):
    def test_a_listed_name_fails_with_name_and_place(self):
        self.names('Ann')
        code, lines = self.check(
            'Alice', character(body='- Friends with Ann.'))
        self.assertEqual(code, 1)
        self.assertFails(lines, '"Ann"', 'Body', 'line')

    def test_a_longer_word_passes(self):
        self.names('Ann')
        self.assertClean(*self.check(
            'Alice', character(body='- Friends with Anna.')))

    def test_a_name_matches_in_any_letter_case(self):
        self.names('Alex')
        code, lines = self.check('Alice', character(body='- ALEX is here.'))
        self.assertFails(lines, '"Alex"')

    def test_a_name_in_design_notes_passes(self):
        self.names('Ann')
        self.assertClean(*self.check(
            'Alice', character(design='Ann is the source name.')))

    def test_a_name_in_a_deeper_design_notes_heading_passes(self):
        self.names('Ann')
        text = character(design='### Source\n\nAnn here.')
        self.assertClean(*self.check('Alice', text))

    def test_a_name_in_frontmatter_fails(self):
        self.names('Ann')
        text = character().replace('A short description.', 'About Ann.')
        code, lines = self.check('Alice', text)
        self.assertFails(lines, '"Ann"', 'frontmatter')

    def test_a_name_with_a_hyphen_matches(self):
        self.names('Trainer-san')
        code, lines = self.check(
            'Alice', character(voice='**Hi** — "Hello, Trainer-san."'))
        self.assertFails(lines, '"Trainer-san"', 'Voice / Dialogue')

    def test_the_check_applies_to_every_type(self):
        self.names('Ann')
        code, lines = self.check(
            'Hill', location().replace('Quiet.', 'Ann likes it.'))
        self.assertFails(lines, '"Ann"', 'Presence')
        code, lines = self.check('Idea', concept().replace('Facts.', 'Ann.'))
        self.assertFails(lines, '"Ann"')
        code, lines = self.check('Fest', event().replace('- Mood.', '- Ann.'))
        self.assertFails(lines, '"Ann"')
        code, lines = self.check('House', faction(extra='\nAnn.\n'))
        self.assertFails(lines, '"Ann"')
        code, lines = self.check('Arc - A', story(extra='\nAnn.\n'))
        self.assertFails(lines, '"Ann"')

    def test_a_world_without_a_foundation_file_makes_the_other_checks(self):
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertTrue(any(l.startswith(
            'NOTE player-name check not made:') for l in lines), lines)
        self.assertEqual(sum(l.startswith('NOTE ') for l in lines), 1)

    def test_a_missing_list_still_lets_other_faults_fail(self):
        code, lines = self.check('Alice', character(body=''))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Body')
        self.assertTrue(any(l.startswith('NOTE ') for l in lines))

    def test_a_foundation_without_the_section_gives_the_note_line(self):
        self.write('project/foundation.md', '# Foundation\n\n## Setting\n')
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertTrue(any('player-name check not made' in l
                            for l in lines))

    def test_an_empty_list_gives_the_note_line(self):
        self.names(header='## Forbidden player names')
        self.write('project/foundation.md',
                   '# F\n\n## Forbidden player names\n\nNone yet.\n')
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertTrue(any('player-name check not made' in l
                            for l in lines))

    def test_a_world_with_a_list_prints_no_note_line(self):
        self.names('Ann')
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertFalse(any(l.startswith('NOTE ') for l in lines))


class WaiverChecks(CheckerCase):
    def test_the_introduction_waiver_skips_and_prints(self):
        text = character(seeds='**Rainy day** — She waits.')
        code, lines = self.check('Alice', text, '--waive', 'introduction')
        self.assertClean(code, lines)
        self.assertIn('WAIVED Alice: introduction', lines)

    def test_the_introduction_waiver_covers_a_missing_section(self):
        code, lines = self.check('Alice', character(seeds_section=''),
                                 '--waive', 'introduction')
        self.assertClean(code, lines)

    def test_the_scene_effects_waiver(self):
        text = event(sections='## What Happens\n\nX.\n')
        code, lines = self.check('Fest', text, '--waive', 'scene-effects')
        self.assertClean(code, lines)
        self.assertIn('WAIVED Fest: scene-effects', lines)

    def test_each_concept_waiver_stands_alone(self):
        for prop, key in (('layer', 'concept-layer'),
                          ('aliases', 'concept-aliases'),
                          ('description', 'concept-description')):
            text = concept(**{prop: ''})
            code, lines = self.check('Idea', text, '--waive', key)
            self.assertClean(code, lines)
            self.assertIn(f'WAIVED Idea: {key}', lines)
            other = 'concept-aliases' if prop == 'layer' else 'concept-layer'
            code, lines = self.check('Idea', text, '--waive', other)
            self.assertEqual(code, 1)

    def test_a_bad_layer_value_fails_whatever_is_waived(self):
        code, lines = self.check('Idea', concept(layer='layer: shallow'),
                                 '--waive', 'concept-layer')
        self.assertEqual(code, 1)
        self.assertFails(lines, 'property layer', 'shallow')
        self.assertIn('WAIVED Idea: concept-layer', lines)

    def test_a_waiver_for_another_type_prints_nothing(self):
        code, lines = self.check('Alice', character(), '--waive',
                                 'scene-effects')
        self.assertClean(code, lines)
        self.assertFalse(any(l.startswith('WAIVED') for l in lines))

    def test_an_unknown_waiver_is_refused_with_exit_two(self):
        code, lines = self.check('Alice', character(), '--waive', 'soul')
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith('ERROR '), lines)
        self.assertEqual(len(lines), 1)


class UsageChecks(CheckerCase):
    def test_an_untyped_note_without_type_is_a_usage_error(self):
        text = character(front_type='sex: female')
        code, lines = self.check('Alice', text)
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith('ERROR '), lines)

    def test_an_untyped_note_with_type_is_checked(self):
        text = character(front_type='sex: female', body='')
        code, lines = self.check('Alice', text, '--type', 'character')
        self.assertEqual(code, 1)
        self.assertFails(lines, 'section Body')

    def test_a_notes_own_type_beats_the_type_argument(self):
        code, lines = self.check('Hill', location(), '--type', 'character')
        self.assertClean(code, lines)

    def test_the_link_form_of_type_is_read(self):
        text = character(front_type='type: "[[character]]"', body='')
        code, lines = self.check('Alice', text)
        self.assertFails(lines, 'section Body')

    def test_a_note_of_another_type_is_skipped(self):
        text = '---\ntype: reference\n---\n\n# X\n'
        code, lines = self.check('Ref', text)
        self.assertClean(code, lines)
        self.assertTrue(any(l.startswith('SKIPPED Ref') for l in lines))

    def test_a_missing_note_file_is_a_usage_error(self):
        code, lines = self.run_script([os.path.join(self.root, 'nope.md')])
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith('ERROR '))

    def test_a_missing_world_root_is_a_usage_error(self):
        path = self.note('Alice', character())
        code, lines = self.run_script([path],
                                      root=os.path.join(self.root, 'zz'))
        self.assertEqual(code, 2)

    def test_several_notes_report_each_failure_and_a_summary(self):
        a = self.note('Alice', character())
        b = self.note('Bob', character(name='Bob', body=''))
        code, lines = self.run_script([a, b])
        self.assertEqual(code, 1)
        self.assertEqual(len(self.fails(lines)), 1)
        self.assertIn('2 note(s) checked, 1 failure(s)', lines)

    def test_crlf_notes_are_read(self):
        text = character().replace('\n', '\r\n')
        self.assertClean(*self.check('Alice', text))

    def test_a_note_with_no_frontmatter_needs_type(self):
        code, lines = self.check('Plain', '# Just text\n', '--type',
                                 'location')
        self.assertEqual(code, 1)
        self.assertFails(lines, 'Form & History')


if __name__ == '__main__':
    unittest.main()
