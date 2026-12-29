"""Tests that documents agree with each other and with the tools they describe.

Each check is a function of the text it reads, so a second test can hand it a
wrong wording and show that it fails. Where a rule has two sides, the check
reads both. The skill lint does not compare documents, so these are their
first checks.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

from audit_world import has_cjk, keyword_matches  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def flat(text):
    """Lower-case the text and join wrapped lines, so a phrase may wrap."""
    return re.sub(r'\s+', ' ', text).lower()


def section(text, heading):
    """The text under a heading line, to the next heading of that depth or less."""
    lines = text.splitlines()
    assert heading in lines, 'missing heading: ' + heading
    start = lines.index(heading) + 1
    depth = len(heading) - len(heading.lstrip('#'))
    body = []
    for line in lines[start:]:
        marks = len(line) - len(line.lstrip('#'))
        if 0 < marks <= depth and line[marks:marks + 1] == ' ':
            break
        body.append(line)
    return '\n'.join(body)


def the_line(text, start):
    found = [line for line in text.splitlines() if line.startswith(start)]
    assert len(found) == 1, f'expected one line that starts {start!r}: {found}'
    return found[0]


def sentences(text):
    return [s for line in text.splitlines()
            for s in re.split(r'(?<=[.!?])\s+', line.strip()) if s]


def rejects(check, *texts):
    with pytest.raises(AssertionError):
        check(*texts)


def check_notes(note_text):
    """Run check_notes.py on one synthetic note in a new temporary world."""
    with tempfile.TemporaryDirectory() as world:
        for folder in ('notes', 'project'):
            os.makedirs(os.path.join(world, folder))
        path = os.path.join(world, 'notes', 'Synthetic.md')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(note_text)
        return subprocess.run(
            [sys.executable, '-X', 'utf8',
             os.path.join(ROOT, 'scripts', 'check_notes.py'),
             '--world-root', world, path],
            capture_output=True, text=True, encoding='utf-8')


# -- 01-L806: an auto-fix needs exactly one match ---------------------------

def check_auto_fix_needs_one_match(creative_step):
    bullet = flat(the_line(section(creative_step, '## Revision step'),
                           '- For each finding whose **Class** is `auto-fix`'))
    assert re.search(r'replace it only when the \*\*quoted text\*\* occurs '
                     r'exactly once in the note', bullet)
    assert re.search(r'nowhere or more than once, return the finding as a '
                     r'question', bullet)


def test_an_auto_fix_needs_exactly_one_match():
    text = read('skills', 'creative-step.md')
    check_auto_fix_needs_one_match(text)
    rejects(check_auto_fix_needs_one_match,
            text.replace('occurs exactly once', 'occurs at least once'))
    rejects(check_auto_fix_needs_one_match,
            text.replace('nowhere or more than once', 'nowhere'))


# -- 01-L809: family context is a question to consider ----------------------

FAMILY_NEED = re.compile(r'\b(needs?|must|requires?|required|should|mandatory|'
                         r'at least)\b')


def check_family_is_a_prompt(relationships):
    kin = flat(the_line(relationships, '**1. Kin**'))
    assert re.search(r'for every character, consider what family context', kin)
    assert 'no family entry is not a fault' in kin


def check_family_is_not_a_need(text):
    needs = [s for s in sentences(text)
             if re.search(r'\b(family|kin)\b', s.lower())
             and FAMILY_NEED.search(s.lower())]
    assert not needs, needs


def test_family_context_is_a_prompt_and_no_character_file_demands_it():
    text = read('skills', 'worldbuilder-character', 'relationships.md')
    check_family_is_a_prompt(text)
    paths = glob.glob(os.path.join(ROOT, 'skills', 'worldbuilder-character',
                                   '*.md'))
    assert paths
    for path in paths:
        check_family_is_not_a_need(read(path))
    rejects(check_family_is_not_a_need,
            'Every character must have a Kin or Ghost entry.')
    rejects(check_family_is_a_prompt,
            text.replace('is not a fault', 'is a fault'))


def test_a_character_with_no_family_entry_passes_the_note_checker():
    """A guard: the script never checked for family."""
    note = ('---\ntype: character\ntitle: Synthetic\n'
            'description: "A synthetic character."\n---\n\n'
            '## Design Notes\n\nNotes.\n\n## Background\n\n- Grew up here.\n\n'
            '## Body\n\n- Tall.\n\n## Soul\n\n- Kind.\n\n'
            '## Relationships\n\n- **Bob:** Argues with him about money.\n\n'
            '## Story Seeds\n\n**Introduction** — The yard before dawn.\n'
            'The player sees them running.\n')
    run = check_notes(note)
    assert run.returncode == 0, run.stdout + run.stderr
    assert '1 note(s) checked, 0 failure(s)' in run.stdout


# -- 01-L810: the critic loads the slop reference ---------------------------

def check_slop_opening(review_skill, slop):
    assert 'docs/slop-phrases.md' in section(review_skill, '### Phase 2: Review')
    opening = flat(slop.split('\n## ', 1)[0])
    assert not re.search(r'(do|does) not load|never loads?|not loaded', opening)
    assert 'the critic loads it at the review step' in opening
    assert 'not an instruction for writing notes' in opening
    assert 'world notes of every type' in opening
    assert 'character note' not in opening


def test_the_slop_reference_agrees_that_the_critic_loads_it():
    review = read('skills', 'worldbuilder-review', 'SKILL.md')
    slop = read('docs', 'slop-phrases.md')
    check_slop_opening(review, slop)
    rejects(check_slop_opening, review,
            slop.replace('The critic loads it at the review step.',
                         'Agents never load it.'))
    rejects(check_slop_opening, review,
            slop.replace('world notes', 'character notes'))


# -- 01-L811: every pointer to CONTEXT.md resolves --------------------------

def context_pointers():
    for path in glob.glob(os.path.join(ROOT, 'skills', '**', '*.md'),
                          recursive=True):
        for pointer in re.findall(r'`((?:\.\./)*CONTEXT\.md)`', read(path)):
            yield path, pointer


def check_pointers_resolve(pointers):
    pointers = list(pointers)
    assert pointers, 'no pointer to CONTEXT.md was found'
    broken = [(os.path.relpath(path, ROOT), pointer)
              for path, pointer in pointers
              if not os.path.isfile(os.path.join(os.path.dirname(path),
                                                 *pointer.split('/')))]
    assert not broken, broken


def test_every_relative_pointer_to_context_resolves():
    check_pointers_resolve(context_pointers())
    skill = os.path.join(ROOT, 'skills', 'worldbuilder-character', 'SKILL.md')
    rejects(check_pointers_resolve, [(skill, 'CONTEXT.md')])
    rejects(check_pointers_resolve, [])


# -- 01-L813: the intimate examples hold no em-dash -------------------------

def check_intimate_examples(reference):
    assert '*Example entries:*' in reference
    block = reference.split('*Example entries:*', 1)[1].split('\n---', 1)[0]
    examples = [line for line in block.splitlines() if line.startswith('- ')]
    assert len(examples) >= 2
    for line in examples:
        # The em-dash and the two ways of writing around it.
        assert not re.search('\N{EM DASH}|\N{EN DASH}| -{1,2} ', line[2:]), line
        # One prose sentence in the When/Behavior/Because form.
        assert len(sentences(line[2:])) == 1, line
        assert re.match(r'- when .*, .*\bbecause\b', line.lower()), line


def test_the_intimate_examples_hold_no_em_dash():
    text = read('skills', 'worldbuilder-character', 'intimate.md')
    check_intimate_examples(text)
    rejects(check_intimate_examples,
            text.replace(', because ', ' \N{EM DASH} because ', 1))
    rejects(check_intimate_examples,
            text.replace(', because ', '. That is because ', 1))


# -- 01-L814: the alias examples agree with the matcher ---------------------

CLAIM = re.compile(r'"([^"]+)" (does not match|does not fire on|'
                   r'also matches inside|matches inside|matches|fires on|on|in)'
                   r' "([^"]+)"(?: or "([^"]+)")?')


def match_claims(text):
    """(alias, text, the document says it matches) for each example."""
    for found in CLAIM.finditer(text):
        alias, verb = found.group(1).rstrip('.,'), found.group(2)
        for other in found.group(3, 4):
            if other:
                yield alias, other.rstrip('.,'), not verb.startswith('does not')


def check_alias_examples(format_text):
    writing = section(format_text, '## Alias writing')
    claims = list(match_claims(writing))
    for alias, text, said in claims:
        assert keyword_matches(alias, text) is said, (alias, text, said)
    # Each side of the rule has an example, so nothing passes by being absent.
    assert any(not said for _, _, said in claims), 'no example that fails'
    assert any(said and not has_cjk(alias) for alias, _, said in claims), \
        'no example of an unrelated use of a whole word'
    inside = [(a, t) for a, t, said in claims
              if said and has_cjk(a) and a in t and a != t]
    assert inside, 'no Japanese, Chinese or Korean example inside a longer run'
    assert 'matching is by whole word' in flat(writing)
    assert 'exact-string' not in flat(writing)


def test_the_alias_examples_agree_with_the_matcher():
    text = read('skills', 'worldbuilder-concept', 'note-format.md')
    check_alias_examples(text)
    rejects(check_alias_examples, text.replace(
        '"well" in "all is well"', '"inn" fires on "innocent"'))
    rejects(check_alias_examples, text.replace(
        '"mill" does not match', '"mill" matches'))


# -- 01-L815: the trigger-context property is gone --------------------------

BASES = ('skills', 'worldbuilder-setup', 'worldvault', '_bases')


def concept_properties(context):
    """The properties that the Properties section marks for the concept type."""
    marked = set()
    for name, types in re.findall(r'^- `([\w-]+)`(?:, `[\w-]+`)* \(([^)]*)\)',
                                  section(context, '## Properties'), re.M):
        if 'concept' in [part.strip() for part in types.split(',')]:
            marked.add(name)
    return marked


def test_trigger_context_stands_nowhere():
    paths = [os.path.join(ROOT, 'defaults', 'types.json'),
             os.path.join(ROOT, 'CONTEXT.md')]
    paths += glob.glob(os.path.join(ROOT, *BASES, '*.base'))
    paths += glob.glob(os.path.join(ROOT, 'skills', '**', '*.md'),
                       recursive=True)
    assert any(path.endswith('concepts.base') for path in paths)
    holders = [os.path.relpath(path, ROOT) for path in paths
               if 'trigger-context' in read(path)]
    assert not holders, holders


def test_the_concept_fields_are_the_properties_marked_for_concept():
    """A guard: the two lists agreed before the removal too."""
    fields = json.loads(read('defaults', 'types.json'))
    fields = set(fields['types']['concept']['fields'])
    marked = concept_properties(read('CONTEXT.md'))
    assert marked
    assert fields - {'aliases'} == marked - {'aliases'}


def test_a_note_that_still_carries_trigger_context_passes_the_note_checker():
    """A guard: the script never read the property."""
    note = ('---\ntype: concept\nlayer: surface\naliases: [the mill]\n'
            'description: "A synthetic mill."\ntrigger-context: "Harvest."\n'
            '---\n\n## Design Notes\n\nNotes.\n\n## Lore\n\nFacts.\n')
    run = check_notes(note)
    assert run.returncode == 0, run.stdout + run.stderr
    assert '1 note(s) checked, 0 failure(s)' in run.stdout


# -- 01-L816: a filled keywords list replaces the derivation ----------------

def export_sources(export_skill):
    """The sources the export skill derives a lore entry's keywords from."""
    paragraph = the_line(export_skill, '**Keywords** —')
    found = re.search(r"Derive from the note's `(\w+)` frontmatter and any "
                      r'key terms in the note (\w+)', paragraph)
    assert found, 'the export skill no longer names its two sources'
    return f'`{found.group(1)}`', f'note {found.group(2)}'


