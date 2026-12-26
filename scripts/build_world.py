"""Build an Ainime world.json draft from a fan setting's SillyTavern character cards and lorebook.

Usage: python -I <plugin>/scripts/build_world.py --world <world folder> [--game <game>] [--check]

Reads <world folder>/config.json, decodes every card named there (a PNG carrying its card JSON base64-encoded in
a `ccv3` or `chara` text chunk) and the lorebook JSON (one file, or a list of files in the source or world folder) from the config, applies the configured
mechanical fixes and nothing else, and writes for each game:

  <world folder>/<game>/world.json         the world draft in the Fields of Mistria export field shapes
  <world folder>/<game>/source-extract.json what the world format has no field for: each card's greetings,
                                            example dialogue, system prompt and creator notes, and the folded
                                            cards' text, for the per-world items that author openings and events
  <world folder>/<game>/build-report.txt    every fix applied and every lorebook setting that has no Ainime
                                            equivalent

A game's hand-authored parts (openings, calendar, story triggers, art style, locations, moods) live in
<world folder>/<game>/authored.json; its top-level keys are laid over the generated draft, so authoring never
edits generated output. Its "extraCharacters" list is appended to the card characters instead. Sprite sets come from <world folder>/art.json once neutrals are locked, or, when config.json holds the
`sprite_layout` block, from the sprite folder in the shared sprite tool's layout (sprite_layout.py: every picture is checked against its
records before it ships, and a world with the block and an art.json is refused).
When art.json has a "locations" block, the `locations` object, the main menu background (the menu location's day
image) and its thumbnail are filled from the block and the images the world's background tool drew; a missing image or
prompt record fails the build naming the location. A world with no block builds as before.
A card entry in config.json may name a "rewrite" file (<world folder>/rewrites/), an approved authored replacement
for that card's text fields ("fields"), named lore entries ("lore") and named entries of that card's embedded
lorebook ("book": {"<entry name>": {"content": "<new text>"}}; an entry with no name and no comment is keyed by its
position counted from 1, "#<n>"); it stands as their source and nothing else changes.
A rewrite file may also carry "appearance": "<one line>", which replaces the character's appearance line (and its sprite
set's) in the games that rewrite applies to; other games keep art.json's `identity`. --check accepts exactly this line.
A card entry may instead name a "file" (<world folder>/cards/<name>.json, resolved against the world folder): a local card,
a JSON Character Card V2 file {"spec": "chara_card_v2", "data": {...}} for an original character that has no source
card, such as a stand-in. Its data is read exactly as a source card's embedded data, so it builds like any card; the
entry's key is only a label (not a source file name). The word-for-word check covers source cards only and skips
local cards by name, since they have no source to compare with.
Any card entry may carry "games": ["<game>", ...] and is then built into those games only; without the key it is in
every game. A listed game that is not in "games", or a game "main" id whose card is not in that game, fails the build.
A fix {"kind": "rebind_user", "game": "<game>", "cards": ["<card key>", ...], "to": "<text>"} rebinds the player
placeholder for one game: in that game only, every literal `{{user}}` in the named cards' text fields (description,
personality, scenario, greetings, example dialogue, system prompt, creator notes) becomes `to`. Other cards, other
games and the lore are untouched; an unknown game or card fails. --check accepts exactly this substitution.
A card folded into a lore entry (`as: fold` with keywords) may name "availableFromDay" (default 1); config.json's
"lore_available_from_day" does the same for source lore entries, keyed by their comment (or by their name when the comment is empty).

A character's future storylines are text files, one per character per game, <world folder>/storylines/<game>/<character id>.txt
(the id of the config card entry). The build writes that text, surrounding whitespace trimmed and with no heading line, into
the character's futureStorySeeds field and adds nothing to the profile; a character with no file gets no such field, and a
file naming no character of its game fails. --check requires the profile to be the card text (with the fixes) alone and
futureStorySeeds to equal the file's text (or to be absent where there is no file). Main or side characters alike may hold storylines.

--check builds in memory, verifies the fixes, the word-for-word rule and the field shapes, runs the script audit
(audit_world.py, printed, no report file) and confirms that the written world.json equals that fresh build; it
writes nothing.
Every path the world's settings store (the source folder, a rewrite, a local card, a sprite manifest, a picture) is read
by one rule: a path that starts with `worlds/<name>/` is read inside the world folder with that prefix dropped, any other
relative path is read inside the world folder, and an absolute path or one that leaves the world folder is refused. The
world folder may sit under any name and in any folder. The builder reads reference-shape.json and fullbody_build.py from
its own folder (the plugin's scripts folder); the audit it runs is audit_world.py there.
Sources are untrusted downloads and are only read; run with python -I.
"""
import argparse, base64, copy, json, re, struct, sys, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder; the sibling modules are found through it
import fullbody_build
import sprite_layout
from fullbody_build import stored_path


def resolve_source_dir(wdir: Path, value: str) -> Path:
    """A source_dir is read inside the world folder: the sources are tracked unchanged in the world's repository, so an
    absolute path or one that leaves the world folder is refused (a `worlds/<name>/` prefix is dropped)."""
    return stored_path(wdir, value, "source_dir")

# The world format's field shapes, taken from the Fields of Mistria export and kept beside the builder.
REFERENCE_SHAPE = Path(__file__).resolve().parent / "reference-shape.json"
EMPTY = {"str": str, "list": list, "dict": dict, "bool": bool, "int": int, "float": float}
MAX_CHUNK = 16 * 1024 * 1024  # a decompressed PNG text chunk larger than this is refused (untrusted input)

# Keys the script derives from the cards and lorebook; an authored overlay may not replace them.
# settingSummary takes authored text only through "settingSummaryAppend", added after the source text.
GENERATED_KEYS = {"characters", "loreEntries", "availableExpressions", "author", "authorCredit", "settingSummary"}

STANDARD_EXPRESSIONS = ["neutral", "happy", "sad", "angry", "annoyed", "surprised", "laughing", "crying",
                        "embarrassed", "nervous", "confident", "flirty", "sleepy_tired", "beaming", "blushing",
                        "emotional", "upset", "wary", "worried_concerned"]


# --- decoding ---------------------------------------------------------------------------------------------------

def inflate(data: bytes) -> bytes:
    d = zlib.decompressobj()
    out = d.decompress(data, MAX_CHUNK)
    if d.unconsumed_tail:
        raise ValueError("compressed text chunk expands past the size limit")
    if not d.eof:
        raise ValueError("compressed text chunk is truncated")
    return out


def png_text_chunks(data: bytes) -> dict:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    pos, out = 8, {}
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"tEXt":
            k, _, v = body.partition(b"\x00")
            out[k.decode("latin-1")] = v.decode("latin-1")
        elif ctype == b"zTXt":
            k, _, rest = body.partition(b"\x00")
            out[k.decode("latin-1")] = inflate(rest[1:]).decode("utf-8")
        elif ctype == b"iTXt":
            k, _, rest = body.partition(b"\x00")
            compressed, rest = rest[0], rest[2:]
            _, _, rest = rest.partition(b"\x00")
            _, _, rest = rest.partition(b"\x00")
            out[k.decode("latin-1")] = (inflate(rest) if compressed else rest).decode("utf-8")
        elif ctype == b"IEND":
            break
    return out


def decode_card(path: Path) -> dict:
    """The card's data block (spec v2/v3 `data`, or the flat v1 fields)."""
    chunks = png_text_chunks(path.read_bytes())
    for key in ("ccv3", "chara"):
        if key in chunks:
            card = json.loads(base64.b64decode(chunks[key]).decode("utf-8"))
            return card.get("data") or card
    raise ValueError(f"{path.name}: no ccv3 or chara chunk")


def is_local(spec: dict) -> bool:
    """A card entry that names its own card file in the world folder instead of a source PNG."""
    return "file" in spec


