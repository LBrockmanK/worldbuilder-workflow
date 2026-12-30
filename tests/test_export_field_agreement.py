"""The export instructions agree with each other and with the tools.

The export skill's two field tables and field texts, the pre-flight check of the export procedure, the field
reference and the trigger examples must say the same thing about each field. Every check reads the shipped files
and asserts that the two sides agree; beside it stands a case that puts the old conflict back into a copy of the
text and expects the check to fail. Expected values are constants here.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fixture
from fixture import SEGMENTS, clean_world_json, with_coupled_fields

import audit_world
import build_world
import export_diff
import fullbody_build
import world_release

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPORT = ('skills', 'worldbuilder-ainime-export')


# --- reading the shipped files --------------------------------------------------------------------------------

def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def skill_text():
    return read(*EXPORT, 'SKILL.md')


def procedure_text():
    return read(*EXPORT, 'export-procedure.md')


def calendar_text():
    return read(*EXPORT, 'calendar.md')


def reference_text():
    return read('docs', 'target-system.md')


def flat(text):
    """Join wrapped lines, so a phrase may wrap."""
    return re.sub(r'\s+', ' ', text)


def section(text, heading):
    """The text under the heading line `heading`, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip('#'))
    lines, found, fenced = [], False, False
    for line in text.splitlines():
        if found:
            if line.startswith('```'):
                fenced = not fenced
            elif not fenced and re.match(r'#{1,%d} ' % level, line):
                break
            lines.append(line)
        elif line == heading:
            found = True
    assert found, 'missing heading: ' + heading
    return '\n'.join(lines)


def paragraph(text, opening):
    """The one paragraph (or list item) of `text` that starts with `opening`."""
    blocks = [b.strip() for b in re.split(r'\n\s*\n|\n(?=- )', text)]
    found = [b for b in blocks if b.lstrip('- ').startswith(opening)]
    assert len(found) == 1, 'expected one paragraph opening %r, found %d' % (opening, len(found))
    return flat(found[0])


def changed(text, old, new):
    """A copy of `text` with `old` replaced; the replacement must really happen."""
    assert old in text, 'nothing to change: ' + old
    return text.replace(old, new, 1)


# --- the two field tables -------------------------------------------------------------------------------------

# Keys of `calendarConfig` that a key cell writes without the prefix, after a key that has it.
SHORT_CALENDAR_KEYS = {'daysPerSeason', 'daysOfWeek', 'daySegments', 'minPromptsBeforeTransition', 'usualMaxPrompts'}


def rows(skill):
    """Every row of the export skill's two field tables. Each name of a key cell is spelled out in full."""
    found = []
    for heading in ('## Field Map', '## Character Export'):
        table = [l for l in section(skill, heading).splitlines() if l.startswith('|')]
        for line in table[2:]:
            cells = [c.strip() for c in line.strip('|').split('|')]
            source, key, required = cells
            names = re.findall(r'`([^`]+)`', key)
            names = ['calendarConfig.' + n if n in SHORT_CALENDAR_KEYS else n for n in names]
            found.append({'line': line, 'source': source, 'key': key, 'req': required, 'names': names})
    return found


def row(skill, name):
    found = [r for r in rows(skill) if name in r['names']]
    assert len(found) == 1, 'expected one field row for %r, found %d' % (name, len(found))
    return found[0]


def with_row(skill, name, req=None, source=None):
    """A copy of the skill with one cell of the row of `name` replaced."""
    r = row(skill, name)
    new = '| %s | %s | %s |' % (source or r['source'], r['key'], req or r['req'])
    return changed(skill, r['line'], new)


# --- the required fields: the row and the pre-flight line that demands it -------------------------------------

STRUCTURAL = '### Structural completeness'
CHARACTERS = '### Characters'
STORY = '### Story triggers and events'
LORE = '### Lore entries'
LOCATIONS = '### Locations'
ART = '### Art style'

NON_EMPTY = ['worldName', 'settingSummary', 'genre', 'inspirations[]', 'tonalInspirations[]',
             'keyTropesAndThemes[]', 'communityDescription', 'introText', 'initialStoryArc', 'arcManagerGuidance',
             'availableExpressions[]']

# (name in the field table, subsection of section 1, words the demanding line holds)
REQUIRED = (
    [(key, STRUCTURAL, ['`%s`' % key.replace('[]', ''), 'are non-empty']) for key in NON_EMPTY]
    + [('calendarConfig.' + key, STRUCTURAL, ['`calendarConfig` has', '`%s`' % key])
       for key in ('seasons', 'daysPerSeason', 'daysOfWeek', 'daySegments')]
    + [('calendarConfig.weatherPools', STRUCTURAL, ['`weatherPools` covers every season × segment combination']),
       ('eventCalendarSummary', STRUCTURAL, ['`eventCalendarSummary` is populated']),
       ('loreEntries[]', LORE, ['The Background NPC guidelines entry is present'])]
    + [('artStyle.background.*', ART, ['`artStyle.background` has', '`%s`' % key])
       for key in ('style_prefix', 'style_suffix', 'negative_prompt')]
    + [('artStyle.background.time_contexts', ART, ['`artStyle.background` has', '`time_contexts`'])]
    + [('artStyle.sprite.*', ART, ['`artStyle.sprite` has', '`%s`' % key])
       for key in ('style_prefix', 'style_suffix', 'negative_prompt')]
    + [('artStyle.vnScene', ART, ['`artStyle.vnScene` is set']),
       ('locations', LOCATIONS, ['`locations` is an object keyed by day segment']),
       ('name', CHARACTERS, ['Every character has a non-empty `name`'])]
    + [(key, CHARACTERS, ['Every character has', '`%s`' % key, '`role`, `baseProfile`'])
       for key in ('role', 'baseProfile', 'futureStorySeeds', 'appearance', 'type', 'availableFromDay')]
    + [('spriteSets[]', CHARACTERS, ['Every character has at least one sprite set']),
       ('color', CHARACTERS, ['`color` follows standard 7'])]
)

SPRITE_SET_APPEARANCE = (CHARACTERS, 'Every sprite set has its own `appearance`')

# The list of calendar events is required in two cases, and each has its own pre-flight line below.
TRIGGER_CONDITION = ('a world with festival or observance events, or with a story intention on a concrete day that '
                     "standard 2 does not keep in a character's Future Storylines")

# (name in the field table, condition in its cell, subsection of section 1, words the demanding line holds)
CONDITIONAL = [
    (key, 'new world; full-body world', CHARACTERS,
     'A new world sets `stage.mode`, `stage.spriteFraming` and `stage.spriteShape`')
    for key in ('stage.mode', 'stage.spriteFraming', 'stage.spriteShape')
] + [
    ('calendarConfig.eraReminder', 'a world with a technology restriction', STRUCTURAL,
     '`eraReminder` is populated, or blank on purpose for a world with no technology restriction'),
    ('dailyPlannerDirective', 'a world with standing daily-structure rules', STRUCTURAL,
     '`dailyPlannerDirective` is set if the world has standing daily-structure rules'),
    ('storyTriggers[]', TRIGGER_CONDITION, STORY, 'All festival and observance events have `storyTriggers` entries'),
    ('storyTriggers[]', TRIGGER_CONDITION, STORY,
     'Story intention notes with concrete triggers have `storyTriggers` entries, or stay in the'),
    ('artStyle.sprite.clothingRules[]', 'a world with world-wide costume rules', ART,
     '`artStyle.sprite.clothingRules`, when the world has world-wide costume rules, is a string array'),
]

LOCATION_NAME_ROW = 'locations.<segment>[].name'
LOCATION_EXTRA_ROWS = ['locations.<segment>[].url', 'locations.<segment>[].prompt']

# The keys inside an entry of a list: none may be labelled optional.
ENTRY_KEYS = ['triggerOnDay', 'promptInjection', 'recurrence', 'kind', 'playerBlurb', 'justification',
              'recurrenceIntervalDays', 'recurring', 'content', 'enabled', 'keywords', 'name']

# Field texts whose key has no row of its own.
NO_ROW_LABELS = {'appearance@sprite': 'required', 'baseImage': 'optional', 'basePrompt': 'optional',
                 'hiddenFromPlayer': 'optional', 'artStyle.sprite.same_character_consistency': 'optional'}

