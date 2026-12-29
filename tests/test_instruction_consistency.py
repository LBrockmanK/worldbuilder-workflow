"""Tests that the instruction files, the type roster and the check scripts
state the same rules.

Each check is one function over the text it reads, so the same function runs on
the real files and on a mutation that puts an old conflict back.
"""
import ast
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def flat(text):
    """Lower-case the text and join wrapped lines, so a phrase may wrap."""
    return re.sub(r'\s+', ' ', text).lower()


def section(text, title):
    """The text under the heading `title`, at any level, up to the next
    heading of the same or a shallower level."""
    start = re.search(r'^(#+) ' + re.escape(title) + r'[ \t]*$', text, re.M)
    assert start, 'missing section: ' + title
    rest = text[start.end():]
    end = re.search(r'^#{1,%d} ' % len(start.group(1)), rest, re.M)
    return rest[:end.start()] if end else rest


def mutate(text, old, new):
    """`text` with `old` replaced once; fails when `old` is not there, so a
    mutation never passes by changing nothing."""
    assert old in text, 'nothing to mutate: ' + old
    return text.replace(old, new, 1)


def assert_rejected(check, *texts):
    try:
        check(*texts)
    except AssertionError:
        return
    raise AssertionError('mutation accepted by ' + check.__name__)


# -- concept layer is optional (01-L118) -----------------------------------

def check_layer_not_required(roster):
    types = json.loads(roster)['types']
    for name in ('concept', 'event'):
        assert not types[name]['fields']['layer'].get('required'), name


def test_the_roster_does_not_require_a_layer():
    check_layer_not_required(read('defaults', 'types.json'))


def test_a_required_layer_in_the_roster_is_caught():
    data = json.loads(read('defaults', 'types.json'))
    data['types']['concept']['fields']['layer']['required'] = True
    assert_rejected(check_layer_not_required, json.dumps(data))


def check_waiver_names(script):
    """The waiver names the script's own description lists are the ones it
    accepts, and none waives the optional layer."""
    tree = ast.parse(script)
    accepted = next(
        ast.literal_eval(node.value) for node in tree.body
        if isinstance(node, ast.Assign)
        and node.targets[0].id == 'WAIVER_TYPE')
    sentence = re.search(r'checks that can be waived are (.*?)\.',
                         flat(ast.get_docstring(tree))).group(1)
    assert set(re.findall(r'`([\w-]+)`', sentence)) == set(accepted)
    assert 'concept-layer' not in accepted


def test_the_script_describes_the_waivers_it_accepts():
    check_waiver_names(read('scripts', 'check_notes.py'))


def test_a_returned_layer_waiver_is_caught():
    script = read('scripts', 'check_notes.py')
    assert_rejected(check_waiver_names, mutate(
        script, "'concept-aliases': 'concept',",
        "'concept-layer': 'concept', 'concept-aliases': 'concept',"))
    assert_rejected(check_waiver_names, mutate(
        script, '`concept-aliases` and', '`concept-layer`, `concept-aliases` and'))


# -- character instructions -------------------------------------------------

CHARACTER_FILES = ('SKILL.md', 'card-format.md', 'relationships.md',
                   'automated-workflow.md', 'intimate.md')


def character(name):
    return read('skills', 'worldbuilder-character', name)


def standard():
    return read('skills', 'source-extraction-standard.md')


def style():
    return read('skills', 'writing-style.md')


# 01-L93: displaced content is returned, never written into the cast plan

def check_no_cast_plan_write(*texts):
    write = re.compile(
        r'(goes into|logged?|log it)\b[^.]*\b(blueprint note|cast plan)')
    for text in texts:
        assert not write.search(flat(text))


def check_displaced_content(guide):
    rule = flat(section(guide, 'Displaced content'))
    assert 'return it with your step' in rule
    assert 'after all workers of the batch have returned' in rule


def test_no_worker_writes_into_the_cast_plan():
    check_no_cast_plan_write(*map(character, CHARACTER_FILES))
    check_displaced_content(character('relationships.md'))


def test_a_worker_write_into_the_cast_plan_is_caught():
    guide = character('relationships.md')
    assert_rejected(check_no_cast_plan_write, guide + (
        '\nDisplaced content should be logged as a Blueprint note in the '
        'cast plan.\n'))
    assert_rejected(check_displaced_content, mutate(
        guide, 'Return it with your step', 'Write it during your step'))


# 01-L94: batch mode reads what source isolation allows

