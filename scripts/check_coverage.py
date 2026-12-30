#!/usr/bin/env python3
"""Check a world's coverage ledgers and reference sheets.

Implements the checks of skills/source-extraction-standard.md that a script
can make. It reads meaning nowhere: whether a source supports a claim stays
with the writer and the critic.

Usage:
    python check_coverage.py world  --world-root <root>
    python check_coverage.py export --world-root <root> --world-json <file>

The reference sheets are the files directly in `reference/sheets/` under the
world root: one `<name>.md` per character and `world.md` or `world <n> <topic>.md` for
the world files. Subfolders are ignored. A character's name is its file name
without a leading number, plus the names in the sheet's `aliases` list; every
name lookup goes through that mapping, case-insensitively.

`world` mode checks every character note's coverage ledger, the reference
sheets (contradictions, asset inventory). `export` mode compares the derived
fields of an exported world.json (`role`, `appearance`, `spriteSets[].description`) with the
reference sheets and the cards.

Report lines start with FAIL, FLAGGED or PENDING. FAIL lines make the exit
code 1. A note or sheet that cannot be read or decoded, or whose frontmatter cannot be
read, gives a FAIL line and the other files are still checked. An unread sheet
supplies no fact;
in `export` mode, while one is unread, no owner is read or judged, and while a
character sheet is unread, a name without a sheet is not reported. Two
character notes of one cast member fail.
FLAGGED lists ledger rows for claims left unwritten for want of a
source; PENDING lists each owner's name in a sprite set description that can
be read in two ways, for the human to confirm. Neither fails. Standard
library only, plus pyyaml for the note frontmatter.
"""

import argparse
import json
import os
import re
import sys

try:
    import yaml
except ImportError:
    print('ERROR PyYAML is not installed; install it with: '
          'python -m pip install --user pyyaml')
    sys.exit(2)

SHEETS_DIR = 'reference/sheets'
WORLD_FILE = re.compile(r'world(?: \d+ |\.md$)')   # `world <n> <topic>.md` or the sheet tool's `world.md`
LEDGER_HEADING = 'Coverage ledger'
CARD_SECTIONS = ['Background', 'Body', 'Soul', 'Relationships',
                 'Intimate Dynamics', 'Voice / Dialogue', 'Story Seeds']
# Sections whose entries are labelled blocks (card-format.md): an entry
# starts at a bullet, a bold title line or a #### heading.
BLOCK_SECTIONS = {'Voice / Dialogue', 'Story Seeds'}
# The table sections of a reference sheet that the checker reads.
SHEET_SECTIONS = ['Occupations', 'Connections', 'Contradictions',
                  'Asset inventory']
PET_WORDS = (['pet', 'dog', 'cat', 'horse', 'chicken', 'bird', 'animal', 'companion', 'familiar', 'mount', 'puppy', 'kitten', 'goat', 'sheep', 'cow', 'pig', 'rabbit', 'duck', 'hen', 'rooster', 'donkey', 'llama', 'alpaca', 'fish', 'turtle', 'lizard', 'snake', 'ferret', 'hamster', 'mouse', 'rat'])
PET_NOUNS = '|'.join(PET_WORDS)


# -- markdown reading ---------------------------------------------------

def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read().replace('\r\n', '\n')


def load_front_matter(path):
    """split_front_matter of the file; a file that cannot be read or decoded is
    a problem of that file."""
    try:
        text = read(path)
    except UnicodeDecodeError:
        return {}, '', 'the file is not valid UTF-8'
    except OSError as error:
        return {}, '', f'the file cannot be read ({error.strerror})'
    return split_front_matter(text)


class RepeatedKey(yaml.YAMLError):
    """A key that stands twice in one mapping; PyYAML keeps only the last."""


