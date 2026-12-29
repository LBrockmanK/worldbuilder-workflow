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
import sys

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


def changed(text, old, new, count=-1):
    """A wrong wording of a text; fails clearly when there is nothing to change."""
    assert old in text, f'cannot build the wrong wording: no {old!r}'
    return text.replace(old, new, count)


def paragraph(text, start):
    found = [p for p in re.split(r'\n\s*\n', text) if p.startswith(start)]
    assert len(found) == 1, f'expected one paragraph that starts {start!r}'
    return found[0]


def list_entries(text):
    """The bullets of a list, each with its wrapped lines joined."""
    entries, open_entry = [], False
    for line in text.splitlines():
        if line.startswith('- '):
            entries.append(line)
            open_entry = True
        elif line.strip() and open_entry:
            entries[-1] += ' ' + line.strip()
        else:
            open_entry = False
    return entries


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
            changed(text, 'occurs exactly once', 'occurs at least once'))
    rejects(check_auto_fix_needs_one_match,
            changed(text, 'nowhere or more than once', 'nowhere'))


def check_summary_defers(summary_line):
    """A summary of the auto-fix step cites the rule and adds no condition."""
    line = flat(summary_line)
    assert '`../creative-step.md`, revision step' in line, line
    assert not re.search(r'without asking|exactly as written|\bevery\b|\beach\b',
                         line.split('orchestrator')[0]), line


def test_the_auto_fix_summaries_defer_to_the_revision_step():
    review = section(read('skills', 'worldbuilder-review', 'SKILL.md'),
                     '## Using the report')
    check_summary_defers(the_line(review, 'The critic does not resolve'))
    workflow = section(read('skills', 'worldbuilder-character',
                            'automated-workflow.md'),
                       '### Creative revision step')
    check_summary_defers(the_line(workflow, '1. Applies'))


# -- 01-L809: family context is a question to consider ----------------------

FAMILY_NEED = re.compile(r'\b(needs?|must|requires?|required|should|mandatory|'
                         r'at least)\b')


def check_family_is_a_prompt(relationships):
    kin = flat(the_line(relationships, '**1. Kin**'))
    assert re.search(r'for every character, consider what family context', kin)
    assert 'no family entry is not a fault' in kin


# A statement that something is not needed is no demand for it.
NOT_NEEDED = re.compile(r'\b(not|never) (required|needed|mandatory|a requirement)\b|'
                        r'\b(does|do) not (need|require)s?\b|\bneed not\b|'
                        r'\bno need\b')


def unwrapped(text):
    """The text with each wrapped paragraph or list entry on one line."""
    lines = []
    for line in map(str.strip, text.splitlines()):
        starts = re.match(r'[#|>]|[-*] |\d+\. |\*\*', line)
        if line and not starts and lines and lines[-1][:1] not in ('', '#', '|'):
            lines[-1] += ' ' + line
        else:
            lines.append(line)
    return '\n'.join(lines)


def check_family_is_not_a_need(text):
    needs = [s for s in sentences(unwrapped(text))
             if re.search(r'\b(family|kin)\b', s.lower())
             and FAMILY_NEED.search(NOT_NEEDED.sub('', s.lower()))]
    assert not needs, needs


def test_family_context_is_a_prompt_and_no_character_file_demands_it():
    text = read('skills', 'worldbuilder-character', 'relationships.md')
    check_family_is_a_prompt(text)
    paths = glob.glob(os.path.join(ROOT, 'skills', 'worldbuilder-character',
                                   '*.md'))
    assert paths
    for path in paths:
        check_family_is_not_a_need(read(path))
    check_family_is_not_a_need('Family context is not required.')
    rejects(check_family_is_not_a_need,
            'Every character must have a Kin or Ghost entry.')
    rejects(check_family_is_not_a_need,
            'Every character needs\nfamily context.')
    rejects(check_family_is_a_prompt,
            changed(text, 'is not a fault', 'is a fault'))


# -- 01-L810: the critic loads the slop reference ---------------------------

NEGATION = re.compile(r"\b(never|not|no)\b|n't\b")