def check_keywords_precedence(format_text, context, export_skill):
    aliases_source, body_source = export_sources(export_skill)
    deriving = [p for p in re.split(r'\n\s*\n', format_text)
                if re.search(r'derives? keyword triggers|keyword triggers are '
                             r'derived', flat(p))]
    assert len(deriving) >= 2, deriving
    for paragraph in map(flat, deriving):
        assert 'no filled `keywords` list' in paragraph, paragraph
        assert aliases_source in paragraph and body_source in paragraph, paragraph
        assert '`../../context.md`, properties' in paragraph, paragraph
    properties = section(context, '## Properties')
    keywords = flat(the_line(properties, '- `keywords`'))
    assert 'in place of' in keywords
    assert aliases_source in keywords and body_source in keywords
    aliases = flat(the_line(properties, '- `aliases`'))
    assert 'filled `keywords` list' in aliases


def test_a_filled_keywords_list_replaces_the_derivation():
    texts = (read('skills', 'worldbuilder-concept', 'note-format.md'),
             read('CONTEXT.md'),
             read('skills', 'worldbuilder-ainime-export', 'SKILL.md'))
    check_keywords_precedence(*texts)
    format_text, context, export_skill = texts
    rejects(check_keywords_precedence, format_text.replace(
        'no filled `keywords` list', 'a filled `keywords` list', 1),
        context, export_skill)
    rejects(check_keywords_precedence, format_text,
            context.replace('in place of', 'on top of'), export_skill)