class UniqueKeyLoader(yaml.SafeLoader):
    def __init__(self, stream):
        super().__init__(stream)
        self.checked = set()

    def flatten_mapping(self, node):
        # Checked before merge keys are expanded, so only written keys count;
        # a node seen again already holds its merged pairs.
        if node not in self.checked:
            self.checked.add(node)
            keys = set()
            merged = False
            for key_node, _ in node.value:
                if key_node.tag == 'tag:yaml.org,2002:merge':
                    if merged:
                        raise RepeatedKey('<<')
                    merged = True
                    continue
                if key_node.tag == 'tag:yaml.org,2002:value':  # the key `=`
                    key_node.tag = 'tag:yaml.org,2002:str'
                key = self.construct_object(key_node, deep=True)
                try:
                    if key in keys:
                        raise RepeatedKey(key)
                    keys.add(key)
                except TypeError:  # unhashable: the constructor refuses it
                    pass
        super().flatten_mapping(node)


def load_properties(block):
    """The value of a frontmatter block; an empty mapping for a block that
    holds nothing but comments."""
    loader = UniqueKeyLoader(block)
    try:
        node = loader.get_single_node()
        return {} if node is None else loader.construct_document(node)
    finally:
        loader.dispose()


def split_front_matter(text):
    """Return (properties, body, problem). `problem` says why a block that
    is opened cannot be read, and is None otherwise."""
    if text.startswith('\ufeff'):
        text = text[1:]
    lines = text.split('\n')
    if lines[0].rstrip() != '---':
        return {}, text, None
    end = next((i for i in range(1, len(lines))
                if lines[i].rstrip() == '---'), None)
    if end is None:
        return {}, text, 'the frontmatter block is opened and never closed'
    body = '\n'.join(lines[end + 1:]).lstrip('\n')
    try:
        front = load_properties('\n'.join(lines[1:end]))
    except RepeatedKey as error:
        return {}, body, ('the frontmatter is not valid YAML: the key '
                          f'"{error.args[0]}" stands twice')
    except Exception:  # building a value raises many kinds, not only YAMLError
        return {}, body, 'the frontmatter is not valid YAML'
    if not isinstance(front, dict):
        return {}, body, 'the frontmatter is not a list of properties'
    return front, body, None


# -- headings: a copy of the rules of the scanner in check_notes.py ------

HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$')
SETEXT = re.compile(r'^ {0,3}(=+|-+)[ \t]*$')
THEMATIC = re.compile(r'^ {0,3}([-*_])([ \t]*\1){2,}[ \t]*$')
LIST_START = re.compile(r'^ {0,3}([-*+]|\d{1,9}[.)])([ \t]|$)')
LIST_ITEM_FENCE = re.compile(
    r'^( *)(?:([-*+]|\d{1,9}[.)])([ \t]+))?(`{3,}|~{3,})')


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


def headings(lines, start=0):
    """(first line, level, title, line after) of each heading from `start`
    on, outside fences and comments, written with hashes or underlined."""
    return [(first, level, title, last + 1)
            for first, level, title, last in scan(lines, start)[2]]


# the line of hyphens under the first row of a table
TABLE_RULE = re.compile(r'^(?=.*\|)(?=.*-)[ \t|:-]+$')


def ends_section(lines, head):
    """False for a heading that the scanner makes of lines Markdown does not
    underline: a table, or the further text of a list item. Such a heading
    ends no section, so the lines under it stay read."""
    first, _, _, after = head
    if after - first == 1:
        return True
    if any(TABLE_RULE.match(line) for line in lines[first:after - 1]):
        return False
    if not lines[first].startswith('  '):
        return True
    above = next((line for line in reversed(lines[:first])
                  if line.strip() and not line.startswith(' ')), '')
    return not LIST_START.match(above)


def sections(lines, level, repeated=None):
    """Map the titles of headings of exactly `level` to their lines, up to
    the next heading of the same or a shallower level. A title that stands
    twice is added to `repeated`, when that list is given."""
    if isinstance(lines, str):
        lines = lines.split('\n')
    out = {}
    heads = [h for h in headings(lines)
             if h[1] <= level and ends_section(lines, h)]
    ends = [h[0] for h in heads[1:]] + [len(lines)]
    for (_, depth, title, after), end in zip(heads, ends):
        if depth != level:
            continue
        if repeated is not None and title in out:
            repeated.append(title)
        out[title] = lines[after:end]
    return out


