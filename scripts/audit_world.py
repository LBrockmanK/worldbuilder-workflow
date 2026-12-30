"""The audit every export passes before packaging: a script check and a model read of the world file (or a reason: `build --without-model-read`).

Usage (run from anywhere; a world folder is given by path):
  python -I scripts/audit_world.py script (--world FOLDER [--game G] | --file PATH) [--segments S ...] [--patterns FILE]
                                     [--config FILE]
      Runs the ten script checks on FOLDER/<game>/world.json (or any world file with --file), prints each
      check as PASS, FAIL or REPORT naming the field and the offending text, and writes the same text as a NEW file
      <world file folder>/audit/<UTC timestamp>-script.txt that opens with the SHA-256 digest of the world file it read.
      Exit status 1 when a check fails. A report is never overwritten; a clashing name is refused.
        1 genre lines outside the `genre` field: the bracketed forms ([Genre:, [Genre/Writing style, [World Info:,
          [Instructions:, [Respond as), every exact string the world's own fix list names in a `remove_text` fix
          (key "text"), and every line of the --patterns file (for a world file with no fix list)
        2 working-document wording, from the default phrase list below plus config.json "audit": {"phrases": [...]}
          additions and "exempt_phrases": [...] removals
        3 names with no matching character, lore keyword or config "audit": {"known_names": [...]} entry; REPORT only,
          never a failure, because a capitalised-word heuristic cannot tell a missing entry from a name in passing
        4 character colours: a `text-<hue>-<shade>` class, shade 300 or 400, one the platform's stylesheet defines (the
          set is in scripts/platform-colours.json, with its source URL and date), unique across the world's whole cast
        5 calendar: daysPerSeason 14, daySegments exactly the declared names (any count, at least one), the fields that name segments
          (weatherPools per season, locations) keyed by exactly those names, artStyle.background.time_contexts by the names lowercased
          with spaces as underscores (Blood Day -> blood_day, the form the platform reads), calendarConfig.baseYear and
          startingYear each a whole number when present and equal when both are present, every story trigger's
          triggerOnDay a whole number of at least 1 and at most the world's limit (config.json "audit":
          {"trigger_day_limit_years": N}, a whole number of years, 1 or more; default 3; an invalid value is a failing line
          and skips only the comparison with the upper limit; the year is 14 days times the number of seasons),
          and every story trigger declaring its "kind" (opening, world, quest or
          character; a character event also needs a justification). The declared names are the game's own "segments" in config.json "games", else
          the world's "segments", or --segments.
        6 minor words about the player: child, children, kid, kids, boy, boys, girl, girls, little one, little brother, little
          sister, young, minor, underage (whole words) in the same sentence as `{{user}}`, "the player" or a second-person
          form (you, your, yours, yourself) in any text of the world file, except a sentence equal to a string of
          config.json "audit": {"minor_exempt": [...]} (a whole sentence that is not about the player; white space is
          collapsed, a fragment exempts nothing). Sentences break after . ! ? plus any closing quote or bracket, not after Mr. Mrs. Ms. Dr. St.
        7 player text and recurrence (standard 2): every story trigger has a `recurrence` (check 5 holds the allowed values),
          and every trigger the player can see (`hiddenFromPlayer` not true) has a `playerBlurb` with visible text; a hidden one needs none
        8 character starting influence: a `startingInfluence` that is present is a whole number from -50 to 100; a character
          without the key passes
        9 lore keywords: a keyword whose regular plural (s, es or ies by the word's ending) occurs in the world's text while no
          keyword of the same entry is that plural; REPORT only. Matching follows the platform: whole words (letters, digits,
          apostrophes, hyphens), case ignored, a Japanese, Chinese or Korean keyword matches anywhere and gets no plural
       10 dailyPlannerDirective under calendarConfig: the platform reads the key at the top level only; REPORT only
      The names check (3) also treats a built-in list of known names (KNOWN_NAMES) as known. A settingSummary of fewer than
      20 words is refused before any check runs (the required-fields refusal, as for an empty one).
      Waivers: config.json "audit": {"waived_checks": [{"check": 4, "reason": "<one full sentence>"}]} lets the owner
      waive a script check that can fail. The reason is required: one full sentence of at least six words ending in a full
      stop. A waived check still runs and lists every line it finds, but prints as WAIVED (its title carries the reason)
      and counts as no failure for this command, build_world.py --check and the release command. A waiver naming a missing,
      report-only (3) or non-script check, naming a check twice, or lacking a good reason is refused. Without the key
      nothing changes.
  python -I scripts/audit_world.py model-read (--world FOLDER [--game G] | --file PATH) --fleet PATH [--role auditor]
                                         [--timeout S] [--config FILE]
      Writes a brief holding the whole world file and the edit-nothing instruction, calls
      `python -I <fleet>/scripts/role_runner.py --role <role>` once (read-only; the call site is this script's call_runner,
      which runs in the folder of the world file), and stores
      the message as <audit folder>/<UTC timestamp>-model.txt opening with the digest of the file that was read.
  python -I scripts/audit_world.py check-model (--world FOLDER [--game G] | --file PATH)
      Applies the model-read pass condition and exits 1 naming each problem.

Model-read pass condition: the newest *-model.txt in the audit folder that carries the digest of the current world file
(none: the read is stale), and every numbered finding in it has a disposition in <audit folder>/dispositions.json, a JSON
object keyed by the finding's quote key with one full sentence (at least six words, ending in a full stop) saying why
the text stands. The quote key is the first text between straight or curly double quotation marks; for a finding that
quotes nothing it is the finding's text up to the first full stop that a space follows, with the spaces at its ends
removed, or the whole text when there is no such full stop. When two or more findings of the report share a quote key,
the value under that key is a JSON object with one sentence per finding under the sub-key "<place>: <text>": the
finding's position among those that share the key, counted from 1 in report order, and the finding's text without its
number, its lines joined by one space. A sentence stored under the key itself then clears none of them. A finding the
file was changed to fix needs no disposition: the change makes the report stale and a fresh read follows.
build_world.py --check runs the script checks (printing, writing no file); the release command's build runs both parts first (its --without-model-read "<reason>"
records a reason in place of the model read).
"""
import argparse, functools, hashlib, json, re, secrets, shutil, subprocess, sys, tempfile, unicodedata
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder from sys.path
BRIEF_TEMPLATE = Path(__file__).resolve().with_name("auditor-brief.md")
PLATFORM_COLOURS_FILE = Path(__file__).resolve().with_name("platform-colours.json")

