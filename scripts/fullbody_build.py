"""The build half of the full-body sprite settings: what a world's builder and audit read, with no drawing code.

A world opts in with `"sprite_type": "full_body"` in its art.json (absent: the square type, which nothing here touches).
This module is the old-layout reader: a world whose config.json holds the `sprite_layout` block keeps its sprite data in the shared
sprite tool's layout instead and is read by sprite_layout.py, which reuses the helpers of this module (the stored-path rules, the
framing names, the stage settings and the appearance replacements) and none of its readers of the old records.
This module reads what the sprite tool left in the world folder: the prompt records saved beside the accepted rolls, the
normalisation records, the crops and the square manifests. It chooses the bust set and the version sets and computes the
stage block. It needs Pillow only, for the check that a square picture is square, and imports none of the drawing code
(numpy, scipy and OpenCV are not needed here).

Optional world-level block `"fullbody"`: {"bust_source": "crops" | "square", "framing_names": {"thigh": ..., ...},
"stage": {...}, "appearance_replacements": {old: new}}. Per-character art.json keys read here:
  "scale": {"source": "<height words as found>", "proposed": 0.95, "corrected": null}  corrected wins when not null
  "sizes": {"sleepy_tired": 0.969, ...}  a size factor per expression; the expression's normalisation record carries it and
      the build refuses a record whose size differs from this setting
  "kept_from_earlier_neutral": {"<expression>": {"file": "<roll file name>", "neutral": "<path of an earlier neutral>"}}
      pictures kept that were drawn from an earlier neutral of the same character; the very roll named is left out of the
      build's comparison of look preambles
  "square_manifest", "backdrop": the square bust source and the backdrop crops (see bust_set)

Stored paths follow one rule (stored_path): a path that starts with `worlds/<name>/` is read inside the world folder with
that prefix dropped, any other relative path is read inside the world folder, and an absolute path or one that leaves the
world folder is refused. It is imported lazily by the audit tool and by build_world.py.
"""
import hashlib, json, math, posixpath, re
from pathlib import Path

SHIPPED_FRAMINGS = ("thigh", "ankle", "full")   # the chest-up cut is the default bust set (bust_source "crops"), not a version set
DEFAULT_FRAMING_NAMES = {"thigh": "thigh", "ankle": "ankle", "full": "full"}
BUST_SOURCES = ("crops", "square")
# the stage keys of a full-body world; mode "stage" is the game's Visual novel layout (without it the game opens in its
# Portraits layout); art.json "fullbody": {"stage": {...}} overrides single keys
STAGE_KEYS = {"mode": "stage", "spriteFraming": "full", "spriteShape": "portrait", "vnReferenceFraming": "full",
              "phone": {"spriteFraming": "full"}}
STAGE_OVERRIDE_KEYS = tuple(STAGE_KEYS)   # the only keys art.json "fullbody": {"stage": {...}} may set
EXPRESSION_STAY = " The character stays the same size as in Image 1, standing on the same ground line."
BACKDROP_FRAMING = "chest_backdrop"   # the opaque chest-up picture of a character with no square pictures


def is_full_body(art: dict) -> bool:
    """True when the world's art settings (art.json) declare a full-body sprite world."""
    return art.get("sprite_type") == "full_body"


# --- stored paths -------------------------------------------------------------------------------------------------

def _refuse_absolute(value: str, what: str) -> None:
    text = value.replace(chr(92), "/")
    if text.startswith("/") or re.match(r"[A-Za-z]:", text) or Path(value).is_absolute():
        raise SystemExit(f"{what}: {value!r} is an absolute path; a stored path is relative to the world folder")


def _has_world_prefix(parts: list) -> bool:
    return len(parts) >= 3 and parts[0] == "worlds"


def has_world_prefix(value) -> bool:
    """True for a stored path that starts with `worlds/<name>/`: a path relative to the repository that holds the world."""
    return isinstance(value, str) and _has_world_prefix([p for p in value.replace(chr(92), "/").split("/") if p not in ("", ".")])


