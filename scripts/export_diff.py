#!/usr/bin/env python3
"""Diff-based update for ainime .sbworld exports.

Reads the project's source documents (foundation.md, direction.md), generates
candidate field values, and diffs them against the project's versioned
exports/ainime/world.json.  That is the versioned file the archive is built from
(with the release command's `build`, world_release.py); the .sbworld archive is never edited here.
Which copy a correction goes to first is stated in the export skill, "Which copy counts".
This script writes world.json only and never reads or writes an archive.

Changes are never applied silently -- the diff is shown first, and only
named fields are updated.

Usage:
    python export_diff.py <project-root>                     # show diff
    python export_diff.py <project-root> --apply field ...   # apply named fields
    python export_diff.py <project-root> --apply-all         # apply every differing field that clears none

<project-root> is the project root that setup created: project/ sits directly
under it.  If it does not, the script uses the one subdirectory that has a
project/ folder and no exports/ainime/world.json of its own; with two or more,
or with a world file of its own, it stops.  It reads project/foundation.md and
project/direction.md there, and world.json inside <project-root>/exports/ainime/,
and prints the folder and world file it pairs.

An empty source (a section with nothing under its heading, a direction
document with no text) would clear the field.  Only --apply <field> does that.
A list section is compared only when each nonblank line is a plain list item
(-, *, +, or a number of up to nine digits with . or )): no indented code, and no
thematic break, fence or heading, on the line or inside the item. Otherwise the
run says that it is not compared.  Headings are read as check_notes.py reads
them, outside comments and fences.  A section ends at the next
first- or second-level heading.  A heading that stands twice is not compared.
A line of three or more hyphens directly under text makes that text a heading,
where a horizontal rule may have been meant (under a table or the further text of a list item it makes none): a section that ends at one is not
compared, unless its own heading is written that way.
A world file holding a number that a rewrite would change, or text that cannot
be written as UTF-8, is refused.

A run that applies takes world.json.apply-lock, which keeps two runs of this
script apart.  A lock left by a killed run is removed by hand.  Just before
the replace the run compares world.json with the bytes it loaded, so an edit
saved before that comparison is kept; it then compares its temporary file with
the bytes it wrote.  A run removes only the lock it created.  A program that saves the file in the
instant between the comparison and the replace is not seen, and its edit is
lost.
"""

import argparse
import difflib
import json
import math
import os
import re
import sys
import tempfile
import textwrap
from decimal import Decimal, InvalidOperation

# -- field map (source document -> world.json) -------------------------

FOUNDATION_TEXT_FIELDS = [
    ("Setting Summary", "settingSummary"),
    ("Genre and Tone", "genre"),
    ("Community", "communityDescription"),
    ("World Introduction", "introText"),
    ("Opening Situation", "initialStoryArc"),
    ("Era", "calendarConfig.eraReminder"),
    # the platform reads this key at the top level only; a copy under calendarConfig is ignored and never read here
    ("Daily Directive", "dailyPlannerDirective"),
]

FOUNDATION_LIST_FIELDS = [
    ("Inspirations", "inspirations"),
    ("Tonal Inspirations", "tonalInspirations"),
    ("Key Tropes and Themes", "keyTropesAndThemes"),
]

# -- helpers -----------------------------------------------------------

class WorldError(ValueError):
    """world.json cannot be used or written as it is."""


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def unique_keys(pairs):
    """JSON object hook: the reader keeps only the last value of a repeated key,
    and writing the file back would drop the others."""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise WorldError(f"the key '{key}' stands twice in one object")
        obj[key] = value
    return obj


def exact_float(text):
    """JSON number hook: refuse a number that writing it back would change."""
    value = float(text)
    try:
        same = not math.isinf(value) and Decimal(text) == Decimal(repr(value))
    except InvalidOperation:  # an exponent beyond what Decimal holds
        same = False
    if not same:
        raise WorldError(f"the number {text} would change when written back")
    return value


def no_constant(text):
    """JSON hook for NaN and the infinities, which are not JSON."""
    raise WorldError(f"{text} is not a JSON number")


def load_world(world_path, raw=None):
    """Read the versioned world.json.  Returns (world, eol, trailing_newline)
    so a write can keep the file's line endings and final newline."""
    if raw is None:
        raw = read_bytes(world_path)
    eol = "\r\n" if b"\r\n" in raw else "\n"
    trailing = raw.endswith(b"\n")
    world = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys,
                       parse_float=exact_float, parse_constant=no_constant)
    if not isinstance(world, dict):
        raise WorldError("the top level is not an object")
    return world, eol, trailing