# -- 01-L817: a changed mood counts only when it changes what people do -----

def check_tone_needs_an_effect(format_text):
    toned = [flat(s) for s in sentences(format_text)
             if re.search(r'\b(tone|mood|atmosphere)\b', s.lower())]
    assert toned, 'no sentence speaks of a change of tone'
    for sentence in toned:
        assert re.search(r'changes what people there do|'
                         r'change in tone alone is not enough|'
                         r'mood with nothing that people do because of it',
                         sentence), sentence
    required = flat(the_line(format_text, '1. **A scene-logic axis'))
    assert 'change in tone that changes what people there do' in required
    assert 'change in tone alone is not enough' in required
    checks = section(format_text, '### Checks')
    assert 'changes what people there do' in flat(
        the_line(checks, '- Required entry present or waived'))
    assert 'mood with nothing that people do because of it' in flat(
        the_line(checks, '- Push-back test'))
    test = flat(format_text.split('**The push-back test.**', 1)[1]
                .split('\n---', 1)[0])
    assert 'fails: "at night the market feels tense."' in test
    assert ('passes: "at night the market feels tense, and sellers stop '
            'haggling with strangers."') in test


def test_a_change_of_tone_counts_only_with_an_effect():
    text = read('skills', 'worldbuilder-location', 'note-format.md')
    check_tone_needs_an_effect(text)
    rejects(check_tone_needs_an_effect, text + '\nA change of tone is enough.\n')
    rejects(check_tone_needs_an_effect, text.replace(
        'change in tone that changes what people there do',
        'change in tone'))