def stored_rel(value, what: str = "path") -> str:
    """The path a settings file stores, as a posix path inside the world folder. A path that starts with
    `worlds/<name>/` loses that prefix; any other relative path is already inside the folder. An absolute path, and a path
    that leaves the world folder, are refused naming `what`."""
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"{what}: a path is expected, not {value!r}")
    _refuse_absolute(value, what)
    parts = [p for p in value.replace(chr(92), "/").split("/") if p not in ("", ".")]
    if _has_world_prefix(parts):
        parts = parts[2:]
    rel = posixpath.normpath("/".join(parts)) if parts else "."
    if rel == ".." or rel.startswith("../"):
        raise SystemExit(f"{what}: {value!r} leaves the world folder")
    return rel


def stored_path(wdir: Path, value, what: str = "path") -> Path:
    """The file a stored path names, inside the world folder `wdir` (see stored_rel). A path that resolves outside the
    folder through a link is refused as well."""
    path = Path(wdir) / stored_rel(value, what)
    if not path.resolve().is_relative_to(Path(wdir).resolve()):
        raise SystemExit(f"{what}: {value!r} resolves outside the world folder")
    return path


def manifest_file(wdir: Path, folder: Path, value, what: str = "path") -> tuple[Path, str]:
    """(file, its posix path inside the world folder) for a file name a manifest stores relative to the manifest's own
    `folder`. The same refusals as stored_path apply (absolute, leaves the world folder, resolves outside through a link);
    no `worlds/<name>/` prefix is dropped, because the name is not a world-relative stored path."""
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"{what}: a path is expected, not {value!r}")
    _refuse_absolute(value, what)
    try:
        base = Path(folder).resolve().relative_to(Path(wdir).resolve()).as_posix()
    except ValueError:
        raise SystemExit(f"{what}: {value!r} is read from the folder {Path(folder)}, which resolves outside the world folder")
    rel = posixpath.normpath(f"{base}/{value.replace(chr(92), '/')}")
    return stored_path(wdir, rel, what), rel


PLAIN_NAME = re.compile(r"[A-Za-z0-9._-]+")


def check_plain_name(value, what: str) -> str:
    """A name that becomes a folder name or part of a file name must be plain: letters, digits, dots, hyphens and
    underscores, and not `.` or `..`. Refused otherwise, naming `what` and the value."""
    if not isinstance(value, str) or not PLAIN_NAME.fullmatch(value) or value in (".", ".."):
        raise SystemExit(f"{what} {value!r} is not plain: use letters, digits, dots, hyphens and underscores only")
    return value


def check_game_name(game) -> str:
    """A game name becomes a folder name and the start of file names, so it must be plain (see check_plain_name)."""
    return check_plain_name(game, "game name")


def game_folder(wdir: Path, game) -> Path:
    """The folder a game builds into, inside the world folder: the name must be plain, and a folder that is a link
    resolving outside the world folder is refused. The folder need not exist yet."""
    path = Path(wdir) / check_game_name(game)
    if not path.resolve().is_relative_to(Path(wdir).resolve()):
        raise SystemExit(f"game folder {path} resolves outside the world folder {Path(wdir)}")
    return path


# --- settings -----------------------------------------------------------------------------------------------------

def check_settings(art: dict) -> None:
    """The world-level fullbody settings of a full-body world, checked once at the start of its build, before any
    character is looked at: `bust_source` is one of BUST_SOURCES and `stage` sets only the five stage-setting keys
    (never `characters`, which is computed from the scale records). A world read through the shared layout (its art view carries
    `shared_layout`) has no `bust_source`: the block's `shipped` setting names the shipped picture of each type, and sprite_layout.py
    checks it when the block is read."""
    if art.get("shared_layout"):
        check_stage_overrides(art)
        return
    fb = art.get("fullbody") or {}
    source = fb.get("bust_source")
    if source not in BUST_SOURCES:
        raise SystemExit(f"a full-body world needs art.json fullbody.bust_source, one of {list(BUST_SOURCES)} "
                         f"(got {source!r}); the default set is the chest-up set and never the raw rolls")
    check_stage_overrides(art)


def _old_layout_only(art: dict) -> None:
    if art.get("shared_layout"):
        raise SystemExit("the old-layout sprite reader was asked to read a world of the shared sprite layout; "
                         "sprite_layout.Layout.sprite_sets reads it")


