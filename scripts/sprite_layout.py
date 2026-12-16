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
                                             names, else its only locked source; two locked sources and no setting is refused.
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
import re
from pathlib import Path

import fullbody_build

BLOCK = "sprite_layout"
BLOCK_KEYS = ("folder", "sprite_type", "shipped", "set", "characters", "fullbody")
CHARACTER_KEYS = ("shipped", "set")
FULLBODY_KEYS = ("stage", "framing_names", "appearance_replacements")
CUT_TYPES = ("chest", "thigh", "ankle")                  # the sprite types cut from, or drawn beside, the full-body sprite
SOURCES = ("cropped", "drawn", "backdrop")
KEPT = "kept_from_earlier_neutral"
SCHEMA_VERSION = 2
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
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        _refuse(f"{what}: {path} is missing")
    except OSError as e:
        _refuse(f"{what}: {path} cannot be read ({e})")
    try:
        return json.loads(text)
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
    return Layout(wdir, block)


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


# --- one set -----------------------------------------------------------------------------------------------------------------

class _Set:
    """The records of one character's set: manifest, provenance, and the set's picture sizes."""

    def __init__(self, layout: "Layout", cid: str, name: str, record: dict, folder: Path):
        self.layout, self.cid, self.name, self.folder = layout, cid, name, folder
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

    def __init__(self, wdir, block: dict):
        self.wdir = Path(wdir).resolve()
        self.block = block
        rel = _rel(block["folder"], f"config.json {BLOCK}.folder")
        self.folder = (self.wdir / rel).resolve()
        if not self.folder.is_relative_to(self.wdir):
            _refuse(f"config.json {BLOCK}.folder {block['folder']!r} resolves outside the world folder")
        self.folder_rel = self.folder.relative_to(self.wdir).as_posix()
        self.world = _obj(_read(self.folder / "world.json", "the sprite folder's world.json"), "world.json")
        if self.world.get("schema_version") != SCHEMA_VERSION:
            _refuse(f"world.json has schema_version {self.world.get('schema_version')!r}, not {SCHEMA_VERSION}")
        data = _rel(self.world.get("data_root", "."), "world.json data_root")
        self.data_root = (self.folder / data).resolve()
        cast = self.world.get("cast", [])
        if not isinstance(cast, list):
            _refuse("world.json cast must be a list of character ids")
        self.cast = [fullbody_build.check_plain_name(c, "world.json cast entry") for c in cast]
        types = self.world.get("sprite_types") or ["full"]
        if not isinstance(types, list) or not all(isinstance(t, str) for t in types):
            _refuse("world.json sprite_types must be a list of sprite types")
        self.types = list(types)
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

    def _inside(self, base: Path, rel: str, what: str) -> Path:
        path = (base / rel).resolve()
        if not path.is_relative_to(self.wdir):
            _refuse(f"{what}: {rel!r} resolves outside the world folder")
        return path

    # -- characters --------------------------------------------------------------------------------------------------------
    def character(self, cid: str) -> dict:
        path = self.folder / "characters" / f"{fullbody_build.check_plain_name(cid, 'character id')}.json"
        rec = _obj(_read(path, f"{cid}: the character record"), f"{cid}: characters/{cid}.json")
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
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                    _refuse(f"{cid}: characters/{cid}.json scale.{k} must be a number or null, not {v!r}")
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
        out = {"shared_layout": True, "characters": characters, "fullbody": json.loads(json.dumps(self.block.get("fullbody", {})))}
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
        if not (folder / "manifest.json").is_file():
            return []
        names = list(expressions) if expressions is not None else [k.replace("-", "_") for k in STANDARD_19]
        keyed = {e: e.replace("_", "-") for e in names}
        wanted = set(keyed.values())
        if rec["sets"][name].get("variants"):
            _refuse(f"{cid}: the set {name} names variants {rec['sets'][name]['variants']}; the build reads sets without variants")
        s = _Set(self, cid, name, rec, folder)
        if self.full_body and set(s.keys) != wanted:
            return []                                           # a sprite set ships only with every expression locked
        chest = self._source(s, rec, "chest", wanted, required=self.full_body)
        if chest is None or (not self.full_body and not wanted <= s.locked("chest", chest)):
            return []
        if not self.full_body and chest != "drawn":
            _refuse(f"{cid}: a world without sprite_type full_body ships drawn chest pictures; the block names the chest as {chest!r}")
        look = prompts = None
        if self.full_body:
            for e, key in keyed.items():
                self._check_full(s, key)
            look, prompts = self._look_and_prompts(s, keyed)
            look = fullbody_build.apply_replacements({"fullbody": self.block.get("fullbody", {})}, look)
        bust = self._files(s, "chest", chest, keyed)
        default = {"name": "default", "description": "", "expressions": bust,
                   "appearance": (identity if identity is not None else rec["identity"]) if chest == "drawn" else look,
                   "baseImage": bust["neutral"]}
        if self.full_body:
            default["framing"] = "bust"
        if chest != "drawn":
            default["expressionPrompts"] = dict(prompts)
        sets = [default]
        if not self.full_body:
            return sets
        framing_names = {**fullbody_build.DEFAULT_FRAMING_NAMES, **(self.block.get("fullbody", {}).get("framing_names") or {})}
        for framing in fullbody_build.SHIPPED_FRAMINGS:
            if framing not in self.types:
                continue
            if framing == "full":
                rels = self._files(s, "full", "full", keyed)
            else:
                rels = self._files(s, framing, self._source(s, rec, framing, wanted, required=True), keyed)
            sets.append({"name": f"default--{framing}", "description": "", "expressions": rels, "appearance": look,
                         "baseImage": rels["neutral"], "versionOf": "default", "framing": framing_names[framing],
                         "expressionPrompts": dict(prompts)})
        return sets

    # -- which picture of a type ships ---------------------------------------------------------------------------------------
    def _source(self, s: _Set, rec: dict, t: str, wanted: set, required: bool):
        """The source of type `t` that ships: the block's setting (a character's first), else the world.json `shipped_sources`, else
        the only source locked for every expression. None when nothing is locked for every expression and `required` is false."""
        override = ((self.block.get("characters") or {}).get(s.cid) or {}).get("shipped") or {}
        named = {**(self.block.get("shipped") or {}), **override}.get(t)       # a character's setting wins type by type
        if named is None:
            named = self.shipped_sources.get(t)
            if named not in (None, "cropped", "drawn"):
                _refuse(f"world.json shipped_sources.{t} is {named!r}; it must be 'cropped' or 'drawn'")
        if named is not None:
            return named
        complete = [src for src in ("cropped", "drawn") if wanted <= s.locked(t, src)]
        if len(complete) == 1:
            return complete[0]
        if complete:
            _refuse(f"{s.cid}: the {t} type has a cropped and a drawn picture locked for every expression and the config.json block "
                    f"names none of them: set {BLOCK}.shipped.{t} to \"cropped\" or \"drawn\"")
        if required:
            have = {src: sorted(wanted - s.locked(t, src)) for src in ("cropped", "drawn")}
            _refuse(f"{s.cid}: no {t} source is locked for every expression (still missing, cropped: {have['cropped']}, drawn: "
                    f"{have['drawn']}); lock the {t} pictures or leave the type out of world.json sprite_types")
        return None

    def _files(self, s: _Set, t: str, source: str, keyed: dict) -> dict:
        """{expression: the picture's path in the world folder} of a type's shipped source, each picture checked."""
        out = {}
        for e in ["neutral"] + [e for e in keyed if e != "neutral"]:
            out[e] = self._out(self._picture(s, keyed[e], t, source))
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
            crop = _obj(entry.get("crops", {}), f"{what}: the entry's crops").get("chest")
            if not isinstance(crop, dict) or record.get("source_file") != crop.get("sprite") or record.get("source_sha256") != crop.get("sha256"):
                _refuse(f"{what}: the backdrop picture names another chest crop than the key's locked one (its source_file and "
                        f"source_sha256 must be the chest crop's sprite and hash)")
            self._picture(s, key, "chest", "cropped")           # the chest crop it was made from is checked as a shipped picture is
        sprite = _rel(record.get("sprite"), f"{what}: the {label}'s provenance sprite")
        digest = _hash(record.get("sha256"), f"{what}: the {label}'s provenance sha256")
        path = self._inside(self.data_root, sprite, f"{what}: the {label}")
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
        return path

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
        else:
            roll = entry.get("source_roll")
        if not (_text(roll, f"{what}: the roll the provenance entry names") and _same(norm.get("roll"), roll)):
            _refuse(f"{what}: its normalisation record names the roll {norm.get('roll')!r}, not {roll!r} the provenance entry names; "
                    f"normalise the accepted roll again")
        want, have = s.sizes.get(key), norm.get("picture_size")
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        if not ((want is None and have is None) or (num(want) and num(have) and abs(want - have) <= 1e-9)):
            _refuse(f"{what}: it was normalised at picture size {have!r}, but the set names size {want!r} now; a record carries the "
                    f"size exactly when the set names one; post-process it again")
        if key != "neutral" and norm.get("sizing") == "neutral-factor":
            self._check_neutral_link(s, key, norm)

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

    def _check_neutral_link(self, s: _Set, key: str, norm: dict) -> None:
        what = f"{s.cid} {key}"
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
        images, hashes = entry.get("input_images"), entry.get("input_sha256")
        if not (isinstance(images, list) and isinstance(hashes, list)):
            _refuse(f"{what}: the drawn {t} entry records no input pictures, so the neutral it was drawn from cannot be named")
        if not any(_same(i, sprite) and h == digest for i, h in zip(images, hashes)):
            _refuse(f"{what}: the inputs of the drawn {t} picture do not name {'the earlier' if kept else 'the locked'} drawn neutral "
                    f"{sprite} with its hash {digest[:12]}...; draw it again from that neutral")

    # -- the look and the acting text ------------------------------------------------------------------------------------------
    def _look_and_prompts(self, s: _Set, keyed: dict) -> tuple[str, dict]:
        """The look preamble and each expression's acting text, parsed from the prompts the full-body entries hold. The shipped look
        is the one the non-neutral expressions were drawn with (a neutral drawn in another style is kept); an expression in the
        neutral's kept-neutral map is left out of the comparison. Raises when the compared expressions differ in look."""
        looks, prompts = {}, {}
        for e, key in keyed.items():
            looks[e], prompts[e] = _parse_prompt(s.entry(key).get("prompt"), f"{s.cid} {key}")
        neutral = s.production.get("neutral")
        kept = set(_obj(neutral.get(KEPT, {}), f"{s.cid}: the neutral's {KEPT} map")) if isinstance(neutral, dict) else set()
        shown = {e: look for e, look in looks.items() if e != "neutral" and keyed[e] not in kept}
        if not shown:
            return looks["neutral"], prompts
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