def table_rows(lines):
    """Return (header, rows) for the first markdown table in lines; each row
    is a dict keyed by header. A missing table gives ([], [])."""
    rows = [[c.strip() for c in l.strip().strip('|').split('|')]
            for l in lines if l.strip().startswith('|')]
    rows = [r for r in rows if not all(re.fullmatch(r':?-+:?', c) for c in r)]
    if not rows:
        return [], []
    header = rows[0]
    return header, [dict(zip(header, r)) for r in rows[1:]]


def normalize(text):
    return ' '.join(text.split())


# -- notes ----------------------------------------------------------------

def split_entries(title, lines):
    """Return the entries of a card section as lists of lines."""
    if title in BLOCK_SECTIONS:
        start = re.compile(r'([-*]\s+\S|\*\*|#### )')
    else:
        start = re.compile(r'[-*]\s+\S')
    entries = []
    for line in lines:
        if start.match(line):
            entries.append([line])
        elif entries:
            entries[-1].append(line)
    return entries


class Note:
    def __init__(self, path):
        self.name = os.path.splitext(os.path.basename(path))[0]
        front, body, self.problem = load_front_matter(path)
        self.front = front
        twice = []
        self.sections = sections(body, 2, twice)
        self.repeated = [f'## {t}' for t in twice
                         if t in CARD_SECTIONS or t == 'Design Notes']
        twice = []
        sections(self.sections.get('Design Notes', []), 3, twice)
        self.repeated += [f'### {t}' for t in twice if t == LEDGER_HEADING]
        self.ledger = self._ledger()
        self.entries = {}
        self.preamble = ''
        for title in CARD_SECTIONS:
            if title not in self.sections:
                continue
            lines = self.sections[title]
            self.entries[title] = split_entries(title, lines)
            if title == 'Body':
                self.preamble = self._preamble(lines)

    @staticmethod
    def _preamble(lines):
        kept = []
        for l in lines:
            if re.match(r'[-*](\s|$)', l):
                break
            s = l.strip()
            if not s or re.fullmatch(r'_.*_', s):
                continue
            kept.append(s)
        return normalize(' '.join(kept))

    def _ledger(self):
        design = self.sections.get('Design Notes')
        if design is None:
            return None
        lines = sections(design, 3).get(LEDGER_HEADING)
        if lines is None:
            return None
        return table_rows(lines)[1]

    def is_character(self):
        return str(self.front.get('type', '')).strip('[] ') == 'character'

    def preamble_clauses(self):
        return [s for s in re.split(r'(?<=[.!?])\s+', self.preamble) if s]

    def expected_entries(self):
        keys = []
        for title, entries in self.entries.items():
            keys += [(title, str(i + 1)) for i in range(len(entries))]
        keys += [('Body', f'preamble {i + 1}')
                 for i in range(len(self.preamble_clauses()))]
        return keys


# -- the reference sheets ------------------------------------------------

