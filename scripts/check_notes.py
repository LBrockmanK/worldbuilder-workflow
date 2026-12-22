#!/usr/bin/env python3
"""Check drafted world notes against what their format documents require and
a script can decide.

Usage:
    python check_notes.py --world-root <root> [--type <type>]
        [--waive <check>]... NOTE...

Each NOTE is the path of one note file. The checks of a note follow its
`type` property (character, story, event, concept, faction or location);
`--type` names the type of notes that carry no `type` property. A note of
another type is skipped. A waiver applies to every note of the run, so run
the script once per set of waivers. The checks that can be waived are
`introduction`, `scene-effects`, `concept-layer`, `concept-aliases` and
`concept-description`.

The checks read no meaning: whether the entries are good stays with the
critic. The player-name check reads the section `## Forbidden player names`
of `<root>/project/foundation.md`, one bullet per name; a world without that
list gets the other checks and one NOTE line.

Output: `FAIL <note>: <message>` per fault, `WAIVED <note>: <check>` per
waived check that applies to the note, `SKIPPED <note>: ...`, at most one
`NOTE player-name check not made: ...`, and a last line
`<n> note(s) checked, <n> failure(s)`.

Exit code: 0 no FAIL line, 1 any FAIL line, 2 usage or configuration error
(one `ERROR <message>` line, nothing checked). Standard library plus
pyyaml, which check_coverage.py already needs.
"""

import argparse
import os
import re
import sys
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_coverage as cc  # noqa: E402
import yaml  # noqa: E402

TYPES = ('character', 'story', 'event', 'concept', 'faction', 'location')
WAIVERS = ('introduction', 'scene-effects', 'concept-layer',
           'concept-aliases', 'concept-description')
WAIVER_TYPE = {'introduction': 'character', 'scene-effects': 'event',
               'concept-layer': 'concept', 'concept-aliases': 'concept',
               'concept-description': 'concept'}
STORY_SECTIONS = ('Design Notes', 'Situation', 'Story Possibilities')
SCOPES = ('arc', 'intention', 'introduction')
LAYERS = ('surface', 'mid', 'deep')
NAMES_FILE = os.path.join('project', 'foundation.md')
NAMES_SECTION = 'Forbidden player names'

HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
LINK = re.compile(r'^\[[^\]]*\]\(([^)]*)\)$')
SEPARATORS = ' \t—–-:'


class UsageError(Exception):
    pass


# -- reading a note -------------------------------------------------------

def split_frontmatter(lines):
    """Return (front, error, end): the properties, a parse error message or
    None, and the index of the closing line of the block (-1 when there is
    no block)."""
    if not lines or lines[0].rstrip() != '---':
        return {}, None, -1
    end = next((i for i in range(1, len(lines))
                if lines[i].rstrip() == '---'), None)
    if end is None:
        return {}, None, -1
    block = '\n'.join(lines[1:end])
    try:
        front = yaml.safe_load(block)
        if front is None:
            front = {}
        if not isinstance(front, dict):
            raise yaml.YAMLError('the block is not a mapping')
        return front, None, end
    except yaml.YAMLError as err:
        message = (str(err).strip().splitlines() or ['unreadable'])[0]
    front = {}
    for line in lines[1:end]:
        m = re.match(r'([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*$', line)
        if not m:
            continue
        value = m.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        front[m.group(1)] = value
    return front, message, end


def headings(lines, start):
    """The headings outside fenced code blocks, from line `start` on, as
    (index, level, title)."""
    found, fence = [], None
    for i in range(start, len(lines)):
        line = lines[i]
        m = FENCE.match(line)
        if fence is not None:
            if (m and m.group(1)[0] == fence[0]
                    and len(m.group(1)) >= len(fence)
                    and not line.strip().strip(fence[0])):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        h = HEADING.match(line)
        if h:
            title = re.sub(r'(^|[ \t]+)#+[ \t]*$', '', h.group(2) or '').strip()
            found.append((i, len(h.group(1)), title))
    return found


class Section:
    def __init__(self, title, start, end, lines):
        self.title, self.start, self.end = title, start, end
        self.lines = lines[start + 1:end]


class Note:
    def __init__(self, path):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.lines = cc.read(path).split('\n')
        self.front, self.front_error, self.front_end = split_frontmatter(
            self.lines)
        self.headings = headings(self.lines, self.front_end + 1)
        self.sections = {}
        top = [h for h in self.headings if h[1] <= 2]
        for n, (idx, level, title) in enumerate(top):
            if level != 2:
                continue
            end = top[n + 1][0] if n + 1 < len(top) else len(self.lines)
            self.sections.setdefault(title, []).append(
                Section(title, idx, end, self.lines))
        self.top = top

    def prop(self, key):
        return self.front.get(key)

    def type(self):
        return type_name(self.front.get('type'))

    def where(self, i):
        if i <= self.front_end:
            return 'frontmatter'
        title = None
        for idx, level, text in self.top:
            if idx > i:
                break
            title = text
        return title if title is not None else 'the text before the first heading'