# Labels written in a heading, and the row each one speaks for.
HEADING_ROWS = {'Time-of-Day Lighting': 'artStyle.background.time_contexts', 'Life Stages': 'yearContexts',
                'System Moods': 'moods', 'Gameplay Moods': 'moods', 'UI tab': 'uiTheme', 'Prompts': 'customPrompts'}

LABELLED_FIELDS = sorted([
    'settingSummary', 'genre', 'inspirations', 'tonalInspirations', 'keyTropesAndThemes', 'communityDescription',
    'introText', 'initialStoryArc', 'authorCredit', 'calendarConfig.eraReminder', 'calendarConfig.startingYear',
    'calendarConfig.baseYear', 'generateSideCharacterOnNewGame', 'calendarConfig.dailyInfluenceCapGain',
    'calendarConfig.dailyInfluenceCapLoss', 'calendarConfig.influenceMagnitudeTiers', 'dailyPlannerDirective',
    'calendarConfig.weatherPools', 'eventCalendarSummary', 'hiddenFromPlayer', 'name', 'lastName', 'type', 'role',
    'baseProfile', 'appearance', 'startingInfluence', 'color', 'futureStorySeeds', 'appearance@sprite',
    'baseImage', 'basePrompt', 'artStyle.background.style_prefix', 'artStyle.background.style_suffix',
    'artStyle.background.negative_prompt', 'artStyle.sprite.style_prefix', 'artStyle.sprite.style_suffix',
    'artStyle.sprite.negative_prompt', 'artStyle.sprite.clothingRules', 'artStyle.sprite.same_character_consistency',
])

LABEL_CHAIN = re.compile(r'((?:\*\*`[^`]+`\*\*(?:\s*/\s*)?)+)\s*\(([^)]*)\)')


def field_labels(skill):
    """{field: label} for every field text that carries an "optional" or "required" bracket label."""
    labels, h2 = {}, ''
    for line in skill.splitlines():
        if line.startswith('## '):
            h2 = line[3:]
        for chain, label in LABEL_CHAIN.findall(line):
            if not label.startswith(('optional', 'required')):
                continue
            names = re.findall(r'`([^`]+)`', chain)
            prefix = names[0].rsplit('.', 1)[0] + '.' if '.' in names[0] else ''
            for name in names:
                name = prefix + name if prefix and '.' not in name else name
                if name == 'appearance' and h2 == 'Sprite Sets':
                    name = 'appearance@sprite'
                assert name not in labels, 'two labels for ' + name
                labels[name] = label
    return labels


def heading_labels(skill):
    found = {}
    for title, inside in re.findall(r'^#{2,3} (.*?) \(([^)]*)\)$', skill, re.M):
        word = re.search(r'\b(optional|required[^,;]*)', inside)
        if word:
            found[title] = word.group(1)
    return found


def agrees(label, required):
    """Does a bracket label say what the row's cell says?"""
    if required == 'opt':
        return label.startswith('optional')
    condition = re.fullmatch(r'\*\*req\*\* \((.+)\)', required)
    if condition:
        return label.startswith('required for ' + condition.group(1))
    return required == '**req**' and label.startswith('required') and not label.startswith('required for')


def label_row(skill, name):
    if name.startswith('artStyle.') and name.rsplit('.', 1)[1] in ('style_prefix', 'style_suffix', 'negative_prompt'):
        return row(skill, name.rsplit('.', 1)[0] + '.*')
    for candidate in (name, name + '[]'):
        if any(candidate in r['names'] for r in rows(skill)):
            return row(skill, candidate)
    raise AssertionError('no field row for the labelled field ' + name)


def demanding_line(procedure, subsection, words):
    lines = [l for l in section(section(procedure, '## 1. Pre-flight check'), subsection).splitlines()
             if l.startswith('- [ ] ') and all(w in l for w in words)]
    assert lines, 'no pre-flight line in %s holds %r' % (subsection, words)
    return lines[0]


def check_required_fields(skill, procedure):
    for name, subsection, words in REQUIRED:
        assert row(skill, name)['req'] == '**req**', '%s is not marked required' % name
        line = demanding_line(procedure, subsection, words)
        if 'are non-empty' in words:
            assert line.split('. ')[0].rstrip('.').endswith('are non-empty'), line
    # No pre-flight line and no script check refuses an empty `characters` list: the row is tied to no passage.
    assert row(skill, 'characters[]')['req'] == '**req**'
    demanding_line(procedure, SPRITE_SET_APPEARANCE[0], [SPRITE_SET_APPEARANCE[1]])
    for name, condition, subsection, words in CONDITIONAL:
        assert row(skill, name)['req'] == '**req** (%s)' % condition, name
        demanding_line(procedure, subsection, [words])
    assert row(skill, LOCATION_NAME_ROW)['req'] == '**req** (every entry that exists)'
    for name in LOCATION_EXTRA_ROWS:
        assert row(skill, name)['req'] == 'opt', name


def check_labels(skill):
    labels = field_labels(skill)
    assert sorted(labels) == LABELLED_FIELDS, sorted(set(labels) ^ set(LABELLED_FIELDS))
    for name, label in labels.items():
        if name in NO_ROW_LABELS:
            assert label.startswith(NO_ROW_LABELS[name]), (name, label)
        else:
            required = label_row(skill, name)['req']
            assert agrees(label, required), (name, label, required)
        if name in ENTRY_KEYS and name != 'name':
            assert not label.startswith('optional'), name
    headings = heading_labels(skill)
    assert sorted(headings) == sorted(HEADING_ROWS), headings
    for title, label in headings.items():
        required = row(skill, HEADING_ROWS[title])['req']
        assert agrees(label, required), (title, label, required)


def check_no_written_omission(procedure):
    preflight = section(procedure, '## 1. Pre-flight check')
    assert 'deliberately omits' not in preflight
    locations = section(preflight, LOCATIONS).splitlines()
    keyed = [l for l in locations if '`locations` is an object keyed by day segment' in l]
    assert keyed and "a segment's list may be empty" in keyed[0], keyed
    for words in ('at least one location image', 'Location prompts'):
        found = [l for l in locations if words in l]
        assert found, words
        for line in found:
            assert 'ships location pictures' in line, line
    assert any('Every location entry has a `name`' in l for l in locations)


class RequiredFields(unittest.TestCase):
    def test_every_field_a_gate_demands_is_marked_required(self):
        check_required_fields(skill_text(), procedure_text())

    def test_every_bracket_label_agrees_with_its_row(self):
        check_labels(skill_text())

    def test_the_procedure_lets_no_world_leave_out_a_required_field(self):
        check_no_written_omission(procedure_text())


class OldConflictsInACopyFail(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)

    def test_rows_set_back(self):
        skill, procedure = skill_text(), procedure_text()
        for copy in (with_row(skill, 'genre', req='opt'),
                     changed(skill, row(skill, 'worldName')['line'] + '\n', ''),
                     with_row(skill, 'color', req='opt'),
                     with_row(skill, 'locations', req='opt'),
                     with_row(skill, LOCATION_NAME_ROW, req='opt'),
                     with_row(skill, 'dailyPlannerDirective', req='opt')):
            self.assert_fails(check_required_fields, copy, procedure)

    def test_labels_set_back(self):
        skill = skill_text()
        sprites = section(skill, '## Sprite Sets')
        old = changed(sprites, '**`appearance`** (required', '**`appearance`** (optional')
        self.assert_fails(check_labels, changed(skill, sprites, old))
        self.assert_fails(check_labels, changed(skill, '**`genre`** (required)', '**`genre`** (optional)'))

    def test_the_calendar_events_row_names_both_cases_that_demand_it(self):
        skill, procedure = skill_text(), procedure_text()
        for dropped in (', or with a story intention on a concrete day that standard 2 does not keep in a '
                        "character's Future Storylines", 'festival or observance events, or with '):
            self.assert_fails(check_required_fields, changed(skill, dropped, ''), procedure)
        for words in ('All festival and observance events have', 'Story intention notes with concrete triggers'):
            line = demanding_line(procedure, STORY, [words])
            self.assert_fails(check_required_fields, skill, changed(procedure, line + '\n', ''))

    def test_the_written_omission_and_the_location_demand_put_back(self):
        procedure = procedure_text()
        first = demanding_line(procedure, STRUCTURAL, ['are non-empty'])
        omission = ' A world that deliberately omits an optional field records that in the Export item, ' \
                   'and the check passes for that field.'
        self.assert_fails(check_no_written_omission, changed(procedure, first, first + omission))
        keyed = demanding_line(procedure, LOCATIONS, ['`locations` is an object keyed by day segment'])
        demand = keyed + '\n- [ ] Each segment named in `daySegments` has at least one location image.'
        self.assert_fails(check_no_written_omission, changed(procedure, keyed, demand))