def name_list(value):
    """Names from an `aliases` value: a list of strings, or one string."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if v is not None and str(v).strip()]


class SheetFile:
    """One file of reference/sheets/: a character sheet or a world file."""

    def __init__(self, path):
        self.file = os.path.basename(path)
        stem = os.path.splitext(self.file)[0]
        self.is_world = bool(WORLD_FILE.match(self.file))
        front, body, self.problem = load_front_matter(path)
        twice = []
        top = sections(body, 2, twice)
        self.repeated = [f'## {t}' for t in twice
                         if t in SHEET_SECTIONS and not self.problem]
        self.name = None if self.is_world else re.sub(r'^\d+ ', '', stem)
        self.aliases = [] if self.is_world else name_list(front.get('aliases'))
        self.occupations = [r['Occupation'] for r in table_rows(
            top.get('Occupations', []))[1] if r.get('Occupation')]
        self.connections = table_rows(top.get('Connections', []))[1]
        self.contradiction_header, self.contradictions = table_rows(
            top.get('Contradictions', []))
        self.assets = table_rows(top.get('Asset inventory', []))[1]
        if self.is_world:
            self.occupations, self.assets = [], []
        if self.problem:  # an unread sheet supplies no fact
            self.aliases, self.occupations, self.assets = [], [], []
            self.connections, self.contradictions = [], []


class Sheets:
    """Every sheet of a world, and the mapping from names to cast members."""

    def __init__(self, folder):
        self.files = []
        for fn in sorted(os.listdir(folder)):
            path = os.path.join(folder, fn)
            if fn.endswith('.md') and os.path.isfile(path):
                self.files.append(SheetFile(path))
        self.names = {}      # casefolded name -> casefolded canonical name
        self.members = {}    # casefolded canonical name -> SheetFile
        self.problems = []
        claimed = {}         # casefolded name -> SheetFile that claims it
        for sf in self.files:
            if sf.name is None or sf.problem:
                continue
            key = sf.name.casefold()
            for name in [sf.name] + sf.aliases:
                other = claimed.get(name.casefold())
                if other is not None and other is not sf:
                    self.problems.append(
                        f'{other.file} and {sf.file} both claim the name '
                        f'{name}')
                    continue
                claimed[name.casefold()] = sf
                self.names[name.casefold()] = key
            self.members.setdefault(key, sf)

    def resolve(self, name):
        """The casefolded canonical name of the cast member `name` names, or
        None."""
        return self.names.get(name.strip().casefold())

    def key(self, name):
        return self.resolve(name) or name.strip().casefold()

    def names_of(self, member):
        sf = self.members[member]
        return [sf.name] + sf.aliases

    def connections(self):
        return [r for sf in self.files for r in sf.connections]

    def owners_of(self, name):
        member = self.key(name)
        return {r['From'] for r in self.connections()
                if r.get('Kind', '').casefold() == 'ownership'
                and self.key(r.get('To', '')) == member}


# -- the checks -------------------------------------------------------------

class Report:
    def __init__(self):
        self.fails, self.flagged, self.pending = [], [], []

    def fail(self, msg):
        self.fails.append(msg)

    def lines(self):
        out = ([f'FAIL {m}' for m in self.fails]
               + [f'FLAGGED {m}' for m in self.flagged]
               + [f'PENDING {m}' for m in self.pending])
        out.append(f'{len(self.fails)} failure(s), {len(self.flagged)} '
                   f'flagged, {len(self.pending)} pending')
        return out


def load_world(root):
    """Return (notes, sheets, problems, unread). `notes` maps a cast member to
    every character note that resolves to it; `problems` are the files and
    headings that cannot be read, and each member with two notes; `unread` are
    the keys of the notes whose frontmatter cannot be read."""
    problems, unread = [], set()
    folder = os.path.join(root, *SHEETS_DIR.split('/'))
    sheets = Sheets(folder) if os.path.isdir(folder) else None
    for sf in sheets.files if sheets else []:
        where = f'{SHEETS_DIR}/{sf.file}'
        if sf.problem:
            problems.append(f'{where}: {sf.problem}; the sheet is not checked')
        problems += [f'{where}: the heading "{h}" stands twice; merge the two '
                     'sections' for h in sf.repeated]
    notes = {}
    notes_dir = os.path.join(root, 'notes')
    if os.path.isdir(notes_dir):
        for fn in sorted(os.listdir(notes_dir)):
            if fn.endswith('.md'):
                note = Note(os.path.join(notes_dir, fn))
                key = (sheets.key(note.name) if sheets
                       else note.name.casefold())
                if note.problem:
                    problems.append(f'notes/{fn}: {note.problem}; the note is '
                                    'not checked')
                    unread.add(key)
                elif note.is_character():
                    problems += [f'notes/{fn}: the heading "{h}" stands twice; '
                                 'the ledger of this note is not checked until '
                                 'the two sections are merged'
                                 for h in note.repeated]
                    notes.setdefault(key, []).append(note)
    for same in notes.values():
        if len(same) > 1:
            files = ' and '.join(f'notes/{n.name}.md' for n in same)
            problems.append(f'{files} are character notes of one cast member; '
                            'keep one')
    return notes, sheets, problems, unread


def source_exists(root, item):
    """True when `item` is a file that resolves to a place inside the
    world's reference/ folder."""
    item = item.strip().strip('[]').split('|')[0].split('#')[0].strip()
    if item.startswith('reference/'):
        item = item[len('reference/'):]
    if not item:
        return False
    base = os.path.realpath(os.path.join(root, 'reference'))
    target = os.path.realpath(os.path.join(base, *item.split('/')))
    try:
        inside = os.path.commonpath([base, target]) == base
    except ValueError:  # a path on another drive
        return False
    return inside and os.path.isfile(target)


