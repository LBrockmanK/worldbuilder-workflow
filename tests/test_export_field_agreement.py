"""The export instructions agree with each other and with the tools.

The export skill's two field tables and field texts, the pre-flight check of the export procedure, the field
reference and the trigger examples must say the same thing about each field. Every check reads the shipped files
and asserts that the two sides agree; beside it stands a case that puts the old conflict back into a copy of the
text and expects the check to fail. Expected values are constants here.
"""
import json
import os
import re
import unittest

import fixture
from fixture import SEGMENTS, clean_world_json

import audit_world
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
    ('storyTriggers[]', 'a world with festival or observance events', STORY,
     'All festival and observance events have `storyTriggers` entries'),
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


def control_world():
    world = clean_world_json()
    world['stage'] = {'mode': 'stage', 'spriteFraming': 'full', 'spriteShape': 'tall'}
    world['locations'] = {seg: [] for seg in SEGMENTS}
    return world


def gate_refuses(world):
    checks = audit_world.script_checks(world, {'segments': SEGMENTS})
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


class TriggerExamples(unittest.TestCase):
    def test_every_trigger_example_passes_the_calendar_check(self):
        for text, number in ((skill_text(), 1), (calendar_text(), 1), (reference_text(), 2)):
            examples = trigger_examples(text)
            self.assertEqual(len(examples), number)
            for example in examples:
                self.assertEqual(calendar_lines(example), [], example['name'])

    def test_a_yearly_example_without_recurring_fails(self):
        example = trigger_examples(skill_text())[0]
        del example['recurring']
        lines = calendar_lines(example)
        self.assertTrue(any('"recurring" is None but "recurrence" is \'yearly\'' in l for l in lines), lines)

    def test_the_skill_and_the_reference_state_the_recurring_rule(self):
        self.assertIn('writes `recurring` as true for `yearly`', flat(skill_text()))
        rows_ = [l for l in reference_text().splitlines() if l.startswith('| `recurring` |')]
        self.assertEqual(len(rows_), 1)
        self.assertIn('as true for `yearly`', rows_[0])


# --- introduction timing, role, appearance, characterRef ------------------------------------------------------

def check_introduction_timing(skill, procedure):
    text = flat(section(skill, '## Available Day Assignment'))
    assert "can occur on or after the character's `availableFromDay`" in text
    assert 'before their `availableFromDay`' not in text
    demanding_line(procedure, CHARACTERS, ['introduction scenario is plausible on or after'])


def check_role(skill):
    text = paragraph(section(skill, '## Character Export'), '**`role`**')
    assert "`role` names every occupation the character's sheet lists, in the sheet's words" in text
    assert 'source-extraction-standard.md' in text
    assert 'derived-output check' in text


def check_appearance(skill):
    text = paragraph(section(skill, '## Character Export'), '**`appearance`**')
    assert 'word for word' in text and 'every world' in text
    assert 'condensed' not in text


def check_character_ref(skill, reference):
    moods = section(reference, '### Character theme moods (`category: "character_theme"`)')
    note = paragraph(moods, '**`characterRef`**')
    assert "character's `name`" in note
    assert 'UUID of the character entry' not in note
    for value in re.findall(r'"characterRef": "([^"]*)"', reference):
        assert 'uuid' not in value, value
    assert "`characterRef` to the character's name" in flat(section(skill, '## Moods'))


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
    assert '`' not in text, 'the scope sentence lists fields'


class OtherPassages(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)

    def test_no_document_names_influence_bands(self):
        texts = documents()
        self.assertGreater(len(texts), 20)
        check_no_influence_bands(texts)
        self.assert_fails(check_no_influence_bands, [('copy', 'and all six influence bands are present in it')])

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


if __name__ == '__main__':
    unittest.main()
