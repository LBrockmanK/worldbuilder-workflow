#!/usr/bin/env python3
"""Check the reference sheets of a world against their extraction files.

A sheet is one file under `reference/sheets/`: a character's reference sheet, or the world sheet (`world.md`, or
the files the settings deliver it as). Each sheet pairs with the extraction file of the same name under
`reference/extraction/` (the world sheet with `world.md` there). The tool reports per sheet: (a) the size against
the settings' limit, and a token estimate; (b) that every line cites sources that occur in the paired extraction
file; (c) that every 「quote」 of the sheet is found in the extraction file; (d) that every row of the extraction
file is accounted for by its id on exactly one line of the right section, with the fields the layout requires
carried verbatim; (e) the shape: the frontmatter keys, the section headings in order, the topic headings, the
table columns, the Provenance lines; (f) the set of sheets in the folder; (g) the `OPEN` contradictions, counted
as holds; (i) when the settings turn it on, the English renderings of the Profile lines; (j) that no paragraph of the Profile,
Facts or catalogue sections lacks an extraction id (`prose:`). In those sections a line is a heading, a table row, a bullet,
a continuation of a bullet (an indented line directly under a bullet or another continuation, read with its bullet) or a
paragraph line; a run of paragraph lines is one paragraph, and it passes when it names an id of the paired extraction file.
A world's rules module may add checks of its own to each character sheet.

The extraction file's layout, which this tool reads: the sections `## Structured facts` (a table of Field, Value,
Source), `## Facts` (bullets `- 「quote」 — speaker — gloss (source: <path>; <path>)` under `### Launch batch <n>`
or `### Sweep batch <n>` headings), `## Occupations`, `## Connections` and `## Discrepancies` (tables). Its rows
are numbered per kind in file order: `P0001` for a Structured facts row, `F0001` for a Facts bullet, `O`, `C` and
`D` for the three tables (`number_extraction` writes the same ids into the copy a writer reads). A sheet line
carries the ids it accounts for as its last item, `[F0001; F0002]` after a bullet or in the last cell of a table
row. A Facts line from a lower-confidence sweep batch carries `[batch <n>, lower confidence]` before its id list.

A character sheet's sections, in order: Profile, Facts, Occupations, Connections, Contradictions, Asset inventory,
Provenance. The world sheet's sections, topics, catalogues and files, the size limit, the topic menus, the
Provenance labels, the rendering check's phrases and the rulings come from the world's settings file
`reference/source-checks.json` (see `check_quotes.Settings`); a world with no such file gets every default.

  python check_sheets.py [SHEET ...] --world-root <world root> [--settings <file>] [--complete]

Exit 0 when no FAIL line was printed, 1 otherwise, 2 when the settings file or the rules module is wrong.
`--complete` also fails a character sheet in scope or a world file that is missing.
Standard library only. Tests: python -m pytest tests
"""
import argparse
import importlib.util
import itertools
import json
import re
import sys
import unicodedata
from pathlib import Path

import check_quotes as cq
from check_quotes import Settings, SettingsError, split_row

FRONTMATTER_KEYS = ("type", "title", "description", "tags", "created", "resources")
CHAR_SECTIONS = ("Profile", "Facts", "Occupations", "Connections", "Contradictions", "Asset inventory", "Provenance")
COLUMNS = {"Occupations": ["Occupation", "Source", "Ids"],
           "Connections": ["Kind", "From", "To", "Fact", "Source", "Ids"],
           "Contradictions": ["Fact", "Side A", "Source A", "Side B", "Source B", "Settled reading", "Reason", "Ids"],
           "Asset inventory": ["Set", "File", "Hash"]}
SECTION_PREFIX = {"Profile": "P", "Facts": "F", "Occupations": "O", "Connections": "C", "Contradictions": "D"}
WORLD = "world"   # the name of the world's extraction file and of its single world sheet

_JA = re.compile(r"[　-ヿ㐀-鿿＀-￯]")
_BULLET = re.compile(r"^- (?:\[(F\d{4})\] )?「(.*?)」 — (.*?) — (.*) \(source: (.*)\)\s*$")
_BULLET_NO_QUOTE = re.compile(r"^-\s+— (.*?) — (.*) \(source: (.*)\)\s*$")
_IDLIST = re.compile(r"\[((?:[PFOCD]\d{4})(?:; [PFOCD]\d{4})*)\]\s*$")
_MARK = re.compile(r"\[batch ([0-9-]+), lower confidence\]")
_SOURCE = re.compile(r"\(source: ([^)]*)\)")
_BATCH = re.compile(r"^(Launch|Sweep) batch (\S+)")
_ID = re.compile(r"[PFOCD]\d{4}")
_CONTRADICTION_ID = re.compile(r"D\d{4}")

_DATE_MONTH = re.compile(r"(\d+)\s*月")
_NUMERIC_VALUE = re.compile(r"^[\d\s,./:%年月日時分秒-]+$")
_CODE_VALUE = re.compile(r"^[A-Za-z0-9_.:+/-]+$")
_NUMBER_WORDS = "zero one two three four five six seven eight nine ten".split()


class RulesError(Exception):
    """A world's rules module is missing, cannot be imported, raises, or returns a value of another shape."""


def nws(s):
    """Whitespace normalised: runs of white space become one space, the ends are trimmed."""
    return re.sub(r"\s+", " ", s or "").strip()


def estimate_tokens(text):
    """One token per Japanese character, one per four other bytes."""
    ja = len(_JA.findall(text))
    other = len(_JA.sub("", text).encode("utf-8"))
    return ja + other // 4


def _count_words(n):
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else str(n)


def source_path_re(settings):
    """The pattern of one cited source path in a sheet or an extraction file: the settings' prefix and the rest of the path."""
    return re.compile(re.escape(settings.source_prefix) + r"[^\s;|)]+")


# ---------------------------------------------------------------------------------------------- the world's layout from the settings
def world_files(settings):
    """[{name, sections, topics, description}] of the files the world sheet is delivered as. With no `world_files` setting it
    is one file, `world`, with the world sections and topics."""
    if settings.world_files is None:
        return [{"name": WORLD, "sections": list(settings.world_sections), "topics": settings.world_topics, "description": ""}]
    return settings.world_files


def world_parts(settings):
    """{file stem: (sections, topics)} of the world files when the settings deliver the world sheet as several files, else {}."""
    if settings.world_files is None:
        return {}
    return {f["name"]: (tuple(f["sections"]), tuple(f["topics"])) for f in settings.world_files}


def catalogue_sections(settings):
    return tuple(c["section"] for c in settings.world_catalogues)


def profile_titles(settings):
    """The sections whose lines are Structured facts rows: a character's Profile and the world sheet's catalogues."""
    return ("Profile",) + catalogue_sections(settings)


def section_prefix(title, settings):
    if title in catalogue_sections(settings):
        return "P"
    return SECTION_PREFIX.get(title)