# --- the required fields: the script gates --------------------------------------------------------------------

FULL_BODY = {'sprite_type': 'full_body'}


def control_world(segments=SEGMENTS):
    world = clean_world_json()
    world['stage'] = {'mode': 'stage', 'spriteFraming': 'full', 'spriteShape': 'tall'}
    world['calendarConfig']['daySegments'] = list(segments)
    world['locations'] = {seg: [] for seg in segments}
    return with_coupled_fields(world, segments)


def gate_refuses(world, segments=SEGMENTS):
    checks = audit_world.script_checks(world, {'segments': list(segments)})
    if audit_world.failures(checks):
        return True
    try:
        audit_world.require_export_fields(world, 'world.json', FULL_BODY)
    except SystemExit:
        return True
    return False


class ScriptGates(unittest.TestCase):
    def test_the_control_world_passes(self):
        self.assertFalse(gate_refuses(control_world()))

    def test_each_key_the_gate_refuses_without_is_marked_required(self):
        # (path of the removed key, row that must mark it required)
        removals = [
            (('characters', 0, 'color'), 'color'),
            (('locations',), 'locations'),
            (('locations', SEGMENTS[1]), 'locations'),
            (('artStyle', 'background', 'time_contexts'), 'artStyle.background.time_contexts'),
            (('calendarConfig', 'weatherPools'), 'calendarConfig.weatherPools'),
            (('calendarConfig', 'daySegments'), 'calendarConfig.daySegments'),
            (('calendarConfig', 'daysPerSeason'), 'calendarConfig.daysPerSeason'),
            (('settingSummary',), 'settingSummary'),
            (('stage', 'mode'), 'stage.mode'),
            (('stage', 'spriteFraming'), 'stage.spriteFraming'),
            (('stage', 'spriteShape'), 'stage.spriteShape'),
        ]
        skill = skill_text()
        for path, name in removals:
            with self.subTest(path=path):
                world = control_world()
                holder = world
                for step in path[:-1]:
                    holder = holder[step]
                del holder[path[-1]]
                self.assertTrue(gate_refuses(world))
                self.assertTrue(row(skill, name)['req'].startswith('**req**'))

    def test_the_gate_takes_any_declared_number_of_segments_but_none(self):
        for segments in (['Day'], ['Morning', 'Afternoon', 'Evening', 'Night']):
            with self.subTest(segments=segments):
                self.assertFalse(gate_refuses(control_world(segments), segments))
                world = control_world(segments)
                del world['locations'][segments[-1]]
                self.assertTrue(gate_refuses(world, segments))
        self.assertTrue(gate_refuses(control_world([]), []))

    def test_a_location_entry_needs_its_name_and_not_its_url(self):
        world = control_world()
        self.assertEqual(world_release.picture_slots(world), [])
        world['locations'][SEGMENTS[0]] = [{'name': 'cafe_night'}]
        self.assertEqual(world_release.picture_slots(world), [])
        world['locations'][SEGMENTS[0]] = [{'url': 'exports/ainime/assets/cafe.png'}]
        with self.assertRaises(world_release.ReleaseError):
            world_release.picture_slots(world)


# --- the trigger examples -------------------------------------------------------------------------------------

def trigger_examples(text):
    blocks = re.findall(r'^```json\n(.*?)^```', text, re.M | re.S)
    return [json.loads(b) for b in blocks if '"triggerOnDay"' in b]


def calendar_lines(trigger):
    world = control_world()
    world['storyTriggers'] = [trigger]
    return audit_world.check_calendar(world, SEGMENTS).lines


def shape_problems(trigger):
    draft = {'characters': [], 'loreEntries': [], 'storyTriggers': [trigger]}
    return [l for l in build_world.shape_report(draft) if l.startswith('PROBLEM story trigger')]


def check_recurring_rule(skill, reference):
    found = [l for l in reference.splitlines() if l.startswith('| `recurring` |')]
    assert len(found) == 1, found
    for text in (flat(skill), found[0]):
        rule = [s for s in re.split(r'(?<=\.)\s+', text) if 'as true for `yearly`' in s]
        assert len(rule) == 1, 'expected one recurrence sentence, found %d' % len(rule)
        assert 'always writes' in rule[0], 'the key is not always written'
        assert 'as true for `yearly` and false for every other recurrence' in rule[0]
        assert 'false or out' not in text


class TriggerExamples(unittest.TestCase):
    def test_every_trigger_example_passes_the_calendar_check(self):
        for text, number in ((skill_text(), 1), (calendar_text(), 1), (reference_text(), 2)):
            examples = trigger_examples(text)
            self.assertEqual(len(examples), number)
            for example in examples:
                self.assertEqual(calendar_lines(example), [], example['name'])
                self.assertEqual(shape_problems(example), [], example['name'])

    def test_a_yearly_example_without_recurring_fails(self):
        example = trigger_examples(skill_text())[0]
        del example['recurring']
        lines = calendar_lines(example)
        self.assertTrue(any('"recurring" is None but "recurrence" is \'yearly\'' in l for l in lines), lines)

    def test_an_example_without_recurring_fails_the_shape_check(self):
        for example in trigger_examples(reference_text()):
            del example['recurring']
            self.assertEqual(calendar_lines(example), [])
            self.assertTrue(any("['recurring']" in l for l in shape_problems(example)), example['name'])

    def test_the_skill_and_the_reference_state_the_recurring_rule(self):
        skill, reference = skill_text(), reference_text()
        check_recurring_rule(skill, reference)
        line = [l for l in reference.splitlines() if l.startswith('| `recurring` |')][0]
        for copy in ((changed(skill, 'as true for `yearly` and false for every other recurrence',
                              'as true for `yearly` and leaves it false or out for every other recurrence'), reference),
                     (skill, changed(reference, line, changed(line, 'and false for every other recurrence',
                                                              'and leaves it false or out'))),
                     (changed(skill, 'The export always writes `recurring`',
                              'The export optionally writes `recurring`'), reference),
                     (skill, changed(reference, line, changed(line, 'always writes', 'optionally writes')))):
            with self.assertRaises(AssertionError):
                check_recurring_rule(*copy)


# --- introduction timing, role, appearance, characterRef ------------------------------------------------------

def check_introduction_timing(skill, procedure):
    text = flat(section(skill, '## Available Day Assignment'))
    assert "can occur on or after the character's `availableFromDay`" in text
    assert 'before their `availableFromDay`' not in text
    line = demanding_line(procedure, CHARACTERS, ['introduction scenario is plausible on or after'])
    assert 'no trigger introduces the character before that day' in line, line


def check_role(skill):
    text = paragraph(section(skill, '## Character Export'), '**`role`**')
    assert "`role` names every occupation the character's sheet lists, in the sheet's words" in text
    assert 'source-extraction-standard.md' in text
    assert 'derived-output check' in text


def check_appearance(skill):
    text = paragraph(section(skill, '## Character Export'), '**`appearance`**')
    assert 'word for word' in text and 'every world' in text
    assert 'condensed' not in text


UUID_SHAPE = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-')


def check_opening_arc(skill, procedure):
    text = paragraph(section(skill, '## Setting and Adventure Fields'), '**`initialStoryArc`**')
    assert "this plugin's exports always write an opening arc" in text
    assert re.search(r'\bleave (it )?empty\b', text, re.I) is None, 'the skill lets the export leave it empty'
    for sentence in re.split(r'(?<=\.)\s+', flat(section(procedure, '## 1. Pre-flight check'))):
        if '`initialStoryArc`' in sentence:
            assert sentence.rstrip('.').endswith('are non-empty') or 'empty' not in sentence, sentence


def check_trigger_limit(procedure):
    lines = [demanding_line(procedure, STORY, ['non-recurring trigger has `triggerOnDay`'])]
    fire = section(procedure, '## 3. Can-this-ever-fire detection').splitlines()
    lines += [l for l in fire if l.startswith('- A non-recurring `triggerOnDay` greater')]
    assert len(lines) == 2, lines
    for line in lines:
        assert "three years of calendar length, unless the world's settings file" in line, line
    lore = demanding_line(procedure, LORE, ['`availableFromDay` is set'])
    assert "at most the world's own limit: three years" in lore, lore