# -- 01-L822: the target-system document names real sources -----------------

def skill_names(text):
    return set(re.findall(r'\bworldbuilder-[a-z]+(?:-[a-z]+)*', text))


def table_row(text, heading, field):
    return the_line(section(text, heading), f'| `{field}` |')


def phase_block(target):
    """The entries of the phase map block: a source line and what follows it."""
    mapping = section(target, '## Phase → Field Mapping')
    block = mapping.split('\n```\n', 2)
    assert len(block) >= 2, 'the phase map has no block'
    entries = []
    for line in block[1].splitlines():
        if not line.strip():
            continue
        if line[0].isspace():
            assert entries, line
            entries[-1] += '\n' + line
        else:
            entries.append(line)
    assert entries
    return entries


def check_target_sources(target, calendar_reference):
    named = skill_names(target)
    assert named
    missing = sorted(n for n in named
                     if not os.path.isfile(os.path.join(ROOT, 'skills', n,
                                                        'SKILL.md')))
    assert not missing, missing
    rows = [table_row(target, heading, 'storyTriggers')
            for heading in ('## Adventure Tab', '## Calendar Tab')]
    for row in rows:
        assert skill_names(row) == {'worldbuilder-story',
                                    'worldbuilder-event'}, row
    assert ('Derive weather descriptions from `project/foundation.md`'
            in calendar_reference)
    pools = table_row(target, '## Calendar Tab', 'calendarConfig.weatherPools')
    assert 'foundation.md' in pools and 'event' not in pools.lower(), pools
    assert 'worldbuilder-ainime-export/calendar.md' in pools, pools
    holders = [e for e in phase_block(target) if 'weatherPools' in e]
    assert len(holders) == 1, holders
    assert holders[0].startswith('project/foundation.md'), holders


def test_the_target_system_names_real_sources():
    texts = (read('docs', 'target-system.md'),
             read('skills', 'worldbuilder-ainime-export', 'calendar.md'))
    check_target_sources(*texts)
    target, calendar = texts
    rejects(check_target_sources, target.replace(
        'worldbuilder-event', 'worldbuilder-calendar'), calendar)
    rejects(check_target_sources, target.replace(
        '`worldbuilder-event` (event notes)',
        '`worldbuilder-concept` (event notes)', 1), calendar)
    rejects(check_target_sources, target.replace(
        'notes/ (event)         → ',
        'notes/ (event)         → calendarConfig.weatherPools, '), calendar)


# -- 01-L823 and 01-L827: the extraction standard and the ingestion skill ---

def check_sheet_names(standard, ingestion):
    assert 'with no date prefix' in ingestion
    bullet = flat(the_line(standard, '- The reference sheets:'))
    assert "do not follow the ingestion skill's naming rule" in bullet
    assert not re.search(r'date[- ]prefix|dated (default|name)',
                         flat(standard))