def load_local_card(world_dir: Path, spec: dict) -> dict:
    """The data block of a local card: a JSON Character Card V2 file inside the world folder."""
    path = stored_path(world_dir, spec["file"], f"local card {spec['file']!r}").resolve()
    if not path.is_file():
        raise SystemExit(f"local card {spec['file']!r} does not exist at {path}")
    card = json.loads(path.read_text(encoding="utf-8"))
    if card.get("spec") != "chara_card_v2" or not isinstance(card.get("data"), dict):
        raise SystemExit(f"local card {spec['file']!r} is not a chara_card_v2 file with a data object")
    return card["data"]


def source_path(wdir: Path, src: Path, value, what: str) -> Path:
    """The file a configured name stands for: a value that starts with `worlds/<name>/` is a path inside the world folder
    (that prefix dropped); any other value is a file name in the source folder."""
    return stored_path(wdir if fullbody_build.has_world_prefix(value) else src, value, what)


def load_cards(world_dir: Path, cfg: dict, src: Path) -> dict:
    """Every configured card's data, keyed by its config key: from the source folder, or from the world folder for a
    local card. One loader for the builder and the tools that read the same cards."""
    return {f: load_local_card(world_dir, s) if is_local(s) else decode_card(source_path(world_dir, src, f, f"card {f!r}")) for f, s in cfg["cards"].items()}


def game_cards(cfg: dict, game_id: str) -> dict:
    """The config's card entries that belong to one game: those without a "games" key, and those listing it. A listed
    game the world does not have fails, naming the card and the game."""
    for file, spec in cfg["cards"].items():
        games = spec.get("games")
        if games is None:
            continue
        if not isinstance(games, list):
            raise SystemExit(f"card {file}: \"games\" must be a list of game names (an empty list means no game)")
        for g in games:
            if g not in cfg["games"]:
                raise SystemExit(f"card {file}: names game {g!r}, which is not a game of this world "
                                 f"(games: {list(cfg['games'])})")
    return {f: s for f, s in cfg["cards"].items() if "games" not in s or game_id in s["games"]}


def lore_name(e: dict) -> str:
    """The name a source lore entry goes by: its comment, or its name when the comment is empty. It derives the
    entry's id and is what every fix, rewrite and availability setting addresses the entry by."""
    return e.get("comment") or e.get("name") or ""


def lore_id_problems(raw_lore: list[dict]) -> list[str]:
    """Problems with the ids the lore entries derive: an empty id, or one id derived by two entries."""
    problems, seen = [], {}
    for e in raw_lore:
        if e.get("disable") or e.get("constant"):
            continue
        lid = f"lore_{slug(lore_name(e))}"
        if lid == "lore_":
            problems.append(f"lore entry {lore_name(e)!r} (uid {e.get('uid')}) derives an empty id")
        seen.setdefault(lid, []).append(lore_name(e))
    for lid, names in seen.items():
        if len(names) > 1 and lid != "lore_":
            problems.append(f"lore entries {names} derive the same id {lid}")
    return problems


def load_lorebook(path: Path) -> list[dict]:
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
    entries = list(entries.values()) if isinstance(entries, dict) else entries
    return sorted(entries, key=lambda e: int(e.get("uid", 0)))


def load_lorebooks(value, src: Path, wdir: Path) -> tuple[list[dict], list[str]]:
    """The entries of the configuration's "lorebook": one file name (a string) or a list of file names. A name that
    starts with `worlds/<name>/` is a path inside the world folder (that prefix dropped), as for an extracted
    embedded-lore file. Any other name is a file name: the single-string form reads it from the source folder only;
    a list name is read from the source folder, else from the world folder, and is refused when both folders hold it.
    The books load in order and their entries concatenate. A title or derived id present in two books fails the build
    naming both books. The report lines name each book and its entry count (none for the single-string form)."""
    if isinstance(value, str):
        return load_lorebook(source_path(wdir, src, value, f"lorebook {value}")), []
    if not isinstance(value, list) or not value or not all(isinstance(n, str) and n for n in value):
        raise SystemExit(f"\"lorebook\" must be a file name or a non-empty list of file names, not {value!r}")
    entries, report, owner = [], [], {}
    for name in value:
        in_world = stored_path(wdir, name, f"lorebook {name}")
        in_src = in_world if fullbody_build.has_world_prefix(name) else stored_path(src, name, f"lorebook {name}")
        if in_src != in_world and in_src.is_file() and in_world.is_file():
            raise SystemExit(f"lorebook {name}: found in both the source folder and the world folder")
        path = in_src if in_src.is_file() else in_world
        if not path.is_file():
            raise SystemExit(f"lorebook {name}: not in the source folder {src} or the world folder {wdir}")
        book = load_lorebook(path)
        for e in book:  # every entry counts, constant and disabled included, and an empty id collides like any other
            lid = f"lore_{slug(lore_name(e))}"
            if lid in owner and owner[lid][0] != name:
                first, title = owner[lid]
                raise SystemExit(f"lore entry {lore_name(e)!r} in {name} derives the id {lid!r}, which {title!r} "
                                 f"in {first} already derives: a title or id may be in one book only")
            owner.setdefault(lid, (name, lore_name(e)))
        entries += book
        report.append(f"lorebook {name}: {len(book)} entries")
    return entries, report


# --- rewrites ---------------------------------------------------------------------------------------------------

APPEARANCE_KEY = "_appearance"  # build-time only: the appearance line a rewrite file sets for its card, never emitted

REWRITE_FIELDS = {"name", "description", "personality", "scenario", "first_mes", "alternate_greetings",
                  "mes_example"}


REWRITE_KEYS = {"card", "fields", "appearance", "lore", "book"}


def apply_one_rewrite(wdir: Path, file: str, rel: str, raw_cards: dict, raw_lore: list[dict], by_comment: dict,
                      report: list[str]) -> None:
    """One rewrite file applied to its card (see apply_rewrites)."""
    rw = json.loads(stored_path(wdir, rel, "rewrite").read_text(encoding="utf-8"))
    if rw.get("card") != file:
        raise SystemExit(f"rewrite {rel} names card {rw.get('card')!r}, not {file!r}")
    stray = set(rw) - REWRITE_KEYS
    if stray:
        raise SystemExit(f"rewrite {rel}: unknown key(s) {sorted(stray)}; allowed: {sorted(REWRITE_KEYS)}")
    if not any(rw.get(k) for k in ("fields", "appearance", "lore", "book")):
        raise SystemExit(f"rewrite {rel}: no operation (fields, appearance, lore or book)")
    unknown = set(rw.get("fields", {})) - REWRITE_FIELDS
    if unknown:
        raise SystemExit(f"rewrite {rel}: fields {sorted(unknown)} may not be rewritten")
    raw_cards[file].update(rw.get("fields", {}))
    if "appearance" in rw:
        if not isinstance(rw["appearance"], str) or not rw["appearance"].strip():
            raise SystemExit(f"rewrite {rel}: \"appearance\" must be a non-empty string")
        raw_cards[file][APPEARANCE_KEY] = rw["appearance"].strip()
    for comment, entry in rw.get("lore", {}).items():
        if comment not in by_comment:
            raise SystemExit(f"rewrite {rel}: no lore entry {comment!r} in the source")
        if not isinstance(entry, dict) or not entry:
            raise SystemExit(f"rewrite {rel}: lore entry {comment!r} must be a non-empty object holding content or key")
        if set(entry) - {"content", "key"}:
            raise SystemExit(f"rewrite {rel}: lore entry {comment!r} may set only content and key")
        by_comment[comment].update(entry)
    entries = (raw_cards[file].get("character_book") or {}).get("entries") or []
    for name, change in rw.get("book", {}).items():
        if re.fullmatch(r"#[0-9]+", name):  # an unnamed entry, by its position counted from 1 in the card's book
            pos = int(name[1:])
            if not 1 <= pos <= len(entries):
                raise SystemExit(f"rewrite {rel}: card {file} has no embedded lorebook entry at position {pos} "
                                 f"(it has {len(entries)})")
            if entries[pos - 1].get("name") or entries[pos - 1].get("comment"):
                raise SystemExit(f"rewrite {rel}: embedded entry at position {pos} of card {file} has a name or a "
                                 "comment; name it instead of using its position")
            hits = [entries[pos - 1]]
        else:
            hits = [e for e in entries if (e.get("name") or e.get("comment") or "") == name]
        if not hits:
            raise SystemExit(f"rewrite {rel}: card {file} has no embedded lorebook entry {name!r}")
        if len(hits) > 1:
            raise SystemExit(f"rewrite {rel}: {len(hits)} embedded entries of card {file} are "
                             f"named {name!r}; the name must match exactly one")
        if not isinstance(change, dict):
            raise SystemExit(f"rewrite {rel}: embedded entry {name!r} must be an object "
                             f"{{\"content\": ...}}, not {type(change).__name__}")
        if set(change) - {"content"}:
            raise SystemExit(f"rewrite {rel}: embedded entry {name!r} may set only content")
        if "content" not in change:
            raise SystemExit(f"rewrite {rel}: embedded entry {name!r} has no content to set")
        if not isinstance(change["content"], str):
            raise SystemExit(f"rewrite {rel}: embedded entry {name!r} content must be a string, "
                             f"not {type(change['content']).__name__}")
        hits[0].update(change)
    report.append(f"rewrite {rel}: card {file} fields {sorted(rw.get('fields', {}))}, "
                  f"lore entries {sorted(rw.get('lore', {}))}"
                  + (f", embedded book entries {sorted(rw['book'])}" if rw.get("book") else "")
                  + (", appearance line" if "appearance" in rw else "")
                  + " replaced by the authored rewrite")