def check_character_ref(skill, reference):
    moods = section(reference, '### Character theme moods (`category: "character_theme"`)')
    note = paragraph(moods, '**`characterRef`**')
    assert "character's `name`" in note
    assert 'UUID of the character entry' not in note
    values = re.findall(r'"characterRef"\s*:\s*"([^"]*)"', reference)
    assert values, 'no characterRef example'
    for value in values:
        assert 'uuid' not in value and not UUID_SHAPE.search(value), value
    assert "`characterRef` to the character's name" in flat(section(skill, '## Moods'))


def with_character_ref(reference, spelled):
    """A copy of the reference with its example `characterRef`, however it is spaced, replaced by `spelled`."""
    copy, count = re.subn(r'"characterRef"\s*:\s*"Reina"', lambda _: spelled, reference, count=1)
    assert count == 1, 'no characterRef example to change'
    return copy


class TextAgreement(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)

    def test_introduction_timing_runs_one_way(self):
        skill, procedure = skill_text(), procedure_text()
        check_introduction_timing(skill, procedure)
        self.assert_fails(check_introduction_timing,
                          changed(skill, "on or after the character's `availableFromDay`",
                                  'before their `availableFromDay`'), procedure)

    def test_role_names_every_occupation_of_the_sheet(self):
        skill = skill_text()
        check_role(skill)
        sentence = re.search(r" In a world with reference sheets, `role` names every occupation[^\n]*?\.md`\)\.",
                             skill).group(0)
        self.assert_fails(check_role, changed(skill, sentence, ''))

    def test_appearance_is_copied_word_for_word(self):
        skill = skill_text()
        check_appearance(skill)
        self.assert_fails(check_appearance, changed(skill, 'word for word', 'verbatim or lightly condensed'))

    def test_character_ref_holds_the_name(self):
        skill, reference = skill_text(), reference_text()
        check_character_ref(skill, reference)
        old = changed(reference, "**`characterRef`** — The character's `name`",
                      '**`characterRef`** — UUID of the character entry')
        self.assert_fails(check_character_ref, skill, old)
        shaped = with_character_ref(reference, '"characterRef": "3f2b9c1e-8a4d-4e7b-9c21-5d0e6f7a8b90"')
        self.assert_fails(check_character_ref, skill, shaped)
        compact = with_character_ref(reference, '"characterRef":"3f2b9c1e-8a4d-4e7b-9c21-5d0e6f7a8b90"')
        self.assert_fails(check_character_ref, skill,
                          compact + '\n```json\n{"characterRef": "Reina"}\n```\n')

    def test_the_character_ref_example_may_be_spaced_any_way(self):
        skill, reference = skill_text(), reference_text()
        uuid = '3f2b9c1e-8a4d-4e7b-9c21-5d0e6f7a8b90'
        for spelled in ('"characterRef":"Reina"', '"characterRef" :\n    "Reina"'):
            with self.subTest(spelled):
                respelled = with_character_ref(reference, spelled)
                check_character_ref(skill, respelled)
                self.assert_fails(check_character_ref, skill,
                                  with_character_ref(respelled, spelled.replace('Reina', uuid)))

    def test_a_trigger_may_not_introduce_a_character_early(self):
        skill, procedure = skill_text(), procedure_text()
        self.assert_fails(check_introduction_timing, skill,
                          changed(procedure, 'and no trigger introduces the character before that day',
                                  'and a trigger may introduce the character before that day'))

    def test_the_export_always_writes_an_opening_arc(self):
        skill, procedure = skill_text(), procedure_text()
        check_opening_arc(skill, procedure)
        sentence = "this plugin's exports always write an opening arc."
        self.assert_fails(check_opening_arc,
                          changed(skill, sentence, sentence + ' Leave empty for a fully randomized opening arc.'),
                          procedure)
        first = demanding_line(procedure, STRUCTURAL, ['are non-empty'])
        self.assert_fails(check_opening_arc, skill,
                          changed(procedure, first, first + ' `initialStoryArc` may be left empty.'))

    def test_the_trigger_day_limit_is_three_years(self):
        procedure = procedure_text()
        check_trigger_limit(procedure)
        for opening in ('- [ ] Every non-recurring trigger has', '- A non-recurring `triggerOnDay` greater',
                        '- [ ] `availableFromDay` is set'):
            line = [l for l in procedure.splitlines() if l.startswith(opening)][0]
            old = changed(line, 'three years of calendar length', 'two years of calendar length')
            self.assert_fails(check_trigger_limit, changed(procedure, line, old))


# --- platform-set keys ----------------------------------------------------------------------------------------

PRESERVED = 'preserved on re-export'

# (first code mark of the entry in "Fields We Do Not Write", words its export skill row is found by)
PAIRS = [
    ('uiTheme.*', '`uiTheme`'),
    ('customPrompts.*', '`customPrompts`'),
    ('stage.*', 'other `stage` keys'),
    ('generateSideCharacterOnNewGame', '`generateSideCharacterOnNewGame`'),
]
FIELD_TEXT_ONLY = 'artStyle.sprite.same_character_consistency'

# Entries with no row and no field text in the export skill that marks them as platform-set.
UNPAIRED = ['worldId', 'spriteSets[].cutouts', 'artStyle.*.style_reference_enabled', 'locationPreferences',
            'worldPromptSet', 'characters[].image', 'activePromptSet', 'locations.<segment>[].url',
            'artStyle.sprite.use_tag_style_prompts', 'mainMenuBackground', 'author']


def not_written(reference):
    lines = section(reference, '## Fields We Do Not Write').splitlines()
    return {re.search(r'`([^`]+)`', l).group(1): l for l in lines if l.startswith('- ')}


def row_holding(skill, words):
    found = [r for r in rows(skill) if words in r['key']]
    assert len(found) == 1, 'expected one field row holding %r, found %d' % (words, len(found))
    return found[0]


def check_platform_set_keys(skill, reference):
    entries = not_written(reference)
    assert sorted(entries) == sorted([k for k, _ in PAIRS] + [FIELD_TEXT_ONLY] + UNPAIRED), sorted(entries)
    assert entries['stage.*'].startswith('- `stage.*` other than')
    for _, words in PAIRS:
        assert PRESERVED in row_holding(skill, words)['source'], words
    text = paragraph(section(skill, '## Art Style Prompts'), '**`%s`**' % FIELD_TEXT_ONLY)
    assert PRESERVED in text


class PlatformSetKeys(unittest.TestCase):
    def test_keys_the_reference_does_not_write_are_marked_preserved(self):
        check_platform_set_keys(skill_text(), reference_text())

    def test_a_copy_without_the_mark_fails(self):
        skill, reference = skill_text(), reference_text()
        for _, words in PAIRS:
            r = row_holding(skill, words)
            old = changed(skill, r['line'], '| builder-specified | %s | %s |' % (r['key'], r['req']))
            with self.assertRaises(AssertionError, msg=words):
                check_platform_set_keys(old, reference)
        text = paragraph(section(skill, '## Art Style Prompts'), '**`%s`**' % FIELD_TEXT_ONLY)
        sentence = text[text.index(' It is set in the platform'):]
        with self.assertRaises(AssertionError):
            check_platform_set_keys(changed(skill, sentence, ''), reference)


# --- influence bands, authorCredit, the trigger day, dead keywords --------------------------------------------

def documents():
    found = []
    for top in ('skills', 'docs'):
        for folder, _, names in os.walk(os.path.join(ROOT, top)):
            for name in names:
                if name.endswith(('.md', '.json', '.base')):
                    path = os.path.join(folder, name)
                    found.append((path, read(os.path.relpath(path, ROOT))))
    return found


OLD_INFLUENCE_CLAUSE = ', and all six influence bands are present in it'   # the export procedure's former wording


def check_no_influence_bands(texts):
    for path, text in texts:
        assert 'influence bands' not in flat(text).lower(), path