def check_stage_overrides(art: dict) -> None:
    """art.json `fullbody.stage` may set only the five stage-setting keys."""
    extra = sorted(set((art.get("fullbody") or {}).get("stage") or {}) - set(STAGE_OVERRIDE_KEYS))
    if extra:
        raise SystemExit(f"art.json fullbody.stage may set only {list(STAGE_OVERRIDE_KEYS)}; got {extra} "
                         f"(the character scales are computed from each character's scale record)")
    phone = ((art.get("fullbody") or {}).get("stage") or {}).get("phone")
    if isinstance(phone, dict) and "floorOffset" in phone:
        raise SystemExit("art.json fullbody.stage.phone may not set floorOffset: the stage floor is declared in "
                         'config.json as "stage": {"floor": N}')


def character_scale(char: dict) -> float:
    """The stage scale of a full-body character: the corrected value when set, else the proposed one."""
    rec = char.get("scale")
    if not isinstance(rec, dict) or (rec.get("corrected") is None and rec.get("proposed") is None):
        raise SystemExit(f"{char.get('name')}: a full-body character needs a 'scale' record in art.json "
                         f"(or in its character record, in the shared layout) ({{'source', 'proposed', 'corrected'}}); propose one "
                         f"with the sprite tool first")
    return float(rec["corrected"] if rec.get("corrected") is not None else rec["proposed"])


def size_for(char: dict, expression: str) -> float:
    """The size factor art.json sets for one picture of a character (`sizes`: {expression: factor}); 1.0 when the character
    has no `sizes` key or the expression no entry."""
    return float((char.get("sizes") or {}).get(expression, 1.0))


# --- records --------------------------------------------------------------------------------------------------------

def crop_name(cid: str, expression: str, framing: str) -> str:
    return f"{cid}_{expression}_{framing}.png"


def read_record(prompt_file: Path) -> tuple[str, str]:
    """(look preamble, acting text) as drawn: parsed from the prompt record saved beside the roll at drawing time (the
    Subject line and the Pose and expression line of the prompt actually used, a reroll's changed wording included)."""
    if not prompt_file.is_file():
        raise SystemExit(f"{prompt_file} is missing: the picture has no prompt record, so its look and acting text cannot be written")
    lines = prompt_file.read_text(encoding="utf-8").splitlines()
    found = {}
    for key in ("Subject: ", "Pose and expression: "):
        hits = [l[len(key):] for l in lines if l.startswith(key)]
        if len(hits) != 1:
            raise SystemExit(f"{prompt_file}: expected one '{key.strip()}' line, found {len(hits)}")
        found[key] = hits[0]
    return found["Subject: "], found["Pose and expression: "].removesuffix(EXPRESSION_STAY)


def measure_digest(final: dict) -> str:
    """A digest of a neutral's final measure: what an expression's record carries of the neutral it was normalised to."""
    return hashlib.sha256(json.dumps(final, sort_keys=True).encode("utf-8")).hexdigest()


def read_sidecar(wdir: Path, cid: str, expression: str, roll: Path) -> dict:
    """The normalisation record of one expression, checked: it was made from this very roll. The head record in it is
    advisory and is never checked. Raises SystemExit otherwise."""
    path = wdir / "art" / "normalised" / cid / f"{cid}_{expression}_norm.json"
    if not path.is_file():
        raise SystemExit(f"{cid} {expression}: no normalisation record {path}; run the sprite tool's post-processing for it first")
    side = json.loads(path.read_text(encoding="utf-8"))
    if stored_path(wdir, side.get("roll", ""), f"{cid} {expression}: the record's roll").resolve() != roll.resolve():
        raise SystemExit(f"{cid} {expression}: the cut pictures were made from {side.get('roll')}, not from the accepted "
                         f"picture {roll}; run the sprite tool's post-processing on the accepted picture")
    if expression != "neutral":
        _check_recorded_neutral(wdir, cid, expression, side)
        _check_recorded_size(wdir, cid, expression, side)
    return side


