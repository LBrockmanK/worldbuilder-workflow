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
import yaml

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


def entries(text):
    """Each paragraph, list entry (with its indented paragraphs) and row."""
    found, joins = [], False
    for line in text.splitlines():
        bare = line.strip()
        alone = re.match(r'[#|>]|```', bare)
        indented = (line[:1].isspace() and found
                    and re.match(r'[-*] |\d+\. ', found[-1]))
        if not bare:
            joins = False
            continue
        if (joins or indented) and not alone \
                and not re.match(r'[-*] |\d+\. ', bare):
            found[-1] += ' ' + bare
        else:
            found.append(bare)
        joins = not alone
    return found


def the_entry(text, start):
    found = [e for e in entries(text) if e.startswith(start)]
    assert len(found) == 1, f'expected one entry that starts {start!r}: {found}'
    return found[0]


def sentences(text):
    return [s for entry in entries(text)
            for s in re.split(r'(?<=[.!?])\s+', entry) if s]


def rejects(check, *texts):
    with pytest.raises(AssertionError):
        check(*texts)


def changed(text, old, new, count=0):
    """A wrong wording; any spacing matches, also none around an arrow."""
    pattern = r'\s+'.join(map(re.escape, re.split(r'\s+', old)))
    pattern = pattern.replace(r'\s+→', r'\s*→').replace(r'→\s+', r'→\s*')
    wrong, found = re.subn(pattern, lambda _: new, text, count=count)
    assert found, f'cannot build the wrong wording: no {old!r}'
    return wrong


# -- 01-L806: an auto-fix needs exactly one match ---------------------------