# ---------------------------------------------------------------------------------------------- the renderings
def fold_value(v):
    """A Japanese value as the repeat check compares it: width-folded, case-folded, with all white space (ideographic spaces too) removed."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", v or "")).casefold()


def fold_rendering(r):
    return nws(r).casefold()


_MONTH_NAMES = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
                "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
                "nov": 11, "november": 11, "dec": 12, "december": 12}
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_ORD_ONES = ("zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth "
             "sixteenth seventeenth eighteenth nineteenth").split()
_ORD_TENS = {"twentieth": 20, "thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70, "eightieth": 80, "ninetieth": 90}
_WORD_VALUES = {w: i for i, w in enumerate(_ONES)}
_WORD_VALUES.update({w: i for i, w in enumerate(_ORD_ONES)})
_WORD_VALUES.update(_TENS)
_WORD_VALUES.update(_ORD_TENS)
_WORD_VALUES.update({"hundred": 100, "hundredth": 100, "thousand": 1000, "thousandth": 1000})
_WARI = re.compile(r"(\d+)\s*割")
_SCALES = {"million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}
_JA_UNITS = {"万": 10 ** 4, "億": 10 ** 8, "千": 10 ** 3, "百": 100}
_DIGITS = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?:\s*(thousand|million|billion|trillion)\b)?")


def _phrase_classes(tok):
    """(class, value) of one English number word: O ones (0 to 9, with ordinals), T teens, X tens, H hundred, K thousand."""
    v = _WORD_VALUES.get(tok)
    if v is None and tok in _SCALES:
        return "K", _SCALES[tok]
    if v is None:
        return None
    if tok in ("hundred", "hundredth"):
        return "H", 100
    if tok in ("thousand", "thousandth"):
        return "K", 1000
    if tok in _SCALES:
        return "K", _SCALES[tok]
    if v >= 20:
        return "X", v
    if v >= 10:
        return "T", v
    return "O", v


def _parse_phrase(words):
    """(number, words used) of the longest number phrase at the start of `words`, or None: `twenty one` is 21, `one hundred and twenty
    one` is 121, `one hundred` is 100; `one two` is two phrases."""
    total = cur = 0
    last, used, k = None, 0, 0
    while k < len(words):
        w = words[k]
        if w == "and" and last in ("H", "K") and k + 1 < len(words) and _phrase_classes(words[k + 1]):
            k += 1
            continue
        c = _phrase_classes(w)
        if c is None:
            break
        cls, v = c
        if cls in ("O", "T"):
            if last in ("O", "T") or (cls == "T" and last == "X") or (last == "X" and v == 0):
                break
            cur += v
        elif cls == "X":
            if last in ("O", "T", "X"):
                break
            cur += v
        elif cls == "H":
            if last not in ("O", "T") or cur >= 100:
                break
            cur *= 100
        else:
            if last not in ("O", "T", "X", "H"):
                break
            total += cur * v
            cur = 0
        last = cls
        k += 1
        used = k
        if w.endswith(("th", "st", "nd", "rd")) and w not in ("hundred", "thousand") and w in _ORD_WORDS:
            break
    return (total + cur, used) if used else None


_ONE_WORDS = {"a", "an", "single", "once"}
_ORD_WORDS = set(_ORD_ONES) | set(_ORD_TENS) | {"hundredth", "thousandth"}


def _numbers_in(rendering):
    """{number: how many times} the rendering carries, as digits, as number phrases (`twelve`, `twenty-one`, `twenty one`, `one hundred and
    twenty one`) or as ordinals (`first`, `twentieth`, `twenty first`); a phrase is one number."""
    text = unicodedata.normalize("NFKC", rendering)
    have = {}

    def add(n):
        have[n] = have.get(n, 0) + 1
    for m in _DIGITS.finditer(text.lower()):
        g, scale = m.group(1), m.group(2)
        if "," in g:
            add(int(g.replace(",", "")) * (_SCALES.get(scale, 1000) if scale else 1))   # `1,400,000`: one number
        elif scale:
            add(round(float(g) * (_SCALES.get(scale) or 1000)))   # `1.4 million`: one number
        elif "." in g:
            for x in re.findall(r"\d+", g):
                add(int(x))
        else:
            add(int(g))
    for run in re.findall(r"[a-z]+(?:[ -][a-z]+)*", text.lower()):
        words = re.split(r"[ -]", run)
        k = 0
        while k < len(words):
            if words[k] in _ONE_WORDS and (words[k] == "once" or (k + 1 < len(words) and not _phrase_classes(words[k + 1]))):
                add(1)   # the indefinite article before a noun, `single` and `once` say the number one
                k += 1
                continue
            got = _parse_phrase(words[k:])
            if got:
                add(got[0])
                k += got[1]
            else:
                k += 1
    return have


def _number_reason(value, rendering):
    """Why a rendering leaves out a number of its value, or None. Each number of the value must stand in the rendering, as many times
    as the value has it, as digits, an English number phrase or an ordinal. Every number before 月 is a month: it must be that month,
    as a digit or as the month's name (as many times as the value has it). The number before 割 may stand as itself or as its tenfold
    (7割 is 70%). The number 1 written as 1日 (not after a month) may also stand as `day` after `a`, `the`, `one`, `all`, `whole` or
    `entire`, with at most one word between (`the day`, `a wonderful day`, `all day`); `another day` alone does not carry it."""
    fv = unicodedata.normalize("NFKC", value)
    found = [(m.group(1), bool(m.group(2)), m.group(3), m.group(1) == "1" and bool(m.group(4)) and not fv[:m.start()].rstrip().endswith("月"))
             for m in re.finditer(r"(\d+)(\s*月)?(?:\s*([万億千百]))?(\s*日)?", fv)]
    if not found:
        return None
    have = _numbers_in(rendering)
    names = [_MONTH_NAMES[w] for w in re.findall(r"[a-z]+", rendering.lower()) if w in _MONTH_NAMES]
    by_name = bool(names)   # a rendering that names its months names all of them: `April 5` does not say May
    wari = set(_WARI.findall(fv))
    missing = []
    all_day = re.search(r"\b(?:a|the|one|all|whole|entire)\s+(?:[a-z]+\s+)?day\b", rendering.lower())   # never `another day`
    for g, is_month, unit, ichinichi in found:
        n = int(g)
        if is_month:
            if n in names:
                names.remove(n)
            elif not by_name and have.get(n, 0) > 0:
                have[n] -= 1
            else:
                missing.append(g + " (the month)")
        elif have.get(n, 0) > 0:
            have[n] -= 1
        elif unit and have.get(n * _JA_UNITS[unit], 0) > 0:   # 140万 is also 1400000, `1,400,000` or `1.4 million`
            have[n * _JA_UNITS[unit]] -= 1
        elif g in wari and have.get(n * 10, 0) > 0:
            have[n * 10] -= 1
        elif ichinichi and all_day:   # 1日 as いちにち is `a day`, `the day`, `all day`
            all_day = None
        else:
            missing.append(g)
    return ("the rendering leaves out %s of the value %s" % (", ".join(missing), value)) if missing else None


def _rendering_settings(settings):
    """(generic phrases, name field pattern, foreign name field pattern) of the settings' `renderings`; an absent value is empty."""
    r = settings.renderings or {}
    name = r.get("name_field_pattern")
    foreign = r.get("foreign_name_field_pattern")
    return ([p.casefold() for p in r.get("generic_phrases") or []], re.compile(name) if name else None,
            re.compile(foreign) if foreign else None)


def is_name_field(field, settings):
    """Whether a Profile Field is a name row (its Field matches the settings' name field pattern): there a Japanese value and its
    romanised or English original may share one rendering. With no pattern no Field is a name row."""
    _, name_re, _ = _rendering_settings(settings)
    return bool(field and name_re and name_re.search(field))


def _kind(value, field, name_re, foreign_re):
    """The kind of a value for the reuse rule: `ja` (holds a Japanese-script character), `ascii`, or `other` (another script, Hangul say).
    A name row whose Field matches the foreign name pattern (a Chinese or Korean locale, say) is `other:<what the pattern matched>`,
    even in Han characters, so its value may share the English rendering with a Japanese name and with the other locale's name."""
    m = foreign_re.search(field or "") if (foreign_re and field and name_re and name_re.search(field)) else None
    if m:
        return "other:" + m.group(0).lower()
    if _JA.search(value or ""):
        return "ja"
    return "other" if any(ord(c) > 127 and c.isalpha() for c in (value or "")) else "ascii"


def _holds_japanese_script(rendering, value):
    """Whether a rendering holds Japanese script: a character of the Japanese ranges, except a symbol or punctuation mark
    (not a letter, so not kana or kanji) that the value itself carries and the rendering keeps verbatim, as ◆※〇★."""
    return any(not (unicodedata.category(c)[0] != "L" and c in value) for c in _JA.findall(rendering))