def save_world(world_path, world, eol, trailing, loaded=None):
    """Write world.json with the layout the file had (2-space indent).  With
    loaded (the bytes first read), replace nothing if the file has changed."""
    text = json.dumps(world, indent=2, ensure_ascii=False)
    if trailing:
        text += "\n"
    try:
        data = text.replace("\n", eol).encode("utf-8")
    except UnicodeEncodeError as error:  # a lone surrogate
        raise WorldError(f"it holds text that cannot be written as UTF-8 ({error.reason})")
    # a unique temp file created exclusively by this call; only it is removed
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(world_path)),
                               prefix="world.json.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if loaded is not None:
            try:
                current = read_bytes(world_path)
            except FileNotFoundError:
                current = None
            if current != loaded:
                raise WorldError("the file changed during the run")
        if read_bytes(tmp) != data:
            raise WorldError("the temporary file changed during the run")
        os.replace(tmp, world_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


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


def body_start(lines):
    """The index of the first line after a closed frontmatter block, else 0."""
    if lines[0].rstrip() == "---":
        for end in range(1, len(lines)):
            if lines[end].rstrip() == "---":
                return end + 1
    return 0


# the line of hyphens under the first row of a table
TABLE_RULE = re.compile(r"^(?=.*\|)(?=.*-)[ \t|:-]+$")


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


def boundaries(lines):
    """The headings that begin and end the sections of a document."""
    return [h for h in headings(lines, body_start(lines))
            if h[1] <= 2 and ends_section(lines, h)]


def section_lines(content, heading):
    """The lines under each second-level heading of that title, up to the next
    first- or second-level heading or EOF."""
    lines = content.split("\n")
    heads = boundaries(lines)
    ends = [h[0] for h in heads[1:]] + [len(lines)]
    return [lines[after:end]
            for (_, level, title, after), end in zip(heads, ends)
            if level == 2 and title == heading]


def find_sections(content, heading):
    """The text of each section of that title."""
    return ["\n".join(lines).strip() for lines in section_lines(content, heading)]


def hyphen_end(content, heading):
    """The text above the hyphens, when the section ends at a heading
    underlined with three or more hyphens: its author may have meant a
    horizontal rule, and then the section is longer than it reads. None
    otherwise, and when the requested heading is underlined itself."""
    lines = content.split("\n")
    heads = boundaries(lines)
    for (first, level, title, after), following in zip(heads, heads[1:]):
        if level == 2 and title == heading:
            start, end_level, above, end = following
            # an underlined heading takes at least two lines
            underlined = end - start > 1 and len(lines[end - 1].strip()) >= 3
            return above if after - first == 1 and underlined and end_level == 2 else None
    return None


def extract_section(content, heading):
    """None when the heading is absent, empty text when nothing stands under it.
    A heading that stands twice is the caller's to refuse."""
    found = find_sections(content, heading)
    return found[0] if found else None


# marker indent, marker, the space after it, the item's text
LIST_ITEM = re.compile(r"( *)([-*+]|\d{1,9}[.)])(?:([ \t]+)(\S.*?)?)?[ \t]*$")
# at any indent, unlike THEMATIC
BREAK = re.compile(r"\s*([-*_])([ \t]*\1){2,}[ \t]*$")


def opens_other_block(text):
    """Whether a line, or the text of an item at any depth of markers, is a
    thematic break, a heading, a fence or indented code."""
    while text:
        if BREAK.match(text) or HEADING.match(text) or fence_open(text):
            return True
        m = LIST_ITEM.match(text)
        if not m:
            return False
        if m.group(4) and len(m.group(3)) > 4:
            return True
        text = m.group(4)
    return False


def extract_list_items(content, heading):
    """Markdown list items under a ## heading.  Returns (items, None), or
    (None, line) for the first nonblank line that is no plain list item.  Both
    are None when the heading is absent."""
    found = section_lines(content, heading)
    if not found:
        return None, None
    items = []
    column = 0  # where the text of the item above starts; 0 before the first
    for line in found[0]:
        if not line.strip():
            continue
        m = LIST_ITEM.match(line.expandtabs(4))
        # further in than three columns past the item above, it is code
        if not m or len(m.group(1)) > column + 3 or opens_other_block(line.lstrip()):
            return None, line.strip()
        column = len(m.group(1)) + len(m.group(2)) + len(m.group(3) or " ")
        if m.group(4):
            items.append(m.group(4).strip())
    return items, None


def resolve_nested(obj, dotted_key):
    """Read a dotted key like 'calendarConfig.eraReminder' from a dict."""
    for part in dotted_key.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def set_nested(obj, dotted_key, value):
    """Write a dotted key into a nested dict."""
    parts = dotted_key.split(".")
    for part in parts[:-1]:
        obj = obj.setdefault(part, {})
        if not isinstance(obj, dict):
            raise WorldError(f"'{part}' is not an object")
    obj[parts[-1]] = value


def field_diff(name, old, new):
    """Human-readable diff for one field.  Returns None if identical."""
    if old == new:
        return None

    if isinstance(old, list) and isinstance(new, list):
        removed = [x for x in old if x not in new]
        added = [x for x in new if x not in old]
        kept_old = [x for x in old if x in new]
        kept_new = [x for x in new if x in old]
        if kept_old != kept_new or not (removed or added):
            # order or number of repeats changed: show both lists whole
            return "\n".join(difflib.unified_diff(
                [json.dumps(x, ensure_ascii=False) for x in old],
                [json.dumps(x, ensure_ascii=False) for x in new],
                fromfile=f"{name} (world.json order)",
                tofile=f"{name} (source doc order)",
                n=len(old) + len(new),
                lineterm="",
            ))
        lines = []
        for r in removed:
            lines.append(f"  - {r}")
        for a in added:
            lines.append(f"  + {a}")
        return "\n".join(lines)

    if isinstance(old, str) and isinstance(new, str):
        diff = list(difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{name} (world.json)",
            tofile=f"{name} (source doc)",
            lineterm="",
        ))
        return "\n".join(diff) if diff else None

    return f"  world.json: {repr(old)[:200]}\n  source:     {repr(new)[:200]}"