def _check_recorded_size(wdir: Path, cid: str, expression: str, side: dict) -> None:
    """The size the expression was normalised at (its record's `size`, 1.0 when the record has none) is the size art.json
    sets for it now; a stale size never ships."""
    art = json.loads((wdir / "art.json").read_text(encoding="utf-8"))
    want = size_for((art.get("characters") or {}).get(cid) or {}, expression)
    have = float(side.get("size", 1.0))
    if abs(have - want) > 1e-9:
        raise SystemExit(f"{cid} {expression}: it was normalised at size {have} but art.json sets size {want}; "
                         f"run the sprite tool's post-processing for it again (a new --label)")


def _check_recorded_neutral(wdir: Path, cid: str, expression: str, side: dict) -> None:
    """The expression was normalised against the very neutral record the build uses: same path, same final measure."""
    canonical = wdir / "art" / "normalised" / cid / f"{cid}_neutral_norm.json"
    rec = side.get("neutral") or {}
    if not rec.get("sidecar") or not rec.get("digest"):
        raise SystemExit(f"{cid} {expression}: its normalisation record does not name the neutral it was normalised to; "
                         f"run the sprite tool's post-processing for it again")
    if stored_path(wdir, rec["sidecar"], f"{cid} {expression}: the record's neutral").resolve() != canonical.resolve():
        raise SystemExit(f"{cid} {expression}: it was normalised to the neutral {rec['sidecar']}, not the neutral "
                         f"{canonical} the build uses; run the sprite tool's post-processing for it again with the right neutral")
    if not canonical.is_file():
        raise SystemExit(f"{cid} {expression}: no neutral record {canonical}")
    final = json.loads(canonical.read_text(encoding="utf-8")).get("final")
    if measure_digest(final) != rec["digest"]:
        raise SystemExit(f"{cid} {expression}: the neutral's measure changed since this expression was normalised to it; "
                         f"run the sprite tool's post-processing for it again")


def kept_neutral(char: dict, expression: str, file_name: str) -> str | None:
    """The neutral named for this exact roll in the character's `kept_from_earlier_neutral`, else None.
    Only the very file the map names for the expression matches; any other roll of the expression gets None."""
    entry = (char.get("kept_from_earlier_neutral") or {}).get(expression)
    if entry and entry.get("file") == file_name and entry.get("neutral"):
        return entry["neutral"]
    return None


def look_and_prompts(wdir: Path, cid: str, rolls: dict[str, str], art: dict | None = None,
                     char: dict | None = None) -> tuple[str, dict]:
    """The look preamble and each expression's acting text, read from the prompt records saved beside the accepted rolls
    (never recomputed from art.json). The shipped look is the one the non-neutral expressions were drawn with, which may
    differ from the neutral's: a neutral picked in another style (for example card style, or a style with words while the
    expressions carry none) is kept, and the game draws new pictures to match the expressions. A roll named in the
    character's `kept_from_earlier_neutral` is left out of the comparison. With no other non-neutral expression, the
    neutral's look ships. Raises when a roll has no passing record or the compared expressions were drawn with different
    look preambles from each other."""
    looks, prompts = {}, {}
    for e, rel in rolls.items():
        roll = stored_path(wdir, rel, f"{cid} {e}: the accepted roll")
        read_sidecar(wdir, cid, e, roll)
        looks[e], prompts[e] = read_record(roll.with_suffix(".prompt.txt"))
    kept = {e for e, rel in rolls.items() if e != "neutral" and kept_neutral(char or {}, e, Path(rel).name)}
    shown = {e: l for e, l in looks.items() if e != "neutral" and e not in kept}
    if not shown:
        return looks["neutral"], prompts
    first = next(iter(shown))
    odd = {e for e, l in shown.items() if l != shown[first]}
    if odd:
        raise SystemExit(f"{cid}: {sorted(odd)} were drawn with a different look preamble from {first}'s")
    return shown[first], prompts


def _cut_pictures(wdir: Path, cid: str, rolls: dict, framing: str) -> dict:
    rels = {e: f"art/crops/{cid}/{crop_name(cid, e, framing)}" for e in rolls}
    for rel in rels.values():
        if not (wdir / rel).is_file():
            raise SystemExit(f"{cid}: cut picture {rel} is missing; run the sprite tool's post-processing for the character first")
    return rels