def check_renderings(pairs, settings):
    """The rendering check (i). `pairs` is [(id, value, rendering, field)] (the field may be left out); the result is [(id, reason)], one per
    failing line, in order. A rendering fails when it is empty, holds a character of the Japanese scripts, equals the rendering of a different
    value of its own kind (two Japanese values, or two ASCII values); a Japanese value and an ASCII value share one only on name rows (see
    `is_name_field`); a value in another non-Latin script (Hangul, say) is of neither kind and shares a rendering with an ASCII or
    Japanese value on name rows exactly as Japanese does, but two values of that script may not share one; a rendering is also rejected if it
    holds one of the settings' generic phrases, is shorter than half a value of more than ten characters, leaves out a number of its value
    (every number, with its multiplicity; a date's month must be the source month), or leaves out a code that is its whole value."""
    phrases, name_re, foreign_re = _rendering_settings(settings)
    is_name = lambda field: bool(field and name_re and name_re.search(field))
    out = []
    groups = {}
    pairs = [tuple(p) + ("",) * (4 - len(p)) for p in pairs]

    def self_ascii(value, rendering):
        """An ASCII value that its rendering repeats (equal after case folding, `-`, `_` and space alike) is never a reuse."""
        norm = lambda s: re.sub(r"[-_\s]+", " ", nws(s)).strip().casefold()
        return not _JA.search(value or "") and bool(norm(value)) and norm(value) == norm(rendering)
    for id_, value, rendering, field in pairs:
        groups.setdefault(fold_rendering(rendering), set()).add((fold_value(value), is_name(field), _kind(fold_value(value), field, name_re, foreign_re)))
    for id_, value, rendering, field in pairs:
        r, v = nws(rendering), nws(value)
        fv, fr = fold_value(value), fold_rendering(rendering)
        reason = None
        if not r:
            reason = "the rendering is empty"
        elif _holds_japanese_script(r, v):
            reason = "the rendering holds Japanese script"
        elif any(p in fr for p in phrases):
            reason = "the rendering is a generic phrase, not the translation of the value"
        elif not self_ascii(value, rendering) and any(o != fv and (ok == _kind(fv, field, name_re, foreign_re) or not (on and is_name(field)))
                                                      for o, on, ok in groups[fr]):
            reason = "the rendering is the same as the rendering of a different value"
        elif len(v) > 10 and len(r) < len(v) / 2:
            reason = "the rendering is shorter than half the value (%d of %d characters)" % (len(r), len(v))
        elif _number_reason(v, r):
            reason = _number_reason(v, r)
        elif _CODE_VALUE.match(v) and not _NUMERIC_VALUE.match(v) and re.sub(r"[-_\s]", "", v).casefold() not in re.sub(r"[-_\s]", "", r).casefold():
            reason = "the rendering does not carry the literal code %s" % v
        if reason:
            out.append((id_, reason))
    return out


def parse_render_file(text, expected):
    """({id: rendering}, [(id, reason)]) of a `renderings.md`: it must hold exactly the expected P ids, each once, in extraction order,
    one `P0001: <rendering>` line each and no other line. A malformed line is listed as `line N`."""
    got, fails, seen = {}, [], []
    for no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = re.match(r"^(P\d{4}):(.*)$", line)
        if not m:
            fails.append(("line %d" % no, "the line is not `P0000: <rendering>`"))
            continue
        id_ = m.group(1)
        if id_ not in expected:
            fails.append((id_, "unknown id"))
        elif id_ in got:
            fails.append((id_, "the id stands more than once"))
        else:
            got[id_] = m.group(2).strip()
            seen.append(id_)
    for id_ in expected:
        if id_ not in got:
            fails.append((id_, "the id is missing"))
    if not fails and seen != list(expected):
        fails += [(i, "out of order") for i, e in zip(seen, expected) if i != e]
    return got, fails


def profile_line(row, rendering):
    """The Profile line of a Structured facts row, in the layout's form; Field, value, source and id are the row's own bytes."""
    return "- %s: %s (%s) (source: %s) [%s]" % (row.field, rendering, row.value, row.source, row.id)


def profile_sections(ex, renderings, world, settings):
    """{section title: [lines]} a writer's driver injects: `Profile` for a character; for the world sheet one section per catalogue of
    the settings, each taking the Structured facts rows whose Field starts with its prefix (a catalogue with no prefix takes the rest)."""
    rows = list(ex.profile)
    if world:
        parts = {c["section"]: [] for c in settings.world_catalogues}
        for r in rows:
            for c in settings.world_catalogues:
                if c["field_prefix"] is None or r.field.startswith(c["field_prefix"]):
                    parts[c["section"]].append(r)
                    break
    else:
        parts = {"Profile": rows}
    return {t: ([profile_line(r, renderings[r.id]) for r in rs] or ["None recorded."]) for t, rs in parts.items()}


def split_world(sheet, settings):
    """{file stem: text} of the world files, cut from one whole world sheet by its headings: each file takes the Facts topics and the
    sections the settings give it; the first file also takes any topic or section the settings do not name (so the shape check still
    sees it). Every line is kept as it stands, and a sheet whose text would be dropped (text before the first section, a repeated known
    section) is refused with a ValueError; each file gets the sheet frontmatter form with `resources: ["world.md"]`, and the Provenance
    `Sheet size:` line gives the size of the file that holds it."""
    files = world_files(settings)
    known_sections = set(settings.world_sections)
    text = sheet.replace("\r\n", "\n")
    created = None
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            m = re.search(r"^created:[ \t]*(.*)$", text[4:end], re.M)
            created = m.group(1).strip() if m else None
            text = text[end + 5:]
    secs, cur = [], None
    for line in text.split("\n"):
        if line.startswith("## "):
            cur = (line[3:].strip(), [])
            secs.append(cur)
        elif cur is not None:
            cur[1].append(line)
        elif line.strip():   # the parts regenerate the frontmatter and carry no title line: any other text here would be lost
            raise ValueError("the world sheet has text before its first section that no part would carry: %r" % line[:80])
    seen = set()
    for title, _ in secs:
        if title in seen and title in known_sections:
            raise ValueError("the world sheet has more than one `## %s` section; the split would keep only the first" % title)
        seen.add(title)
    topics, lead = {}, []
    for title, lines in secs:
        if title != "Facts":
            continue
        t = None
        for line in lines:
            if line.startswith("### "):
                t = line[4:].strip()
                topics.setdefault(t, [])
            (topics[t] if t is not None else lead).append(line)
    known = {t for f in files for t in (f["topics"] or ())}
    q = lambda v: '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"')
    section = lambda title: next((l for t, l in secs if t == title), [])
    out = {}
    for k, f in enumerate(files):
        n, first = f["name"], k == 0
        tps = f["topics"] or ()
        blocks = []
        for title in f["sections"]:
            if title == "Facts":
                body = list(lead) if first else []
                for t in topics:
                    if t in tps or (first and t not in known):
                        body += topics[t]
                blocks.append((title, body))
            else:
                blocks.append((title, section(title)))
        if first:
            blocks += [(t, l) for t, l in secs if t not in known_sections]
        head = "\n".join(["---", "type: reference", "title: " + q(n), "description: " + q(f["description"]), "tags: []",
                          "created: " + (created or '""'), 'resources: ["%s.md"]' % WORLD, "---", ""])
        out[n] = head + "\n\n".join(("## %s\n\n%s" % (t, "\n".join(b).strip("\n"))).rstrip() for t, b in blocks) + "\n"
    pat = re.compile(r"^(- )?Sheet size: \d+ bytes", re.M)
    for n, t in out.items():
        if pat.search(t):
            k, cand = 0, t
            for _ in range(5):
                cand = pat.sub(lambda m: (m.group(1) or "") + "Sheet size: %d bytes" % k, t, count=1)
                if len(cand.encode("utf-8")) == k:
                    break
                k = len(cand.encode("utf-8"))
            out[n] = cand
    return out


def inject_section(sheet, title, lines):
    """The sheet with the body of `## title` replaced by exactly these lines (blank line, the lines, a blank line before the next
    heading); a sheet with no such heading is returned unchanged."""
    m = re.search(r"^## %s[ \t]*\r?\n" % re.escape(title), sheet, re.M)
    if not m:
        return sheet
    end = re.search(r"^## ", sheet[m.end():], re.M)
    tail = sheet[m.end() + end.start():] if end else ""
    return sheet[:m.end()] + "\n" + "\n".join(lines) + "\n" + ("\n" if tail else "") + tail


def injected_fails(sheet, sections):
    """The failures of the driver-built sections: each section of `sections` must stand in the sheet byte for byte."""
    out = []
    for title, lines in sections.items():
        if inject_section(sheet, title, lines) != sheet:
            out.append("injected: the `## %s` section differs from the section the driver built" % title)
    return out


def sheet_renderings(text, ex, settings):
    """[(id, value, rendering, field)] of the Profile and catalogue lines of a sheet, parsed from the lines' own text."""
    by_id, out = ex.by_id(), []
    titles = profile_titles(settings)
    _, sections = split_sections(text)
    for title, body in sections:
        if title not in titles:
            continue
        for _, kind, line in sheet_lines(body):
            ids = line_ids(line) if kind == "bullet" else []
            row = by_id.get(ids[0]) if len(ids) == 1 else None
            if row is None or row.kind != "P":
                continue
            n = nws(line)
            head = "- " + nws(row.field) + ": "
            tail = " (" + nws(row.value) + ")"
            if not n.startswith(head) or tail not in n:
                continue
            out.append((row.id, row.value, n[len(head):n.index(tail, len(head))], row.field))
    return out