GENRE_MARKERS = ["[Genre:", "[Genre/Writing style", "[World Info:", "[Instructions:", "[Respond as"]
DEFAULT_PHRASES = ["alternate greeting", "greeting", "the cards", "source card", "this document", "exported verbatim",
                   "as the opening arc", "variant", "the other game", "build step", "rewrite"]
COLOUR = re.compile(r"^text-([a-z]+)-(\d{3})$")
GOOD_SHADES = {"300", "400"}
# the text colour classes the platform's stylesheet defines (source URL and date in the file); any other class renders black
PLATFORM_COLOURS = {f"text-{hue}-{shade}"
                    for hue, shades in json.loads(PLATFORM_COLOURS_FILE.read_text(encoding="utf-8"))["classes"].items()
                    for shade in shades}
# names check 3 never reports, in every world, beside the world's own audit.known_names (the platform's author credit)
KNOWN_NAMES = ["CaptainBetty"]
MIN_SETTING_SUMMARY_WORDS = 20  # the platform's World Builder refuses to start a game on fewer (docs/target-system.md)
DAYS_PER_SEASON = 14
DEFAULT_TRIGGER_DAY_LIMIT_YEARS = 3  # a world that sets no audit.trigger_day_limit_years
TRIGGER_KINDS = ("opening", "world", "quest", "character")
# The platform's story-trigger recurrence field (ainime-games.com script bundle, 2026-10-21): the editor writes "recurrence" as one of
# these and "recurring" as true exactly for "yearly"; "interval" also carries "recurrenceIntervalDays".
RECURRENCES = ("once", "yearly", "seasonal", "weekly", "interval")
# string keys that hold ids, paths or class names rather than prose; the name check skips them
NAME_SKIP_KEYS = {"id", "url", "color", "worldId", "image", "baseImage", "keywords", "expressions", "recurring"}
STOP = set("""a an the and but or if when while as after before of in on at to for with from by is are was were be it its
he she they them his her their this that these those each every some any all no not there here then than so such
i we you your our my me us who what which how why where do does did has have had can could would should will may
might must also only just still even one two three first second again once yet very much more most other another
day night morning afternoon evening""".split())