def type_name(value):
    while isinstance(value, list) and value:
        value = value[0]
    if value is None or isinstance(value, (list, dict)):
        return ''
    return str(value).strip('[]\'" \t')


# -- the checks -------------------------------------------------------------

class Result:
    def __init__(self, note):
        self.note, self.fails, self.waived = note, [], []

    def fail(self, message):
        self.fails.append(message)


def has_entry(note, title):
    return any(cc.split_entries(title, s.lines) for s in note.sections[title])


def literal_user(note, result):
    for title in ('Background', 'Body', 'Soul', 'Relationships'):
        for s in note.sections.get(title, []):
            hit = next((s.start + 2 + k for k, line in enumerate(s.lines)
                        if '{{user}}' in line), None)
            if hit is not None:
                result.fail(f'section {title} holds the literal text '
                            f'{{{{user}}}} (line {hit}); write "the player" '
                            'in stage directions, and keep {{user}} to '
                            'Voice / Dialogue')


def entry_text(entry):
    """(title, text) of an entry: its title, and whether it holds text."""
    first, rest = entry[0], []
    for line in entry[1:]:
        if HEADING.match(line):
            break
        rest.append(line)
    h = re.match(r'#### +(.*?)(?:[ \t]+#+)?[ \t]*$', first)
    if h:
        title, after = h.group(1), ''
    else:
        body = re.sub(r'^[-*]\s+', '', first)
        b = re.match(r'\*\*(.*?)(?:\*\*|$)(.*)$', body)
        if b:
            title, after = b.group(1), b.group(2)
        else:
            m = re.search(r'\s[—–-]\s|—|–|:', body)
            title = body[:m.start()] if m else body
            after = body[m.end():] if m else ''
    holds = bool(after.strip(SEPARATORS + '*'))
    for line in rest:
        s = line.strip()
        if (s and not re.fullmatch(r'[-*+]', s)
                and not re.fullmatch(r'(-{3,}|\*{3,}|_{3,})', s)):
            holds = True
    return title.strip(), holds


def has_introduction(note):
    for s in note.sections.get('Story Seeds', []):
        for entry in cc.split_entries('Story Seeds', s.lines):
            title, holds = entry_text(entry)
            if holds and re.match(r'(?i)introduction(?![^\W_])', title):
                return True
    return False


def check_character(note, result, waive):
    for title in ('Background', 'Body', 'Soul'):
        if title not in note.sections:
            result.fail(f'section {title} is missing')
        elif not has_entry(note, title):
            result.fail(f'section {title} has no entry')
    if 'introduction' in waive:
        result.waived.append('introduction')
    elif 'Story Seeds' not in note.sections:
        result.fail('section Story Seeds is missing, so there is no '
                    'Introduction entry')
    elif not has_introduction(note):
        result.fail('Story Seeds has no Introduction entry')
    literal_user(note, result)


def link_target(note, value):
    """The absolute path a Markdown link value points to, or None."""
    if not isinstance(value, str):
        return None
    m = LINK.match(value.strip())
    if not m:
        return None
    target = unquote(m.group(1).split('#')[0].strip())
    return os.path.normpath(os.path.join(os.path.dirname(
        os.path.abspath(note.path)), target))