# ---------------------------------------------------------------------------------------------- the extraction file
class Row:
    def __init__(self, id_, kind, cells=None, line=0, **kw):
        self.id, self.kind, self.cells, self.line = id_, kind, cells or [], line
        self.__dict__.update(kw)


class Extraction:
    def __init__(self):
        self.profile, self.facts, self.occupations, self.connections, self.discrepancies = [], [], [], [], []
        self.lines, self.paths, self.sweep_batches = [], set(), set()
        self.path_re = source_path_re(Settings())

    def by_id(self):
        return {r.id: r for rows in (self.profile, self.facts, self.occupations, self.connections, self.discrepancies) for r in rows}

    def counts(self):
        return {"P": len(self.profile), "F": len(self.facts), "O": len(self.occupations), "C": len(self.connections), "D": len(self.discrepancies)}


def _is_separator(cells):
    return all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c) and any(cells)


def parse_extraction(text, settings):
    """The rows of an extraction file with their ids, in file order: Structured facts `P`, Facts bullets `F`,
    Occupations `O`, Connections `C`, Discrepancies `D`. A table whose header starts with `Id` (the numbered copy
    `number_extraction` writes) has that column left out of each row's cells; the ids stay the file-order ones."""
    ex = Extraction()
    ex.path_re = source_path_re(settings)
    ex.lines = text.splitlines()
    ex.paths = set(ex.path_re.findall(text))
    section, batch, header_seen, id_column = None, None, False, False
    for no, line in enumerate(ex.lines):
        if line.startswith("## "):
            section, batch, header_seen, id_column = line[3:].strip(), None, False, False
            continue
        if section == "Facts":
            if line.startswith("### "):
                m = _BATCH.match(line[4:].strip())
                batch = m.group(2) if m and m.group(1) == "Sweep" else None
                if batch:
                    ex.sweep_batches.add(batch)
                continue
            if line.startswith("- "):
                m = _BULLET.match(line)
                q = _BULLET_NO_QUOTE.match(line) if not m else None   # a bullet the sweep wrote with no quote at all
                parts = (m.group(2), m.group(3), m.group(4), m.group(5)) if m else (None, q.group(1), q.group(2), q.group(3)) if q else None
                row = Row("F%04d" % (len(ex.facts) + 1), "F", line=no, batch=batch, raw=line,
                          quote=parts[0] if parts else None, speaker=parts[1] if parts else None, gloss=parts[2] if parts else None,
                          sources=[p.strip() for p in parts[3].split(";")] if parts else ex.path_re.findall(line))
                ex.facts.append(row)
            continue
        if section in ("Structured facts", "Occupations", "Connections", "Discrepancies") and line.strip().startswith("|"):
            cells = split_row(line)
            if _is_separator(cells):
                continue
            if not header_seen:
                header_seen = True
                id_column = bool(cells) and cells[0].casefold() == "id"
                continue
            if id_column:
                cells = cells[1:]
            if section == "Structured facts":
                ex.profile.append(Row("P%04d" % (len(ex.profile) + 1), "P", cells, no, field=cells[0], value=cells[1], source=cells[2]))
            elif section == "Occupations":
                ex.occupations.append(Row("O%04d" % (len(ex.occupations) + 1), "O", cells, no, occupation=cells[0], source=cells[1]))
            elif section == "Connections":
                ex.connections.append(Row("C%04d" % (len(ex.connections) + 1), "C", cells, no, kind_=cells[0], frm=cells[1], to=cells[2], fact=cells[3], source=cells[4]))
            else:
                ex.discrepancies.append(Row("D%04d" % (len(ex.discrepancies) + 1), "D", cells, no, fact=cells[0], side_a=cells[1], source_a=cells[2], side_b=cells[3], source_b=cells[4]))
    return ex


def number_extraction(text, settings):
    """The extraction file with an id on every row, for the writer: an `Id` first column in the tables, `[F0001]` after the
    dash of a bullet. Numbering is `parse_extraction`'s, so the check and the writer agree."""
    ex = parse_extraction(text, settings)
    out = list(text.splitlines())
    for r in ex.facts:
        out[r.line] = "- [%s] %s" % (r.id, r.raw[2:])
    for rows in (ex.profile, ex.occupations, ex.connections, ex.discrepancies):
        for r in rows:
            out[r.line] = "| %s | %s |" % (r.id, " | ".join(c.replace("|", "\\|") for c in r.cells))
    # the header and separator rows of the tables that carry ids
    section, header_done = None, False
    for no, line in enumerate(list(out)):
        if line.startswith("## "):
            section, header_done = line[3:].strip(), False
        elif section in ("Structured facts", "Occupations", "Connections", "Discrepancies") and line.strip().startswith("|") and not re.match(r"\| [PFOCD]\d{4} \|", line):
            cells = split_row(line)
            if _is_separator(cells):
                out[no] = "|---|" + line.strip()[1:]
            elif not header_done:
                out[no] = "| Id | " + line.strip()[1:].lstrip()
                header_done = True
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


# ---------------------------------------------------------------------------------------------- the rules module and the context
_RULES_SEQ = itertools.count(1)