def apply_rewrites(wdir: Path, cfg: dict, raw_cards: dict, raw_lore: list[dict], game_id: str | None = None) -> list[str]:
    """A card whose config entry names a "rewrite" file takes the authored text in that file in place of its source
    text, for the named card fields ("fields"), the named lore entries ("lore") and the named entries of the card's
    own embedded lorebook ("book": {"<name>": {"content": ...}}) only. A book entry is matched by name, or by comment
    when the name is empty; the name must match exactly one entry, and only its content may change. The rewrite then
    stands as that text's source, so every word-for-word check still holds for it and for everything the file does
    not name. Kevin approves each rewrite as an amendment of the world's word-for-word rule (Devrin's genderswap,
    2026-10-17). A card's "rewrite" is one path (every game, applied with game_id None) or an object {"<game>": path},
    which gives each named game its own rewrite, applied when that game is built (game_id set); a game the object does
    not name keeps the card's source text. Wherever a path stands, a list of paths may stand instead: the files are
    applied in order, so a later file's entries win over an earlier file's for the same field or entry."""
    report = []
    by_comment = {lore_name(e): e for e in raw_lore}
    for file, spec in cfg["cards"].items():
        if "rewrite" not in spec:
            continue
        path = spec["rewrite"]
        for where, v in (path.items() if isinstance(path, dict) and path else [("", path)]):
            ok = isinstance(v, str) and v or isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)
            if not ok:
                raise SystemExit(f"card {file}: rewrite{' for ' + repr(where) if where else ''} must be a non-empty path "
                                 f"string or a non-empty list of non-empty path strings (got {v!r})")
        if isinstance(path, dict):
            unknown_games = [g for g in path if g not in cfg["games"]]
            if unknown_games:
                raise SystemExit(f"card {file}: rewrite names game(s) {unknown_games}, not games of this world "
                                 f"(games: {list(cfg['games'])})")
            path = path.get(game_id) if game_id is not None else None
        elif game_id is not None:
            path = None  # a shared rewrite was applied once, before the games were built
        if path is None:
            continue
        for rel in [path] if isinstance(path, str) else path:  # a list of files is applied in order
            apply_one_rewrite(wdir, file, rel, raw_cards, raw_lore, by_comment, report)
    return report


USER_PLACEHOLDER = "{{user}}"
REBIND_FIELDS = ("description", "personality", "scenario", "first_mes", "alternate_greetings", "mes_example",
                 "system_prompt", "creator_notes")


# --- fixes ------------------------------------------------------------------------------------------------------

def book_entry_ships(e: dict) -> bool:
    """Whether a card's embedded lorebook entry (`character_book.entries`) is one the profile ships when the world's
    `card_lore_in_profile` switch is on: enabled and with text. The one test shared by card_profile and the hit count."""
    return not (e.get("enabled") is False or e.get("disable") or not (e.get("content") or "").strip())


def book_cards(cfg: dict, game_id: str | None) -> set:
    """The cards whose embedded entries reach the built game: with the world's `card_lore_in_profile` switch on, the
    cards of this game that the builder turns into a character profile (as "character"; a dropped or folded card's
    book is never read). The one test the hit count uses for "the card's profile ships in this game"."""
    if not cfg.get("card_lore_in_profile"):
        return set()
    members = game_cards(cfg, game_id) if game_id else cfg["cards"]
    return {f for f, spec in members.items() if spec["as"] == "character"}


def fix_card_text(card: dict, fx: dict, game_id: str | None, file: str, book_in_profile: bool = False) -> int:
    """The one model of how a text fix changes a card, shared by the builder and the fidelity check so the
    two cannot drift: replace_word (in the games its "games" list names, every game without one) on description,
    personality, scenario, first_mes and mes_example and on the content of every embedded lorebook entry
    (`character_book.entries`), enabled or not; rebind_user on
    every field in REBIND_FIELDS, for the named game and cards only. Changes the card in place; returns the hits.
    Embedded-entry hits count only when `book_in_profile` is true (this card's book reaches the built game: see book_cards) and the
    entry ships (book_entry_ships), so a fix whose only hits are in text that never reaches the world still stops the build."""
    hit = 0
    if fx["kind"] == "replace_word" and fix_in_game(fx, game_id):
        pat = re.compile(rf"\b{re.escape(fx['from'])}\b")
        for field in ("description", "personality", "scenario", "first_mes", "mes_example"):
            card[field], n = pat.subn(fx["to"], card.get(field) or "")
            hit += n
        for e in (card.get("character_book") or {}).get("entries") or []:
            if isinstance(e.get("content"), str):
                e["content"], n = pat.subn(fx["to"], e["content"])
                if book_in_profile and n and book_entry_ships(e):
                    hit += n
    elif fx["kind"] == "remove_text" and file in fx["cards"] and fix_in_game(fx, game_id):
        for field in ("description", "personality", "scenario", "first_mes", "mes_example"):
            v = card.get(field) or ""
            hit += v.count(fx["text"])
            card[field] = v.replace(fx["text"], "")
    elif fx["kind"] == "rebind_user" and game_id == fx["game"] and file in fx["cards"]:
        for field in REBIND_FIELDS:
            v = card.get(field)
            if isinstance(v, str):
                hit += v.count(USER_PLACEHOLDER)
                card[field] = v.replace(USER_PLACEHOLDER, fx["to"])
            elif isinstance(v, list):
                hit += sum(x.count(USER_PLACEHOLDER) for x in v)
                card[field] = [x.replace(USER_PLACEHOLDER, fx["to"]) for x in v]
    return hit


def fix_in_game(fx: dict, game_id: str | None) -> bool:
    """A fix with a `games` list acts in those games only; without one it acts in every game."""
    if "games" not in fx:
        return True
    check_games_value(fx)
    return game_id in fx["games"]


def check_games_value(fx: dict) -> None:
    """A fix's "games", where present, is a non-empty list of game names; an empty list fails the build naming the fix
    (only an absent key means every game)."""
    g = fx.get("games")
    if not isinstance(g, list) or not g or not all(isinstance(x, str) and x for x in g):
        raise SystemExit(f"fix {fx.get('kind')} {fx.get('from') or fx.get('text') or fx!r}: \"games\" must be a "
                         f"non-empty list of game names, or absent for every game (got {g!r})")


def lore_remove_text(e_name: str, content: str, fx: dict, game_id: str | None = None) -> tuple[str, int]:
    """remove_text on one lore entry's content: the exact string removed when the entry is named in the fix (and the
    fix reaches this game)."""
    if fx["kind"] != "remove_text" or e_name not in fx.get("lore", []) or not fix_in_game(fx, game_id):
        return content, 0
    return content.replace(fx["text"], ""), content.count(fx["text"])