def time_context_key(segment: str) -> str:
    """The key the platform reads a segment's lighting text under in artStyle.background.time_contexts: the segment name
    lowercased with spaces as underscores (Blood Day -> blood_day). Every other segment-keyed field uses the plain name."""
    return segment.lower().replace(" ", "_")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stamp(now=None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


# --- walking the world file --------------------------------------------------------------------------------------

def walk(node, path="", skip_keys=()):
    """(path, text) for every string in the world file, paths such as characters[Aiden].baseProfile."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in skip_keys:
                continue
            yield from walk(v, f"{path}.{k}" if path else k, skip_keys)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            label = (v.get("name") or v.get("id") or i) if isinstance(v, dict) else i
            yield from walk(v, f"{path}[{label}]", skip_keys)
    elif isinstance(node, str):
        yield path, node


def snippet(text: str, start: int, end: int, width=30) -> str:
    return text[max(0, start - width):end + width].replace("\r", " ").replace("\n", " ").strip()


class Check:
    def __init__(self, number, title, report_only=False):
        self.number, self.title, self.report_only, self.lines = number, title, report_only, []
        self.waiver = None  # the recorded reason, set by apply_waivers

    @property
    def status(self):
        if not self.lines:
            return "PASS"
        if self.report_only:
            return "REPORT"
        return "WAIVED" if self.waiver else "FAIL"

    def render(self):
        return [f"{self.status} {self.number} {self.title}"] + [f"  - {l}" for l in self.lines]


# --- the checks ---------------------------------------------------------------------------------------------

def check_genre(world: dict, strip_texts, patterns) -> Check:
    c = Check(1, "genre lines outside the genre field")
    needles = [(m, True) for m in GENRE_MARKERS] + [(t, False) for t in list(strip_texts) + list(patterns)]
    for path, text in walk(world):
        if path == "genre":
            continue
        low = text.lower()
        for needle, fold in needles:
            if not needle:
                continue
            i = (low.find(needle.lower()) if fold else text.find(needle))
            if i >= 0:
                c.lines.append(f'{path}: "{needle}" in "{snippet(text, i, i + len(needle))}"')
    return c


def phrase_pattern(phrase: str):
    return re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?:s|es)?(?!\w)", re.IGNORECASE)


def check_wording(world: dict, audit: dict) -> Check:
    c = Check(2, "working-document wording")
    exempt = {p.lower() for p in audit.get("exempt_phrases", [])}
    phrases = [p for p in DEFAULT_PHRASES if p.lower() not in exempt] + list(audit.get("phrases", []))
    for path, text in walk(world):
        for phrase in phrases:
            m = phrase_pattern(phrase).search(text)
            if m:
                c.lines.append(f'{path}: "{phrase}" in "{snippet(text, m.start(), m.end())}"')
    return c


NAME = re.compile(r"[A-Z][^\W\d_]*(?:[-'’][^\W\d_]+)*")
SENTENCE_START = set(".!?:;\n\r\"“‘([{*#-—")


def candidate_names(text: str):
    """Capitalised names: a single word not at a sentence start, or a run of two or more capitalised words."""
    tokens = [(m.start(), m.end(), m.group()) for m in NAME.finditer(text)]
    runs, cur = [], []
    for t in tokens:
        if cur and text[cur[-1][1]:t[0]] == " ":
            cur.append(t)
        else:
            if cur:
                runs.append(cur)
            cur = [t]
    if cur:
        runs.append(cur)
    for run in runs:
        words = [w for _, _, w in run]
        start = run[0][0]
        k = start - 1
        while k >= 0 and text[k] == " ":
            k -= 1
        initial = k < 0 or text[k] in SENTENCE_START
        while words and words[0].lower() in STOP:
            words.pop(0)
            initial = False  # what follows a dropped opener ("The Academy") is a name wherever it stands
        while words and words[-1].lower() in STOP:
            words.pop()
        if not words or (len(words) == 1 and (initial or len(words[0]) < 2)):
            continue
        yield start, " ".join(words)


def known_words(world: dict, audit: dict) -> set:
    names = [world.get("worldName", "")]
    for ch in world.get("characters", []):
        names += [ch.get("name", ""), ch.get("lastName", "")]
    for e in world.get("loreEntries", []):
        kw = e.get("keywords", [])
        names += kw if isinstance(kw, list) else [kw]
    names += KNOWN_NAMES + list(audit.get("known_names", []))
    cal = world.get("calendarConfig") or {}
    for key in ("seasons", "daysOfWeek", "daySegments"):
        names += cal.get(key, [])
    out = set()
    for n in names:
        out |= {w.lower().strip("'’") for w in re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", str(n))}
        out |= {w.lower() for w in re.findall(r"[^\W\d_]+", str(n))}
    return out


def check_names(world: dict, audit: dict) -> Check:
    c = Check(3, "names with no matching character, lore keyword or known name (report only)", report_only=True)
    known = known_words(world, audit) | STOP
    seen = {}
    for path, text in walk(world, skip_keys=NAME_SKIP_KEYS):
        for _, name in candidate_names(text):
            base = re.sub(r"['’]s$", "", name)
            parts = [re.sub(r"['’]s$", "", w).lower() for w in base.split()]
            if all(p in known or p.strip("-") in known or any(q in known for q in p.split("-")) for p in parts):
                continue
            seen.setdefault(base, [path, 0])[1] += 1
    c.lines = [f'"{n}" first in {p}, {k} time(s)' for n, (p, k) in sorted(seen.items())]
    return c


def check_colours(world: dict, config: dict = None) -> Check:
    """Every character of the world's whole cast: this game's file and every character card of the config, so a
    world shared by two games cannot give two characters, one in each game, the same colour."""
    c = Check(4, "character colours: 300 to 400 shade, unique across the world's whole cast")
    cast = []  # [name, colour, card id] per character, each character once
    chars = world.get("characters", [])
    if any(isinstance(ch, dict) and ch.get("cardId") is not None for ch in chars):
        # The tracked world file: each character carries the audit-only key `cardId` (written by build_world.py, left out of
        # packages), the id of its config card. The check covers the config's whole cast, and a character takes over the
        # entry of the card its cardId names. Display names are never matched.
        for card in ((config or {}).get("cards") or {}).values():
            if isinstance(card, dict) and card.get("as") == "character" and "color" in card:
                cast.append([card.get("name"), card["color"], card.get("id")])
        configured = len(cast)
        claimed = set()
        for ch in chars:
            cid = ch.get("cardId")
            options = [i for i, e in enumerate(cast[:configured]) if i not in claimed and cid is not None and e[2] == cid]
            if options:
                claimed.add(options[0])
                cast[options[0]][1] = ch.get("color", "")
            else:
                cast.append([ch.get("name"), ch.get("color", ""), None])
    else:
        # A world file with no cardId (a packaged file, or a world with no config): its own characters only.
        cast = [[ch.get("name"), ch.get("color", ""), None] for ch in chars]
    owners = {}
    for name, colour, _ in cast:
        m = COLOUR.match(colour) if isinstance(colour, str) else None
        if not m or m.group(2) not in GOOD_SHADES:
            c.lines.append(f'characters[{name}].color: "{colour}" is not a text-<hue>-300/400 class')
        elif colour not in PLATFORM_COLOURS:
            c.lines.append(f'characters[{name}].color: "{colour}" is not a class the platform stylesheet defines '
                           f"(it would render black); the defined set is in {PLATFORM_COLOURS_FILE.name}")
        owners.setdefault(colour, []).append(name)
    for colour, who in owners.items():
        if len(who) > 1:
            c.lines.append(f'colour "{colour}" is shared by {", ".join(map(str, who))}')
    return c


def is_whole(value) -> bool:
    """A whole number as JSON holds one: an int, and never true or false."""
    return isinstance(value, int) and not isinstance(value, bool)


def check_calendar(world: dict, segments, event_keys: bool = True, limit_years=DEFAULT_TRIGGER_DAY_LIMIT_YEARS) -> Check:
    """`limit_years` is the world's limit of a story event's day in years, as config.json "audit" sets it (any value, so
    an invalid one is reported here); a limit that is not a whole number of 1 or more skips only the upper-limit comparison."""
    c = Check(5, "calendar: 14-day seasons, the declared segments, coupled keys, year fields, trigger days, character-event justifications")
    limit_ok = is_whole(limit_years) and limit_years >= 1

    def trigger_days(year):
        """The setting line and each trigger's day tests; `year` None (no calendar) skips only the upper-limit comparison."""
        if not limit_ok:
            c.lines.append(f"audit.trigger_day_limit_years: {limit_years!r} must be a whole number of 1 or more "
                           "(config.json \"audit\"); the comparison with the upper limit was skipped")
        for t in world.get("storyTriggers", []):
            day = t.get("triggerOnDay")
            where = f'storyTriggers[{t.get("id") or t.get("name")}].triggerOnDay'
            if not is_whole(day):
                c.lines.append(f"{where}: {day!r} is not a whole number")
            elif day < 1:
                c.lines.append(f"{where}: {day!r} is below 1")
            elif limit_ok and year is not None and day > limit_years * year:
                c.lines.append(f"{where}: {day!r} is beyond the world's limit of {limit_years * year} days "
                               f"({limit_years} year{'s' if limit_years != 1 else ''} of {year} days)")

    cal = world.get("calendarConfig")
    if not isinstance(cal, dict):
        c.lines.append("calendarConfig: missing")
        trigger_days(None)
        return c
    declared = list(segments or [])
    if not declared:
        c.lines.append("declared segments: the world declares none (config.json \"segments\" or --segments)")
    if cal.get("daysPerSeason") != DAYS_PER_SEASON:
        c.lines.append(f"calendarConfig.daysPerSeason: {cal.get('daysPerSeason')!r}, expected {DAYS_PER_SEASON}")
    if cal.get("daySegments") != declared:
        c.lines.append(f"calendarConfig.daySegments {cal.get('daySegments')!r} differ from the declared segments {declared}")

    def keyed(path, value, expected=None):
        """The structure must be a non-empty object keyed by exactly the declared segments (or `expected`, their key form)."""
        expected = declared if expected is None else expected
        if not isinstance(value, dict) or not value:
            c.lines.append(f"{path} is {'missing' if value is None else 'empty or not an object'}: it must be keyed by "
                           f"{expected}")
        elif sorted(value) != sorted(expected):
            c.lines.append(f"{path} is keyed by {list(value)}, expected {expected}")
    pools = cal.get("weatherPools")
    if not isinstance(pools, dict) or not pools:
        c.lines.append("calendarConfig.weatherPools: missing or empty, it needs a pool for every season")
        pools = {}
    for season in cal.get("seasons") or []:
        if season not in pools:
            c.lines.append(f"calendarConfig.weatherPools has no pool for the season {season!r}")
    for season, pool in pools.items():
        keyed(f"calendarConfig.weatherPools.{season}", pool)
    keyed("artStyle.background.time_contexts", ((world.get("artStyle") or {}).get("background") or {}).get("time_contexts"),
          [time_context_key(s) for s in declared])  # the platform reads these under the lowercased, underscored name
    keyed("locations", world.get("locations"))
    present = [k for k in ("baseYear", "startingYear") if k in cal]
    for k in present:
        if not is_whole(cal[k]):
            c.lines.append(f"calendarConfig.{k}: {cal[k]!r} is not a whole number")
    if len(present) == 2 and all(is_whole(cal[k]) for k in present) and cal["baseYear"] != cal["startingYear"]:
        c.lines.append(f"calendarConfig.startingYear {cal['startingYear']!r} and calendarConfig.baseYear {cal['baseYear']!r} "
                       "are not equal: the two fields must agree when both are present (a file may carry neither, one, or two equal years)")
    trigger_days(DAYS_PER_SEASON * len(cal.get("seasons") or []))
    for t in world.get("storyTriggers", []):
        who = t.get("id") or t.get("name")
        rec = t.get("recurrence")
        if rec is not None and rec not in RECURRENCES:
            c.lines.append(f'storyTriggers[{who}].recurrence: {rec!r}, the platform accepts one of {list(RECURRENCES)}')
        elif rec is not None and bool(t.get("recurring")) != (rec == "yearly"):
            c.lines.append(f'storyTriggers[{who}]: "recurring" is {t.get("recurring")!r} but "recurrence" is {rec!r}; the '
                           'platform sets "recurring" true exactly for "yearly"')
        days = t.get("recurrenceIntervalDays")
        if rec == "interval" and not (isinstance(days, int) and not isinstance(days, bool) and days > 0):
            c.lines.append(f'storyTriggers[{who}]: recurrence "interval" needs a positive whole "recurrenceIntervalDays"')
        elif rec != "interval" and days is not None:
            c.lines.append(f'storyTriggers[{who}]: "recurrenceIntervalDays" is only for recurrence "interval"')
    for t in (world.get("storyTriggers", []) if event_keys else []):  # the audit-only keys exist on the tracked file, packaging strips them; every event declares what kind it is; a character event also needs a written reason
        who = t.get("id") or t.get("name")
        if t.get("kind") not in TRIGGER_KINDS:
            c.lines.append(f'storyTriggers[{who}].kind: {t.get("kind")!r}, every event declares one of {list(TRIGGER_KINDS)}')
        just = t.get("justification")
        if t.get("kind") == "character" and not (isinstance(just, str) and just.strip()):
            c.lines.append(f'storyTriggers[{who}]: a character event ("kind": "character") '
                           "needs a non-empty \"justification\" saying why it belongs on the calendar")
    return c


def check_starting_influence(world: dict) -> Check:
    """Every character that carries `startingInfluence` holds a whole number from -50 to 100; a character without it passes."""
    c = Check(8, "character starting influence: a whole number from -50 to 100")
    for ch in world.get("characters", []):
        if not isinstance(ch, dict) or "startingInfluence" not in ch:
            continue
        v, where = ch["startingInfluence"], f'characters[{ch.get("name")}].startingInfluence'
        if not is_whole(v):
            c.lines.append(f"{where}: {v!r} is not a whole number")
        elif not -50 <= v <= 100:
            c.lines.append(f"{where}: {v!r} is outside -50 to 100")
    return c


_CJK_NAMES = ("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH", "HIRAGANA", "KATAKANA", "HANGUL",
              "HALFWIDTH KATAKANA", "HALFWIDTH HANGUL")


@functools.lru_cache(maxsize=None)
def _is_cjk_char(ch: str) -> bool:
    """A Japanese, Chinese or Korean character: its Unicode name, read from the running Python's Unicode database (so new
    ideograph blocks count as the database learns them), starts with an ideograph, kana or Hangul name; halfwidth forms included."""
    return unicodedata.name(ch, "").startswith(_CJK_NAMES)


def has_cjk(text: str) -> bool:
    return any(_is_cjk_char(ch) for ch in text)
# A word character: a letter, a decimal digit, an apostrophe (straight or typographic) or a hyphen. Other numeric
# characters (fractions, superscripts) are not word characters.
def _is_word_char(ch: str) -> bool:
    return ch.isalpha() or ch.isdecimal() or ch in "'’-"


def _word_runs(text: str):
    """The (start, end) of every run of word characters in the text."""
    runs, start = [], None
    for i, ch in enumerate(text):
        if _is_word_char(ch):
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(text)))
    return runs