def load_rules(world_root, settings):
    """The world's rules module named by the settings, loaded from its file, or None when the settings name none."""
    if settings.rules_module is None:
        return None
    p = Path(world_root) / settings.rules_module
    if not p.is_file():
        raise RulesError("rules module %s does not exist" % p)
    try:
        spec = importlib.util.spec_from_file_location("_world_sheet_rules_%d" % next(_RULES_SEQ), p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as e:
        raise RulesError("rules module %s cannot be imported: %s: %s" % (p, type(e).__name__, e))
    mod.__rules_path__ = p
    return mod


def _is_text_set(v):
    return isinstance(v, (set, frozenset)) and all(isinstance(x, str) for x in v)


class Context:
    """One world: its root, its settings, its rules module and its scope (the character sheet names in scope, or None for no scope
    check). The optional settings serve a caller that checks sheets staged outside the world's own folder."""

    def __init__(self, world_root, settings=None):
        self.root = Path(world_root)
        self.settings = settings if settings is not None else Settings.load(self.root)
        self.rules = load_rules(self.root, self.settings)
        self.parts = world_parts(self.settings)
        self.scope = self._scope()

    def _rule(self, name):
        f = getattr(self.rules, name, None) if self.rules is not None else None
        return f if callable(f) else None

    def _call(self, name, *args):
        try:
            return self._rule(name)(*args)
        except Exception as e:
            raise RulesError("rules module %s: %s raised %s: %s" % (self.rules.__rules_path__, name, type(e).__name__, e))

    def _shape(self, name, what):
        return RulesError("rules module %s: %s returned a value that is not %s" % (self.rules.__rules_path__, name, what))

    def _scope(self):
        if self._rule("scope"):
            got = self._call("scope", self.root)
            if not _is_text_set(got):
                raise self._shape("scope", "a set of texts")
            return set(got)
        return set(self.settings.characters) if self.settings.characters is not None else None

    def lower_batches(self, ex):
        """The sweep batches of this extraction file that the rules module calls lower confidence; none without the function."""
        if not self._rule("lower_batches"):
            return set()
        batches = set(ex.sweep_batches)
        got = self._call("lower_batches", self.root, set(batches))
        if not _is_text_set(got) or not set(got) <= batches:
            raise self._shape("lower_batches", "a set of texts drawn from the batches it was given")
        return set(got)

    def rulings(self, name):
        """{Contradictions row id: question number} of the rulings the rules module records for a sheet; none without the function."""
        if not self._rule("rulings"):
            return {}
        got = self._call("rulings", self.root, name)
        if not isinstance(got, dict) or not all(isinstance(k, str) and _CONTRADICTION_ID.fullmatch(k) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                                for k, v in got.items()):
            raise self._shape("rulings", "a dictionary from a Contradictions row id (such as D0001) to a question number, a whole number of 0 or more")
        return dict(got)

    def sheet_checks(self, sheet_path, name, ex):
        """[(message, address)] of the rules module's own checks of one character sheet; none without the function."""
        if not self._rule("sheet_checks"):
            return []
        got = self._call("sheet_checks", self.root, Path(sheet_path), name, ex)
        ok = isinstance(got, (list, tuple)) and all(
            isinstance(p, (list, tuple)) and len(p) == 2 and isinstance(p[0], str) and (p[1] is None or isinstance(p[1], str)) for p in got)
        if not ok:
            raise self._shape("sheet_checks", "a list of (message, address) pairs")
        return [(m, a) for m, a in got]

    def extraction(self, stem):
        p = self.root / "reference" / "extraction" / (stem + ".md")
        return parse_extraction(p.read_text(encoding="utf-8"), self.settings) if p.exists() else None


# ---------------------------------------------------------------------------------------------- the sheet
def provenance_labels(text):
    """The `prov:<label>` addresses of the lines of a sheet's Provenance section, in order."""
    _, sections = split_sections(text)
    out = []
    for title, body in sections:
        if title == "Provenance":
            for _, l in body:
                m = re.match(r"^(?:- )?([A-Z][^:]{0,40}):", l)
                if m:
                    out.append("prov:" + m.group(1))
    return out


def frontmatter_values(text):
    """{key: value text} of a sheet's frontmatter; the indented or dash lines under a key belong to its value."""
    lines = text.splitlines()
    out, last = {}, None
    if lines and lines[0].strip() == "---":
        for l in lines[1:]:
            if l.strip() == "---":
                break
            m = re.match(r"(\w+):\s*(.*)$", l)
            if m and not l.startswith((" ", "-")):
                last = m.group(1)
                out[last] = m.group(2).strip()
            elif last is not None:
                out[last] += " " + l.strip()
    return out


def check_provenance(r, sections, stem, ex, lower, labels):
    """The Provenance section: every line carries a known label once, every required label stands, and the lines name the paired file,
    the real counts and the real size. (The `Condensation:` label is an optional note; the check never trusts it: whether quotes may be
    missing is computed from the extraction, in check_sheet.)"""
    body = next((b for t, b in sections if t == "Provenance"), None)
    if body is None:
        return
    lines = {}
    for _, l in body:
        if not l.strip():
            continue
        m = re.match(r"^(?:- )?([A-Z][^:]{0,40}):\s*(.*)$", l)
        if not m or (m.group(1) not in labels and m.group(1) != "Condensation"):
            r.fail("provenance: the line `%s` does not carry one of the labels %s" % (l.strip()[:50], ", ".join(labels)))
        elif m.group(1) in lines:
            r.fail("provenance: the label `%s:` stands more than once" % m.group(1))
        else:
            lines[m.group(1)] = m.group(2)
    for label in labels:
        if label not in lines:
            r.fail("provenance: the Provenance section has no `%s:` line" % label)
    if "Extraction file" in lines and stem + ".md" not in lines["Extraction file"]:
        r.fail("provenance: the `Extraction file:` line does not name %s.md" % stem, "prov:Extraction file")
    if "Facts" in lines:
        nums = {int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", lines["Facts"])}
        nf = len(ex.facts)
        nl = sum(1 for f in ex.facts if f.batch in lower)
        if nf not in nums or nl not in nums:
            r.fail("provenance: the `Facts:` line does not give the counts %d facts and %d lower-confidence facts" % (nf, nl), "prov:Facts")
    if "Sheet size" in lines:
        m = re.match(r"^(\d+) bytes\s*$", lines["Sheet size"])
        if not m:
            r.fail("provenance: the `Sheet size:` line is not `Sheet size: <number> bytes`", "prov:Sheet size")
        elif int(m.group(1)) != r.bytes:
            r.fail("provenance: the `Sheet size:` line says %s bytes, the file is %d bytes" % (m.group(1), r.bytes), "prov:Sheet size")


def omitted_quote_bytes(sections, by_id):
    """The bytes of the quotes that the Facts bullets of a sheet leave out (a bullet with no 「」 at all)."""
    n = 0
    for title, body in sections:
        if title != "Facts":
            continue
        for _, kind, line in sheet_lines(body):
            if kind == "bullet" and "「" not in line:
                for i in line_ids(line):
                    row = by_id.get(i)
                    if row is not None and row.kind == "F" and row.quote is not None:
                        n += len(("「%s」" % nws(row.quote)).encode("utf-8"))
    return n


def resource_items(value):
    """The file names in a frontmatter `resources` value (a flow list, a block list joined into one line, or one name), or None when the
    value holds anything that is not a list item (stray text, an unclosed bracket, an empty item)."""
    v = value.strip()
    item = r"""\s*(?:"([^"]*)"|'([^']*)'|([^,\[\]"'][^,\[\]]*?))\s*"""
    if v.startswith("["):
        if not v.endswith("]"):
            return None
        inner, out, pos = v[1:-1], [], 0
        while pos < len(inner):
            m = re.compile(item + r"(,|$)").match(inner, pos)
            if not m:
                return None
            out.append(next(g for g in m.groups()[:3] if g is not None).strip())
            pos = m.end()
        return out if all(out) else None
    if v.startswith("-"):
        parts = [t for t in re.split(r"(?:^|\s)-\s+", v) if t.strip()]
        return [t.strip().strip("\"'") for t in parts] or None
    return [v.strip("\"'")] if v else None


_RULING_SOURCE = re.compile(r"ruling: (.+?\.md) question (\d+)")


class Report:
    def __init__(self, name):
        self.rulings = {}   # {D id: question number} of the recorded rulings of this sheet
        self.name, self.fails, self.holds, self.counts, self.bytes, self.tokens, self.limit = name, [], 0, {}, 0, 0, 0
        self.addrs = []   # one entry per fail: the address a patch can name (an id, `line:N`, `entry:Field`) or None when no patch can mend it
        self.renderings_passed = 0
        self.seen = {}   # {id: [line numbers]} of a world file, for the accounting over the set
        self.ruling_file, self.standing_rulings = None, set()
        self.aggregate = False   # True for the report over the world files taken together: it is no sheet, and its holds are the files' own

    def fail(self, msg, addr=None):
        self.fails.append(msg)
        self.addrs.append(addr)


def split_sections(text):
    """(frontmatter keys, [(title, [(line number, line)])]) of a sheet."""
    lines = text.splitlines()
    keys, i = [], 0
    if lines and lines[0].strip() == "---":
        i = 1
        while i < len(lines) and lines[i].strip() != "---":
            m = re.match(r"(\w+):", lines[i])
            if m:
                keys.append(m.group(1))
            i += 1
        i += 1
    sections, cur = [], None
    for no in range(i, len(lines)):
        if lines[no].startswith("## "):
            cur = (lines[no][3:].strip(), [])
            sections.append(cur)
        elif cur is not None:
            cur[1].append((no + 1, lines[no]))
    return keys, sections


_LIST_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d+[.)])(?:[ \t]+|$)")


def _is_table_row(stripped):
    """A line is a table row when it starts and ends with a pipe and holds at least two cells; any other pipe-led line is prose."""
    closing = stripped.endswith("|") and not stripped.endswith("\\|")   # an escaped pipe is cell content, not a delimiter
    return len(stripped) > 1 and stripped.startswith("|") and closing and len(split_row(stripped)) >= 2


def sheet_lines(body):
    """[(line number, kind, text)] of the non-blank lines of a section the prose rule reads (Profile, Facts, a catalogue). The kind is
    `heading` (a `#` line), `table` (a `|` row), `bullet` (a `- ` line), or `paragraph`. An indented line that directly follows a bullet
    or another continuation of it, with no blank line between, is a continuation: it joins its bullet's text (one space between the
    lines, ends trimmed), so the bullet's citation covers its wrapped lines. Every other line is a paragraph line, and a run of
    paragraph lines with no blank or other line between is one paragraph, joined the same way and numbered at its first line."""
    out, open_kind = [], None   # open_kind: `bullet` or `paragraph` when the last line continues into the next one
    for no, line in body:
        if not line.strip():
            open_kind = None
            continue
        stripped = line.strip()
        if re.match(r"#{1,6}\s", line):
            out.append((no, "heading", line))
            open_kind = None
        elif _is_table_row(stripped):
            out.append((no, "table", line))
            open_kind = None
        elif _LIST_ITEM.match(line):
            # every Markdown list item is a bullet (`-`, `*`, `+`, `1.`, `1)`); it is read in the `- ` form the line checks expect
            out.append((no, "bullet", "- " + _LIST_ITEM.sub("", line, count=1).rstrip()))
            open_kind = "bullet"
        elif open_kind == "bullet" and line[0] in " \t":
            n, kind, text = out[-1]
            out[-1] = (n, kind, text.rstrip() + " " + stripped)   # an empty marker's "- " loses its trailing space
        elif open_kind == "paragraph":
            n, kind, text = out[-1]
            out[-1] = (n, kind, text + " " + stripped)
        else:
            out.append((no, "paragraph", stripped))
            open_kind = "paragraph"
    return out


