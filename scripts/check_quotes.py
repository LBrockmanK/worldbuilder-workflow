#!/usr/bin/env python3
"""Check a batch fact list: the shape of the list, and that every 「quote」 is found verbatim in its source.

A fact list is the file a sweep worker writes for one batch of sources: four sections (`## Characters`,
`## Connections`, `## Within-batch discrepancies`, `## Coverage`). A quote is one contiguous span of a source
line (white space and the corner brackets are ignored). A line that cites a source file and holds a quote
must find the quote in EVERY file it cites. In a discrepancy row, Side A is checked only against Source A
and Side B only against Source B. Counted in lines, not quotes: a line with two unmatched quotes is one
unmatched line.

A cited source is a path that starts with the settings' `source_prefix` (default `raw/`) and is read from
the world's `reference/` folder. Which lines of a source file hold text, and what a world's batch files are
named, come from the world's settings file `reference/source-checks.json` (see `Settings`); a world with
no such file gets every default.

Structure failures (exit status 3): a missing heading, working notes left in the list, a discrepancy table
with a header and no rows and no `None found.`, a discrepancy row of the wrong width, a discrepancy side
without a 「」 quote, a quote cut with an ellipsis that drops words (`…`, `...`; an ellipsis the source line
holds itself is part of the contiguous span and passes), a Coverage table whose paths differ from the batch
file's (only when the settings name the batch files), and a Coverage count that differs from the count
derived from the list's own rows (the fact bullets, connection rows and discrepancy rows that cite the
source; a source with no rows must carry 0).

  python check_quotes.py "<fact list>" --world-root <world root> [--settings <file>]
                         [--remove [--remove-row-failures]] [--lines N ...] [--reason TEXT] [--fix-coverage]

Exit status 0 when clean, 1 when a quote is unmatched, 2 when the settings file is wrong, 3 when the list
is not in the required shape. With --remove the unmatched lines are taken out of the list and appended,
with the reason, to the file beside it whose name has `Removed` for the first `Fact list` (removal, never
rewording); taking a line out takes one off the Coverage count of each source it cites, and an emptied
discrepancy table becomes `None found.`. --remove-row-failures also removes the lines that fail the
row-level structure rules (a side without a quote, an ellipsis cut). --fix-coverage sets every Coverage
count to the count the rows derive and lists each correction in the Removed file.
Standard library only. Tests: python -m pytest tests
"""
import argparse
import copy
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

QUOTE = re.compile(r"「(.*?)」")
_ELLIPSIS = re.compile(r"…+|\.{3,}")
REQUIRED_HEADINGS = ["## Characters", "## Connections", "## Within-batch discrepancies", "## Coverage"]
DISC_HEADING = "Within-batch discrepancies"
SETTINGS_FILE = "reference/source-checks.json"


# ---------------------------------------------------------------- the settings

class SettingsError(Exception):
    """The settings file is unreadable, holds a key the tools do not know, or holds a value of the wrong type."""


def _bad(key, why):
    raise SettingsError("settings key %r: %s" % (key, why))


def _text(key, v):
    if not isinstance(v, str):
        _bad(key, "must be text")
    return v


def _text_or_null(key, v):
    return None if v is None else _text(key, v)


def _whole(key, v):
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        _bad(key, "must be a whole number, 0 or more")
    return v


def _whole_or_null(key, v):
    return None if v is None else _whole(key, v)


def _bool(key, v):
    if not isinstance(v, bool):
        _bad(key, "must be true or false")
    return v


def _list_of_text(key, v):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        _bad(key, "must be a list of texts")
    return list(v)


def _list_of_text_or_null(key, v):
    return None if v is None else _list_of_text(key, v)


def _pattern_or_null(key, v):
    if v is None:
        return None
    _text(key, v)
    try:
        re.compile(v)
    except re.error as e:
        _bad(key, "is not a valid pattern: %s" % e)
    return v


def _object(key, v, required, optional):
    """An object whose keys are the required ones and, optionally, the optional ones."""
    if not isinstance(v, dict):
        _bad(key, "must be an object")
    for k in v:
        if k not in required and k not in optional:
            _bad(key, "has the unknown key %r" % k)
    for k in required:
        if k not in v:
            _bad(key, "lacks the key %r" % k)
    return v