def fix_lore_content(e_name: str, content: str, fx: dict, game_id: str | None = None) -> tuple[str, int]:
    """One configured fix applied to one lore entry's content: the step apply_fixes takes for remove_text and
    replace_word, shared so a check can replay the build's own transformation. Any other fix leaves the text alone."""
    if fx["kind"] == "remove_text":
        return lore_remove_text(e_name, content, fx, game_id)
    if fx["kind"] == "replace_word" and fix_in_game(fx, game_id):
        return re.compile(rf"\b{re.escape(fx['from'])}\b").subn(fx["to"], content)
    return content, 0


def lore_after_fixes(e: dict, fixes: list[dict], game_id: str | None = None) -> str | None:
    """A lore entry's content after the fix list in configuration order, as apply_fixes leaves it; None when a
    drop_lore_entry fix removes the entry."""
    content, name = e["content"], lore_name(e)
    for fx in fixes:
        if fx["kind"] == "drop_lore_entry" and fx["entry"] == name:
            return None
        content, _ = fix_lore_content(name, content, fx, game_id)
    return content


def apply_fixes(cards: dict, lore: list[dict], fixes: list[dict], report: list[str], game_id: str | None = None,
                games=(), book_files=()) -> list[dict]:
    """Each fix is mechanical and named in config.json; anything not named here passes through unchanged.
    `book_files` (see book_cards) names the cards whose embedded lorebook entries reach the built game; a word fix's
    hits in other cards' entries still change the text but do not count (see fix_card_text)."""
    for fx in fixes:
        kind, hit = fx["kind"], 0
        if kind == "rebind_user":
            if fx["game"] not in games:
                raise SystemExit(f"fix rebind_user: game {fx['game']!r} is not a game of this world (games: {list(games)})")
            unknown = [c for c in fx["cards"] if c not in cards]
            if unknown:
                raise SystemExit(f"fix rebind_user: no such card(s) {unknown} in config.json")
            if game_id != fx["game"]:
                continue  # another game's fix: this game keeps {{user}}
            for c in fx["cards"]:
                hit += fix_card_text(cards[c], fx, game_id, c)
        elif kind == "remove_text":
            if not fx.get("text") or not isinstance(fx.get("count"), int) or isinstance(fx.get("count"), bool):
                raise SystemExit(f"fix remove_text needs a non-empty \"text\" and an integer \"count\": {fx}")
            if "games" in fx:
                check_games_value(fx)
            bad_games = [g for g in fx.get("games", []) if g not in games]
            if bad_games:
                raise SystemExit(f"fix remove_text: \"games\" names {bad_games}, not games of this world (games: {list(games)})")
            unknown = [c for c in fx.get("cards", []) if c not in cards]
            names = {lore_name(e) for e in lore}
            unknown += [f"lore entry {n!r}" for n in fx.get("lore", []) if n not in names]
            if unknown:
                raise SystemExit(f"fix remove_text: no such target(s) {unknown} in config.json or the lorebook")
            if not fix_in_game(fx, game_id):
                continue  # another game's fix: this game keeps the text
            per = {}
            for c in fx.get("cards", []):
                per[c] = fix_card_text(cards[c], fx, game_id, c)
            for e in lore:
                e["content"], n = fix_lore_content(lore_name(e), e["content"], fx, game_id)
                if lore_name(e) in fx.get("lore", []):
                    per[f"lore entry {lore_name(e)!r}"] = n
            hit = sum(per.values())
            if hit != fx["count"]:
                shown = ", ".join(f"{t}: {n}" for t, n in per.items())
                raise SystemExit(f"fix remove_text {fx['text']!r}: expected {fx['count']} removal(s), got {hit} ({shown})")
        elif kind == "drop_lore_entry":
            before = len(lore)
            lore = [e for e in lore if lore_name(e) != fx["entry"]]
            hit = before - len(lore)
        elif kind == "remove_lore_keys":
            for e in lore:
                if lore_name(e) == fx["entry"]:
                    gone = [k for k in e["key"] if k in fx["keys"]]
                    e["key"] = [k for k in e["key"] if k not in fx["keys"]]
                    hit += len(gone)
        elif kind == "set_lore_keywords":  # the entry's final Ainime keywords, replacing its source keys
            for e in lore:
                if lore_name(e) == fx["entry"]:
                    if e["key"] != fx["before"]:
                        raise SystemExit(f"fix {fx['entry']}: source keys {e['key']} are not {fx['before']}")
                    e["_keywords"] = fx["after"]
                    hit += 1
        elif kind == "drop_blank_greetings":
            card = cards[fx["card"]]
            before = len(card.get("alternate_greetings") or [])
            card["alternate_greetings"] = [g for g in card.get("alternate_greetings") or [] if g.strip()]
            hit = before - len(card["alternate_greetings"])
        elif kind == "replace_word":
            if "games" in fx:
                check_games_value(fx)
            bad_games = [g for g in fx.get("games", []) if g not in games]
            if bad_games:
                raise SystemExit(f"fix replace_word {fx['from']!r}: \"games\" names {bad_games}, not games of this world "
                                 f"(games: {list(games)})")
            if not fix_in_game(fx, game_id):
                continue  # another game's fix: this game keeps the word
            pat = re.compile(rf"\b{re.escape(fx['from'])}\b")
            for e in lore:
                e["key"] = [pat.sub(fx["to"], k) for k in e["key"]]
                e["keysecondary"] = [pat.sub(fx["to"], k) for k in e.get("keysecondary") or []]
                e["content"], n = fix_lore_content(lore_name(e), e["content"], fx, game_id)
                hit += n + sum(1 for k in e["key"] + e["keysecondary"] if k == fx["to"])
            for file, card in cards.items():
                hit += fix_card_text(card, fx, game_id, file, file in book_files)
        else:
            raise SystemExit(f"unknown fix kind '{kind}'")
        if hit == 0 and kind != "remove_text":
            raise SystemExit(f"fix had no effect, so the config or the source has changed: {fx}")
        report.append(f"fix {kind}: {json.dumps({k: v for k, v in fx.items() if k != 'kind'})} -> {hit} change(s)")
    return lore


# --- mapping ----------------------------------------------------------------------------------------------------

def substitute(text: str, macros: dict, name: str) -> str:
    for macro, value in macros.items():
        text = re.sub(re.escape(macro), value.replace("<name>", name), text, flags=re.IGNORECASE)
    return text


def profile_text(card: dict) -> str:
    """The card's character text word for word: description, then personality and scenario where present, joined
    by blank lines with no labels added."""
    parts = [card.get("description") or "", card.get("personality") or "", card.get("scenario") or ""]
    return "\n\n".join(p.strip() for p in parts if p.strip())


def card_profile(card: dict, cfg: dict, name: str) -> str:
    """The character's baseProfile: the profile text, and with the world's `card_lore_in_profile` switch on, the
    card's own enabled lorebook entries (`character_book.entries`) after it, each content word for word in the
    book's order, separated by blank lines. Macros are substituted over the whole text. Shared by the builder and
    the fidelity check so the two cannot drift."""
    parts = [profile_text(card)]
    if cfg.get("card_lore_in_profile"):
        for e in (card.get("character_book") or {}).get("entries") or []:
            if book_entry_ships(e):
                parts.append(e["content"])
    return substitute("\n\n".join(p for p in parts if p), cfg.get("macros", {}), name)


def lore_keywords(e: dict, report: list[str]) -> list[str]:
    """SillyTavern primary keys, with secondary keys under AND ANY logic (0) carried as Ainime `+` AND pairs."""
    if "_keywords" in e:
        return list(e["_keywords"])
    keys = [k.strip() for k in e["key"] if k.strip()]
    secondary = [k.strip() for k in e.get("keysecondary") or [] if k.strip()]
    if not secondary or not e.get("selective"):
        return keys
    if int(e.get("selectiveLogic", 0)) == 0:
        return [f"{k}+{s}" for k in keys for s in secondary]
    report.append(f"lore '{lore_name(e)}': selective logic {e['selectiveLogic']} has no Ainime equivalent; "
                  f"secondary keys {secondary} dropped")
    return keys