_PLACEHOLDER = "None recorded."   # what the sheet driver writes into a Profile or catalogue that has no rows: it states no fact


def check_paragraph(r, no, text, by_id, alone=False):
    """A paragraph of a Profile, Facts or catalogue section must cite an id of the paired extraction file. The placeholder
    passes only as the one content line of its section (`alone`)."""
    if (alone and text == _PLACEHOLDER) or any(i in by_id for i in re.findall(r"\b[PFOCD]\d{4}\b", text)):
        return
    r.fail("prose: line %d: the paragraph cites no extraction id (%s)" % (no, text[:60]), "line:%d" % no)


def line_ids(line):
    m = _IDLIST.search(line)
    return m.group(1).split("; ") if m else []


def line_ids_any(line):
    """The ids a sheet line carries: the id list of a bullet, or the ids of the last cell of a table row."""
    ids = line_ids(line)
    if not ids and line.strip().startswith("|"):
        cells = split_row(line)
        ids = [i for i in re.split(r"[;,\s\[\]|]+", cells[-1]) if _ID.fullmatch(i)] if cells else []
    return ids


def row_addr(line, no):
    """The address of a sheet line: its first id (the id list of a bullet, or the Ids cell of a table row), else `line:N`."""
    ids = line_ids_any(line)
    return ids[0] if ids else "line:%d" % no


def cited(line):
    ms = _SOURCE.findall(line)
    return [p.strip() for p in ms[-1].split(";") if p.strip()] if ms else []


def check_sheet(path, ctx):
    path = Path(path)
    settings = ctx.settings
    stem = path.stem
    r = Report(stem)
    part = ctx.parts.get(stem)   # one of the world files: checked against world.md; its accounting is read across the set
    if part:
        stem = WORLD
    world = stem == WORLD
    text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")   # the LF form: a CRLF checkout (core.autocrlf) measures and parses the same
    r.bytes = len(text.encode("utf-8"))
    r.limit = settings.size_limit
    r.tokens = estimate_tokens(text)
    if r.limit is not None and r.bytes > r.limit:
        r.fail("size: %d bytes exceeds the limit of %d" % (r.bytes, r.limit))
    ex = ctx.extraction(stem)
    if ex is None:
        r.fail("no extraction file pairs with the name %s" % stem)
        return r
    if not world and ctx.scope is not None and stem not in ctx.scope:
        r.fail("%s is not a character in scope" % stem)
        return r
    by_id = ex.by_id()
    lower = ctx.lower_batches(ex)
    r.rulings = ctx.rulings(stem)
    r.ruling_file = settings.ruling_file
    r.standing_rulings = {int(q) for q in settings.standing_rulings}
    keys, sections = split_sections(text)
    for k in FRONTMATTER_KEYS:
        if k not in keys:
            r.fail("shape: the frontmatter has no `%s` key" % k)
    fm = frontmatter_values(text)
    if "type" in fm and fm["type"].strip('"') != "reference":
        r.fail("shape: the frontmatter `type` is %s, not reference" % fm["type"])
    if "resources" in fm and resource_items(fm["resources"]) not in ([stem + ".md"], ["reference/extraction/" + stem + ".md"]):
        r.fail("shape: the frontmatter `resources` is not exactly the paired extraction file %s.md" % stem)
    check_provenance(r, sections, stem, ex, lower, settings.provenance_labels)
    omitted = omitted_quote_bytes(sections, by_id)
    ladder3 = omitted > 0 and r.limit is not None and r.bytes + omitted > r.limit
    expected_sections = part[0] if part else (tuple(settings.world_sections) if world else CHAR_SECTIONS)
    found = tuple(t for t, _ in sections)
    if found != expected_sections:
        r.fail("shape: the sections are not these, in this order: %s (found: %s)" % (", ".join(expected_sections), ", ".join(found) or "none"))
    # (c) every quote of the sheet is in the extraction file
    norm_lines = [cq.norm(l) for l in ex.lines]
    titles = profile_titles(settings)
    read_nos = {no for title, body in sections if title in titles or title == "Facts" for no, _ in body}
    # the sections the prose rule reads are checked a bullet at a time, its wrapped lines joined; every other line as it stands
    quote_lines = [(n, l) for n, l in enumerate(text.splitlines(), 1) if n not in read_nos]
    for title, body in sections:
        if title in titles or title == "Facts":
            quote_lines.extend((n, l) for n, _, l in sheet_lines(body))
    for lno, tline in quote_lines:
        for q in cq.QUOTE.findall(tline):
            nq = cq.norm(q)
            if nq and not any(nq in l for l in norm_lines):
                r.fail("quote: 「%s」 is not in the extraction file" % q[:60], row_addr(tline, lno))
    seen = {}
    if part:
        topics = part[1]
    else:
        topics = settings.world_topics if world else settings.character_topics
    for title, body in sections:
        table = title in COLUMNS
        header_seen = False
        topic = None
        reads = title in titles or title == "Facts"   # the sections the prose rule reads
        logical = sheet_lines(body) if reads else [(n, None, l) for n, l in body]
        for no, kind, line in logical:
            if kind == "paragraph":
                check_paragraph(r, no, line, by_id, alone=len(logical) == 1)
                continue
            if title == "Facts" and line.startswith("### "):
                topic = line[4:].strip()
                if topics is not None and topic not in topics:
                    r.fail("shape: line %d: the topic heading `%s` is not in the menu" % (no, topic), "line:%d" % no)
                continue
            if title == "Facts" and line.startswith("#### "):
                if settings.story_topic is not None and topic != settings.story_topic:
                    r.fail("shape: line %d: a `####` heading stands only under `### %s`" % (no, settings.story_topic), "line:%d" % no)
                continue
            if table and line.strip().startswith("|"):
                cells = split_row(line)
                if _is_separator(cells):
                    continue
                if not header_seen:
                    header_seen = True
                    if cells != COLUMNS[title]:
                        r.fail("shape: the %s table has the columns %s, not %s" % (title, " | ".join(cells), " | ".join(COLUMNS[title])))
                    continue
                if title == "Asset inventory":
                    continue
                ids = [i for i in re.split(r"[;,\s\[\]]+", cells[-1]) if i]
                check_table_row(r, title, no, cells, ids, by_id, seen, ex)
                continue
            if (title in titles or title == "Facts") and line.startswith("- "):
                if title == "Facts" and topic is None:
                    r.fail("shape: line %d: a bullet stands outside any topic heading" % no, "line:%d" % no)
                ids = line_ids(line)
                check_bullet(r, title, no, line, ids, by_id, seen, ex, lower, ladder3)
    # (i) the renderings of the Profile and catalogue lines, when the settings turn the check on
    if settings.renderings is not None:
        pairs = sheet_renderings(text, ex, settings)
        bad = dict(check_renderings(pairs, settings))
        for id_, _, _, _ in pairs:
            if id_ in bad:
                r.fail("rendering: %s: %s" % (id_, bad[id_]), id_)
        r.renderings_passed = len(pairs) - len(bad)
    if part:
        r.seen = seen   # (d) is checked over the world files together, in check_world_set
        for title, body in sections:
            if title == "Contradictions":
                r.holds += sum(1 for _, l in body if l.strip().startswith("|") and len(split_row(l)) == len(COLUMNS["Contradictions"]) and split_row(l)[5] == "OPEN")
        return r
    # (d) every id accounted for exactly once
    counts = {}
    for kind, rows in (("P", ex.profile), ("F", ex.facts), ("O", ex.occupations), ("C", ex.connections), ("D", ex.discrepancies)):
        ok = 0
        for row in rows:
            locs = seen.get(row.id, [])
            if not locs:
                r.fail("accounting: %s is missing from the sheet" % row.id)
            elif len(locs) > 1:
                r.fail("accounting: %s stands on more than one line (%s)" % (row.id, ", ".join(str(n) for n in locs)))
            else:
                ok += 1
        counts[kind] = (ok, len(rows))
    r.counts = counts
    # (g) the OPEN rows
    for title, body in sections:
        if title == "Contradictions":
            for no, line in body:
                if line.strip().startswith("|"):
                    cells = split_row(line)
                    if len(cells) == len(COLUMNS["Contradictions"]) and cells[5] == "OPEN":
                        r.holds += 1
    # the world's own checks of a character sheet, from its rules module
    if not world:
        for msg, addr in ctx.sheet_checks(path, stem, ex):
            r.fail(msg, addr)
    return r