def entry_key(entry):
    """Split a ledger Entry cell into (entry, claim suffix)."""
    m = re.fullmatch(r'(preamble \d+|\d+|unwritten)(?:[. ](\S+))?',
                     entry.strip())
    return (m.group(1), m.group(2)) if m else (entry.strip(), None)


def check_ledger(root, note, report):
    if note.repeated:  # entry numbers have no single meaning
        return
    if note.ledger is None:
        report.fail(f'{note.name}: no "### {LEDGER_HEADING}" under Design Notes')
        return
    expected = set(note.expected_entries())
    covered, seen = set(), set()
    for row in note.ledger:
        section = row.get('Section', '')
        raw = row.get('Entry', '').strip()
        entry, _ = entry_key(raw)
        source = row.get('Source', '').strip()
        claim = row.get('Claim', '').strip()
        label = f'{section} {raw}'
        if (section, raw) in seen:
            report.fail(f'{note.name}: ledger key {label} appears twice')
        seen.add((section, raw))
        if not claim:
            report.fail(f'{note.name}: ledger row {label} has an empty Claim '
                        'cell')
        flagged = source.casefold() == 'flagged'
        if entry == 'unwritten':
            if not flagged:
                report.fail(f'{note.name}: ledger row {label} is unwritten '
                            'and must have Source flagged')
            else:
                report.flagged.append(
                    f'{note.name}: {section}: "{claim}" has no source and is '
                    'not written; returned to the human')
            continue
        if (section, entry) not in expected:
            report.fail(f'{note.name}: ledger row {label}: '
                        'no such entry in the note')
            continue
        covered.add((section, entry))
        if flagged:
            report.fail(f'{note.name}: ledger row {label} is flagged but the '
                        'claim is written into the card; remove it or find '
                        'its source')
        elif not source:
            report.fail(f'{note.name}: ledger row {label} names no source '
                        '(write the source, or leave the claim unwritten and '
                        'flagged)')
        elif source.casefold() == 'invented':
            # a seed the writer made up; every other claim needs a source
            if section != 'Story Seeds':
                report.fail(f'{note.name}: ledger row {label} is invented, '
                            'but only a Story Seeds row may be; name its '
                            'source')
        elif source.casefold().startswith('inferred:'):
            if not source[len('inferred:'):].strip():
                report.fail(f'{note.name}: ledger row {label} is inferred '
                            'but names no evidence (write the sheet facts '
                            'and the anime or manga addresses it rests on)')
        else:
            for item in source.split(';'):
                if not source_exists(root, item):
                    report.fail(f'{note.name}: ledger row {label} names '
                                f'{item.strip()}, which is not a file under '
                                'reference/')
    for key in note.expected_entries():
        if key not in covered:
            report.fail(f'{note.name}: {key[0]} {key[1]} has no ledger row')


