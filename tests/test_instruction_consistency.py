"""Tests that the instruction files, the type roster and the check scripts
state the same rules.

Each check is one function over the text it reads, so the same function runs on
the real files and on a mutation that puts an old conflict back.
"""
import ast
import json
import os
import re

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
