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
                           encoding='utf-8', timeout=60)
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


class NoRuleControls(CheckerCase):
    """Guards: things the script never checked and must not start to fail."""

    def test_a_character_with_no_family_entry_passes(self):
        code, lines = self.check('Alice', character(
            relationships='- **Bob:** Argues with him about money.'))
        self.assertClean(code, lines)
        self.assertTrue(any('1 note(s) checked, 0 failure(s)' in l
                            for l in lines), lines)

    def test_a_note_that_still_carries_trigger_context_passes(self):
        code, lines = self.check('Mill', concept(
            description='description: "A mill."\ntrigger-context: "Harvest."'))
        self.assertClean(code, lines)
        self.assertTrue(any('1 note(s) checked, 0 failure(s)' in l
                            for l in lines), lines)


class CharacterChecks(CheckerCase):
    def test_a_complete_character_passes(self):
        code, lines = self.check('Alice', character())
        self.assertClean(code, lines)
        self.assertIn('1 note(s) checked, 0 failure(s), 0 skipped', lines)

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

    def test_an_introduction_pointing_at_a_character_note_passes(self):
        self.note('Alice', character())
        self.assertClean(*self.check(
            'Intro', story(scope='introduction', up='"[Alice](Alice.md)"')))

    def test_an_introduction_pointing_at_another_type_of_file_fails(self):
        self.note('Arc - A', story())
        self.note('Lore', concept())
        self.note('Bare', 'No frontmatter.\n')
        self.note('Untyped', front_note('title: x'))
        for link, name in (('../project/direction.md', 'direction.md'),
                           ('Arc%20-%20A.md', 'Arc - A.md'),
                           ('Lore.md', 'Lore.md'), ('Bare.md', 'Bare.md'),
                           ('Untyped.md', 'Untyped.md')):
            with self.subTest(link=link):
                code, lines = self.check(
                    'Intro', story(scope='introduction', up=f'"[x]({link})"'))
                self.assertEqual(code, 1, lines)
                self.assertFails(lines, 'up', name,
                                 "parent of an introduction is the "
                                 "character's note")

    def test_an_introduction_pointing_at_a_missing_file_fails(self):
        code, lines = self.check(
            'Intro', story(scope='introduction', up='"[x](Nowhere.md)"'))
        self.assertEqual(code, 1)
        self.assertFails(lines, 'up', 'cannot be found', 'Nowhere.md')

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

    def test_an_unquoted_up_link_is_read_by_the_fallback(self):
        text = story(up='[direction](../project/direction.md)',
                     extra='\n## Extra\n')
        code, lines = self.check('Arc - A', text)
        self.assertEqual(code, 1)
        self.assertFails(lines, 'heading "Extra"')
        self.assertEqual(len(self.fails(lines)), 1, lines)
        self.assertFalse(any('YAML' in l for l in lines))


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

    def test_a_missing_layer_passes(self):
        self.assertClean(*self.check('Idea', concept(layer='')))

    def test_an_empty_layer_passes(self):
        self.assertClean(*self.check('Idea', concept(layer='layer: ""')))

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
        for prop, key, other in (
                ('aliases', 'concept-aliases', 'concept-description'),
                ('description', 'concept-description', 'concept-aliases')):
            text = concept(**{prop: ''})
            code, lines = self.check('Idea', text, '--waive', key)
            self.assertClean(code, lines)
            self.assertIn(f'WAIVED Idea: {key}', lines)
            code, lines = self.check('Idea', text, '--waive', other)
            self.assertEqual(code, 1)

    def test_a_bad_layer_value_fails_whatever_is_waived(self):
        code, lines = self.check('Idea', concept(layer='layer: shallow'),
                                 '--waive', 'concept-aliases')
        self.assertEqual(code, 1)
        self.assertFails(lines, 'property layer', 'shallow')

    def test_the_retired_layer_waiver_is_refused(self):
        code, lines = self.check('Idea', concept(), '--waive', 'concept-layer')
        self.assertEqual(code, 2, lines)
        self.assertTrue(lines[0].startswith('ERROR '), lines)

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
        self.assertIn('0 note(s) checked, 0 failure(s), 1 skipped', lines)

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
        self.assertIn('2 note(s) checked, 1 failure(s), 0 skipped', lines)

    def test_crlf_notes_are_read(self):
        text = character().replace('\n', '\r\n')
        self.assertClean(*self.check('Alice', text))

    def test_a_note_with_no_frontmatter_needs_type(self):
        code, lines = self.check('Plain', '# Just text\n', '--type',
                                 'location')
        self.assertEqual(code, 1)
        self.assertFails(lines, 'Form & History')