def check_slop_opening(review_skill, slop):
    phase = section(review_skill, '### Phase 2: Review')
    named = [s.lower() for s in sentences(phase) if 'docs/slop-phrases.md' in s]
    assert named, 'Phase 2 does not name the file'
    for sentence in named:
        assert re.search(r'\b(check|load|read)s?\b', sentence), sentence
        assert not NEGATION.search(sentence), sentence
    opening = flat(slop.split('\n## ', 1)[0])
    assert not re.search(r'(do|does) not load|never loads?|not loaded', opening)
    assert any('critic' in s and re.search(r'\bload(s|ed)?\b', s)
               and not NEGATION.search(s) for s in sentences(opening)), opening
    assert 'not an instruction for writing notes' in opening
    assert 'world notes of every type' in opening
    assert 'character note' not in opening


def test_the_slop_reference_agrees_that_the_critic_loads_it():
    review = read('skills', 'worldbuilder-review', 'SKILL.md')
    slop = read('docs', 'slop-phrases.md')
    check_slop_opening(review, slop)
    loads = 'The critic loads it at the review step.'
    check_slop_opening(review, changed(
        slop, loads, 'At review, the critic loads the checklist.'))
    rejects(check_slop_opening, review,
            changed(slop, loads, 'Agents never load it.'))
    rejects(check_slop_opening, review,
            changed(slop, 'world notes', 'character notes'))
    rejects(check_slop_opening, changed(
        review, 'Also check against `docs/slop-phrases.md`',
        'Never load `docs/slop-phrases.md`'), slop)


# -- 01-L811: every pointer to CONTEXT.md resolves --------------------------

def pointers_in(text):
    """Paths to CONTEXT.md in backticks or as the target of a Markdown link."""
    path = r'((?:\.{1,2}/)*CONTEXT\.md)'
    return (re.findall('`' + path + '`', text)
            + re.findall(r'\]\(' + path + r'(?:#[^)]*)?\)', text))


def context_pointers():
    for path in glob.glob(os.path.join(ROOT, 'skills', '**', '*.md'),
                          recursive=True):
        for pointer in pointers_in(read(path)):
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
    for text in ('`./CONTEXT.md`', '[context](../CONTEXT.md)'):
        found = pointers_in(text)
        assert len(found) == 1, text
        rejects(check_pointers_resolve, [(skill, found[0])])
    rejects(check_pointers_resolve, [])


# -- 01-L813: the intimate examples hold no em-dash -------------------------

def check_intimate_examples(reference):
    assert '*Example entries:*' in reference
    block = reference.split('*Example entries:*', 1)[1].split('\n---', 1)[0]
    examples = list_entries(block)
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
            changed(text, ', because ', ' \N{EM DASH} because ', 1))
    rejects(check_intimate_examples,
            changed(text, ', because ', '. That is because ', 1))
    rejects(check_intimate_examples,
            changed(text, ' and being met', '\n  \N{EM DASH} and being met', 1))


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
    # In the two bullets that make claims, every quoted word belongs to a claim
    # the parser reads, or to the list of aliases the bullet recommends.
    for start in ('- **Plural and possessive forms:**', '- **Specificity:**'):
        rest = CLAIM.sub('', the_line(writing, start))
        rest = re.sub(r'Prefer [^:"]*:(?: "[^"]+")+', '', rest)
        assert '"' not in rest, f'an example the check cannot read: {rest}'
    failing = [t for _, t, said in claims if not said]
    assert any(t.endswith("'s") for t in failing), 'no possessive example'
    assert any(re.search(r"[^']s$", t) for t in failing), 'no plural example'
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
    rejects(check_alias_examples, changed(
        text, '"well" in "all is well"', '"inn" fires on "innocent"'))
    rejects(check_alias_examples, changed(
        text, '"mill" does not match', '"mill" matches'))
    rejects(check_alias_examples, changed(
        text, 'does not match "mill\'s" or "mills."',
        'does not match "mill\'s" but matches "mills."'))
    rejects(check_alias_examples, changed(
        text, '"well" in "all is well"',
        '"well" in "all is well" and "inn" triggers on "innocent"'))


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