def direction_candidate(content):
    """The body of the direction document: no frontmatter, and no title line
    that equals the title property.  Empty text when the body is empty or holds
    one first-level heading only.  None when the frontmatter never closes."""
    lines = content.split("\n")
    title = None
    if lines[0].rstrip() == "---":
        for end in range(1, len(lines)):
            if lines[end].rstrip() == "---":
                break
        else:
            return None
        for line in lines[1:end]:
            if line.startswith("title:"):
                # a one-line scan: other YAML forms do not match, so the line is kept
                title = line[len("title:"):].strip()
                if len(title) > 1 and title[0] == title[-1] and title[0] in "\"'":
                    title = title[1:-1]
        lines = lines[end + 1:]
    while lines and not lines[0].strip():
        del lines[0]
    if not lines:
        return ""
    first = next((h for h in headings(lines) if h[:2] == (0, 1)), None)
    if first:
        _, _, text, after = first
        if not any(line.strip() for line in lines[after:]):
            return ""
        if title is not None and text == title:
            del lines[:after]
            while lines and not lines[0].strip():
                del lines[0]
    return "\n".join(lines).rstrip()


def find_project(root):
    """The folder whose project/ documents belong to the root's world file."""
    if os.path.isdir(os.path.join(root, "project")):
        return root
    found = [d for d in sorted(os.listdir(root))
             if os.path.isdir(os.path.join(root, d, "project"))]
    if not found:
        sys.exit("No project/ folder found under the project root.")
    if len(found) > 1:
        sys.exit(f"ERROR several folders hold a project/ folder: {', '.join(found)}; "
                 "give the project root itself.")
    nested = os.path.join(root, found[0])
    if os.path.exists(os.path.join(nested, "exports", "ainime", "world.json")):
        sys.exit(f"ERROR {nested} has its own world file; run the script on that folder.")
    return nested


# -- main --------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Diff source documents against the versioned world.json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              export_diff.py ./repo                                # show diff
              export_diff.py ./repo --apply communityDescription   # one field
              export_diff.py ./repo --apply-all                    # all that clear no field
        """),
    )
    parser.add_argument("project_root")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--apply", nargs="+", metavar="FIELD",
        help="apply only the named field(s)",
    )
    group.add_argument(
        "--apply-all", action="store_true",
        help="apply every differing field except one that the source would clear",
    )
    args = parser.parse_args()
    # authored text may hold characters the output's code page lacks
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")

    root = args.project_root

    project_dir = find_project(root)

    foundation_path = os.path.join(project_dir, "project", "foundation.md")
    direction_path = os.path.join(project_dir, "project", "direction.md")
    exports_dir = os.path.join(root, "exports", "ainime")

    if not os.path.exists(foundation_path):
        sys.exit(f"foundation.md not found at {foundation_path}")

    world_path = os.path.join(exports_dir, "world.json")
    if not os.path.exists(world_path):
        sys.exit(f"world.json not found at {world_path}")

    print(f"Project folder: {project_dir}  World file: {world_path}")
    if not (args.apply or args.apply_all):
        run(args, foundation_path, direction_path, world_path)
        return

    # one applying run at a time; only the lock this run created is removed
    lock = world_path + ".apply-lock"
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        sys.exit(f"ERROR {lock} exists: another run is applying. If no run is active, "
                 "remove the file by hand.")
    created = identity(lock)
    try:
        run(args, foundation_path, direction_path, world_path)
    finally:
        if identity(lock) == created:
            os.remove(lock)
        else:
            print(f"NOTE {lock} is no longer the lock this run created; "
                  "anything now at that name is left in place.", file=sys.stderr)


def identity(path):
    """What tells one file at a path from another; None when it cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino, st.st_mtime_ns