def check_reference_names_every_field(skill, reference):
    for r in rows(skill):
        for name in r['names']:
            leaf = name.replace('.*', '').replace('[]', '').rsplit('.', 1)[-1]
            if name.startswith('"'):
                continue  # a value written in code marks, such as "main"
            assert re.search(r'(?<!\w)%s(?!\w)' % re.escape(leaf), reference), name
    setting = section(reference, '## Setting Tab')
    assert any(l.startswith('| `authorCredit` | Author / Credit |') for l in setting.splitlines())


def check_trigger_day_sentence(skill):
    text = paragraph(section(skill, '## Calendar Configuration'), '`triggerOnDay` is')
    assert 'seasons × `daysPerSeason`' not in text
    assert 'trigger that does not repeat' in text and 'repeating trigger' in text
    assert 'export-procedure.md' in text


def check_keyword_scope(procedure):
    text = paragraph(section(procedure, '## 3. Can-this-ever-fire detection'), '**Lore entry keyword analysis.**')
    assert 'whole world file' in text and 'outside the lore entries' in text
    assert 'in the content of the other lore entries' in text, \
        'a keyword of another entry cannot be told from a dead one'
    assert "Neither part counts a keyword list, the entry's own or another entry's" in text
    assert '`' not in text, 'the scope sentence lists fields'


def check_background_without_pictures(procedure):
    line = demanding_line(procedure, ART, ['passes the background check in standard 9'])
    assert 'ships no location pictures' in line, line
    assert 'no packaged picture' in line, line
    assert "so the world's owner approves the test sheet by itself" in line, line


def check_required_claim(skill):
    text = paragraph(section(skill, '## Field Map'), 'Each field is marked')
    assert 'except for the list `characters[]`, which no gate demands' in text


def from_the_foundation(passage):
    assert 'project/foundation.md' in passage and "the world's setting" in passage, passage
    assert 'event notes' not in passage, passage


def names_the_foundation(passage):
    """What the field reference's passages owe: their own words are free beyond the source they name."""
    assert 'project/foundation.md' in passage, passage
    assert 'event notes' not in passage and 'intention notes' not in passage, passage


def check_weather_source(skill, reference):
    weather = row(skill, 'calendarConfig.weatherPools')
    assert weather['names'] == ['calendarConfig.weatherPools'], weather['line']
    from_the_foundation(weather['source'])
    assert 'event notes' in row(skill, 'eventCalendarSummary')['source']
    from_the_foundation(paragraph(section(skill, '## Calendar Configuration'), '**`calendarConfig.weatherPools`**'))
    tab = [l for l in section(reference, '## Calendar Tab').splitlines()
           if l.startswith('| `calendarConfig.weatherPools` |')]
    assert len(tab) == 1, tab
    names_the_foundation(tab[0])
    groups = re.split(r'\n\s*\n', section(reference, '## Phase → Field Mapping'))
    mapped = [g.strip().lstrip('`').strip() for g in groups if 'calendarConfig.weatherPools' in g]
    assert len(mapped) == 1 and mapped[0].startswith('project/foundation.md'), mapped
    names_the_foundation(mapped[0])


def check_set_appearance(skill):
    text = paragraph(section(skill, '## Sprite Sets'), '**`appearance`**')
    assert 'equals the default set' not in text
    assert "character-level `appearance` is the Body preamble word for word" in text
    assert "the default set's `appearance` is the physical features and that set's outfit" in text


class OtherPassages(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)

    def test_a_world_with_no_location_pictures_can_meet_standard_9(self):
        procedure = procedure_text()
        check_background_without_pictures(procedure)
        line = demanding_line(procedure, ART, ['passes the background check in standard 9'])
        self.assert_fails(check_background_without_pictures,
                          changed(procedure, line,
                                  '- [ ] `artStyle.background` passes the background check in standard 9 in '
                                  '`standards.md`.'))
        self.assert_fails(check_background_without_pictures,
                          changed(procedure, line, changed(line, "the world's owner", 'the exporter')))

    def test_the_required_claim_names_its_exception(self):
        skill = skill_text()
        check_required_claim(skill)
        self.assert_fails(check_required_claim,
                          changed(skill, ', except for the list `characters[]`, which no gate demands', ''))

    def test_the_weather_pools_come_from_the_foundation_document(self):
        skill, reference = skill_text(), reference_text()
        check_weather_source(skill, reference)
        lines = [row(skill, n)['line'] for n in ('calendarConfig.weatherPools', 'eventCalendarSummary')]
        old = '| event notes in `notes/` | `calendarConfig.weatherPools`, `eventCalendarSummary` | **req** |'
        self.assert_fails(check_weather_source, changed(skill, '\n'.join(lines), old), reference)
        self.assert_fails(check_weather_source,
                          changed(skill, "Derive from `project/foundation.md` and the world's setting",
                                  'Derive from the event notes'), reference)
        tab = [l for l in reference.splitlines() if l.startswith('| `calendarConfig.weatherPools` |')][0]
        self.assert_fails(check_weather_source, skill, changed(
            reference, tab, '| `calendarConfig.weatherPools` | Weather Pools | object | `worldbuilder-calendar` → '
                            '`notes/` (event notes) |'))
        self.assert_fails(check_weather_source, skill,
                          changed(reference, tab, tab.rstrip(' |') + ' and the intention notes |'))
        event_line = [l for l in reference.splitlines() if l.startswith('notes/ (event) ')][0]
        in_events = changed(reference, event_line, 'notes/ (event)         → calendarConfig.weatherPools,')
        self.assert_fails(check_weather_source, skill, in_events)

    def test_a_sets_appearance_need_not_equal_the_characters(self):
        skill = skill_text()
        check_set_appearance(skill)
        sprites = section(skill, '## Sprite Sets')
        line = [l for l in sprites.splitlines() if l.startswith('- **`appearance`**')][0]
        self.assert_fails(check_set_appearance,
                          changed(skill, line, line + " The character-level `appearance` equals the default set's "
                                                      '`appearance`.'))

    def test_no_document_names_influence_bands(self):
        texts = documents()
        self.assertGreater(len(texts), 20)
        check_no_influence_bands(texts)
        procedure = procedure_text()
        line = [l for l in procedure.splitlines() if l.startswith('- [ ] `baseProfile` prose is complete')][0]
        old = changed(procedure, line, line.rstrip('.') + OLD_INFLUENCE_CLAUSE + '.')
        shipped = os.path.join(ROOT, *EXPORT, 'export-procedure.md')
        self.assertEqual([text for path, text in texts if path == shipped], [procedure])
        self.assert_fails(check_no_influence_bands,
                          [(path, old if path == shipped else text) for path, text in texts])

    def test_the_field_reference_names_every_exported_key(self):
        skill, reference = skill_text(), reference_text()
        check_reference_names_every_field(skill, reference)
        line = [l for l in reference.splitlines() if l.startswith('| `authorCredit` |')][0]
        self.assert_fails(check_reference_names_every_field, skill, changed(reference, line + '\n', ''))

    def test_the_trigger_day_is_bounded_per_kind_of_trigger(self):
        skill = skill_text()
        check_trigger_day_sentence(skill)
        old = changed(skill, 'counted from day 1 of the first year',
                      '(1 to seasons × `daysPerSeason`), counted from day 1')
        self.assert_fails(check_trigger_day_sentence, old)

    def test_the_dead_keyword_search_covers_the_whole_world_file(self):
        procedure = procedure_text()
        check_keyword_scope(procedure)
        now = [l for l in procedure.splitlines() if l.startswith('**Lore entry keyword analysis.**')][0]
        old = ('**Lore entry keyword analysis.** Search the keywords in every character\'s `baseProfile` and '
               '`futureStorySeeds`, `settingSummary`, `introText`, `arcManagerGuidance`, `initialStoryArc` and every '
               "trigger's `promptInjection`.")
        self.assert_fails(check_keyword_scope, changed(procedure, now, old))
        outside_only = ('**Lore entry keyword analysis.** Search for each lore entry\'s keywords in the whole world '
                        'file, outside the lore entries themselves.')
        self.assert_fails(check_keyword_scope, changed(procedure, now, outside_only))
        own_list_only = changed(procedure, "Neither part counts a keyword list, the entry's own or another entry's",
                                "Neither part counts the entry's own keyword list")
        self.assertIn('in the content of the other lore entries', flat(own_list_only))
        self.assert_fails(check_keyword_scope, own_list_only)


# --- the reliability map --------------------------------------------------------------------------------------

def map_text():
    return read('docs', 'extraction-reliability-map.md')