def check_activation_context(format_text):
    the_line(section(format_text, '## Implications'), '- **Activation context:**')
    the_line(section(format_text, '### Checks'), '- Activation context stated')


def view_columns(base):
    return [re.findall(r'^      - (.+)$', view.split('    order:\n')[1], re.M)
            for view in base.split('  - type: table')[1:]]


def test_the_activation_context_text_stays():
    """A guard: the removal of the property leaves the text."""
    text = read('skills', 'worldbuilder-concept', 'note-format.md')
    check_activation_context(text)
    rejects(check_activation_context,
            changed(text, '- **Activation context:**', '- **Other:**'))


def test_the_concept_views_keep_their_columns():
    """A guard: only the removed column is gone from the three views."""
    columns = ['file.name', 'description', 'tags', 'layer', 'modified']
    assert view_columns(read(*BASES, 'concepts.base')) == [columns] * 3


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
    explicit = flat(paragraph(export_skill, '**Explicit keywords.**'))
    assert ("non-empty `keywords` frontmatter field, use those values directly "
            "as the entry's `keywords[]`") in explicit
    assert 'do not derive from aliases or body terms' in explicit
    assert ('when the field is absent or empty, fall back to the derivation '
            'rules') in explicit
    deriving = [p for p in re.split(r'\n\s*\n', format_text)
                if re.search(r'derives? keyword triggers|keyword triggers are '
                             r'derived', flat(p))]
    assert len(deriving) >= 2, deriving
    for found in map(flat, deriving):
        assert re.search(r'when (a|the) note has no filled `keywords` list, '
                         r'the export skill derives', found), found
        assert aliases_source in found and body_source in found, found
        assert '`../../context.md`, properties' in found, found
    properties = section(context, '## Properties')
    keywords = flat(the_line(properties, '- `keywords`'))
    assert 'a filled list is used whole in place of' in keywords
    assert 'neither source is then read for keywords' in keywords
    assert aliases_source in keywords and body_source in keywords
    aliases = flat(the_line(properties, '- `aliases`'))
    assert ('for a concept note, the export derives keyword triggers from it, '
            'except for a note with a filled `keywords` list') in aliases


def test_a_filled_keywords_list_replaces_the_derivation():
    texts = (read('skills', 'worldbuilder-concept', 'note-format.md'),
             read('CONTEXT.md'),
             read('skills', 'worldbuilder-ainime-export', 'SKILL.md'))
    check_keywords_precedence(*texts)
    format_text, context, export_skill = texts
    rejects(check_keywords_precedence, changed(
        format_text, 'no filled `keywords` list', 'a filled `keywords` list',
        1), context, export_skill)
    for old, new in (('in place of', 'on top of'),
                     ('A filled list', 'An empty list'),
                     ('except for a note', 'including a note')):
        rejects(check_keywords_precedence, format_text,
                changed(context, old, new), export_skill)
    explicit = paragraph(export_skill, '**Explicit keywords.**')
    rejects(check_keywords_precedence, format_text, context,
            changed(export_skill, explicit, ''))
    rejects(check_keywords_precedence, format_text, context,
            changed(export_skill, 'Do not derive from', 'Also derive from'))


# -- 01-L817: a changed mood counts only when it changes what people do -----

def check_tone_needs_an_effect(format_text):
    """The required entry, its violation line and the push-back test."""
    def has_clause(line, pattern):
        clauses = [c.strip() for c in re.split(r'[,;.:]', flat(line))]
        assert any(re.fullmatch(pattern, c) for c in clauses), (pattern, line)

    effect = (r'(or )?(has )?a change in tone that changes what people there '
              r'do')
    required = the_line(format_text, '1. **A scene-logic axis')
    has_clause(required, effect)
    has_clause(required, 'a change in tone alone is not enough')
    checks = section(format_text, '### Checks')
    has_clause(the_line(checks, '- Required entry present or waived'), effect)
    has_clause(the_line(checks, '- Push-back test'),
               r'(or )?a mood with nothing that people do because of it')
    test = flat(format_text.split('**The push-back test.**', 1)[1]
                .split('\n---', 1)[0])
    assert 'fails: "at night the market feels tense."' in test
    assert ('passes: "at night the market feels tense, and sellers stop '
            'haggling with strangers."') in test