def run(args, foundation_path, direction_path, world_path):
    """Compare the sources with the world file and apply the chosen fields."""
    # read sources
    with open(foundation_path, encoding="utf-8-sig") as f:
        foundation = f.read()

    direction = None
    if os.path.exists(direction_path):
        with open(direction_path, encoding="utf-8-sig") as f:
            direction = direction_candidate(f.read())
        if direction is None:
            sys.exit(f"ERROR the frontmatter block of {direction_path} is never closed.")
    else:
        print(f"{direction_path} not found; arcManagerGuidance is not compared.")

    # build candidates from source documents
    candidates = {}
    not_compared = {}
    for heading, field in FOUNDATION_TEXT_FIELDS + FOUNDATION_LIST_FIELDS:
        above = hyphen_end(foundation, heading)
        if len(find_sections(foundation, heading)) > 1:
            not_compared[field] = (f'{field} is not compared: the section "{heading}" '
                                   "stands twice")
        elif above is not None:
            not_compared[field] = (f'{field} is not compared: the section "{heading}" '
                                   f"ends at a line of hyphens that makes a heading of: {above!r}")
    for heading, field in FOUNDATION_TEXT_FIELDS:
        val = extract_section(foundation, heading)
        if val is not None and field not in not_compared:
            candidates[field] = val

    for heading, field in FOUNDATION_LIST_FIELDS:
        if field in not_compared:
            continue
        val, bad = extract_list_items(foundation, heading)
        if bad is not None:
            not_compared[field] = (f'{field} is not compared: the section "{heading}" '
                                   f"holds a line that is no list item: {bad!r}")
        elif val is not None:
            candidates[field] = val

    if direction is not None:
        candidates["arcManagerGuidance"] = direction

    # load the versioned world.json
    try:
        loaded = read_bytes(world_path)
        world, eol, trailing = load_world(world_path, loaded)
    except (OSError, ValueError) as error:
        sys.exit(f"ERROR cannot use {world_path}: {error}")

    # a parent that is present and no object: nothing under it can be compared
    for field in candidates:
        obj = world
        for part in field.split(".")[:-1]:
            if part not in obj:
                break
            obj = obj[part]
            if not isinstance(obj, dict):
                sys.exit(f"ERROR cannot use {world_path}: '{part}' is not an object")

    for line in not_compared.values():
        print(line)

    # diff
    diffs = {}
    for field, new_val in candidates.items():
        old_val = resolve_nested(world, field)
        diff_text = field_diff(field, old_val, new_val)
        if diff_text:
            if new_val in ("", []):
                diff_text = (f"  (clears the field: the source is empty; "
                             f"only --apply {field} does it)\n{diff_text}")
            diffs[field] = (old_val, new_val, diff_text)

    if not diffs:
        if not_compared:
            print("No differences in the compared fields; "
                  f"not compared: {', '.join(not_compared)}.")
        else:
            print("No differences between source documents and world.json.")
        return

    # display
    print(f"\n{'=' * 60}")
    print(f"  {len(diffs)} field(s) differ")
    print(f"{'=' * 60}")

    for field, (_, _, diff_text) in diffs.items():
        print(f"\n-- {field} --")
        print(diff_text)

    print(f"\n{'=' * 60}")
    print(f"  Differing fields: {', '.join(diffs.keys())}")
    print(f"{'=' * 60}\n")

    # apply?
    fields_to_apply = set()
    if args.apply_all:
        for field, (_, new_val, _) in diffs.items():
            if new_val in ("", []):
                print(f"  Skipping {field} -- it would clear the field; name it with --apply.")
            else:
                fields_to_apply.add(field)
    elif args.apply:
        for f in args.apply:
            if f in not_compared:
                print(f"  Skipping {f} -- it was not compared.")
            elif f not in diffs:
                print(f"  Skipping {f} -- no difference found.")
            else:
                fields_to_apply.add(f)

    if not fields_to_apply:
        if not args.apply and not args.apply_all:
            print("  Run with --apply <field> ... or --apply-all to update.")
        return

    # apply to the in-memory world, then write world.json only
    try:
        for field in fields_to_apply:
            _, new_val, _ = diffs[field]
            set_nested(world, field, new_val)
        save_world(world_path, world, eol, trailing, loaded)
    except (OSError, WorldError) as error:
        sys.exit(f"ERROR nothing was written to {world_path}: {error}")
    for field in fields_to_apply:
        print(f"  Updated: {field}")
    print(f"  Wrote {world_path}")
    print("  Build the archive with the release command (world_release.py build) when the edits are done.")
    print("Done.")


if __name__ == "__main__":
    main()
