#!/usr/bin/env python3
"""Check drafted world notes against what their format documents require and
a script can decide.

Usage:
    python check_notes.py --world-root <root> [--type <type>]
        [--waive <check>]... NOTE...

Each NOTE is the path of one note file. The checks of a note follow its
`type` property (character, story, event, concept, faction or location);
`--type` names the type of notes that carry no `type` property. A note of
another type is skipped, and a skipped note is not checked: a SKIPPED entity
note (for example one given a mistyped `--type`) is to be resolved by the
caller. A waiver applies to every note of the run, so run the script once per
set of waivers. The checks that can be waived are `introduction`,
`scene-effects`, `concept-aliases` and `concept-description`.

The checks read no meaning: whether the entries are good stays with the
critic. The player-name check reads the section `## Forbidden player names`
of `<root>/project/foundation.md`, one bullet per name; a world without that
list gets the other checks and one NOTE line.

Output: `FAIL <note>: <message>` per fault, `WAIVED <note>: <check>` per
waived check that applies to the note, `SKIPPED <note>: ...`, at most one
`NOTE player-name check not made: ...`, and a last line
`<n> note(s) checked, <n> failure(s), <n> skipped` (checked excludes
skipped).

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
WAIVER_TYPE = {'introduction': 'character', 'scene-effects': 'event',
               'concept-aliases': 'concept', 'concept-description': 'concept'}
WAIVERS = tuple(WAIVER_TYPE)
STORY_SECTIONS = ('Design Notes', 'Situation', 'Story Possibilities')
SCOPES = ('arc', 'intention', 'introduction')
LAYERS = ('surface', 'mid', 'deep')
NAMES_FILE = os.path.join('project', 'foundation.md')
NAMES_SECTION = 'Forbidden player names'

HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$')
SETEXT = re.compile(r'^ {0,3}(=+|-+)[ \t]*$')
THEMATIC = re.compile(r'^ {0,3}([-*_])([ \t]*\1){2,}[ \t]*$')
LIST_START = re.compile(r'^ {0,3}([-*+]|\d{1,9}[.)])([ \t]|$)')
BULLET = re.compile(r'^ {0,3}[-*+][ \t]+\S')
BOLD_START = re.compile(r'^ {0,3}(\*\*|__)(?=\S).*?\1')
ENTRY_MARKER = re.compile(r'^ {0,3}(?:[-*+][ \t]+)?')
# A top-level property line at column zero: a bare, double-quoted or
# single-quoted key, or a plain key with spaces.
KEY = re.compile(r'(?:([A-Za-z_][\w-]*)|"((?:[^"\\]|\\.)+)"'
                 r'|\'((?:[^\']|\'\')+)\'|((?![-?:#\[\]{},&*!|>%@`\s"\'])'
                 # a plain key: a colon only before a non-space, a hash only
                 # after a non-space, as YAML reads it
                 r'(?:[^\s:#]|[ \t](?![ \t]*#)|:(?=\S)|#)*?))'
                 r'[ \t]*:(?:[ \t]|$)')
# the raw reading of the fail-closed checks: no fence or comment handling
RAW_DESIGN = re.compile(r'^ {0,3}##[ \t]+Design Notes[ \t]*(?:#+[ \t]*)?$')
RAW_NAMES = re.compile(r'^ {0,3}##[ \t]+Forbidden player names'
                       r'[ \t]*(?:#+[ \t]*)?$')
RAW_HEAD12 = re.compile(r'^ {0,3}#{1,2}(?:[ \t]|$)')
RAW_LIST_LINE = re.compile(r'^[ \t]*[-*+][ \t]+(\S.*?)[ \t]*$')
ANY_THEMATIC = re.compile(r'^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$')
LIST_ITEM_FENCE = re.compile(
    r'^( *)(?:([-*+]|\d{1,9}[.)])([ \t]+))?(`{3,}|~{3,})')
SEPARATORS = ' \t—–-:'
NOT_ALNUM_BEFORE, NOT_ALNUM_AFTER = r'(?<![^\W_])', r'(?![^\W_])'
MAX_UNWRAP = 8


class UsageError(Exception):
    pass


# -- reading a note -------------------------------------------------------

def read_lines(path):
    """The lines of a file, without a leading byte-order mark."""
    text = cc.read(path)
    if text.startswith('\ufeff'):
        text = text[1:]
    return text.split('\n')


_MISSING = object()


def parse_properties(block_lines):
    """The properties of a frontmatter block: the whole block read as YAML,
    or, when that fails for any reason, each top-level property read on its
    own, keeping raw text for a property that does not parse."""
    try:
        front = yaml.safe_load('\n'.join(block_lines))
        if front is None:
            return {}
        if isinstance(front, dict):
            return front
    except Exception:
        pass
    chunks = []
    for line in block_lines:
        m = KEY.match(line)
        if m:
            key = next(g for g in m.groups() if g is not None)
            chunks.append((key, [line], m.end()))
        elif chunks:
            chunks[-1][1].append(line)
    front = {}
    for key, chunk, after in chunks:
        value = _MISSING
        try:
            parsed = yaml.safe_load('\n'.join(chunk))
            if isinstance(parsed, dict) and key in parsed:
                value = parsed[key]
        except Exception:
            pass
        if value is _MISSING:
            value = chunk[0][after:].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
        front[key] = value
    return front


def split_frontmatter(lines):
    """Return (front, end): the properties, and the index of the closing line
    of the block (-1 when there is no block)."""
    if not lines or lines[0].rstrip() != '---':
        return {}, -1
    end = next((i for i in range(1, len(lines))
                if lines[i].rstrip() == '---'), None)
    if end is None:
        return {}, -1
    return parse_properties(lines[1:end]), end


def fence_open(line, in_list=False):
    """(marker, widest closing indent) of the fence that `line` opens, or
    None. A fence may follow a list marker, and inside a list item it may be
    indented further; its closing line may then be indented to match. A
    backtick fence whose info text holds a backtick is an inline code span,
    not a fence."""
    m = LIST_ITEM_FENCE.match(line)
    if not m:
        return None
    lead = len(m.group(1))
    if lead > 3 and not in_list:
        return None
    if m.group(4)[0] == '`' and '`' in line[m.end():]:
        return None
    if m.group(2) or lead > 3:
        return m.group(4), len(line[:m.start(4)].expandtabs(4)) + 3
    if in_list:
        return m.group(4), lead + 3
    return m.group(4), 3


def comment_open(text):
    """The index of the first `<!--` in `text` outside an inline code span,
    or -1."""
    runs = []
    for m in re.finditer(r'`+', text):
        a = m.start()
        slashes = len(text[:a]) - len(text[:a].rstrip('\\'))
        if slashes % 2:
            a += 1  # an escaped backtick is a literal one, no delimiter
        if a < m.end():
            runs.append((a, m.end()))
    spans, k = [], 0
    while k < len(runs):
        length = runs[k][1] - runs[k][0]
        close = next((c for c in range(k + 1, len(runs))
                      if runs[c][1] - runs[c][0] == length), None)
        if close is None:
            k += 1
            continue
        spans.append((runs[k][0], runs[close][1]))
        k = close + 1
    pos = text.find('<!--')
    while pos >= 0:
        if not any(a <= pos < b for a, b in spans):
            return pos
        pos = text.find('<!--', pos + 1)
    return -1


def fence_closes(line, fence):
    """Whether `line` closes the open fence (marker, widest indent)."""
    marker, widest = fence
    stripped = line.lstrip(' \t')
    indent = len(line[:len(line) - len(stripped)].expandtabs(4))
    return (indent <= widest
            and stripped.startswith(marker[0] * len(marker))
            and not stripped.strip().strip(marker[0]))


def indent_cols(line):
    """The columns of leading white space, tabs counted to stops of four."""
    return len(line[:len(line) - len(line.lstrip(' \t'))].expandtabs(4))


def in_list_after(line, in_list, prev_blank):
    """Whether the list item context goes on after non-blank `line`: a list
    line starts or continues it; a heading, a thematic break or a text line
    at column zero after a blank line ends it."""
    if THEMATIC.match(line) or HEADING.match(line):
        return False
    if LIST_START.match(line):
        return True
    if prev_blank and not line.startswith((' ', '\t')):
        return False
    return in_list


def scan(lines, start):
    """Classify the lines from `start` on. Returns (kind, vis, heads): per
    line its kind ('front', 'text', 'code', 'fence', 'comment' or 'head'),
    its visible text (the line without HTML comments; None for lines that are
    not text or code), and the headings as (first line, level, title, last
    line), ATX and setext, outside fences and comments."""
    n = len(lines)
    kind, vis = ['front'] * n, [None] * n
    fence, comment = None, False
    in_list, prev_blank = False, False
    for i in range(start, n):
        line = lines[i]
        if fence is not None:
            if fence_closes(line, fence):
                fence = None
                kind[i] = 'fence'
            else:
                kind[i], vis[i] = 'code', line
            continue
        if comment:
            kind[i] = 'comment'
            end = line.find('-->')
            if end < 0:
                continue
            comment = False
            line = line[end + 3:]
            if not line.strip():
                continue
        opened = fence_open(line, in_list)
        if opened:
            fence, kind[i] = opened, 'fence'
            in_list = in_list_after(line, in_list, prev_blank)
            prev_blank = False
            continue
        if line.strip():
            in_list = in_list_after(line, in_list, prev_blank)
            prev_blank = False
        else:
            prev_blank = True
        text = line
        while True:
            s = comment_open(text)
            if s < 0:
                break
            e = text.find('-->', s + 4)
            if e < 0:
                text, comment = text[:s], True
                break
            text = text[:s] + text[e + 3:]
        if text != line and not text.strip():
            kind[i] = 'comment'
        else:
            kind[i], vis[i] = 'text', text
    heads, para, para_ok = [], None, False
    for i in range(start, n):
        if kind[i] in ('fence', 'code', 'comment'):
            para = None
            continue
        if kind[i] != 'text':
            continue
        text = vis[i]
        if not text.strip():
            para = None
            continue
        # a block starts only where the original line itself starts it:
        # removing a comment never makes a heading or an underline
        h = HEADING.match(text) if HEADING.match(lines[i]) else None
        if h:
            title = re.sub(r'(^|[ \t]+)#+[ \t]*$', '', h.group(2) or '').strip()
            heads.append((i, len(h.group(1)), title, i))
            kind[i] = 'head'
            para = None
            continue
        # a setext title is never text left by removing a comment
        if (para is not None and para_ok and SETEXT.match(text)
                and SETEXT.match(lines[i])
                and all(vis[j] == lines[j] for j in range(para, i)
                        if kind[j] == 'text')):
            title = ' '.join(vis[j].strip() for j in range(para, i)
                             if kind[j] == 'text')
            level = 1 if text.strip()[0] == '=' else 2
            heads.append((para, level, title, i))
            for j in range(para, i + 1):
                if kind[j] == 'text':
                    kind[j] = 'head'
            para = None
            continue
        if THEMATIC.match(text):
            para = None
            continue
        listed = LIST_START.match(text)
        interrupts = listed and re.match(r' *([-*+]|1[.)])', text)
        if para is None or interrupts:
            # a list line interrupts a paragraph; an indented line outside a
            # paragraph is code and starts none
            if (para is None and not listed
                    and indent_cols(lines[i]) >= 4):
                continue
            para = i
            para_ok = not (listed or text.startswith('>'))
    return kind, vis, heads


class Section:
    def __init__(self, title, start, last, end, lines):
        self.title, self.start, self.end = title, start, end
        self.first = last + 1
        self.lines = lines[self.first:end]


class Note:
    def __init__(self, path):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.lines = read_lines(path)
        self.front, self.front_end = split_frontmatter(self.lines)
        self.kind, self.vis, self.headings = scan(self.lines,
                                                  self.front_end + 1)
        self.head_at = {h[0]: h for h in self.headings}
        self.sections = {}
        top = [h for h in self.headings if h[1] <= 2]
        for n, (idx, level, title, last) in enumerate(top):
            if level != 2:
                continue
            end = top[n + 1][0] if n + 1 < len(top) else len(self.lines)
            self.sections.setdefault(title, []).append(
                Section(title, idx, last, end, self.lines))
        self.top = top

    def prop(self, key):
        return self.front.get(key)

    def type(self):
        return type_name(self.front.get('type'))

    def where(self, i):
        if i <= self.front_end:
            return 'frontmatter'
        title = None
        for idx, level, text, last in self.top:
            if idx > i:
                break
            title = text
        return title if title is not None else 'the text before the first heading'


def type_name(value):
    for _ in range(MAX_UNWRAP):
        if isinstance(value, list) and value:
            value = value[0]
        else:
            break
    if value is None or isinstance(value, (list, dict)):
        return ''
    return str(value).strip('[]\'" \t')


# -- entries ----------------------------------------------------------------

def entry_start(note, i, block):
    """Whether line `i` starts an entry: a bullet (`-`, `*` or `+`), and in a
    block section a bold title line or a `####` heading."""
    kind = note.kind[i]
    if kind == 'head':
        return block and note.head_at.get(i, (0, 0))[1] == 4
    if kind != 'text':
        return False
    # an entry starts only where the original line itself starts it: text
    # left by removing a comment never makes a marker
    text = note.lines[i]
    if THEMATIC.match(text):
        return False
    if BULLET.match(text):
        return True
    return bool(block and BOLD_START.match(text))


def entries(note, section, block):
    """The entries of a section as lists of line indexes."""
    found, cur = [], None
    for i in range(section.first, section.end):
        if entry_start(note, i, block):
            cur = [i]
            found.append(cur)
        elif note.kind[i] == 'head':
            cur = None
        elif cur is not None:
            cur.append(i)
    return found


def has_entry(note, title):
    block = title in cc.BLOCK_SECTIONS
    return any(entries(note, s, block) for s in note.sections[title])


def entry_text(note, entry):
    """(title, holds) of an entry: its title, and whether it holds text."""
    first = entry[0]
    if note.kind[first] == 'head':
        title, after = note.head_at[first][2], ''
    else:
        body = ENTRY_MARKER.sub('', note.vis[first], count=1)
        b = re.match(r'(\*\*|__)(.*?)\1(.*)$', body)
        if b and b.group(2).strip():
            title, after = b.group(2), b.group(3)
        else:
            m = re.search(r'\s[—–-]\s|—|–|:', body)
            title = body[:m.start()] if m else body
            after = body[m.end():] if m else ''
    holds = bool(after.strip(SEPARATORS + '*_'))
    for j in entry[1:]:
        if note.kind[j] not in ('text', 'code'):
            continue
        s = note.vis[j].strip()
        if (s and not re.fullmatch(r'[-*+]', s)
                and not re.fullmatch(r'(>[ \t]*)+', s)
                and not THEMATIC.match(s)):
            holds = True
    return title.strip(), holds


def has_introduction(note):
    for s in note.sections.get('Story Seeds', []):
        for entry in entries(note, s, True):
            title, holds = entry_text(note, entry)
            if holds and re.match(r'(?i)introduction(?![^\W_])', title):
                return True
    return False


# -- the checks -------------------------------------------------------------

class Result:
    def __init__(self, note):
        self.note, self.fails, self.waived = note, [], []

    def fail(self, message):
        self.fails.append(message)


def literal_user(note, result):
    for title in ('Background', 'Body', 'Soul', 'Relationships'):
        for s in note.sections.get(title, []):
            hit = next((s.first + k + 1 for k, line in enumerate(s.lines)
                        if '{{user}}' in line), None)
            if hit is not None:
                result.fail(f'section {title} holds the literal text '
                            f'{{{{user}}}} (line {hit}); remove the '
                            'reference to the player from this section, and '
                            'keep {{user}} to Voice / Dialogue; the '
                            'character format says how the section refers '
                            'to the player')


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


def parse_link(value):
    """The destination of a whole inline Markdown link `[label](dest "title")`
    given as `value`, or None when `value` is not exactly one such link."""
    s = value.strip()
    if not s.startswith('['):
        return None
    i, depth = 1, 1
    while i < len(s) and depth:
        c = s[i]
        if c == '\\':
            i += 2
            continue
        if c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
        i += 1
    if depth or i >= len(s) or s[i] != '(':
        return None
    i += 1
    while i < len(s) and s[i] in ' \t\n':
        i += 1
    if i < len(s) and s[i] == '<':
        j = i + 1
        while j < len(s) and s[j] not in '>\n':
            j += 2 if s[j] == '\\' else 1
        if j >= len(s) or s[j] != '>':
            return None
        dest, i = s[i + 1:j], j + 1
    else:
        j, depth = i, 0
        while j < len(s):
            c = s[j]
            if c == '\\':
                j += 2
                continue
            if c in ' \t\n':
                break
            if c == '(':
                depth += 1
            elif c == ')':
                if depth == 0:
                    break
                depth -= 1
            j += 1
        if depth:
            return None
        dest, i = s[i:j], j
    while i < len(s) and s[i] in ' \t\n':
        i += 1
    if i < len(s) and s[i] in '"\'(':
        close = ')' if s[i] == '(' else s[i]
        j = i + 1
        while j < len(s) and s[j] != close:
            j += 2 if s[j] == '\\' else 1
        if j >= len(s):
            return None
        i = j + 1
        while i < len(s) and s[i] in ' \t\n':
            i += 1
    if i != len(s) - 1 or s[i] != ')':
        return None
    return dest


def link_target(note, value):
    """The absolute path a Markdown link value points to, or None."""
    if not isinstance(value, str):
        return None
    dest = parse_link(value)
    if dest is None:
        return None
    dest = re.sub(r'\\([!-/:-@\[-`{-~])', r'\1', dest)
    target = unquote(dest.split('#')[0])
    return os.path.normpath(os.path.join(os.path.dirname(
        os.path.abspath(note.path)), target))


def same_file(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(
        os.path.realpath(b))


def linked_front(target):
    """The properties of the file a link points at; none when it cannot be
    read."""
    try:
        return split_frontmatter(read_lines(target))[0]
    except (OSError, UnicodeDecodeError):
        return {}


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
    elif scope_text in ('intention', 'introduction'):
        if not os.path.isfile(target):
            result.fail('property up points to a note that cannot be found '
                        f'({os.path.basename(target)})')
        else:
            front = linked_front(target)
            if scope_text == 'introduction':
                if type_name(front.get('type')) != 'character':
                    result.fail('property up points to '
                                f'{os.path.basename(target)}, which is not a '
                                'character note; the parent of an '
                                "introduction is the character's note")
            elif (type_name(front.get('type')) != 'story'
                    or str(front.get('scope')) != 'arc'):
                result.fail('property up does not point to an arc '
                            f'({os.path.basename(target)})')
    for idx, level, title, last in note.top:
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
    if not blank_prop(layer) and str(layer) not in LAYERS:
        result.fail(f'property layer is {str(layer)!r}; it must be '
                    'surface, mid or deep')
    aliases = note.prop('aliases')
    if 'concept-aliases' in waive:
        result.waived.append('concept-aliases')
    else:
        entries_ = aliases if isinstance(aliases, list) else [aliases]
        if not any(v is not None and str(v).strip(' ') for v in entries_):
            result.fail('property aliases is empty')
    if 'concept-description' in waive:
        result.waived.append('concept-description')
    elif blank_prop(note.prop('description')):
        result.fail('property description is empty')


def check_faction(note, result):
    for idx, level, title, last in note.headings:
        if title.casefold() == 'storylines':
            result.fail(f'heading "{title}" (line {idx + 1}) is a '
                        'violation; storylines belong in story notes')


def check_location(note, result):
    for title in ('Form & History', 'Presence'):
        if title not in note.sections:
            result.fail(f'section {title} is missing')


def raw_section(lines, start):
    """The line indexes of every raw section whose heading line matches
    `start`: from that heading line to the next line that looks like a first-
    or second-level ATX heading or a setext underline. No fence or comment is
    read, so a misread of the structure cannot move the boundary."""
    found, inside = set(), False
    for i, line in enumerate(lines):
        if inside and (RAW_HEAD12.match(line) or (
                SETEXT.match(line) and i > 0 and lines[i - 1].strip())):
            inside = False
        if not inside and start.match(line):
            inside = True
        if inside:
            found.add(i)
    return found


def check_names(note, result, names):
    # a line is exempt only when the structural reader and the raw scan both
    # place it in Design Notes
    structural = set()
    for s in note.sections.get('Design Notes', []):
        structural.update(range(s.start, s.end))
    skip = structural & raw_section(note.lines, RAW_DESIGN)
    patterns = [(name, re.compile(NOT_ALNUM_BEFORE + re.escape(
        name.casefold()) + NOT_ALNUM_AFTER)) for name in names]
    for i, line in enumerate(note.lines):
        if i in skip:
            continue
        folded = line.casefold()
        for name, pattern in patterns:
            for _ in pattern.finditer(folded):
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
    found = doc.sections.get(NAMES_SECTION, [])
    raw = raw_section(doc.lines, RAW_NAMES)
    if not found and not raw:
        return [], (f'{NAMES_FILE.replace(os.sep, "/")} has no section '
                    f'"## {NAMES_SECTION}"')
    names, seen = [], set()
    # the raw list-marker lines of the section are names too, so that a
    # misread of a fence, a comment or a list never drops one
    raw_names = []
    for i in sorted(raw):
        m = RAW_LIST_LINE.match(doc.lines[i])
        if m and not ANY_THEMATIC.match(doc.lines[i]):
            raw_names.append(m.group(1))
    for s in found:
        in_list, prev_blank = False, False
        for i in range(s.first, s.end):
            if doc.kind[i] != 'text':
                continue
            text = doc.vis[i].expandtabs(4)
            if not text.strip():
                prev_blank = True
                continue
            if THEMATIC.match(text):
                in_list, prev_blank = False, False
                continue
            if ANY_THEMATIC.match(text):
                continue
            m = re.match(r'( *)[-*+][ \t]+(\S.*?)\s*$', text)
            if m and (len(m.group(1)) <= 3 or in_list):
                in_list = True
                if m.group(2).casefold() not in seen:
                    seen.add(m.group(2).casefold())
                    names.append(m.group(2))
            elif prev_blank and not text.startswith(' '):
                in_list = False
            prev_blank = False
    for name in raw_names:
        if name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    if not names:
        return [], f'the section "## {NAMES_SECTION}" lists no name'
    return names, None


def check_note(note, note_type, root, waive, names):
    result = Result(note)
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
    out, fails, checked, skipped = [], 0, 0, 0
    if reason:
        out.append(f'NOTE player-name check not made: {reason}')
    for note, note_type in notes:
        if note_type not in TYPES:
            out.append(f'SKIPPED {note.name}: type {note_type} has no '
                       'checks')
            skipped += 1
            continue
        result = check_note(note, note_type, args.world_root, args.waive,
                            names)
        checked += 1
        out += [f'FAIL {note.name}: {m}' for m in result.fails]
        out += [f'WAIVED {note.name}: {w}' for w in result.waived]
        fails += len(result.fails)
    out.append(f'{checked} note(s) checked, {fails} failure(s), '
               f'{skipped} skipped')
    return out, fails


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(' '.join(message.split()))


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = Parser(description=__doc__.split('\n')[0])
    parser.add_argument('--world-root', required=True)
    parser.add_argument('--type')
    parser.add_argument('--waive', action='append', default=[])
    parser.add_argument('notes', nargs='+')
    try:
        args = parser.parse_args(argv)
        out, fails = run(args)
    except UsageError as err:
        print(f'ERROR {err}')
        return 2
    print('\n'.join(out))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
