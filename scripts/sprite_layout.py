"""The reader of the shared sprite tool's layout (Quick Worlds move, Part 5).

A world whose config.json holds the block `sprite_layout` keeps its sprite data in the shared sprite tool's layout, and the build,
the audit, the release build and the style collage read it through this module instead of through art.json and the old `art/`
folders. The reader has its own code and imports nothing of the shared tool: the layout in the shared tool's README is the
contract (a sprite folder with world.json, characters/<id>.json, sprites/<id>/<set>/manifest.json and provenance.json,
locations.json and backgrounds/), and two pieces of code read it. It needs the standard `json` and `hashlib` modules only.

The block, in config.json (a world with the block and an art.json is refused; a world without the block is read by the old reader):

    "sprite_layout": {
        "folder": "art",                     the sprite folder, relative to the world folder (required)
        "sprite_type": "full_body",          as art.json's: absent is a square world, which ships the default set only
        "shipped": {"chest": "drawn"},       per type (chest, thigh, ankle): which locked picture ships: "cropped", "drawn", or for
                                             chest also "backdrop". A type left out ships the source the world.json `shipped_sources`
                                             names, else each key's one locked picture of the type; a key with two locked pictures and no setting is refused.
                                             The folder is never a game's folder (the build writes <game>/world.json).
        "set": "fullbody",                   the set the build reads, when a character holds more than one
        "characters": {"<id>": {"shipped": {...}, "set": "..."}},    per-character override of the two settings above
        "fullbody": {"stage": {...}, "framing_names": {...}, "appearance_replacements": {...}}   as art.json's `fullbody` block
    }

What the build gets, in the old reader's terms: the sprite sets (the default chest set, then one version set per other shipped
type, each with the pictures of its shipped source), the look text and each expression's acting text (parsed from the prompt the
provenance entry of each full-body sprite holds), the stage scale (the character record's `scale`), and the location pictures
(locations.json, with the pictures in the sprite folder's `backgrounds/`).

Before any picture ships the reader makes these checks, and a failed one stops the build with a message naming the character, the
key and the fact (a missing or malformed field fails the same way and never as a traceback):
  - the picture's bytes have the hash its provenance record holds;
  - the manifest and the provenance record name the same file for the key;
  - a full-body sprite's normalisation record names the roll the provenance entry names (the last file of its edit chain, else its
    source roll);
  - an expression's record names the locked neutral of its type and source: a full-body expression's normalisation record names the
    neutral's processed record and the digest of its final measure; a drawn expression's inputs name the drawn neutral's sprite with
    its hash. A key in the neutral's kept-neutral map (`kept_from_earlier_neutral`) names exactly the earlier neutral the map names
    (the entry at its position in the neutral's `superseded` list), and any other neutral stops the build;
  - a full-body record's picture size equals the size the set names for the key now (a record carries the size exactly when the set
    names one).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from pathlib import Path

import fullbody_build

BLOCK = "sprite_layout"
BLOCK_KEYS = ("folder", "sprite_type", "shipped", "set", "characters", "fullbody")
CHARACTER_KEYS = ("shipped", "set")
FULLBODY_KEYS = ("stage", "framing_names", "appearance_replacements")
ALL_TYPES = ("full", "chest", "thigh", "ankle")
CUT_TYPES = ("chest", "thigh", "ankle")                  # the sprite types cut from, or drawn beside, the full-body sprite
SOURCES = ("cropped", "drawn", "backdrop")
EVIDENCE_ONLY = "evidence only"                 # a character picture reference's `for` value: an input never sent to a new drawing
KEPT = "kept_from_earlier_neutral"
SCHEMA_VERSION = 2
SIZINGS = ("neutral-factor", "own-height", "fit")
SCALE_RANGE = (0.0, 10.0)                  # a stage scale is above 0 and at most 10 (a figure scale is near 1)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# the world.json `expressions: {"preset": "standard-19"}` list, in the shared tool's hyphenated keys
STANDARD_19 = ("neutral", "happy", "sad", "angry", "annoyed", "surprised", "laughing", "crying", "embarrassed", "nervous", "confident",
               "flirty", "sleepy-tired", "beaming", "blushing", "emotional", "upset", "wary", "worried-concerned")
STAY = re.compile(r" The character stays the same size as in Image \d+, standing on the same ground line\.$")
HASH = re.compile(r"[0-9a-f]{64}")


# --- small checked reads -----------------------------------------------------------------------------------------------------

def _refuse(message: str):
    raise SystemExit(message)


def _read(path: Path, what: str):
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        _refuse(f"{what}: {path} is missing")
    except OSError as e:
        _refuse(f"{what}: {path} cannot be read ({e})")
    try:
        return json.loads(data.decode("utf-8"))
    except UnicodeDecodeError as e:
        _refuse(f"{what}: {path} is not valid UTF-8 text ({e})")
    except ValueError as e:
        _refuse(f"{what}: {path} is not valid JSON ({e})")


def _obj(value, what: str) -> dict:
    if not isinstance(value, dict):
        _refuse(f"{what} must be a JSON object, not {type(value).__name__}")
    return value


def _text(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse(f"{what} must be text, not {value!r}")
    return value


def _hash(value, what: str) -> str:
    if not isinstance(value, str) or not HASH.fullmatch(value):
        _refuse(f"{what} must be 64 lowercase hexadecimal characters (sha256), not {value!r}")
    return value


def _rel(value, what: str) -> str:
    """A path a record stores: relative, no drive, no `..` part; returned as a posix path ("." for the folder itself)."""
    text = _text(value, what).replace(chr(92), "/")
    if text.startswith("/") or re.match(r"[A-Za-z]:", text):
        _refuse(f"{what}: {value!r} is an absolute path; a record names paths relative to its folder")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if ".." in parts:
        _refuse(f"{what}: {value!r} leaves its folder (outside it)")
    return "/".join(parts) or "."


def _rgb(v) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in v)


def _picture_path(value, what: str) -> str:
    """A stored path that names a picture file: `_rel`, and the folder itself, an embedded NUL and a drive-qualified result (after a
    leading `./` is dropped) are refused."""
    if isinstance(value, str) and chr(0) in value:
        _refuse(f"{what}: {value!r} contains a NUL character")
    text = _rel(value, what)
    if text == "." or re.match(r"[A-Za-z]:", text):
        _refuse(f"{what}: {value!r} does not name a picture file")
    return text


def _scale_number(v, what: str, kind: str = "scale") -> float:
    """A scale or size value: a finite number above 0 and at most 10; an overflowing or non-finite value is a named refusal."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _refuse(f"{what} must be a number, not {v!r}")
    try:
        f = float(v)
    except OverflowError:
        _refuse(f"{what} is too large to be a {kind}")
    if not (math.isfinite(f) and SCALE_RANGE[0] < f <= SCALE_RANGE[1]):
        _refuse(f"{what} is {v!r}; a {kind} is a finite number above {SCALE_RANGE[0]:g} and at most {SCALE_RANGE[1]:g}")
    return f


def _png_size(path: Path, what: str) -> tuple[int, int]:
    """(width, height) from the PNG header; a file with no PNG header is a refusal."""
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b"IHDR":
        _refuse(f"{what}: {path.name} has no PNG header, so its size cannot be read")
    return struct.unpack(">II", head[16:24])