def _row_cites(r, label, ids, srcs, ex, minimum=1, addr=None):
    if len(srcs) < minimum:
        r.fail("sources: %s cites %d source(s), at least %d needed" % (label, len(srcs), minimum), addr)
    for s in srcs:
        if s not in ex.paths:
            r.fail("sources: %s cites %s, which is not in the extraction file" % (label, s), addr)


def _record(r, seen, ids, no, prefix, by_id, label):
    for i in ids:
        if i not in by_id:
            r.fail("accounting: line %d carries the unknown id %s" % (no, i), "line:%d" % no)
        elif prefix and i[0] != prefix:
            r.fail("accounting: line %d (%s) carries %s, an id of another section" % (no, label, i), "line:%d" % no)
        else:
            seen.setdefault(i, []).append(no)


def check_bullet(r, title, no, line, ids, by_id, seen, ex, lower, ladder3=False):
    """One bullet of a Facts section, of a Profile or of a world catalogue (every section that is not Facts holds `P` rows)."""
    prefix = "F" if title == "Facts" else "P"
    label = "line %d" % no
    addr = ids[0] if ids else "line:%d" % no
    fail = lambda msg: r.fail(msg, addr)
    if not ids:
        fail("accounting: line %d has no id list as its last item" % no)
    _record(r, seen, ids, no, prefix, by_id, title)
    srcs = cited(line)
    _row_cites(r, "%s (%s)" % (label, " ".join(ids) or "no id"), ids, srcs, ex, addr=addr)
    nline = nws(line)
    marks = _MARK.findall(line)
    if prefix == "P":
        for i in ids:
            row = by_id.get(i)
            if row is None or row.kind != "P":
                continue
            if not nline.startswith("- " + nws(row.field) + ": "):
                fail("accounting: %s: the line does not start with the Field `%s`" % (i, row.field))
            if nws(row.value) not in nline:
                fail("accounting: %s: the Japanese value is not on the line verbatim" % i)
            if row.source not in srcs:
                fail("accounting: %s: the line does not cite %s" % (i, row.source))
            elif set(srcs) != {row.source}:
                fail("accounting: %s: the line cites sources the extraction row does not (%s)" % (i, "; ".join(sorted(set(srcs) - {row.source}))))
        return
    has_quote = "「" in line
    any_lower, lower_batches = False, set()
    for i in ids:
        row = by_id.get(i)
        if row is None or row.kind != "F":
            continue
        if row.speaker is not None and nws(row.speaker) not in nline:
            fail("accounting: %s: the speaker `%s` is not on the line" % (i, row.speaker))
        if row.gloss is not None and nws(row.gloss) not in nline:
            fail("accounting: %s: the English gloss is not on the line verbatim" % i)
        if row.quote is not None:
            if has_quote and ("「%s」" % nws(row.quote)) not in nline:
                fail("accounting: %s: the quote is not on the line verbatim" % i)
            elif not has_quote and not ladder3:
                if r.limit is None:
                    fail("accounting: %s: the quote is missing, and the world sets no size limit, so the condensation ladder's third rung was not needed" % i)
                else:
                    fail("accounting: %s: the quote is missing, and the sheet with all its omitted quotes put back would not exceed the %d-byte limit, so the condensation ladder's third rung was not needed" % (i, r.limit))
        for s in row.sources:
            if s not in srcs:
                fail("accounting: %s: the line does not cite %s" % (i, s))
        if row.batch in lower:
            any_lower = True
            lower_batches.add(row.batch)
    given = [by_id[i] for i in ids if i in by_id and by_id[i].kind == "F"]
    expected_srcs = {s for x in given for s in x.sources}
    if given and set(srcs) != expected_srcs and expected_srcs <= set(srcs):
        fail("accounting: %s: the line cites sources the extraction rows do not (%s)" % (" ".join(ids), "; ".join(sorted(set(srcs) - expected_srcs))))
    left = nws(line)
    left = re.sub(r"^- ", "", left)
    left = _IDLIST.sub("", left)
    left = _MARK.sub("", left)
    left = re.sub(r"\(source: [^)]*\)\s*$", "", left.strip()) if "(source:" in left else left
    if given and all(x.speaker is not None or x.gloss is not None for x in given):
        if len(given) == 1:
            x = given[0]
            parts = []
            if x.quote is not None and has_quote:
                parts.append("「%s」" % nws(x.quote))
            if x.speaker is not None:
                parts.append(nws(x.speaker))
            if x.gloss is not None:
                parts.append(nws(x.gloss))
            got = left.strip()
            if x.quote is None:   # a row the sweep wrote with no quote may be copied with its leading dash
                got = re.sub(r"^—\s*", "", got)
            if got != " — ".join(parts):
                fail("accounting: %s: the line is not exactly the row's quote, speaker and gloss, in that order (%s)" % (" ".join(ids), left.strip()[:80]))
        else:
            text, pos, done, last_speaker = left.strip(), 0, [], None
            sep = re.compile(r"[\s—\-;,]*")

            def take(parts, at):
                for piece in parts:
                    at += sep.match(text, at).end() - at
                    if not text.startswith(piece, at):
                        return None
                    at += len(piece)
                return at
            for x in given:
                parts = tuple(p for p in (("「%s」" % nws(x.quote)) if x.quote is not None and has_quote else None,
                                          nws(x.speaker) if x.speaker is not None else None, nws(x.gloss) if x.gloss is not None else None) if p)
                if parts in done:
                    continue
                tries = [parts]
                if x.speaker is not None and last_speaker == nws(x.speaker):
                    tries.append(tuple(p for p in parts if p != nws(x.speaker)))
                for t in tries:
                    nxt = take(t, pos)
                    if nxt is not None:
                        pos = nxt
                        done.append(parts)
                        break
                else:
                    fail("accounting: %s: the merged line does not carry this row's quote, speaker and gloss in order (%s)" % (x.id, text[pos:pos + 60]))
                    break
                last_speaker = nws(x.speaker) if x.speaker is not None else last_speaker
            else:
                if sep.match(text, pos).end() < len(text):
                    fail("accounting: %s: the merged line holds text after its rows' own quotes, speakers and glosses (%s)" % (" ".join(ids), text[pos:pos + 60]))
    if any_lower and not marks:
        fail("accounting: %s is from a lower-confidence batch and the line has no lower-confidence mark before the id list" % " ".join(ids))
    if marks and not any_lower:
        fail("accounting: %s carries a lower-confidence mark but none of its batches is lower confidence" % " ".join(ids))
    for b in marks:
        if lower_batches and b not in lower_batches:
            fail("accounting: %s: the mark names batch %s, which is not one of the line's lower-confidence batches" % (" ".join(ids), b))
    for b in sorted(lower_batches - set(marks)):
        if marks:      # a line with no mark at all is reported above
            fail("accounting: %s: the line has no lower-confidence mark for batch %s, which its ids come from" % (" ".join(ids), b))