def same_file(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(
        os.path.realpath(b))


def check_story(note, result, root):
    scope = note.prop('scope')
    scope_text = '' if scope is None else str(scope)
    if scope_text not in SCOPES:
        shown = 'missing' if scope is None else repr(scope_text)
        result.fail(f'property scope is {shown}; it must be arc, intention '
                    'or introduction')
    up = note.prop('up')
    target = link_target(note, up)
    if target is None:
        result.fail('property up is not a link; write it as a Markdown link '
                    '[label](path)')
    elif scope_text == 'arc':
        if not same_file(target, os.path.join(root, 'project',
                                              'direction.md')):
            result.fail("property up does not point to the world's "
                        'direction document (project/direction.md)')
    elif scope_text == 'intention':
        if not os.path.isfile(target):
            result.fail('property up points to a note that cannot be found '
                        f'({os.path.basename(target)})')
        else:
            try:
                front = split_frontmatter(cc.read(target).split('\n'))[0]
            except (OSError, UnicodeDecodeError):
                front = {}
            if (type_name(front.get('type')) != 'story'
                    or str(front.get('scope')) != 'arc'):
                result.fail('property up does not point to an arc '
                            f'({os.path.basename(target)})')
    for idx, level, title in note.top:
        if level == 2 and title not in STORY_SECTIONS:
            result.fail(f'second-level heading "{title}" is not allowed; a '
                        'story note holds Design Notes, Situation and Story '
                        'Possibilities')


def blank_prop(value):
    return value is None or not str(value).strip()


def check_event(note, result, waive):
    if 'scene-effects' in waive:
        result.waived.append('scene-effects')
    elif 'Scene Effects' not in note.sections:
        result.fail('section Scene Effects is missing')


def check_concept(note, result, waive):
    layer = note.prop('layer')
    if 'concept-layer' in waive:
        result.waived.append('concept-layer')
    elif blank_prop(layer):
        result.fail('property layer is empty; it must be surface, mid or '
                    'deep')
    if not blank_prop(layer) and str(layer) not in LAYERS:
        result.fail(f'property layer is {str(layer)!r}; it must be '
                    'surface, mid or deep')
    aliases = note.prop('aliases')
    if 'concept-aliases' in waive:
        result.waived.append('concept-aliases')
    else:
        entries = aliases if isinstance(aliases, list) else [aliases]
        if not any(v is not None and str(v).strip(' ') for v in entries):
            result.fail('property aliases is empty')
    if 'concept-description' in waive:
        result.waived.append('concept-description')
    elif blank_prop(note.prop('description')):
        result.fail('property description is empty')


def check_faction(note, result):
    for idx, level, title in note.headings:
        if title.casefold() == 'storylines':
            result.fail(f'heading "{title}" (line {idx + 1}) is a '
                        'violation; storylines belong in story notes')


def check_location(note, result):
    for title in ('Form & History', 'Presence'):
        if title not in note.sections:
            result.fail(f'section {title} is missing')


def check_names(note, result, names):
    skip = set()
    for s in note.sections.get('Design Notes', []):
        skip.update(range(s.start, s.end))
    for i, line in enumerate(note.lines):
        if i in skip:
            continue
        for name in names:
            pattern = rf'(?<!\w){re.escape(name)}(?!\w)'
            for _ in re.finditer(pattern, line, re.IGNORECASE):
                result.fail(f'forbidden player name "{name}" in '
                            f'{note.where(i)} (line {i + 1}); write '
                            '{{user}} in dialogue and "the player" '
                            'elsewhere')


def load_names(root):
    """(names, reason): the world's forbidden player names, or why none."""
    path = os.path.join(root, NAMES_FILE)
    if not os.path.isfile(path):
        return [], f'{NAMES_FILE.replace(os.sep, "/")} does not exist'
    doc = Note(path)
    found = doc.sections.get(NAMES_SECTION)
    if not found:
        return [], (f'{NAMES_FILE.replace(os.sep, "/")} has no section '
                    f'"## {NAMES_SECTION}"')
    names = []
    for s in found:
        for line in s.lines:
            m = re.match(r'\s*[-*+]\s+(\S.*?)\s*$', line)
            if m:
                names.append(m.group(1))
    if not names:
        return [], f'the section "## {NAMES_SECTION}" lists no name'
    return names, None


def check_note(note, note_type, root, waive, names):
    result = Result(note)
    if note.front_error:
        result.fail('frontmatter does not parse as YAML '
                    f'({note.front_error})')
    if note_type == 'character':
        check_character(note, result, waive)
    elif note_type == 'story':
        check_story(note, result, root)
    elif note_type == 'event':
        check_event(note, result, waive)
    elif note_type == 'concept':
        check_concept(note, result, waive)
    elif note_type == 'faction':
        check_faction(note, result)
    elif note_type == 'location':
        check_location(note, result)
    if names:
        check_names(note, result, names)
    return result


def run(args):
    for name in args.waive:
        if name not in WAIVERS:
            raise UsageError(f'cannot waive "{name}"; the checks that can be '
                             f'waived are {", ".join(WAIVERS)}')
    if not os.path.isdir(args.world_root):
        raise UsageError(f'world root {args.world_root} is not a folder')
    notes = []
    for path in args.notes:
        if not os.path.isfile(path):
            raise UsageError(f'note {path} is not a file')
        note = Note(path)
        note_type = note.type() or args.type or ''
        if not note_type:
            raise UsageError(f'note {path} has no type property; pass '
                             '--type')
        notes.append((note, note_type))
    names, reason = load_names(args.world_root)
    out, fails = [], 0
    if reason:
        out.append(f'NOTE player-name check not made: {reason}')
    for note, note_type in notes:
        if note_type not in TYPES:
            out.append(f'SKIPPED {note.name}: type {note_type} has no '
                       'checks')
            continue
        result = check_note(note, note_type, args.world_root, args.waive,
                            names)
        out += [f'FAIL {note.name}: {m}' for m in result.fails]
        out += [f'WAIVED {note.name}: {w}' for w in result.waived
                if WAIVER_TYPE[w] == note_type]
        fails += len(result.fails)
    out.append(f'{len(notes)} note(s) checked, {fails} failure(s)')
    return out, fails


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--world-root', required=True)
    parser.add_argument('--type')
    parser.add_argument('--waive', action='append', default=[])
    parser.add_argument('notes', nargs='+')
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        out, fails = run(args)
    except UsageError as err:
        print(f'ERROR {err}')
        return 2
    print('\n'.join(out))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