def _drawn_size(path: Path, what: str) -> tuple[int, int]:
    """(width, height) of a drawn picture, read from its real format, whatever its file is named: a PNG from its header, a JPEG from
    its first frame header (an SOF marker), reached by walking the JPEG's segments by their lengths, with no fixed read limit and
    reading only what is needed. Any other format, a header that ends early or a zero size is a refusal; nothing is re-encoded."""
    def bad(why: str):
        _refuse(f"{what}: {path.name} {why}, so its size cannot be read")
    with open(path, "rb") as fh:
        head = fh.read(24)
        if head[:8] == PNG_SIGNATURE:
            if len(head) < 24 or head[12:16] != b"IHDR":
                bad("has a damaged PNG header")
            size = struct.unpack(">II", head[16:24])
        elif head[:2] == b"\xff\xd8":
            size = None
            pos = 2
            while size is None:
                fh.seek(pos)
                seg = fh.read(4)
                if len(seg) < 2:
                    bad("ends before a JPEG frame header")
                if seg[0] != 0xFF:
                    bad("has a damaged JPEG header (a marker is missing)")
                marker = seg[1]
                if marker == 0xFF:                                # fill byte before a marker
                    pos += 1
                    continue
                if marker == 0x01 or 0xD0 <= marker <= 0xD7:     # markers with no length
                    pos += 2
                    continue
                if marker in (0xD9, 0xDA):                        # end of image or start of scan before any frame header
                    bad("has no JPEG frame header before its image data")
                if len(seg) < 4:
                    bad("ends inside a JPEG segment header")
                length = struct.unpack(">H", seg[2:4])[0]
                if length < 2:
                    bad("has a damaged JPEG header (a segment length is wrong)")
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    fh.seek(pos + 5)
                    dims = fh.read(4)
                    if len(dims) < 4 or length < 8:
                        bad("has a damaged JPEG frame header")
                    height, width = struct.unpack(">HH", dims)
                    size = (width, height)
                else:
                    pos += 2 + length                             # the next segment follows this one's payload
        else:
            bad("is neither a PNG nor a JPEG picture")
    if min(size) < 1:
        bad("has a zero size in its header")
    return size


def _same(a, b) -> bool:
    """Two stored paths of one folder, compared as normalised posix text."""
    return isinstance(a, str) and isinstance(b, str) and _rel(a, "path") == _rel(b, "path")


def _join(base: str, name: str) -> str:
    return name if base == "." else f"{base}/{name}"