def load_art(wdir: Path, cfg: dict | None = None) -> dict:
    """The world's art settings: the art view of the shared sprite layout when config.json holds the `sprite_layout` block
    (sprite_layout.py; a world with the block and an art.json is refused), else art.json, else an empty setting."""
    layout = sprite_layout.open_world(wdir, cfg)
    if layout is not None:
        return layout.art()
    art_path = wdir / "art.json"
    return json.loads(art_path.read_text(encoding="utf-8")) if art_path.exists() else {"characters": {}}


def sprite_sets(wdir: Path, cid: str, art_char: dict, art: dict | None = None, layout=None) -> list:
    """The default sprite set from the character's expression manifest, with image paths relative to the world
    folder; packaging replaces them with asset references. Empty until the character's neutral is locked. A world
    with the `sprite_layout` block passes its `layout` (sprite_layout.Layout): the sets are read from the sprite
    folder's records, every picture checked before it ships (the identity line of `art_char` is the game's)."""
    if layout is not None:
        return layout.sprite_sets(cid, STANDARD_EXPRESSIONS, art_char.get("identity"))
    mpath = wdir / "art" / "expressions" / cid / "manifest.json"
    if not art_char.get("neutral") or not mpath.exists():
        return []
    m = json.loads(mpath.read_text(encoding="utf-8"))
    if m["neutral"] != art_char["neutral"]:
        raise SystemExit(f"{cid}: the manifest was built from {m['neutral']}, but art.json locks {art_char['neutral']}")
    if set(m["expressions"]) != set(STANDARD_EXPRESSIONS) - {"neutral"}:
        return []  # a sprite set ships only with all 18 expressions accepted
    neutral_file = stored_path(wdir, m["neutral"], f"{cid}: the manifest's neutral")
    shown = {e: fullbody_build.manifest_file(wdir, mpath.parent, v["file"], f"{cid} {e}: the manifest's picture")
             for e, v in m["expressions"].items()}
    for f in [neutral_file] + [p for p, _ in shown.values()]:
        if not f.exists():
            raise SystemExit(f"{cid}: sprite image {f} is missing; regenerate it or restore it before building")
    neutral = neutral_file.relative_to(wdir).as_posix()
    default = {
        "name": "default",
        "description": "",
        "expressions": {"neutral": neutral, **{e: r for e, (_, r) in shown.items()}},
        "appearance": art_char.get("identity", ""),
        "baseImage": neutral,
    }
    if art and art.get("sprite_type") == "full_body":  # the default set is the chest-up bust set (fullbody_build.bust_set); the other framings are version sets
        rolls = {"neutral": m["neutral"], **{e: r for e, (_, r) in shown.items()}}
        return fullbody_build.version_sets(wdir, cid, art, art_char, rolls)   # its first set is the bust default
    return [default]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def world_events(wdir: Path, game_id: str, cfg: dict) -> list | None:
    """The world-level events.json (<world folder>/events.json, a list of story triggers) filtered for one game: an
    event with a "games" list reaches those games only, an event without it reaches every game. The "games" key is
    build-time routing and does not reach the world file. None when the world has no events.json."""
    path = wdir / "events.json"
    if not path.exists():
        return None
    events = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        raise SystemExit(f"{path.name}: must be a JSON list of story trigger objects")
    out = []
    for e in events:
        games = e.get("games")
        if games is not None:
            if not isinstance(games, list):
                raise SystemExit(f"events.json event {e.get('id')!r}: \"games\" must be a list of game names")
            unknown = [g for g in games if g not in cfg["games"]]
            if unknown:
                raise SystemExit(f"events.json event {e.get('id')!r}: names game(s) {unknown}, not games of this world "
                                 f"(games: {list(cfg['games'])})")
        if games is None or game_id in games:
            out.append({k: v for k, v in e.items() if k != "games"})
    return out


def storyline_text(wdir: Path, game_id: str, cid: str) -> str | None:
    """The text of <world folder>/storylines/<game>/<character id>.txt (surrounding whitespace trimmed), which becomes the
    character's futureStorySeeds field; None when there is no file. Shared by the builder and the fidelity check so the
    two cannot drift."""
    path = wdir / "storylines" / game_id / f"{cid}.txt"
    if not path.exists():
        return None
    with path.open(encoding="utf-8", newline="") as fh:          # no translation by the read: the two lines below own it
        text = fh.read()
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise SystemExit(f"{path.relative_to(wdir).as_posix()}: the storylines file is empty; delete it or write the storylines")
    return text


def storyline_orphans(wdir: Path, game_id: str, ids) -> list[str]:
    folder = wdir / "storylines" / game_id
    return sorted(p.stem for p in folder.glob("*.txt") if p.stem not in set(ids)) if folder.is_dir() else []