def keyword_matches(keyword: str, text: str) -> bool:
    """The platform's lore keyword rule (platform report, 2026-12): a word is a run of letters, digits, apostrophes (straight
    and typographic) and hyphens; a keyword matches where no word character stands on either side of it, or the text
    ends; case is ignored; a keyword with a Japanese, Chinese or Korean character matches anywhere. No character inside
    the keyword has a special meaning."""
    if not keyword:
        return False
    if has_cjk(keyword):
        return keyword.lower() in text.lower()
    pattern, pos = re.compile(re.escape(keyword), re.IGNORECASE), 0
    while True:
        m = pattern.search(text, pos)
        if m is None:
            return False
        if (m.start() == 0 or not _is_word_char(text[m.start() - 1])) and (m.end() == len(text) or not _is_word_char(text[m.end()])):
            return True
        pos = m.start() + 1   # resume one character after a rejected occurrence's start: it may overlap a valid one


def plural_of(word: str) -> str:
    """The plural of a word's last whitespace-separated word, by its ending: s, x, z, ch, sh take "es"; a consonant and "y"
    become "ies"; every other ending takes "s". Irregular plurals are not formed."""
    low = word.lower()
    if low.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    if len(low) >= 2 and low.endswith("y") and low[-2].isalpha() and low[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def check_lore_keywords(world: dict) -> Check:
    """Report only: a lore keyword whose plural occurs in the world's text while no keyword of the same entry is that plural.
    Every keyword is read as written, every entry is read, and the keyword lists themselves are not part of the text."""
    c = Check(9, "lore keywords whose plural form occurs in the text with no matching keyword (report only)", report_only=True)
    pairs = list(walk(world, skip_keys=("keywords",)))
    for i, entry in enumerate(world.get("loreEntries") or []):
        if not isinstance(entry, dict):
            continue
        kws = entry.get("keywords") or []
        kws = [kws] if isinstance(kws, str) else [k for k in kws if isinstance(k, str)]
        for kw in kws:
            if not kw or has_cjk(kw):
                continue
            runs = _word_runs(kw)
            if not runs:
                continue
            start, end = runs[-1]
            plural = kw[:start] + plural_of(kw[start:end]) + kw[end:]
            if any(re.fullmatch(re.escape(plural), k, re.IGNORECASE) for k in kws):
                continue
            where = next((p for p, t in pairs if keyword_matches(plural, t)), None)
            if where is None:
                continue
            c.lines.append(f'loreEntries[{entry.get("id") or i}].keywords: "{kw}" has no "{plural}" in the entry, and "{plural}" '
                           f"occurs in the text (first in {where})")
    return c


def check_directive_placement(world: dict) -> Check:
    """Report only: the platform reads `dailyPlannerDirective` at the top level; a copy under `calendarConfig` is ignored."""
    c = Check(10, "dailyPlannerDirective under calendarConfig, where the platform ignores it (report only)", report_only=True)
    cal = world.get("calendarConfig")
    if not isinstance(cal, dict) or "dailyPlannerDirective" not in cal:
        return c
    if "dailyPlannerDirective" not in world:
        c.lines.append("calendarConfig.dailyPlannerDirective: the platform reads the key at the top level, and this value is ignored")
    else:
        same = world["dailyPlannerDirective"] == cal["dailyPlannerDirective"]
        c.lines.append("calendarConfig.dailyPlannerDirective: the platform ignores it; the top-level dailyPlannerDirective is in "
                       "force, and the two values are " + ("the same" if same else "different: they differ"))
    return c


def check_player_text(world: dict) -> Check:
    """Standard 2: every story event carries a `recurrence` (check 5 holds the allowed values), and every event the
    player can see (`hiddenFromPlayer` not true) carries a `playerBlurb` with visible text. A hidden event needs none."""
    c = Check(7, "player text and recurrence (standard 2)")
    for t in world.get("storyTriggers", []):
        who = t.get("id") or t.get("name")
        if "recurrence" not in t or t.get("recurrence") is None:
            c.lines.append(f'storyTriggers[{who}].recurrence: missing, every event declares when it comes again')
        blurb = t.get("playerBlurb")
        if t.get("hiddenFromPlayer") is not True and not (isinstance(blurb, str) and any(unicodedata.category(ch)[0] in "LNPS" for ch in blurb)):
            c.lines.append(f'storyTriggers[{who}].playerBlurb: {"missing" if "playerBlurb" not in t else "empty or not text"}, '
                           'an event the player can see needs a public text')
    return c


# --- running and reporting ---------------------------------------------------------------------------------------

def strip_texts(config: dict, game=None) -> list:
    """The strings a remove_text fix takes out of `game`: a fix with no `games` list always counts, and a fix limited
    to some games with `games` counts only when `game` is one of them, because its text legitimately stays in the others."""
    return [f["text"] for f in config.get("fixes", []) if f.get("kind") == "remove_text" and f.get("text") and (not f.get("games") or game in f["games"])]


def read_patterns(path) -> list:
    if not path:
        return []
    return [l.rstrip("\r\n") for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


MINOR_WORDS = re.compile(r"(?<!\w)(?:child|children|kid|kids|boy|boys|girl|girls|little one|little brother|little sister|young|minor|underage)(?!\w)", re.IGNORECASE)
PLAYER_REFERENCE = re.compile(r"\{\{user\}\}|(?<!\w)(?:the player|you|your|yours|yourself)(?!\w)", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"[.!?][\"'”’)\]]*\s+|[\r\n]+")
ABBREVIATION = re.compile(r"(?<!\w)(?:Mr|Mrs|Ms|Dr|St)\.$")


def split_sentences(text: str):
    """Sentences of a text: a break follows . ! or ? (with any closing quote or bracket) and white space, or a line
    break; Mr., Mrs., Ms., Dr. and St. do not end a sentence. A simple heuristic."""
    start = 0
    for m in SENTENCE_BREAK.finditer(text):
        if m.group(0)[0] in ".!?" and ABBREVIATION.search(text[start:m.start() + 1]):
            continue
        yield text[start:m.start() + len(m.group(0).rstrip())]
        start = m.end()
    yield text[start:]


def squash(text: str) -> str:
    return " ".join(text.split())


def check_minor_words(world: dict, audit: dict) -> Check:
    """Standard 11: no minor word in the same sentence as the player. A sentence equal to one of the config's
    "minor_exempt" strings (the whole sentence, compared after trimming and collapsing white space) is skipped; it is
    there for a hit that is not about the player. A fragment or an empty string exempts nothing."""
    c = Check(6, "minor words about the player")
    exempt = {squash(e) for e in audit.get("minor_exempt", []) if squash(e)}
    for path, text in walk(world):
        for sentence in split_sentences(text):
            m = MINOR_WORDS.search(sentence)
            if m and PLAYER_REFERENCE.search(sentence) and squash(sentence) not in exempt:
                c.lines.append(f'{path}: "{m.group(0)}" in "{snippet(sentence, m.start(), m.end(), 60)}"')
    return c


def declared_segments(config: dict, game=None):
    """The day segment names a game declares: its own `segments` in config.json "games", else the world's `segments`."""
    own = ((config.get("games") or {}).get(game) or {}).get("segments") if game else None
    return own if own is not None else config.get("segments")


def script_checks(world: dict, config: dict, segments=None, patterns=(), game=None, event_keys: bool = True) -> list:
    audit = config.get("audit") or {}
    declared = segments if segments is not None else declared_segments(config, game)
    limit_years = audit.get("trigger_day_limit_years", DEFAULT_TRIGGER_DAY_LIMIT_YEARS)  # a present value is kept as it is, so a bad one is reported
    checks = [check_genre(world, strip_texts(config, game), patterns), check_wording(world, audit), check_names(world, audit),
              check_colours(world, config), check_calendar(world, declared, event_keys, limit_years), check_minor_words(world, audit),
              check_player_text(world), check_starting_influence(world), check_lore_keywords(world),
              check_directive_placement(world)]
    return apply_waivers(checks, audit.get("waived_checks", NO_WAIVERS))


NO_WAIVERS = object()  # apply_waivers: the config declares no "waived_checks" key


def apply_waivers(checks, waived=NO_WAIVERS) -> list:
    """Apply config.json "audit": {"waived_checks": [{"check": N, "reason": "<sentence>"}]}. Only a script check that can
    fail may be waived, and the reason must be a full sentence (the disposition rule). A waived check still runs and
    still lists its lines; it reports WAIVED instead of FAIL and its title names the reason. A bad entry is refused."""
    if waived is NO_WAIVERS:  # the key is absent; a present key of any other value is validated below
        return checks
    if not isinstance(waived, list):
        raise SystemExit("config audit.waived_checks must be a list of {\"check\": N, \"reason\": \"...\"} objects")
    if not waived:
        return checks
    by_number = {c.number: c for c in checks}
    problems = []
    seen = set()
    for entry in waived:
        n = entry.get("check") if isinstance(entry, dict) else None
        if not isinstance(entry, dict) or isinstance(n, bool) or not isinstance(n, int):
            problems.append(f"waiver {entry!r} is not an object with an integer \"check\" number")
        elif n not in by_number:
            problems.append(f"waiver of check {n}: no such script check (the model read is not a numbered check and cannot be waived)")
        elif by_number[n].report_only:
            problems.append(f"waiver of check {n}: it is report-only and never fails, so there is nothing to waive")
        elif n in seen:
            problems.append(f"waiver of check {n}: named twice")
        elif not is_disposition(entry.get("reason")):
            problems.append(f"waiver of check {n}: \"reason\" must be one full sentence of at least {MIN_DISPOSITION_WORDS} words ending in a full stop")
        else:
            seen.add(n)
            by_number[n].waiver = entry["reason"].strip()
            by_number[n].title += f" [waived: {by_number[n].waiver}]"
    if problems:
        raise SystemExit("config audit.waived_checks refused:" + chr(10) + "  " + (chr(10) + "  ").join(problems))
    return checks


STAGE_REQUIRED = ("mode", "spriteFraming", "spriteShape")


def require_export_fields(world: dict, label: str, art: dict = None) -> None:
    """Refuse a world file that lacks what the export standard requires: a `settingSummary` of at least
    MIN_SETTING_SUMMARY_WORDS words (every world), and,
    for a full-body world (the art settings' `sprite_type` "full_body", read from `art`), a `stage` block that sets `mode`,
    `spriteFraming` and `spriteShape`. The refusal names the world file (`label`) and every missing field. The older square
    worlds are not asked for a stage block. Both the release command and the `script` command of this tool call it."""
    import fullbody_build
    problems = []
    summary = world.get("settingSummary")
    if not isinstance(summary, str) or not summary.strip():
        problems.append("settingSummary is empty or missing")
    elif len(summary.split()) < MIN_SETTING_SUMMARY_WORDS:
        problems.append(f"settingSummary has {len(summary.split())} words, the platform needs at least {MIN_SETTING_SUMMARY_WORDS}")
    if fullbody_build.is_full_body(art or {}):
        stage = world.get("stage")
        stage = stage if isinstance(stage, dict) else {}
        for key in STAGE_REQUIRED:
            if stage.get(key) in (None, ""):
                problems.append(f"stage.{key} is missing (a full-body world sets stage.mode, stage.spriteFraming and stage.spriteShape)")
    if problems:
        raise SystemExit(f"{label}: the export standard's required fields are incomplete, nothing was packaged:" + chr(10) + "  "
                         + (chr(10) + "  ").join(problems))


def read_art(*world_dirs) -> dict:
    """The art settings of the first folder that holds any ({} when none does): the art view of the shared sprite layout for a
    folder whose config.json holds the `sprite_layout` block, else its art.json (see sprite_layout.read_art)."""
    import sprite_layout
    return sprite_layout.read_art(*world_dirs)


def failures(checks) -> list:
    return [c for c in checks if c.status == "FAIL"]


def render_report(digest: str, label: str, checks) -> str:
    out = [f"world-file-sha256: {digest}", f"file: {label}", ""]
    for c in checks:
        out += c.render()
    bad = failures(checks)
    out += ["", "RESULT: " + ("PASS" if not bad else f"FAIL ({', '.join(f'check {c.number}' for c in bad)})")]
    return "\n".join(out) + "\n"


def write_new(path: Path, text: str, numbered=False) -> Path:
    """A new file, never an overwrite: a name that exists is refused, or with `numbered` takes the next free
    -2, -3 ... suffix."""
    path.parent.mkdir(parents=True, exist_ok=True)
    target, n = path, 1
    while True:
        try:
            with open(target, "x", encoding="utf-8", newline="\n") as f:
                f.write(text)
            return target
        except FileExistsError:
            if not numbered:
                raise SystemExit(f"{target} exists; reports are never overwritten, run again a second later") from None
            n += 1
            target = path.with_name(f"{path.stem}-{n}{path.suffix}")


def script_audit(game_dir: Path, world_bytes: bytes, config: dict, segments=None, patterns=(), now=None, label=None,
                 write=True, game=None):
    """Run the script checks on the world file's bytes; returns (checks, report path or None)."""
    world = json.loads(world_bytes.decode("utf-8"))
    checks = script_checks(world, config, segments, patterns, game)
    path = None
    if write:
        text = render_report(sha256(world_bytes), label or str(game_dir / "world.json"), checks)
        path = write_new(game_dir / "audit" / f"{stamp(now)}-script.txt", text)
    return checks, path


def require_script_audit(game_dir: Path, world_bytes: bytes, config: dict, now=None, label=None, game=None,
                         event_keys: bool = True) -> Path:
    """The packaging gate: refuse naming each failing check (and keep the failing report); on a pass return the
    report, reusing an earlier one that equals this run's text so repeated packaging adds no files."""
    checks = script_checks(json.loads(world_bytes.decode("utf-8")), config, declared_segments(config, game),
                           game=game, event_keys=event_keys)
    text = render_report(sha256(world_bytes), label or str(game_dir / "world.json"), checks)
    bad = failures(checks)
    if not bad:
        audit = game_dir / "audit"
        for earlier in sorted(audit.glob("*-script.txt"), reverse=True) if audit.is_dir() else []:
            if earlier.read_text(encoding="utf-8") == text:
                return earlier
        return write_new(audit / f"{stamp(now)}-script.txt", text, numbered=True)
    path = write_new(game_dir / "audit" / f"{stamp(now)}-script.txt", text, numbered=True)
    detail = "\n".join(f"  check {c.number} {c.title}:\n" + "\n".join(f"    - {l}" for l in c.lines) for c in bad)
    raise SystemExit(f"the script audit failed (report {path}); fix the world, nothing was packaged:\n{detail}")


# --- the model read ----------------------------------------------------------------------------------------------

FINDING = re.compile(r"^\s{0,3}(\d+)[.)]\s+(.*)$")
QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')


def parse_report(text: str):
    """(header digest or None, findings, said_none): a finding is (number, full text, key), the key being its first
    quoted text, else its text up to the first full stop that a space follows."""
    digest = None
    m = re.match(r"world-file-sha256:\s*([0-9a-f]{64})\s*$", text.split("\n", 1)[0])
    if m:
        digest = m.group(1)
    body = text.split("\n\n", 1)[1] if "\n\n" in text else ""
    items, cur = [], None
    for line in body.splitlines():
        f = FINDING.match(line)
        if f:
            cur = [int(f.group(1)), f.group(2)]
            items.append(cur)
        elif cur is not None and line.strip():
            cur[1] += " " + line.strip()
    findings = []
    for n, t in items:
        q = QUOTED.search(t)
        findings.append((n, t, (q.group(1) or q.group(2)) if q else t.split(". ")[0].strip()))
    said_none = any(l.strip().rstrip(".").lower() == "no findings" for l in body.splitlines())
    return digest, findings, said_none


def brief_text(world_text: str) -> str:
    """The brief with the world file between two fence lines whose word is random per call and absent from the file."""
    fence = secrets.token_hex(12)
    while fence in world_text:
        fence = secrets.token_hex(12)
    return BRIEF_TEMPLATE.read_text(encoding="utf-8").replace("{fence}", fence).replace("{world_file}", world_text)


def call_runner(cmd, brief, timeout, cwd=None):
    """One runner call, run in the folder `cwd` (the folder of the world file): the message text, or None when the
    runner did not complete. The runner writes its --out file in a fresh folder outside the world; the caller stores
    the message."""
    tmp = Path(tempfile.mkdtemp(prefix="audit-run-"))
    out = tmp / "message.md"
    try:
        p = subprocess.run(cmd + ["--brief", str(brief), "--out", str(out), "--timeout", str(timeout)], cwd=cwd,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode != 0 or not out.exists():
            return None, f"runner exit {p.returncode}: {(p.stderr or '').strip()[-300:]}"
        return out.read_text(encoding="utf-8"), ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def model_read(game_dir: Path, world_bytes: bytes, fleet, role="auditor", timeout=1800, now=None, runner=None,
               label=None) -> Path:
    """One read-only model run over the whole world file; stores its message as a new timestamped report."""
    runner_py = Path(fleet) / "scripts" / "role_runner.py"
    if not runner_py.is_file():
        raise SystemExit(f"no role runner at {runner_py}; --fleet must be a fleet plugin folder with scripts/role_runner.py")
    runner = runner or functools.partial(call_runner, cwd=game_dir)
    digest = sha256(world_bytes)
    tmp = Path(tempfile.mkdtemp(prefix="audit-"))
    try:
        brief = tmp / "brief.md"
        brief.write_text(brief_text(world_bytes.decode("utf-8")), encoding="utf-8")
        message, problem = runner([sys.executable, "-I", str(runner_py), "--role", role], brief, timeout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if message is None:
        raise SystemExit(f"the model read did not complete: {problem}")
    _, findings, said_none = parse_report("world-file-sha256: " + digest + "\n\n" + message)
    if not findings and not said_none:
        raise SystemExit("the model's message lists no numbered finding and does not say NO FINDINGS; nothing was stored")
    header = f"world-file-sha256: {digest}\nfile: {label or game_dir / 'world.json'}\nrole: {role}\n\n"
    return write_new(game_dir / "audit" / f"{stamp(now)}-model.txt", header + message.strip() + "\n")


MIN_DISPOSITION_WORDS = 6


def is_disposition(value) -> bool:
    """One full sentence giving a reason: at least six words, ending in a full stop. A token such as "ok" is not one."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    return len(text.split()) >= MIN_DISPOSITION_WORDS and text.endswith((".", ".”", ".\""))


def quote_groups(keys) -> dict:
    """{quote key: the positions in the report of the findings that have it}."""
    groups = {}
    for i, key in enumerate(keys):
        groups.setdefault(key, []).append(i)
    return groups


def disposition_keys(findings) -> list:
    """Where dispositions.json holds each finding's sentence: (key, sub-key). The sub-key is None for a finding that
    alone has its quote key, else "<place among the findings with that key, from 1>: <text>"."""
    addresses = [(key, None) for _, _, key in findings]
    for key, places in quote_groups(key for key, _ in addresses).items():
        if len(places) > 1:
            for place, i in enumerate(places, 1):
                addresses[i] = (key, f"{place}: {findings[i][1]}")
    return addresses


def disposition_problem(report: str, n: int, key: str, sub, others, disp: dict):
    """The problem line of one finding, or None when dispositions.json holds its sentence."""
    value = disp.get(key)
    form = f"a disposition is one full sentence of at least {MIN_DISPOSITION_WORDS} words, ending in a full stop"
    if sub is not None:
        if isinstance(value, dict) and is_disposition(value.get(sub)):
            return None
        return (f"{report} finding {n} has no fix and no disposition of its own in dispositions.json: it shares its "
                f"quote with finding {', '.join(map(str, others))}; under the key {json.dumps(key)} put an object, and "
                f"in it the sub-key {json.dumps(sub)} ({form}, saying why the text stands)")
    if is_disposition(value):
        return None
    if isinstance(value, dict):
        return (f'{report} finding {n}: the value under "{key}" is an object, not a sentence; only one finding quotes '
                f"this text, so put its sentence directly under the key ({form})")
    if key not in disp:
        return (f'{report} finding {n} has no fix and no disposition in dispositions.json: "{key}" '
                f"({form}, saying why the text stands)")
    return (f'{report} finding {n}: the disposition of "{key}" is not one full sentence of at least '
            f"{MIN_DISPOSITION_WORDS} words ending in a full stop")


def model_read_problems(game_dir: Path, world_bytes: bytes):
    """(problems, accepted report path or None) for the model-read pass condition."""
    audit = game_dir / "audit"
    reports = sorted(audit.glob("*-model.txt")) if audit.is_dir() else []
    if not reports:
        return [f"no model report in {audit}; run `python -I scripts/audit_world.py model-read` first"], None
    parsed = {r: parse_report(r.read_text(encoding="utf-8")) for r in reports}
    digest_now = sha256(world_bytes)
    matching = [r for r in reports if parsed[r][0] == digest_now]  # a subset package has a read of its own bytes beside the full world's
    if not matching:
        latest = reports[-1]
        return [f"{latest.name} is stale: it read digest {parsed[latest][0]}, the world file is now {digest_now} "
                "(a subset package needs a model read of the subset's own bytes, see the release command's --fleet); "
                "run the model read again"], None
    latest = matching[-1]
    digest, findings, said_none = parsed[latest]
    if not findings and not said_none:
        return [f"{latest.name} lists no numbered finding and does not say NO FINDINGS"], None
    disp_path = audit / "dispositions.json"
    disp = json.loads(disp_path.read_text(encoding="utf-8")) if disp_path.exists() else {}
    problems = []
    addresses = disposition_keys(findings)
    groups = quote_groups(key for key, _ in addresses)
    for i, ((n, _, _), (key, sub)) in enumerate(zip(findings, addresses)):
        others = [] if sub is None else [findings[j][0] for j in groups[key] if j != i]
        line = disposition_problem(latest.name, n, key, sub, others, disp)
        if line:
            problems.append(line)
    return problems, (None if problems else latest)


def require_model_read(game_dir: Path, world_bytes: bytes) -> Path:
    problems, report = model_read_problems(game_dir, world_bytes)
    if problems:
        raise SystemExit("the model-read audit has not passed, nothing was packaged:\n  " + "\n  ".join(problems))
    return report


# --- command line ------------------------------------------------------------------------------------------------

def resolve(a):
    """(game_dir, world file path, config dict, game) for a world folder (--world, with a game) or a --file."""
    if a.file:
        path = Path(a.file).resolve()
        cfg_path = Path(a.config) if a.config else path.with_name("config.json")
        game = a.game
    else:
        wdir = Path(a.world).resolve()
        cfg_path = wdir / "config.json"
        if not cfg_path.is_file():
            sys.exit(f"{cfg_path} does not exist; --world takes a world folder that holds config.json")
        games = list(json.loads(cfg_path.read_text(encoding="utf-8")).get("games") or [])
        game = a.game or (games[0] if len(games) == 1 else sys.exit(f"--game must be one of {games}"))
        if games and game not in games:
            sys.exit(f"--game must be one of {games}")
        import fullbody_build
        path = fullbody_build.game_folder(wdir, game) / "world.json"    # a game name is a folder name: refuse before it is read
    if not path.is_file():
        raise SystemExit(f"{path} does not exist; build it first with the world builder")
    config = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    return path.parent, path, config, game


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("script", "model-read", "check-model"):
        p = sub.add_parser(name)
        p.add_argument("--world", help="a world folder that holds config.json and one folder per game")
        p.add_argument("--game")
        p.add_argument("--file", help="audit this world file instead of FOLDER/<game>/world.json")
        p.add_argument("--config", help="config.json for --file (default: config.json beside the file)")
        if name == "script":
            p.add_argument("--segments", nargs="*", help="the declared segment names (default: config.json \"segments\")")
            p.add_argument("--patterns", help="a file of exact strings to flag, one per line")
        if name == "model-read":
            p.add_argument("--fleet", required=True, help="a fleet plugin folder holding scripts/role_runner.py")
            p.add_argument("--role", default="auditor")
            p.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()
    if bool(a.world) == bool(a.file):
        ap.error("give --world FOLDER or --file PATH, not both")
    game_dir, path, config, game = resolve(a)
    data = path.read_bytes()
    if a.command == "script":
        require_export_fields(json.loads(data.decode("utf-8")), str(path), read_art(*([game_dir, game_dir.parent] if a.file else [game_dir.parent])))  # a standalone --file looks beside the file first, then one level up
        checks, report = script_audit(game_dir, data, config, a.segments, read_patterns(a.patterns), label=str(path), game=game)
        print(report.read_text(encoding="utf-8"), end="")
        print(f"wrote {report}")
        sys.exit(1 if failures(checks) else 0)
    elif a.command == "model-read":
        print(f"wrote {model_read(game_dir, data, a.fleet, a.role, a.timeout, label=str(path))}")
    else:
        problems, report = model_read_problems(game_dir, data)
        print("\n".join(problems) if problems else f"model read passed: {report.name}")
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