def check_table_row(r, title, no, cells, ids, by_id, seen, ex):
    cols = COLUMNS[title]
    label = "line %d" % no
    addr = ids[0] if ids else "line:%d" % no
    fail = lambda msg: r.fail(msg, addr)
    if len(cells) != len(cols):
        fail("shape: line %d of %s has %d cells, not %d" % (no, title, len(cells), len(cols)))
        return
    prefix = SECTION_PREFIX[title]
    if not ids:
        fail("accounting: line %d (%s) has no id" % (no, title))
    _record(r, seen, ids, no, prefix, by_id, title)
    row = dict(zip(cols, cells))
    paths = ex.path_re.findall
    if title == "Contradictions":
        for side in ("Source A", "Source B"):
            _row_cites(r, "%s %s" % (label, side), ids, paths(row[side]), ex, addr=addr)
        # a row settled by a ruling cites it as its source, `ruling: <ruling file> question <N>`, in the Reason cell; only a row the
        # rules module records a ruling for may cite one, except a standing ruling, which any row may cite
        cited_rulings = _RULING_SOURCE.findall(row["Reason"])
        rf = r.ruling_file
        for i in ids:
            q = r.rulings.get(i)
            if q is not None and rf is not None and (rf, str(q)) not in cited_rulings:
                fail("accounting: %s is settled by a recorded ruling (question %d) and its Reason does not cite `ruling: %s question %d`" % (i, q, rf, q))
        for f, q in cited_rulings:
            if f == rf and int(q) in r.standing_rulings:
                continue   # a standing ruling applies to any Contradictions row; a readback judges whether the row is of its kind
            if not any(r.rulings.get(i) == int(q) for i in ids) or f != rf:
                fail("accounting: %s cites `ruling: %s question %s`, which no recorded ruling gives" % (" ".join(ids), f, q))
    else:
        # a row the extraction file gives with no path in its Source cell is carried with that cell verbatim and counts as sourced
        # as the extraction file gives it
        given = [by_id[i] for i in ids if i in by_id and by_id[i].kind == prefix]
        nopath = [x for x in given if not paths(x.source)]
        if nopath and all(nws(row["Source"]) == nws(x.source) for x in nopath):
            pass
        else:
            _row_cites(r, label + " (%s)" % "; ".join(ids), ids, paths(row["Source"]), ex, addr=addr)
    for i in ids:
        x = by_id.get(i)
        if x is None or x.kind != prefix:
            continue
        if title == "Occupations":
            same = [nws(row["Occupation"]) == nws(x.occupation), nws(row["Source"]) == nws(x.source)]
        elif title == "Connections":
            same = [nws(row["Kind"]) == nws(x.kind_), nws(row["From"]) == nws(x.frm), nws(row["To"]) == nws(x.to), nws(row["Fact"]) == nws(x.fact), nws(row["Source"]) == nws(x.source)]
        else:
            same = [nws(row["Fact"]) == nws(x.fact), nws(row["Side A"]) == nws(x.side_a), nws(row["Source A"]) == nws(x.source_a),
                    nws(row["Side B"]) == nws(x.side_b), nws(row["Source B"]) == nws(x.source_b)]
        if not all(same):
            fail("accounting: %s: the row's cells differ from the extraction row's" % i)


# ---------------------------------------------------------------------------------------------- the folder
def check_world_set(reports, ctx):
    """The set Report named `world` over the Reports of the world files: every id of `reference/extraction/world.md` stands on exactly
    one line across the files (the unknown ids and the ids of another section were reported where the line was read). Its bytes are the
    files' sum; its fails are the accounting fails only."""
    r = Report(WORLD)
    r.aggregate = True
    ex = ctx.extraction(WORLD)
    r.bytes = sum(x.bytes for x in reports)
    r.tokens = sum(x.tokens for x in reports)
    r.limit = ctx.settings.size_limit * len(reports) if ctx.settings.size_limit is not None else None
    r.holds = sum(x.holds for x in reports)
    r.renderings_passed = sum(x.renderings_passed for x in reports)
    if ex is None:
        r.fail("no extraction file pairs with the name %s" % WORLD)
        return r
    where = {}
    for x in reports:
        for i, lines in x.seen.items():
            where.setdefault(i, []).extend((x.name, n) for n in lines)
    for kind, rows in (("P", ex.profile), ("F", ex.facts), ("O", ex.occupations), ("C", ex.connections), ("D", ex.discrepancies)):
        ok = 0
        for row in rows:
            locs = where.get(row.id, [])
            if not locs:
                r.fail("accounting: %s is missing from the world files" % row.id)
            elif len(locs) > 1:
                r.fail("accounting: %s stands on more than one line (%s)" % (row.id, ", ".join("%s line %d" % loc for loc in locs)))
            else:
                ok += 1
        r.counts[kind] = (ok, len(rows))
    return r


def world_report(paths, ctx):
    """One Report over the world files at `paths` (a driver's staging check): their fails with the file name in front, and the
    set accounting."""
    parts = [check_sheet(p, ctx) for p in paths]
    whole = check_world_set(parts, ctx)
    out = Report(WORLD)
    out.bytes, out.tokens, out.limit, out.holds, out.renderings_passed, out.counts = whole.bytes, whole.tokens, whole.limit, whole.holds, whole.renderings_passed, whole.counts
    for x in parts + [whole]:
        for msg, a in zip(x.fails, x.addrs):
            out.fail(msg if x is whole else "%s: %s" % (x.name, msg), a)
    return out


def check_folder(ctx, require_complete=False, sheets_dir=None, only=None):
    """(reports, set failures). `only` limits the sheets read; the set check always looks at the whole folder."""
    d = Path(sheets_dir) if sheets_dir else ctx.root / "reference" / "sheets"
    present = sorted(p for p in d.glob("*.md")) if d.exists() else []
    reports, set_fails = [], []
    scope = ctx.scope
    parts = ctx.parts
    files = [f["name"] for f in world_files(ctx.settings)]
    wanted = {Path(x).resolve() for x in only} if only is not None else None
    found = set()
    for p in present:
        if wanted is not None and p.resolve() not in wanted:
            continue
        found.add(p.resolve())
        reports.append(check_sheet(p, ctx))
    if any(x.name in parts for x in reports):   # the set is checked whole, whatever `only` names: ids are counted across all the files
        done = {x.name: x for x in reports}
        got = [done[p.stem] if p.stem in done else check_sheet(p, ctx) for p in present if p.stem in parts]
        if len(got) == len(parts):
            reports.append(check_world_set(got, ctx))
    for w in sorted(wanted or ()):
        if w not in found:
            set_fails.append("set: the named sheet %s is not in the sheets folder" % w)
    names = {p.stem for p in present}
    for p in present:
        if p.stem == WORLD and parts:
            set_fails.append("set: %s.md stands in the folder; the world sheet is delivered as the %s files %s" % (WORLD, _count_words(len(files)), ", ".join(files)))
        elif scope is not None and p.stem not in scope and p.stem not in parts and p.stem != WORLD:
            set_fails.append("set: %s.md is not a character in scope" % p.stem)
    if require_complete or names & set(files):
        for s in files:
            if s not in names:
                set_fails.append("set: the world file %s is missing" % s)
    if require_complete and scope is not None:
        for s in sorted(scope):
            if s not in names:
                set_fails.append("set: the sheet for %s is missing" % s)
    return reports, set_fails


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sheets", nargs="*")
    ap.add_argument("--world-root", required=True, help="the world's root folder (the one that holds reference/)")
    ap.add_argument("--settings", help="the settings file (default: reference/source-checks.json under the world root)")
    ap.add_argument("--complete", action="store_true", help="fail a sheet that is missing from the set")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        ctx = Context(a.world_root, Settings.load(a.world_root, a.settings))
        only = [Path(s) for s in a.sheets] or None
        reports, set_fails = check_folder(ctx, require_complete=a.complete, only=only)
    except (SettingsError, RulesError) as e:
        print(e, file=sys.stderr)
        return 2
    bad = len(set_fails)
    totals = {}
    for r in reports:
        status = "FAIL" if r.fails else ("HOLD" if r.holds else "OK")
        c = " ".join("%s %d/%d" % (k, v[0], v[1]) for k, v in r.counts.items())
        size = ("%d bytes of %d" % (r.bytes, r.limit)) if r.limit is not None else ("%d bytes, no limit" % r.bytes)
        print("%s %s: %s, about %d tokens; ids %s; %d open contradiction(s); %d rendering line(s) passed" % (status, r.name, size, r.tokens, c or "-", r.holds, r.renderings_passed))
        for f in r.fails:
            print("  FAIL %s: %s" % (r.name, f))
        bad += len(r.fails)
        for k, v in r.counts.items():
            t = totals.setdefault(k, [0, 0])
            t[0] += v[0]
            t[1] += v[1]
    for f in set_fails:
        print("FAIL " + f)
    sheets = [r for r in reports if not r.aggregate]   # the aggregate world report is no sheet, and holds its files' contradictions again
    if totals:
        print("accounting over %d sheet(s): %s" % (len(sheets), "; ".join("%s %d of %d" % (k, v[0], v[1]) for k, v in sorted(totals.items()))))
    # the aggregate world report counts the whole world's OPEN contradictions once; with it present, the world files' own holds
    # stay out of the sum, so a run that names only some of the files keeps them
    if any(r.aggregate for r in reports):
        holds = sum(r.holds for r in reports if r.aggregate) + sum(r.holds for r in sheets if r.name not in ctx.parts)
    else:
        holds = sum(r.holds for r in sheets)
    print("%d sheet(s) checked, %d FAIL line(s), %d open contradiction(s)" % (len(sheets), bad, holds))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