def check_sheets(sheets, report):
    for problem in sheets.problems:
        report.fail(f'{problem}; a name belongs to one cast member')
    for sf in sheets.files:
        if sf.problem:
            continue
        sources = [h for h in sf.contradiction_header
                   if h.casefold().startswith('source')]
        for row in sf.contradictions:
            count = sum(1 for h in sources if row.get(h, '').strip())
            if count < 2:
                report.fail(f'{sf.file}: Contradictions: '
                            f'"{row.get("Fact", "")}" has {count} '
                            'source(s); a contradiction needs two')
        sets = {}
        for r in sf.assets:
            sets.setdefault(r.get('Set', ''), set()).add(r.get('Hash', ''))
        names = list(sets)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if sets[a] == sets[b]:
                    report.fail(f'{sf.file}: Asset inventory: {sf.name}: '
                                f'sets "{a}" and "{b}" have identical file '
                                'hashes; record them as one set')


def missing_sheets(report):
    report.fail(f'{SHEETS_DIR}/ does not exist')


def check_world(root):
    report = Report()
    notes, sheets, problems, _ = load_world(root)
    for problem in problems:
        report.fail(problem)
    for same in notes.values():
        for note in same:
            check_ledger(root, note, report)
    if sheets is None:
        missing_sheets(report)
    else:
        check_sheets(sheets, report)
    return report


def full_name(char):
    return ' '.join(p for p in (char.get('name', ''), char.get('lastName', ''))
                    if p).strip()


NOT_OWNERS = {'anyone', 'anybody', 'someone', 'somebody', 'nobody',
              'noone', 'no', 'none', 'everyone'}
WORD = r"[^\W\d_][\w'’-]*"
# what stands in front of a word's first letter or digit
OPENING_MARKS = r'^[\W_]+'


def is_known(reading, known):
    """True when `reading` is a known name or the first words of one."""
    low = reading.casefold()
    return any(k == low or k.startswith(low + ' ') for k in known)


def named_owners(text, name, known):
    """Names the description writes as an owner of the character `name`,
    each as (owner, left_out, other): the word left out of the name, or the
    second known reading of it, else None.

    A capitalised word (first character upper case, in any script) is a
    name, together with the capitalised words after it. After "owned by"
    and the like, a word in lower case counts only when it is one of the
    casefolded cast or connection names in `known`.

    In front of `'s`, marks that open a word are not part of it. The first
    word of a sentence is left out when the rest of the run is known and the
    whole run is not.
    """
    found = []
    phrase = (r"(?i:\bowned by|\bbelongs to|\bpet of|\bcompanion of)"
              rf"\s+({WORD}(?:\s+{WORD})*)")
    for m in re.finditer(phrase, text):
        words = m.group(1).split()
        first = words[0]
        if first.casefold() in NOT_OWNERS:
            continue
        if first[:1].isupper():
            run = []
            for w in words:
                if not w[:1].isupper():
                    break
                run.append(w)
            found.append((' '.join(run), None, None))
        elif any(k == first.casefold() or k.startswith(first.casefold() + ' ')
                 for k in known):
            found.append((first, None, None))
    possessive = (rf"({WORD})['’]s (?:\w+ ){{0,2}}"
                  rf"(?i:{PET_NOUNS}|{re.escape(name)})\b")
    for m in re.finditer(possessive, text):
        if not m.group(1)[:1].isupper():
            continue
        run = [m.group(1)]
        head = text[:m.start(1)]
        before = head.split()
        if head and not head[-1].isspace() and not any(
                c.isalnum() for c in before[-1]):
            before.pop()  # marks in front of the word that carries the 's
        while before:
            w = re.sub(OPENING_MARKS, '', before[-1])
            if not (re.fullmatch(WORD, w) and w[:1].isupper()):
                break
            run.insert(0, w)
            before.pop()
        owner, left_out, other = ' '.join(run), None, None
        starts_sentence = (not any(c.isalnum() for t in before for c in t)
                           or before[-1].endswith(('.', '!', '?')))
        rest = ' '.join(run[1:])
        if rest and starts_sentence and is_known(rest, known):
            if is_known(owner, known):
                other = rest
            else:
                owner, left_out = rest, run[0]
        found.append((owner, left_out, other))
    return found