def _batch_files(key, v):
    if v is None:
        return None
    _object(key, v, ("list_name", "path"), ())
    _text(key + ".path", v["path"])
    pat = _text(key + ".list_name", v["list_name"])
    try:
        groups = re.compile(pat).groups
    except re.error as e:
        _bad(key + ".list_name", "is not a valid pattern: %s" % e)
    if groups != 1:
        _bad(key + ".list_name", "must have exactly one group, which gives the batch")
    return {"list_name": v["list_name"], "path": v["path"]}


def _world_catalogues(key, v):
    if not isinstance(v, list):
        _bad(key, "must be a list of objects")
    out = []
    for i, c in enumerate(v):
        k = "%s[%d]" % (key, i)
        _object(k, c, ("section", "field_prefix"), ())
        _text(k + ".section", c["section"])
        _text_or_null(k + ".field_prefix", c["field_prefix"])
        out.append({"section": c["section"], "field_prefix": c["field_prefix"]})
    return out


def _world_files(key, v):
    if v is None:
        return None
    if not isinstance(v, list):
        _bad(key, "must be a list of objects, or null")
    out = []
    for i, f in enumerate(v):
        k = "%s[%d]" % (key, i)
        _object(k, f, ("name", "sections", "topics", "description"), ())
        _text(k + ".name", f["name"])
        _list_of_text(k + ".sections", f["sections"])
        _list_of_text(k + ".topics", f["topics"])
        _text(k + ".description", f["description"])
        out.append({"name": f["name"], "sections": list(f["sections"]),
                    "topics": list(f["topics"]), "description": f["description"]})
    return out


def _renderings(key, v):
    if v is None:
        return None
    _object(key, v, (), ("generic_phrases", "name_field_pattern", "foreign_name_field_pattern"))
    return {"generic_phrases": _list_of_text(key + ".generic_phrases", v.get("generic_phrases", [])),
            "name_field_pattern": _pattern_or_null(key + ".name_field_pattern", v.get("name_field_pattern")),
            "foreign_name_field_pattern": _pattern_or_null(key + ".foreign_name_field_pattern",
                                                           v.get("foreign_name_field_pattern"))}


def _standing_rulings(key, v):
    if not isinstance(v, dict):
        _bad(key, "must be an object from a question number, written as text, to the ruling's words")
    for q, words in v.items():
        if not re.fullmatch(r"\d+", q):
            _bad(key, "the key %r is not a question number written as text" % q)
        _text("%s[%s]" % (key, q), words)
    return dict(v)


# key: (default, check). Every key is optional; the defaults are neutral, so a world with no settings file
# gets no rule that only one world chose.
_KEYS = {
    "source_prefix": ("raw/", _text),
    "rules_module": (None, _text_or_null),
    "source_suffix": ("", _text),
    "source_header_lines": (0, _whole),
    "source_text_after_tab": (False, _bool),
    "batch_files": (None, _batch_files),
    "size_limit": (None, _whole_or_null),
    "character_topics": (None, _list_of_text_or_null),
    "story_topic": (None, _text_or_null),
    "world_topics": (None, _list_of_text_or_null),
    "world_sections": (["Facts", "Connections", "Contradictions", "Provenance"], _list_of_text),
    "world_catalogues": ([], _world_catalogues),
    "world_files": (None, _world_files),
    "provenance_labels": (["Extraction file", "Batches", "Facts", "Sheet size"], _list_of_text),
    "renderings": (None, _renderings),
    "characters": (None, _list_of_text_or_null),
    "ruling_file": (None, _text_or_null),
    "standing_rulings": ({}, _standing_rulings),
}