def same(*names):
    return {name: [name] for name in names}


def under(parent, *leaves):
    return [parent + '.' + leaf for leaf in leaves]


ART_TEXT = ('style_prefix', 'style_suffix', 'negative_prompt', 'style_reference')

# The fields of one year of `yearContexts`, held against the entry shape in life-stages-and-prompts.md.
YEAR_FIELDS = ('name', 'transition_warning_days', 'world_context', 'player_context', 'schedule_context',
               'npc_concerns', 'world_pressures', 'sprite_set_guidance', 'transition_context',
               'arc_resolution_guidance', 'next_year_preview')


def life_stages_text():
    return read(*EXPORT, 'life-stages-and-prompts.md')

# Every name in the key cells of the skill's two field tables, with the leaf paths the map must hold for it.
SKILL_LEAVES = dict(
    same('worldName', 'settingSummary', 'genre', 'communityDescription', 'introText', 'initialStoryArc',
         'authorCredit', 'arcManagerGuidance', 'eventCalendarSummary', 'dailyPlannerDirective',
         'calendarConfig.eraReminder', 'calendarConfig.startingYear', 'calendarConfig.baseYear',
         'calendarConfig.dailyInfluenceCapGain', 'calendarConfig.dailyInfluenceCapLoss',
         'calendarConfig.influenceMagnitudeTiers', 'calendarConfig.earliestClosePrompts',
         'calendarConfig.seasons', 'calendarConfig.daysPerSeason', 'calendarConfig.daysOfWeek',
         'calendarConfig.daySegments', 'calendarConfig.minPromptsBeforeTransition',
         'calendarConfig.usualMaxPrompts', 'artStyle.background.time_contexts', 'musicStyle.prefix',
         'musicStyle.suffix', 'stage.mode', 'stage.spriteFraming', 'stage.spriteShape', 'stage.floorOffset',
         'stage.phone.floorOffset'),
    **{name + '[]': [name] for name in ('inspirations', 'tonalInspirations', 'keyTropesAndThemes',
                                        'availableExpressions', 'artStyle.sprite.clothingRules')},
    **{'calendarConfig.weatherPools': ['calendarConfig.weatherPools[season][segment][]'],
       'storyTriggers[]': under('storyTriggers[]', 'id', 'name', 'triggerOnDay', 'promptInjection', 'recurrence',
                                'recurring', 'recurrenceIntervalDays', 'playerBlurb', 'hiddenFromPlayer', 'kind',
                                'justification'),
       'hiddenFromPlayer': [],
       'yearContexts': under('yearContexts.<year>', *YEAR_FIELDS),
       'loreEntries[]': under('loreEntries[]', 'id', 'keywords[]', 'content', 'enabled', 'availableFromDay'),
       'characters[]': [],
       'spriteSets[]': under('characters[].spriteSets[]', 'name', 'description', 'expressions.*', 'appearance',
                             'baseImage', 'basePrompt', 'framing', 'versionOf'),
       'artStyle.background.*': under('artStyle.background', *ART_TEXT),
       'artStyle.sprite.*': under('artStyle.sprite', *ART_TEXT),
       'artStyle.vnScene': under('artStyle.vnScene', 'enabled', *ART_TEXT),
       'locations': ['locations'],
       'moods': under('moods[]', 'slot', 'name', 'description', 'category', 'characterRef', 'prompt', 'url')},
    **{'locations.<segment>[].%s' % leaf: ['locations.<segment>[].%s' % leaf] for leaf in ('name', 'url', 'prompt')},
    **{name: ['characters[].' + name] for name in ('name', 'lastName', 'type', 'role', 'baseProfile',
                                                   'futureStorySeeds', 'appearance', 'availableFromDay',
                                                   'startingInfluence', 'color')},
    **{name: [] for name in ('generateSideCharacterOnNewGame', 'randomizedStart', 'romancePair', 'choices',
                             'quickSlots', 'uiTheme', 'stage', 'customPrompts')},
)

# Keys under the parents above that get no map row, each with its reason.
UNROWED = {
    'moods[].id': 'an ID',
    'moods[].updatedAt': 'a platform time stamp',
    'moods[].referenceImage': 'its stored form is unverified and the export does not write it',
    'artStyle.sprite.same_character_consistency': 'set in the platform',
    'artStyle.sprite.use_tag_style_prompts': 'set in the platform',
    'artStyle.background.style_reference_enabled': 'set in the platform',
    'artStyle.sprite.style_reference_enabled': 'set in the platform',
    'artStyle.vnScene.style_reference_enabled': 'set in the platform',
}

# Leaves the card builder writes by itself: neither of the skill's field tables names them.
BUILDER_LEAVES = ['stage.vnReferenceFraming', 'stage.phone.spriteFraming', 'stage.characters.<name>.scale',
                  'characters[].spriteSets[].expressionPrompts', 'author', 'characters[].cardId']

# The builder leaves that `scripts/build_world.py` writes for every world: words each Source cell must hold.
CARD_BUILDER_SOURCES = {
    'author': ('`scripts/build_world.py`', "the `author` of the world's `config.json`",
               'an authored overlay may not replace it'),
    'characters[].cardId': ('`scripts/build_world.py`', "the card's `id` in the world's `config.json`",
                            'audit-only, packaging strips it'),
}

# leaf: (category, a word its Source cell must hold)
MOOD_LEAVES = {
    'slot': ('Constructed', 'slot names'),
    'name': ('Constructed', 'convention'),
    'description': ('Derived', 'music reference'),
    'category': ('Constructed', 'export-time'),
    'characterRef': ('Structural', 'exported `characters[].name`'),
    'prompt': ('Derived', 'music reference'),
    'url': ('Constructed', 'builder-specified'),
}

# What the export skill's Moods section writes in code marks that is a value or a path, not a mood key.
MOOD_VALUES = {'moods', 'standard', 'ambient', 'character_theme', 'main_menu', 'segment_transition',
               'day_transition', '*_ambient', 'classroom_ambient', '../../docs/target-system.md'}


def map_rows(text):
    """The rows of the map's Ainime tables, the ones above "Multi-target readiness"."""
    ainime = text[:text.index('\n## Multi-target readiness')]
    found = []
    for line in ainime.splitlines():
        if line.startswith('| `'):
            field, category, source = [c.strip() for c in line.strip('|').split('|', 2)]
            found.append({'line': line, 'field': field.strip('`'), 'category': category, 'source': source})
    return found


def map_row(text, field):
    found = [r for r in map_rows(text) if r['field'] == field]
    assert len(found) == 1, 'expected one map row for %r, found %d' % (field, len(found))
    return found[0]


def check_map_coverage(skill, text):
    names = {n for r in rows(skill) for n in r['names'] if not n.startswith('"')}
    assert names == set(SKILL_LEAVES), sorted(names ^ set(SKILL_LEAVES))
    expected = sorted([leaf for leaves in SKILL_LEAVES.values() for leaf in leaves] + BUILDER_LEAVES)
    found = sorted(r['field'] for r in map_rows(text))
    assert found == expected, (sorted(set(expected) - set(found)), sorted(set(found) - set(expected)), found)
    for r in map_rows(text):
        assert r['category'] in ('Structural', 'Derived', 'Constructed'), r['line']
    preserved = [n for r in rows(skill) if PRESERVED in r['source'] for n in r['names']]
    for key in list(UNROWED) + preserved:
        for field in found:
            assert field != key, field
            # The stage keys that standard 13 sets have rows; the row "other `stage` keys" speaks for the rest.
            assert key == 'stage' or not field.startswith(key + '.'), field


def check_year_rows(life, text):
    """Each field of the entry shape has its own row, and the rules name the year contexts as compound."""
    shape = re.findall(r'^```json\n(.*?)^```', section(life, '## Life Stages (`yearContexts`, optional)'),
                       re.M | re.S)
    assert len(shape) == 1, 'expected one entry shape, found %d' % len(shape)
    fields = list(json.loads(shape[0]))
    assert sorted(fields) == sorted(YEAR_FIELDS), sorted(set(fields) ^ set(YEAR_FIELDS))
    for field in fields:
        r = map_row(text, 'yearContexts.<year>.' + field)
        assert r['category'] == 'Derived', r['line']
        assert '`project/direction.md`' in r['source'] and 'arc notes' in r['source'], r['line']
    rules = flat(section(text, '## Classification rules'))
    assert 'yearContexts' in rules.split('are classified at leaf-field granularity')[0]