def check_auto_fix_needs_one_match(creative_step):
    bullet = flat(the_entry(section(creative_step, '## Revision step'),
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


def check_summary_defers(summary):
    """A summary of the auto-fix step cites the rule and adds no condition."""
    line = flat(summary)
    assert '`../creative-step.md`, revision step' in line, line
    assert not re.search(r'without asking|exactly as written', line), line


def test_the_auto_fix_summaries_defer_to_the_revision_step():
    review = section(read('skills', 'worldbuilder-review', 'SKILL.md'),
                     '## Using the report')
    check_summary_defers(the_entry(review, 'The critic does not resolve'))
    workflow = section(read('skills', 'worldbuilder-character',
                            'automated-workflow.md'),
                       '### Creative revision step')
    check_summary_defers(the_entry(workflow, '1. Applies'))


# -- 01-L809: family context is a question to consider ----------------------

FAMILY_NEED = re.compile(r'\b(needs?|must|requires?|required|should|mandatory|'
                         r'at least)\b')


def check_family_is_a_prompt(relationships):
    kin = flat(the_entry(relationships, '**1. Kin**'))
    assert re.search(r'for every character, consider what family context', kin)
    assert 'no family entry is not a fault' in kin


# A statement that something is not needed is no demand for it.
NOT_NEEDED = re.compile(r'\b(not|never) (required|needed|mandatory|a requirement)\b|'
                        r'\b(does|do) not (need|require)s?\b|\bneed not\b|'
                        r'\bno need\b')


def check_family_is_not_a_need(text):
    needs = [s for s in sentences(text)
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

PROHIBITS_LOADING = re.compile(
    r"(\bnever|\bnot|n't)( be)? (check|load|read)(s|ed)?\b")


def check_slop_opening(review_skill, slop):
    phase = section(review_skill, '### Phase 2: Review')
    named = [s.lower() for s in sentences(phase) if 'docs/slop-phrases.md' in s]
    assert named, 'Phase 2 does not name the file'
    for sentence in named:
        assert re.search(r'\b(check|load|read)s?\b', sentence), sentence
        assert not PROHIBITS_LOADING.search(sentence), sentence
    opening = flat(slop.split('\n## ', 1)[0])
    assert not PROHIBITS_LOADING.search(opening), opening
    assert any('critic' in s and re.search(r'\bload(s|ed)?\b', s)
               for s in sentences(opening)), opening
    assert 'not an instruction for writing notes' in opening
    assert 'world notes of every type' in opening
    assert 'character note' not in opening


def test_the_slop_reference_agrees_that_the_critic_loads_it():
    check_slop_opening(read('skills', 'worldbuilder-review', 'SKILL.md'),
                       read('docs', 'slop-phrases.md'))
    # The controls use their own short texts, so the documents may reword.
    phase = ('### Phase 2: Review\n\nCheck against `docs/slop-phrases.md` to '
             'ensure no listed phrase remains.\n')
    loads = 'At review, the critic loads the checklist.'
    opening = (loads + ' It is not an instruction for writing notes. It '
               'covers world notes of every type.\n')
    check_slop_opening(phase, opening)
    rejects(check_slop_opening, phase,
            changed(opening, loads, 'Agents never load it.'))
    rejects(check_slop_opening, phase,
            changed(opening, 'world notes', 'character notes'))
    rejects(check_slop_opening,
            changed(phase, 'Check against', 'Never load'), opening)


# -- 01-L811: every pointer to CONTEXT.md resolves --------------------------

def pointers_in(text):
    """Paths to CONTEXT.md in backticks or as the target of a Markdown link."""
    path = r'((?:\.{1,2}/)*CONTEXT\.md)'
    return (re.findall('`' + path + '`', text)
            + re.findall(r'\]\(\s*<?([^)\s<>#]*CONTEXT\.md)', text))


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
    examples = [e for e in entries(block) if e.startswith('- ')]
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
    claims = list(match_claims('\n'.join(entries(writing))))
    # In the two bullets that make claims, every quoted word belongs to a claim
    # the parser reads, or to the list of aliases the bullet recommends.
    for start in ('- **Plural and possessive forms:**', '- **Specificity:**'):
        rest = CLAIM.sub('', the_entry(writing, start))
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
    stated = the_entry(section(format_text, '## Implications'),
                       '- **Activation context:**')
    assert ('when this lore becomes relevant, and which situations and '
            'phrasings bring it into play') in stated, stated
    checked = the_entry(section(format_text, '### Checks'),
                        '- Activation context stated')
    assert ('no account of the scenes or phrasings that bring the concept up'
            in checked), checked


def test_the_activation_context_text_stays():
    """A guard: the removal of the property leaves the text."""
    text = read('skills', 'worldbuilder-concept', 'note-format.md')
    check_activation_context(text)
    rejects(check_activation_context,
            changed(text, '- **Activation context:**', '- **Other:**'))


def test_the_concept_views_keep_their_columns():
    """A guard: only the removed column is gone from the three views."""
    columns = ['file.name', 'description', 'tags', 'layer', 'modified']
    views = yaml.safe_load(read(*BASES, 'concepts.base'))['views']
    assert [view['order'] for view in views] == [columns] * 3


# -- 01-L816: a filled keywords list replaces the derivation ----------------

def opens_a_sentence(phrase, text):
    """The phrase stands at the start of a sentence, so no word governs it."""
    assert re.search(r'(^|[.!?]\**) ?' + phrase, text), (phrase, text)


def export_sources(export_skill):
    """The sources the export skill derives a lore entry's keywords from."""
    entry = the_entry(export_skill, '**Keywords** —')
    found = re.search(r"Derive from the note's `(\w+)` frontmatter and any "
                      r'key terms in the note (\w+)', entry)
    assert found, 'the export skill no longer names its two sources'
    return f'`{found.group(1)}`', f'note {found.group(2)}'


def check_keywords_precedence(format_text, context, export_skill):
    aliases_source, body_source = export_sources(export_skill)
    explicit = flat(the_entry(export_skill, '**Explicit keywords.**'))
    opens_a_sentence(
        "if a concept note has a non-empty `keywords` frontmatter field, use "
        r"those values directly as the entry's `keywords\[\]`", explicit)
    assert 'do not derive from aliases or body terms' in explicit
    opens_a_sentence('when the field is absent or empty, fall back to the '
                     'derivation rules', explicit)
    deriving = [p for p in entries(format_text)
                if re.search(r'derives? keyword triggers|keyword triggers are '
                             r'derived', flat(p))]
    assert len(deriving) >= 2, deriving
    for found in map(flat, deriving):
        opens_a_sentence('when (a|the) note has no filled `keywords` list, '
                         'the export skill derives', found)
        assert aliases_source in found and body_source in found, found
        assert '`../../context.md`, properties' in found, found
    properties = section(context, '## Properties')
    keywords = flat(the_entry(properties, '- `keywords`'))
    assert 'a filled list is used whole in place of' in keywords
    assert 'neither source is then read for keywords' in keywords
    assert aliases_source in keywords and body_source in keywords
    aliases = flat(the_entry(properties, '- `aliases`'))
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
    rejects(check_keywords_precedence, format_text, context,
            changed(export_skill, 'If a concept note', 'Unless a concept note'))
    rejects(check_keywords_precedence, format_text, context,
            changed(export_skill, 'Do not derive from', 'Also derive from'))


# -- 01-L817: a changed mood counts only when it changes what people do -----

def check_tone_needs_an_effect(format_text):
    """The required entry, its violation line and the push-back test."""
    required = the_entry(format_text, '1. **A scene-logic axis')
    effect = 'a change in tone that changes what people there do'
    assert 'or ' + effect in flat(required), required
    assert 'a change in tone alone is not enough' in flat(required), required
    for sentence in sentences(flat(required)):
        if re.search(r'change (in|of) tone', sentence):
            assert effect in sentence or 'alone is not enough' in sentence, \
                sentence
    checks = section(format_text, '### Checks')
    violation = flat(the_entry(checks, '- Required entry present or waived'))
    assert 'or has ' + effect in violation, violation
    push_back = flat(the_entry(checks, '- Push-back test'))
    assert 'or a mood with nothing that people do because of it' in push_back
    test = flat(format_text.split('**The push-back test.**', 1)[1]
                .split('\n---', 1)[0])
    assert 'fails: "at night the market feels tense."' in test
    assert ('passes: "at night the market feels tense, and sellers stop '
            'haggling with strangers."') in test


def test_a_change_of_tone_counts_only_with_an_effect():
    text = read('skills', 'worldbuilder-location', 'note-format.md')
    check_tone_needs_an_effect(text)
    rejects(check_tone_needs_an_effect, changed(
        text, 'tone that changes what people there do, and no recorded',
        'tone whether or not it changes what people there do, and no recorded'))
    rejects(check_tone_needs_an_effect, changed(
        text, 'The push-back test above is how the entry is checked.',
        'A change of tone is enough.'))


# -- 01-L822: the target-system document names real sources -----------------

def skill_names(text):
    return set(re.findall(r'\bworldbuilder-[a-z]+(?:-[a-z]+)*', text))


def table_row(text, heading, field):
    return the_entry(section(text, heading), f'| `{field}` |')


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
    described = the_entry(section(target, '## Calendar Tab'),
                          '**`calendarConfig.weatherPools`**')
    assert 'event note' not in described.lower(), described
    events = dict(re.findall(r'`(worldbuilder-[\w-]+)` \(([^)]*)\)', rows[1]))
    story = events.get('worldbuilder-story', '')
    assert 'intention notes with a trigger day' in story, rows[1]
    assert 'event notes' in events.get('worldbuilder-event', ''), rows[1]
    summary = table_row(target, '## Calendar Tab', 'eventCalendarSummary')
    assert skill_names(summary) == {'worldbuilder-event'}, summary
    assert 'event notes' in summary, summary
    assert 'worldbuilder-ainime-export/calendar.md' in pools, pools
    holders = [have for have, fields in block_mappings(target)
               if 'calendarConfig.weatherPools' in fields]
    assert holders == [{'foundation'}], holders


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
    bullet = flat(the_entry(standard, '- The reference sheets:'))
    assert "do not follow the ingestion skill's naming rule" in bullet
    assert not re.search(r'(date-prefixed|dated) default|default (file)?name '
                         r'is date-prefixed', flat(standard))


def depth_levels(ingestion):
    levels = {name.lower() for name in re.findall(
        r'^- \*\*([^*]+)\*\*', section(ingestion, '### Extraction depth'),
        re.M)}
    assert 'full' in levels and len(levels) > 1, levels
    return levels


def check_reduced_depth_levels(standard, ingestion):
    paragraph = flat(the_entry(standard, '**The sweep is complete.**'))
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
    check_sheet_names('- The reference sheets: these names do not follow the '
                      "ingestion skill's naming rule.\n\nThe default name has "
                      'no date prefix.\n', ingestion)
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
            lines = [e for e in entries(preflight)
                     if '`baseProfile`' in e and 'tokens' in e]
            for kind in ('supporting', 'major'):
                number_at_kind = (rf'\d[^\d,.]{{0,20}}\b{kind}\b|'
                                  rf'\b{kind}\b[^\d,.]{{0,20}}\d')
                assert any(re.search(number_at_kind, e) for e in lines), \
                    (name, kind)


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
    pointer = the_entry(target, '**`availableFromDay`** —')
    names = named_files(pointer)
    rule = 'worldbuilder-ainime-export/SKILL.md'
    preflight = 'worldbuilder-ainime-export/export-procedure.md'
    assert rule in names and preflight in names, pointer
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


# -- 01-L825: a concept that has a layer gets its day at export -------------
# The case without a layer is checked in test_instruction_consistency.py.

def check_each_layer_gets_a_day(export_skill, context):
    listed = the_entry(context, '- `layer`').split('knowledge layer:')[1]
    layers = re.findall(r'\w+', listed.split('.')[0].replace(' or ', ', '))
    assert layers, listed
    lore = section(export_skill, '## Lorebook Entries')
    the_entry(lore, "**`availableFromDay`** — Set based on the note's `layer`")
    for layer in layers:
        day = the_entry(lore, f'- `{layer}` — ')
        assert day.startswith(f'- `{layer}` — active from '), day


def test_the_export_gives_each_layer_a_day():
    export_skill = skill_file('worldbuilder-ainime-export/SKILL.md')
    context = read('CONTEXT.md')
    check_each_layer_gets_a_day(export_skill, context)
    rejects(check_each_layer_gets_a_day, changed(
        export_skill, '`mid` — active from half a season in',
        '`mid` — carries no day'), context)
    rejects(check_each_layer_gets_a_day, changed(
        export_skill, '- `deep` — active from', '- active from'), context)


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
# What the block writes in `notes/ (...)` -> the kind the Field Map names.
BLOCK_NOTES = {k: k for k in ('concept', 'character', 'location', 'event')}
BLOCK_NOTES |= {'story, arc scope': 'arc',
                'story, intention scope': 'intention'}


def block_mappings(target):
    """(sources, output fields) for each entry of the phase map block."""
    block = section(target, '## Phase → Field Mapping').split('\n```\n', 2)
    assert len(block) >= 2, 'the phase map has no block'
    mappings = []
    for entry in re.split(r'\n+(?=\S)', block[1].strip()):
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
        sources = set()
        for term in map(str.strip, source.split('+')):
            project = re.fullmatch(r'project/(\w+)\.md( \([^)]*\))?', term)
            note = re.fullmatch(r'notes/ \(([^)]*)\)', term)
            if project:
                sources.add(project[1])
            elif note and note[1] in BLOCK_NOTES:
                sources.add(BLOCK_NOTES[note[1]])
            else:
                assert re.fullmatch(r'standard \d+ in standards\.md', term), \
                    f'a source this check does not know: {term}'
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
    for _, phrase in SOURCE_KINDS:
        assert phrase in found.group(1), (phrase, found.group(1))

    rows = field_map(export_skill)
    for source, _ in rows:
        assert any(mark in source for mark, _ in SOURCE_KINDS), \
            f'a kind of source this check does not know: {source}'
    mappings = block_mappings(target)
    # The character field table gives the source of `type`.
    typed = [e.split('|')[1]
             for e in entries(section(export_skill, '## Character Export'))
             if re.match(r'\|[^|]*\| `type`', e)]
    assert len(typed) == 1, typed
    named = set(re.findall(r'project/(\w+)\.md', typed[0]))
    holders = [have for have, fields in mappings
               if 'characters[].type' in fields]
    assert holders == [named], (holders, typed)
    check_phase_sources(mappings, rows + [(typed[0], ['characters'])])
    for have, fields in mappings:
        if have == {'character'}:
            assert not {'type', 'characters[].type'} & set(fields), fields
    assert '`type`, which comes from the cast plan' in opening
    assert 'character field table' in opening
    assert 'field map' in opening
    assert not re.search(r'\b(all|every|most)\b[^.]*\bfields?\b[^.]*wide-phase',
                         opening), opening
    assert 'three named documents' in flat(mapping)

    directive = [have for have, fields in mappings
                 if 'dailyPlannerDirective' in fields]
    assert directive == [{'foundation'}], directive


def test_the_phase_map_agrees_with_the_export_field_map():
    target = read('docs', 'target-system.md')
    export = read('skills', 'worldbuilder-ainime-export', 'SKILL.md')
    check_phase_map(target, export)
    characters = 'characters[].name, lastName, role'
    wrong = [
        changed(target, 'yearContexts', 'lifeStages'),
        changed(target, 'notes/ (location) → locations',
                'notes/ (location) → places'),
        changed(target, 'the cast plan (`project/plan.md`), ', ''),
        changed(target, ', and the values set in the platform and preserved on '
                're-export', ''),
        changed(target, 'dailyPlannerDirective;', 'the directive;'),
        changed(target, characters, 'characters[].name, type, role'),
        changed(target, 'eventCalendarSummary\n',
                'eventCalendarSummary, yearContexts\n'),
        changed(target, '→ characters[].type', '→ characters[].kind'),
        changed(target, '→ characters[].type',
                '→ characters[].type\n\nnotes/ (faction) → yearContexts'),
    ]
    for text in wrong:
        rejects(check_phase_map, text, export)
    rejects(check_phase_map, target, changed(
        export, 'cast plan entry in `project/plan.md`', 'character note'))


# -- 01-L801 and 01-L805: the README's story scopes -------------------------

def scope_words(listed):
    return set(re.split(r',\s*(?:or\s+)?|\s+or\s+', listed.strip()))


def check_story_scopes(readme, context):
    line = the_entry(section(context, '## Properties'), '- `scope`')
    scopes = scope_words(line.split('— ', 1)[1].rstrip('.'))
    assert len(scopes) == 3, scopes
    story = the_entry(readme, '- **Story note**')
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