def test_a_change_of_tone_counts_only_with_an_effect():
    text = read('skills', 'worldbuilder-location', 'note-format.md')
    check_tone_needs_an_effect(text)
    check_tone_needs_an_effect(text + '\nDescribe the usual mood.\n')
    for after in (', not only', ', and no recorded'):
        rejects(check_tone_needs_an_effect, changed(
            text, 'tone that changes what people there do' + after,
            'tone whether or not it changes what people there do' + after))
    rejects(check_tone_needs_an_effect, changed(
        text, 'change in tone that changes what people there do',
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
    # The part after the semicolon names the export's calendar reference.
    assert skill_names(pools.split(';')[0]) == \
        {'worldbuilder-world-foundation'}, pools
    described = the_line(section(target, '## Calendar Tab'),
                         '**`calendarConfig.weatherPools`**')
    assert 'event note' not in described.lower(), described
    events = dict(re.findall(r'`(worldbuilder-[\w-]+)` \(([^)]*)\)', rows[1]))
    story = events.get('worldbuilder-story', '')
    assert 'intention' in story and 'trigger day' in story, rows[1]
    assert 'event notes' in events.get('worldbuilder-event', ''), rows[1]
    summary = table_row(target, '## Calendar Tab', 'eventCalendarSummary')
    assert skill_names(summary) == {'worldbuilder-event'}, summary
    assert 'event notes' in summary, summary
    assert 'worldbuilder-ainime-export/calendar.md' in pools, pools
    holders = [e for e in phase_block(target) if 'weatherPools' in e]
    assert len(holders) == 1, holders
    assert holders[0].startswith('project/foundation.md'), holders


def test_the_target_system_names_real_sources():
    texts = (read('docs', 'target-system.md'),
             read('skills', 'worldbuilder-ainime-export', 'calendar.md'))
    check_target_sources(*texts)
    target, calendar = texts
    wrong = (
        ('worldbuilder-event', 'worldbuilder-calendar'),
        ('`worldbuilder-event` → `notes/` (event notes)',
         '`worldbuilder-story` → `notes/` (intention notes)'),
        ('`worldbuilder-world-foundation` → `project/foundation.md`; the export',
         '`worldbuilder-story` → `project/foundation.md`; the export'),
        (' with a trigger day) + ', ') + '),
        ('Each string is a one-line weather description.',
         'Each string comes from the event notes.'),
        ('notes/ (event)         → ',
         'notes/ (event)         → calendarConfig.weatherPools, '),
    )
    for old, new in wrong:
        rejects(check_target_sources, changed(target, old, new), calendar)


# -- 01-L823 and 01-L827: the extraction standard and the ingestion skill ---

def check_sheet_names(standard, ingestion):
    assert 'with no date prefix' in ingestion
    bullet = flat(the_line(standard, '- The reference sheets:'))
    assert "do not follow the ingestion skill's naming rule" in bullet
    # Saying that a name has no date prefix is true and passes.
    claims = re.sub(r'\b(no|not|without)( an?)? (date[- ]prefix(ed)?|dated '
                    r'(default|name))', '', flat(standard))
    assert not re.search(r'date[- ]prefix|dated (default|name)', claims)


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
    check_sheet_names(standard + '\nThese names have no date prefix.\n',
                      ingestion)
    rejects(check_sheet_names, standard
            + "\nThey differ from the date-prefixed default.\n", ingestion)


def test_the_standard_names_the_depth_levels_of_the_ingestion_skill():
    standard = read('skills', 'source-extraction-standard.md')
    ingestion = read('skills', 'worldbuilder-source-ingestion', 'SKILL.md')
    check_reduced_depth_levels(standard, ingestion)
    for wrong in ('selective and Broad strokes',
                  'Full, Structural and Broad strokes'):
        rejects(check_reduced_depth_levels, changed(
            standard, 'Structural and Broad strokes', wrong), ingestion)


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
            preflight = section(files(name), '## 1. Pre-flight check')
            lines = [l for l in preflight.splitlines()
                     if '`baseProfile`' in l and 'tokens' in l]
            for kind in ('supporting', 'major'):
                assert any(re.search(rf'\b\d+ (tokens )?{kind}\b', l)
                           for l in lines), (name, kind)


def skill_file(name):
    return read('skills', *name.split('/'))


def test_the_token_target_pointer_names_a_file_that_states_them():
    target = read('docs', 'target-system.md')
    check_token_targets(target, skill_file)
    pointer = ('token targets are in the pre-flight check of '
               '`worldbuilder-ainime-export/export-procedure.md`')
    for wrong in ('card-assembly.md', 'SKILL.md'):
        rejects(check_token_targets, changed(
            target, pointer, 'token targets are in '
            f'`worldbuilder-ainime-export/{wrong}`'), skill_file)


# -- 01-L825: the lore day paragraph points at the export's rule ------------

def check_lore_day_pointer(target, files):
    paragraph = the_line(target, '**`availableFromDay`** —')
    names = named_files(paragraph)
    rule = 'worldbuilder-ainime-export/SKILL.md'
    preflight = 'worldbuilder-ainime-export/export-procedure.md'
    assert rule in names and preflight in names, paragraph
    field = '`availableFromDay`'
    assert field in section(files(rule), '## Lorebook Entries')
    checked = section(files(preflight), '## 1. Pre-flight check')
    assert field in section(checked, '### Lore entries')


def test_the_lore_day_paragraph_points_at_the_export_rule():
    target = read('docs', 'target-system.md')
    check_lore_day_pointer(target, skill_file)
    rejects(check_lore_day_pointer, changed(
        target, 'worldbuilder-ainime-export/export-procedure.md',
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
        names = re.findall(r'`([^`]+)`', fields)
        assert names, line
        # The source of the weather pools is checked by check_target_sources:
        # the Field Map's own cell for them belongs to another work item.
        keys = [re.split(r'[.\[]', name)[0] for name in names
                if name != 'calendarConfig.weatherPools']
        rows.append((cells[0], keys))
    assert rows
    return rows


NOTE_KINDS = 'concept|character|location|event|arc|intention'


def block_mappings(target):
    """(sources, output fields) for each entry of the phase map block."""
    mappings = []
    for entry in phase_block(target):
        lines = [line.strip() for line in entry.split('\n')]
        main = ' '.join(l for l in lines if not l.startswith('['))
        source, arrow, output = main.partition('→')
        assert arrow, entry
        outputs = [output] + [l.partition('→')[2].rstrip(']')
                              for l in lines if l.startswith('[') and '→' in l]
        fields = []
        for output in outputs:
            output = re.sub(r'\([^()]*\)', '', output).split(';')[0]
            fields += [part.split()[0] for part in output.split(',')
                       if part.strip()]
        sources = set(re.findall(r'project/(\w+)\.md', source))
        for kinds in re.findall(r'notes/ \(([^)]*)\)', source):
            sources |= set(re.findall(rf'\b({NOTE_KINDS})\b', kinds))
        mappings.append((sources, fields))
    return mappings


def check_phase_sources(mappings, rows):
    """The block and the Field Map give each field the same sources."""
    # A field is compared by its top-level key. In `a.b/c/d` the short names
    # `c` and `d` count too, as the Field Map may write them alone.
    listed = [(sources, {re.split(r'[.\[]', part)[0]
                         for f in fields for part in f.split('/')})
              for sources, fields in mappings]
    allowed = {}
    for cell, keys in rows:
        sources = set(re.findall(r'project/(\w+)\.md', cell))
        kinds = re.findall(rf'\b({NOTE_KINDS})(?: story)? notes\b', cell)
        assert kinds or ' notes' not in cell, f'no kind of note in: {cell}'
        sources |= set(kinds)
        for key in keys:
            allowed.setdefault(key, set()).update(sources)
            for source in sources:
                assert any(source in have and key in fields
                           for have, fields in listed), (source, key)
    # `type` of a character comes from the cast plan.
    allowed.setdefault('characters', set()).add('plan')
    for have, fields in listed:
        for key in fields:
            if allowed.get(key):
                assert have <= allowed[key], (sorted(have), key)


def check_phase_map(target, export_skill):
    intro = flat(target.split('\n---', 1)[0])
    assert 'phase → field mapping' in intro
    assert 'reads from platform-agnostic wide-phase notes' not in intro

    mapping = section(target, '## Phase → Field Mapping')
    opening = flat(mapping.split('\n### ', 1)[0])
    found = re.search(r'from these kinds of source: (.*?)\.(?: |$)', opening)
    assert found, 'the opening no longer lists its kinds of source'
    listed = found.group(1).split(', ')
    assert len(listed) == len(SOURCE_KINDS), listed
    for _, phrase in SOURCE_KINDS:
        assert any(phrase in item for item in listed), (phrase, listed)

    rows = field_map(export_skill)
    for source, _ in rows:
        assert any(mark in source for mark, _ in SOURCE_KINDS), \
            f'a kind of source this check does not know: {source}'
    mappings = block_mappings(target)
    check_phase_sources(mappings, rows)
    plan = [fields for have, fields in mappings if have == {'plan'}]
    assert plan == [['characters[].type']], plan
    for have, fields in mappings:
        if have == {'character'}:
            assert not {'type', 'characters[].type'} & set(fields), fields
    assert 'cast plan' in opening and 'character field table' in opening
    assert 'field map' in opening
    assert not re.search(r'\b(all|every|most)\b[^.]*\bfields?\b[^.]*wide-phase',
                         opening), opening
    assert 'three named documents' in flat(mapping)

    directive = [e for e in phase_block(target)
                 if 'dailyPlannerDirective' in e]
    assert len(directive) == 1, directive
    assert directive[0].startswith('project/foundation.md'), directive
    assert 'Daily Directive' in directive[0], directive


def test_the_phase_map_agrees_with_the_export_field_map():
    target = read('docs', 'target-system.md')
    export = read('skills', 'worldbuilder-ainime-export', 'SKILL.md')
    check_phase_map(target, export)
    characters = 'characters[].name, lastName, role'
    wrong = [
        changed(target, 'yearContexts', 'lifeStages'),
        re.sub(r'(notes/ \(location\)\s*→\s*)locations', r'\1places', target),
        changed(target, 'the direction document, ', ''),
        changed(target, 'the cast plan (`project/plan.md`), ', ''),
        changed(target, ', and the values set in the platform and preserved on '
                're-export', ''),
        changed(target, 'dailyPlannerDirective;', 'the directive;'),
        changed(target, characters, 'lastName, role'),
        changed(target, characters, 'characters[].name, type, role'),
        changed(target, 'eventCalendarSummary\n',
                'eventCalendarSummary, yearContexts\n'),
        changed(target, '→ characters[].type', '→ characters[].kind'),
    ]
    for text in wrong:
        assert text != target
        rejects(check_phase_map, text, export)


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
    check_story_scopes('- **Story note** (introduction, arc or intention '
                       'scope)', context)
    rejects(check_story_scopes, '- **Story note** (arc or intention scope)',
            context)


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
    oldest = json.loads(manifest)['minAppVersion']
    rejects(check_obsidian_version, changed(home, oldest, '0.1'), skill,
            manifest)


def check_sync_off(setup_skill, core_plugins):
    assert 'No Obsidian Sync configuration' in setup_skill
    assert json.loads(core_plugins)['sync'] is False


def test_setup_does_not_turn_sync_on():
    skill = read('skills', 'worldbuilder-setup', 'SKILL.md')
    plugins = read(*VAULT, '.obsidian', 'core-plugins.json')
    check_sync_off(skill, plugins)
    rejects(check_sync_off, skill,
            json.dumps(dict(json.loads(plugins), sync=True)))