def build(wdir: Path, game_id: str, cfg: dict, cards: dict, lore: list[dict], report: list[str]) -> tuple[dict, dict]:
    game = cfg["games"][game_id]
    macros = cfg.get("macros", {})
    layout = sprite_layout.open_world(wdir, cfg)
    art = layout.art() if layout is not None else load_art(wdir, cfg)

    setting, lore_entries, extract = [], [], {"characters": {}, "folded": {}}
    for e in lore:
        if e.get("disable"):
            report.append(f"lore '{lore_name(e)}': disabled in the source, left out")
            continue
        content = substitute(e["content"], macros, "")
        if e.get("constant"):
            setting.append(content)
            report.append(f"lore '{lore_name(e)}': constant in the source, placed in settingSummary")
            continue
        lore_entries.append({
            "id": f"lore_{slug(lore_name(e))}",
            "keywords": lore_keywords(e, report),
            "content": content,
            "availableFromDay": cfg.get("lore_available_from_day", {}).get(lore_name(e), 1),
            "enabled": True,
        })

    for cid in art.get("characters") or {}:
        fullbody_build.check_plain_name(cid, "art.json character id")   # a character id is a folder and file name in the art folders
    full_body = bool(art.get("sprite_type") == "full_body")
    if full_body:
        fullbody_build.check_settings(art)   # before any character's readiness is looked at
    characters, sized = [], []  # sized: (name, art entry) of each character with full-body version sets
    in_game = game_cards(cfg, game_id)
    for file, spec in in_game.items():
        card = cards[file]
        if spec["as"] == "drop":
            continue
        if spec["as"] == "fold":
            extract["folded"][file] = {k: card.get(k) for k in ("name", "description", "scenario", "first_mes",
                                                               "alternate_greetings", "system_prompt", "mes_example")}
            text = substitute(profile_text(card), macros, card["name"])
            if spec.get("into") == "setting":
                setting.append(text)
                report.append(f"card {file}: folded into settingSummary")
            else:
                lore_entries.append({"id": f"card_{slug(card['name'])}", "keywords": spec["keywords"],
                                     "content": text, "availableFromDay": spec.get("availableFromDay", 1),
                                     "enabled": True})
                report.append(f"card {file}: folded into a lore entry keyed {spec['keywords']}")
            continue
        cid, name = fullbody_build.check_plain_name(spec["id"], "card id"), spec["name"]
        a = dict(art["characters"].get(cid, {}))
        if card.get(APPEARANCE_KEY):  # this game's rewrite overrides the shared art.json line (sprite set included)
            a["identity"] = card[APPEARANCE_KEY]
        sets = sprite_sets(wdir, cid, a, art, layout)
        if len(sets) > 1:
            sized.append((name, a))
        seeds = storyline_text(wdir, game_id, cid)
        characters.append({
            "name": name,
            "lastName": spec.get("lastName", ""),
            "type": "main" if cid in game["main"] else "side",
            "role": spec["role"],
            "availableFromDay": game.get("availableFromDay", {}).get(cid, 1),
            "appearance": a.get("identity", ""),
            "baseProfile": card_profile(card, cfg, name),
            **({"futureStorySeeds": seeds} if seeds is not None else {}),
            "spriteSets": sets,
            "image": "",
            "color": spec["color"],
            "cardId": cid,  # audit-only: ties this character to its config card for the colour check; packaging strips it
        })
        extract["characters"][cid] = {
            "card": file,
            "first_mes": substitute(card.get("first_mes") or "", macros, name),
            "alternate_greetings": [substitute(g, macros, name) for g in card.get("alternate_greetings") or []],
            "mes_example": substitute(card.get("mes_example") or "", macros, name),
            "system_prompt": card.get("system_prompt") or "",
            "creator_notes": card.get("creator_notes") or "",
        }
    orphans = storyline_orphans(wdir, game_id, [c["id"] for c in in_game.values() if c["as"] == "character"])
    if orphans:
        raise SystemExit(f"{wdir.name}/{game_id}: storylines file(s) {orphans} name no character of this game")
    missing = [m for m in game["main"] if m not in {c["id"] for c in in_game.values() if c["as"] == "character"}]
    if missing:
        raise SystemExit(f"game {game_id}: main characters with no card entry in this game: {missing}")

    stage = None
    if full_body:  # always written: a scale per redrawn character (from the height recorded in art.json), maybe none
        stage = fullbody_build.stage_for(art, sized)
    floor = fullbody_build.stage_floor(cfg)
    stage = fullbody_build.with_floor(stage, floor)   # config.json "stage": {"floor": N}

    draft = {
        "worldName": game["worldName"],
        "worldId": game.get("worldId", slug(game["worldName"])),
        "author": cfg["author"],
        "authorCredit": game.get("authorCredit", cfg.get("authorCredit", "")),
        "settingSummary": "\n\n".join(setting),
        "loreEntries": lore_entries,
        "characters": characters,
        "availableExpressions": STANDARD_EXPRESSIONS,
    }
    if stage is not None:
        draft["stage"] = stage
    for k, t in reference_shape()["top"].items():  # every field this item does not author is an empty slot
        if k not in draft:
            draft[k] = EMPTY[t]()
    authored_keys, inherited = load_authored(wdir, game_id, cfg)
    if authored_keys:
        if inherited:
            report.append(f"authored.json: keys {inherited} inherited from base game "
                          f"{cfg['games'][game_id]['base']!r}; keys {sorted(set(authored_keys) - set(inherited))} set by the game")
        for k, v in authored_keys.items():
            if k == "extraCharacters":  # original characters with no card, such as a stand-in
                draft["characters"] += v
                report.append(f"authored.json: {len(v)} extra character(s) added")
                continue
            if k == "settingSummaryAppend":
                draft["settingSummary"] = (draft["settingSummary"] + "\n\n" + v).strip()
                report.append("authored.json: settingSummaryAppend added after the source setting text")
                continue
            if k in GENERATED_KEYS:
                raise SystemExit(f"authored.json may not replace the source-derived key '{k}'")
            if k == "stage" and floor is not None and not full_body:
                raise SystemExit(f"{wdir.name}/{game_id}: authored.json holds a 'stage' key, but config.json declares the "
                                 f"stage floor, which the generated stage block carries; drop one of the two")
            if k == "stage" and full_body:
                raise SystemExit(f"{wdir.name}/{game_id}: authored.json holds a 'stage' key, but a full-body world's stage is "
                                 f"computed; stage overrides go through art.json fullbody.stage only")
            draft[k] = snake_time_contexts(v) if k == "artStyle" else v
            report.append(f"authored.json: {k} laid over the draft")
    events = world_events(wdir, game_id, cfg)
    if events is not None:
        if "storyTriggers" in authored_keys:
            raise SystemExit(f"{wdir.name}/{game_id}: authored.json holds storyTriggers, but the world has an events.json; "
                             "a world's events live in one place")
        draft["storyTriggers"] = events
        report.append(f"events.json: {len(events)} event(s) for this game read into storyTriggers")
    fill_locations(wdir, art, draft, report)  # after the overlay: the art configuration's block is the source
    return draft, extract


def load_authored(wdir: Path, game_id: str, cfg: dict, _seen: tuple = ()) -> tuple[dict, list[str]]:
    """The game's authored keys: the authored file of the game's "base" game (named in the game's entry in
    config.json, itself possibly based on another) read first, the game's own file laid over it. Returns the
    merged keys and the sorted list of keys the game took from its base without setting them itself."""
    if game_id in _seen:
        raise SystemExit(f"{wdir.name}: base chain loops through game {game_id!r} ({list(_seen)})")
    own_path = wdir / game_id / "authored.json"
    own = json.loads(own_path.read_text(encoding="utf-8")) if own_path.exists() else {}
    base = (cfg["games"].get(game_id) or {}).get("base")
    if base is None:
        return own, []
    if base not in cfg["games"]:
        raise SystemExit(f"{wdir.name}/{game_id}: base names {base!r}, not a game of this world (games: {list(cfg['games'])})")
    inherited, _ = load_authored(wdir, base, cfg, _seen + (game_id,))
    return {**inherited, **own}, sorted(set(inherited) - set(own))


def snake_time_contexts(art_style: dict) -> dict:
    """The artStyle with its background time_contexts keyed the way the platform reads them: each segment name lowercased
    with spaces as underscores (Blood Day -> blood_day). The authored file may key them by the display names."""
    out = copy.deepcopy(art_style)
    contexts = (out.get("background") or {}).get("time_contexts")
    if isinstance(contexts, dict):
        out["background"]["time_contexts"] = {k.lower().replace(" ", "_"): v for k, v in contexts.items()}
    return out


def menu_image_path(folder: Path, name: str) -> Path:
    """The file a locations block's `menu_image` entry names, inside the world folder: an absolute value, a value
    that climbs out with `..` and a value that resolves (symbolic links included) outside the folder are refused."""
    if (not isinstance(name, str) or not name or Path(name).is_absolute() or name.startswith(("/", chr(92)))
            or ":" in name or ".." in name.replace(chr(92), "/").split("/")):
        raise SystemExit(f"main menu image: menu_image {name!r} must be a relative path inside the world folder")
    path = (folder / name).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise SystemExit(f"main menu image: menu_image {name!r} resolves outside the world folder")
    return path


def location_layout(block: dict) -> tuple[dict, str, str]:
    """What a locations block says the world file must hold, with no disk access: the `locations` object (segment ->
    list of name, relative image path, prompt), the main menu background path (the menu location's day image) and the
    thumbnail path. An optional `menu_image` entry of the block names the main menu background file instead (a path
    relative to the world folder, such as an author's key art); without it the menu background is the menu location's
    day image. fill_locations builds from this and the release command checks a built file against it."""
    variants = block["variants"]
    for slug in block["entries"]:
        fullbody_build.check_plain_name(slug, "location entry name")
    for variant in variants:
        fullbody_build.check_plain_name(variant, "location variant name")
    if not block.get("menu_image"):
        fullbody_build.check_plain_name(block["menu_location"], "menu_location")
    if "day" not in variants:
        raise SystemExit("the locations block needs a variant named 'day': the menu background is its day image")
    folder = location_images_folder(block)
    locations = {seg: [] for v in variants.values() for seg in v["segments"]}
    for slug, entry in block["entries"].items():
        for variant, v in variants.items():
            for seg in v["segments"]:
                locations[seg].append({"name": f"{slug}_{seg.lower()}", "url": f"{folder}/{slug}_{variant}.png",
                                       "prompt": entry["description"]})
    if block.get("menu_image"):
        menu_image_path(Path("."), block["menu_image"])  # the lexical refusal; fill_locations resolves it on disk
    menu = block.get("menu_image") or f"{folder}/{block['menu_location']}_day.png"
    return locations, menu, f"{folder}/menu_thumbnail.png"


def location_images_folder(block: dict) -> str:
    """The folder (relative to the world folder) that holds a locations block's pictures: art/locations in an art.json world; the
    sprite folder's backgrounds/ in a world with the sprite_layout block, whose art view names it as `images_folder`."""
    return block.get("images_folder") or "art/locations"