def depth_levels(ingestion):
    levels = {name.lower() for name in re.findall(
        r'^- \*\*([^*]+)\*\*', section(ingestion, '### Extraction depth'),
        re.M)}
    assert 'full' in levels and len(levels) > 1, levels
    return levels


def check_reduced_depth_levels(standard, ingestion):
    paragraph = flat(the_line(standard, '**The sweep is complete.**'))
    found = re.search(r'`worldbuilder-source-ingestion`(.*?)do not apply',
                      paragraph)
    assert found, paragraph
    named = {part.strip() for part in
             re.split(r'[(),]|\band\b', found.group(1)) if part.strip()}
    assert named == depth_levels(ingestion) - {'full'}, named


def test_the_standard_does_not_call_the_ingestion_names_date_prefixed():
    standard = read('skills', 'source-extraction-standard.md')
    ingestion = read('skills', 'worldbuilder-source-ingestion', 'SKILL.md')
    check_sheet_names(standard, ingestion)
    rejects(check_sheet_names, standard.replace(
        "naming rule.", "naming rule, a date prefix."), ingestion)


def test_the_standard_names_the_depth_levels_of_the_ingestion_skill():
    standard = read('skills', 'source-extraction-standard.md')
    ingestion = read('skills', 'worldbuilder-source-ingestion', 'SKILL.md')
    check_reduced_depth_levels(standard, ingestion)
    rejects(check_reduced_depth_levels, standard.replace(
        'Structural and Broad strokes', 'selective and Broad strokes'),
        ingestion)
    rejects(check_reduced_depth_levels, standard.replace(
        'Structural and Broad strokes', 'Full, Structural and Broad strokes'),
        ingestion)


# -- 01-L824: the named file states the token targets -----------------------

def named_files(text):
    """The skill files that a sentence names, as texts by path."""
    return re.findall(r'`(worldbuilder-[\w-]+/[\w-]+\.md)`', text)


def check_token_targets(target, files):
    pointers = [s for s in sentences(target) if 'token target' in s.lower()]
    assert pointers, 'no sentence points at the token targets'
    for sentence in pointers:
        names = named_files(sentence)
        assert names, sentence
        for name in names:
            assert re.search(r'\b\d+ tokens\b', files(name)), name


def skill_file(name):
    return read('skills', *name.split('/'))


def test_the_token_target_pointer_names_a_file_that_states_them():
    target = read('docs', 'target-system.md')
    check_token_targets(target, skill_file)
    rejects(check_token_targets, target.replace(
        'token targets are in the pre-flight check of '
        '`worldbuilder-ainime-export/export-procedure.md`',
        'token targets are in '
        '`worldbuilder-ainime-export/card-assembly.md`'), skill_file)


# -- 01-L825: the lore day paragraph points at the export's rule ------------

def check_lore_day_pointer(target, files):
    paragraph = the_line(target, '**`availableFromDay`** —')
    names = named_files(paragraph)
    rule = 'worldbuilder-ainime-export/SKILL.md'
    preflight = 'worldbuilder-ainime-export/export-procedure.md'
    assert rule in names and preflight in names, paragraph
    assert re.search(r'^\*\*`availableFromDay`\*\* — .*`layer`', files(rule),
                     re.M)
    assert re.search(r'^- \[ \] `availableFromDay` is set', files(preflight),
                     re.M)


def test_the_lore_day_paragraph_points_at_the_export_rule():
    target = read('docs', 'target-system.md')
    check_lore_day_pointer(target, skill_file)
    rejects(check_lore_day_pointer, target.replace(
        'worldbuilder-ainime-export/export-procedure.md',
        'worldbuilder-ainime-export/calendar.md'), skill_file)


# -- 01-L826: the phase map agrees with the export skill's Field Map --------

# What a source cell of the Field Map holds -> what the opening must name.
SOURCE_KINDS = (
    ('project/foundation.md', 'foundation document'),
    ('project/direction.md', 'direction document'),
    ('project/plan.md', 'cast plan'),
    ('notes', 'notes in `notes/`'),
    ('standards.md', 'export standards'),
    ('builder-specified', 'builder specifies'),
    ('preserved on re-export', 'preserved on re-export'),
)