def check_batch_isolation(skill, batch):
    assert 'do not read the character\'s existing core sections' in flat(
        section(skill, 'Source isolation'))
    text = flat(batch)
    assert 'existing content (background, body, soul)' not in text
    assert "reads the character's own card and" not in text
    for part in (section(batch, 'For the character itself'),
                 section(batch, 'Creative step')):
        assert 'source isolation' in flat(part)
        assert 'core sections are not read' in flat(part)


def test_batch_mode_follows_source_isolation():
    check_batch_isolation(character('SKILL.md'),
                          character('automated-workflow.md'))


def test_a_batch_read_of_the_core_sections_is_caught():
    batch = character('automated-workflow.md')
    assert_rejected(check_batch_isolation, character('SKILL.md'), mutate(
        batch, '| Character card |',
        '| Character card | Existing content (Background, Body, Soul) |\n|'))


# 01-L95: the failure is a missed second archetype

def check_second_archetype(batch):
    failures = flat(section(batch, 'Failure Modes This Workflow Prevents'))
    assert 'one archetype per entry' not in failures
    assert 'no dual archetypes' not in failures
    assert 'second archetype where a relationship earned one' in failures


def test_one_archetype_per_entry_is_no_failure():
    check_second_archetype(character('automated-workflow.md'))


def test_one_archetype_per_entry_as_a_failure_is_caught():
    assert_rejected(check_second_archetype, mutate(
        character('automated-workflow.md'), 'Missed second archetypes.',
        'No dual archetypes.'))


# 01-L96: intimate dynamics only on the human's request (character half)

def check_intimate_gate(skill, reference, card):
    for text in (skill, reference, card):
        low = flat(text)
        assert 'project-plan flag' not in low
        assert 'project planning' not in low
        assert 'intimate dynamics: yes' not in low
        assert 'asks for' in low and 'intimate dynamics' in low


def intimate_texts():
    return [character(n) for n in
            ('SKILL.md', 'intimate.md', 'card-format.md')]


def test_intimate_dynamics_has_no_flag():
    check_intimate_gate(*intimate_texts())


def test_a_returned_intimate_flag_is_caught():
    skill, reference, card = intimate_texts()
    assert_rejected(check_intimate_gate, skill + '\nCheck the project-plan flag.',
                    reference, card)
    assert_rejected(check_intimate_gate, skill, reference, mutate(
        card, 'Written only when the human asks for it',
        'The user decides at project planning whether'))


# 01-L97, 01-L98: the card format's own examples follow its rules

def examples(card, heading):
    block = section(card, heading).split('**Example entries:**', 1)[1]
    found = re.findall(r'^- (.+)$', block.split('\n###')[0], re.M)
    assert found, heading
    return found


def check_body_examples(card):
    for entry in examples(card, 'Body'):
        assert len(re.findall(r'[.!?](\s|$)', entry)) == 1, entry


def check_background_examples(card):
    for entry in examples(card, 'Background'):
        assert not re.search(r'\b(not|never|without|lacks|no)\b', entry,
                             re.I), entry


def test_every_body_example_is_one_sentence():
    check_body_examples(character('card-format.md'))


def test_a_two_sentence_body_example_is_caught():
    assert_rejected(check_body_examples, mutate(
        character('card-format.md'), 'finds a wall or corner and',
        'finds a wall or corner. She'))


def test_background_examples_have_no_negative_construction():
    check_background_examples(character('card-format.md'))


def test_a_negative_background_example_is_caught():
    assert_rejected(check_background_examples, mutate(
        character('card-format.md'), 'and keeps the reason private',
        'and never explained why'))


# 01-L99: Story Seeds hold setups

def check_seeds_hold_setups(card):
    state = flat(section(card, 'Starting world state'))
    assert 'story seeds holds the setups' in state
    assert 'outcomes' not in state


def test_story_seeds_hold_setups():
    check_seeds_hold_setups(character('card-format.md'))


def test_seeds_holding_outcomes_is_caught():
    assert_rejected(check_seeds_hold_setups, mutate(
        character('card-format.md'), 'holds the setups for the events',
        'holds the events, outcomes'))


# 01-L100: no approved example uses a listed phrase

SLOP = re.compile(r'\b(reads|frames|positions)\b[^.";]*\bas\b', re.I)


def approved_examples(guide, card):
    found = re.findall(r'"([^"]+)" is perspective', guide)
    found += re.findall(r'^```\n(.*?)^```', guide, re.M | re.S)
    for heading in ('Background', 'Body', 'Soul'):
        found += examples(card, heading)
    assert len(found) > 8
    return found


def check_examples_without_slop(guide, card):
    for text in approved_examples(guide, card):
        assert not SLOP.search(' '.join(text.split())), text


