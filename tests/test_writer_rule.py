"""Tests that the writer rule is written in the three texts that carry it.

The rule: a world-writing helper gets one character per dispatch, at medium
effort. It is written in `agents/writer.md` (the helper refuses a brief that
breaks it), in `skills/creative-step.md` (the planning guidance) and in the
plugin's `CLAUDE.md` (the agent policy). The skill lint reads none of these
three files, so this test is their first check.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def flat(text):
    """Lower-case the text and join wrapped lines, so a phrase may wrap."""
    return re.sub(r'\s+', ' ', text).lower()


def rules_block(text):
    """The rules under `These hold whatever the brief says:`.

    The block runs from that line to the next line that is neither blank,
    a list item, nor an indented continuation of one.
    """
    lines = text.splitlines()
    start = lines.index('These hold whatever the brief says:') + 1
    block = []
    for line in lines[start:]:
        if line.strip() and not line.startswith(('-', ' ')):
            break
        block.append(line)
    return '\n'.join(block)


def last_section(text, title):
    """The text under the `## <title>` heading, to the end of the file."""
    marker = '## ' + title + '\n'
    assert marker in text, 'missing section: ' + title
    return text.split(marker, 1)[1]


def test_writer_description_and_opening_name_one_character_per_dispatch():
    text = read('agents', 'writer.md')
    description = re.search(r'^description: "(.*)"$', text, re.M).group(1)
    opening = text.split('---\n', 2)[2].split('\n\n', 1)[0]
    for part in (description, opening):
        part = flat(part)
        assert 'one character per dispatch' in part
        assert 'one standalone note' in part


def test_writer_rule_stands_among_the_rules_that_hold_whatever_the_brief_says():
    block = rules_block(read('agents', 'writer.md'))
    flat_block = flat(block)
    assert '`character: <name>`' in flat_block
    assert '`note: <path>`' in flat_block
    assert 'exactly one' in flat_block
    assert 'no `character:` line' in flat_block
    for case in ('neither', 'several', 'both'):
        assert case in flat_block
    assert 'more than one character' in flat_block
    assert 'more than one standalone note' in flat_block
    assert 'write nothing' in flat_block
    assert 'naming which' in flat_block


def test_creative_step_has_the_planning_section_last():
    text = read('skills', 'creative-step.md')
    headings = re.findall(r'^##+ .*$', text, re.M)
    assert headings[-1] == '## Planning world notes written in bulk'


def test_creative_step_opening_agrees_with_the_new_section():
    text = flat(read('skills', 'creative-step.md').split('---', 1)[0])
    assert 'planning of world notes written in bulk' in text


DISPATCH_DECLARATION = 'writer dispatches declare the `world-writer` position at medium effort'


def planning_section():
    return last_section(read('skills', 'creative-step.md'),
                        'Planning world notes written in bulk')


def check_planning_section(raw):
    """Assert the seven statements of the planning section, in order (the one checker for the real text and the mutations).

    One unit per statement: the opening paragraph, then each list item. The keys of a statement must all stand in
    the same unit, and exactly one list item may state an effort: the dispatch declaration, as a whole item
    (whitespace normalised)."""
    units = [flat(unit) for unit in re.split(r'\n(?=- )', raw.strip())]
    statements = [
        ('does not change the creative step',),
        ('writer helper', 'one character per dispatch'),
        ('`character: <name>`', '`note: <path>`', 'no single character'),
        ('belongs to a character', 'her arcs', 'her events',
         'latest-arriving character'),
        ('lore, location, group or concept note', 'own writer dispatch'),
        (DISPATCH_DECLARATION + '.',),
        ('fix wave', 'goes back to the writer that wrote the note'),
    ]
    position = 0
    for keys in statements:
        hits = [i for i in range(position, len(units)) if all(key in units[i] for key in keys)]
        assert hits, 'statement missing, out of order or split over two items: ' + keys[0]
        position = hits[0]
    # R12.F3: exactly one list item states an effort, and that item is the declaration, whole (whitespace normalised)
    effort_units = [u.strip() for u in units if 'effort' in u]
    assert effort_units == ['- ' + DISPATCH_DECLARATION + '.'], 'the dispatch declaration is not the one whole effort item: ' + repr(effort_units)


def test_planning_section_holds_the_seven_statements_in_order():
    check_planning_section(planning_section())


def assert_rejected(mutated, label):
    try:
        check_planning_section(mutated)
    except AssertionError:
        return
    raise AssertionError('mutation accepted: ' + label)


def test_planning_statement_mutations_are_caught():
    raw = planning_section()
    flatted = flat(raw)
    assert 'at medium effort.' in flatted
    for replacement in ('at high effort. Reserve medium effort for proofreading.',
                        'at high effort instead of medium effort.',
                        'at high effort.'):
        mutated = re.sub(r'at\s+medium\s+effort\.', replacement, raw, count=1)
        assert mutated != raw
        assert_rejected(mutated, replacement)
    # R12.F3: the reviewer's two counterexamples
    second_item = raw.rstrip() + '\n- For character notes, writer dispatches declare the `world-writer` position at high effort.\n'
    assert_rejected(second_item, 'a second declaration at high effort')
    prefixed = re.sub(r'- Writer dispatches declare the `world-writer` position at\s+medium\s+effort\.',
                      '- It is no longer true that writer dispatches declare the `world-writer` position at medium effort. Use high instead.',
                      raw, count=1)
    assert prefixed != raw
    assert_rejected(prefixed, 'a negated declaration')


def test_planning_section_names_no_model():
    section = flat(last_section(read('skills', 'creative-step.md'),
                                'Planning world notes written in bulk'))
    for name in ('opus', 'sonnet', 'haiku', 'fable', 'claude', 'gpt', 'codex'):
        assert not re.search(r'\b' + name + r'\b', section), name


def test_claude_md_policy_names_the_tier_and_says_effort_is_set_per_position():
    text = flat(read('CLAUDE.md'))
    assert 'top available tier' not in text
    assert 'writing agents run on the top model tier' in text
    assert 'choice of model and not of reasoning effort' in text
    assert 'sets the effort per position' in text
    assert '`world-writer`' in text
    assert 'one character per dispatch' in text
    assert 'medium effort' in text