def uses_backdrop_crops(art: dict, char: dict) -> bool:
    """True for a character of a `bust_source: square` world that has no `square_manifest`: its chest-up crops, set on a
    two-tone gradient, are its default set."""
    return (art.get("fullbody") or {}).get("bust_source") == "square" and not char.get("square_manifest")


def backdrop_colours(cid: str, char: dict) -> tuple[tuple, tuple]:
    """(top, bottom) RGB of the character's art.json `backdrop` (`top_rgb`, `bottom_rgb`), each three whole numbers 0-255."""
    bd = char.get("backdrop") or {}
    out = []
    for key in ("top_rgb", "bottom_rgb"):
        v = bd.get(key)
        if not (isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(c, int) and not isinstance(c, bool)
                                                                        and 0 <= c <= 255 for c in v)):
            raise SystemExit(f"{cid}: a character with no square_manifest needs art.json backdrop.{key}, "
                             f"three whole numbers 0-255 (got {v!r})")
        out.append(tuple(v))
    return out[0], out[1]


def apply_replacements(art: dict, text: str) -> str:
    """The world's `fullbody.appearance_replacements` ({old: new}) applied to a shipped `appearance`; none set: unchanged."""
    reps = (art.get("fullbody") or {}).get("appearance_replacements")
    if reps is None:
        return text
    if not isinstance(reps, dict) or not all(isinstance(k, str) and k and isinstance(v, str) for k, v in reps.items()):
        raise SystemExit("art.json fullbody.appearance_replacements must be an object of non-empty text to replacement text")
    for old, new in reps.items():
        text = text.replace(old, new)
    return text


# --- sets and stage -------------------------------------------------------------------------------------------------

def bust_set(wdir: Path, cid: str, art: dict, char: dict, rolls: dict[str, str], look: str, prompts: dict) -> dict:
    """The `default` set of a full-body world: always `framing: "bust"`, its pictures chosen by art.json
    `fullbody.bust_source`. "crops": the chest-up cuts of the accepted rolls, with the version sets' `appearance` and
    `expressionPrompts`. "square": the character's existing square pictures, read from the expression manifest named by the
    character's `square_manifest` (the shape of an expressions manifest: `neutral` as a path and `expressions` ->
    {"file"} relative to the manifest's folder; all inside the world's folder), with the character's `identity` as
    `appearance`; a character with no `square_manifest` takes its backdrop chest-up crops (written by the sprite tool) with
    the version sets' `appearance` and `expressionPrompts`. No other source exists: a missing or unknown one is an error,
    never a fall back to the rolls."""
    _old_layout_only(art)
    check_settings(art)
    source = art["fullbody"]["bust_source"]
    if source == "crops":
        rels = _cut_pictures(wdir, cid, rolls, "chest")
        return {"name": "default", "description": "", "expressions": rels, "appearance": look, "baseImage": rels["neutral"],
                "framing": "bust", "expressionPrompts": dict(prompts)}
    ref = char.get("square_manifest")
    if not ref:      # no square pictures: the chest-up crops on their two-tone gradient, with the version sets' texts
        backdrop_colours(cid, char)
        rels = _cut_pictures(wdir, cid, rolls, BACKDROP_FRAMING)
        return {"name": "default", "description": "", "expressions": rels, "appearance": look, "baseImage": rels["neutral"],
                "framing": "bust", "expressionPrompts": dict(prompts)}
    mpath = stored_path(wdir, ref, f"{cid}: square_manifest")
    if not mpath.is_file():
        raise SystemExit(f"{cid}: square manifest {ref} is missing")
    m = json.loads(mpath.read_text(encoding="utf-8"))
    root = Path(wdir).resolve()
    files = {"neutral": stored_path(wdir, m["neutral"], f"{cid}: the square manifest's neutral"),
             **{e: manifest_file(wdir, mpath.parent, v["file"], f"{cid} {e}: the square manifest's picture")[0]
                for e, v in m["expressions"].items()}}
    if set(files) != set(rolls):
        raise SystemExit(f"{cid}: the square manifest and the accepted rolls differ in {sorted(set(files) ^ set(rolls))}; "
                         f"they must hold the same expressions")
    roll_paths = {stored_path(wdir, r, f"{cid}: an accepted roll").resolve() for r in rolls.values()}
    rels = {}
    for e, f in files.items():
        if not f.is_file():
            raise SystemExit(f"{cid}: square picture {f} is missing")
        if f.resolve() in roll_paths:
            raise SystemExit(f"{cid}: square picture {f} for {e} is a full-body roll; bust_source 'square' needs the square pictures")
        from PIL import Image
        with Image.open(f) as im:
            if im.width != im.height:
                raise SystemExit(f"{cid}: square picture {f} for {e} is {im.width} x {im.height}, not square")
        try:
            rels[e] = f.resolve().relative_to(root).as_posix()
        except ValueError:
            raise SystemExit(f"{cid}: square picture {f} is outside the world folder {root}")
    return {"name": "default", "description": "", "expressions": rels, "appearance": char.get("identity", ""),
            "baseImage": rels["neutral"], "framing": "bust"}