class Settings:
    """A world's settings for the source checks. `Settings()` gives every default; `Settings.load(world_root)`
    reads `reference/source-checks.json` of the world, or the file at `path`, and gives the defaults for a
    missing world file. An unknown key or a value of the wrong type raises `SettingsError` naming the key.
    Both the quote tool and the sheet tool read the same file, so each key of either tool is known here."""

    def __init__(self, **values):
        for k in values:
            if k not in _KEYS:
                raise SettingsError("unknown settings key %r" % k)
        for k, (default, check) in _KEYS.items():
            setattr(self, k, check(k, values[k]) if k in values else copy.deepcopy(default))
        self._source_re = None
        self._list_re = None

    @classmethod
    def load(cls, world_root, path=None):
        explicit = path is not None
        p = Path(path) if explicit else Path(world_root) / SETTINGS_FILE
        if not p.exists():
            if explicit:
                raise SettingsError("settings file not found: %s" % p)
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            raise SettingsError("settings file %s cannot be read: %s" % (p, e))
        if not isinstance(data, dict):
            raise SettingsError("settings file %s must hold one JSON object" % p)
        try:
            return cls(**data)
        except SettingsError as e:
            raise SettingsError("%s (in %s)" % (e, p))

    def as_dict(self):
        return {k: getattr(self, k) for k in _KEYS}

    @property
    def source_re(self):
        """The pattern of one cited source path."""
        if self._source_re is None:
            body = r"[^\s;|)]+"
            # the suffix ends a citation only at the end of the text, at whitespace or at a character that closes a citation
            self._source_re = re.compile(re.escape(self.source_prefix) + body + re.escape(self.source_suffix) + r"(?![^\s;|),\]」、。])")
        return self._source_re

    @property
    def list_re(self):
        """The pattern of a batch list's file name, one group giving its batch; None when no batch files."""
        if self.batch_files is None:
            return None
        if self._list_re is None:
            self._list_re = re.compile(self.batch_files["list_name"])
        return self._list_re


def _settings_for(world_root, settings):
    return settings if settings is not None else Settings.load(world_root)


def cited_sources(text, settings):
    """The cited source paths in a text, in order, as a list of strings."""
    return settings.source_re.findall(text)


# ---------------------------------------------------------------- reading text