def check_mood_leaves(skill, reference, text):
    entry = section(reference, '### Mood entry schema')
    theme = section(reference, '### Character theme moods (`category: "character_theme"`)')
    documented = set(re.findall(r'^\*\*`(\w+)`\*\*', entry + '\n' + theme, re.M))
    documented |= set(re.findall(r'`([^`]+)`', section(skill, '## Moods'))) - MOOD_VALUES
    keys = {'moods[].' + name for name in documented}
    accounted = {'moods[].' + leaf for leaf in MOOD_LEAVES} | {k for k in UNROWED if k.startswith('moods[].')}
    assert keys == accounted, sorted(keys ^ accounted)
    for leaf, (category, word) in MOOD_LEAVES.items():
        r = map_row(text, 'moods[].' + leaf)
        assert r['category'] == category and word in r['source'], r['line']
    rules = flat(section(text, '## Classification rules'))
    assert 'moods[]' in rules.split('are classified at leaf-field granularity')[0]
    for words in ('`moods[].id`', '`moods[].updatedAt`', '`moods[].referenceImage`', 'gets no row'):
        assert words in rules, words
    assert re.search(r'Platform-managed fields \([^)]*\bmusic\b', rules) is None


def check_map_values(text):
    lore = map_row(text, 'loreEntries[].availableFromDay')
    assert lore['category'] == 'Derived', lore['line']
    assert '`layer`' in lore['source'] and 'SKILL.md' in lore['source'], lore['line']
    appearance = map_row(text, 'characters[].appearance')
    assert 'verbatim' in appearance['source'] and 'condensed' not in appearance['source'], appearance['line']
    expressions = map_row(text, 'availableExpressions')['source']
    for words in ('expression tier', 'own list', 'Standard is the default', 'expression-standard.md',
                  'a world built from cards always has the Standard list'):
        assert words in expressions, (words, expressions)
    assert 'is not produced by the export' not in flat(text)
    assert 'exported as `loreEntries[]`' in flat(section(text, '## Location fields'))


def check_stage_keys(skill, reference, text):
    phase_map = section(reference, '## Phase → Field Mapping')
    documented = sorted(set(re.findall(r'\bstage(?:\.[A-Za-z]+)+', phase_map)))
    expected = sorted(leaf for leaves in SKILL_LEAVES.values() for leaf in leaves if leaf.startswith('stage.'))
    assert documented == expected, (documented, expected)
    for key in documented:
        row(skill, key)
        map_row(text, key)


# A full-body world's stage is generated and an authored one refused; another world may author these keys, unless it
# declares the stage floor, whose generated block an authored one may not replace.
STAGE_BUILDER = 'the builder of full-body worlds (`scripts/fullbody_build.py`)'
STAGE_AUTHORED = 'another world may set it in its `authored.json`, unless its `config.json` declares the stage floor'

# The two floor keys: optional, written by the card builder from the world's `config.json`.
FLOOR_KEYS = ('stage.floorOffset', 'stage.phone.floorOffset')
FLOOR_SOURCE = ('`scripts/build_world.py`', '`"stage": {"floor": N}`', "the world's `config.json`",
                'a world with no such block gets no generated floor keys',
                'a permitted `authored.json` stage is kept as written')
FLOOR_EXCEPTED = 'all but the three of standard 13 and the two floor keys'


def check_floor_keys(skill, text):
    for key in FLOOR_KEYS:
        field = row(skill, key)
        assert field['req'] == 'opt', field['line']
        assert '`"stage": {"floor": N}`' in field['source'], field['line']
        assert 'a world with no such block gets no generated floor keys' in field['source'], field['line']
        r = map_row(text, key)
        assert r['category'] == 'Constructed', r['line']
        for words in FLOOR_SOURCE:
            assert words in r['source'], (key, words, r['source'])
    assert FLOOR_EXCEPTED in row_holding(skill, 'other `stage` keys')['key']
    ui = [l for l in section(skill, '## UI tab (optional; formerly Theme)').splitlines()if l.startswith('- **Stage and text box**')]
    assert len(ui) == 1 and all('`%s`' % key in ui[0] for key in FLOOR_KEYS), ui
STAGE_SOURCES = {
    'stage.vnReferenceFraming': (
        'writes `full` by default',
        'or the value that `fullbody.stage.vnReferenceFraming` in the art settings gives'),
    'stage.phone.spriteFraming': (
        'writes `full` by default',
        'a `fullbody.stage.phone` in the art settings replaces the whole `phone` default',
        'the key then comes from that value and is absent when it holds none'),
    'stage.characters.<name>.scale': (
        'generates it', "from the character's `scale` record in the art settings"),
}


def check_stage_sources(text):
    for leaf, phrases in STAGE_SOURCES.items():
        source = map_row(text, leaf)['source']
        for words in (STAGE_BUILDER, STAGE_AUTHORED) + phrases:
            assert words in source, (leaf, words, source)
        assert 'only' not in source, source


def check_directive_row(text):
    """The daily directive follows the foundation document when that has its section, else it is built by hand."""
    headings = {field: heading for heading, field in export_diff.FOUNDATION_TEXT_FIELDS}
    assert headings.get('dailyPlannerDirective') == 'Daily Directive', headings
    r = map_row(text, 'dailyPlannerDirective')
    assert r['category'] == 'Structural', r['line']
    for words in ('`project/foundation.md` — Daily Directive section (verbatim) when the document has one',
                  'fallback: Constructed, builder-specified', 'top level of the world file'):
        assert words in r['source'], (words, r['source'])