def test_approved_examples_use_no_listed_phrase():
    assert '"reads [X] as"' in read('docs', 'slop-phrases.md')
    check_examples_without_slop(character('relationships.md'),
                                character('card-format.md'))


def test_a_listed_phrase_in_an_example_is_caught():
    assert_rejected(check_examples_without_slop, mutate(
        character('relationships.md'), 'She takes his visits',
        'She reads his visits'), character('card-format.md'))


# 01-L101: the template points at the appearance preamble

def check_preamble_pointer(template):
    body = section(template, 'Body')
    assert re.search(r'^_Appearance preamble.*card-format\.md.*_\n\n-',
                     body, re.M)


def test_the_template_names_the_appearance_preamble():
    check_preamble_pointer(read('defaults', 'templates', 'character.md'))


def test_a_template_without_the_preamble_pointer_is_caught():
    assert_rejected(check_preamble_pointer, mutate(
        read('defaults', 'templates', 'character.md'),
        '_Appearance preamble', '_Entries'))


# 01-L107: the card's Checks cite the evidence readback

def check_readback_line(card, rules):
    checks = flat(section(card, 'Checks'))
    assert 'source-extraction-standard.md`, the evidence readback' in checks
    section(rules, 'The evidence readback')


def test_the_checks_cite_the_evidence_readback():
    check_readback_line(character('card-format.md'), standard())


def test_a_missing_readback_line_is_caught():
    assert_rejected(check_readback_line, mutate(
        character('card-format.md'), 'The evidence readback).', 'gaps).'),
        standard())


# 01-L108, 01-L807: the Checks test the Story Seeds structure, and the
# waiver reaches as far in the instructions as in the script

def check_seed_checks(card):
    checks = flat(section(card, 'Checks'))
    assert '(when included):**' not in checks.split('**story seeds', 1)[1]
    assert 'story seeds entries (when included)' not in checks
    for element in ('a seed with no title', 'no trigger or condition',
                    '2-4 sentences', 'no `*(invented)*` mark',
                    'both unless `introduction` is waived'):
        assert element in checks, element


def check_waiver_reach(card, skill):
    rule = flat(section(card, 'Story Seeds'))
    assert 'neither the introduction entry nor the story seeds section' in rule
    assert 'it does not reach the export' in rule
    listed = flat(section(skill, 'Completion Checklist'))
    assert 'both unless `introduction` is waived' in listed
    assert 'does not reach the export' in listed


def test_the_checks_test_the_story_seeds_structure():
    check_seed_checks(character('card-format.md'))
    check_waiver_reach(character('card-format.md'), character('SKILL.md'))


def test_the_script_waiver_covers_the_section_and_the_entry(tmp_path):
    note = tmp_path / 'Ada.md'
    note.write_text(
        '---\ntype: character\n---\n\n## Background\n\n- a\n\n## Body\n\n'
        '- b\n\n## Soul\n\n- c\n', encoding='utf-8')
    command = [sys.executable, os.path.join(ROOT, 'scripts', 'check_notes.py'),
               '--world-root', str(tmp_path), str(note)]
    plain = subprocess.run(command, capture_output=True, text=True)
    assert 'section Story Seeds is missing' in plain.stdout
    waived = subprocess.run(command + ['--waive', 'introduction'],
                            capture_output=True, text=True)
    assert waived.returncode == 0, waived.stdout


def test_optional_story_seeds_checks_are_caught():
    card = character('card-format.md')
    assert_rejected(check_seed_checks, mutate(
        card, '**Story Seeds entries:**',
        '**Story Seeds entries (when included):**'))
    assert_rejected(check_seed_checks, mutate(
        card, 'a seed with no title', 'a long title'))
    assert_rejected(check_waiver_reach, card, mutate(
        character('SKILL.md'), 'both unless `introduction` is waived',
        'always'))


# 01-L120, 01-L765: the Introduction entry decides the first meeting

def check_entry_decides(card, skill):
    rule = flat(section(card, 'Story Seeds'))
    assert 'the introduction entry decides the first meeting' in rule
    assert 'optional, longer working-out' in rule
    assert 'correct the entry first' in rule
    assert 'introduction entry decides' in flat(section(skill, 'Story Notes'))


def test_the_introduction_entry_decides():
    check_entry_decides(character('card-format.md'), character('SKILL.md'))


def test_a_missing_order_of_correction_is_caught():
    assert_rejected(check_entry_decides, mutate(
        character('card-format.md'), 'correct the entry first',
        'correct either one'), character('SKILL.md'))