def split_row(line):
    """The cells of a Markdown table row; an escaped pipe stays inside its cell, unescaped."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, cur, i = [], "", 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "|"
            i += 2
        elif s[i] == "|":
            cells.append(cur.strip())
            cur = ""
            i += 1
        else:
            cur += s[i]
            i += 1
    cells.append(cur.strip())
    return cells


def norm(s):
    return re.sub(r"[\s「」『』]+", "", s)


def source_lines(world_root, source, cache, settings=None):
    """The normalised text of each source line, as a list, or None when the file cannot be read. The
    settings say how many lines at the top hold no source text and whether a line's text is what follows its
    first tab. A quote is matched within one line: lines are never joined."""
    settings = _settings_for(world_root, settings)
    if source not in cache:
        cache[source] = _read_source(world_root, source, settings)
    return cache[source]


def _read_source(world_root, source, settings):
    """The normalised lines of one source file, or None when it is missing, lies outside the world's
    `reference/` folder, or cannot be read or decoded."""
    root = (Path(world_root) / "reference").resolve()
    try:
        p = (root / source).resolve()
        if root not in p.parents or not p.exists():
            return None
        rows = p.read_text(encoding="utf-8").splitlines()[settings.source_header_lines:]
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if settings.source_text_after_tab:
        rows = [r.split("\t", 1)[-1] for r in rows]
    return [norm(r) for r in rows]


def in_lines(lines, needle):
    """True when the normalised needle lies inside one of the normalised source lines."""
    return bool(needle) and lines is not None and any(needle in l for l in lines)


def _judge(world_root, quote, sources, cache, settings):
    """('ok'|'elision'|'missing', [sources that lack the quote]) for one quote against the files it must be in."""
    nq = norm(quote)
    if not nq:
        return "ok", []
    parts = [norm(x) for x in _ELLIPSIS.split(quote) if norm(x)]
    missing, elided = [], False
    for s in dict.fromkeys(sources):
        t = source_lines(world_root, s, cache, settings)
        if t is None:
            missing.append(s)
        elif in_lines(t, nq):
            continue
        elif _ELLIPSIS.search(quote) and parts and all(in_lines(t, p) for p in parts):
            elided = True
        else:
            missing.append(s)
    if missing:
        return "missing", missing
    return ("elision" if elided else "ok"), []


# ---------------------------------------------------------------- reading a list

def sections(lines):
    """[(title, [(line number, text)])] for each `## ` section, in order."""
    out, cur = [], None
    for number, line in enumerate(lines, 1):
        if line.startswith("## "):
            cur = (line[3:].strip(), [])
            out.append(cur)
        elif cur is not None:
            cur[1].append((number, line))
    return out


def table(entries):
    """(header present, [(line number, cells)]) of the Markdown table among the numbered lines."""
    rows, header = [], False
    for number, line in entries:
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if cells and all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c) and any(cells):
            continue
        if not header:
            header = True
            continue
        rows.append((number, cells))
    return header, rows


def _counted_lines(lines):
    """[(line number, text)] of the lines that count toward a Coverage figure: fact bullets, connection
    rows and discrepancy rows."""
    out = []
    for title, entries in sections(lines):
        if title == "Characters":
            out += [(n, l) for n, l in entries if l.startswith("- ")]
        elif title == "Connections" or title.startswith(DISC_HEADING):
            out += [(n, l) for n, l in _table_lines(entries)]
    return out


def _table_lines(entries):
    header = False
    for number, line in entries:
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if cells and all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c) and any(cells):
            continue
        if not header:
            header = True
            continue
        yield number, line


def derived_counts(text, settings):
    """{source path: number of counted lines that cite it}, each line counting once per source."""
    counts = {}
    for _n, line in _counted_lines(text.splitlines()):
        for s in dict.fromkeys(cited_sources(line, settings)):
            counts[s] = counts.get(s, 0) + 1
    return counts


def declared_coverage(text):
    """[(path, declared count or None)] from the Coverage table, in order. A count is a whole number, alone or
    followed by a space and a note (`0 (no usable facts)`); anything else, or a missing cell, is None."""
    out = []
    for title, entries in sections(text.splitlines()):
        if title == "Coverage":
            for _n, cells in table(entries)[1]:
                out.append((cells[0], parse_count(cells[1] if len(cells) > 1 else "")))
    return out


def parse_count(cell):
    m = re.match(r"^(\d+)(?=$|\s)", cell.strip())
    return int(m.group(1)) if m else None


def batch_sources(world_root, list_path, settings=None):
    """(set of the batch file's source paths or None, problem or None) for a batch list. With no `batch_files`
    setting, or a list whose name does not match its pattern, there is no batch file to compare with."""
    settings = _settings_for(world_root, settings)
    if settings.batch_files is None:
        return None, None
    m = settings.list_re.match(Path(list_path).name)
    if not m:
        return None, None
    rel = settings.batch_files["path"].replace("{batch}", m.group(1))
    tsv = Path(world_root) / rel
    if not tsv.exists():
        return None, "batch file %s not found" % rel
    return {l.split("\t", 1)[0] for l in tsv.read_text(encoding="utf-8").splitlines() if l.strip()}, None


# ---------------------------------------------------------------- the checks

def structure_problems(text, settings, batch=None):
    """Messages for the list-level shape problems: required headings, working notes, and (when the batch's
    source set is given) the Coverage table against the batch file and against the list's own rows."""
    return [f["problem"] for f in _list_level(text, settings, batch)]


def _list_level(text, settings, batch=None):
    lines = text.splitlines()
    heads = [l.strip() for l in lines if l.startswith("## ")]
    out = [{"line": None, "problem": "missing heading: " + h} for h in REQUIRED_HEADINGS if h not in heads]
    out += [{"line": None, "problem": "working notes left in the list: " + h} for h in heads if h.lower().startswith("## notes")]
    for title, entries in sections(lines):
        if title.startswith(DISC_HEADING):
            header, rows = table(entries)
            none_found = any(l.strip().startswith("None found") for _n, l in entries)
            if not rows and not none_found:
                out.append({"line": None, "problem": "the discrepancy table has no rows and no 'None found.'"})
    cov = declared_coverage(text)
    if "## Coverage" in heads:
        paths = [p for p, _n in cov]
        for p in sorted({p for p in paths if paths.count(p) > 1}):
            out.append({"line": None, "problem": "Coverage lists %s more than once" % p})
        if batch is not None:
            lacking = sorted(batch - set(paths))
            extra = sorted(set(paths) - batch)
            if lacking:
                out.append({"line": None, "problem": "Coverage table is missing batch sources: %s%s" % ("; ".join(lacking[:4]), " (+%d more)" % (len(lacking) - 4) if len(lacking) > 4 else "")})
            if extra:
                out.append({"line": None, "problem": "Coverage table has paths not in the batch: %s%s" % ("; ".join(extra[:4]), " (+%d more)" % (len(extra) - 4) if len(extra) > 4 else "")})
        derived = derived_counts(text, settings)
        for p, n in dict.fromkeys(cov):
            if n is None:
                out.append({"line": None, "problem": "Coverage count for %s is missing or not a whole number" % p})
            elif p in dict(cov) and dict(cov)[p] != derived.get(p, 0):
                out.append({"line": None, "problem": "Coverage count for %s is %d, the list's rows cite it %d time(s)" % (p, dict(cov)[p], derived.get(p, 0))})
    return out


def _line_findings(world_root, lines, cache, settings):
    """(unmatched [per line], row-level structure failures [per line]) over every quote of the list."""
    unmatched, rows = [], []
    for title, entries in sections(lines):
        if title.startswith(DISC_HEADING):
            _h, drows = table(entries)
            number_to_text = dict(entries)
            for number, cells in drows:
                text = number_to_text[number]
                if len(cells) != 5:
                    rows.append({"line": number, "problem": "discrepancy row has %d cells, not 5" % len(cells)})
                    continue
                bad_q, bad_s, elision = [], [], False
                for side, qcell, scell in (("Side A", cells[1], cells[2]), ("Side B", cells[3], cells[4])):
                    quotes = QUOTE.findall(qcell)
                    srcs = cited_sources(scell, settings)
                    if not quotes:
                        rows.append({"line": number, "problem": "%s has no 「」 quote" % side})
                        continue
                    if not srcs:
                        rows.append({"line": number, "problem": "%s has no source path" % side})
                        continue
                    for q in quotes:
                        verdict, failing = _judge(world_root, q, srcs, cache, settings)
                        if verdict == "missing":
                            bad_q.append(q)
                            bad_s += failing
                        elif verdict == "elision":
                            rows.append({"line": number, "problem": "%s quote is cut with an ellipsis that drops words: 「%s」" % (side, q)})
                if bad_q:
                    unmatched.append({"line": number, "quotes": bad_q, "sources": list(dict.fromkeys(bad_s)), "text": text})
            continue
        for number, line in entries:
            srcs = cited_sources(line, settings)
            if not srcs:
                continue
            bad_q, bad_s = [], []
            for q in QUOTE.findall(line):
                verdict, failing = _judge(world_root, q, srcs, cache, settings)
                if verdict == "missing":
                    bad_q.append(q)
                    bad_s += failing
                elif verdict == "elision":
                    rows.append({"line": number, "problem": "quote is cut with an ellipsis that drops words: 「%s」" % q})
            if bad_q:
                unmatched.append({"line": number, "quotes": bad_q, "sources": list(dict.fromkeys(bad_s)), "text": line})
    return unmatched, rows


def analyze(world_root, list_path, settings=None):
    """{"unmatched": [{"line", "quotes", "sources", "text"}], "structure": [{"line" or None, "problem"}]}.
    `unmatched` has one entry per line that holds a quote not found in a source it cites."""
    settings = _settings_for(world_root, settings)
    text = Path(list_path).read_text(encoding="utf-8")
    batch, missing = batch_sources(world_root, list_path, settings)
    structure = _list_level(text, settings, batch)
    if missing:
        structure.append({"line": None, "problem": missing})
    unmatched, rows = _line_findings(world_root, text.splitlines(), {}, settings)
    return {"unmatched": unmatched, "structure": structure + sorted(rows, key=lambda r: r["line"])}


def check_list(world_root, list_path, settings=None):
    """The unmatched lines: [{"line", "quotes", "sources", "text"}]; `sources` names the cited files that lack
    a quote (or cannot be read)."""
    return analyze(world_root, list_path, settings)["unmatched"]


# ---------------------------------------------------------------- changing a list

def _set_count(line, n, note):
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    while len(cells) < 2:   # a row with no count cell gets one
        cells.append("")
    cells[1] = str(n) if n else "0 (%s)" % note
    return "| " + " | ".join(cells) + " |"


def _decrement_coverage(lines, sources):
    """One fewer fact for each cited source in the Coverage table; a count that reaches 0 says so."""
    for src in dict.fromkeys(sources):
        for i, l in enumerate(lines):
            if l.startswith("| " + src + " |"):
                cells = [c.strip() for c in l.strip().strip("|").split("|")]
                m = re.match(r"^(\d+)", cells[1]) if len(cells) > 1 else None
                if m:
                    lines[i] = _set_count(l, max(0, int(m.group(1)) - 1), "no usable facts after removal")
                break


def _tidy_discrepancy_table(lines):
    """A discrepancy table left with its header and no rows becomes `None found.`."""
    for i, l in enumerate(lines):
        if l.startswith("## " + DISC_HEADING):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
            idx = [j for j in range(i + 1, end) if lines[j].strip().startswith("|")]
            if idx and len(table([(j, lines[j]) for j in idx])[1]) == 0:
                lines[idx[0]] = "None found."
                for j in reversed(idx[1:]):
                    del lines[j]
            return


def tidy_file(list_path):
    """Make a discrepancy table that has a header and no rows into `None found.`; True when the file changed."""
    p = Path(list_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    before = list(lines)
    _tidy_discrepancy_table(lines)
    if lines != before:
        _replace_text(p, _write_temp(p, "\n".join(lines) + "\n"))
    return lines != before


def _write_temp(p, text):
    """Write `text` (UTF-8, line ends as given) to a new temporary file in the folder of `p` and return its path.
    The temporary file is deleted again when the write fails."""
    fd, name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    tmp = Path(name)
    try:
        os.close(fd)
        tmp.write_bytes(text.encode("utf-8"))
        shutil.copymode(str(p), str(tmp))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _replace_text(p, tmp):
    """Move the temporary file over `p` in one step, so `p` is never opened for truncation. On failure the
    temporary file is deleted and the error raised."""
    try:
        os.replace(str(tmp), str(p))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def removed_file(list_path):
    """The path of the file that holds a list's removed lines: the list's name with `Removed` for its first `Fact list`."""
    p = Path(list_path)
    return p.with_name(p.name.replace("Fact list", "Removed", 1))


def _append_removed(p, entries):
    rf = removed_file(p)
    head = "" if rf.exists() else "Lines taken out of `%s` before the batch landed. Nothing was reworded.\n\n" % p.name
    data = (head + "".join(entries)).encode("utf-8")
    with open(rf, "ab") as f:
        f.write(data)
    return data


def remove_lines(list_path, line_numbers, reason, settings):
    """Take the numbered lines out of the list and append them, with the reason, to the Removed file
    beside it. `reason` is one text for every line or a {line number: text} mapping. Returns the removed lines."""
    p = Path(list_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    drop = sorted(set(line_numbers))
    bad = [n for n in drop if not 1 <= n <= len(lines)]
    if bad:
        raise ValueError("line number %s is not between 1 and %d, the number of lines in %s" % (
            ", ".join(str(n) for n in bad), len(lines), p.name))
    removed = [lines[n - 1] for n in drop]
    kept = [l for i, l in enumerate(lines, 1) if i not in set(drop)]
    for l in removed:
        _decrement_coverage(kept, cited_sources(l, settings))
    _tidy_discrepancy_table(kept)
    why = (lambda n: reason.get(n, "removed")) if isinstance(reason, dict) else (lambda n: reason)
    # the new list goes to a temporary file first, then the record is appended, then the temporary file replaces the list
    tmp = _write_temp(p, "\n".join(kept) + "\n")
    rf = removed_file(p)
    size_before = rf.stat().st_size if rf.exists() else None
    try:
        appended = _append_removed(p, ["- removed (%s): %s\n" % (why(n), l) for n, l in zip(drop, removed)])
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        _replace_text(p, tmp)
    except BaseException:
        _undo_append(rf, size_before, appended)
        raise
    return removed


def _undo_append(rf, size_before, appended):
    """Take this run's appended bytes back out of the Removed file, but only when the file is exactly what it was
    plus those bytes; otherwise another writer has added to it, so leave it and say so on standard error."""
    try:
        data = rf.read_bytes()
        if len(data) == (size_before or 0) + len(appended) and data.endswith(appended):
            if size_before is None:
                rf.unlink()
            else:
                with open(rf, "r+b") as f:
                    f.truncate(size_before)
            return
    except OSError:
        pass
    print("the list could not be rewritten; the Removed file %s holds entries for lines that are still in the list" % rf.name,
          file=sys.stderr)


def fix_coverage(list_path, settings):
    """Set every declared Coverage count to the count derived from the list's rows. Returns
    [(path, declared, derived)] for the counts that changed; each correction is listed in the Removed file."""
    p = Path(list_path)
    text = p.read_text(encoding="utf-8")
    derived = derived_counts(text, settings)
    lines = text.splitlines()
    changed = []
    in_cov = False
    for i, l in enumerate(lines):
        if l.startswith("## "):
            in_cov = l[3:].strip() == "Coverage"
        elif in_cov and l.startswith("| " + settings.source_prefix):
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            old = parse_count(cells[1] if len(cells) > 1 else "")
            if old != derived.get(cells[0], 0):
                changed.append((cells[0], old, derived.get(cells[0], 0)))
                lines[i] = _set_count(l, derived.get(cells[0], 0), "no usable facts")
    if changed:
        _replace_text(p, _write_temp(p, "\n".join(lines) + "\n"))
        _append_removed(p, ["- Coverage count corrected for %s: %s -> %d (derived from the list's rows)\n" % c for c in changed])
    return changed


# ---------------------------------------------------------------- command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("fact_list")
    ap.add_argument("--world-root", required=True, help="the world's root folder (the one that holds reference/)")
    ap.add_argument("--settings", help="the settings file (default: reference/source-checks.json under the world root)")
    ap.add_argument("--remove", action="store_true", help="take the unmatched lines out of the list and record them")
    ap.add_argument("--remove-row-failures", action="store_true", help="with --remove: also take out the lines that fail the row-level structure rules")
    ap.add_argument("--lines", nargs="+", type=int, metavar="N", help="with --remove: remove these line numbers instead (a failed readback item)")
    ap.add_argument("--reason", default="quote not found in its source")
    ap.add_argument("--fix-coverage", action="store_true", help="set the Coverage counts to the counts the rows derive, listing each correction")
    a = ap.parse_args(argv)
    try:
        settings = Settings.load(a.world_root, a.settings)
    except SettingsError as e:
        print(e, file=sys.stderr)
        return 2
    if a.lines:
        if not a.remove:
            ap.error("--lines needs --remove")
        try:
            removed = remove_lines(a.fact_list, a.lines, a.reason, settings)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        for l in removed:
            print("removed:", l)
        return 0
    if a.fix_coverage:
        for c in fix_coverage(a.fact_list, settings):
            print("corrected: %s %s -> %d" % c)
    r = analyze(a.world_root, a.fact_list, settings)
    name = Path(a.fact_list).name
    row_level = [s for s in r["structure"] if s["line"] is not None]
    list_level = [s for s in r["structure"] if s["line"] is None]
    for s in r["structure"]:
        print("STRUCTURE: %s%s" % (s["problem"], "" if s["line"] is None else " (line %d)" % s["line"]))
    for b in r["unmatched"]:
        print("%s:%d\t%s\t%s" % (name, b["line"], " | ".join(b["quotes"]), "; ".join(b["sources"])))
    removable_structure = row_level if (a.remove and a.remove_row_failures) else []
    if list_level or (row_level and not removable_structure):
        print("the list is not in the required shape; run the writer again or record the sub-batch as held")
        return 3
    if a.remove and (r["unmatched"] or removable_structure):
        lines = sorted({b["line"] for b in r["unmatched"]} | {s["line"] for s in removable_structure})
        remove_lines(a.fact_list, lines, a.reason, settings)
        print("removed %d lines" % len(lines))
        return 0
    print("unmatched lines: %d" % len(r["unmatched"]))
    return 1 if r["unmatched"] else 0


if __name__ == "__main__":
    sys.exit(main())