def field_map(export_skill):
    """(source cell, top-level keys) for each row of the Field Map."""
    rows = []
    for line in section(export_skill, '## Field Map').splitlines():
        cells = [cell.strip() for cell in line.split('|')[1:-1]]
        if len(cells) != 3 or cells[0] == 'Source' or set(cells[0]) <= {'-'}:
            continue
        # A name in parentheses is a part of the field before it.
        fields = re.sub(r'\([^)]*\)', '', cells[1])
        keys = [re.split(r'[.\[]', name)[0]
                for name in re.findall(r'`([^`]+)`', fields)]
        assert keys, line
        rows.append((cells[0], keys))
    assert rows
    return rows


def check_phase_map(target, export_skill):
    mapping = section(target, '## Phase → Field Mapping')
    opening = flat(mapping.split('\n### ', 1)[0])
    entries = phase_block(target)
    block = '\n'.join(entries)

    for source, keys in field_map(export_skill):
        kinds = [phrase for mark, phrase in SOURCE_KINDS if mark in source]
        assert kinds, f'a kind of source this check does not know: {source}'
        for phrase in kinds:
            assert phrase in opening, (source, phrase)
        if 'project/' in source or 'notes' in source:
            for key in keys:
                assert re.search(rf'\b{key}\b', block), (source, key)
    # `type` of a character comes from the cast plan, not from a note.
    assert 'cast plan' in opening and 'character field table' in opening
    assert 'field map' in opening
    assert not re.search(r'\b(all|every|most)\b[^.]*\bfields?\b[^.]*wide-phase',
                         opening), opening

    directive = [e for e in entries if 'dailyPlannerDirective' in e]
    assert len(directive) == 1, directive
    assert directive[0].startswith('project/foundation.md'), directive
    assert 'Daily Directive' in directive[0], directive


def test_the_phase_map_agrees_with_the_export_field_map():
    target = read('docs', 'target-system.md')
    export = read('skills', 'worldbuilder-ainime-export', 'SKILL.md')
    check_phase_map(target, export)
    rejects(check_phase_map, target.replace('yearContexts', 'lifeStages'),
            export)
    rejects(check_phase_map, target.replace('notes/ (location)      → locations',
                                            'notes/ (location)      → places'),
            export)
    rejects(check_phase_map, target.replace('the direction document, ', ''),
            export)
    rejects(check_phase_map, target.replace('dailyPlannerDirective;',
                                            'the directive;'), export)


# -- 01-L801 and 01-L805: the README's story scopes -------------------------

def scope_words(listed):
    return set(re.split(r',\s*(?:or\s+)?|\s+or\s+', listed.strip()))


def check_story_scopes(readme, context):
    line = the_line(section(context, '## Properties'), '- `scope`')
    scopes = scope_words(line.split('— ', 1)[1].rstrip('.'))
    assert len(scopes) == 3, scopes
    story = the_line(readme, '- **Story note**')
    found = re.search(r'\(([^)]*?) scope\)', story)
    assert found, story
    assert scope_words(found.group(1)) == scopes, story


def test_the_readme_gives_the_story_scopes_of_context():
    readme, context = read('README.md'), read('CONTEXT.md')
    check_story_scopes(readme, context)
    rejects(check_story_scopes, readme.replace(
        'arc, intention or introduction', 'arc or intention'), context)


# -- 01-L802 and 01-L803: the files that setup copies -----------------------

VAULT = ('skills', 'worldbuilder-setup', 'worldvault')
TEMPLATER = VAULT + ('.obsidian', 'plugins', 'templater-obsidian',
                     'manifest.json')


def check_obsidian_version(home, setup_skill, manifest):
    oldest = json.loads(manifest)['minAppVersion']
    for text in (home, setup_skill):
        versions = re.findall(r'Obsidian (\d+(?:\.\d+)+)\+', text)
        assert versions and set(versions) == {oldest}, (versions, oldest)


def test_the_dashboard_names_the_oldest_obsidian_version():
    home = read(*VAULT, 'Home.md')
    skill = read('skills', 'worldbuilder-setup', 'SKILL.md')
    manifest = read(*TEMPLATER)
    check_obsidian_version(home, skill, manifest)
    rejects(check_obsidian_version, home.replace('1.12.2', '1.12'), skill,
            manifest)


def check_sync_off(setup_skill, core_plugins):
    assert 'No Obsidian Sync configuration' in setup_skill
    assert json.loads(core_plugins)['sync'] is False


def test_setup_does_not_turn_sync_on():
    skill = read('skills', 'worldbuilder-setup', 'SKILL.md')
    plugins = read(*VAULT, '.obsidian', 'core-plugins.json')
    check_sync_off(skill, plugins)
    rejects(check_sync_off, skill,
            plugins.replace('"sync": false', '"sync": true'))