def version_sets(wdir: Path, cid: str, art: dict, char: dict, rolls: dict[str, str]) -> list[dict]:
    """The `default` bust set and one version set per shipped framing: `versionOf` the default set, with the framing, the
    look preamble in `appearance` and each expression's acting text in `expressionPrompts`. `rolls` maps each expression
    (neutral included) to the stored path of its accepted full-body roll. Appearance and acting text are read from the
    prompt records of those rolls. Raises when a cut picture, a record or a passing normalisation record is missing, or
    when the rolls were drawn with different look preambles."""
    _old_layout_only(art)
    names = {**DEFAULT_FRAMING_NAMES, **(art.get("fullbody", {}).get("framing_names") or {})}
    look, prompts = look_and_prompts(wdir, cid, rolls, art, char)
    look = apply_replacements(art, look)
    sets = [bust_set(wdir, cid, art, char, rolls, look, prompts)]
    for framing in SHIPPED_FRAMINGS:
        rels = _cut_pictures(wdir, cid, rolls, framing)
        sets.append({"name": f"default--{framing}", "description": "", "expressions": rels, "appearance": look,
                     "baseImage": rels["neutral"], "versionOf": "default", "framing": names[framing],
                     "expressionPrompts": dict(prompts)})
    return sets


def stage_for(art: dict, built: list[tuple[str, dict]]) -> dict | None:
    """`stage` of a full-body world, always written: the five stage settings (art.json fullbody.stage may override only
    those) and `characters`, the scale of each character that got full-body sets: [(display name, art character)], an
    empty object when none has."""
    check_stage_overrides(art)
    chars = {name: {"scale": character_scale(char)} for name, char in built}
    keys = {**STAGE_KEYS, **((art.get("fullbody") or {}).get("stage") or {})}
    return {"characters": chars, **json.loads(json.dumps(keys))}


def is_finite_number(value) -> bool:
    """A JSON number that is not a boolean, infinity or NaN (json.loads reads 1e400 as infinity and NaN as nan)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:   # an integer too large for a float
        return False


def stage_floor(cfg: dict):
    """The stage floor a world declares in config.json, `"stage": {"floor": N}`, as a number; None when the block is
    absent. Any other key, a block that is not an object and a floor that is not a number are refused."""
    if "stage" not in cfg:
        return None
    block = cfg["stage"]
    if not isinstance(block, dict):
        raise SystemExit('config.json "stage" must be an object holding "floor"')
    extra = sorted(set(block) - {"floor"})
    if extra:
        raise SystemExit(f'config.json "stage" may hold only "floor"; got {extra}')
    floor = block.get("floor")
    if not is_finite_number(floor):
        raise SystemExit('config.json "stage" needs "floor" as a finite number')
    return floor


def with_floor(stage: dict | None, floor) -> dict | None:
    """`stage` with the floor written under the platform's desktop key (stage.floorOffset) and phone key
    (stage.phone.floorOffset); a world with no stage settings gets a block of those keys alone."""
    if floor is None:
        return stage
    out = dict(stage or {})
    if "phone" in out and not isinstance(out["phone"], dict):
        raise SystemExit(f"art.json fullbody.stage.phone must be an object; got {out['phone']!r}")
    out["floorOffset"] = floor
    out["phone"] = {**out.get("phone", {}), "floorOffset": floor}
    return out