def front_note(front, body='## Scene Effects\n\n- Mood.\n'):
    return f'---\n{front}\n---\n\n{body}'


class FixWaveOne(CheckerCase):
    # finding 1: a self-referencing YAML alias must not hang the run
    def test_a_recursive_type_alias_does_not_hang(self):
        text = front_note('type: &t [*t]')
        code, lines = self.check('Fest', text, '--type', 'event')
        self.assertClean(code, lines)

    def test_a_recursive_alias_in_a_parent_note_does_not_hang(self):
        self.note('Arc - A', front_note('type: &t [*t]\nscope: arc',
                                        '## Situation\n\nX.\n'))
        code, lines = self.check(
            'Int B', story(scope='intention', up='"[a](Arc%20-%20A.md)"'))
        self.assertFails(lines, 'does not point to an arc')

    # findings 2 and 3: name boundaries and case folding
    def test_markdown_emphasis_does_not_hide_a_name(self):
        self.names('Alex')
        for form in ('_Alex_', '*Alex*', '__Alex__', '**Alex**'):
            code, lines = self.check(
                'Fest', event().replace('- Mood.', f'- {form} came.'))
            self.assertFails(lines, '"Alex"')

    def test_a_digit_next_to_a_name_is_a_longer_word(self):
        self.names('Alex')
        self.assertClean(*self.check(
            'Fest', event().replace('- Mood.', '- Alex2 came.')))

    def test_an_uppercase_expansion_of_a_name_matches(self):
        self.names('Weiß')
        code, lines = self.check(
            'Fest', event().replace('- Mood.', '- WEISS came.'))
        self.assertFails(lines, '"Weiß"')

    # finding 4: an inline code span is no fence
    def test_an_inline_code_span_line_is_no_fence(self):
        self.names('Ann')
        text = faction().replace(
            'Notes.', 'Notes.\n\n```text``` is a span.') + '\nAnn.\n'
        code, lines = self.check('House', text)
        self.assertFails(lines, '"Ann"', 'Collective Behavior')

    def test_a_tilde_fence_with_a_backtick_info_still_opens(self):
        text = story(extra='\n~~~ a`b\n## Arc\n~~~\n')
        self.assertClean(*self.check('Arc - A', text))

    # findings 5, 6, 7: the frontmatter reader
    def test_a_malformed_unrelated_property_fails_nothing(self):
        code, lines = self.check('Fest', front_note('type: event\ntitle: A: B'))
        self.assertClean(code, lines)
        self.assertFalse(any('YAML' in l for l in lines))

    def test_the_fallback_keeps_a_type_comment(self):
        text = front_note('type: event # event\ntitle: A: B',
                          '## What\n\nX.\n')
        code, lines = self.check('Fest', text)
        self.assertEqual(code, 1)
        self.assertFails(lines, 'Scene Effects')
        self.assertFalse(any(l.startswith('SKIPPED') for l in lines))

    def test_the_fallback_reads_an_empty_aliases_list(self):
        text = concept().replace('aliases: [Hello, Hi]',
                                 'aliases: []\ntitle: A: B')
        code, lines = self.check('Idea', text)
        self.assertFails(lines, 'property aliases is empty')

    def test_the_fallback_reads_a_block_aliases_list(self):
        text = concept().replace('aliases: [Hello, Hi]',
                                 'aliases:\n  - Hello\n  - Hi\ntitle: A: B')
        self.assertClean(*self.check('Idea', text))

    def test_an_invalid_calendar_date_does_not_abort_the_run(self):
        code, lines = self.check(
            'Fest', front_note('type: event\ncreated: 2026-02-29'))
        self.assertClean(code, lines)

    def test_an_invalid_date_in_a_parent_note_is_survived(self):
        self.note('Arc - A', story().replace(
            'type: story', 'type: story\ncreated: 2026-02-29'))
        self.assertClean(*self.check(
            'Int B', story(scope='intention', up='"[a](Arc%20-%20A.md)"')))

    def test_an_invalid_date_in_the_foundation_document_is_survived(self):
        self.write('project/foundation.md',
                   '---\ncreated: 2026-02-29\n---\n\n## Forbidden player '
                   'names\n\n- Ann\n')
        code, lines = self.check('Fest', event().replace('- Mood.', '- Ann.'))
        self.assertFails(lines, '"Ann"')

    # finding 8: a byte-order mark
    def test_a_byte_order_mark_is_ignored(self):
        code, lines = self.check('Fest', '﻿' + event())
        self.assertClean(code, lines)

    def test_a_byte_order_mark_in_a_parent_note_is_ignored(self):
        self.note('Arc - A', '﻿' + story())
        self.assertClean(*self.check(
            'Int B', story(scope='intention', up='"[a](Arc%20-%20A.md)"')))

    # findings 9, 10, 11: entries
    def test_a_fenced_example_is_no_body_entry(self):
        code, lines = self.check('Alice', character(body='```\n- Tall.\n```'))
        self.assertFails(lines, 'section Body has no entry')

    def test_a_thematic_break_is_no_body_entry(self):
        code, lines = self.check('Alice', character(body='- - -'))
        self.assertFails(lines, 'section Body has no entry')

    def test_a_fenced_introduction_does_not_satisfy_story_seeds(self):
        seeds = '```\n**Introduction** — Sample.\n```'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    def test_a_plus_bullet_is_a_body_entry(self):
        self.assertClean(*self.check('Alice', character(body='+ Tall.')))

    def test_other_entry_markers_start_an_introduction(self):
        for seeds in ('+ Introduction — Text here.',
                      '__Introduction__ — Text here.',
                      '  #### Introduction\n\nText here.'):
            self.assertClean(*self.check('Alice', character(seeds=seeds)))

    def test_a_plus_entry_ends_a_title_only_introduction(self):
        seeds = '**Introduction**\n+ Other — Text here.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    def test_a_comment_is_no_introduction_text(self):
        for seeds in ('**Introduction**\n<!-- TODO -->',
                      '**Introduction**\n>',
                      '**Introduction**\n```\n```',
                      '**Introduction**\n<!--\nlong\n-->'):
            code, lines = self.check('Alice', character(seeds=seeds))
            self.assertFails(lines, 'no Introduction entry')

    def test_an_unclosed_bold_title_is_no_entry(self):
        code, lines = self.check(
            'Alice', character(seeds='**Introduction\nSome prose here.'))
        self.assertFails(lines, 'no Introduction entry')

    def test_a_fenced_block_with_content_is_text(self):
        seeds = '**Introduction**\n```\nText.\n```'
        self.assertClean(*self.check('Alice', character(seeds=seeds)))

    # findings 12 and 13: headings
    def test_a_setext_heading_is_a_second_level_heading(self):
        code, lines = self.check('Arc - A',
                                 story(extra='\nArc\n---\n\nText.\n'))
        self.assertFails(lines, 'heading "Arc"')

    def test_an_underlined_storylines_heading_fails_a_faction(self):
        code, lines = self.check(
            'House', faction(extra='\nStorylines\n----------\n\n- X.\n'))
        self.assertFails(lines, 'heading "Storylines"')

    def test_a_setext_scene_effects_heading_counts(self):
        text = event(sections='## What\n\nX.\n\nScene Effects\n-------\n\n'
                              '- M.\n')
        self.assertClean(*self.check('Fest', text))

    def test_a_setext_form_and_presence_count(self):
        text = location(sections='Form & History\n---\n\nOld.\n\n'
                                 'Presence\n---\n\nQuiet.\n')
        self.assertClean(*self.check('Hill', text))

    def test_an_equals_underline_is_a_level_one_heading(self):
        text = story(extra='\nTop\n===\n\nText.\n')
        self.assertClean(*self.check('Arc - A', text))

    def test_a_list_item_above_dashes_is_no_heading(self):
        text = story(extra='\n- item\n---\n')
        self.assertClean(*self.check('Arc - A', text))

    def test_a_thematic_break_after_a_blank_line_is_no_heading(self):
        text = story(extra='\nText.\n\n---\n')
        self.assertClean(*self.check('Arc - A', text))

    def test_a_setext_heading_ends_the_design_notes_exemption(self):
        self.names('Ann')
        text = faction().replace(
            '## Collective Behavior', 'Collective Behavior\n---') + '\nAnn.\n'
        code, lines = self.check('House', text)
        self.assertFails(lines, '"Ann"')

    def test_a_commented_scene_effects_heading_does_not_count(self):
        text = event(sections='## What\n\nX.\n\n<!--\n## Scene Effects\n-->\n')
        code, lines = self.check('Fest', text)
        self.assertFails(lines, 'section Scene Effects is missing')

    def test_a_commented_second_level_heading_is_no_heading(self):
        text = story(extra='\n<!--\n## Arc\n-->\n')
        self.assertClean(*self.check('Arc - A', text))

    def test_a_commented_design_notes_heading_hides_nothing(self):
        text = character(relationships='<!--\n## Design Notes\n-->\n'
                                       '- Loves {{user}}.')
        code, lines = self.check('Alice', text)
        self.assertFails(lines, 'section Relationships', '{{user}}')

    def test_a_name_inside_a_comment_still_fails(self):
        self.names('Ann')
        code, lines = self.check(
            'Fest', event().replace('- Mood.', '<!-- Ann -->'))
        self.assertFails(lines, '"Ann"')

    def test_a_commented_entry_is_no_body_entry(self):
        code, lines = self.check('Alice',
                                 character(body='<!--\n- Tall.\n-->'))
        self.assertFails(lines, 'section Body has no entry')

    # finding 14: links
    def test_a_link_with_balanced_parentheses_is_read(self):
        self.note('Arc (1)', story())
        self.assertClean(*self.check(
            'Int B', story(scope='intention', up='"[Old](Arc%20(1).md)"')))

    def test_an_angle_bracket_destination_is_read(self):
        self.note('Arc - A', story())
        self.assertClean(*self.check(
            'Int B', story(scope='intention', up='"[x](<Arc - A.md>)"')))

    def test_a_link_title_is_not_part_of_the_path(self):
        self.note('Arc - A', story())
        self.assertClean(*self.check(
            'Int B', story(scope='intention',
                           up='"[x](Arc%20-%20A.md \'the arc\')"')))

    def test_an_unbalanced_link_is_no_link(self):
        code, lines = self.check(
            'Intro', story(scope='introduction', up='"[x](broken(open.md)"'))
        self.assertFails(lines, 'up', 'not a link')

    # finding 15: the names list reads structure
    # fail-closed (fix wave 3): a bullet the structural reader drops is
    # still a name, because the raw section scan keeps it
    def test_a_fenced_bullet_in_the_names_section_is_still_a_name(self):
        self.write('project/foundation.md',
                   '# F\n\n## Forbidden player names\n\n```\n- Ann\n```\n')
        code, lines = self.check('Fest', event().replace('- Mood.', '- Ann.'))
        self.assertFails(lines, 'forbidden player name "Ann"')
        self.assertFalse(any('player-name check not made' in l
                             for l in lines))

    def test_a_commented_bullet_in_the_names_section_is_still_a_name(self):
        self.write('project/foundation.md',
                   '# F\n\n## Forbidden player names\n\n<!--\n- Ann\n-->\n')
        code, lines = self.check('Fest', event().replace('- Mood.', '- Ann.'))
        self.assertFails(lines, 'forbidden player name "Ann"')
        self.assertFalse(any('player-name check not made' in l
                             for l in lines))

    # finding 16: skipped notes
    def test_a_mistyped_type_is_skipped_and_counted_apart(self):
        text = '---\nsex: female\n---\n\n# X\n'
        code, lines = self.check('Fest', text, '--type', 'evnet')
        self.assertEqual(code, 0)
        self.assertTrue(any(l.startswith('SKIPPED Fest') for l in lines))
        self.assertIn('0 note(s) checked, 0 failure(s), 1 skipped', lines)

    def test_both_instruction_texts_resolve_a_skipped_note(self):
        for rel in (('agents', 'writer.md'), ('skills', 'creative-step.md')):
            with open(os.path.join(ROOT, *rel), encoding='utf-8') as f:
                text = ' '.join(f.read().split())
            self.assertIn('SKIPPED', text)
            self.assertIn('mistyped `--type`', text)

    # finding 17: argument errors
    def test_a_missing_world_root_argument_is_an_error_line(self):
        r = subprocess.run([sys.executable, SCRIPT, 'x.md'],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.count('ERROR '), 1, r.stdout)
        self.assertEqual(len(r.stdout.splitlines()), 1)

    # finding 18: duplicates
    def test_listed_names_equal_after_case_folding_fail_once(self):
        self.names('Ann', 'ANN')
        code, lines = self.check(
            'Fest', event().replace('- Mood.', '- Ann came.'))
        self.assertEqual(len(self.fails(lines)), 1, lines)
        self.assertFails(lines, '"Ann"')
        self.assertIn('1 note(s) checked, 1 failure(s), 0 skipped', lines)

    # finding 19: untested branches
    def test_an_intention_pointing_at_a_non_story_with_scope_arc_fails(self):
        self.note('Other', front_note('type: event\nscope: arc'))
        code, lines = self.check(
            'Int B', story(scope='intention', up='"[o](Other.md)"'))
        self.assertFails(lines, 'up', 'does not point to an arc')

    def test_an_empty_description_value_fails(self):
        code, lines = self.check('Idea',
                                 concept(description='description: ""'))
        self.assertFails(lines, 'property description is empty')

    def test_a_title_only_introduction_before_a_heading_is_no_entry(self):
        seeds = '**Introduction**\n\n### Detail\n\nSome text.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    def test_a_multi_note_run_without_a_list_prints_one_note_line(self):
        a = self.note('Alice', character())
        b = self.note('Bob', character(name='Bob'))
        code, lines = self.run_script([a, b])
        self.assertEqual(sum(l.startswith('NOTE ') for l in lines), 1)

    # finding 20: the repair message
    def test_the_user_message_does_not_offer_the_player_as_a_swap(self):
        code, lines = self.check(
            'Alice', character(relationships='- Loves {{user}}.'))
        line = next(l for l in self.fails(lines) if 'Relationships' in l)
        self.assertNotIn('"the player"', line)
        self.assertIn('remove', line)

    # finding 21: one mapping supplies the waiver names
    def test_the_waiver_names_come_from_one_mapping(self):
        # a fresh interpreter: the import cannot touch this process's
        # sys.path or module cache, whatever ran before in the suite
        code = ('import sys; sys.path.insert(0, sys.argv[1]); '
                'import check_notes as c; '
                'assert tuple(c.WAIVER_TYPE) == c.WAIVERS')
        r = subprocess.run([sys.executable, '-c', code,
                            os.path.join(ROOT, 'scripts')],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


FOUNDATION = '# F\n\n## Forbidden player names\n\n{body}'
DESIGN_FACTION = ('---\ntype: faction\n---\n\n## Design Notes\n\n{design}\n'
                  '## Collective Behavior\n\n{rest}')


class FixWaveTwo(CheckerCase):
    def foundation(self, body):
        self.write('project/foundation.md', FOUNDATION.format(body=body))

    # R5.F1
    def test_a_comment_opener_in_a_code_span_hides_no_heading(self):
        self.names('Ann')
        text = DESIGN_FACTION.format(design='Use `<!--` to mark edits.\n',
                                     rest='Ann visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R5.F2
    def test_removing_a_comment_never_makes_a_heading(self):
        self.names('Ann')
        text = faction('\n<!-- TODO --> ## Design Notes\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_comment_in_front_of_a_heading_gives_no_section(self):
        sections = '## What Happens\n\n<!-- x --> ## Scene Effects\n\n- Mood.\n'
        code, lines = self.check('Fest', event(sections))
        self.assertFails(lines, 'section Scene Effects is missing')

    def test_a_comment_closing_line_makes_no_heading(self):
        self.names('Ann')
        text = faction('\n<!--\nx\n--> ## Design Notes\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R5.F3
    def test_a_comment_block_ends_the_paragraph_before_a_setext_heading(self):
        self.names('Ann')
        text = ('---\ntype: faction\n---\n\n## Design Notes\n\n- Draft.\n'
                '<!-- TODO -->\nCollective Behavior\n---\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_comment_block_between_title_and_underline_is_no_heading(self):
        sections = 'Scene Effects\n<!-- c -->\n---\n\nText.\n'
        code, lines = self.check('Fest', event(sections))
        self.assertFails(lines, 'section Scene Effects is missing')

    # R5.F4
    def test_a_fence_after_a_list_marker_opens_a_fence(self):
        self.names('Ann')
        text = DESIGN_FACTION.format(
            design='- ```\n  example\n  ```\n', rest='Ann visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_fence_after_a_list_marker_in_the_name_list(self):
        self.foundation('- ```\n  - Bob\n  ```\n- Ann\n')
        code, lines = self.check('Fest', event().replace('- Mood.',
                                                         '- Ann came.'))
        self.assertFails(lines, 'forbidden player name "Ann"')
        # fail-closed: the bullet inside the fence is a name as well
        code, lines = self.check('Fest2', event().replace('- Mood.',
                                                          '- Bob came.'))
        self.assertFails(lines, 'forbidden player name "Bob"')

    # R5.F5
    def test_a_list_interrupts_the_paragraph_in_the_name_list(self):
        self.foundation('Names to avoid:\n- Ann\n---\n')
        code, lines = self.check('Fest', event().replace('- Mood.',
                                                         '- Ann came.'))
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_an_indented_code_block_is_no_paragraph_for_a_setext_heading(self):
        self.names('Ann')
        text = ('---\ntype: faction\n---\n\n## Design Notes\n\n    code\n'
                'Collective Behavior\n---\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R5.F6
    def test_an_unrelated_quoted_key_is_its_own_property(self):
        text = ('---\ntype: event # event\n"created": 2026-02-29\n---\n\n'
                '## Design Notes\n\nNotes.\n')
        code, lines = self.check('Fest', text)
        self.assertFails(lines, 'section Scene Effects is missing')

    def test_a_failed_key_does_not_turn_an_empty_list_into_text(self):
        text = ('---\ntype: concept\nlayer: surface\naliases: []\n'
                'created on: 2026-02-29\ndescription: "x"\n---\n\n'
                '## Design Notes\n\nNotes.\n')
        code, lines = self.check('Idea', text)
        self.assertFails(lines, 'property aliases is empty')

    # R5.F7
    def test_an_indented_plus_bullet_is_an_entry(self):
        code, lines = self.check('Alice', character(body='  + Tall.'))
        self.assertClean(code, lines)

    def test_an_indented_bold_introduction_counts(self):
        for seeds in ('  __Introduction__ — Text.',
                      '  + Introduction — Text.'):
            code, lines = self.check('Alice', character(seeds=seeds))
            self.assertClean(code, lines)

    def test_an_indented_marker_ends_a_title_only_introduction(self):
        seeds = '**Introduction**\n\n  + Other — Text.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    # R5.F13
    def test_a_separator_line_is_no_name(self):
        self.foundation('- - -\n')
        code, lines = self.check('Fest', event())
        self.assertTrue(any('lists no name' in l for l in lines), lines)

    def test_code_inside_a_list_item_is_a_name_too(self):
        # fail-closed: the example's name is enforced, and the false fail is
        # one visible edit of the list
        self.foundation('- Bob\n    ```\n    - Ann\n    ```\n')
        for name in ('Ann', 'Bob'):
            code, lines = self.check(
                name, event().replace('- Mood.', f'- {name} came.'))
            self.assertFails(lines, f'forbidden player name "{name}"')

    def test_a_nested_bullet_in_a_list_item_is_a_name(self):
        self.foundation('- Bob\n    - Ann\n')
        code, lines = self.check('Fest', event().replace('- Mood.',
                                                         '- Ann came.'))
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R5.F15
    def test_a_trailing_waiver_option_without_value_is_the_waiver_error(self):
        path = self.note('Alice', character())
        cmd = [sys.executable, SCRIPT, '--world-root', self.root, path,
               '--waive']
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8', timeout=60)
        lines = r.stdout.splitlines()
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('ERROR '), lines)
        self.assertIn('--waive', lines[0])
        self.assertIn('expected one argument', lines[0])


FACTION_HEAD = '---\ntype: faction\n---\n\n'


class FixWaveThree(CheckerCase):
    """Fail-closed reading: a misread may add a visible false FAIL and never
    lets a fault through."""

    def foundation(self, body):
        self.write('project/foundation.md', FOUNDATION.format(body=body))

    def with_ann(self, name='Fest'):
        return self.check(name, event().replace('- Mood.', '- Ann came.'))

    # R6.F1
    def test_an_unclosed_list_fence_in_design_notes_exempts_no_later_section(
            self):
        self.names('Ann')
        text = (FACTION_HEAD + '## Design Notes\n\n- ```text\n    example\n\n'
                '## Collective Behavior\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_an_unclosed_list_fence_in_the_names_list_drops_no_name(self):
        self.foundation('- Bob\n\n- ```text\n  example\n\n- Ann\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R6.F2
    def test_a_closing_fence_indented_deeper_in_a_list_drops_no_name(self):
        self.foundation('- Bob\n\n  ```\n  example\n    ```\n- Ann\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_tab_indented_closing_fence_closes_the_fence(self):
        sections = ('## What Happens\n\n- ```\n\texample\n\t```\n\n'
                    '## Scene Effects\n\n- Mood.\n')
        code, lines = self.check('Fest', event(sections))
        self.assertClean(code, lines)

    # R6.F3
    def test_a_comment_before_a_setext_title_makes_no_design_notes(self):
        self.names('Ann')
        text = (FACTION_HEAD + '<!-- TODO --> Design Notes\n---\n\n'
                'Ann visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_comment_before_a_setext_title_makes_no_scene_effects(self):
        sections = '<!-- TODO --> Scene Effects\n---\n\nText.\n'
        code, lines = self.check('Fest', event(sections))
        self.assertFails(lines, 'section Scene Effects is missing')

    def test_a_list_then_a_commented_heading_then_a_setext_heading(self):
        self.names('Ann')
        text = (FACTION_HEAD + '## Design Notes\n\n- Draft.\n'
                '<!-- TODO --> ## Detail\nCollective Behavior\n---\n\n'
                'Ann visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R6.F4
    def test_a_nested_bullet_under_an_ordered_item_is_a_name(self):
        self.foundation('1. Source names\n    - Ann\n- Bob\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R6.F5
    def test_a_break_inside_a_list_item_drops_no_name(self):
        self.foundation('- Bob\n\n  ---\n    - Ann\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_an_indented_spaced_break_is_no_name(self):
        self.foundation('- Bob\n\n    - - -\n')
        text = event().replace('- Mood.', '- - -\n- Mood.')
        code, lines = self.check('Fest', text)
        self.assertClean(code, lines)

    # R6.F6
    def test_an_escaped_backtick_does_not_open_a_code_span(self):
        self.names('Ann')
        text = (FACTION_HEAD + '## Design Notes\n\nA literal \\` and '
                '`<!--` here.\n\n## Collective Behavior\n\nAnn visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    # R6.F7
    def test_a_space_tab_indented_example_starts_no_design_notes_title(self):
        self.names('Ann')
        text = (FACTION_HEAD + '## Design Notes\n\nNotes.\n\n'
                '## Collective Behavior\n\n \tDesign Notes\n---\n\n'
                'Ann visited.\n')
        code, lines = self.check('Clan', text)
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_space_tab_indented_example_is_not_part_of_a_title(self):
        sections = ('## What Happens\n\n \texample\nScene Effects\n---\n\n'
                    'Text.\n')
        code, lines = self.check('Fest', event(sections))
        self.assertClean(code, lines)

    # R6.F8
    def test_a_key_with_an_internal_colon_is_its_own_property(self):
        text = ('---\ntype: concept\nlayer: surface\naliases: []\n'
                'source:created: 2026-02-29\ndescription: "x"\n---\n\n'
                '## Design Notes\n\nNotes.\n')
        code, lines = self.check('Idea', text)
        self.assertFails(lines, 'property aliases is empty')

    def test_a_key_with_an_internal_hash_is_its_own_property(self):
        text = ('---\ntype: event # event\ndate#1: 2026-02-29\n---\n\n'
                '## Design Notes\n\nNotes.\n')
        code, lines = self.check('Fest', text)
        self.assertFails(lines, 'section Scene Effects is missing')

    # R6.F9
    def test_a_comment_before_a_bullet_makes_no_body_entry(self):
        code, lines = self.check(
            'Alice', character(body='<!-- draft --> - Tall.'))
        self.assertFails(lines, 'section Body has no entry')

    def test_a_comment_before_a_bold_introduction_makes_no_entry(self):
        seeds = '<!-- draft --> **Introduction** — Text.'
        code, lines = self.check('Alice', character(seeds=seeds))
        self.assertFails(lines, 'no Introduction entry')

    # R6.F10 is rejected: the pin shows the intended behaviour
    def test_an_indented_example_in_the_names_list_enforces_its_name(self):
        self.foundation('- Bob\n\n      - Ann\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')

    def test_a_list_marker_line_alone_in_the_section_is_a_name(self):
        self.foundation('    - Ann\n')
        code, lines = self.with_ann()
        self.assertFails(lines, 'forbidden player name "Ann"')
        self.assertFalse(any('lists no name' in l for l in lines), lines)


class MissingPyYAML(unittest.TestCase):
    """A stand-in yaml module that fails to import is found before the real one."""

    def test_a_missing_pyyaml_is_one_error_line_and_exit_2(self):
        with tempfile.TemporaryDirectory() as stand_in:
            with open(os.path.join(stand_in, 'yaml.py'), 'w') as f:
                f.write("raise ImportError('stand-in: no yaml')\n")
            env = dict(os.environ, PYTHONPATH=stand_in,
                       PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run(
                [sys.executable, SCRIPT, 'x.md'], env=env,
                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            'ERROR PyYAML is not installed; install it with: '
            'python -m pip install --user pyyaml'])


if __name__ == '__main__':
    unittest.main()