def measure_digest(final: dict) -> str:
    """The digest a normalisation record keeps of a neutral's final measure (the layout's documented rule: sha256 of the sorted JSON)."""
    return hashlib.sha256(json.dumps(final, sort_keys=True).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --- the block ---------------------------------------------------------------------------------------------------------------

def check_block(block) -> dict:
    """The config.json block, checked: known keys only, a folder, and per-type settings that name a known source."""
    block = _obj(block, f"config.json {BLOCK}")
    extra = sorted(set(block) - set(BLOCK_KEYS))
    if extra:
        _refuse(f"config.json {BLOCK} has unknown key(s) {extra}; it holds {list(BLOCK_KEYS)}. The shipped picture of a type is "
                f"`shipped`, which replaces art.json's fullbody.bust_source")
    if "folder" not in block:
        _refuse(f"config.json {BLOCK} needs `folder`, the sprite folder relative to the world folder")
    _rel(block["folder"], f"config.json {BLOCK}.folder")
    if block.get("sprite_type", "full_body") != "full_body":
        _refuse(f"config.json {BLOCK}.sprite_type must be \"full_body\" or left out (a square world), not {block['sprite_type']!r}")
    _check_shipped(block.get("shipped", {}), f"config.json {BLOCK}.shipped")
    if "set" in block:
        _text(block["set"], f"config.json {BLOCK}.set")
    for cid, one in _obj(block.get("characters", {}), f"config.json {BLOCK}.characters").items():
        fullbody_build.check_plain_name(cid, f"config.json {BLOCK}.characters id")
        one = _obj(one, f"config.json {BLOCK}.characters.{cid}")
        extra = sorted(set(one) - set(CHARACTER_KEYS))
        if extra:
            _refuse(f"config.json {BLOCK}.characters.{cid} has unknown key(s) {extra}; it holds {list(CHARACTER_KEYS)}")
        _check_shipped(one.get("shipped", {}), f"config.json {BLOCK}.characters.{cid}.shipped")
        if "set" in one:
            _text(one["set"], f"config.json {BLOCK}.characters.{cid}.set")
    fb = _obj(block.get("fullbody", {}), f"config.json {BLOCK}.fullbody")
    extra = sorted(set(fb) - set(FULLBODY_KEYS))
    if extra:
        _refuse(f"config.json {BLOCK}.fullbody has unknown key(s) {extra}; it holds {list(FULLBODY_KEYS)} (the shipped source of the "
                f"chest set is `{BLOCK}.shipped`, not bust_source)")
    stage = _obj(fb.get("stage", {}), f"config.json {BLOCK}.fullbody.stage")
    bad = sorted(set(stage) - set(fullbody_build.STAGE_OVERRIDE_KEYS))
    if bad:
        _refuse(f"config.json {BLOCK}.fullbody.stage sets {bad}; it may set only {list(fullbody_build.STAGE_OVERRIDE_KEYS)} "
                f"(the character scales are computed from each character's scale record)")
    for key in ("mode", "spriteFraming", "spriteShape", "vnReferenceFraming"):      # the builder's stage keys are text
        if key in stage:
            _text(stage[key], f"config.json {BLOCK}.fullbody.stage.{key}")
    if "phone" in stage:
        phone = _obj(stage["phone"], f"config.json {BLOCK}.fullbody.stage.phone")
        for k, v in phone.items():
            _text(v, f"config.json {BLOCK}.fullbody.stage.phone.{k}")
    names = _obj(fb.get("framing_names", {}), f"config.json {BLOCK}.fullbody.framing_names")
    unknown = sorted(set(names) - set(fullbody_build.SHIPPED_FRAMINGS))
    if unknown:
        _refuse(f"config.json {BLOCK}.fullbody.framing_names names {unknown}; the framings are {list(fullbody_build.SHIPPED_FRAMINGS)}")
    return block


def _check_shipped(shipped, what: str) -> None:
    for t, source in _obj(shipped, what).items():
        if t == "full":
            _refuse(f"{what}: `full` has one source, the locked full-body sprite, and takes no setting")
        if t not in CUT_TYPES:
            _refuse(f"{what}: {t!r} is not a type with a choice of source ({list(CUT_TYPES)})")
        if source not in SOURCES:
            _refuse(f"{what}.{t}: {source!r} is not a source ({list(SOURCES)})")
        if source == "backdrop" and t != "chest":
            _refuse(f"{what}.{t}: `backdrop` is a picture of the chest type only")


def open_world(wdir, cfg: dict | None = None):
    """The Layout of a world whose config.json holds the block, or None (the old reader reads it). `cfg` is the parsed config.json
    when the caller has it. A world with the block and an art.json is refused: a world's art settings have one home."""
    wdir = Path(wdir)
    if cfg is None:
        path = wdir / "config.json"
        if not path.is_file():
            return None
        cfg = _read(path, "config.json")
    if not isinstance(cfg, dict) or BLOCK not in cfg:
        return None
    block = check_block(cfg[BLOCK])
    if (wdir / "art.json").exists():
        _refuse(f"{wdir.name}: config.json holds the {BLOCK!r} block and the folder holds an art.json; a world's art settings have "
                f"one home. Remove art.json (its settings moved into the sprite folder and the block) or remove the block")
    games = cfg.get("games")
    return Layout(wdir, block, list(games) if isinstance(games, dict) else [])


def read_art(*world_dirs) -> dict:
    """The art settings of the first folder that holds any ({} when none does): a world with the block gives its art view, any
    other folder its art.json."""
    for folder in world_dirs:
        layout = open_world(folder)
        if layout is not None:
            return layout.art()
        path = Path(folder) / "art.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


def refuse_game_local(world_dir, game_dir) -> None:
    """Refuse a `sprite_layout` block in a config.json beside a game file: for a layout world the block sits in the world folder's
    config.json, so the release, the collage and the picture list read one origin. A game folder with no config.json, or one that
    holds no block, passes, and so does the world folder itself."""
    world_dir, game_dir = Path(world_dir).resolve(), Path(game_dir).resolve()
    if game_dir == world_dir:
        return
    path = game_dir / "config.json"
    if not path.is_file():
        return
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return                                  # the settings reader reports a config.json it cannot read
    if isinstance(cfg, dict) and BLOCK in cfg:
        _refuse(f"{path} holds the {BLOCK!r} block beside the game file: for a world of the shared sprite layout the block (and the "
                f"sprite folder it names) sits in the world folder's config.json {world_dir / 'config.json'}, so every tool reads "
                f"one origin. Move the block and the sprite folder to the world folder")


def _configured_cards(layout: "Layout", game) -> dict | None:
    """{card id: display name} of the character cards the world's config.json configures for one game; None when the game is not
    given or the config.json names no cards or no such game (the association by configured cards is then not available)."""
    if game is None:
        return None
    cfg = _read(layout.wdir / "config.json", "config.json")
    games = cfg.get("games") if isinstance(cfg, dict) else None
    if not (isinstance(cfg, dict) and isinstance(cfg.get("cards"), dict) and isinstance(games, dict) and game in games):
        return None
    import build_world
    return {spec["id"]: spec.get("name") for spec in build_world.game_cards(cfg, game).values()
            if isinstance(spec, dict) and spec.get("as") == "character" and isinstance(spec.get("id"), str)}


def _check_view_shape(world: dict) -> None:
    """The structures the checked view walks, validated by name before any traversal: a damaged field is a refusal naming it."""
    if "characters" not in world:
        _refuse("the world file has no `characters`: it is damaged, or it is not a built game's world.json")
    characters = world["characters"]
    if not isinstance(characters, list) or not all(isinstance(c, dict) for c in characters):
        _refuse("the world file's `characters` must be a list of objects")
    for c in characters:
        if not isinstance(c.get("name"), str):
            _refuse(f"a character of the world file has the `name` {c.get('name')!r}, which is not text")
        if "spriteSets" in c and not isinstance(c["spriteSets"], list):
            _refuse(f"the character {c['name']!r} of the world file has `spriteSets` {c['spriteSets']!r}, which is not a list")
    if "locations" in world:
        held = world["locations"]
        if not isinstance(held, dict) or not all(isinstance(v, list) and all(isinstance(x, dict) for x in v) for v in held.values()):
            _refuse("the world file's `locations` must map each day segment to a list of objects")


def checked_view(origin, world, game=None):
    """The one view of a built world file that the release check, the style collage and the picture list read: a copy of the world
    file in which every sprite set, location and menu picture, and the full-body fact, is what the layout's records give, each
    picture checked as the build checks it. `origin` is the world folder whose config.json holds the block (a block beside a game
    file is refused: see `refuse_game_local`). `game` is the game the world file was built for, which gives the card identities of its
    characters; without it the association by configured cards is not checked. None for a world without the block. The view refuses,
    naming the fact, wherever the layout should supply something and the built document is all there is: it never keeps what the
    document holds in its place. The paths in it are relative to the world folder and are opened as given.
      - `characters` must be present, a list of objects with a text `name`, and a `spriteSets` that is a list when present; a character
        with a string `cardId` gets the sets of that card's character (none when not in the cast); a character with no `cardId` must
        hold no sprite sets, and must not be a game's configured card that lost its id (the cards are those config.json configures for
        the game, matched by their configured name; an authored extra is never matched against the sprite records' names);
      - `locations` must map each day segment to a list of objects; locations, the menu background and its thumbnail come from
        locations.json; a missing locations.json is a refusal where the document holds locations, a menu background or its thumbnail;
        every location picture must be there and a PNG (or the menu_image override there);
      - `stage` is a full-body world's, whatever the draft holds, and absent in a square world."""
    layout = open_world(origin)
    if layout is None:
        return None
    import build_world                      # the builder's list and its location mapping, imported late: it imports this module
    if not isinstance(world, dict):
        _refuse("the world file is not a JSON object")
    _check_view_shape(world)
    configured = _configured_cards(layout, game)
    view = json.loads(json.dumps(world))
    with_id = {c["cardId"] for c in view["characters"] if isinstance(c.get("cardId"), str) and c["cardId"]}
    for c in view["characters"]:
        card = c.get("cardId")
        if isinstance(card, str) and card:
            if c.get("image"):
                _refuse(f"the character {c.get('name')!r} of the world file has the picture {c['image']!r} as its own `image`; the build "
                        f"writes an empty `image` for a card-derived character, so that picture is not one of the sprite folder's")
            c["spriteSets"] = layout.sprite_sets(card, build_world.STANDARD_EXPRESSIONS, c.get("appearance"))
            continue
        who = c["name"]
        if "cardId" in c:
            _refuse(f"the character {who!r} of the world file has the `cardId` {card!r}, which is not a card id, so its sprites cannot "
                    f"be checked against the sprite folder")
        lost = [cid for cid, name in (configured or {}).items() if name == who and cid not in with_id]
        if lost:
            _refuse(f"the character {who!r} of the world file has no card id (`cardId` is missing) although it is the character of the "
                    f"configured card {lost[0]!r}, so its sprites cannot be checked against the sprite folder")
        if c.get("spriteSets"):
            _refuse(f"the character {who!r} of the world file has no `cardId` and carries sprite sets, which no sprite folder record gives")
    block = layout.locations()
    held = world.get("locations") or {}
    holds = (any(v for v in held.values()) or bool(world.get("mainMenuBackground"))
             or bool(world.get("mainMenuBackgroundThumbnail")))
    if block is None:
        if holds:
            _refuse("the world file holds locations, a menu background or its thumbnail, and the sprite folder has no locations.json "
                    "to check them against")
    else:
        try:
            locations, menu, thumbnail = build_world.location_layout(block)
        except SystemExit as e:
            _refuse(f"locations.json: {e}")
        pictures = {u["url"] for entries in locations.values() for u in entries}
        for url in sorted(pictures | {thumbnail}):
            path = layout.wdir / url
            if not path.is_file():
                _refuse(f"the location picture {url} is missing (locations.json names it)")
            _png_size(path, f"the location picture {url}")
        if block.get("menu_image"):
            if not (layout.wdir / menu).is_file():
                _refuse(f"the menu image {menu} (locations.json menu_image) is missing")
        else:
            _png_size(layout.wdir / menu, f"the menu picture {menu}")
        view["locations"], view["mainMenuBackground"], view["mainMenuBackgroundThumbnail"] = locations, menu, thumbnail
    if layout.full_body:
        if not isinstance(view.get("stage"), dict):
            view["stage"] = {}
    else:
        view.pop("stage", None)
    return view


# --- one set -----------------------------------------------------------------------------------------------------------------

class _Set:
    """The records of one character's set: manifest, provenance, and the set's picture sizes."""

    def __init__(self, layout: "Layout", cid: str, name: str, record: dict, folder: Path):
        self.layout, self.cid, self.name, self.folder, self.character = layout, cid, name, folder, record
        self.manifest = _obj(_read(folder / "manifest.json", f"{cid}: the set's manifest.json"), f"{cid}: manifest.json")
        self.prov = _obj(_read(folder / "provenance.json", f"{cid}: the set's provenance.json"), f"{cid}: provenance.json")
        for what, rec in (("manifest.json", self.manifest), ("provenance.json", self.prov)):
            if rec.get("schema_version") != SCHEMA_VERSION:
                _refuse(f"{cid}: {what} has schema_version {rec.get('schema_version')!r}, not {SCHEMA_VERSION}")
            if rec.get("character") != cid or rec.get("set") != name:
                _refuse(f"{cid}: {what} is for the character {rec.get('character')!r} and set {rec.get('set')!r}, not {cid} {name}")
        if self.prov.get("status") != "locked":
            _refuse(f"{cid}: provenance.json has status {self.prov.get('status')!r}, not 'locked'")
        self.keys = _obj(self.manifest.get("keys"), f"{cid}: manifest.json `keys`")
        self.crops = _obj(self.manifest.get("crops", {}), f"{cid}: manifest.json `crops`")
        self.manifest_drawn = _obj(self.manifest.get("drawn", {}), f"{cid}: manifest.json `drawn`")
        self.production = _obj(self.prov.get("production"), f"{cid}: provenance.json `production`")
        self.drawn = _obj(self.prov.get("drawn", {}), f"{cid}: provenance.json `drawn`")
        sizes = _obj(record["sets"][name].get("picture_sizes", {}), f"{cid}: the set's picture_sizes")
        self.sizes = sizes
        self._check_entries()

    def _check_entries(self) -> None:
        """The manifest's `entries` block, which the tool writes and checks on every read, agrees with the `keys`, `crops` and `drawn`
        indexes: the file each says is locked for every key and type. A contradiction is damage to the manifest."""
        cid = self.cid
        entries = self.manifest.get("entries")
        if not isinstance(entries, dict):
            _refuse(f"{cid}: manifest.json has no `entries` block (the layout writes one entry for every key); restore the file")
        for t in CUT_TYPES:
            _obj(self.crops.get(t, {}), f"{cid}: manifest.json crops.{t}")
            _obj(self.manifest_drawn.get(t, {}), f"{cid}: manifest.json drawn.{t}")
        locked = set(self.keys) | {k for t in CUT_TYPES for k in self.crops.get(t, {})} | {k for t in CUT_TYPES for k in self.manifest_drawn.get(t, {})}
        for key in sorted(locked | set(entries)):
            entry = entries.get(key)
            if not isinstance(entry, dict):
                _refuse(f"{cid} {key}: manifest.json entries holds no entry for it, although keys, crops or drawn lock a picture for it")
            for field in ("full", *CUT_TYPES):                # every entry names all four types, an empty one as empty
                if field not in entry:
                    _refuse(f"{cid} {key}: manifest.json entries has no `{field}` field for it (an empty type is recorded as empty)")
            for t in CUT_TYPES:
                if not (isinstance(entry[t], dict) and "cropped" in entry[t] and "drawn" in entry[t]):
                    _refuse(f"{cid} {key}: manifest.json entries.{key}.{t} must hold `cropped` and `drawn` (null when empty)")
            expect = {"full": self.keys.get(key)}
            for t in CUT_TYPES:
                expect[t] = {"cropped": self.crops.get(t, {}).get(key), "drawn": self.manifest_drawn.get(t, {}).get(key)}
            got = {"full": entry.get("full"), **{t: entry.get(t) for t in CUT_TYPES}}
            if got != expect:
                _refuse(f"{cid} {key}: manifest.json entries disagrees with its keys, crops and drawn indexes (entries {got}, indexes "
                        f"{expect}); restore the manifest")

    def nothing_locked(self) -> bool:
        for t, block in self.drawn.items():                  # a per-type container is an object (an empty one is allowed)
            _obj(block, f"{self.cid}: provenance.json drawn.{t}")
        return not (self.keys or self.production
                    or any(self.drawn.values())
                    or any(self.crops.get(t) or self.manifest_drawn.get(t) for t in CUT_TYPES))

    def entry(self, key: str) -> dict:
        if key not in self.production:
            _refuse(f"{self.cid} {key}: the provenance record holds no full-body entry for it")
        return _obj(self.production[key], f"{self.cid} {key}: the provenance entry")

    def drawn_block(self, t: str) -> dict:
        return _obj(self.drawn.get(t, {}), f"{self.cid}: provenance.json drawn.{t}")

    def drawn_entry(self, t: str, key: str) -> dict:
        block = self.drawn_block(t)
        if key not in block:
            _refuse(f"{self.cid} {key}: the provenance record holds no drawn {t} entry for it")
        return _obj(block[key], f"{self.cid} {key}: the drawn {t} provenance entry")

    def locked(self, t: str, source: str) -> set:
        """The keys of a type's source the manifest names a file for."""
        if t == "full":
            return set(self.keys)
        if source == "cropped":
            return set(_obj(self.crops.get(t, {}), f"{self.cid}: manifest.json crops.{t}"))
        if source == "drawn":
            return set(_obj(self.manifest_drawn.get(t, {}), f"{self.cid}: manifest.json drawn.{t}"))
        return {k for k, e in self.production.items() if isinstance(e, dict) and isinstance(e.get("backdrop"), dict)}


class Layout:
    """A world's sprite folder in the shared layout, read for the build."""

    def __init__(self, wdir, block: dict, games=()):
        self.wdir = Path(wdir).resolve()
        self.block = block
        rel = _rel(block["folder"], f"config.json {BLOCK}.folder")
        self.folder = (self.wdir / rel).resolve()
        if not self.folder.is_relative_to(self.wdir):
            _refuse(f"config.json {BLOCK}.folder {block['folder']!r} resolves outside the world folder")
        self.folder_rel = self.folder.relative_to(self.wdir).as_posix()
        for game in games:                       # the build writes <game>/world.json: the sprite folder is never a game folder
            if isinstance(game, str):
                gdir = (self.wdir / game).resolve()
                if self.folder == gdir or gdir in self.folder.parents:
                    _refuse(f"config.json {BLOCK}.folder {block['folder']!r} is, or lies inside, the folder of the game {game!r}; the "
                            f"build writes {game}/world.json and would overwrite the sprite tool's world.json. Name another sprite folder")
        self.world = _obj(_read(self.folder / "world.json", "the sprite folder's world.json"), "world.json")
        if self.world.get("schema_version") != SCHEMA_VERSION:
            _refuse(f"world.json has schema_version {self.world.get('schema_version')!r}, not {SCHEMA_VERSION}")
        self.data_root = self._read_data_root(self.world.get("data_root", "."))
        if "cast" not in self.world:
            _refuse("world.json has no `cast`: it lists the characters the world draws (an empty list when there are none)")
        cast = self.world["cast"]
        if not isinstance(cast, list):
            _refuse("world.json cast must be a list of character ids")
        self.cast = [fullbody_build.check_plain_name(c, "world.json cast entry") for c in cast]
        types = self.world["sprite_types"] if "sprite_types" in self.world else ["full"]
        if not isinstance(types, list) or not all(t in ALL_TYPES for t in types):
            _refuse(f"world.json sprite_types must be a list drawn from {list(ALL_TYPES)}, not {types!r}")
        self.types = list(types)
        for cid in (block.get("characters") or {}):
            if cid not in self.cast:
                _refuse(f"config.json {BLOCK}.characters names {cid!r}, who is not in the sprite folder's cast {self.cast}")
        self.shipped_sources = _obj(self.world.get("shipped_sources", {}), "world.json shipped_sources")
        self._hashes: dict[Path, str] = {}

    # -- plain facts -------------------------------------------------------------------------------------------------------
    @property
    def full_body(self) -> bool:
        return self.block.get("sprite_type") == "full_body"

    @property
    def style_folder(self) -> str:
        """The folder the style collages go to, relative to the world folder."""
        return _join(self.folder_rel, "style")

    def _out(self, path: Path) -> str:
        """A picture's path as the world file stores it: relative to the world folder."""
        try:
            return Path(path).resolve().relative_to(self.wdir).as_posix()
        except ValueError:
            _refuse(f"{path} is outside the world folder {self.wdir}")

    def _sha(self, path: Path) -> str:
        path = Path(path).resolve()
        if path not in self._hashes:
            self._hashes[path] = sha256_file(path)
        return self._hashes[path]

    def _read_data_root(self, value) -> Path:
        """The folder a record's input paths (rolls, inputs, edit-chain files) are read against, named by world.json `data_root` relative to
        the sprite folder. It is any existing folder inside the world folder: the sprite folder, a folder above it, or another folder in the
        world. A provenance `sprite` field is read against the sprite folder and a manifest file name against its set folder, never against
        this root. A record path is refused when it leaves its own base (see `_inside`) or the world folder."""
        text = _text(value, "world.json data_root").replace(chr(92), "/")
        if chr(0) in text:
            _refuse(f"world.json data_root {value!r} contains a NUL character; it names a folder relative to the sprite folder")
        if text.startswith("/") or re.match(r"[A-Za-z]:", text):
            _refuse(f"world.json data_root {value!r} is an absolute or drive-qualified path; it names a folder relative to the sprite folder")
        try:
            root = (self.folder / text).resolve()
        except (ValueError, OSError) as err:
            _refuse(f"world.json data_root {value!r} cannot be resolved as a path ({err}); it names a folder relative to the sprite folder")
        if not root.is_relative_to(self.wdir):
            _refuse(f"world.json data_root {value!r} leaves the world folder {self.wdir}; it may leave the sprite folder but not the world folder")
        try:
            exists = root.is_dir()
        except (ValueError, OSError) as err:
            _refuse(f"world.json data_root {value!r} cannot be inspected as a folder ({err}); it names the folder the record paths are read against")
        if not exists:
            _refuse(f"world.json data_root {value!r} is not an existing folder ({root}); it names the folder the record paths are read against")
        return root

    def _data_rel(self, sprite: str) -> str:
        """A `sprite` field (relative to the sprite folder) as a path relative to the data root, the form a record's input paths take
        (the shared tool's references.relative_paths). A picture outside the data root cannot be expressed that way and is a named refusal,
        as the shared tool's `normalised.relative` refuses it."""
        try:
            return (self.folder / sprite).resolve().relative_to(self.data_root).as_posix()
        except ValueError:
            _refuse(f"the sprite {sprite!r} lies outside the data root {self.data_root}, so the inputs of a picture drawn from it cannot be "
                    f"named relative to the data root; set world.json data_root to a folder that holds it")

    def _inside(self, base: Path, rel: str, what: str) -> Path:
        base = Path(base).resolve()
        path = (base / rel).resolve()
        if not path.is_relative_to(self.wdir):
            _refuse(f"{what}: {rel!r} resolves outside the world folder")
        if not path.is_relative_to(base):
            _refuse(f"{what}: {rel!r} resolves outside its base folder {base}")
        return path

    # -- characters --------------------------------------------------------------------------------------------------------
    def character(self, cid: str) -> dict:
        path = self.folder / "characters" / f"{fullbody_build.check_plain_name(cid, 'character id')}.json"
        rec = _obj(_read(path, f"{cid}: the character record"), f"{cid}: characters/{cid}.json")
        if rec.get("schema_version") != SCHEMA_VERSION:
            _refuse(f"{cid}: characters/{cid}.json has schema_version {rec.get('schema_version')!r}, not {SCHEMA_VERSION}")
        if rec.get("id") != cid:
            _refuse(f"{cid}: {path} holds the character id {rec.get('id')!r}")
        _text(rec.get("identity"), f"{cid}: characters/{cid}.json identity")
        _text(rec.get("name"), f"{cid}: characters/{cid}.json name")
        sets = _obj(rec.get("sets"), f"{cid}: characters/{cid}.json sets")
        for name, one in sets.items():
            _obj(one, f"{cid}: characters/{cid}.json sets.{name}")
        if "scale" in rec:
            scale = _obj(rec["scale"], f"{cid}: characters/{cid}.json scale")
            for k in ("proposed", "corrected"):
                v = scale.get(k)
                if v is not None:
                    _scale_number(v, f"{cid}: characters/{cid}.json scale.{k}")
        return rec

    def _setting(self, cid: str, name: str, default=None):
        one = (self.block.get("characters") or {}).get(cid) or {}
        return one[name] if name in one else self.block.get(name, default)

    def set_name(self, cid: str, rec: dict) -> str:
        sets = rec["sets"]
        named = self._setting(cid, "set")
        if named is not None:
            if named not in sets:
                _refuse(f"{cid}: the config.json block names the set {named!r}, which the character record does not hold ({list(sets)})")
            return named
        if len(sets) != 1:
            _refuse(f"{cid}: the character record holds {len(sets)} sets ({list(sets)}) and the build reads one: name it in config.json "
                    f"({BLOCK}.characters.{cid}.set, or {BLOCK}.set for every character)")
        return next(iter(sets))

    # -- the art view ------------------------------------------------------------------------------------------------------
    def art(self) -> dict:
        """The art settings of the layout in the shape the build's other tools read (art.json's): `sprite_type`, `characters` (the
        identity and scale of each cast member), the `fullbody` block and the `locations` block."""
        characters = {}
        for cid in self.cast:
            rec = self.character(cid)
            one = {"name": rec["name"], "identity": rec["identity"]}
            if "scale" in rec:
                one["scale"] = rec["scale"]
            characters[cid] = one
        out = {"shared_layout": str(self.wdir), "characters": characters, "fullbody": json.loads(json.dumps(self.block.get("fullbody", {})))}
        if self.full_body:
            out["sprite_type"] = "full_body"
        block = self.locations()
        if block is not None:
            out["locations"] = block
        return out

    def locations(self) -> dict | None:
        """locations.json of the sprite folder as the build's locations block, with the folder its pictures are in; None without it."""
        path = self.folder / "locations.json"
        if not path.is_file():
            return None
        block = _obj(_read(path, "locations.json"), "locations.json")
        for key in ("variants", "entries"):
            _obj(block.get(key), f"locations.json {key}")
        for slug, entry in block["entries"].items():
            entry = _obj(entry, f"locations.json entries.{slug}")
            _text(entry.get("name"), f"locations.json entries.{slug}.name")
            _text(entry.get("description"), f"locations.json entries.{slug}.description")
        if "day" not in block["variants"]:
            _refuse("locations.json variants needs a variant named 'day': the menu background is its day picture")
        if "menu_image" in block:                     # a supplied override is validated as given, whatever its value
            _rel(block["menu_image"], "locations.json menu_image")
        if "menu_location" in block or "menu_image" not in block:
            menu = _text(block.get("menu_location"), "locations.json menu_location")
            if menu not in block["entries"]:
                _refuse(f"locations.json menu_location {menu!r} is no entry of `entries` ({list(block['entries'])})")
        for name, variant in block["variants"].items():
            segments = _obj(variant, f"locations.json variants.{name}").get("segments")
            if not (isinstance(segments, list) and segments and all(isinstance(s, str) for s in segments)):
                _refuse(f"locations.json variants.{name} needs `segments`, the day segments the variant serves (a list of names)")
        block = dict(block)
        block["images_folder"] = _join(self.folder_rel, "backgrounds")
        return block

    # -- the sprite sets ---------------------------------------------------------------------------------------------------
    def sprite_sets(self, cid: str, expressions=None, identity: str | None = None) -> list:
        """The sprite sets of one character for the world file: the default chest set and a version set per other shipped type,
        every picture checked before it ships. `expressions` are the world's expression names with underscores (the builder's
        list); `identity` is the identity line the game ships when it rewrites the character's (the record's otherwise). An empty
        list when the character is not in the cast or the set is not complete yet."""
        try:
            return self._sprite_sets(cid, expressions, identity)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError, OSError) as e:
            _refuse(f"{cid}: the sprite folder's records could not be read ({type(e).__name__}: {e}); check the character record, "
                    f"manifest.json and provenance.json of the set")

    def _sprite_sets(self, cid: str, expressions, identity) -> list:
        if cid not in self.cast:
            return []
        if "chest" not in self.types:
            _refuse(f"{cid}: world.json sprite_types {self.types} has no chest type; the default set of a world is its chest set")
        rec = self.character(cid)
        name = self.set_name(cid, rec)
        folder = self.folder / "sprites" / cid / name
        if not (folder / "manifest.json").is_file() and not (folder / "provenance.json").is_file():
            return []                                           # nothing locked yet: the character is not drawn
        names = list(expressions) if expressions is not None else [k.replace("-", "_") for k in STANDARD_19]
        keyed = {e: e.replace("_", "-") for e in names}
        wanted = set(keyed.values())
        if rec["sets"][name].get("variants"):
            _refuse(f"{cid}: the set {name} names variants {rec['sets'][name]['variants']}; the build reads sets without variants")
        s = _Set(self, cid, name, rec, folder)              # a manifest or provenance record missing beside the other is a refusal
        if s.nothing_locked():
            return []                                           # the records exist and hold no locked picture: not drawn yet
        # from here the set holds locked pictures: an incomplete one is damage, never an unfinished set
        chest = self._sources(s, "chest", keyed)
        look_needed = self.full_body or any(src != "drawn" for src in chest.values())
        look = prompts = None
        if look_needed:
            # a full-body lock is needed for every key of a full-body world, and in a square world for the keys whose shipped chest
            # picture is a crop or a backdrop; a drawn chest key needs none
            needed = {e: k for e, k in keyed.items() if self.full_body or chest[k] != "drawn"}
            missing = sorted(set(needed.values()) - set(s.keys))
            if missing:
                _refuse(f"{cid}: the set holds locked pictures but no locked full-body sprite for {missing}; restore the records "
                        f"and pictures (a locked set is complete)")
            for key in needed.values():
                self._check_full(s, key)
            look, prompts = self._look_and_prompts(s, needed)
            look = fullbody_build.apply_replacements({"fullbody": self.block.get("fullbody", {})}, look)
        bust = self._files(s, "chest", chest, keyed)
        drawn_only = all(src == "drawn" for src in chest.values())
        default = {"name": "default", "description": "", "expressions": bust,
                   "appearance": (identity if identity is not None else rec["identity"]) if drawn_only else look,
                   "baseImage": bust["neutral"]}
        if self.full_body:
            default["framing"] = "bust"
        if not drawn_only:
            default["expressionPrompts"] = dict(prompts)
        sets = [default]
        if not self.full_body:
            return sets
        framing_names = {**fullbody_build.DEFAULT_FRAMING_NAMES, **(self.block.get("fullbody", {}).get("framing_names") or {})}
        for framing in fullbody_build.SHIPPED_FRAMINGS:
            if framing not in self.types:
                continue
            sources = {k: "full" for k in keyed.values()} if framing == "full" else self._sources(s, framing, keyed)
            rels = self._files(s, framing, sources, keyed)
            sets.append({"name": f"default--{framing}", "description": "", "expressions": rels, "appearance": look,
                         "baseImage": rels["neutral"], "versionOf": "default", "framing": framing_names[framing],
                         "expressionPrompts": dict(prompts)})
        return sets

    # -- which picture of a type ships ---------------------------------------------------------------------------------------
    def _sources(self, s: _Set, t: str, keyed: dict) -> dict:
        """{key: the source whose picture of type `t` ships for it}: the block's setting (a character's first), else the world.json
        `shipped_sources`, else the key's one locked picture of the type. Two locked pictures for a key with no setting, or none, is a
        refusal naming the key."""
        override = ((self.block.get("characters") or {}).get(s.cid) or {}).get("shipped") or {}
        named = {**(self.block.get("shipped") or {}), **override}.get(t)       # a character's setting wins type by type
        if named is None:
            named = self.shipped_sources.get(t)
            if named not in (None, "cropped", "drawn"):
                _refuse(f"world.json shipped_sources.{t} is {named!r}; it must be 'cropped' or 'drawn'")
        out = {}
        for e in ["neutral"] + [e for e in keyed if e != "neutral"]:
            key = keyed[e]
            if named is not None:
                out[key] = named
                continue
            kinds = ("cropped", "drawn") + (("backdrop",) if t == "chest" else ())
            have = [src for src in kinds if key in s.locked(t, src)]
            if len(have) >= 2:
                _refuse(f"{s.cid} {key}: more than one {t} picture is locked for it ({', '.join(have)}) and the config.json block names "
                        f"none of them: set {BLOCK}.shipped.{t} to one of {list(kinds)}")
            if not have:
                _refuse(f"{s.cid} {key}: no {t} picture is locked for it, although the set holds locked pictures; lock it or leave the "
                        f"{t} type out of world.json sprite_types")
            out[key] = have[0]
        return out

    def _files(self, s: _Set, t: str, sources: dict, keyed: dict) -> dict:
        """{expression: the picture's path in the world folder} of a type's shipped sources, each picture checked."""
        out = {}
        for e in ["neutral"] + [e for e in keyed if e != "neutral"]:
            out[e] = self._out(self._picture(s, keyed[e], t, sources[keyed[e]]))
        return out

    # -- the pre-ship checks -------------------------------------------------------------------------------------------------
    def _picture(self, s: _Set, key: str, t: str, source: str) -> Path:
        """The file of one picture, after its record checks: the manifest and the provenance record name the same file, the file is
        there and has the recorded hash."""
        what = f"{s.cid} {key}"
        if t == "full":
            record, listed, label = s.entry(key), s.keys.get(key), "full-body sprite"
        elif source == "cropped":
            crops = s.entry(key).get("crops")
            if not isinstance(crops, dict):
                _refuse(f"{what}: the provenance entry has no `crops` block, so its {t} crop cannot be checked")
            if not isinstance(crops.get(t), dict):
                no = _obj(s.manifest.get("no_crop", {}), f"{s.cid}: manifest.json no_crop").get(t)
                _refuse(f"{what}: the provenance entry records no {t} crop" + (f" (the manifest marks it as no crop: {no})" if no else ""))
            record, listed, label = crops[t], _obj(s.crops.get(t, {}), f"{s.cid}: manifest.json crops.{t}").get(key), f"{t} crop"
        elif source == "drawn":
            record = s.drawn_entry(t, key)
            listed, label = _obj(s.manifest_drawn.get(t, {}), f"{s.cid}: manifest.json drawn.{t}").get(key), f"drawn {t} picture"
            self._check_drawn_neutral(s, t, key, record)
        else:
            entry = s.entry(key)
            record, listed, label = entry.get("backdrop"), None, "backdrop picture"
            if not isinstance(record, dict):
                _refuse(f"{what}: the config.json block ships the backdrop chest-up picture, and the provenance entry records none")
            self._check_backdrop_colours(s, what, record)
            crop = _obj(entry.get("crops", {}), f"{what}: the entry's crops").get("chest")
            if not isinstance(crop, dict) or record.get("source_file") != crop.get("sprite") or record.get("source_sha256") != crop.get("sha256"):
                _refuse(f"{what}: the backdrop picture names another chest crop than the key's locked one (its source_file and "
                        f"source_sha256 must be the chest crop's sprite and hash)")
            self._picture(s, key, "chest", "cropped")           # the chest crop it was made from is checked as a shipped picture is
        sprite = _rel(record.get("sprite"), f"{what}: the {label}'s provenance sprite")
        digest = _hash(record.get("sha256"), f"{what}: the {label}'s provenance sha256")
        path = self._inside(self.folder, sprite, f"{what}: the {label}")     # a `sprite` field is read against the sprite folder, as the shared tool reads it (lock.py), never the data root
        if t == "full" or source != "backdrop":
            if listed is None:
                _refuse(f"{what}: the manifest names no {label}, while the provenance record names {sprite}")
            named = self._inside(s.folder, _rel(listed, f"{what}: the manifest's {label}"), f"{what}: the manifest's {label}")
            if named != path:
                _refuse(f"{what}: the manifest names {listed} for the {label}, but the provenance record names {sprite}")
        if not path.is_file():
            _refuse(f"{what}: the {label} {sprite} is missing; restore it before building")
        if self._sha(path) != digest:
            _refuse(f"{what}: the {label} {sprite} has the hash {self._sha(path)[:12]}..., not the {digest[:12]}... its provenance "
                    f"record holds; the picture changed after it was locked")
        if source == "drawn" and t != "full":
            width, height = _drawn_size(path, f"{what}: the {label}")
            if width != height:
                _refuse(f"{what}: the {label} {sprite} is {width}x{height}, not square; a drawn picture is square")
        return path

    def _check_backdrop_colours(self, s: _Set, what: str, record: dict) -> None:
        """The backdrop's two colours are RGB triples in its provenance entry and in the character record, and agree."""
        wanted = s.character.get("backdrop")
        if not isinstance(wanted, dict):
            _refuse(f"{what}: the config.json block ships the backdrop picture, and {s.cid}'s character record names no `backdrop` colours")
        colours = []
        for name in ("top_rgb", "bottom_rgb"):
            for where, source in (("backdrop record", record), ("character record", wanted)):
                if not _rgb(source.get(name)):
                    _refuse(f"{what}: the {where}'s {name} must be three whole numbers 0-255, not {source.get(name)!r}")
            colours.append((record[name], wanted[name]))
        if any(a != b for a, b in colours):
            _refuse(f"{what}: the backdrop's colours {[a for a, _ in colours]} are not the character's current ones {[b for _, b in colours]}; "
                    f"cut the chest crop again")

    def _check_full(self, s: _Set, key: str) -> None:
        """The record checks of a full-body sprite beyond its picture: the normalisation record names the provenance entry's roll,
        the neutral it was sized from, and the picture size the set names for it."""
        what = f"{s.cid} {key}"
        entry = s.entry(key)
        norm = entry.get("normalisation")
        if not isinstance(norm, dict):
            _refuse(f"{what}: the provenance entry has no normalisation record")
        self._picture(s, key, "full", "full")
        chain = entry.get("edit_chain")
        if isinstance(chain, list) and chain:
            roll = _obj(chain[-1], f"{what}: the entry's edit chain link").get("file")
            label = f"{what}: the edit chain's last file"
        else:
            roll = entry.get("source_roll")
            label = f"{what}: `source_roll`"
        _text(roll, f"{what}: the roll the provenance entry names")
        if _rel(roll, label) != _rel(norm.get("roll"), f"{what}: the normalisation record's roll"):
            _refuse(f"{what}: its normalisation record names the roll {norm.get('roll')!r}, not {roll!r} the provenance entry names; "
                    f"normalise the accepted roll again")
        want, have = s.sizes.get(key), norm.get("picture_size")
        wf = _scale_number(want, f"{what}: the set's picture size", "size") if want is not None else None
        hf = _scale_number(have, f"{what}: the record's picture size", "size") if have is not None else None
        if not ((want is None and have is None) or (wf is not None and hf is not None and abs(wf - hf) <= 1e-9)):
            _refuse(f"{what}: it was normalised at picture size {have!r}, but the set names size {want!r} now; a record carries the "
                    f"size exactly when the set names one; post-process it again")
        sizing = norm.get("sizing")
        if sizing not in SIZINGS:
            _refuse(f"{what}: its normalisation record names sizing {sizing!r}, not one of {list(SIZINGS)}")
        if key != "neutral":
            self._check_neutral_link(s, key, norm, linked=sizing == "neutral-factor")

    def _earlier(self, s: _Set, block: dict, key: str, what: str) -> tuple[dict, bool]:
        """(the neutral entry `key` was drawn from, whether that is an earlier one): the locked neutral, unless the neutral's
        kept-neutral map names `key`, then the entry of its `superseded` list that the map names."""
        neutral = block.get("neutral")
        if not isinstance(neutral, dict):
            _refuse(f"{what}: it has no locked neutral of its type and source to name")
        kept = neutral.get(KEPT)
        if kept is None or key not in _obj(kept, f"{what}: the neutral's {KEPT} map"):
            return neutral, False
        value = _obj(kept[key], f"{what}: the neutral's {KEPT} value")
        superseded = neutral.get("superseded")
        position = value.get("position")
        ok = (isinstance(superseded, list) and isinstance(position, int) and not isinstance(position, bool)
              and 0 <= position < len(superseded) and isinstance(superseded[position], dict)
              and superseded[position].get("source_roll") == value.get("source_roll")
              and superseded[position].get("sha256") == value.get("sha256"))
        if not ok:
            _refuse(f"{what}: the neutral's {KEPT} map names the earlier neutral {value.get('source_roll')!r} at position "
                    f"{position!r}, which the neutral's superseded list does not hold")
        return superseded[position], True

    def _check_neutral_link(self, s: _Set, key: str, norm: dict, linked: bool = True) -> None:
        """Every non-neutral expression is checked. A record of the sizing `neutral-factor` must name its neutral; a record of another
        sizing has no link to compare in the layout and passes unless it names one, which must then be the right one."""
        what = f"{s.cid} {key}"
        if not linked and "neutral" not in norm:
            return
        want, kept = self._earlier(s, s.production, key, what)
        which = "the earlier neutral its kept-neutral map names" if kept else "the locked neutral"
        post = want.get("post_processing")
        processed = post.get("processed_file") if isinstance(post, dict) else None
        if not (isinstance(processed, str) and processed.endswith(".png")):
            _refuse(f"{what}: {which} records no processed picture, so the neutral its record names cannot be compared with it")
        record = processed[:-len(".png")] + ".norm.json"
        final = _obj(_obj(want.get("normalisation"), f"{what}: {which}'s normalisation record").get("final"), f"{what}: {which}'s final measure")
        link = norm.get("neutral")
        if not (isinstance(link, dict) and isinstance(link.get("record"), str) and isinstance(link.get("digest"), str)):
            _refuse(f"{what}: its normalisation record does not name the neutral it was normalised to; post-process it again")
        if not _same(link["record"], record):
            _refuse(f"{what}: it was normalised to the neutral {link['record']}, not {which} ({record}); post-process it again with the "
                    f"right neutral")
        if link["digest"] != measure_digest(final):
            _refuse(f"{what}: the measure of {which} is not the one this expression was normalised to; post-process it again")

    def _check_drawn_neutral(self, s: _Set, t: str, key: str, entry: dict) -> None:
        if key == "neutral":
            return
        what = f"{s.cid} {key}"
        want, kept = self._earlier(s, s.drawn_block(t), key, what)
        sprite = _rel(want.get("sprite"), f"{what}: the drawn {t} neutral's sprite")
        digest = _hash(want.get("sha256"), f"{what}: the drawn {t} neutral's sha256")
        sprite = self._data_rel(sprite)           # inputs are read against the data root; a `sprite` field against the sprite folder
        images, hashes = entry.get("input_images"), entry.get("input_sha256")
        if not (isinstance(images, list) and isinstance(hashes, list)):
            _refuse(f"{what}: the drawn {t} entry records no input pictures, so the neutral it was drawn from cannot be named")
        named = [(sprite, digest)]                    # the neutral's sprite, or the roll its locked edit chain starts from
        chain = want.get("edit_chain")
        if isinstance(chain, list) and chain:
            start = _obj(chain[0], f"{what}: the drawn {t} neutral's edit chain link")
            named.append((_rel(start.get("file"), f"{what}: the drawn {t} neutral's edit chain roll"),
                          _hash(start.get("sha256"), f"{what}: the drawn {t} neutral's edit chain roll sha256")))
        if not any(_same(i, sp) and h == dg for i, h in zip(images, hashes) for sp, dg in named):
            _refuse(f"{what}: the inputs of the drawn {t} picture do not name {'the earlier' if kept else 'the locked'} drawn neutral "
                    f"{sprite} with its hash {digest[:12]}... (or the roll its edit chain starts from); draw it again from that neutral")

    # -- the look and the acting text ------------------------------------------------------------------------------------------
    def _lock_neutral(self, s: _Set) -> None:
        """The full-body neutral of a set whose shipped keys do not include it: it must be locked, and its record checks pass."""
        if "neutral" not in s.production or "neutral" not in s.keys:
            _refuse(f"{s.cid}: no locked full-body neutral is available to take the look from")
        self._check_full(s, "neutral")

    def _neutral_roll(self, s: _Set, neutral: dict) -> str:
        """The roll the locked neutral was drawn from, as its `source_roll` names it, established against the record that holds it: an
        edited neutral's edit chain starts at it, an unedited neutral's normalisation record names it. Anything else is a refusal."""
        what = f"{s.cid} neutral"
        roll = neutral.get("source_roll")
        if not isinstance(roll, str) or not roll.strip():
            _refuse(f"{what}: the provenance entry names no `source_roll` (found {roll!r}), so the picture it was drawn from cannot be told "
                    f"from an earlier drawing's")
        roll = _rel(roll, f"{what}: `source_roll`")
        chain = neutral.get("edit_chain")
        if isinstance(chain, list) and chain:
            first = _obj(chain[0], f"{what}: the entry's edit chain link").get("file")
            where, label = "the edit chain's first file", f"{what}: the edit chain's first file"
        else:
            norm = neutral.get("normalisation")
            first = norm.get("roll") if isinstance(norm, dict) else None
            where, label = "the roll its normalisation record names", f"{what}: the roll its normalisation record names"
        if not isinstance(first, str) or _rel(first, label) != roll:
            _refuse(f"{what}: its `source_roll` {roll!r} is not {where} ({first!r}); the record is damaged, so the picture it was drawn "
                    f"from cannot be told from an earlier drawing's")
        return roll

    def _look_and_prompts(self, s: _Set, keyed: dict) -> tuple[str, dict]:
        """The look preamble and each expression's acting text, parsed from the prompts the full-body entries hold. The shipped look
        is the one the non-neutral expressions were drawn with (a neutral drawn in another style is kept); an expression in the
        neutral's kept-neutral map is left out of the comparison. Raises when the compared expressions differ in look."""
        looks, prompts = {}, {}
        for e, key in keyed.items():
            looks[e], prompts[e] = _parse_prompt(s.entry(key).get("prompt"), f"{s.cid} {key}")
        neutral = s.production.get("neutral")
        kept = set(_obj(neutral.get(KEPT, {}), f"{s.cid}: the neutral's {KEPT} map")) if isinstance(neutral, dict) else set()
        references = s.character.get("references")
        if references is None:
            references = []
        if not isinstance(references, list):
            _refuse(f"{s.cid}: the character record's `references` must be a list, not {type(references).__name__}")
        evidence = [_picture_path(r.get("picture"), f"{s.cid}: the picture of an evidence-only reference")
                    for r in references if isinstance(r, dict) and r.get("for") == EVIDENCE_ONLY]
        own_roll = self._neutral_roll(s, neutral) if isinstance(neutral, dict) else None   # the neutral's own roll is only as good as its record: established before it is trusted
        own = [ev for ev in evidence if ev == own_roll]
        earlier = [ev for ev in evidence if ev != own_roll]
        granted = set()

        def drawn_from_evidence(key: str) -> bool:
            """True when the key's recorded inputs name an earlier drawing's picture among the character's evidence-only references: its
            look is left out of the comparison like a kept expression's. The locked neutral's own source roll is not an earlier drawing:
            an expression drawn from it keeps its look in the comparison. The input list must exist, and every path in it is checked on its
            own before either comparison, so no match and no missing evidence skips a check."""
            what = f"{s.cid} {key}"
            images = s.entry(key).get("input_images")
            if not isinstance(images, list):
                _refuse(f"{what}: the provenance entry's `input_images` is missing or not a list ({images!r}), so the pictures it was drawn "
                        f"from cannot be told from an earlier drawing's")
            paths = [_picture_path(i, f"{what}: an `input_images` entry") for i in images]
            hashes = s.entry(key).get("input_sha256")
            if hashes is not None and not (isinstance(hashes, list) and len(hashes) == len(images)):
                _refuse(f"{what}: the provenance entry records {len(images)} input pictures and an `input_sha256` of "
                        f"{len(hashes) if isinstance(hashes, list) else 'no list'}; an input was lost or damaged")
            if any(p in earlier for p in paths):
                return True
            if key not in kept and any(p in own for p in paths):
                granted.add(key)
            return False
        shown = {}
        for e, look in looks.items():
            if e != "neutral":
                excluded = drawn_from_evidence(keyed[e])
                if keyed[e] not in kept and not excluded:
                    shown[e] = look
        if granted and "neutral" not in looks:
            self._lock_neutral(s)                    # the exception rests on the neutral's record: a neutral outside the needed keys is checked like a shipped one
        if not shown:
            if "neutral" in looks:
                return looks["neutral"], prompts
            # a mixed square set whose cropped expressions are all kept from an earlier neutral: the look is the locked full-body
            # neutral's (its sprite is checked as a shipped full-body picture is)
            self._lock_neutral(s)
            return _parse_prompt(s.entry("neutral").get("prompt"), f"{s.cid} neutral")[0], prompts
        first = next(iter(shown))
        odd = {e for e, look in shown.items() if look != shown[first]}
        if odd:
            _refuse(f"{s.cid}: {sorted(odd)} were drawn with a different look preamble from {first}'s")
        return shown[first], prompts


def _parse_prompt(prompt, what: str) -> tuple[str, str]:
    """(look preamble, acting text) as drawn: the Subject line and the Pose and expression line of the prompt the provenance entry
    holds (a reroll's changed wording included), without the sentence that keeps an expression at its neutral's size."""
    if not isinstance(prompt, str) or not prompt.strip():
        _refuse(f"{what}: the provenance entry holds no prompt, so the picture's look and acting text cannot be written")
    lines = prompt.splitlines()
    found = {}
    for key in ("Subject: ", "Pose and expression: "):
        hits = [line[len(key):] for line in lines if line.startswith(key)]
        if len(hits) != 1:
            _refuse(f"{what}: the prompt holds {len(hits)} '{key.strip()}' lines, not one")
        found[key] = hits[0]
    return found["Subject: "], STAY.sub("", found["Pose and expression: "])