def fill_locations(wdir: Path, art: dict, draft: dict, report: list[str]) -> None:
    """Fill the draft's `locations` object, the main menu background and its thumbnail from the art configuration's
    `locations` block and the images on disk. Each location has a day and a night image
    (art/locations/<slug>_<variant>.png, with <slug>_<variant>.prompt.txt beside it); the block's `variants` map
    names the calendar day segments each variant serves. The result is keyed by day segment, each a list of name,
    relative image path (relative to the world folder; packaging replaces it) and prompt. A missing image or
    prompt record fails the build and names the location. A world with no block is left as it is."""
    block = art.get("locations")
    if not block:
        return
    locations, menu, thumbnail = location_layout(block)
    variants = block["variants"]
    segments = list(locations)
    calendar = (draft.get("calendarConfig") or {}).get("daySegments")
    if calendar is not None and sorted(calendar) != sorted(segments):
        raise SystemExit(f"locations block serves the segments {segments} but the calendar's daySegments are {calendar}")
    folder = wdir
    images = location_images_folder(block)
    rel = lambda slug, variant: f"{images}/{slug}_{variant}.png"
    missing = []
    for slug, entry in block["entries"].items():
        for variant in variants:
            image = folder / rel(slug, variant)
            for need in (image, image.with_suffix(".prompt.txt")):
                if not need.exists():
                    missing.append(f"location '{slug}' ({entry['name']}): {need.relative_to(folder).as_posix()} is missing")
    if block.get("menu_image") and not menu_image_path(folder, menu).is_file():
        missing.append(f"main menu image: {menu} is missing")
    thumb = folder / images / "menu_thumbnail.png"
    if not thumb.exists():
        missing.append(f"main menu thumbnail: {images}/menu_thumbnail.png is missing")
    if missing:
        raise SystemExit("location backgrounds are incomplete; draw them with the world's background tool:"
                         + "\n  " + "\n  ".join(missing))
    draft["locations"] = locations
    draft["mainMenuBackground"] = menu
    draft["mainMenuBackgroundThumbnail"] = thumbnail
    report.append(f"locations: {len(block['entries'])} location(s) x {len(variants)} variant(s) over "
                  f"{len(segments)} day segment(s) from the art configuration")


# --- checks -----------------------------------------------------------------------------------------------------

def verify(draft: dict, cfg: dict, raw_cards: dict, raw_lore: list[dict], game_id: str | None = None,
           wdir: Path | None = None) -> list[str]:
    """Word-for-word rule: every profile and lore text equals its source text with the macros substituted and the
    configured word replacements applied, and nothing else changed."""
    problems = []
    macros = cfg.get("macros", {})
    words = [(re.compile(rf"\b{re.escape(f['from'])}\b"), f["to"]) for f in cfg.get("fixes", [])
             if f["kind"] == "replace_word" and fix_in_game(f, game_id)]

    def fixed(t):
        for pat, to in words:
            t = pat.sub(to, t)
        return t
    def replayed(file, card):  # the source card with the declared text fixes replayed in order, as the builder does
        card = copy.deepcopy(card)
        for fx in cfg.get("fixes", []):
            fix_card_text(card, fx, game_id, file)
        return card
    members = game_cards(cfg, game_id) if game_id else cfg["cards"]
    characters = {f: s for f, s in members.items() if s["as"] == "character"}
    # Local cards are tracked by their config entry, never by display name: a local card and a source card may share
    # a name. build() writes the in-game character entries first, in config order, then any authored extras.
    entries = list(characters.items())
    written_names = [c["name"] for c in draft["characters"]]
    paired = {}  # draft position -> (config key, spec) for entries whose written name matches
    for i, (f, s) in enumerate(entries):
        if i < len(written_names) and written_names[i] == s["name"]:
            paired[i] = (f, s)
    for i, (f, s) in enumerate(entries):
        if i not in paired:
            problems.append(f"character {s['name']} (card {f}): configured as a character but missing from the world file")
    if draft["availableExpressions"] != STANDARD_EXPRESSIONS:
        problems.append("availableExpressions is not the 19-expression Standard tier")
    art = load_art(wdir, cfg) if wdir else None  # read once: the art settings do not change within the loop
    for i, c in enumerate(draft["characters"]):
        if i not in paired:  # an authored extra character, with no card to compare
            continue
        f, spec = paired[i]
        if is_local(spec):  # a local card: no source to compare with
            continue
        src = card_profile(replayed(f, raw_cards[f]), cfg, c["name"])
        if c["baseProfile"] != src:
            problems.append(f"character {c['name']}: profile differs from the card text")
        if wdir and game_id:  # the future-storylines layer: exactly the file's text, or no field where there is no file
            want_seeds = storyline_text(wdir, game_id, spec["id"])
            if c.get("futureStorySeeds") != want_seeds:
                problems.append(f"character {c['name']}: futureStorySeeds (storylines) differ from the storylines file")
        if wdir:  # the appearance line: the rewrite's line where the game's rewrite sets one, else art.json's
            want = raw_cards[f].get(APPEARANCE_KEY) or art["characters"].get(spec["id"], {}).get("identity", "")
            if c["appearance"] != want:
                problems.append(f"character {c['name']}: appearance differs from the rewrite or art.json line")
    problems += lore_id_problems(raw_lore)
    src_lore = {f"lore_{slug(lore_name(e))}": e for e in raw_lore if not (e.get("constant") or e.get("disable"))}
    dropped = {f"lore_{slug(f['entry'])}" for f in cfg.get("fixes", []) if f["kind"] == "drop_lore_entry"}
    removed = {f"lore_{slug(f['entry'])}": set(f["keys"]) for f in cfg.get("fixes", [])
               if f["kind"] == "remove_lore_keys"}
    set_keys = {f"lore_{slug(f['entry'])}": f["after"] for f in cfg.get("fixes", [])
                if f["kind"] == "set_lore_keywords"}
    contributions = []  # the constant entries open the setting summary, in book order, joined by blank lines
    for src in raw_lore:
        if src.get("constant") and not src.get("disable"):
            text = lore_after_fixes(src, cfg.get("fixes", []), game_id)
            if text is not None:  # None: a drop_lore_entry fix removed the entry
                contributions.append((lore_name(src), substitute(text, macros, "")))
    summary, pos, found = draft["settingSummary"], 0, len(problems)
    for i, (name, text) in enumerate(contributions):  # name the first constant whose text or separator is wrong
        end = pos + len(text)
        ok = summary.startswith(text, pos) and (summary.startswith("\n\n", end) or
                                                (i == len(contributions) - 1 and end == len(summary)))
        if not ok:
            problems.append(f"lore {name!r}: constant entry's text differs from the lorebook in settingSummary "
                            "(its text, the blank line after it, or the end of the constant block)")
            break
        pos = end + len("\n\n")
    if len(problems) == found:  # then the whole summary: constants, folded cards, then the authored append, as build() joins them
        parts = [t for _, t in contributions]
        for f, s_ in members.items():
            if s_["as"] == "fold" and s_.get("into") == "setting" and f in raw_cards:
                card = replayed(f, raw_cards[f])
                parts.append(substitute(profile_text(card), macros, card["name"]))
        expected = "\n\n".join(parts)
        if wdir and game_id:
            append = load_authored(wdir, game_id, cfg)[0].get("settingSummaryAppend")
            if append is not None:
                expected = (expected + "\n\n" + append).strip()
        if summary != expected:
            problems.append("settingSummary differs from the constant lore entries, the folded cards and the authored "
                            "append it is built from")
    out = {e["id"]: e for e in draft["loreEntries"]}
    for lid, src in src_lore.items():
        if src.get("constant") or src.get("disable"):
            continue
        if lid in dropped:
            if lid in out:
                problems.append(f"lore {lid}: configured as dropped but present")
            continue
        if lid not in out:
            problems.append(f"lore {lid}: missing from the world file")
            continue
        src_content = src["content"]
        for fx in cfg.get("fixes", []):
            src_content, _ = lore_remove_text(lore_name(src), src_content, fx, game_id)
        if out[lid]["content"] != fixed(substitute(src_content, macros, "")):
            problems.append(f"lore {lid}: content differs from the lorebook")
        keys = out[lid]["keywords"]
        expected = set_keys.get(lid) or [fixed(k) for k in lore_keywords(src, [])
                                         if k.split("+")[0] not in removed.get(lid, set())]
        if keys != expected:
            problems.append(f"lore {lid}: keywords {keys} differ from the lorebook's {expected}")
    return problems


