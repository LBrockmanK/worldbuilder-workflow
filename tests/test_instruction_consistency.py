"""Tests that the instruction files, the type roster and the check scripts
state the same rules.

Each check is one function over the text it reads, so the same function runs on
the real files and on a mutation that puts an old conflict back.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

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


def accepted_waivers(tree):
    """The `WAIVER_TYPE` mapping of a parsed script."""
    return next(
        ast.literal_eval(node.value) for node in tree.body
        if isinstance(node, ast.Assign)
        and node.targets[0].id == 'WAIVER_TYPE')


def check_waiver_names(script):
    """The waiver names the script's own description lists are the ones it
    accepts, and none waives the optional layer."""
    tree = ast.parse(script)
    accepted = accepted_waivers(tree)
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
    assert ('the session that dispatched the workers writes the returned '
            "items into that character's entry of the cast plan") in rule
    assert 'a worker writes nothing outside its own notes' in rule
    assert ('a person with no entry in the cast plan gets none made: the '
            "session keeps the note in the item's record and lists it for the "
            'human') in rule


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


def test_a_worker_that_writes_the_cast_plan_is_caught():
    guide = character('relationships.md')
    assert_rejected(check_displaced_content, mutate(
        guide, 'The session that dispatched the workers writes the returned',
        'Each worker writes its own returned'))
    assert_rejected(check_displaced_content, mutate(
        guide, ' A worker writes nothing outside its own notes.', ''))
    assert_rejected(check_displaced_content, mutate(
        guide, 'gets none made', 'gets one made'))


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


def check_verification_pass(skill, batch, step):
    rule = flat(section(skill, 'Source isolation'))
    assert 'isolation binds the drafting of entries' in rule
    assert 'a verification pass reads the whole card' in rule
    assert 'does not rewrite the core sections' in rule
    assert 'verification pass' in flat(section(batch, 'Creative step'))
    assert 'verification pass' in flat(section(batch, 'For the character itself'))
    start = flat(section(step, 'How a creative step starts'))
    assert "except as the character skill's source isolation says" in start


def test_the_full_card_read_is_a_separate_pass():
    check_verification_pass(character('SKILL.md'),
                            character('automated-workflow.md'), creative())


def test_an_isolation_with_no_later_read_is_caught():
    skill, batch = character('SKILL.md'), character('automated-workflow.md')
    step = creative()
    assert_rejected(check_verification_pass, mutate(
        skill, 'Isolation binds the drafting of entries.', ''), batch, step)
    assert_rejected(check_verification_pass, skill, mutate(
        batch, '; the verification pass reads the whole card', ''), step)
    assert_rejected(check_verification_pass, skill, batch, mutate(
        step, ", except as the character skill's Source isolation says", ''))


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
        assert not re.search(r'\b(confident|doubts|feels|afraid|nervous|angry)\b',
                             entry, re.I), entry


def check_background_examples(card):
    for entry in examples(card, 'Background'):
        assert not re.search(r'\b(not|never|without|lacks|no)\b', entry,
                             re.I), entry
        result = entry.split('\u2192')[1]
        assert not re.search(r'\b(only|keeps|stays|stayed|avoids|refuses|always'
                             r'|usually|often|whenever)\b', result, re.I), entry


def test_every_body_example_is_one_sentence():
    check_body_examples(character('card-format.md'))


def test_a_two_sentence_body_example_is_caught():
    assert_rejected(check_body_examples, mutate(
        character('card-format.md'), 'finds a wall or corner and',
        'finds a wall or corner. She'))


def test_an_internal_state_in_a_body_example_is_caught():
    assert_rejected(check_body_examples, mutate(
        character('card-format.md'), 'when he explains his trade',
        'when he is confident'))


def test_background_examples_have_no_negative_construction():
    check_background_examples(character('card-format.md'))


def test_a_negative_background_example_is_caught():
    assert_rejected(check_background_examples, mutate(
        character('card-format.md'), 'was the day she left',
        'was never made'))


def test_a_behavioral_background_result_is_caught():
    for new, old in (
            ('was the day she left', 'is why she keeps away'),
            ("holds a scribe's licence and reads legal documents in 2 languages",
             'writes legal documents only for friends')):
        assert_rejected(check_background_examples,
                        mutate(character('card-format.md'), new, old))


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

def slop_patterns(checklist):
    """One pattern for each quoted phrase of the checklist's bullet lines. A
    bracketed placeholder stands for up to 4 words. The advice lines that
    start with "Fix:" list replacements and are no bullet."""
    found = []
    for line in checklist.splitlines():
        if not line.startswith('- '):
            continue
        for phrase in re.findall(r'"([^"]+)"', line):
            parts = re.split(r'(\[[^\]]*\])', phrase.rstrip(','))
            found.append(re.compile(r'(?<![\w])' + ''.join(
                r'\S+(?: \S+){0,3}?' if part.startswith('[') else
                re.escape(part) for part in parts) + r'(?![\w])', re.I))
    assert len(found) > 40
    return found


def approved_examples(guide, card):
    found = re.findall(r'"([^"]+)" is perspective', guide)
    found += re.findall(r'^```\n(.*?)^```', guide, re.M | re.S)
    for heading in ('Background', 'Body', 'Soul'):
        found += examples(card, heading)
    assert len(found) > 8
    return found


def check_examples_without_slop(guide, card):
    patterns = slop_patterns(read('docs', 'slop-phrases.md'))
    for text in approved_examples(guide, card):
        for pattern in patterns:
            assert not pattern.search(' '.join(text.split())), (
                pattern.pattern, text)


def test_approved_examples_use_no_listed_phrase():
    assert '"reads [X] as"' in read('docs', 'slop-phrases.md')
    check_examples_without_slop(character('relationships.md'),
                                character('card-format.md'))


def test_a_listed_phrase_in_an_example_is_caught():
    assert_rejected(check_examples_without_slop, mutate(
        character('relationships.md'), 'She takes his visits',
        'She reads his visits'), character('card-format.md'))


@pytest.mark.parametrize('phrase', [
    'She has no language for it.', 'She carries grief.',
    'There is something cold about him.', 'The dock serves as her home.'])
def test_each_group_of_listed_phrases_is_caught(phrase):
    assert_rejected(check_examples_without_slop, mutate(
        character('relationships.md'), 'She takes his visits',
        phrase + ' She takes his visits'), character('card-format.md'))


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
                    'no scenario prose',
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
    assert_rejected(check_seed_checks, mutate(
        card, 'no scenario prose, one sentence', 'one sentence'))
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
    assert 'the one exception' not in model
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


def test_an_exception_called_the_only_one_is_caught():
    assert_rejected(check_feeling_exception, mutate(
        style(), '**Relationship entries.**',
        '**Relationship entries are the one exception.**'),
        character('relationships.md'))


# 01-L760: invented seeds, and the variety of relationships

def check_invented_seeds(card, rules, writer):
    seeds = flat(section(card, 'Story Seeds'))
    for part in ('`*(invented)*`', 'reads `invented` in the source cell',
                 'every invented seed as one list',
                 'removed with all its ledger rows',
                 'renumber the rows of every later seed',
                 'run the check scripts on the final state, with the '
                 'replacement or the waiver in place',
                 '`check_notes.py` always',
                 '`check_coverage.py` when the note has a coverage ledger',
                 'replace the entry, or have the item\'s specification waive '
                 '`introduction`',
                 'the human answers in the revision step'):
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
        card, 'run the check scripts on the final state', 'leave it'),
        rules, writer)
    assert_rejected(check_invented_seeds, mutate(
        card, '`check_coverage.py`\n  when the note has a coverage ledger',
        '`check_coverage.py`'), rules, writer)
    assert_rejected(check_invented_seeds, mutate(
        card, "replace the\n  entry, or have the item's Specification waive",
        'keep the\n  entry, or waive'), rules, writer)
    assert_rejected(check_invented_seeds, card, mutate(
        rules, ', with one exception', ', ever'), writer)
    assert_rejected(check_invented_seeds, card, rules, mutate(
        writer, 'The one exception is', 'An example is'))


def check_limits_go_to_the_human(guide, batch):
    limits = flat(section(guide, 'Archetype Distribution'))
    assert 'no archetype more than twice' in limits
    assert 'community thread once' in limits
    assert ('a likeness the human keeps is recorded in the item with the '
            'answer and passes the check') in limits
    assert "neither the writer nor the session repairs it" in limits
    for text in (guide, batch):
        low = flat(text)
        assert 'fix any that does' not in low
        assert 'change what one of them is' not in low
        assert 'changing the relationship so' not in low
    batch_low = flat(batch)
    assert 'more than 2x' not in batch_low
    assert 'this step does not repair it' in batch_low


def check_critic_reads_limits(card, critic):
    listed = checks_of_card(card)
    assert 'archetype limits (`relationships.md`, archetype distribution' in listed
    assert ('a count over a limit with no recorded answer of the human; '
            'always `escalate`') in listed
    inputs = flat(section(critic, 'Inputs'))
    assert 'likeness the human kept' in inputs
    assert 'also when source material replaces the interview' in inputs


def checks_of_card(card):
    return flat(section(card, 'Checks'))


def test_the_critic_checks_the_archetype_limits():
    check_critic_reads_limits(character('card-format.md'), review())


def test_a_critic_without_the_limits_is_caught():
    card = character('card-format.md')
    assert_rejected(check_critic_reads_limits, mutate(
        card, 'always `escalate`', 'as the critic sees fit'), review())
    assert_rejected(check_critic_reads_limits, mutate(
        card, '- Archetype limits', '- Other limits'), review())
    assert_rejected(check_critic_reads_limits, card, mutate(
        review(), 'also when source material replaces the interview', 'only'))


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
    assert_rejected(check_limits_go_to_the_human, mutate(
        guide, 'Community Thread once', 'Community Thread twice'), batch)
    assert_rejected(check_limits_go_to_the_human, mutate(
        guide, 'and passes the check from then on', 'and fails'), batch)


# R3.F35: the whole strike policy stands in the card format alone
def check_callers_cite_the_seed_policy(step, writer):
    for text in (flat(section(step, 'Hand on')),
                 flat(section(step, 'Revision step')),
                 flat(writer.split('The one exception is', 1)[1])):
        for part in ('keep or strike', 'ledger and the scripts',
                     'takes `complete`. every other'):
            assert part not in text, part
        assert 'card-format.md`' in text


def test_the_callers_cite_the_seed_policy():
    check_callers_cite_the_seed_policy(creative(), read('agents', 'writer.md'))


def test_a_caller_that_restates_the_seed_policy_is_caught():
    writer = read('agents', 'writer.md')
    assert_rejected(check_callers_cite_the_seed_policy, mutate(
        creative(), 'as one list (', 'as one list to keep or strike each ('),
        writer)
    assert_rejected(check_callers_cite_the_seed_policy, mutate(
        creative(), 'a struck seed included,',
        'and follow up the ledger and the scripts,'), writer)


# R3.F3: an invented seed is answered in the revision step
def check_checklist_waits_for_the_answer(skill):
    listed = flat(section(skill, 'Completion Checklist'))
    assert 'marked, listed for the human and answered' not in listed
    assert "marked and listed in the step's return" in listed
    assert 'the answer comes in the revision step, before `complete`' in listed


def test_the_checklist_does_not_ask_for_the_answer():
    check_checklist_waits_for_the_answer(character('SKILL.md'))


def test_a_checklist_that_asks_for_the_answer_is_caught():
    assert_rejected(check_checklist_waits_for_the_answer, mutate(
        character('SKILL.md'), "marked and listed in the step's return",
        'marked, listed for the human and answered'))


# R3.F13: the export removes the working mark whole
def check_invented_mark_removed(assembly):
    text = flat(assembly)
    assert 'the one removal of content' not in text
    assert ('`*(invented)*` after a story seeds title, which is removed '
            'whole') in text
    assert '`*(invented)*` is removed whole' in flat(
        section(assembly, 'Self-Check'))


def card_assembly():
    return read('skills', 'worldbuilder-ainime-export', 'card-assembly.md')


def test_the_export_removes_the_invented_mark():
    check_invented_mark_removed(card_assembly())


def test_an_export_that_keeps_the_invented_mark_is_caught():
    assert_rejected(check_invented_mark_removed, mutate(
        card_assembly(), 'which is removed whole', 'which ships'))
    assert_rejected(check_invented_mark_removed, mutate(
        card_assembly(), '`*(invented)*` is removed whole', 'kept'))


# -- the other note types, the critic and the completion tag ---------------

ENTITY_TYPES = ('character', 'concept', 'event', 'faction', 'location',
                'story')


def skill_text(name):
    return read('skills', 'worldbuilder-' + name, 'SKILL.md')


def note_format(name):
    return read('skills', 'worldbuilder-' + name, 'note-format.md')


def creative():
    return read('skills', 'creative-step.md')


def review():
    return read('skills', 'worldbuilder-review', 'SKILL.md')


def context():
    return read('CONTEXT.md')


def checks(document):
    return flat(section(section(document, 'Review criteria'), 'Checks'))


# 01-L118: the creative step's waivers are the script's

def check_creative_waivers(step, script):
    named = re.search(r'checks that the note\'s work item waives in its '
                      r'specification: (.*?)\.', flat(step)).group(1)
    accepted = accepted_waivers(ast.parse(script))
    assert set(re.findall(r'`([\w-]+)`', named)) == set(accepted)


def test_the_creative_step_names_the_waivers_the_script_accepts():
    check_creative_waivers(creative(), read('scripts', 'check_notes.py'))


def test_a_retired_waiver_in_the_creative_step_is_caught():
    assert_rejected(check_creative_waivers, mutate(
        creative(), '`concept-aliases`', '`concept-layer`, `concept-aliases`'),
        read('scripts', 'check_notes.py'))


# 01-L118: layer is optional, and layer rules apply only where one exists

def check_layer_optional(fmt, skill, words):
    for text in (fmt, skill, words):
        low = flat(text)
        assert 'required on a concept' not in low
        assert '`layer`, `aliases`' not in low
        assert '`layer` set and' not in low
    for line in (fmt + '\n' + skill).splitlines():
        low = line.lower()
        if 'layer rationale' in low or 'layer tone' in low:
            assert re.search(r'(has|with) (a |no )?`layer`', low), line
    assert '`layer` is optional' in flat(fmt)


def layer_texts():
    return [note_format('concept'), skill_text('concept'), context()]


def test_layer_is_optional_in_the_instructions():
    check_layer_optional(*layer_texts())


def test_a_required_layer_in_the_instructions_is_caught():
    fmt, skill, words = layer_texts()
    assert_rejected(check_layer_optional, fmt, skill,
                    words + '\nRequired on a concept.\n')
    assert_rejected(check_layer_optional, fmt + '\n- **Layer rationale:** why.\n',
                    skill, words)
    assert_rejected(check_layer_optional, fmt,
                    skill + '\n- [ ] Correct layer tone\n', words)


# 01-L109: every mandatory body part has a check

BODY_CHECKS = {
    'concept': ('lore content written',),
    'event': ('origin stated',),
    'faction': ('founding stated',),
    'story': ('no where', 'no when', 'who else is present',
              'no circumstances'),
}


def check_body_checks(name, fmt):
    for phrase in BODY_CHECKS[name]:
        assert phrase in checks(fmt), phrase


def test_every_mandatory_body_part_is_checked():
    for name in BODY_CHECKS:
        check_body_checks(name, note_format(name))


def test_a_dropped_body_check_is_caught():
    for name, old in (('concept', 'Lore content written'),
                      ('event', 'Origin stated'),
                      ('faction', 'Founding stated'),
                      ('story', 'who else is present')):
        fmt = note_format(name)
        start = fmt.index('## Review criteria')
        assert_rejected(check_body_checks, name,
                        fmt[:start] + mutate(fmt[start:], old, 'x'))


# 01-L110: each description rule lives in its format document

# for each type: what its description rule says, and what its Checks line says
DESCRIPTION_PARTS = {
    'concept': (('what this piece of world knowledge is',
                 'when it matters in scenes'),
                ('what the knowledge is', 'when it matters in scenes')),
    'event': (('what this event does to the community', 'not what it is'),
              ('what the event is and not what it does to the community',)),
    'faction': (('what it does to scenes',
                 'what a player can expect from any member'),
                ('what a player meets in scenes',)),
    'location': (('what makes it distinctive', 'not a physical description'),
                 ('physical description', 'design rationale')),
}


def description_line(text, start):
    found = [line for line in text.splitlines() if line.startswith(start)]
    assert found, start
    return flat(found[0])


def check_description_home(name, fmt, skill):
    rule = description_line(fmt, '**Description.**')
    listed = description_line(
        section(section(fmt, 'Review criteria'), 'Checks'),
        '- Description (this document')
    assert '**description.** 1–2 sentences' in rule
    rule_parts, check_parts = DESCRIPTION_PARTS[name]
    for part in rule_parts:
        assert part in rule, part
    for part in check_parts:
        assert part in listed, part
    line = next(line for line in skill.splitlines()
                if line.startswith('**Description field:**'))
    assert 'note-format.md' in line
    assert 'sentences' not in line


DESCRIBED = tuple(DESCRIPTION_PARTS)


def test_each_description_rule_is_in_its_format_document():
    for name in DESCRIBED:
        check_description_home(name, note_format(name), skill_text(name))
    assert 'one-line summary' not in flat(context())


def test_a_description_rule_left_in_a_skill_is_caught():
    for name in DESCRIBED:
        fmt, skill = note_format(name), skill_text(name)
        assert_rejected(check_description_home, name, mutate(
            fmt, '- Description (this document', '- Name (this document'),
            skill)
        assert_rejected(check_description_home, name, fmt, mutate(
            skill, '**Description field:**',
            '**Description field:** 1–2 sentences,'))


def test_a_description_rule_without_its_own_requirement_is_caught():
    for name in DESCRIBED:
        fmt, skill = note_format(name), skill_text(name)
        start = fmt.index('## Review criteria')
        for part in DESCRIPTION_PARTS[name][0]:
            old = next(m.group(0) for m in [re.search(
                re.escape(part), fmt[:start], re.I)] if m)
            assert_rejected(check_description_home, name,
                            mutate(fmt[:start], old, 'x') + fmt[start:], skill)
        for part in DESCRIPTION_PARTS[name][1]:
            old = re.search(re.escape(part), fmt[start:], re.I).group(0)
            assert_rejected(check_description_home, name,
                            fmt[:start] + mutate(fmt[start:], old, 'x'), skill)


# R3.F14: the description check yields to its waiver
def check_waived_description(fmt, skill):
    listed = description_line(
        section(section(fmt, 'Review criteria'), 'Checks'),
        '- Description (this document')
    assert 'unless `concept-description` is waived' in listed
    assert 'filled or waived' in flat(section(skill, 'Concept Note Lifecycle'))


def test_a_waived_concept_description_is_accepted():
    check_waived_description(note_format('concept'), skill_text('concept'))


def test_a_description_check_that_ignores_its_waiver_is_caught():
    fmt, skill = note_format('concept'), skill_text('concept')
    assert_rejected(check_waived_description, mutate(
        fmt, ', unless `concept-description` is waived.', '.'), skill)
    assert_rejected(check_waived_description, fmt, mutate(
        skill, 'filled or waived', 'filled in'))


# R3.F32: the description examples follow the no-em-dash rule
def check_description_examples(*formats):
    found = [example for fmt in formats
             for example in re.findall(r'^\*\*Description\.\*\*.*?Example: "([^"]*)"',
                                       fmt, re.M)]
    assert found
    for example in found:
        assert '\u2014' not in example, example


def test_no_description_example_holds_an_em_dash():
    check_description_examples(*map(note_format, DESCRIBED))


def test_an_em_dash_in_a_description_example_is_caught():
    assert_rejected(check_description_examples, mutate(
        note_format('event'), 'distances. Introductions',
        'distances \u2014 introductions'))


# 01-L111: the ingestion review names every blocking check

def check_ingestion_review(skill):
    block = flat(section(skill, 'Review'))
    for part in ('per-piece provenance', 'source absence notes',
                 'source map', 'asset inventory', 'sweep is complete'):
        assert part in block, part


def test_the_ingestion_review_names_every_blocking_check():
    check_ingestion_review(skill_text('source-ingestion'))


def test_an_ingestion_review_without_a_check_is_caught():
    assert_rejected(check_ingestion_review, mutate(
        skill_text('source-ingestion'), 'the asset inventory', 'the rest'))


# 01-L764: a source is a link

def check_source_links(skill):
    block = skill.split('```yaml', 1)[1].split('```', 1)[0]
    entry = block.split('sources:', 1)[1].strip().splitlines()[0]
    assert re.match(r'- "\[[^\]]+\]\(<?[^)]+>?\)"$', entry), entry
    assert 'as a link to its file or web page' in flat(skill)


def test_ingestion_writes_sources_as_links():
    check_source_links(skill_text('source-ingestion'))


def test_a_bare_source_path_is_caught():
    skill = skill_text('source-ingestion')
    start = skill.index('  - "[')
    end = skill.index('\n', start)
    assert_rejected(check_source_links,
                    skill[:start] + '  - <source path>' + skill[end:])


# 01-L117: no skill promises an export the field map lacks

def check_export_promises(faction, location, export):
    assert 'faction notes in `notes/`' not in flat(export)
    assert 'faction notes are not exported yet' in flat(faction)
    assert 'picture prompts' in flat(location)
    assert 'other text is not exported yet' in flat(location)
    for text in (faction, location):
        assert 'export skills derive' not in flat(text)


def export_texts():
    return [skill_text('faction'), skill_text('location'),
            skill_text('ainime-export')]


def test_no_skill_promises_a_missing_export_step():
    check_export_promises(*export_texts())


def test_a_promised_faction_export_is_caught():
    faction, location, export = export_texts()
    assert_rejected(check_export_promises, faction + (
        '\nExport skills derive their output from this note.\n'),
        location, export)


# 01-L107: the critic reads back what the writer reads back

def readback_sections(text):
    found = re.search(r'(?:every|each) (background[^.]*?) entr(?:y|ies) against',
                      flat(text))
    assert found, 'no readback'
    return set(re.split(r', | and ', found.group(1)))


def check_critic_readback(critic, rules):
    phase = section(critic, 'Phase 2: Review')
    assert readback_sections(phase) == readback_sections(
        section(rules, 'The evidence readback'))
    assert 'not itself reviewed' in flat(phase)
    assert re.search(r'for a note with a coverage ledger, read each [^.]*? '
                     r'entry against the evidence its ledger row cites',
                     flat(phase))


def test_the_critic_reads_back_the_same_sections():
    check_critic_readback(review(), standard())


def test_a_narrower_critic_readback_is_caught():
    assert_rejected(check_critic_readback, mutate(
        review(), 'Background, Soul and Voice / Dialogue',
        'Background and Soul'), standard())


@pytest.mark.parametrize('old, new', [
    ('read each Background', 'do not read each Background'),
    ('against the evidence its ledger row cites',
     "against the card's own wording"),
])
def test_a_readback_that_reads_no_evidence_is_caught(old, new):
    assert_rejected(check_critic_readback,
                    mutate(review(), old, new), standard())


# R3.F6: findings on one text carry one shared repair
def check_shared_repair(critic, step):
    report = flat(section(critic, 'Phase 4: Write the report'))
    assert 'findings on the same text carry the same **quoted text**' in report
    assert 'the same **repair text**, which settles them all' in report
    assert 'if one of them is `escalate`, they all are' in report
    assert 'findings that share both texts are one replacement' in flat(
        section(step, 'Revision step'))


def test_findings_on_one_text_carry_one_repair():
    check_shared_repair(review(), creative())


def test_findings_that_break_each_other_are_caught():
    assert_rejected(check_shared_repair, mutate(
        review(), 'the same **Repair text**, which settles them all',
        'its own **Repair text**'), creative())
    assert_rejected(check_shared_repair, review(), mutate(
        creative(), ' Findings that share both texts are one replacement.', ''))


# 01-L119, 01-L120, 01-L765: the introduction note

def check_introduction_note(fmt, words):
    rule = flat(section(fmt, 'Frontmatter'))
    assert "parent of an introduction is the character's own note" in rule
    listed = checks(fmt)
    assert "another character's note" in listed
    assert 'agreement with the introduction entry' in listed
    assert 'corrected after it' in flat(fmt)
    assert "the character's own note for an introduction" in flat(words)


def test_the_introduction_note_has_one_parent_and_follows_the_entry():
    check_introduction_note(note_format('story'), context())


def test_an_introduction_note_without_its_parent_is_caught():
    fmt = note_format('story')
    assert_rejected(check_introduction_note, mutate(
        fmt, "another character's note", 'a note'), context())
    assert_rejected(check_introduction_note, fmt, mutate(
        context(), "the character's own note for an introduction",
        'any note'))


# 01-L122, 01-L761: when the completion tag is set and lost

def check_no_tag_at_self_check(*texts):
    early = re.compile(r'(mark (it|the note) `complete`|takes `complete`)'
                       r' when [^.]*self-check')
    for text in texts:
        assert not early.search(flat(text))


def tagging_texts():
    return [creative(), context()] + [skill_text(n) for n in ENTITY_TYPES]


def test_no_document_sets_the_tag_at_the_self_check():
    check_no_tag_at_self_check(*tagging_texts())
    for name in ENTITY_TYPES:
        text = flat(skill_text(name))
        assert 'ready for the critic' in text, name
        assert '`../creative-step.md`, closure' in text, name


def test_a_tag_at_the_self_check_is_caught():
    assert_rejected(check_no_tag_at_self_check, creative() + (
        '\nMark it `complete` when the entity skill\'s self-check passes.\n'))


def check_closure(step):
    rule = flat(section(step, 'Closure'))
    for part in ('at the end of the revision step', 'no escalated finding',
                 'written in bulk', 'takes the tag off in the same edit',
                 'takes the tag again only after the critic has read',
                 'a corrected spelling or a repaired link is not'):
        assert part in rule, part


def test_closure_states_when_the_tag_is_set_and_lost():
    check_closure(creative())


def test_a_tag_that_survives_an_edit_is_caught():
    assert_rejected(check_closure, mutate(
        creative(), 'takes the tag off in the same edit', 'keeps the tag'))


def check_context_tags(words):
    rule = flat(section(words, 'Status lifecycle'))
    assert '`project/direction.md`' in rule
    assert 'prerequisites' in rule
    assert '`skills/creative-step.md`, closure' in rule


def test_the_word_list_names_the_direction_document_and_cites_closure():
    check_context_tags(context())


def test_a_word_list_without_the_direction_document_is_caught():
    assert_rejected(check_context_tags, mutate(
        context(), 'and `project/direction.md` take', 'takes'))


def check_bulk_tag(step):
    rule = flat(section(step, 'Closure'))
    assert ('a note takes `complete` at the end of the revision step, after '
            "the critic's report is applied") in rule
    assert ("a world note written in bulk under a work item's plan takes it "
            "after that item's review of the note and its corrections") in rule


def test_the_bulk_route_tags_after_the_review():
    check_bulk_tag(creative())


def test_a_tag_at_the_self_check_on_either_route_is_caught():
    assert_rejected(check_bulk_tag, mutate(
        creative(), "takes it after that item's review of the note and its "
        'corrections', 'takes it after the self-check'))


COMPLETION_ENTRIES = ('Concept and event notes complete',
                      'Story notes complete', 'Location notes complete',
                      'Faction notes complete', 'Character notes complete')


def check_phases_ask_for_the_tag(skill):
    for title in COMPLETION_ENTRIES:
        entry = flat(next(line for line in skill.splitlines()
                          if line.startswith(f'**{title}**')))
        assert '`complete` (`../creative-step.md`, closure)' in entry, title
        assert 'self-check' not in entry, title


def test_the_phase_criteria_ask_for_the_tag():
    check_phases_ask_for_the_tag(foundation())


def test_a_phase_closed_on_the_self_check_is_caught():
    for title in COMPLETION_ENTRIES:
        skill = foundation()
        start = skill.index(f'**{title}**')
        assert_rejected(check_phases_ask_for_the_tag, skill[:start] + mutate(
            skill[start:], 'is `complete` (`../creative-step.md`, Closure)',
            'passes the self-check'))


# 01-L760: the creative step returns invented seeds and applies the answers

def check_step_returns_seeds(step):
    hand_on = flat(section(step, 'Hand on'))
    assert 'every invented story seed as one list' in hand_on
    revision = flat(section(step, 'Revision step'))
    assert 'struck seed' in revision
    assert 'card-format.md`, story seeds' in revision


def test_the_creative_step_returns_invented_seeds():
    check_step_returns_seeds(creative())


def test_a_step_that_drops_the_seed_list_is_caught():
    assert_rejected(check_step_returns_seeds, mutate(
        creative(), 'every invented Story Seed as one list', 'nothing else'))


# -- foundation, direction, export text and repository documents ------------

def foundation():
    return skill_text('world-foundation')


def export():
    return skill_text('ainime-export')


def procedure():
    return read('skills', 'worldbuilder-ainime-export', 'export-procedure.md')


# 01-L96: no scope question and no flag (foundation half)

def check_no_intimate_question(skill):
    assert 'intimate' not in flat(skill)


def test_the_foundation_asks_no_intimate_question():
    check_no_intimate_question(foundation())


def test_a_returned_scope_question_is_caught():
    assert_rejected(check_no_intimate_question,
                    foundation() + '\n### Intimate-dynamics scope\n')


# 01-L111: the export review names every blocking check

def check_export_review(skill):
    block = flat(section(skill, 'Review'))
    for part in ('pre-flight check', 'can-this-ever-fire detection',
                 'derived-output check', 'two-part audit'):
        assert part in block, part


def test_the_export_review_names_every_blocking_check():
    check_export_review(export())


def test_an_export_review_without_the_audit_is_caught():
    skill = export()
    start = skill.index('## Review\n')
    assert_rejected(check_export_review, skill[:start] + mutate(
        skill[start:], 'two-part audit', 'rest'))


# 01-L118: a concept with no layer gets no day (export half)

def check_lore_day_without_layer(skill, steps):
    assert '`layer` set' not in flat(skill)
    lore = flat(section(skill, 'Lorebook Entries'))
    assert 'a concept with no `layer` gets no `availablefromday`' in lore
    assert 'name each such concept in the export report' in lore
    line = next(line for line in steps.splitlines()
                if line.startswith('- [ ] `availableFromDay` is set'))
    assert 'whose concept note has a `layer`' in line
    assert 'names each such concept' in line


def test_the_export_gives_a_concept_with_no_layer_no_day():
    check_lore_day_without_layer(export(), procedure())


def test_a_required_layer_at_export_is_caught():
    assert_rejected(check_lore_day_without_layer,
                    export() + '\nConcept notes written with `layer` set\n',
                    procedure())
    assert_rejected(check_lore_day_without_layer, export(), mutate(
        procedure(), 'whose concept note has a `layer`', 'in the file'))


# 01-L121: every section a skill calls required is in the direction structure

def check_direction_structure(story, skill):
    structure = section(story, 'Ongoing Story Direction')
    for title in ('Quiet scenes', 'Opening arc sketch'):
        section(structure, title)
    complete = flat(next(line for line in skill.splitlines()
                         if line.startswith('**Direction complete**')))
    assert 'quiet scenes' in complete
    assert 'opening arc sketch' in complete


def test_the_direction_structure_holds_every_required_section():
    check_direction_structure(skill_text('story'), foundation())


def test_a_direction_structure_without_quiet_scenes_is_caught():
    assert_rejected(check_direction_structure, mutate(
        skill_text('story'), '### Quiet scenes', '### Loud scenes'),
        foundation())


# 01-L122: the direction document is tagged when the human confirms it

def check_direction_tagged(skill):
    assert re.search(r'`project/direction\.md`[^.]*human confirms[^.]*\. '
                     r'|human confirms[^.]*`project/direction\.md`',
                     flat(section(skill, 'Foundation Document')))
    assert 'set its status tag to `complete`' in flat(skill)
    assert 'do the same for `project/direction.md`' in flat(skill)


def test_the_direction_document_is_tagged_complete():
    check_direction_tagged(foundation())


def test_an_untagged_direction_document_is_caught():
    assert_rejected(check_direction_tagged, mutate(
        foundation(), 'Do the same for `project/direction.md`',
        'Leave `project/direction.md`'))


# 01-L123: the opening arc sketch goes when the arc note is complete

def check_arc_sketch(story, skill):
    rule = flat(section(story, 'Opening arc sketch'))
    for part in ('until the opening arc note is complete',
                 'removes the sketch', 'lists the removal',
                 'revision step', 'written in bulk',
                 '`../creative-step.md`, closure'):
        assert part in rule, part
    ready = flat(section(skill, 'Prerequisites'))
    assert ('once the opening arc note is `complete`, `project/direction.md` '
            'holds no sketch of the opening arc') in ready


def test_the_opening_arc_has_one_home():
    check_arc_sketch(skill_text('story'), export())


def test_a_sketch_that_stays_on_one_route_is_caught():
    assert_rejected(check_arc_sketch, mutate(
        skill_text('story'), 'written in bulk', 'written later'), export())


def test_a_sketch_removed_before_the_arc_note_is_complete_is_caught():
    assert_rejected(check_arc_sketch, mutate(
        skill_text('story'), 'until the opening arc note is complete',
        'until the opening arc note is written'), export())
    assert_rejected(check_arc_sketch, skill_text('story'), mutate(
        export(), 'Once the opening arc note is `complete`',
        'Once the opening arc note exists'))


# the phase entry for characters is read per character, not per cast member
def check_character_phase_entry(skill):
    entry = flat(next(line for line in skill.splitlines()
                      if line.startswith('**Character notes complete**')))
    assert "the character's note is `complete`" in entry
    assert 'cast plan' not in entry


def test_a_cast_member_may_have_no_note():
    check_character_phase_entry(foundation())


def test_a_note_required_for_the_whole_cast_is_caught():
    assert_rejected(check_character_phase_entry, mutate(
        foundation(), "the character's note is `complete`",
        'every character of the cast plan has a note; each note is '
        '`complete`'))


# 01-L124: every output "Foundation complete" asks for has a question

# each item of the entry, and the questions or sentences of the Interview that
# supply it; each answer the item needs has a phrase of its own
WRITTEN_FROM_ANSWERS = ('the builder writes setting summary, genre and tone, '
                        'community, world introduction and opening situation')
FOUNDATION_OUTPUTS = {
    'six foundational questions': ('the six foundational questions',),
    'setting summary': (WRITTEN_FROM_ANSWERS,),
    'genre': (WRITTEN_FROM_ANSWERS,),
    'inspirations and tonal': (
        'which source games and media inspire the world, and what is drawn '
        'from each?',
        'give the tonal inspirations, and what tone is borrowed from each?'),
    'tropes': ('tropes and themes recur',),
    'community': (WRITTEN_FROM_ANSWERS,),
    'world introduction': (WRITTEN_FROM_ANSWERS,),
    'opening situation': (WRITTEN_FROM_ANSWERS,),
    'locations list': ('which locations',),
    'art style': ('what art style',),
    'musical theme': ('what music',),
    'household clusters': (
        'how many household clusters', 'what is its function',
        'its internal tension', 'its trajectory', 'its narrative hook'),
    'named connection': ('its named connection to another household',),
}


def check_every_output_is_asked(skill):
    entry = next(line for line in skill.splitlines()
                 if line.startswith('**Foundation complete**'))
    asked = flat(section(skill, 'Interview'))
    for item in entry.split(':', 1)[1].split(';'):
        keys = [k for k in FOUNDATION_OUTPUTS if k in item.lower()]
        assert keys, 'no question for: ' + item
        for key in keys:
            for question in FOUNDATION_OUTPUTS[key]:
                assert question in asked, question


def test_every_foundation_output_is_asked():
    check_every_output_is_asked(foundation())


@pytest.mark.parametrize('old, new', [
    ('What music', 'What else'),
    ('; musical theme;', '; musical theme; a world map;'),
    ('- Which source games and media inspire the world, and what is drawn '
     'from each?\n', ''),
    ('give the tonal inspirations', 'are useful'),
    ('what is its function, ', ''),
    ('its internal tension, ', ''),
    ('its trajectory, ', ''),
    ('its narrative hook, ', ''),
    ('its named connection to another household', 'its name'),
])
def test_an_output_with_no_question_is_caught(old, new):
    assert_rejected(check_every_output_is_asked,
                    mutate(foundation(), old, new))


# 01-L125: the Wide phase waits for a complete direction document

def check_event_waits(event):
    rule = flat(section(event, 'Lifecycle'))
    assert 'written at any phase' not in rule
    assert 'proposed as a spin-off in any phase' in rule
    assert 'written once `project/direction.md` is `complete`' in rule


def test_an_event_note_waits_for_the_direction_document():
    check_event_waits(skill_text('event'))


def test_an_event_note_at_any_phase_is_caught():
    assert_rejected(check_event_waits, mutate(
        skill_text('event'), 'the note is written once `project/direction.md` '
        'is `complete`', 'Event notes can be written at any phase'))


def check_direction_comes_first(skill, story):
    parallel = flat(section(skill, 'Parallel execution'))
    assert ('once the foundation document and the direction document are both '
            '`complete`') in parallel
    assert 'once the foundation document is `complete`, concept' not in parallel
    overview = flat(section(story, 'Overview'))
    assert 'once the direction document is tagged `complete`' in overview
    assert 'once the direction document exists' not in overview


def test_the_wide_phase_waits_for_the_direction_document():
    check_direction_comes_first(foundation(), skill_text('story'))


def test_a_start_on_an_empty_direction_document_is_caught():
    assert_rejected(check_direction_comes_first, foundation(), mutate(
        skill_text('story'), 'is tagged `complete`, this', 'exists, this'))


# 01-L126: the archetype lists apply to worlds like cozy farm games

def check_archetype_scope(skill):
    rule = flat(section(skill, 'Cast Architecture'))
    assert 'takes after cozy farm games' in rule
    assert 'never as a gate' in rule
    assert 'cozy farm games' in flat(section(skill, 'Interview'))
    cover = skill.split('Coverage check before', 1)[1].split('\n###', 1)[0]
    always, conditional = cover.split('takes after cozy farm games', 1)
    for part in ('romance archetype slots', 'Non-romance archetypes',
                 'negative-track'):
        assert part in conditional and part not in always, part
    assert 'also weighs in on romance: all 6 romance archetype slots' in flat(
        conditional)
    assert ('the romance slots and the anti-redundancy check apply when such '
            'a world also weighs in on romance') in rule
    assert 'does it weigh in on romance?' in flat(section(skill, 'Interview'))


def test_the_archetype_lists_are_not_universal():
    check_archetype_scope(foundation())


def test_a_universal_archetype_gate_is_caught():
    assert_rejected(check_archetype_scope, mutate(
        foundation(), 'Every household has at least one character assigned',
        'All 6 romance archetype slots filled'))


@pytest.mark.parametrize('old, new', [
    ('When that world also weighs in on romance: all', 'All'),
    ('apply when such a world also weighs in on romance', 'always apply'),
    (', and does it weigh in on romance?', '?'),
])
def test_romance_slots_asked_of_a_world_without_romance_are_caught(old, new):
    assert_rejected(check_archetype_scope, mutate(foundation(), old, new))


# 01-L750: the trial method file is tracked, the results are not

def check_method_file_tracked(ignore, method):
    lines = ignore.split()
    assert 'trials/' not in lines
    assert lines.index('trials/*') < lines.index('!trials/METHODOLOGY.md')
    assert '.claude/research' not in method


def test_the_method_file_is_tracked():
    check_method_file_tracked(read('.gitignore'),
                              read('trials', 'METHODOLOGY.md'))


def test_an_ignored_method_file_is_caught():
    assert_rejected(check_method_file_tracked, mutate(
        read('.gitignore'), 'trials/*', 'trials/'),
        read('trials', 'METHODOLOGY.md'))


# 01-L753: sources go to the plugin's own ingestion skill

def check_ingestion_pointer(*texts):
    for text in texts:
        low = flat(text)
        assert 'run `scraibe:ingest`' not in low
        assert 'run `worldbuilder-source-ingestion` first' in low


def test_sources_go_to_the_plugins_ingestion_skill():
    check_ingestion_pointer(read('README.md'), foundation())


def test_a_pointer_to_the_general_ingest_is_caught():
    assert_rejected(check_ingestion_pointer, mutate(
        read('README.md'), 'Run `worldbuilder-source-ingestion` first',
        'Run `scraibe:ingest` first'), foundation())


# 01-L754: scraibe owns the listed services, the skills write the notes

def check_ownership(*texts):
    for text in texts:
        low = flat(text)
        assert 'document creation, frontmatter' not in low
        assert 'scraibe owns file management.' not in low
        assert ('frontmatter enforcement, status lifecycle, inbox, triage, '
                'audit') in low
        assert 'write notes directly' in low


def test_file_ownership_is_stated_one_way():
    check_ownership(read('README.md'), read('CLAUDE.md'), context())


def test_scraibe_creating_the_documents_is_caught():
    assert_rejected(check_ownership, read('README.md') + (
        '\nScraibe owns file management — document creation, frontmatter '
        'enforcement.\n'), read('CLAUDE.md'), context())


# 01-L757: only the export writes field names into a world's files

def check_overview_sentence(skill):
    rule = flat(section(skill, 'Overview'))
    assert "writes ainime-games field names into a world's files" in rule
    assert 'knows ainime-games field names' not in rule


def test_only_the_export_writes_field_names():
    check_overview_sentence(export())


def test_an_export_that_alone_knows_field_names_is_caught():
    assert_rejected(check_overview_sentence, mutate(
        export(), "writes ainime-games field names into a world's files",
        'knows ainime-games field names'))


# 01-L761: the export asks for the tag on every note type it reads

def source_cells(skill):
    table = section(skill, 'Field Map')
    cells = [line.split('|')[1].strip() for line in table.splitlines()
             if line.startswith('|')]
    return cells[2:]


def check_tag_prerequisite(skill):
    ready = flat(section(skill, 'Prerequisites'))
    line = re.search(r'every note in `notes/` of a type the field map names as '
                     r'a source \(([^)]*)\) is tagged `complete`', ready)
    assert line, 'no tag prerequisite'
    for cell in source_cells(skill):
        for name in ('character', 'concept', 'event', 'location', 'story',
                     'faction'):
            if re.search(name + r'( arc)? notes', cell):
                assert name in line.group(1), name
    assert 'the critic reads the note first' in ready


def test_the_export_asks_for_the_tag_on_every_source():
    check_tag_prerequisite(export())


def test_a_note_type_exported_without_the_tag_is_caught():
    skill = export()
    start = skill.index('## Prerequisites')
    assert_rejected(check_tag_prerequisite, skill[:start] + mutate(
        skill[start:], 'concept, ', ''))
    assert_rejected(check_tag_prerequisite, skill[:start] + mutate(
        skill[start:], 'story notes) is tagged `complete`',
        'story notes) is accepted without review'))


# 01-L763: which copy a correction goes to first

SOURCE_GROUPS = ('project/foundation.md', 'project/direction.md',
                 'story arc notes', 'intention story notes', 'event notes',
                 'concept notes', 'character notes', 'location notes',
                 'builder-specified', 'standard 13')


def check_which_copy(skill):
    # not `section`: a comment in the code block reads as a heading there
    updating = skill.split('## Updating an Existing Export', 1)[1]
    updating = updating.split('\n## ', 1)[0]
    assert 'every edit is made to it' not in flat(updating)
    assert 'is the source of truth' not in flat(updating)
    rule = section(updating, 'Which copy counts')
    covered = flat(' '.join(line.split('|')[1] for line in rule.splitlines()
                            if line.startswith('|')))
    for cell in source_cells(skill):
        groups = [g for g in SOURCE_GROUPS if g in cell.replace('`', '')]
        assert groups, cell
        for group in groups:
            assert group in covered.replace('`', ''), group
    body = flat(rule)
    for part in ('initialstoryarc', 'dailyplannerdirective',
                 'written only for the platform', '`--apply-all`',
                 'has a daily directive section', 'when it has none',
                 'do not run `--apply-all`',
                 'made only for the platform'):
        assert part in body, part


def test_the_export_says_which_copy_counts():
    check_which_copy(export())


def test_one_source_of_truth_for_every_edit_is_caught():
    skill = export()
    assert_rejected(check_which_copy, mutate(
        skill, '### Which copy counts',
        'Every edit is made to it.\n\n### Which copy counts'))
    start = skill.index('### Which copy counts')
    assert_rejected(check_which_copy, skill[:start] + mutate(
        skill[start:], '| concept notes', '| lore'))
    assert_rejected(check_which_copy, skill[:start] + mutate(
        skill[start:], '`--apply-all`', 'it'))
    assert_rejected(check_which_copy, skill[:start] + mutate(
        skill[start:], 'do not run `--apply-all`', 'run `--apply-all`'))


def which_copy_text(skill):
    updating = skill.split('### Which copy counts', 1)[1]
    return updating.split('\n## ', 1)[0]


# R3.F1: the story direction field also carries intentions
def check_direction_field(skill):
    rule = which_copy_text(skill)
    low = flat(rule)
    assert 'three of those fields can hold both kinds of content' in low
    bullet = flat(next(line for line in rule.splitlines()
                       if line.startswith('- **The story direction')))
    for part in ('`arcmanagerguidance`', 'intentions with no concrete trigger',
                 'the home of each is its intention story note',
                 'a carried intention in its note', 'do not apply it whole'):
        assert part in bullet, part
    assert 'any of these three fields' in low


def test_the_story_direction_field_is_mixed():
    check_direction_field(export())


def test_a_story_direction_field_applied_whole_is_caught():
    skill = export()
    assert_rejected(check_direction_field, mutate(
        skill, 'do not apply it whole', 'apply it whole'))
    assert_rejected(check_direction_field, mutate(
        skill, 'and the home of each is its intention story note',
        'each at home in its intention story note'))
    assert_rejected(check_direction_field, mutate(
        skill, 'Three of those fields', 'Two of those fields'))
    assert_rejected(check_direction_field, mutate(
        skill, 'any of these three fields', 'either of the first fields'))


# R3.F30: the arrival follows the foundation document, the arc its note
def check_opening_arc_owners(skill, story):
    rule = flat(which_copy_text(skill))
    assert ('the situation the player arrives into follows the foundation '
            "document's opening situation section. once the opening arc note "
            'exists, who is involved and what happens in the arc follow that '
            'note') in rule
    assert 'its facts follow the foundation document' not in rule
    row = flat(next(line for line in which_copy_text(skill).splitlines()
                    if line.startswith('| `project/foundation.md`: Opening')))
    assert 'once the opening arc note exists' in row
    sketch = flat(section(story, 'Opening arc sketch'))
    assert 'once the arc note exists' in sketch
    assert 'which copy counts' in sketch


def test_the_opening_arc_has_one_owner_for_each_fact():
    check_opening_arc_owners(export(), skill_text('story'))


def test_an_arc_fact_owned_by_the_foundation_alone_is_caught():
    story = skill_text('story')
    assert_rejected(check_opening_arc_owners, mutate(
        export(), 'who is involved and what happens in the arc follow that '
        'note. A manual', 'the foundation document decides. A manual'), story)
    assert_rejected(check_opening_arc_owners, export(), mutate(
        story, 'once the arc note exists', 'always'))


# R3.F2: the build inputs of a built world
def check_all_build_inputs(skill):
    bullet = flat(next(line for line in which_copy_text(skill).splitlines()
                       if line.startswith('- Content that exists only')))
    for part in ('which says which input holds what', '`art.json` for locations',
                 '`storylines/<game>/<character id>.txt`'):
        assert part in bullet, part


def test_every_build_input_is_named():
    check_all_build_inputs(export())


def test_a_build_input_left_out_is_caught():
    for old in ('`art.json` for locations, or ',
                'or `storylines/<game>/<character id>.txt`',
                ', which says which input holds what'):
        assert_rejected(check_all_build_inputs, mutate(export(), old, ''))


# R3.F19: the export review is given what its checks read
def check_export_review_inputs(skill):
    line = flat(next(line for line in skill.splitlines()
                     if line.startswith('- **Reference inputs:**')))
    for part in ('reference sheets', 'audit settings', 'audit reports',
                 '`audit/dispositions.json`', '`export-procedure.md`'):
        assert part in line, part


def test_the_export_review_gets_its_inputs():
    check_export_review_inputs(export())


def test_an_export_review_without_an_input_is_caught():
    assert_rejected(check_export_review_inputs, mutate(
        export(), 'the reference sheets; ', ''))


# R3.F20: an inspiration ships without its link
def check_plain_inspirations(skill):
    rule = flat(which_copy_text(skill))
    assert ('`inspirations` or `tonalinspirations` entry ships as plain text: '
            'a link ships as its title, without the address') in rule
    assert 'replace the link with its title in `world.json`' in rule


def test_an_inspiration_link_ships_as_its_title():
    check_plain_inspirations(export())


def test_a_shipped_link_is_caught():
    assert_rejected(check_plain_inspirations, mutate(
        export(), 'a link ships as its title, without the address',
        'a link ships as it stands'))


# 01-L764: an inspiration title is plain text unless a page or note exists

def check_title_links(skill):
    rule = flat(section(skill, 'Sections'))
    assert 'a title stays plain text' in rule
    assert 'only where a note or a web page for it exists' in rule


def test_an_inspiration_title_is_linked_only_where_a_page_exists():
    check_title_links(foundation())


def test_a_lost_link_rule_is_caught():
    assert_rejected(check_title_links, mutate(
        foundation(), 'A title stays plain text', 'A title is a link'))


# 01-L763: a built world corrects platform-only content in the build's inputs

def check_built_world_inputs(skill):
    updating = skill.split('### Which copy counts', 1)[1].split('\n## ', 1)[0]
    bullet = flat(next(line for line in updating.splitlines()
                       if line.startswith('- Content that exists only')))
    for part in ('`build-from-cards.md`', '`authored.json`', '`events.json`',
                 '`config.json`', 'never in the built `world.json`',
                 'the next build replaces it'):
        assert part in bullet, part


def test_a_built_world_is_corrected_in_the_build_inputs():
    check_built_world_inputs(export())


def test_an_edit_of_a_built_world_file_is_caught():
    skill = export()
    start = skill.index('- Content that exists only')
    end = skill.index('\n', start)
    assert_rejected(check_built_world_inputs, skill[:start] + (
        '- Content that exists only for the platform has its home in '
        '`world.json` and is edited there.') + skill[end:])


# 01-L123: removing the sketch does not untag the direction document

def check_sketch_removal_keeps_tag(story):
    assert ('removing the sketch does not take the `complete` tag off '
            '`project/direction.md`') in flat(section(story,
                                                      'Opening arc sketch'))


def test_removing_the_sketch_keeps_the_tag():
    check_sketch_removal_keeps_tag(skill_text('story'))


def test_a_sketch_removal_that_says_nothing_of_the_tag_is_caught():
    assert_rejected(check_sketch_removal_keeps_tag, mutate(
        skill_text('story'), 'does not take the `complete` tag',
        'takes the `complete` tag'))


# 01-L763: the diff script names no second rule on which copy wins

def check_diff_script_cites_the_rule(script):
    words = flat(ast.get_docstring(ast.parse(script)))
    assert 'source of truth' not in words
    assert 'the versioned file the archive is built from' in words
    assert 'which copy counts' in words


def test_the_diff_script_cites_which_copy_counts():
    check_diff_script_cites_the_rule(read('scripts', 'export_diff.py'))


def test_a_diff_script_that_calls_the_file_the_truth_is_caught():
    assert_rejected(check_diff_script_cites_the_rule, mutate(
        read('scripts', 'export_diff.py'), 'exports/ainime/world.json.',
        'exports/ainime/world.json.  That file is the source of truth.'))


# -- the writer's self-check agrees with the critic's Checks ----------------

SELF_CHECK = 'Self-Check Before Marking Complete'


def check_story_self_check(skill):
    block = flat(section(skill, SELF_CHECK + ' (arc, intention, introduction '
                                             'notes)'))
    assert 'preconditions named for arc and intention notes only' in block
    assert re.search(r'for an introduction note, each of its elements present '
                     r'and agreement with the character\'s introduction entry '
                     r'\(`note-format\.md`', block)


def check_concept_self_check(skill):
    assert 'the lore section is written (`note-format.md`, lore)' in flat(
        section(skill, SELF_CHECK))


def check_event_self_check(skill):
    assert ('the origin is written (`note-format.md`, what happens)'
            in flat(section(skill, SELF_CHECK)))


def test_the_story_self_check_follows_the_note_scope():
    check_story_self_check(skill_text('story'))


def test_preconditions_asked_of_every_story_note_are_caught():
    skill = skill_text('story')
    line = next(line for line in skill.splitlines()
                if 'preconditions named for arc' in line)
    assert_rejected(check_story_self_check, mutate(
        skill, line, '- [ ] State of affairs before player involvement '
        'stated; preconditions named (`note-format.md`, Situation)'))


def test_the_concept_self_check_asks_for_lore():
    check_concept_self_check(skill_text('concept'))


def test_a_concept_self_check_without_lore_is_caught():
    assert_rejected(check_concept_self_check, mutate(
        skill_text('concept'),
        '- [ ] The Lore section is written (`note-format.md`, Lore)\n', ''))


def test_the_event_self_check_asks_for_the_origin():
    check_event_self_check(skill_text('event'))


def test_an_event_self_check_without_the_origin_is_caught():
    assert_rejected(check_event_self_check, mutate(
        skill_text('event'),
        '- [ ] The Origin is written (`note-format.md`, What Happens)\n', ''))


# -- the synthetic world: the parts a script decides ------------------------

TRACE = os.path.join(ROOT, 'tests', 'fixtures', 'instruction_trace')


def script(name, *args):
    done = subprocess.run(
        [sys.executable, '-X', 'utf8', os.path.join(ROOT, 'scripts', name),
         *args], capture_output=True, text=True, encoding='utf-8')
    return done.returncode, done.stdout


def check_notes(world, *args, only=None):
    folder = os.path.join(world, 'notes')
    names = [only] if only else sorted(os.listdir(folder))
    return script('check_notes.py', '--world-root', world, *args,
                  *[os.path.join(folder, n) for n in names])


@pytest.mark.parametrize('name, count', [('valid', 9), ('faulted', 15)])
def test_a_trace_set_passes_both_scripts(name, count):
    world = os.path.join(TRACE, name)
    code, out = check_notes(world)
    assert code == 0, out
    assert f'{count} note(s) checked, 0 failure(s), 0 skipped' in out
    code, out = script('check_coverage.py', 'world', '--world-root', world)
    assert code == 0, out
    assert '0 failure(s), 0 flagged, 0 pending' in out


def test_the_control_passes_only_under_its_waiver():
    world = os.path.join(TRACE, 'waived')
    code, out = check_notes(world, '--waive', 'introduction')
    assert code == 0, out
    assert 'WAIVED Tessa: introduction' in out
    code, out = script('check_coverage.py', 'world', '--world-root', world)
    assert code == 0, out
    code, out = check_notes(world)
    assert code == 1
    assert 'section Story Seeds is missing' in out


def omit(tmp_path, note, old, new):
    """A copy of the valid world with one change to one note."""
    world = str(tmp_path / 'world')
    shutil.copytree(os.path.join(TRACE, 'valid'), world)
    path = os.path.join(world, 'notes', note)
    with open(path, encoding='utf-8') as handle:
        text = mutate(handle.read(), old, new)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return check_notes(world, only=note)


def test_a_removed_introduction_entry_fails(tmp_path):
    code, out = omit(tmp_path, 'Tessa.md', '**Introduction**', '**First day**')
    assert code == 1
    assert 'Story Seeds has no Introduction entry' in out


def test_a_removed_story_seeds_section_fails(tmp_path):
    code, out = omit(tmp_path, 'Tessa.md', '## Story Seeds', '## Later')
    assert code == 1
    assert 'section Story Seeds is missing' in out


@pytest.mark.parametrize('target, message', [
    ('../project/direction.md', 'which is not a character note'),
    ('Long-Winter.md', 'which is not a character note'),
    ('Salt-Tithe.md', 'which is not a character note'),
    ('Nobody.md', 'cannot be found'),
    ('../reference/sheets/Tessa.md', 'which is not a character note'),
])
def test_a_wrong_parent_of_an_introduction_fails(tmp_path, target, message):
    code, out = omit(tmp_path, 'Tessa-introduction.md', '(Tessa.md)',
                     f'({target})')
    assert code == 1
    assert message in out


def test_a_wrong_layer_fails(tmp_path):
    code, out = omit(tmp_path, 'Lantern-Oath.md', 'layer: mid',
                     'layer: hidden')
    assert code == 1
    assert "property layer is 'hidden'" in out


def check_trace_ledger(note):
    ledger = section(note, 'Coverage ledger')
    cells = [line.split('|')[5].strip() for line in ledger.splitlines()
             if line.startswith('|')][2:]
    assert any(cells)
    for cell in cells:
        assert cell in ('', 'the exported appearance text'), cell


def trace_note():
    return read('tests', 'fixtures', 'instruction_trace', 'valid', 'notes',
                'Tessa.md')


def test_the_trace_ledger_names_no_platform_field():
    check_trace_ledger(trace_note())


def test_a_field_name_in_the_trace_ledger_is_caught():
    assert_rejected(check_trace_ledger, mutate(
        trace_note(), 'the exported appearance text', '`appearance`'))


# -- negative constructions: the check, the two findings, the examples -------

def check_background_positive(card):
    block = flat(card.split('**Background entries:**')[1]
                 .split('**Body preamble:**')[0])
    assert ('positive statements (`skills/writing-style.md`, write positive '
            'statements and four failure modes)') in block
    assert ('violation: either half of the pair says what is not there or '
            'does not happen ("not", "never", "without")') in block


def test_the_critic_checks_background_for_negative_constructions():
    check_background_positive(character('card-format.md'))


def test_a_background_list_without_that_check_is_caught():
    card = character('card-format.md')
    start = card.index('- Positive statements (')
    end = card.index('**Body preamble:**')
    assert_rejected(check_background_positive,
                    card[:start] + card[end:])


def check_one_finding_per_rule(review):
    assert ('an entry that violates two rules gets two findings, one per '
            'rule, also when one repair would settle both.') in flat(
                section(review, 'Phase 2: Review'))


def test_the_critic_reports_each_violated_rule():
    check_one_finding_per_rule(skill_text('review'))


def test_a_review_that_may_merge_two_rules_is_caught():
    assert_rejected(check_one_finding_per_rule, mutate(
        skill_text('review'),
        ' An entry that violates two rules gets two findings, one per rule, '
        'also when one repair would settle both.', ''))


def check_right_examples_are_positive(guide):
    """The first quoted text of each line marked Right or Strong."""
    examples = [re.search(r'"([^"]*)"', line).group(1)
                for line in guide.splitlines()
                if re.match(r'- (Right|Strong)\b', line)]
    assert examples
    negative = re.compile('\\b(not|never|without)\\b|n[\'\u2019]t\\b', re.I)
    spelled = re.compile(r'\b(two|three|four|five|six|seven|eight|nine|ten'
                         r'|eleven|twelve|thirteen|fourteen|fifteen|sixteen'
                         r'|seventeen|eighteen|nineteen|twenty|thirty|forty'
                         r'|fifty|hundred|thousand)\b', re.I)
    for quote in examples:
        assert not negative.search(quote), quote
        assert not spelled.search(quote), quote


def test_no_right_example_holds_a_negative_construction():
    check_right_examples_are_positive(style())


@pytest.mark.parametrize('new, old', [
    ('discuss it only in private.', 'have never discussed it publicly.'),
    ('stays quiet until it passes.', "doesn't re-engage until it passes."),
    ('He trusts only people born here.', "He doesn't trust outsiders."),
])
def test_a_negative_right_example_is_caught(new, old):
    assert_rejected(check_right_examples_are_positive,
                    mutate(style(), new, old))


@pytest.mark.parametrize('new, old', [
    ('3 families left', 'Three families left'),
    ('for 20 years', 'for twenty years'),
    ('3 of the 4 founding', 'Three of the four founding'),
])
def test_a_spelled_number_in_a_right_example_is_caught(new, old):
    assert_rejected(check_right_examples_are_positive,
                    mutate(style(), new, old))


# R3.F21: the documents of a set tagged complete meet their own criteria
def check_complete_foundation(text):
    assert 10 <= len(re.findall(r'^- ', section(text, 'Locations list'), re.M)) <= 14
    assert 8 <= len(re.findall(r'^- ', section(text, 'Key Tropes and Themes'), re.M)) <= 12
    for title in ('Inspirations', 'Tonal Inspirations', 'Art style',
                  'Musical theme'):
        assert section(text, title).strip(), title
    households = re.findall(r'^- .+$', section(text, 'Household clusters'), re.M)
    assert 6 <= len(households) <= 8
    for line in households:
        for part in ('Tension:', 'Connections:', 'Trajectory:', 'Hook:',
                     'Named connection:'):
            assert part in line, part


def trace_foundation(name):
    return read('tests', 'fixtures', 'instruction_trace', name, 'project',
                'foundation.md')


@pytest.mark.parametrize('name', ['valid', 'faulted', 'waived'])
def test_a_complete_foundation_holds_its_required_content(name):
    check_complete_foundation(trace_foundation(name))


def test_a_household_without_its_trajectory_is_caught():
    assert_rejected(check_complete_foundation, mutate(
        trace_foundation('valid'), 'Trajectory:', 'Later:'))