class ReliabilityMap(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)

    def test_the_daily_directive_row_names_its_section_and_its_fallback(self):
        text = map_text()
        check_directive_row(text)
        line = map_row(text, 'dailyPlannerDirective')['line']
        former = '| `dailyPlannerDirective` | Constructed | builder-specified (top level of the world file) |'
        self.assert_fails(check_directive_row, changed(text, line, former))
        no_fallback = changed(line, '; fallback: Constructed, builder-specified', '')
        self.assert_fails(check_directive_row, changed(text, line, no_fallback))
        unread = [pair for pair in export_diff.FOUNDATION_TEXT_FIELDS if pair[1] != 'dailyPlannerDirective']
        with mock.patch.object(export_diff, 'FOUNDATION_TEXT_FIELDS', unread):
            self.assert_fails(check_directive_row, text)

    def test_every_field_the_skill_writes_has_one_leaf_row(self):
        check_map_coverage(skill_text(), map_text())

    def test_the_rows_outside_the_skills_tables_are_what_the_full_body_builder_writes(self):
        stage = fullbody_build.stage_for({}, [('Ann', {'scale': {'proposed': 1.0}})])
        written = set()
        for key, value in stage.items():
            if key == 'characters':
                written |= {'stage.characters.<name>.' + leaf for leaf in value['Ann']}
            elif isinstance(value, dict):
                written |= {'stage.%s.%s' % (key, leaf) for leaf in value}
            else:
                written.add('stage.' + key)
        tabled = {leaf for leaves in SKILL_LEAVES.values() for leaf in leaves}
        self.assertEqual(written - tabled, {leaf for leaf in BUILDER_LEAVES if leaf.startswith('stage.')})
        self.assertIn('"expressionPrompts": dict(prompts)', read('scripts', 'fullbody_build.py'))
        text = map_text()
        check_stage_sources(text)
        for leaf in [leaf for leaf in BUILDER_LEAVES if leaf not in CARD_BUILDER_SOURCES]:
            r = map_row(text, leaf)
            self.assertEqual(r['category'], 'Constructed', r['line'])
            self.assertIn('scripts/fullbody_build.py', r['source'])
            with self.assertRaises(AssertionError, msg=leaf):
                check_map_coverage(skill_text(), changed(text, r['line'] + '\n', ''))

    def test_the_author_and_card_id_rows_are_what_the_card_builder_writes(self):
        cfg = {'author': 'synthetic-author', 'games': {'g': {'worldName': 'W', 'main': []}},
               'cards': {'Ann.png': {'as': 'character', 'id': 'ann', 'name': 'Ann', 'role': 'r', 'color': '#336699'}}}
        with tempfile.TemporaryDirectory() as folder:  # an empty world folder of the test's own
            world = Path(folder)
            draft, _ = build_world.build(world, 'g', cfg, {'Ann.png': {'name': 'Ann', 'description': 'd'}}, [], [])
            packaged = world_release.select(world, draft, {}, None, None)
        self.assertEqual((draft['author'], packaged['author']), ('synthetic-author', 'synthetic-author'))
        self.assertEqual(draft['characters'][0]['cardId'], 'ann')
        self.assertNotIn('cardId', packaged['characters'][0])
        text = map_text()
        for leaf, phrases in CARD_BUILDER_SOURCES.items():
            r = map_row(text, leaf)
            self.assertEqual(r['category'], 'Constructed', r['line'])
            for words in phrases:
                self.assertIn(words, r['source'])
            with self.assertRaises(AssertionError, msg=leaf):
                check_map_coverage(skill_text(), changed(text, r['line'] + '\n', ''))

    def test_the_art_settings_override_the_stage_defaults_as_the_rows_say(self):
        default = fullbody_build.stage_for({}, [])
        self.assertEqual((default['vnReferenceFraming'], default['phone']), ('full', {'spriteFraming': 'full'}))
        given = fullbody_build.stage_for(
            {'fullbody': {'stage': {'vnReferenceFraming': 'thigh', 'phone': {}}}}, [])
        self.assertEqual((given['vnReferenceFraming'], given['phone']), ('thigh', {}))

    def test_a_copy_with_a_former_stage_source_fails(self):
        text = map_text()
        former = 'written only by the builder of full-body worlds (`scripts/fullbody_build.py`)'
        for leaf, source in (
                ('stage.vnReferenceFraming', former),
                ('stage.phone.spriteFraming', former),
                ('stage.characters.<name>.scale',
                 former + ", from the character's `scale` record in the art settings")):
            line = map_row(text, leaf)['line']
            now = map_row(text, leaf)['source']
            copies = {
                'the former wording': source,
                'no authored world': changed(now, '; ' + STAGE_AUTHORED, ''),
                'exclusive as well': now + '; it is written only by the builder',
            }
            for name, wrong in copies.items():
                copy = changed(text, line, '| `%s` | Constructed | %s |' % (leaf, wrong))
                check_map_coverage(skill_text(), copy)  # the row is still there: only its source is wrong
                with self.subTest(leaf + ': ' + name):
                    self.assert_fails(check_stage_sources, copy)

    def test_each_field_of_a_year_has_its_own_row(self):
        life, text = life_stages_text(), map_text()
        check_year_rows(life, text)
        longer = changed(life, '"next_year_preview": "..."', '"next_year_preview": "...",\n  "festival_notes": "..."')
        self.assert_fails(check_year_rows, longer, text)
        line = map_row(text, 'yearContexts.<year>.world_context')['line']
        for copy in (changed(text, line + '\n', ''),
                     changed(text, line, '| `yearContexts` | Derived | `project/direction.md` and story arc notes |\n'
                                         + line)):
            self.assert_fails(check_map_coverage, skill_text(), copy)

    def test_each_mood_leaf_has_its_category_and_source(self):
        check_mood_leaves(skill_text(), reference_text(), map_text())

    def test_the_lore_day_appearance_and_locations_are_classed(self):
        check_map_values(map_text())

    def test_each_stage_key_of_the_phase_map_has_both_rows(self):
        check_stage_keys(skill_text(), reference_text(), map_text())

    def test_the_floor_rows_say_what_the_card_builder_writes(self):
        self.assertIsNone(fullbody_build.stage_floor({}))
        self.assertIsNone(fullbody_build.with_floor(None, None))
        self.assertEqual(fullbody_build.with_floor(None, fullbody_build.stage_floor({'stage': {'floor': 2}})),
                         {'floorOffset': 2, 'phone': {'floorOffset': 2}})
        check_floor_keys(skill_text(), map_text())

    def test_a_copy_with_a_wrong_floor_row_fails(self):
        skill, text = skill_text(), map_text()
        floor = row(skill, 'stage.floorOffset')
        other = row_holding(skill, 'other `stage` keys')
        ui = [l for l in skill.splitlines() if l.startswith('- **Stage and text box**')][0]
        line = map_row(text, 'stage.phone.floorOffset')['line']
        copies = {
            'the keys marked required': (with_row(skill, 'stage.floorOffset', req='**req**'), text),
            'no source block': (changed(skill, floor['source'], 'builder-specified'), text),
            'other keys without the exception': (changed(skill, ' (%s)' % FLOOR_EXCEPTED, ''), text),
            'the three keys only': (changed(skill, ui, changed(ui, '`stage.phone.floorOffset`', 'the floor')), text),
            'no absent-block statement': (skill, changed(text, line, changed(
                line, 'a world with no such block gets no generated floor keys', 'every world gets them'))),
            'authored stage not kept': (skill, changed(text, line, changed(
                line, 'is kept as written', 'is replaced'))),
        }
        self.assertIn(FLOOR_EXCEPTED, other['key'])
        for name, copy in copies.items():
            with self.subTest(name):
                self.assert_fails(check_floor_keys, *copy)
        for leaf in STAGE_SOURCES:
            source = map_row(text, leaf)
            unexcepted = changed(text, source['line'], changed(
                source['line'], ', unless its `config.json` declares the stage floor', ''))
            with self.subTest('no floor exception: ' + leaf):
                self.assert_fails(check_stage_sources, unexcepted)

    def test_a_copy_with_a_wrong_row_set_fails(self):
        skill, text = skill_text(), map_text()

        def line(field):
            return map_row(text, field)['line']

        mood_lines = [line('moods[].' + leaf) for leaf in MOOD_LEAVES]
        one_mood_row = changed(text, mood_lines[0], '| `moods` | Constructed | builder-specified |')
        for other in mood_lines[1:]:
            one_mood_row = changed(one_mood_row, other + '\n', '')
        no_locations = text
        for field in SKILL_LEAVES['locations'] + [LOCATION_NAME_ROW] + LOCATION_EXTRA_ROWS:
            no_locations = changed(no_locations, line(field) + '\n', '')
        lore = line('loreEntries[].id')
        copies = {
            'no characterRef row': changed(text, line('moods[].characterRef') + '\n', ''),
            'no url row': changed(text, line('moods[].url') + '\n', ''),
            'one row for all moods': one_mood_row,
            'no locations rows': no_locations,
            'a parent row': changed(text, lore, '| `loreEntries` | Derived | concept notes |\n' + lore),
            'a doubled row': changed(text, lore, lore + '\n' + lore),
            'a platform-set row': changed(text, lore, '| `uiTheme` | Constructed | platform |\n' + lore),
        }
        for name, copy in copies.items():
            with self.subTest(name):
                self.assert_fails(check_map_coverage, skill, copy)
        new_row = row(skill, 'worldName')['line']
        self.assert_fails(check_map_coverage,
                          changed(skill, new_row, new_row + '\n| builder-specified | `worldMotto` | opt |'), text)

    def test_a_copy_with_a_wrong_class_fails(self):
        skill, reference, text = skill_text(), reference_text(), map_text()
        description = map_row(text, 'moods[].description')['line']
        self.assert_fails(check_mood_leaves, skill, reference,
                          changed(text, description, description.replace('| Derived |', '| Constructed |')))
        lore = map_row(text, 'loreEntries[].availableFromDay')['line']
        self.assert_fails(check_map_values, changed(text, lore, lore.replace('| Derived |', '| Structural |')))
        ref = map_row(text, 'moods[].characterRef')['line']
        self.assert_fails(check_mood_leaves, skill, reference, changed(
            text, ref, "| `moods[].characterRef` | Structural | the character note's file name, as `characters[].name`; "
                       'on `character_theme` entries only |'))
        expressions = map_row(text, 'availableExpressions')['line']
        self.assert_fails(check_map_values, changed(
            text, expressions, '| `availableExpressions` | Structural | `project/foundation.md` expression tier |'))
        self.assert_fails(check_map_values, changed(
            text, expressions, changed(expressions, 'a world built from cards always has the Standard list',
                                       'a world built from cards may replace it')))
        appearance = map_row(text, 'characters[].appearance')['line']
        self.assert_fails(check_map_values,
                          changed(text, appearance, appearance.replace('verbatim', 'verbatim or lightly condensed')))


if __name__ == '__main__':
    unittest.main()