# 01-L751: the old section name is gone

def shipped_texts():
    for folder in ('skills', 'docs'):
        for base, _, names in os.walk(os.path.join(ROOT, folder)):
            for name in names:
                if name.endswith(('.md', '.json')):
                    yield read(base, name)


def check_no_story_beats(*texts):
    for text in texts:
        assert not re.search(r'Story\s+Beats?\b', text)


def test_the_old_section_name_is_gone():
    check_no_story_beats(*shipped_texts())


def test_the_old_section_name_is_caught():
    assert_rejected(check_no_story_beats, 'A Story\nBeat can reference it.')


# 01-L757: the ledger's Derived copies column takes plain words

def check_derived_copies(rules):
    bullet = next(line for line in rules.splitlines()
                  if line.startswith('- `Derived copies`'))
    assert 'plain words' in bullet
    assert 'no platform field name' in bullet
    for name in ('`appearance`', '`role`', 'spriteSets'):
        assert name not in bullet, name


def test_derived_copies_are_plain_words():
    check_derived_copies(standard())


def test_a_field_name_as_a_derived_copy_is_caught():
    assert_rejected(check_derived_copies, mutate(
        standard(), '"the exported role line"', '`role`'))


# 01-L758: relationship entries may state the character's own feelings

def check_feeling_exception(rules, guide):
    model = flat(section(rules, 'Style Model'))
    assert "the character's own feelings" in model
    assert 'what the feeling makes the character do' in model
    assert 'never states what the other person thinks or feels' in model
    bare = 'she trusts jonas more than she admits, and resents that she does.'
    for text in (rules, guide):
        assert bare not in flat(text)
    assert 'writing-style.md`, style model' in flat(guide)


def test_the_relationship_exception_is_stated():
    check_feeling_exception(style(), character('relationships.md'))


def test_a_feeling_with_no_behavior_as_right_is_caught():
    assert_rejected(check_feeling_exception, mutate(
        style(), ', resents that she does, and checks his work herself before '
        'she relies on it.', ', and resents that she does.'),
        character('relationships.md'))


# 01-L760: invented seeds, and the variety of relationships

def check_invented_seeds(card, rules, writer):
    seeds = flat(section(card, 'Story Seeds'))
    for part in ('`*(invented)*`', 'reads `invented` in the source cell',
                 'every invented seed as one list',
                 'removed with all its ledger rows',
                 'renumber the rows of every later seed',
                 'run both check scripts again'):
        assert part in seeds, part
    gap = flat(section(rules, 'The gap rule'))
    assert 'with one exception: a story seed may be invented' in gap
    bulk = flat(writer)
    assert 'do not invent it' in bulk
    assert 'the one exception is a story seed' in bulk
    assert 'every other claim stays under the rule above' in bulk


def invented_texts():
    return [character('card-format.md'), standard(),
            read('agents', 'writer.md')]


def test_invented_seeds_are_marked_listed_and_struck_cleanly():
    check_invented_seeds(*invented_texts())


def test_a_gap_in_the_invented_seed_rule_is_caught():
    card, rules, writer = invented_texts()
    assert_rejected(check_invented_seeds, mutate(
        card, 'run\n  both check scripts again', 'leave it'), rules, writer)
    assert_rejected(check_invented_seeds, card, mutate(
        rules, ', with one exception', ', ever'), writer)
    assert_rejected(check_invented_seeds, card, rules, mutate(
        writer, 'The one exception is', 'An example is'))


def check_limits_go_to_the_human(guide, batch):
    limits = flat(section(guide, 'Archetype Distribution'))
    assert 'no archetype more than twice' in limits
    assert "neither the writer nor the session repairs it" in limits
    for text in (guide, batch):
        low = flat(text)
        assert 'fix any that does' not in low
        assert 'change what one of them is' not in low
        assert 'changing the relationship so' not in low
    batch_low = flat(batch)
    assert 'more than 2x' not in batch_low
    assert 'this step does not repair it' in batch_low


def test_an_archetype_limit_goes_to_the_human():
    check_limits_go_to_the_human(character('relationships.md'),
                                 character('automated-workflow.md'))


def test_a_repair_of_an_archetype_limit_is_caught():
    guide = character('relationships.md')
    batch = character('automated-workflow.md')
    assert_rejected(check_limits_go_to_the_human, guide + (
        '\nNo archetype may appear more than twice, fix any that does.\n'),
        batch)
    assert_rejected(check_limits_go_to_the_human, guide, mutate(
        batch, 'this step does not repair it', 'repair it'))
