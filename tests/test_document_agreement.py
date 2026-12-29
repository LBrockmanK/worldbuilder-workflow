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