def reference_shape() -> dict:
    if not REFERENCE_SHAPE.exists():
        raise SystemExit(f"the reference field shapes are missing: {REFERENCE_SHAPE}")
    return json.loads(REFERENCE_SHAPE.read_text(encoding="utf-8"))


def shape_report(draft: dict, full_body: bool = False) -> list[str]:
    """Keys present on one side only, and value types, against the reference shapes; and the slots left empty."""
    ref = reference_shape()
    opt = ref["optional"]
    lines = []
    pairs = [("top level", draft, ref["top"], opt["top"])]
    pairs += [(f"character {c['name']}", c, ref["character"], opt["character"]) for c in draft["characters"]]
    pairs += [(f"character {c['name']} sprite set {s.get('name')}", s, ref["spriteSet"], opt["spriteSet"])
              for c in draft["characters"] for s in c.get("spriteSets", []) if isinstance(s, dict)]
    pairs += [(f"lore entry {e['id']}", e, ref["loreEntry"], []) for e in draft["loreEntries"]]
    pairs += [(f"story trigger {t.get('id') or t.get('name')}", t, ref["storyTrigger"], opt["storyTrigger"])
              for t in draft.get("storyTriggers", []) if isinstance(t, dict)]
    scene = (draft.get("artStyle") or {}).get("vnScene")
    if scene is not None:
        pairs.append(("artStyle.vnScene", scene if isinstance(scene, dict) else {}, ref["artStyleVnScene"], ["style_reference"]))
    if full_body and "stage" in ref:       # a full-body draft carries the five settings, with their exact types
        stage = draft.get("stage")
        if not isinstance(stage, dict):
            lines.append("PROBLEM stage: a full-body draft needs a stage object")
        else:
            pairs.append(("stage", stage, ref["stage"], ["floorOffset"]))
    elif isinstance(draft.get("stage"), dict) and "stage" in ref:       # every stage key is optional; unknown ones are problems
        pairs.append(("stage", draft["stage"], ref["stage"], list(ref["stage"])))
    if isinstance(draft.get("stage"), dict) and isinstance(draft["stage"].get("phone"), dict) and "stagePhone" in ref:
        phone = draft["stage"]["phone"]    # the platform's other phone keys (characters, ...) stay accepted: only these are typed
        pairs.append(("stage.phone", {k: v for k, v in phone.items() if k in ref["stagePhone"]}, ref["stagePhone"], list(ref["stagePhone"])))
    for label, a, b, optional in pairs:
        only_ref = sorted(set(b) - set(a) - set(optional))
        only_draft = sorted(set(a) - set(b) - set(optional))
        if only_ref:
            lines.append(f"PROBLEM {label}: keys in the reference only: {only_ref}")
        if only_draft:
            lines.append(f"PROBLEM {label}: keys in the draft only: {only_draft}")
        for k in set(a) & set(b):
            kind = type(a[k]).__name__
            if b[k] == "number":
                if fullbody_build.is_finite_number(a[k]):
                    continue
                lines.append(f"PROBLEM {label}: {k} is not a finite number ({a[k]!r})")
                continue
            if kind != b[k]:
                lines.append(f"PROBLEM {label}: {k} is {type(a[k]).__name__}, the reference has {b[k]}")
    empty = sorted(k for k, v in draft.items() if v in ("", [], {}))
    lines.append(f"empty slots for the per-world items: {', '.join(empty)}")
    return lines


def audit_lines(draft: dict, cfg: dict, game=None, game_dir: Path | None = None) -> tuple[list[str], bool]:
    """The script audit's lines for the draft as it would be written, and whether every check passed. Writes no file,
    so --check stays write-free; the release command and `audit_world.py script` write the reports. `game_dir` is the
    game's folder inside the world folder; it only labels the audit (nothing is written there)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # the scripts folder is trusted even under python -I
    import audit_world
    data = (json.dumps(draft, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    checks, _ = audit_world.script_audit(game_dir or Path("."), data, cfg, write=False, game=game)
    lines = []
    for c in checks:
        shown = c.render()
        if c.report_only and len(shown) > 6:  # the names report can run to hundreds of lines: the full list is in `audit_world.py script`
            shown = shown[:6] + [f"  ... {len(c.lines) - 5} more; `python -I audit_world.py script --world <world folder>` lists them all"]
        lines += shown
    return lines, not audit_world.failures(checks)


def main():
    ap = argparse.ArgumentParser(description="Build an Ainime world draft from a fan setting's cards and lorebook.")
    ap.add_argument("--world", required=True, metavar="FOLDER",
                    help="the world folder (it holds config.json); it may sit under any name and in any folder")
    ap.add_argument("--game", help="build one game (default: every game in the config)")
    ap.add_argument("--check", action="store_true", help="build in memory and compare; write nothing")
    a = ap.parse_args()
    wdir = Path(a.world).resolve()
    if not (wdir / "config.json").is_file():
        raise SystemExit(f"{wdir} holds no config.json: --world names a world folder")
    cfg = json.loads((wdir / "config.json").read_text(encoding="utf-8"))
    # a game name is a folder and file name, and a game's base game is read by name: check every configured game, and
    # --game too, whichever one is built, before any read or write
    for game_id in [*cfg["games"], *([a.game] if a.game else [])]:
        fullbody_build.game_folder(wdir, game_id)
    src = resolve_source_dir(wdir, cfg["source_dir"])
    files = sorted(p.name for p in src.glob("*.png"))
    unconfigured = [f for f in files if f not in cfg["cards"]]
    if unconfigured:
        raise SystemExit(f"cards in the source folder with no config entry: {unconfigured}")
    raw_cards = load_cards(wdir, cfg, src)
    raw_lore, book_report = load_lorebooks(cfg["lorebook"], src, wdir)
    rewritten = book_report + apply_rewrites(wdir, cfg, raw_cards, raw_lore)
    for game_id in ([a.game] if a.game else list(cfg["games"])):
        report = list(rewritten)
        game_cards_raw = json.loads(json.dumps(raw_cards))  # this game's source cards: the shared rewrites, then its own
        game_lore_raw = json.loads(json.dumps(raw_lore))
        report += apply_rewrites(wdir, cfg, game_cards_raw, game_lore_raw, game_id)
        cards = json.loads(json.dumps(game_cards_raw))
        lore = apply_fixes(cards, json.loads(json.dumps(game_lore_raw)), cfg.get("fixes", []), report, game_id, cfg["games"],
                           book_cards(cfg, game_id))
        draft, extract = build(wdir, game_id, cfg, cards, lore, report)
        problems = verify(draft, cfg, game_cards_raw, game_lore_raw, game_id, wdir)
        art_cfg = load_art(wdir, cfg)
        shape = shape_report(draft, full_body=art_cfg.get("sprite_type") == "full_body")
        problems += [l[8:] for l in shape if l.startswith("PROBLEM ")]
        report += [l for l in shape if not l.startswith("PROBLEM ")]
        print(f"{wdir.name}/{game_id}: {len(draft['characters'])} characters "
              f"({sum(c['type'] == 'main' for c in draft['characters'])} main), {len(draft['loreEntries'])} lore entries, "
              f"{len(report)} report lines, {len(problems)} problems")
        for p in problems:
            print("  PROBLEM:", p)
        if problems:
            sys.exit(1)
        if a.check:  # the script audit runs after the verify and shape checks, on the draft just built
            lines, passed = audit_lines(draft, cfg, game_id, wdir / game_id)
            for line in lines:
                print("  audit", line)
            if not passed:
                sys.exit(1)
        if a.check:  # the delivered file must equal a fresh build from the sources
            written = wdir / game_id / "world.json"
            for path, fresh in [(written, draft), (written.with_name("source-extract.json"), extract)]:
                if not path.exists() or json.loads(path.read_text(encoding="utf-8")) != fresh:
                    print(f"  PROBLEM: {path.relative_to(wdir).as_posix()} is missing or differs from a fresh build")
                    sys.exit(1)
            continue
        out = wdir / game_id
        out.mkdir(parents=True, exist_ok=True)
        (out / "world.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "source-extract.json").write_text(json.dumps(extract, indent=2, ensure_ascii=False) + "\n",
                                                 encoding="utf-8")
        (out / "build-report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