def check_export(root, world_json):
    report = Report()
    notes, sheets, problems, unread = load_world(root)
    for problem in problems:
        report.fail(problem)
    if sheets is None:
        missing_sheets(report)
        return report
    for problem in sheets.problems:
        report.fail(f'{problem}; a name belongs to one cast member')
    with open(world_json, encoding='utf-8') as f:
        data = json.load(f)
    # An unread sheet may hold an ownership row; an unread character sheet may
    # also hold an alias. What depends on that is not reported.
    unread_sheets = [sf for sf in sheets.files if sf.problem]
    unread_cast = any(not sf.is_world for sf in unread_sheets)
    for char in data.get('characters', []):
        name = full_name(char)
        member = sheets.key(name)
        same = notes.get(member)
        if same is None:
            if member in unread:  # already reported
                continue
            if unread_cast and member not in sheets.members:
                continue
            report.fail(f'{name}: exported character has no character note')
            continue
        # with two notes, already reported, no one preamble is the right one
        if (len(same) == 1
                and normalize(char.get('appearance') or '') != same[0].preamble):
            report.fail(f'{name}: appearance differs from the note\'s '
                        'Body preamble')
        if member not in sheets.members:
            if unread_cast:
                continue
            report.fail(f'{name}: exported character has a card but no '
                        f'character sheet under {SHEETS_DIR}/')
            continue
        role = char.get('role', '')
        for occ in sheets.members[member].occupations:
            if not re.search(rf'(?<!\w){re.escape(occ)}(?!\w)', role,
                             re.IGNORECASE):
                report.fail(f'{name}: role lacks the occupation "{occ}" '
                            'that the reference sheet lists')
        owners = sheets.owners_of(name)
        allowed = set()
        for o in owners:
            allowed.add(o.casefold())
            om = sheets.resolve(o)
            if om in sheets.members:
                allowed |= {n.casefold() for n in sheets.names_of(om)}
        known = (set(sheets.names)
                 | {r.get(k, '').casefold() for r in sheets.connections()
                    for k in ('From', 'To')})
        # an unread sheet may hold an owner or the whole of a name
        for sset in [] if unread_sheets else char.get('spriteSets', []):
            for owner, left_out, other in named_owners(
                    sset.get('description', ''), name, known):
                where = (f'{name}: sprite set "{sset.get("name", "")}": '
                         f'owner read as {owner}')
                if left_out:
                    report.pending.append(
                        f'{where}; the word "{left_out}" is left out as the '
                        'first word of a sentence; confirm that it is not part '
                        'of the name')
                if other:
                    report.pending.append(
                        f'{where}, and {other} is a known name too; confirm '
                        f'that "{owner.split()[0]}" is part of the name')
                if not any(
                        owner.casefold() == a
                        or a.startswith(owner.casefold() + ' ')
                        for a in allowed):
                    listed = ', '.join(sorted(owners)) or 'no owner'
                    report.fail(f'{name}: sprite set "{sset.get("name", "")}" '
                                f'description names {owner} as owner; the '
                                f'Connections tables list {listed}')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='mode', required=True)
    for mode in ('world', 'export'):
        p = sub.add_parser(mode)
        p.add_argument('--world-root', required=True)
        if mode == 'export':
            p.add_argument('--world-json', required=True)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if args.mode == 'world':
        report = check_world(args.world_root)
    else:
        report = check_export(args.world_root, args.world_json)
    print('\n'.join(report.lines()))
    return 1 if report.fails else 0


if __name__ == '__main__':
    sys.exit(main())
