#!/usr/bin/env python3
"""Release command for a world kept as a world repository.

A world folder holds built world files (their picture fields are paths to source pictures) and a settings file
release.json at its root:

    {"name": "My-World",
     "contents": {"club": {"world_file": "club/world.json"}},
     "host": {"kind": "huggingface", "repository": "OWNER/NAME", "branch": "main", "mature": true},
     "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
     "releases": {"prefix": "releases"},
     "card": {"art_model": "Sprites: [model name]. Locations and menu pictures: [model name].",
              "description": "A longer description of the world (optional).",
              "attributions": ["Music by NAME (optional)."],
              "license": {"id": "cc-by-nc-4.0"},
              "versions": {"club": "One line on this content version."}}}

Only `name` and `contents` are required: a packed `build` needs nothing more. `host`, `pictures` and `releases` are
needed by `readme`, `pictures`, `publish` and a linked `build`, which refuse a release.json without one of them and
name the missing block. A world file's own folder is its game folder: the game's name is that folder's name, and its
audit reports lie in <game folder>/audit. The audit settings are config.json in the world folder, else beside the
world file, else none; the art settings are the shared sprite layout's (sprite_layout.py) when config.json holds the
`sprite_layout` block, else art.json in the world folder, else beside the world file.

The command names no world, account or repository: all of that is in release.json. The settings hold no token. The
token is read only from the environment variable HF_TOKEN, and its value is never written to a file, a record, a log
line or an error message.

Usage:
    python world_release.py readme --world W [--apply]
    python world_release.py pictures --world W [--apply] [--override ADDRESS=FILE ...]
    python world_release.py build --world W --content NAME --pictures linked|packed --tag TAG [--unconverted]
    python world_release.py build --world W --content NAME --pictures packed --characters ID ... --locations SLUG ...
                                  [--fleet FLEET_PLUGIN_FOLDER]
    python world_release.py tag-source --world W --tag TAG
    python world_release.py publish --world W --tag TAG

Every picture field of a world file is a slot; its address comes from its place in the world, never from the source
file's name:
    sprites/<character>/<sprite set>/<expression>.png    (a set's base picture uses its neutral's address)
    locations/<location slug>.png    (the entry name when it is plain, ASCII letters, digits, dots, hyphens and underscores; any other name
                                      has each run of other characters turned into one hyphen, its case kept and a leading or
                                      trailing hyphen dropped, so "Blood Day" is locations/Blood-Day.png; two entry names that
                                      give one slug are refused, naming both, and so is a name whose slug would be empty, or is `.` or `..`)
    menu/background.png    menu/thumbnail.png
    style/<portion>.png    (a style reference, kind `style`: always packed inside the archive, never linked)

`readme` writes the repository's card, its README.md, whole from the `card` block of release.json, the world file of
the first content version in `contents` and the record file of published versions: on a new repository it commits the
first card, so the mature-tag check of `pictures --apply` can pass, and on a repository that has a card it rewrites
it. The card shows the world's genre under its own "Genre & Tone" heading, after the setting summary. The card shows only the newest release: its publish date (UTC), and its files as links with their sizes in
decimal megabytes (1 MB = 1,000,000 bytes). It shows no version number outside the file names and no list of
earlier versions. The record of every published version is not on the card: it is the file <releases
prefix>/index.json in the repository, which `publish` writes. The file holds, for each version, its tag, its publish
time (UTC, to the second), its source commit and each file's name, size and SHA-256. The command reads its list of
published versions only from that file once it exists, and refuses a file that is not in its form; it refuses the
release tag index.json. `readme --apply` checks the files of the newest recorded version on the host first. A world
whose card still holds an old version list and whose repository has no record file is moved by the
first `readme --apply` or `publish`: the record file is written from that list, each publish time taken from the
latest Hub commit that added one of the version's files, and a version listed with no source commit gets the commit
of the source repository's remote tag of that name (no such tag refuses the move). The card and the record file go
up in one commit. Without --apply `readme` reads the card and the record file with no login and prints what it would
write, for a move the record file too, and commits nothing. The Hub validates the full card before every write, and
a card that is already current is left alone. `card` fields: art_model (text, required), description (text),
attributions (a list of one-line texts), license ({"id": ...} or {"name": ..., "link": ...}) and versions (a content
version name to one line of text; an entry for every content version when there are two or more). A missing
required field, a wrong shape or an unknown key refuses the write. A world whose config.json holds
{"release": {"fan_work_of": "<property>"}} gets an unofficial-fan-work notice on its card; no other key is allowed in
that block. A packed build larger than PACKED_SIZE_LIMIT (10,000,000,000 bytes) is refused, and a linked build is the
way to release such a world.

`pictures` commits each added or replaced picture to <pictures prefix>/<address> in a Hugging Face dataset repository
(at most 500 files per commit) and records it in published/pictures.json (address, SHA-256, size, upload time), tracked
in the source repository. `publish` commits the files of one tag to <releases prefix>/<tag>/, one commit per file, and
then records the tag in <releases prefix>/index.json with its source commit and rewrites the card, both in one commit
made on top of the Hub revision it read. The source commit of a release is the source repository's git tag of that
name. `publish` runs only on Kevin's approval. When a publish has passed every check (the Hub reports the recorded size
and SHA-256 of every file, each linked file is served with no login with the recorded bytes, and the record file and
the card read back as written), it removes the tag's local folder exports/releases/<tag>/ and says so: no release file
is stored locally, because a world is rebuilt from its source, and the pictures stay local as the master copy. The
publish time is the machine's UTC time when the checks have passed; a time that is not later than every recorded one
is refused, and the uploaded files stay for a later run. A second publish of a recorded tag checks the host files
against the record file and the commit against the source repository's remote tag, with the local folder or without
it. A refusal or a failed check removes nothing. A folder that cannot be removed stays whole, and the next
`publish` removes it; a folder named .removing-<tag> in exports/releases that a failed delete left behind is removed by
the next `publish` of that tag. A build that is never published is left in place and may be deleted by hand. The command builds only
add-or-replace commits to the host: no code path deletes or renames anything in the host repository, and none deletes
or renames a picture address; a replaced file keeps its older versions in the repository's history, and the files
of earlier releases stay on the host. `tag-source`
keeps its GitHub login check: the active login must own the source repository.
`build` is the only builder of the archive format. Before anything is written it refuses a world file that lacks the
export standard's required fields (a settingSummary of at least 20 words; for a full-body world the stage block's mode,
spriteFraming and spriteShape), that is stale against the art settings' locations block (it names what differs; the
fix is to rebuild the world file with the world builder), or that does not pass both parts of the audit as it ships:
the script audit (a check the settings waive with a recorded reason passes) and a model read of the world file whose
digest matches (--without-model-read "<reason>" records a reason in place of that read). It reads the tracked world file's bytes as they are on disk. After the picture fields are rewritten
it asserts that the shipped file differs from the audited one only by the audit-only keys (an event's kind and
justification, a character's cardId), the picture references and, for a character whose audited `image` is absent,
an `image` equal to the first sprite set's neutral, and runs the script audit again on the shipped
bytes. A new file audit/<UTC time>-package.txt in the game folder then records the archive's name, the export time,
the digests of the audited and the shipped world file, the name and digest of each accepted report (or, in place of
the model report's line, the reason of --without-model-read), the source
picture of every sprite and the source of each character's own picture; a repeated build reuses a passing script report with the same text.
--characters and --locations cut a subset for a trial import (a character is named by the `cardId` of the world
file, a location by its slug in the art settings; the main menu pictures always go along). A subset is always
packed, takes no tag and lies in exports/trial/, never under exports/releases/, with no record file, so `publish`
cannot see it. It is audited as cut: it needs a model read of its own bytes (--without-model-read is refused), which --fleet (a fleet plugin folder)
runs when none exists. --unconverted packs each picture's own bytes and type with no conversion to WebP; it is for a
packed build only. A character whose `image` names a picture has that picture packed as a sprite and the field kept
(packed in a linked build too, never linked); an empty or absent `image` takes the first sprite set's neutral. A field that
already holds an asset reference is carried unchanged, and the manifest's missingAssets counts each such reference
that has no packed file.
Output is non-destructive for `build`: an existing release file is refused, never overwritten. `publish` removes only
the folder of the tag it has just published and checked. Needs Pillow (WebP conversion and
the PNG metadata count) and huggingface_hub (the only user of that package: a packed `build` and `tag-source` do not
import it, and need Pillow only), and for tag-source, git and the GitHub command-line tool. Install: python -m pip install --user huggingface_hub Pillow
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import decimal
import hashlib
import importlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sbworld_tool as sbtool  # noqa: E402

PREFIX = "asset://sandboxWorldAssets/"
IMAGE_EXTENSIONS = (".png", ".webp", ".jpg", ".jpeg")
MIME = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
KINDS = ("sprite", "location", "menu")
STYLE_PORTIONS = ("background", "sprite", "vnScene")  # the artStyle portions that take a style reference picture
ASSET_KIND = {"sprite": "character_sprite", "location": "location"}
DEFAULT_WEBP_QUALITY = 90
PACKED_SIZE_LIMIT = 10_000_000_000   # bytes; a packed build above this is refused (the platform's import limit)
COMPONENT = re.compile(r"^[A-Za-z0-9._-]+$")
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TECHNICAL_KEYS = {"icc_profile", "gamma", "dpi", "chromaticity", "srgb", "aspect", "transparency", "interlace"}
TOKEN_VAR = "HF_TOKEN"
INDEX_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
MATURE_TAG = "not-for-all-audiences"
FILES_PER_COMMIT = 500
README = "README.md"
INDEX_NAME = "index.json"
INDEX_FORMAT = 1
PATHS_PER_CALL = 50
HUB = "https://huggingface.co"
INSTALL_LINE = "python -m pip install --user huggingface_hub Pillow"
SAMPLE_SIZE = 20
HOST_BLOCKS = ("host", "pictures", "releases")  # what readme, pictures, publish and a linked build need


# ------------------------------------------------------------------ helpers

class ReleaseError(Exception):
    """A refusal or validation failure; the message is shown to the operator."""


# ------------------------------------------------------------------ helpers

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def default_run(argv, cwd=None):
    """Run a program and capture its text output (no console window on Windows)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, creationflags=flags)


def _must(run, argv, cwd=None) -> str:
    r = run(argv, cwd=cwd)
    if r.returncode != 0:
        raise ReleaseError(f"{' '.join(str(a) for a in argv[:4])} failed: {(r.stderr or r.stdout or '').strip()[:300]}")
    return r.stdout or ""


def check_component(value, what: str) -> str:
    if not isinstance(value, str) or not COMPONENT.match(value) or value in (".", ".."):
        raise ReleaseError(f"{what} {value!r} is not plain letters, digits, dots, hyphens and underscores; "
                           "an address is never made from it")
    return value


def location_slug(name) -> str:
    """The address part of a location entry name: each run of characters outside the plain set becomes one hyphen,
    the case is kept and a leading or trailing hyphen is dropped. A plain name gives itself."""
    if isinstance(name, str) and COMPONENT.match(name) and name not in (".", ".."):
        return name
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name if isinstance(name, str) else "").strip("-")
    return check_component(slug, f"the location entry name {name!r} as an address")


def character_slug(character: dict) -> str:
    card = character.get("cardId")
    if card:
        return check_component(card, "a character's cardId")
    slug = re.sub(r"[^a-z0-9._-]+", "-", str(character.get("name", "")).lower()).strip("-")
    return check_component(slug, f"the character name {character.get('name')!r} as an address")



# ------------------------------------------------------------------ settings

def load_settings(world_dir: Path, need=(), command: str = "this command") -> dict:
    """Read and check release.json. Only the name and the content versions are required: a packed `build` needs
    nothing more. `need` names the blocks (host, pictures, releases) the calling command uses; a settings file
    without one of them is refused naming the block. A block that is present is always checked."""
    path = Path(world_dir) / "release.json"
    if not path.is_file():
        raise ReleaseError(f"no release.json in {world_dir}")
    s = json.loads(path.read_text(encoding="utf-8"))
    try:
        check_component(s["name"], "name")
        if not s["contents"]:
            raise ReleaseError("release.json contents is empty")
        for name, c in s["contents"].items():
            check_component(name, "a content version name")
            if not c.get("world_file"):
                raise ReleaseError(f"content {name!r} has no world_file")
        for block in need:
            if block not in s:
                raise ReleaseError(f'release.json has no "{block}" block, which {command} needs; the release procedure '
                                   "describes it")
        if "host" in s:
            host = s["host"]
            if host["kind"] != "huggingface":
                raise ReleaseError(f"host.kind {host['kind']!r} is not supported; only huggingface is")
            if not isinstance(host["repository"], str) or not REPOSITORY.match(host["repository"]) \
                    or host["repository"] == "OWNER/NAME":
                raise ReleaseError(f"host.repository {host['repository']!r} is not an <owner>/<name> repository name")
            check_component(host["branch"], "host.branch")
            if not isinstance(host["mature"], bool):
                raise ReleaseError("host.mature must be true or false")
        if "pictures" in s:
            check_component(s["pictures"]["prefix"], "pictures.prefix")
            bad = [k for k in s["pictures"]["linked_kinds"] if k not in KINDS]
            if bad:
                raise ReleaseError(f"linked_kinds {bad} are not among {list(KINDS)}")
        if "releases" in s:
            check_component(s["releases"]["prefix"], "releases.prefix")
        if "pictures" in s and "releases" in s and s["pictures"]["prefix"] == s["releases"]["prefix"]:
            raise ReleaseError("pictures.prefix and releases.prefix must be different")
    except (KeyError, TypeError) as exc:
        raise ReleaseError(f"release.json is missing or malformed: {exc!r}")
    return s


def file_base(settings: dict) -> str:
    """The start of every file's address on the host: the dataset repository's resolve address on its branch."""
    h = settings["host"]
    return f"{HUB}/datasets/{h['repository']}/resolve/{h['branch']}/"


def file_url(settings: dict, path: str) -> str:
    return file_base(settings) + urllib.parse.quote(path)


def base_address(settings: dict) -> str:
    """The start of every linked picture's address: <file base><pictures prefix>/."""
    return f"{file_base(settings)}{settings['pictures']['prefix']}/"


def load_world(world_dir: Path, settings: dict, content: str) -> dict:
    if content not in settings["contents"]:
        raise ReleaseError(f"no content version {content!r}; known: {sorted(settings['contents'])}")
    raw = sbtool.normalize_eol((Path(world_dir) / settings["contents"][content]["world_file"]).read_bytes())
    return json.loads(raw.decode("utf-8"))


# ------------------------------------------------------------------ the dataset card's source

CARD_KEYS = ("art_model", "description", "attributions", "license", "versions")
WORLD_CARD_FIELDS = ("worldName", "settingSummary", "genre", "authorCredit")
LICENSE_ID = re.compile(r"[a-z0-9.+-]+")
LICENSE_NAME = re.compile(r"[a-z0-9.-]+")
LICENSE_LINK = re.compile(r"https?://\S+")


def _card_text(value, what: str, one_line=False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReleaseError(f"{what} must be non-empty text")
    if one_line and ("\n" in value or "\r" in value):
        raise ReleaseError(f"{what} must be one line of text, with no line break")
    return value


def _check_reader_lines(text: str, what: str) -> None:
    """Refuse a card text that holds a line the reader of an old card's version list would read: a version heading or a
    file entry. Without this a new repository's first card could be taken for an old list and moved."""
    for line in text.replace("\r\n", "\n").split("\n"):
        if _TAG_LINE.match(line) or _FILE_LINE.match(line):
            raise ReleaseError(f"{what} holds the line {line!r}, which the reader of an old card's "
                               "version list would read as part of the list; change that line (a heading of two or more words is fine)")


def _check_license(value) -> dict:
    what = "card.license"
    if not isinstance(value, dict):
        raise ReleaseError(f'{what} must be {{"id": ...}} or {{"name": ..., "link": ...}}')
    if set(value) == {"id"}:
        if not isinstance(value["id"], str) or not LICENSE_ID.fullmatch(value["id"]):
            raise ReleaseError(f"{what}.id must be a Hugging Face licence id: lowercase letters, digits, dots, "
                               "hyphens and plus signs")
        return {"id": value["id"]}
    if set(value) == {"name", "link"}:
        if not isinstance(value["name"], str) or not LICENSE_NAME.fullmatch(value["name"]):
            raise ReleaseError(f"{what}.name must be lowercase letters, digits, dots and hyphens only (the Hub "
                               "accepts no other form)")
        link = value["link"]
        try:
            host = urllib.parse.urlsplit(link).hostname if isinstance(link, str) else None
        except ValueError:
            host = None
        if not isinstance(link, str) or not LICENSE_LINK.fullmatch(link) or not host:
            raise ReleaseError(f"{what}.link must be one http or https address with a host and no space")
        return {"name": value["name"], "link": value["link"]}
    raise ReleaseError(f'{what} must be exactly {{"id": ...}} or exactly {{"name": ..., "link": ...}}')


RELEASE_BLOCK_KEYS = ("fan_work_of",)


def read_release_settings(world_dir: Path, game_dir: Path) -> dict:
    """The optional `release` block of the world's config.json (the same file the audit reads): {"fan_work_of": text
    or None}. The block is closed: a key other than fan_work_of is refused by name, so a misspelling cannot drop the
    notice from a release without a sign. `fan_work_of` is one non-empty line naming the source property."""
    config = read_config(world_dir, game_dir)   # refuses a root that is no object
    out = {"fan_work_of": None}
    if "release" not in config:
        return out
    block = config["release"]
    if not isinstance(block, dict):
        raise ReleaseError('the "release" block of config.json must be an object')
    unknown = sorted(set(block) - set(RELEASE_BLOCK_KEYS))
    if unknown:
        raise ReleaseError(f"release in config.json holds the unknown key {unknown[0]!r}; "
                           f"the keys are {list(RELEASE_BLOCK_KEYS)}")
    if "fan_work_of" in block:
        out["fan_work_of"] = _card_text(block["fan_work_of"], "release.fan_work_of in config.json", one_line=True)
    return out


def fan_work_notice(property_name: str) -> str:
    """The notice a fan work's dataset card carries."""
    return (f"This is an unofficial fan work of {property_name}. It is not affiliated with the rights holders of "
            f"{property_name}. Its characters belong to their owners.")


def load_card(world_dir: Path, settings: dict):
    """What the dataset card is made from, checked, and the warnings to show: (card, warnings).

    The card's own words come from the world file of the first content version in `contents` (world name, setting
    summary, genre and the optional author credit) and from the `card` block of release.json. Every refusal names the
    field. Nothing is written or fetched here, and this is the only reader of the `card` block."""
    block = settings.get("card")
    if not isinstance(block, dict):
        raise ReleaseError('release.json has no "card" block (an object holding at least art_model); '
                           "the release procedure describes it")
    unknown = sorted(set(block) - set(CARD_KEYS))
    if unknown:
        raise ReleaseError(f"card holds the unknown key {unknown[0]!r}; the keys are {list(CARD_KEYS)}")
    contents = list(settings["contents"])
    card = {"art_model": _card_text(block.get("art_model"), "card.art_model"), "description": None,
            "attributions": [], "license": None, "versions": {}}
    if "description" in block:
        card["description"] = _card_text(block["description"], "card.description")
    if "attributions" in block:
        if not isinstance(block["attributions"], list):
            raise ReleaseError("card.attributions must be a list of text lines")
        card["attributions"] = [_card_text(a, "card.attributions line", one_line=True) for a in block["attributions"]]
    if "license" in block:
        card["license"] = _check_license(block["license"])
    versions = block.get("versions")
    if "versions" in block and versions is None:
        raise ReleaseError("card.versions must be a map from content version name to one line of text, not null")
    if versions is None and len(contents) >= 2:
        raise ReleaseError(f"card.versions is missing; a world with {len(contents)} content versions needs one line "
                           f"for each of {contents}")
    if versions is not None:
        if not isinstance(versions, dict):
            raise ReleaseError("card.versions must be a map from content version name to one line of text")
        stray = sorted(set(versions) - set(contents))
        if stray:
            raise ReleaseError(f"card.versions names {stray[0]!r}, which is not a content version of this world")
        missing = [c for c in contents if c not in versions] if len(contents) >= 2 else []
        if missing:
            raise ReleaseError(f"card.versions has no entry for the content version {missing[0]!r}")
        card["versions"] = {c: _card_text(versions[c], f"card.versions[{c!r}]", one_line=True)
                            for c in contents if c in versions}

    first = contents[0]
    world_file = settings["contents"][first]["world_file"]
    world = load_world(world_dir, settings, first)
    if not isinstance(world, dict):
        raise ReleaseError(f"{world_file} is not a JSON object")
    for key in ("worldName", "settingSummary", "genre"):
        _card_text(world.get(key), f"{key} in {world_file}", one_line=(key == "genre"))
    genre = world["genre"]
    if not genre[0].isalnum() or re.match(r"\d+[.)](\s|$)", genre):
        raise ReleaseError(f"genre in {world_file} must start with a plain word: a letter or a digit, and not a "
                           f"numbered list ({genre[:20]!r}); other starts can open a Markdown block of their own "
                           "and break the card's Genre & Tone section")
    if "authorCredit" in world and world["authorCredit"] is not None:
        _card_text(world["authorCredit"], f"authorCredit in {world_file}")
    card["world"] = {key: world.get(key) for key in WORLD_CARD_FIELDS}
    card["fan_work_of"] = read_release_settings(world_dir, (Path(world_dir) / world_file).parent)["fan_work_of"]
    if "menu" in settings["pictures"]["linked_kinds"] and not world.get("mainMenuBackgroundThumbnail"):
        raise ReleaseError(f"{world_file} names no mainMenuBackgroundThumbnail, and the card shows the main-menu "
                           "thumbnail from its linked address because menu is in linked_kinds; add the thumbnail "
                           "to the world, or take menu out of linked_kinds")

    texts = [(f"{key} in {world_file}", world[key]) for key in WORLD_CARD_FIELDS if world.get(key)]
    texts += [("card.art_model", card["art_model"])]
    if card["description"]:
        texts.append(("card.description", card["description"]))
    texts += [("card.attributions line", a) for a in card["attributions"]]
    texts += [(f"card.versions[{c!r}]", v) for c, v in card["versions"].items()]
    if card["fan_work_of"]:
        texts.append(("release.fan_work_of in config.json", fan_work_notice(card["fan_work_of"])))
    for what, text in texts:
        _check_reader_lines(text, what)

    warnings = []
    for other in contents[1:]:
        other_world = load_world(world_dir, settings, other)
        if not isinstance(other_world, dict):
            raise ReleaseError(f"{settings['contents'][other]['world_file']} is not a JSON object")
        for key in WORLD_CARD_FIELDS:
            if other_world.get(key) != world.get(key):
                warnings.append(f"{key} of the content version {other!r} differs from that of {first!r}; "
                                f"the card shows the text of {first!r}")
    return card, warnings


# ------------------------------------------------------------------ slots

@dataclass
class Slot:
    kind: str                # sprite, location, menu, style or portrait (the last two: never in KINDS, never linked)
    address: str
    source: str              # the picture path as written in the world file (relative to the world folder)
    locator: tuple           # where the field sits in the world file
    asset_kind: str          # the manifest kind of a packed asset
    path: Path | None = None  # the source file, when a base folder was given


def _walk_strings(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_strings(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_strings(v, path + (i,))
    elif isinstance(node, str):
        yield path, node


def check_world_path(value, what: str) -> str:
    """A picture path of the world file stays inside the world's folder: relative, with no '..' part."""
    parts = value.replace(chr(92), "/").split("/") if isinstance(value, str) else []
    if (not isinstance(value, str) or not value or value.startswith(("/", chr(92))) or re.match(r"^[A-Za-z]:", value)
            or ".." in parts or chr(0) in value):
        raise ReleaseError(f"{what} {value!r} is absolute or leaves the world's folder; a picture path stays inside it")
    return value


def picture_slots(world: dict, base: Path | None = None) -> list[Slot]:
    """Every picture field of a world file with its kind, address and source path.

    Raises when a component is unsafe, when two slots map to one address with different pictures, or when a picture
    path sits in a field this function does not know."""
    slots: list[Slot] = []

    def add(kind, address, source, locator, asset_kind):
        if isinstance(source, str) and source.startswith(PREFIX):
            return  # the field already holds an asset reference: carried unchanged, and counted when no file backs it
        slots.append(Slot(kind, address, source, locator, asset_kind, (Path(base) / source) if base else None))

    for ci, c in enumerate(world.get("characters", [])):
        slug = character_slug(c)
        if c.get("image") and not str(c["image"]).startswith(("http://", "https://")):  # a character's own picture: packed as a sprite, never linked, and the field is kept
            add("portrait", f"portraits/{slug}.png", c["image"], ("characters", ci, "image"), "character_sprite")
        for si, s in enumerate(c.get("spriteSets", [])):
            set_name = check_component(s.get("name"), "a sprite set name")
            for expr, src in s.get("expressions", {}).items():
                check_component(expr, "an expression name")
                if src:
                    add("sprite", f"sprites/{slug}/{set_name}/{expr}.png", src,
                        ("characters", ci, "spriteSets", si, "expressions", expr), "character_sprite")
            if s.get("baseImage"):
                add("sprite", f"sprites/{slug}/{set_name}/neutral.png", s["baseImage"],
                    ("characters", ci, "spriteSets", si, "baseImage"), "character_sprite")
    location_names: dict[str, str] = {}  # address part -> the entry name that gave it
    for seg, entries in world.get("locations", {}).items():
        for i, e in enumerate(entries):
            name = e.get("name")
            slug = location_slug(name)
            if location_names.setdefault(slug, name) != name:
                raise ReleaseError(f"the location entry names {location_names[slug]!r} and {name!r} give one address, "
                                   f"locations/{slug}.png")
            if e.get("url"):
                add("location", f"locations/{slug}.png", e["url"], ("locations", seg, i, "url"), "location")
    for key, address, asset_kind in (("mainMenuBackground", "menu/background.png", "main_menu_background"),
                                     ("mainMenuBackgroundThumbnail", "menu/thumbnail.png", "main_menu_thumbnail")):
        if world.get(key):
            add("menu", address, world[key], (key,), asset_kind)

    for portion in STYLE_PORTIONS:
        block = (world.get("artStyle") or {}).get(portion)
        if not isinstance(block, dict) or "style_reference" not in block:
            continue
        ref = block["style_reference"]
        if ref != "":  # an absent key or an empty string means no picture; any other value, null included, is checked
            field = f"artStyle.{portion}.style_reference"
            check_world_path(ref, field)
            if base is not None and not (Path(base) / ref).resolve().is_relative_to(Path(base).resolve()):
                raise ReleaseError(f"{field} {ref!r} leaves the world's folder through a link; a picture path stays inside it")
            # always packed: a style reference is never linked (KINDS leaves `style` out, so linked_kinds refuses it)
            add("style", f"style/{portion}.png", ref, ("artStyle", portion, "style_reference"), "style_reference")

    known = {s.locator for s in slots}
    unknown = [".".join(map(str, p)) for p, v in _walk_strings(world)
               if v.lower().endswith(IMAGE_EXTENSIONS) and p not in known
               and not (len(p) == 3 and p[0] == "characters" and p[2] == "image")]
    if unknown:
        raise ReleaseError(f"picture paths in fields this command does not know: {unknown[:5]}"
                           + (f" and {len(unknown) - 5} more" if len(unknown) > 5 else ""))
    by_address: dict[str, Slot] = {}
    for s in slots:
        _merge_slot(by_address, s)
    return slots


def _same_picture(a: Slot, b: Slot) -> bool:
    if a.source == b.source:
        return True
    return bool(a.path and b.path and a.path.is_file() and b.path.is_file()
                and sha256_file(a.path) == sha256_file(b.path))


def _merge_slot(by_address: dict, s: Slot) -> None:
    old = by_address.get(s.address)
    if old is None:
        by_address[s.address] = s
    elif not _same_picture(old, s):
        raise ReleaseError(f"two different pictures map to the address {s.address}: {old.source} and {s.source}")


def all_slots(world_dir: Path, settings: dict) -> list[Slot]:
    """One slot per address across every content version; two pictures on one address are refused."""
    by_address: dict[str, Slot] = {}
    for content in settings["contents"]:
        for s in picture_slots(load_world(world_dir, settings, content), world_dir):
            if s.kind in ("style", "portrait"):
                continue  # never published as a linked picture, so no address conflict arises from it
            _merge_slot(by_address, s)
    return sorted(by_address.values(), key=lambda s: s.address)



# ------------------------------------------------------------------ the Hub client and the token

def redact(text: str, secrets) -> str:
    """Remove every secret from a message."""
    out = str(text)
    for secret in sorted((x for x in secrets if x), key=len, reverse=True):
        out = out.replace(secret, "[removed]")
    return out


def check_dependencies(importer=None, hub: bool = True) -> None:
    """Refuse, printing the install line, when Pillow or (with `hub`) huggingface_hub cannot be imported. A packed
    build does not use the host, so it asks for Pillow only."""
    importer = importer or importlib.import_module
    missing = []
    for module, package in (("huggingface_hub", "huggingface_hub"), ("PIL", "Pillow")):
        if module == "huggingface_hub" and not hub:
            continue
        try:
            importer(module)
        except ImportError:
            missing.append(package)
    if missing:
        raise ReleaseError(f"this command needs {' and '.join(missing)}, which cannot be imported; install with: "
                           f"{INSTALL_LINE}")


class RevisionConflict(Exception):
    """The Hub refused a commit because the branch moved past the revision the commit was based on."""


class HubClient:
    """The calls to the Hugging Face Hub that the command needs: who the token belongs to, commit files,
    read file sizes and digests, read the time of each file's last commit, read one file, and ask the Hub to validate
    a card's text. Every call goes to the settings' dataset repository on its branch.

    A commit holds only files to add or replace: the client builds no other kind of operation, and has no call that
    deletes, moves or copies a file. Tests pass a recording stand-in with the same methods. The shape of the Hub's
    whoami answer and of its large-file digests follows the package and the Hub as understood; the first live run
    checks them."""

    def __init__(self, token, repository, branch, api=None):
        self._token, self.repository, self.branch = token, repository, branch
        if api is None:
            from huggingface_hub import HfApi
            api = HfApi(token=token)   # explicit: the package's own token lookup is never used
        self._api = api

    def _fail(self, what, exc):
        raise ReleaseError(redact(f"Hugging Face {what} failed: {type(exc).__name__}: {str(exc)[:300]}", [self._token]))

    def whoami(self) -> dict:
        try:
            return self._api.whoami(token=self._token)
        except Exception as exc:
            self._fail("whoami", exc)

    def head_revision(self) -> str:
        """The commit hash the branch points to now."""
        try:
            return self._api.repo_info(self.repository, repo_type="dataset", revision=self.branch,
                                       token=self._token).sha
        except Exception as exc:
            self._fail("revision lookup", exc)

    def commit(self, files, message, parent_commit=None) -> None:
        """One commit that adds or replaces `files`: a list of (path in the repository, Path or bytes).

        With `parent_commit`, the Hub refuses the commit when the branch has moved past that revision; the refusal
        is raised as RevisionConflict."""
        from huggingface_hub import CommitOperationAdd
        ops = [CommitOperationAdd(path_in_repo=path, path_or_fileobj=source if isinstance(source, bytes) else Path(source))
               for path, source in files]
        try:
            info = self._api.create_commit(repo_id=self.repository, repo_type="dataset", operations=ops,
                                           commit_message=message, revision=self.branch, token=self._token,
                                           parent_commit=parent_commit)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if parent_commit is not None and status in (409, 412):
                raise RevisionConflict(redact(f"the branch moved after revision {parent_commit}: {str(exc)[:300]}",
                                              [self._token]))
            self._fail("commit", exc)
        if parent_commit is not None:
            # Guard 1: the package's pre-upload step sets `_remote_oid` (a private attribute of the pinned
            # huggingface_hub 1.31.0) on an add whose path already exists on the Hub, and create_commit then drops
            # the add when it equals the local file (`_remote_oid == _local_oid`). Such an add may have been dropped as
            # a no-op, with no parent check, even when the history looks like a fresh child of `parent_commit`. An add
            # whose `_remote_oid` differs replaces the file with other bytes and is checked below as a new child.
            if any(getattr(op, "_remote_oid", None) is not None and op._remote_oid == op._local_oid for op in ops):
                raise ReleaseError(f"this call made no commit on top of revision {parent_commit}: the file already "
                                   "existed on the Hub when the commit was prepared (an identical file may have been "
                                   "committed meanwhile); nothing was committed by this call")
            self._require_new_child(getattr(info, "oid", None), parent_commit)

    def _require_new_child(self, oid, parent_commit) -> None:
        """The package drops an add whose bytes equal the remote file and, when nothing is left, returns the current
        head with no parent check. So a commit made with `parent_commit` is accepted only when the commit list shows
        the returned commit as the newest one, directly on top of `parent_commit`."""
        try:
            ids = [c.commit_id for c in self._api.list_repo_commits(
                self.repository, repo_type="dataset", revision=oid, token=self._token)[:2]] if oid else []
        except Exception as exc:
            self._fail("commit list", exc)
        if ids != [oid, parent_commit]:
            raise ReleaseError(f"this call made no commit on top of revision {parent_commit}: the Hub answered "
                               "with a commit that is not directly on top of it (an identical file may have been "
                               "committed meanwhile); nothing was committed by this call")

    @staticmethod
    def _entry(item) -> dict:
        lfs = getattr(item, "lfs", None)
        return {"size": item.size, "sha256": lfs.sha256 if lfs is not None else None}

    def file_info(self, paths) -> dict:
        """{path: {"size", "sha256"}} for each path that exists. sha256 is None when the Hub reports none."""
        try:
            items = self._api.get_paths_info(self.repository, list(paths), repo_type="dataset",
                                             revision=self.branch, token=self._token)
        except Exception as exc:
            self._fail("file lookup", exc)
        return {item.path: self._entry(item) for item in items if hasattr(item, "size")}

    def list_files(self, prefix) -> dict:
        """{path: {"size", "sha256"}} for every file under the folder `prefix`; empty when the folder does not exist."""
        from huggingface_hub.errors import EntryNotFoundError
        try:
            items = list(self._api.list_repo_tree(self.repository, path_in_repo=prefix.rstrip("/"), recursive=True,
                                                  repo_type="dataset", revision=self.branch, token=self._token))
        except EntryNotFoundError:
            return {}
        except Exception as exc:
            self._fail("file list", exc)
        return {item.path: self._entry(item) for item in items if hasattr(item, "size")}

    def last_commit_times(self, paths) -> dict:
        """{path: UTC time of the file's last commit, as YYYY-MM-DDTHH:MM:SSZ} for each path that exists; a missing
        path is left out. The Hub answers at most 50 results to one call, so the paths go in batches of
        PATHS_PER_CALL and the answers are combined before any caller chooses a time. The command only adds or
        replaces a file, so a release file's last commit is the commit that last added it."""
        paths, found = list(paths), {}
        for start in range(0, len(paths), PATHS_PER_CALL):
            try:
                items = self._api.get_paths_info(self.repository, paths[start:start + PATHS_PER_CALL], expand=True,
                                                 repo_type="dataset", revision=self.branch, token=self._token)
            except Exception as exc:
                self._fail("last-commit lookup", exc)
            for item in items:
                if not hasattr(item, "size"):
                    continue
                last = getattr(item, "last_commit", None)
                if last is None or getattr(last, "date", None) is None:
                    raise ReleaseError(f"Hugging Face gave no last commit for {item.path}")
                found[item.path] = last.date.astimezone(dt.timezone.utc).strftime(INDEX_TIME_FORMAT)
        return found

    def read(self, path):
        """The file's bytes with the token, or None when the repository has no such file."""
        from huggingface_hub.errors import EntryNotFoundError
        with tempfile.TemporaryDirectory(prefix="world-release-read-") as tmp:
            try:
                got = self._api.hf_hub_download(self.repository, path, repo_type="dataset", revision=self.branch,
                                                token=self._token, local_dir=tmp, force_download=True)
            except EntryNotFoundError:
                return None
            except Exception as exc:
                self._fail(f"read of {path}", exc)
            return Path(got).read_bytes()

    def validate_card(self, text) -> None:
        """Ask the Hub whether it accepts the card's text (the package's own validation call). It sends the text and
        no token, and writes nothing to the repository. A card the Hub refuses, and a call that fails for any other
        reason, are both the command's own refusal: a card the Hub has not accepted is never written."""
        from huggingface_hub import DatasetCard
        try:
            DatasetCard(text).validate()
        except ValueError as exc:
            raise ReleaseError(redact(f"Hugging Face refused the card: {str(exc)[:500]}", [self._token]))
        except Exception as exc:
            raise ReleaseError(redact(f"the card could not be validated by Hugging Face ({type(exc).__name__}: "
                                      f"{str(exc)[:300]}); nothing is written without that check", [self._token]))


def hub_from_env(settings: dict, environ=None) -> HubClient:
    """The client for the settings' repository, with the token read only from the environment variable HF_TOKEN."""
    env = os.environ if environ is None else environ
    token = env.get(TOKEN_VAR)
    if not token:
        raise ReleaseError(f"{TOKEN_VAR} must be set in the environment to write to the repository")
    return HubClient(token, settings["host"]["repository"], settings["host"]["branch"])


def anonymous_hub(settings: dict) -> HubClient:
    """The client for the settings' repository that makes every call with no login: the token value False is passed
    on to each call, so neither HF_TOKEN nor a saved login is used. Only the dry run of `readme` reads with it."""
    return HubClient(False, settings["host"]["repository"], settings["host"]["branch"])


def token_can_write(who: dict, repository: str) -> bool:
    """Whether the whoami answer of a token allows writing to the repository (an unreadable answer says no)."""
    owner = repository.split("/")[0]
    auth = (who.get("auth") or {}).get("accessToken") or {}
    role = auth.get("role")
    if owner != who.get("name"):
        return False        # organization membership is no proof of write access; only the token owner's own repositories
    if role == "write":
        return True
    if role == "fineGrained":
        for scope in (auth.get("fineGrained") or {}).get("scoped") or []:
            entity = scope.get("entity") or {}
            if "repo.write" not in (scope.get("permissions") or []):
                continue
            if entity.get("name") == repository and entity.get("type") == "dataset":
                return True
            if entity.get("name") == owner and entity.get("type") in ("user", "org"):
                return True
    return False


def require_repo_token(settings: dict, hub) -> None:
    """Refuse unless the token belongs to a user who can write to the settings' repository."""
    if hub is None:
        raise ReleaseError(f"no token: set {TOKEN_VAR} to write to the repository")
    repository = settings["host"]["repository"]
    who = hub.whoami()
    if repository.split("/")[0] != who.get("name"):
        raise ReleaseError(f"the token (user {who.get('name')!r}) cannot write to {repository}: the repository is not "
                           "owned by the token's own user, and organization membership is not accepted as proof of "
                           "write access; use a repository under the token owner's own name")
    if not token_can_write(who, repository):
        raise ReleaseError(f"the token (user {who.get('name')!r}) cannot write to {repository}; "
                           "make a fine-grained token with write access to that repository")


def remote_sha256(settings: dict, path: str, entry: dict, fetch):
    """The SHA-256 of a repository file: the Hub's digest when it reports one, else the hash of the file's bytes
    fetched with no login (None when that fetch does not answer 200)."""
    if entry.get("sha256"):
        return entry["sha256"]
    url = file_url(settings, path)
    status, _ctype, body = fetch([url])[url]
    return sha256_bytes(body) if status == 200 else None


# ------------------------------------------------------------------ the picture record

@dataclass
class Item:
    address: str
    source: Path
    sha256: str
    size: int


@dataclass
class Plan:
    add: list[Item] = field(default_factory=list)
    replace: list[Item] = field(default_factory=list)
    same: list[Item] = field(default_factory=list)
    unused: list[str] = field(default_factory=list)   # addresses the world no longer uses; they stay


def pictures_record_file(world_dir) -> Path:
    return Path(world_dir) / "published" / "pictures.json"


def read_record(world_dir) -> dict:
    """{address: {"sha256", "size", "uploaded"}} from published/pictures.json; empty before the first upload."""
    path = pictures_record_file(world_dir)
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("pictures", {})


def write_record(world_dir, record: dict) -> None:
    """Write the record whole through a temporary file, so a broken write never leaves half a record."""
    path = pictures_record_file(world_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"pictures": record}, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def sync_pictures(slots, record: dict, overrides=None) -> Plan:
    """The plan of pictures to add, replace and keep against the record. Nothing is written or removed."""
    overrides = dict(overrides or {})
    addresses = {s.address for s in slots}
    stray = sorted(set(overrides) - addresses)
    if stray:
        raise ReleaseError(f"an override names an address the world does not have: {stray[0]}")
    plan = Plan()
    for s in sorted(slots, key=lambda s: s.address):
        src = Path(overrides.get(s.address) or s.path)
        if not src.is_file():
            raise ReleaseError(f"the picture {src} for {s.address} is missing")
        if src.suffix.lower() != ".png":
            raise ReleaseError(f"{src} is not a PNG file; linked pictures are the original PNG bytes")
        item = Item(s.address, src, sha256_file(src), src.stat().st_size)
        entry = record.get(s.address)
        if entry is None:
            plan.add.append(item)
        elif entry["sha256"] != item.sha256:
            plan.replace.append(item)
        else:
            plan.same.append(item)
    plan.unused = sorted(set(record) - addresses)
    return plan


def apply_plan(plan: Plan, hub, settings: dict, world_dir, log=print, fetch=None) -> list[Item]:
    """Commit each added or replaced picture, at most FILES_PER_COMMIT per commit, and write the record after each.

    Before a commit, the Hub is asked for the size and SHA-256 of each pending name (when it reports no SHA-256 the
    file is fetched with no login and hashed). A picture already there with the source's bytes (a run stopped after the
    commit and before the record) is recorded without a second upload. New entries are recorded as not yet verified
    anonymously. The command builds no delete operation."""
    fetch = fetch or check_addresses
    record = read_record(world_dir)
    prefix = settings["pictures"]["prefix"]
    done = []
    replaced = {i.address for i in plan.replace}
    pending = sorted(plan.add + plan.replace, key=lambda i: i.address)
    for start in range(0, len(pending), FILES_PER_COMMIT):
        chunk = pending[start:start + FILES_PER_COMMIT]
        names = {it.address: f"{prefix}/{it.address}" for it in chunk}
        have = hub.file_info(list(names.values()))
        send = []
        for it in chunk:
            entry = have.get(names[it.address])
            if entry is not None and entry["size"] == it.size \
                    and remote_sha256(settings, names[it.address], entry, fetch) == it.sha256:
                log(f"{names[it.address]} is already in the repository with these bytes; recorded without an upload")
            else:
                send.append((names[it.address], it.source))
        if send:
            hub.commit(send, f"Add {len(send)} pictures" if len(send) > 1 else f"Add {send[0][0]}")
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for it in chunk:
            entry = {"sha256": it.sha256, "size": it.size, "verified": False, "uploaded": now}
            if it.address in replaced:
                entry["replaced"] = True
            record[it.address] = entry
            done.append(it)
        write_record(world_dir, record)
    return done


def choose_sample(unverified: dict, rng=random) -> list[str]:
    """From the addresses not yet verified: twenty chosen at random, and every replaced one up to twenty."""
    new = sorted(a for a, e in unverified.items() if not e.get("replaced"))
    changed = sorted(a for a, e in unverified.items() if e.get("replaced"))
    return rng.sample(new, min(SAMPLE_SIZE, len(new))) + changed[:SAMPLE_SIZE]


# ------------------------------------------------------------------ anonymous address checks

def check_addresses(urls, timeout=30):
    """{url: (HTTP status, content type, body bytes)} fetched without any login; a failure gives (status or None, error text, b"")."""
    results = {}
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": "Anima research agent"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                results[url] = (r.status, r.headers.get("Content-Type", ""), r.read())
        except urllib.error.HTTPError as e:
            results[url] = (e.code, e.headers.get("Content-Type", "") if e.headers else "", b"")
            e.close()
        except Exception as e:  # network errors are findings, not crashes
            results[url] = (None, f"{type(e).__name__}: {e}", b"")
    return results


def wait_for_addresses(urls, expected, minutes=10, every=30, log=print, sleep=time.sleep, fetch=check_addresses):
    """Retry every `every` seconds until each address answers 200 with the expected bytes or the time is up.

    `expected` is the bytes every address must serve, or a dict of url -> bytes.
    Returns {url: (status, content type, bytes equal, seconds)}."""
    deadline = time.monotonic() + minutes * 60
    start = time.monotonic()
    final = {}
    pending = list(urls)
    while True:
        for url, (status, ctype, body) in fetch(pending).items():
            want = expected[url] if isinstance(expected, dict) else expected
            final[url] = (status, ctype, body == want, round(time.monotonic() - start))
            log(f"{url} -> {status} {ctype} bytes-equal={body == want} after {final[url][3]}s")
        pending = [u for u in urls if not (final[u][0] == 200 and final[u][2])]
        if not pending or time.monotonic() + every > deadline:
            return final
        sleep(every)


# ------------------------------------------------------------------ logins (tag-source only)

def require_login(repository: str, run=default_run) -> str:
    """The active GitHub login must be the owner of the repository about to be written."""
    owner = repository.split("/")[0]
    login = _must(run, ["gh", "api", "user", "--jq", ".login"]).strip()
    if login.lower() != owner.lower():
        raise ReleaseError(f"the active GitHub login is {login!r} but {repository} belongs to {owner!r}; "
                           f"log the GitHub tool in as {owner} first")
    return login


def origin_repository(world_dir: Path, run=default_run) -> str:
    url = _must(run, ["git", "remote", "get-url", "origin"], cwd=world_dir).strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        raise ReleaseError(f"the world folder's origin is not a GitHub address: {url}")
    return f"{m.group(1)}/{m.group(2)}"


# ------------------------------------------------------------------ readme command

def move_old_list(world_dir, settings: dict, listed: dict, history, run) -> list:
    """The record file's versions made from the version list of an old card ({tag: {"commit", "files"}}). Writes
    nothing. A version's files are the listed names, sizes and SHA-256 values; its source commit is the listed one or,
    when the card lists none, the commit of the source repository's remote tag of that name; its publish time is the
    latest of the last commits of its files on the host (`history.last_commit_times`). Refuses when a version lists
    no file, when a listed file is not on the host, when a version has no source commit to take, when a tag is the
    record file's name, or when two versions get one publish time."""
    folder_of = {tag: tag_folder(settings, tag) for tag in listed}
    for tag, entry in sorted(listed.items()):
        check_tag(tag)
        if not entry["files"]:
            raise ReleaseError(f"the card lists {tag} with no file; publish never writes such an entry, so this "
                               "card was not written by this command; nothing written")
    times = history.last_commit_times([folder_of[tag] + f["name"] for tag, e in sorted(listed.items()) for f in e["files"]])
    versions = []
    for tag, entry in sorted(listed.items()):
        stamps = []
        for f in entry["files"]:
            stamp = times.get(folder_of[tag] + f["name"])
            if stamp is None:
                raise ReleaseError(f"{f['name']} of the listed tag {tag} is missing from the repository, so it has no "
                                   "commit to take the publish time from; nothing written")
            stamps.append(stamp)
        commit = entry["commit"] or remote_tag_commit(world_dir, tag, run)
        if commit is None:
            raise ReleaseError(f"the card lists {tag} without a source commit and the source repository has no "
                               f"remote tag {tag} to take it from; run tag-source or fix the listing first")
        versions.append({"tag": tag, "published": max(stamps), "source_commit": commit,
                         "files": [{"name": f["name"], "size": f["size"], "sha256": f["sha256"]} for f in entry["files"]]})
    return parse_index(render_index(versions))        # the same checks as a read: what is written can be read


def published_versions(world_dir, settings: dict, read, history, run):
    """(versions, moved): the published versions and whether they come from a move. `read(path)` gives a host file's
    bytes or None. When the record file exists the versions come from it and the card is not read. With no record
    file and no old list on the card (no card, or one `parse_readme` reads as empty) there is no version. With no
    record file and an old list on the card, the list is moved (`move_old_list`); the caller writes the result."""
    raw = read(index_path(settings))
    if raw is not None:
        return parse_index(raw), False
    card = read(README)
    listed = parse_readme(card.decode("utf-8", errors="replace") if card is not None else "")
    if not listed:
        return [], False
    return move_old_list(world_dir, settings, listed, history, run), True


def write_card_and_index(settings: dict, card: dict, hub, versions: list, head: str, message: str, current) -> str:
    """The one place that commits a card or a record file. Renders the card from `versions`, has the Hub validate
    its exact text, and makes one commit on top of the Hub revision `head` (the Hub refuses when the branch moved, so
    another writer's change is never overwritten). The commit holds each of the two files only when its bytes differ
    from `current`, the pair (card bytes, record file bytes) as read at `head`, either of them None for a missing
    file; the record file is written only when there is a version and the recorded versions differ from it.
    Afterwards both files are read back with the token and must equal what was written. Returns the card's text."""
    text = render_readme(settings, card, versions)
    hub.validate_card(text)
    card_now, index_now = current
    body = text.encode("utf-8")
    files = []
    if versions and (index_now is None or parse_index(index_now) != parse_index(render_index(versions))):
        files.append((index_path(settings), render_index(versions)))
    if card_now != body:
        files.append((README, body))
    if not files:
        return text
    try:
        hub.commit(files, message, parent_commit=head)
    except RevisionConflict as exc:
        raise ReleaseError(f"the repository changed while this run was working ({exc}); nothing was written and "
                           "nothing was removed locally; run the same command again") from None
    for path, data in files:
        if hub.read(path) != data:
            raise ReleaseError(f"the {path} was committed but does not read back as it was written")
    return text


class _LazyHistory:
    """The client with no login for the history of files, made only when a move needs it."""

    def __init__(self, settings):
        self._settings, self._client = settings, None

    def last_commit_times(self, paths):
        if self._client is None:
            self._client = anonymous_hub(self._settings)
        return self._client.last_commit_times(paths)


def _read_state(world_dir, settings, hub, run):
    """The Hub revision first, then the card, the record file and the published versions as of that revision (a move
    when the versions come from an old list). Returns (head, (card bytes, record file bytes), versions, moved)."""
    head = hub.head_revision()
    held = {README: hub.read(README), index_path(settings): hub.read(index_path(settings))}
    versions, moved = published_versions(world_dir, settings, held.__getitem__, hub, run)
    return head, (held[README], held[index_path(settings)]), versions, moved


def cmd_readme(world_dir, apply=False, hub=None, fetch=check_addresses, log=print, minutes=10, every=30,
               sleep=time.sleep, run=default_run, reader=None) -> str:
    """Write the repository's card (README.md) whole from release.json, the world file and the record file of
    published versions. Without `apply` it reads the card and the record file with no login, prints what it would do
    and the full text, and commits nothing; on a world whose card still holds an old version list and whose
    repository has no record file, it reads the files' history with no login (`reader`, or the client made for the
    purpose) and prints the record file it would write too. With `apply` it checks the card's source first, then
    the token, reads the Hub revision, the card and the record file (moving an old list into the record file when
    there is no record file), checks the files of the newest version on the host, and commits the card and, when it
    changes, the record file in one commit on top of that revision, so a change made meanwhile is never overwritten.
    A card and record file that are already current are left alone. The anonymous fetch that confirms the written
    card is retried like the picture check."""
    world_dir = Path(world_dir)
    settings = load_settings(world_dir, HOST_BLOCKS, "`readme`")
    repository = settings["host"]["repository"]
    card, warnings = load_card(world_dir, settings)
    for w in warnings:
        log(f"warning: {w}")
    index_name = index_path(settings)
    if not apply:
        urls = [file_url(settings, README), file_url(settings, index_name)]
        got = fetch(urls)
        status, ctype, body = got[urls[0]]
        if status not in (200, 404):
            raise ReleaseError(f"the current {README} of {repository} could not be read with no login "
                               f"(status {status}, {ctype})")
        istatus, ictype, ibody = got[urls[1]]
        if istatus not in (200, 404):
            raise ReleaseError(f"the record file {index_name} of {repository} could not be read with no login "
                               f"(status {istatus}, {ictype})")
        current = body if status == 200 else None
        held = {README: current, index_name: ibody if istatus == 200 else None}
        versions, moved = published_versions(world_dir, settings, held.__getitem__, reader or _LazyHistory(settings), run)
        text = render_readme(settings, card, versions)
        mature = f"tag {MATURE_TAG}: {'yes' if settings['host']['mature'] else 'no'}"
        if moved:
            log(f"dry run: would write the record file {index_name} from the old version list of the card and "
                f"rewrite the card of {repository} in one commit ({mature}); nothing committed (pass --apply to "
                f"commit). The record file would be:\n{render_index(versions).decode('utf-8')}\nThe card would be:\n{text}")
            return text
        what = ("write the first card" if current is None
                else "leave the card, which is already current" if current == text.encode("utf-8") else "rewrite the card")
        log(f"dry run: would {what} of {repository} ({mature}); nothing committed (pass --apply to commit). "
            + (f"The record file exists and holds {len(versions)} version(s). " if held[index_name] is not None
               else "No record file exists. ")
            + f"The card would be:\n{text}")
        return text
    require_repo_token(settings, hub)
    head, current, versions, moved = _read_state(world_dir, settings, hub, run)
    newest = newest_version(versions)
    if newest is not None:
        _check_host_files(settings, hub, newest["tag"], _listing_files(newest), fetch, "record file")
    text = render_readme(settings, card, versions)
    if current[0] == text.encode("utf-8") and not moved:
        log(f"the {README} of {repository} is already current; nothing committed")
        return text
    message = (f"Move the published versions to {index_name} and rewrite {README}" if moved
               else f"Add {README}" if current[0] is None else f"Rewrite {README}")
    write_card_and_index(settings, card, hub, versions, head, message, current)
    url = file_url(settings, README)
    result = wait_for_addresses([url], text.encode("utf-8"), minutes, every, log, sleep, fetch)
    status, _ctype, same, _secs = result[url]
    if status != 200 or not same:
        raise ReleaseError(f"the {README} was committed, but served with no login it did not match within "
                           f"{minutes} minutes (status {status}); do not run readme again, check the repository")
    log(f"committed the {'first ' if current[0] is None else ''}{README} of {repository}"
        + (f" and the record file {index_name}" if moved else "") + "; served with no login it "
        "matches" + (f" and carries the tag {MATURE_TAG}" if settings["host"]["mature"] else ""))
    return text


# ------------------------------------------------------------------ pictures command

def metadata_keys(paths) -> Counter:
    """How many PNG files carry each embedded metadata key (key names only)."""
    from PIL import Image
    count: Counter = Counter()
    for p in paths:
        with Image.open(p) as im:
            keys = set(im.info) | ({"exif"} if im.getexif() else set())
        count.update(keys)
    return count


def cmd_pictures(world_dir, apply=False, overrides=None, hub=None, fetch=check_addresses, minutes=10, every=30,
                 log=print, sleep=time.sleep, rng=random) -> Plan:
    world_dir = Path(world_dir)
    settings = load_settings(world_dir, HOST_BLOCKS, "`pictures`")
    slots = [s for s in all_slots(world_dir, settings) if s.kind in settings["pictures"]["linked_kinds"]]
    plan = sync_pictures(slots, read_record(world_dir), overrides)
    log(f"{len(plan.add)} to add, {len(plan.replace)} to replace, {len(plan.same)} unchanged, "
        f"{len(plan.unused)} no longer used by the world (kept)")
    keys = metadata_keys(i.source for i in plan.add + plan.replace)
    log(f"PNG metadata keys in files to publish: {len(keys)} " +
        ("(" + ", ".join(f"{k}={n}" for k, n in sorted(keys.items())) + ")" if keys else "(none)"))
    other = sorted(set(keys) - TECHNICAL_KEYS)
    if other:
        log(f"keys beyond the technical ones: {other}")
    if not apply:
        log("dry run: nothing uploaded (pass --apply to upload)")
        return plan
    require_repo_token(settings, hub)
    require_mature_readme(settings, fetch)
    done = apply_plan(plan, hub, settings, world_dir, log, fetch)
    record = read_record(world_dir)
    sources = {i.address: i.source for i in plan.add + plan.replace + plan.same}
    unverified = {a: e for a, e in record.items() if e.get("verified") is False and a in sources}
    base = base_address(settings)
    expected = {base + a: sources[a].read_bytes() for a in choose_sample(unverified, rng)}
    if expected:
        result = wait_for_addresses(list(expected), expected, minutes, every, log, sleep, fetch)
        good = [u[len(base):] for u, (st, _, eq, _) in result.items() if st == 200 and eq]
        for a in good:
            record[a]["verified"] = True
            record[a].pop("replaced", None)
        if good:
            write_record(world_dir, record)
        bad = [u for u, (st, _, eq, _) in result.items() if not (st == 200 and eq)]
        if bad:
            raise ReleaseError(f"{len(bad)} sampled addresses did not serve the uploaded bytes: {bad[:3]}")
    log(f"committed {len(done)} pictures; {len(expected)} sampled addresses serve the uploaded bytes with no login")
    return plan


# ------------------------------------------------------------------ build

def convert_to_webp(src: Path, dest: Path, quality: int = DEFAULT_WEBP_QUALITY) -> None:
    """Lossy WebP at dest, mode kept, EXIF orientation applied; src is only read."""
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im.load()
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "RGBA"):
            has_alpha = "A" in im.getbands() or "transparency" in im.info
            im = im.convert("RGBA" if has_alpha else "RGB")
        im.save(dest, "WEBP", quality=quality, lossless=False, method=4)


def _set(world: dict, locator: tuple, value) -> None:
    node = world
    for k in locator[:-1]:
        node = node[k]
    node[locator[-1]] = value


def git_state(world_dir: Path):
    """(commit, changed): the world folder's HEAD and whether tracked files differ from it."""
    c = default_run(["git", "rev-parse", "HEAD"], cwd=world_dir)
    if c.returncode != 0:
        return None, True
    s = default_run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=world_dir)
    return c.stdout.strip(), bool(s.returncode != 0 or s.stdout.strip())




def release_dir(world_dir: Path, tag: str) -> Path:
    return Path(world_dir) / "exports" / "releases" / tag


def zip_date(manifest: dict) -> tuple:
    """The members' date: the manifest's export time, else now."""
    try:
        d = dt.datetime.strptime(manifest["exportedAt"][:19], "%Y-%m-%dT%H:%M:%S")
        return d.timetuple()[:6]
    except (KeyError, ValueError):
        return dt.datetime.now().timetuple()[:6]


def strip_audit_keys(world: dict, world_raw: bytes) -> bytes:
    """The world bytes to pack: each storyTriggers entry loses the audit-only keys. A world with none of those keys
    is packed byte for byte as given."""
    triggers = world.get("storyTriggers")
    if not isinstance(triggers, list) or not any(
            isinstance(t, dict) and any(k in t for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS) for t in triggers):
        return world_raw
    for t in triggers:
        if isinstance(t, dict):
            for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS:
                t.pop(k, None)
    return (json.dumps(world, indent=2, ensure_ascii=False) + chr(10)).encode("utf-8")


def write_archive(world_path: Path, manifest_path: Path, assets: Path, out: Path) -> Path:
    """The one writer of the .sbworld format: a stored zip with the manifest first, then the world file, the assets
    folder entry and the asset files. Line endings are LF. The manifest is packed as given and never rewritten. An
    existing output is refused; a failed write removes only the file this call created."""
    world, world_raw = sbtool.load_json(world_path)
    world_raw = strip_audit_keys(world, world_raw)
    manifest, manifest_raw = sbtool.load_json(manifest_path)
    if out.exists():
        raise sbtool.ToolError(f"refusing to build: output exists: {out}")
    sbtool.check_asset_files(manifest, assets)
    counts = sbtool.derived_counts(manifest, world)
    if counts != manifest.get("counts"):
        diff = {k: (manifest.get("counts", {}).get(k), v)
                for k, v in counts.items() if manifest.get("counts", {}).get(k) != v}
        raise sbtool.ToolError(f"manifest.counts disagrees with the data (recorded, computed): {diff}")
    missing = sbtool.missing_assets(manifest, world_raw)
    if missing != manifest.get("missingAssets"):
        raise sbtool.ToolError(f"manifest.missingAssets is {manifest.get('missingAssets')} but "
                               f"{missing} referenced asset ids have no bundledAssets entry")
    date = zip_date(manifest)

    def info(name: str) -> zipfile.ZipInfo:
        zi = zipfile.ZipInfo(name, date_time=date)
        zi.compress_type = zipfile.ZIP_STORED
        zi.create_system = 0
        return zi

    owned = False
    try:
        try:
            fh = open(out, "xb")  # exclusive: fails if the output appeared since the check above
        except FileExistsError:
            raise sbtool.ToolError(f"refusing to build: output exists: {out}")
        owned = True
        with fh, zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr(info("manifest.json"), manifest_raw)
            zf.writestr(info("world.json"), world_raw)
            d = info("assets/")
            d.external_attr = 16
            zf.writestr(d, b"")
            for name in sorted(p.name for p in assets.iterdir()):
                zf.writestr(info(f"assets/{name}"), (assets / name).read_bytes())
    except BaseException:
        if owned:  # only remove what this call created
            out.unlink(missing_ok=True)
        raise
    print(f"built {out} ({len(manifest.get('bundledAssets', []))} assets, missingAssets={manifest.get('missingAssets')})")
    return out


# ------------------------------------------------------------------ the audit gate, the stale check, subset packages

def _refused(call, *args, **kw):
    """Run an audit or builder function whose refusals end the run with a message (SystemExit); the release command
    reports such a refusal as its own."""
    try:
        return call(*args, **kw)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            raise ReleaseError(exc.code) from None
        raise


def audit_bytes(world: dict) -> bytes:
    """The bytes a world file is audited as when it is not read from disk: the serialisation the builder writes."""
    return (json.dumps(world, indent=2, ensure_ascii=False) + chr(10)).encode("utf-8")


def read_config(world_dir: Path, game_dir: Path) -> dict:
    """The world's settings file for the audit: config.json in the world folder, else beside the world file, else none."""
    for folder in (Path(world_dir), Path(game_dir)):
        path = folder / "config.json"
        if path.is_file():
            config = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                raise ReleaseError(f"{path.name} must hold one JSON object at its top level")
            return config
    return {}


def check_stale(world_dir: Path, art: dict, world: dict, label: str, game: str | None = None) -> None:
    """Refuse a stale world file: when the art settings hold a locations block, the built world file must list every
    configured location under every day segment and carry the menu background and thumbnail, as the builder's own
    mapping gives them. For a world of the shared sprite layout the world file's sprite sets must also be the ones the
    reader gives from the sprite folder's records, every picture checked again (`game` is the game the world file belongs to)."""
    if (art or {}).get("shared_layout"):
        import sprite_layout
        try:
            view = sprite_layout.checked_view(art["shared_layout"], world, game=game)     # the world folder that supplied the art view
        except SystemExit as e:        # a sprite folder record or picture that fails the reader's checks
            raise ReleaseError(f"{label}: the sprite folder fails the reader's checks, so no sprite of the world file can be shipped: {e}")
        stale = [c.get("cardId") for c, v in zip(world.get("characters", []), view.get("characters", []))
                 if isinstance(c.get("cardId"), str) and c.get("spriteSets") != v.get("spriteSets")]
        if stale:
            raise ReleaseError(f"{label} is stale: the sprite sets of {stale} are not the ones the sprite folder's records give. Rebuild it "
                               "with the world builder (build_world.py --world <world folder>) before building a release.")
    block = (art or {}).get("locations")
    if not block:
        return
    from build_world import location_layout, menu_image_path  # the builder's own mapping, so the two cannot drift
    expected, menu, thumbnail = _refused(location_layout, block)
    if block.get("menu_image"):
        _refused(menu_image_path, Path(world_dir), block["menu_image"])  # refuses a link or path leading out of the folder
    missing = []
    actual = world.get("locations") or {}
    if set(actual) != set(expected):
        missing.append(f"locations segments {sorted(actual)}, expected {sorted(expected)}")
    for seg, entries in expected.items():
        have = actual.get(seg, [])
        want = [(e["name"], e["url"]) for e in entries]
        got = [(e.get("name"), e.get("url")) for e in have]
        if got == want:
            continue
        if len(got) != len(want):
            missing.append(f"{seg}: {len(got)} entries, expected {len(want)}")
        missing += [f"{n} in {seg} (missing)" for n, _ in want if n not in {g for g, _ in got}]
        missing += [f"{n} in {seg} (unexpected)" for n, _ in got if n not in {w for w, _ in want}]
        missing += [f"{n} in {seg} (image {u}, expected {dict(want)[n]})" for n, u in got
                    if n in dict(want) and u != dict(want)[n]]
        if not any(seg in m for m in missing):
            missing.append(f"{seg}: entries are out of order or repeated")
    for key, want in (("mainMenuBackground", menu), ("mainMenuBackgroundThumbnail", thumbnail)):
        if world.get(key) != want:
            missing.append(f"{key} (is {world.get(key)!r}, expected {want!r})")
    if missing:
        shown = ", ".join(missing[:12]) + (f" and {len(missing) - 12} more" if len(missing) > 12 else "")
        raise ReleaseError(f"{label} is stale: it lacks or mismatches {shown}. Rebuild it with the world builder "
                           "(build_world.py --world <world folder>) before building a release.")


def select(world_dir: Path, world: dict, art: dict, characters, locations, strip: bool = True) -> dict:
    """The world file cut down to the listed character ids and location slugs (None keeps everything). A character
    is named by the `cardId` the builder writes into the tracked world file. With strip (the default) the audit-only
    keys are left out (an event's `kind` and `justification`, a character's `cardId`); the audit itself reads the cut
    file with them (strip=False)."""
    out = copy.deepcopy(world)
    if characters is not None:
        names = {c["cardId"]: c.get("name") for c in out.get("characters", []) if c.get("cardId")}
        unknown = [c for c in characters if c not in names]
        if unknown:
            raise ReleaseError(f"no such character id(s): {unknown}; known: {sorted(names)}")
        out["characters"] = [c for c in out["characters"] if c.get("cardId") in characters]
    if locations is not None:
        known = ((art or {}).get("locations") or {}).get("entries", {})
        unknown = [s for s in locations if s not in known]
        if unknown:
            raise ReleaseError(f"no such location slug(s): {unknown}; known: {sorted(known)}")
        names = {f"{s}_{seg.lower()}" for s in locations for seg in out.get("locations", {})}
        out["locations"] = {seg: [e for e in lst if e["name"] in names] for seg, lst in out.get("locations", {}).items()}
    if strip:
        for t in out.get("storyTriggers", []):
            for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS:
                t.pop(k, None)
        for c in out.get("characters", []):
            c.pop("cardId", None)
    return out


def shipped_differences(audited: dict, shipped: dict) -> list[str]:
    """Where the shipped world file differs from the audited one by anything but the audit-only keys (an event's
    kind and justification, a character's cardId), picture paths replaced by asset references or links and, for a
    character whose audited file has no `image`, a shipped `image` equal to the first sprite set's neutral."""
    problems = []

    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            drop = set(sbtool.AUDIT_ONLY_TRIGGER_KEYS) if path.startswith("storyTriggers[") and "." not in path else set()
            if path.startswith("characters[") and "." not in path:
                drop = {"cardId"}
            for k in sorted(set(a) | set(b)):
                sub = f"{path}.{k}" if path else k
                if k in drop and k not in b:
                    continue
                if k == "image" and k not in a and path.startswith("characters[") and "." not in path and k in b \
                        and b[k] == ((b.get("spriteSets") or [{}])[0].get("expressions") or {}).get("neutral"):
                    continue   # no `image` key: the build gives the character the first set's neutral
                if k not in a or k not in b:
                    problems.append(f"{sub}: present only in the {'audited' if k in a else 'shipped'} file")
                else:
                    walk(a[k], b[k], sub)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                problems.append(f"{path}: {len(a)} entries audited, {len(b)} shipped")
            else:
                for i, (x, y) in enumerate(zip(a, b)):
                    walk(x, y, f"{path}[{i}]")
        elif a != b:
            is_ref = isinstance(b, str) and b.startswith((PREFIX, "http://", "https://")) and isinstance(a, str) and (
                a == "" or a.lower().endswith(IMAGE_EXTENSIONS) or a.startswith(PREFIX))
            if not is_ref:
                problems.append(f"{path}: audited {str(a)[:60]!r}, shipped {str(b)[:60]!r}")
    walk(audited, shipped, "")
    return problems


@dataclass
class Gate:
    """What a build was admitted by: the script report, and either the model report of the audited world file or the
    reason given for building without a model read."""
    script: Path
    model: Path | None
    without_model_read: str | None = None


def check_without_model_read(reason: str, subset: bool) -> None:
    """Refuse the reason for building without a model read before anything is written: it is one line holding one full
    sentence (the rule of a disposition) that the package report can hold as UTF-8, and a subset package, which has its
    own read, takes none."""
    import audit_world
    if subset:
        raise ReleaseError("--without-model-read is refused for a subset package, which has its own model read")
    try:
        reason.encode("utf-8")
    except UnicodeEncodeError:
        raise ReleaseError("the reason of --without-model-read cannot be written as UTF-8 (a byte of the argument "
                           "could not be decoded)") from None
    if reason.splitlines() != [reason] and reason:
        raise ReleaseError("the reason of --without-model-read must stand on one line, with no line break")
    if not audit_world.is_disposition(reason):
        raise ReleaseError("the reason of --without-model-read must be one full sentence of at least "
                           f"{audit_world.MIN_DISPOSITION_WORDS} words ending in a full stop")


def audit_gate(game_dir: Path, audited: bytes, config: dict, game: str, label: str, now, subset: bool = False,
               fleet=None, model_runner=None, without_model_read=None) -> Gate:
    """Both audit parts pass on the world file as it ships, before anything is staged. A waived check passes. A
    subset is audited as cut, so it needs a model read of its own bytes, which `fleet` (a fleet plugin folder) runs
    when the subset has none. `without_model_read`, a reason, takes the place of the model read only."""
    import audit_world
    script = _refused(audit_world.require_script_audit, game_dir, audited, config, now=now, label=label, game=game)
    if without_model_read is not None:
        return Gate(script, None, without_model_read.strip())
    if subset and fleet is not None and audit_world.model_read_problems(game_dir, audited)[1] is None:
        _refused(audit_world.model_read, game_dir, audited, fleet, now=now, runner=model_runner, label=label)
    return Gate(script, _refused(audit_world.require_model_read, game_dir, audited))


def audit_shipped(game_dir: Path, shipped: bytes, config: dict, game: str, label: str, now) -> Path:
    """The script audit on the exact bytes of the archive's world file. The event keys were checked on the audited
    file; the build strips them."""
    import audit_world
    return _refused(audit_world.require_script_audit, game_dir, shipped, config, now=now, game=game, event_keys=False,
                    label=label)


def write_package_report(game_dir: Path, archive: Path, exported_at: str, audited: bytes, gate: Gate, sprite_sources,
                         shipped, now, own_pictures=None) -> Path:
    """audit/<UTC timestamp>-package.txt, a new file: the archive's name, the export time, the digests of the audited
    and the shipped world file, the name and digest of each accepted report and, per character, the source picture
    of every sprite and of the character's own picture (`own_pictures`: name -> the path its `image` names)."""
    import audit_world
    data, report = shipped
    lines = [f"archive: {archive.name}", f"exported-at: {exported_at}", f"world-file-sha256: {audit_world.sha256(audited)}"]
    for label, path in (("script-report", gate.script), ("model-report", gate.model)):
        if path is None:
            lines.append(f"model-read: the build did not rely on a model read; reason: {gate.without_model_read}")
        else:
            lines.append(f"{label}: {path.name} sha256 {audit_world.sha256(path.read_bytes())}")
    lines += [f"shipped-world-sha256: {audit_world.sha256(data)}",
              f"shipped-script-report: {report.name} sha256 {audit_world.sha256(report.read_bytes())}",
              "shipped differs from the audited file only by: the event keys kind and justification, the character key "
              "cardId, picture paths replaced by asset references or links, and an `image` added to a character that had "
              "none, equal to the first sprite set's neutral (asserted before the build)",
              "sprites:"]
    for name, sets in sprite_sources.items():
        if not sets:
            lines.append(f"  {name}: no sprites")
        for set_name, expressions in sets.items():
            lines += [f"  {name} / {set_name} / {expression}: {source}" for expression, source in expressions.items()]
    lines += [f"  {name} / image: {source}" for name, source in (own_pictures or {}).items()]
    return audit_world.write_new(Path(game_dir) / "audit" / f"{audit_world.stamp(now)}-package.txt",
                                 "\n".join(lines) + "\n", numbered=True)


def build_release(world_dir, content, pictures, tag=None, now=None, characters=None, locations=None, fleet=None,
                  model_runner=None, unconverted=False, without_model_read=None) -> Path:
    """One .sbworld from two settings: the content version and linked or packed pictures. Returns the file.

    Before anything is written the world file must carry the export standard's required fields, must not be stale
    against the art settings' locations block, and must pass the script audit and the model read as it ships; the
    shipped file is audited again and may differ from the audited one only by the audit-only keys, the picture
    references and, for a character whose audited file has no `image`, a shipped `image` equal to the first sprite
    set's neutral. `characters` (ids) and `locations` (slugs) cut a small package for a trial import: always packed,
    given no tag, written to exports/trial/ with no record file, and audited as cut. `unconverted` packs each
    picture's own bytes (a packed build only). `without_model_read`, one full sentence on one line, builds without a
    passing model read and records the reason; it is refused for a subset. A new file in the game's audit folder
    records the build."""
    world_dir = Path(world_dir)
    subset = characters is not None or locations is not None
    if without_model_read is not None:
        check_without_model_read(without_model_read, subset)
    if pictures not in ("linked", "packed"):
        raise ReleaseError(f"pictures must be linked or packed, not {pictures!r}")
    if subset:
        if pictures != "packed":
            raise ReleaseError("a subset package is packed: it is made for a trial import and links no picture")
        if tag is not None:
            raise ReleaseError("a subset package takes no tag: it is never a release and `publish` cannot see it")
    else:
        if tag is None:
            raise ReleaseError("build needs --tag (only a subset package takes none)")
        check_tag(tag)
    if unconverted and pictures != "packed":
        raise ReleaseError("--unconverted packs each picture's own bytes in a packed build; a linked build links the originals")
    settings = load_settings(world_dir, HOST_BLOCKS if pictures == "linked" else (), "a linked build")
    when = now or dt.datetime.now(dt.timezone.utc)
    world_path = Path(world_dir) / settings["contents"][content]["world_file"] if content in settings["contents"] else None
    world = load_world(world_dir, settings, content)
    game_dir = world_path.parent
    game = game_dir.name
    config = read_config(world_dir, game_dir)
    import audit_world, sprite_layout
    try:
        sprite_layout.refuse_game_local(world_dir, game_dir)   # a layout beside the game file is refused: one origin for every reader
    except SystemExit as e:
        raise ReleaseError(str(e)) from None
    art = audit_world.read_art(world_dir, game_dir)
    label = f"{settings['contents'][content]['world_file']}" + (" (subset)" if subset else "")
    _refused(audit_world.require_export_fields, world, settings["contents"][content]["world_file"], art)
    check_stale(world_dir, art, world, settings["contents"][content]["world_file"], game=game)  # the full block, before any subset is cut
    src_bytes = world_path.read_bytes()  # the tracked file as it is on disk, so the digests of its reports match
    if subset:
        world = select(world_dir, world, art, characters, locations, strip=False)  # audited as cut, with the audit keys
        audited = audit_bytes(world)
    else:
        audited = src_bytes
    slots = picture_slots(world, world_dir)
    linked_kinds = set(settings["pictures"]["linked_kinds"]) if pictures == "linked" else set()
    # the one predicate for 'this build links pictures': a slot of a listed kind exists in this world
    has_links = bool(linked_kinds & {s.kind for s in slots})
    base = base_address(settings) if pictures == "linked" else ""
    if subset:
        out_dir = Path(world_dir) / "exports" / "trial"
        stem = f"{settings['name']}_{content}_trial_{audit_world.stamp(when)}"
    else:
        out_dir = release_dir(world_dir, tag)
        stem = f"{settings['name']}_{content}_{pictures}_{tag}"
    out, record_path = out_dir / f"{stem}.sbworld", out_dir / f"{stem}.record.json"
    for target in ((out,) if subset else (out, record_path)):
        if target.exists():
            raise ReleaseError(f"refusing to build: {target} exists")

    gate = audit_gate(game_dir, audited, config, game, label, when, subset, fleet, model_runner, without_model_read)

    pictures_record_sha256 = None
    if has_links:
        record = read_record(world_dir)
        for s in slots:
            if s.kind not in linked_kinds:
                continue
            if not s.path.is_file():
                raise ReleaseError(f"the picture {s.path} for {s.address} is missing")
            if s.path.suffix.lower() != ".png":
                raise ReleaseError(f"{s.path} is not a PNG file; linked pictures are the original PNG bytes")
            rec = record.get(s.address)
            if rec is None:
                raise ReleaseError(f"{s.address} is not in published/pictures.json; run `pictures --apply` first")
            if rec["sha256"] != sha256_file(s.path):
                raise ReleaseError(f"{s.address} in published/pictures.json differs from the world's picture {s.source}; "
                                   "publish it with `pictures --apply` first")
        pictures_record_sha256 = sha256_file(pictures_record_file(world_dir))

    sprite_sources = {c.get("name"): {s["name"]: dict(s["expressions"]) for s in c.get("spriteSets", [])}
                      for c in world.get("characters", [])}
    own_pictures = {c.get("name"): c["image"] for c in world.get("characters", [])
                    if isinstance(c.get("image"), str) and c["image"] and not c["image"].startswith(PREFIX)}
    audited_world = json.loads(audited.decode("utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    entries, conversions, by_key = [], [], {}
    staging_ctx = tempfile.TemporaryDirectory(prefix="world-release-")
    try:
        staging = Path(staging_ctx.name)
        assets = staging / "assets"
        assets.mkdir()
        for s in slots:
            if s.kind in linked_kinds:
                _set(world, s.locator, base + s.address)
                continue
            key = (s.source, s.asset_kind)
            if key not in by_key:
                if not s.path.is_file():
                    raise ReleaseError(f"the picture {s.path} is missing")
                ext = s.path.suffix.lower()
                if ext not in MIME:
                    raise ReleaseError(f"{s.path} is not an image type the package carries ({ext})")
                aid = str(uuid.uuid4())
                by_key[key] = aid
                convert = ext != ".webp" and not unconverted
                if convert:
                    ext = ".webp"
                entries.append({"id": aid, "path": f"assets/{aid}{ext}", "mime": MIME[ext], "kind": s.asset_kind})
                if convert:
                    conversions.append((s.path, assets / f"{aid}{ext}"))
                else:
                    shutil.copyfile(s.path, assets / f"{aid}{ext}")
            _set(world, s.locator, PREFIX + by_key[key])
        if conversions:
            with ThreadPoolExecutor(min(os.cpu_count() or 1, len(conversions))) as pool:
                list(pool.map(lambda a: convert_to_webp(*a), conversions))
        for c in world.get("characters", []):
            c.pop("cardId", None)
            sets = c.get("spriteSets") or []
            if not c.get("image") and sets and "neutral" in sets[0].get("expressions", {}):
                c["image"] = sets[0]["expressions"]["neutral"]  # an empty image takes the first set's neutral; an own picture stays
        for t in world.get("storyTriggers", []):
            for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS:
                t.pop(k, None)
        shipped = audit_bytes(world)  # exactly the bytes of the archive's world file
        differences = shipped_differences(audited_world, world)
        if differences:
            raise ReleaseError("the shipped world file differs from the audited one by more than the audit-only keys, "
                               "the picture references and an added `image` equal to the first sprite set's neutral; "
                               "nothing was built:\n  " + "\n  ".join(differences[:20]))
        shipped_report = audit_shipped(game_dir, shipped, config, game, label.replace("world.json", "world.json as packaged"), when)
        ids = {e["id"] for e in entries}
        manifest = {
            "format": "sandbox-world", "formatVersion": 2,
            "worldId": world["worldId"], "worldName": world["worldName"],
            "exportedAt": when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z",
            "counts": {"characters": len(world.get("characters", [])), "moods": len(world.get("moods", [])),
                       "bundledAudio": 0, "bundledAssets": len(entries)},
            "bundledMusic": [], "bundledAssets": entries,
            "missingAssets": len(sbtool.referenced_ids(shipped) - ids),  # a carried reference with no file counts here
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        (staging / "world.json").write_bytes(shipped)
        if pictures == "packed":   # refuse early when the staged members alone are over the limit; nothing is written yet
            check_packed_size(sum(p.stat().st_size for p in (staging / "manifest.json", staging / "world.json", *assets.iterdir())))
        write_archive(staging / "world.json", staging / "manifest.json", assets, out)
        if pictures == "packed":   # the written file's size is the figure the limit names; an oversized archive is not left to upload
            try:
                check_packed_size(out.stat().st_size)
            except ReleaseError:
                out.unlink(missing_ok=True)
                raise
    finally:
        staging_ctx.cleanup()
    problems = check_release_archive(out, pictures, base, expect_links=has_links)
    if problems:
        out.unlink(missing_ok=True)
        raise ReleaseError("the release file failed its check and was removed:\n  " + "\n  ".join(problems))
    write_package_report(game_dir, out, manifest["exportedAt"], audited, gate, sprite_sources, (shipped, shipped_report), when, own_pictures)
    if subset:
        return out
    commit, changed = git_state(world_dir)
    record = {
        "tag": tag, "name": settings["name"], "content": content, "pictures": pictures, "file": out.name,
        "sha256": sha256_file(out), "size": out.stat().st_size,
        "source_commit": commit, "source_changed": changed,
        "pictures_record_sha256": pictures_record_sha256,
    }
    with open(record_path, "x", encoding="utf-8", newline="\n") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    print(f"built {out} ({record['size']:,} bytes)")
    return out


def check_release_archive(path, mode, base, expect_links=True) -> list[str]:
    """Problems found re-reading a built archive; empty when it is sound.

    A linked build in which no picture falls under linked_kinds is a valid all-packed archive: its caller passes
    expect_links=False."""
    problems = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if names[:2] != ["manifest.json", "world.json"]:
            problems.append(f"members start {names[:2]}, not manifest.json then world.json")
        if any(i.compress_type != zipfile.ZIP_STORED for i in z.infolist()):
            problems.append("the zip is not stored (some member is compressed)")
        manifest = json.loads(z.read("manifest.json"))
        world = json.loads(z.read("world.json").decode("utf-8"))
        entries = manifest["bundledAssets"]
        ids = [e["id"] for e in entries]
        if len(set(ids)) != len(ids):
            problems.append("duplicate asset ids in the manifest")
        counts = manifest.get("counts", {})
        if counts.get("bundledAssets") != len(entries):
            problems.append(f"counts.bundledAssets is {counts.get('bundledAssets')}, the entry list has {len(entries)}")
        if counts.get("characters") != len(world.get("characters", [])):
            problems.append("counts.characters differs from the world file")
        files = {n for n in names if n.startswith("assets/") and n != "assets/"}
        for e in entries:
            if e["path"] not in files:
                problems.append(f"manifest entry {e['id']} has no file {e['path']}")
        for f in sorted(files - {e["path"] for e in entries}):
            problems.append(f"file {f} has no manifest entry")
        used, links, unresolved = set(), 0, set()
        for p, s in _walk_strings(world):
            where = ".".join(map(str, p))
            if s.startswith(PREFIX):
                used.add(s[len(PREFIX):])
                if s[len(PREFIX):] not in ids:
                    unresolved.add(s[len(PREFIX):])
            elif s.startswith(("http://", "https://")) and s.lower().endswith(IMAGE_EXTENSIONS):
                links += 1
                if mode == "packed":
                    problems.append(f"a packed file holds a link at {where}")
                elif not s.startswith(base):
                    problems.append(f"link at {where} does not start with the base address")
            elif s.lower().endswith(IMAGE_EXTENSIONS):
                problems.append(f"relative picture path left in the world file at {where}")
        for e in entries:
            if e["id"] not in used:
                problems.append(f"manifest entry {e['id']} is not referenced by the world file")
        if len(unresolved) != manifest.get("missingAssets", 0):  # a carried reference with no file is counted, not hidden
            problems += [f"reference {PREFIX}{i} has no manifest entry" for i in sorted(unresolved)] or [
                f"missingAssets is {manifest.get('missingAssets')}, the world file has {len(unresolved)} references with no entry"]
        if mode == "linked" and expect_links and not links:
            problems.append("a linked file holds no link")
        for c in world.get("characters", []):
            if "cardId" in c:
                problems.append(f"{c.get('name')}: audit-only key cardId left in")
            sets = c.get("spriteSets") or []
            image = c.get("image")
            neutral = sets[0].get("expressions", {}).get("neutral") if sets else None
            if image and image != neutral and not (isinstance(image, str) and image.startswith(PREFIX)):
                problems.append(f"{c.get('name')}: image is not the first set's neutral and not a packed picture")
            elif sets and not image:
                problems.append(f"{c.get('name')}: image is not the first set's neutral (it is empty)")
        for t in world.get("storyTriggers", []):
            if any(k in t for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS):
                problems.append("audit-only trigger keys left in")
                break
    return problems



# ------------------------------------------------------------------ records, tag-source, the index, publish

def read_release_records(world_dir: Path, tag: str) -> list[dict]:
    d = release_dir(world_dir, tag)
    recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.record.json"))] if d.is_dir() else []
    if not recs:
        raise ReleaseError(f"no release records for tag {tag} under {d}")
    for r in recs:
        f = d / r["file"]
        if not f.is_file() or f.stat().st_size != r["size"] or sha256_file(f) != r["sha256"]:
            raise ReleaseError(f"{f} is missing or differs from its record")
    commits = {r["source_commit"] for r in recs}
    if len(commits) != 1 or None in commits:
        raise ReleaseError("the records of this tag do not name one source commit")
    return recs


def remote_tag_commit(world_dir: Path, tag: str, run=default_run):
    """The commit a tag points at on the source repository's remote, or None when the remote has no such tag."""
    out = _git(world_dir, "ls-remote", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}", run=run).split("\n")
    shas = {ln.split()[1]: ln.split()[0] for ln in out if ln.strip()}
    return shas.get(f"refs/tags/{tag}^{{}}") or shas.get(f"refs/tags/{tag}")


def _git(cwd, *args, run=default_run) -> str:
    return _must(run, ["git", *args], cwd=cwd)


def tag_source(world_dir, tag, run=default_run, log=print) -> str:
    """Give the source commit named in the tag's records a git tag and push it to the source repository."""
    check_tag(tag)
    world_dir = Path(world_dir)
    load_settings(world_dir)
    recs = read_release_records(world_dir, tag)
    commit = recs[0]["source_commit"]
    require_login(origin_repository(world_dir, run), run)
    remote_commit = remote_tag_commit(world_dir, tag, run)
    if remote_commit:
        if remote_commit != commit:
            raise ReleaseError(f"tag {tag} is on the remote at {remote_commit}, not at the recorded {commit}")
        log(f"tag {tag} is already on the remote at {commit}")
        return "already done"
    local = run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}"], cwd=world_dir)
    if local.returncode == 0 and local.stdout.strip() != commit:
        raise ReleaseError(f"tag {tag} exists locally at {local.stdout.strip()}, not at the recorded {commit}")
    if local.returncode != 0:
        _git(world_dir, "tag", tag, commit, run=run)
    _git(world_dir, "push", "origin", f"refs/tags/{tag}", run=run)
    log(f"pushed tag {tag} at {commit}")
    return "pushed"


def tag_folder(settings: dict, tag: str) -> str:
    return f"{settings['releases']['prefix']}/{tag}/"


def release_url(settings: dict, tag: str, name: str) -> str:
    return file_url(settings, f"{tag_folder(settings, tag)}{name}")


def metadata_tags(text: str) -> list[str]:
    """The tags of the metadata block at the very start of a README (empty when there is no block)."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return []
    try:
        end = lines.index("---", 1)
    except ValueError:
        return []
    tags, in_list = [], False
    for line in lines[1:end]:
        m = re.match(r"^tags:\s*(.*)$", line)
        if m:
            inline = m.group(1).strip()
            in_list = not inline
            if inline.startswith("[") and inline.endswith("]"):
                tags += [t.strip().strip("'\"") for t in inline[1:-1].split(",") if t.strip()]
        elif in_list and re.match(r"^\s*-\s+\S", line):
            tags.append(line.split("-", 1)[1].strip().strip("'\""))
        else:
            in_list = False
    return tags


def readme_has_tag(text: str, tag: str) -> bool:
    return tag in metadata_tags(text)


# ------------------------------------------------------------------ the record file of published versions

_INDEX_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_INDEX_COMMIT = re.compile(r"[0-9a-f]{40}")
_INDEX_SHA = re.compile(r"[0-9a-f]{64}")


def index_path(settings: dict) -> str:
    """The record file's path in the host repository: <releases prefix>/index.json."""
    return f"{settings['releases']['prefix']}/{INDEX_NAME}"


def check_tag(tag) -> str:
    """Refuse a release tag that is not in the tag form, or that equals the record file's name."""
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise ReleaseError(f"{tag!r} is not a usable tag")
    if tag == INDEX_NAME:
        raise ReleaseError(f"{tag!r} is not a usable tag: it is the name of the record file of published versions")
    return tag


def _exact_keys(node, keys: tuple, what: str) -> None:
    if not isinstance(node, dict):
        raise ReleaseError(f"{what} must be a JSON object")
    missing, unknown = [k for k in keys if k not in node], sorted(set(node) - set(keys))
    if missing or unknown:
        raise ReleaseError(f"{what} must hold exactly the keys {', '.join(keys)}"
                           + (f"; missing: {', '.join(missing)}" if missing else "")
                           + (f"; unknown: {', '.join(unknown)}" if unknown else ""))


def _whole_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def parse_index(data: bytes) -> list:
    """The versions in the record file's bytes, in the fixed order (earliest publish time first, files by name).
    Each version is {"tag", "published", "source_commit", "files": [{"name", "size", "sha256"}]}. A file that breaks
    a rule of its form is refused, naming the fault: it is never repaired and never replaced by the card's list."""
    what = f"the record file {INDEX_NAME}"
    try:
        root = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ReleaseError(f"{what} is not JSON text: {str(exc)[:200]}") from None
    _exact_keys(root, ("format", "versions"), what)
    if isinstance(root["format"], bool) or root["format"] != INDEX_FORMAT:
        raise ReleaseError(f"{what} has format {root['format']!r}; only format {INDEX_FORMAT} is understood")
    if not isinstance(root["versions"], list):
        raise ReleaseError(f"{what}: versions must be a list")
    versions, tags, times = [], set(), set()
    for v in root["versions"]:
        _exact_keys(v, ("tag", "published", "source_commit", "files"), f"a version in {what}")
        tag = v["tag"]
        try:
            check_tag(tag)
        except ReleaseError as exc:
            raise ReleaseError(f"{what} holds a bad tag: {exc}") from None
        if tag in tags:
            raise ReleaseError(f"{what} holds the tag {tag} twice")
        tags.add(tag)
        when = v["published"]
        try:
            valid = isinstance(when, str) and _INDEX_TIME.fullmatch(when) and dt.datetime.strptime(when, INDEX_TIME_FORMAT)
        except ValueError:
            valid = False
        if not valid:
            raise ReleaseError(f"{what}: the published time {when!r} of {tag} is not a UTC time in the form "
                               "YYYY-MM-DDTHH:MM:SSZ")
        if when in times:
            raise ReleaseError(f"{what}: two versions have the published time {when}")
        times.add(when)
        if not isinstance(v["source_commit"], str) or not _INDEX_COMMIT.fullmatch(v["source_commit"]):
            raise ReleaseError(f"{what}: the source_commit of {tag} is not 40 lowercase hexadecimal characters")
        if not isinstance(v["files"], list) or not v["files"]:
            raise ReleaseError(f"{what}: the files of {tag} must be a list with at least one file")
        files, names = [], set()
        for f in v["files"]:
            _exact_keys(f, ("name", "size", "sha256"), f"a file of {tag} in {what}")
            name = f["name"]
            if not isinstance(name, str) or not name or "/" in name or "\\" in name:
                raise ReleaseError(f"{what}: the file name {name!r} of {tag} is not a plain file name with no folder")
            if name in names:
                raise ReleaseError(f"{what}: the file name {name} is used twice in {tag}")
            names.add(name)
            if not _whole_number(f["size"]):
                raise ReleaseError(f"{what}: the size of {name} in {tag} is not a whole number of bytes, zero or more")
            if not isinstance(f["sha256"], str) or not _INDEX_SHA.fullmatch(f["sha256"]):
                raise ReleaseError(f"{what}: the sha256 of {name} in {tag} is not 64 lowercase hexadecimal characters")
            files.append({"name": name, "size": f["size"], "sha256": f["sha256"]})
        versions.append({"tag": tag, "published": when, "source_commit": v["source_commit"],
                         "files": sorted(files, key=lambda f: f["name"])})
    return sorted(versions, key=lambda v: v["published"])


def render_index(versions) -> bytes:
    """The record file's bytes in its one fixed form: keys in the documented order, versions by publish time with the
    earliest first, files by name, two spaces of indentation, UTF-8, line feeds, one line feed at the end."""
    body = {"format": INDEX_FORMAT, "versions": [
        {"tag": v["tag"], "published": v["published"], "source_commit": v["source_commit"],
         "files": [{"name": f["name"], "size": f["size"], "sha256": f["sha256"]}
                   for f in sorted(v["files"], key=lambda f: f["name"])]}
        for v in sorted(versions, key=lambda v: v["published"])]}
    return (json.dumps(body, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def newest_version(versions):
    """The version with the latest publish time, or None when there is none."""
    return max(versions, key=lambda v: v["published"], default=None)


def format_mb(size: int) -> str:
    """A byte count in decimal megabytes (1 MB = 1,000,000 bytes), two decimal places, rounded half up."""
    mb = (decimal.Decimal(size) / decimal.Decimal(1_000_000)).quantize(decimal.Decimal("0.01"),
                                                                       rounding=decimal.ROUND_HALF_UP)
    return f"{mb:f} MB"


def check_packed_size(size: int) -> None:
    """Refuse a packed release of more than PACKED_SIZE_LIMIT bytes. A size equal to the limit passes."""
    if size > PACKED_SIZE_LIMIT:
        raise ReleaseError(f"the packed release is {size:,} bytes ({format_mb(size)}), over the limit of "
                           f"{PACKED_SIZE_LIMIT:,} bytes ({format_mb(PACKED_SIZE_LIMIT)}); a linked build "
                           "(--pictures linked) is the way to release this world")


RELEASE_HEADING = "## Newest release"
PUBLISHED_HEADING = "## Published versions"     # the heading of an old card's list, now read by parse_readme only
LINKED_PACKED_TEXT = (
    "Each release comes in two forms that hold the same world. A file with `packed` in its name holds every picture "
    "inside the file, so it is large. A file with `linked` in its name holds the web addresses of pictures in this "
    "repository instead of the pictures, so it is small, and Ainime needs an internet connection to show those "
    "pictures. Take either one.")
INSTALL_TEXT = (
    "Download one `.sbworld` file of the newest release below. Then go to "
    "[Ainime](https://ainime-games.com) and follow Ainime's own instructions for importing a world file.")


def _metadata_block(settings: dict, card: dict) -> str:
    """The card's metadata block, written by the package's own class so every value is quoted safely."""
    from huggingface_hub import DatasetCardData
    fields = {}
    lic = card.get("license")
    if lic and "id" in lic:
        fields["license"] = lic["id"]
    elif lic:
        fields.update(license="other", license_name=lic["name"], license_link=lic["link"])
    fields["tags"] = [MATURE_TAG] if settings["host"]["mature"] else []
    return "---\n" + DatasetCardData(**fields).to_yaml() + "\n---"


def render_readme(settings: dict, card: dict, versions) -> str:
    """The repository's README.md, the dataset card, written whole from the settings, the card's data (`load_card`)
    and the published versions `versions` (the record file's list; only the newest is shown). It reads no file and
    makes no call. Every part is in the order of the release procedure; a part whose source is absent is left out.
    No local path appears in it."""
    world = card["world"]
    out = [_metadata_block(settings, card), ""]
    if "menu" in settings["pictures"]["linked_kinds"]:
        out += [f"![Main menu picture]({base_address(settings)}menu/thumbnail.png)", ""]
    out += [f"# {world['worldName']}", "", world["settingSummary"], "", "## Genre & Tone", "", world["genre"], ""]
    if card["description"]:
        out += [card["description"], ""]
    if card.get("fan_work_of"):
        out += [fan_work_notice(card["fan_work_of"]), ""]
    if world.get("authorCredit") or card["attributions"]:
        out += ["## Who made what", ""]
        if world.get("authorCredit"):
            out += [world["authorCredit"], ""]
        if card["attributions"]:
            out += [f"- {a}" for a in card["attributions"]] + [""]
    out += ["## Art model", "", card["art_model"], ""]
    if len(settings["contents"]) >= 2:
        out += ["## Content versions", "", "Each file's name holds the name of its content version.", ""]
        out += [f"- `{c}`: {card['versions'][c]}" for c in settings["contents"]] + [""]
    out += ["## Linked and packed files", "", LINKED_PACKED_TEXT, "", "## Download and install", "", INSTALL_TEXT, "",
            RELEASE_HEADING, ""]
    newest = newest_version(versions)
    if newest is None:
        out += ["No version is published yet.", ""]
    else:
        out += [f"Published {newest['published'][:10]}", ""]
        for f in sorted(newest["files"], key=lambda f: f["name"]):
            out.append(f"- [{f['name']}]({release_url(settings, newest['tag'], f['name'])}) ({format_mb(f['size'])})")
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


_TAG_LINE = re.compile(r"^## (\S+)$")
_COMMIT_LINE = re.compile(r"^Source commit: ([0-9a-f]{40})$")
_FILE_LINE = re.compile(r"^- \[([^\]]+)\]\([^)]*\) \(([\d,]+) bytes, sha256 ([0-9a-f]{64})\)$")


def parse_readme(text: str) -> dict:
    """{tag: {"commit": hash or None, "files": [{"name", "size", "sha256"}]}} read back from a README; empty for no
    README. An entry without a "Source commit:" line has the commit None. When the text holds a line equal to
    "## Published versions", only the lines after the last such line are read; a README written before that heading
    existed is read whole."""
    listed, tag = {}, None
    lines = (text or "").replace("\r\n", "\n").split("\n")
    if PUBLISHED_HEADING in lines:
        lines = lines[len(lines) - lines[::-1].index(PUBLISHED_HEADING):]
    for line in lines:
        m = _TAG_LINE.match(line)
        if m:
            tag = m.group(1)
            listed[tag] = {"commit": None, "files": []}
            continue
        if tag is None:
            continue
        m = _COMMIT_LINE.match(line)
        if m:
            listed[tag]["commit"] = m.group(1)
            continue
        m = _FILE_LINE.match(line)
        if m:
            listed[tag]["files"].append({"name": m.group(1), "size": int(m.group(2).replace(",", "")),
                                         "sha256": m.group(3)})
    return listed


def require_mature_readme(settings: dict, fetch=None) -> None:
    """When the settings mark the repository mature, refuse unless the README served with no login carries the tag."""
    if not settings["host"]["mature"]:
        return
    url = file_url(settings, README)
    status, _ctype, body = (fetch or check_addresses)([url])[url]
    if status != 200 or not readme_has_tag(body.decode("utf-8", errors="replace"), MATURE_TAG):
        raise ReleaseError(f"the repository's README.md served with no login does not carry the tag {MATURE_TAG} "
                           f"(status {status}); commit the README with that tag before any picture goes up")


def _files_of(recs: list[dict]) -> dict:
    return {r["file"]: (r["size"], r["sha256"]) for r in recs}


def _listing_files(entry: dict) -> dict:
    return {f["name"]: (f["size"], f["sha256"]) for f in entry["files"]}


def remove_release_folder(world_dir, tag, log=print, leftover_only=False) -> None:
    """Remove the tag's local release folder after a publish that passed every check, and a leftover reserved folder
    of the tag from an earlier failed delete. The only code that deletes after a publish. The folder is moved to the reserved name .removing-<tag> beside it (one rename, which fails with
    nothing changed when another program holds a file of it open) and then deleted there.

    With `leftover_only`, used when publish decided there was no local folder, only the reserved folder is removed:
    a tag folder found now appeared after that decision, was not checked, and is left in place and reported."""
    d = release_dir(world_dir, tag)
    reserved = d.parent / f".removing-{tag}"
    held = (f"release {tag} is published and checked, but its local folder {d if d.exists() else reserved} "
            "could not be removed; run publish again once the folder is free")
    if d.is_symlink() or getattr(os.path, "isjunction", lambda p: False)(d):
        raise ReleaseError(f"{held} (it is a link, which the command never follows)")
    if reserved.exists():
        try:
            shutil.rmtree(reserved)
        except OSError as exc:
            raise ReleaseError(f"{held} ({exc})") from exc
        log(f"removed the leftover folder {reserved} of release {tag}")
    if not (d.exists() or d.is_symlink()):
        return
    if leftover_only:
        log(f"the local folder {d} of release {tag} appeared after the check and was left in place; "
            "run publish again to check and remove it")
        return
    try:
        os.rename(d, reserved)
    except OSError as exc:
        raise ReleaseError(f"{held} ({exc})") from exc
    count = sum(1 for p in reserved.rglob("*") if p.is_file())
    try:
        shutil.rmtree(reserved)
    except OSError as exc:
        raise ReleaseError(f"release {tag} is published and checked, and its local folder was moved to {reserved}, "
                           f"but the files in it could not be deleted ({exc}); the next publish of {tag} removes it") from exc
    log(f"removed the local folder {d} ({count} files): release {tag} is published and checked")


def _check_host_files(settings, hub, tag, expected: dict, fetch, source: str) -> None:
    """The tag's folder on the host holds exactly `expected` {name: (size, sha256)}, each file with these bytes."""
    folder = tag_folder(settings, tag)
    on_hub = hub.list_files(folder)
    extra = sorted(n[len(folder):] for n in set(on_hub) - {folder + n for n in expected})
    if extra:
        raise ReleaseError(f"the folder {folder} holds files that are not in the {source}: {extra}")
    for name, (size, sha) in sorted(expected.items()):
        e = on_hub.get(folder + name)
        if e is None:
            raise ReleaseError(f"{name} of the listed tag {tag} is missing from the repository")
        if e["size"] != size or remote_sha256(settings, folder + name, e, fetch) != sha:
            raise ReleaseError(f"{name} of the listed tag {tag} in the repository differs from the {source}")


def _utc_now():
    return dt.datetime.now(dt.timezone.utc)


def _check_recorded(world_dir, settings, hub, entry: dict, fetch, run) -> None:
    """A recorded version's host files against the record file's entry, and its source commit against the source
    repository's remote tag (a missing tag, or a tag at another commit, is refused)."""
    tag = entry["tag"]
    _check_host_files(settings, hub, tag, _listing_files(entry), fetch, "record file")
    remote = remote_tag_commit(world_dir, tag, run)
    if remote is None:
        raise ReleaseError(f"the source repository has no remote tag {tag}; the commit of the recorded release "
                           "cannot be checked")
    if remote != entry["source_commit"]:
        raise ReleaseError(f"the record file names the commit {entry['source_commit']} for {tag} and the remote tag "
                           f"is at {remote}")


def publish_release(world_dir, tag, hub, run=default_run, fetch=check_addresses, log=print, minutes=10, every=30,
                    sleep=time.sleep, clock=_utc_now) -> str:
    """Commit the tag's release files to <releases prefix>/<tag>/, one commit per file, then record the version in
    the record file <releases prefix>/index.json and rewrite the card, both in one commit. When every check has
    passed, remove the tag's local release folder.

    A tag is published once the record file holds it. Before that a second run finishes a broken one. A recorded tag
    needs no local folder: its host files are checked against the record file's entry and its commit against the
    remote tag. The publish time is read from `clock` (UTC now) after every check has passed."""
    world_dir = Path(world_dir)
    check_tag(tag)
    d = release_dir(world_dir, tag)
    settings = load_settings(world_dir, HOST_BLOCKS, "`publish`")
    card, warnings = load_card(world_dir, settings)      # a refusal here writes nothing and removes nothing
    for w in warnings:
        log(f"warning: {w}")
    recs = None
    if d.is_dir():
        recs = read_release_records(world_dir, tag)
        if any(r["source_changed"] for r in recs):
            raise ReleaseError("a record says the world folder had changed tracked files when it was built; "
                               "commit them and build again")
        record_file = pictures_record_file(world_dir)
        current = sha256_file(record_file) if record_file.is_file() else None
        for r in recs:
            # a linked build with nothing to link records no digest: it depends on no published picture
            if r["pictures"] == "linked" and r.get("pictures_record_sha256") is not None \
                    and r["pictures_record_sha256"] != current:
                raise ReleaseError(f"published/pictures.json differs from the one {r['file']} was built with; "
                                   "build the files again")
        have_variants = {(r["content"], r["pictures"]) for r in recs}
        lacking = sorted((c, m) for c in settings["contents"] for m in ("linked", "packed")
                         if (c, m) not in have_variants)
        if lacking:
            raise ReleaseError(f"the records of tag {tag} lack these variants: "
                               + ", ".join(f"{c} {m}" for c, m in lacking) + "; build them first")
        commit = recs[0]["source_commit"]
        if remote_tag_commit(world_dir, tag, run) != commit:
            raise ReleaseError(f"the source repository does not hold the tag {tag} at the recorded commit {commit}; "
                               "run tag-source first")
    require_repo_token(settings, hub)

    folder = tag_folder(settings, tag)
    head, held, versions, moved = _read_state(world_dir, settings, hub, run)     # a move that must refuse does so here
    entry = next((v for v in versions if v["tag"] == tag), None)

    if entry is not None:
        if recs is None:
            _check_recorded(world_dir, settings, hub, entry, fetch, run)
        else:
            if _listing_files(entry) != _files_of(recs):
                raise ReleaseError(f"the record file lists {tag} and it differs from the records; "
                                   "a published tag is never uploaded again")
            if entry["source_commit"] != commit:
                raise ReleaseError(f"the record file names the commit {entry['source_commit']} for {tag} and the "
                                   f"records name {commit}; a published tag is never uploaded again")
            _check_recorded(world_dir, settings, hub, entry, fetch, run)
        if moved:
            write_card_and_index(settings, card, hub, versions, head, f"Move the published versions to "
                                 f"{index_path(settings)} and rewrite {README}", held)
        log(f"release {tag} is already published with these files")
        remove_release_folder(world_dir, tag, log, leftover_only=recs is None)
        return "already done"
    if recs is None:
        raise ReleaseError(f"no release records for tag {tag} under {d}, and the record file does not list the tag either")

    by_name = {r["file"]: r for r in recs}
    new_files = [{"name": n, "size": r["size"], "sha256": r["sha256"]} for n, r in sorted(by_name.items())]
    draft = {"tag": tag, "published": clock().astimezone(dt.timezone.utc).strftime(INDEX_TIME_FORMAT),
             "source_commit": commit, "files": new_files}
    hub.validate_card(render_readme(settings, card, versions + [draft]))     # before any upload
    existing = hub.list_files(folder)
    extra = sorted(n[len(folder):] for n in set(existing) - {folder + n for n in by_name})
    if extra:
        raise ReleaseError(f"the folder {folder} holds files that are not in the records: {extra}")
    for name, rec in sorted(by_name.items()):
        e = existing.get(folder + name)
        if e is not None and e["size"] == rec["size"] and remote_sha256(settings, folder + name, e, fetch) == rec["sha256"]:
            log(f"{folder}{name} is already in the repository")
            continue
        hub.commit([(folder + name, d / name)], f"Add {folder}{name}")
        log(f"committed {folder}{name}")

    reported = hub.list_files(folder)
    wrong = [n for n, r in by_name.items()
             if reported.get(folder + n) is None or reported[folder + n]["size"] != r["size"]
             or remote_sha256(settings, folder + n, reported[folder + n], fetch) != r["sha256"]]
    if wrong:
        raise ReleaseError(f"the Hub reports another size or SHA-256 than the local files for {wrong}; the tag is not recorded")

    d_linked = {release_url(settings, tag, r["file"]): (d / r["file"]).read_bytes() for r in recs if r["pictures"] == "linked"}
    if d_linked:
        result = wait_for_addresses(list(d_linked), d_linked, minutes, every, log, sleep, fetch)
        bad = [u for u, (st, _, eq, _) in result.items() if not (st == 200 and eq)]
        if bad:
            raise ReleaseError(f"{len(bad)} linked release files did not serve the recorded bytes with no login: {bad[:2]}")

    # Every check has passed. The revision is read now, so it is the parent of the commit to come; the versions are
    # read again from it, and the tag's host files once more, so that a file replaced before this revision is
    # refused here and never recorded with figures the host no longer holds.
    head, held, versions, moved = _read_state(world_dir, settings, hub, run)
    _check_host_files(settings, hub, tag, _files_of(recs), fetch, "records")
    entry = next((v for v in versions if v["tag"] == tag), None)
    if entry is not None:
        if _listing_files(entry) != _files_of(recs) or entry["source_commit"] != commit:
            raise ReleaseError(f"the record file lists {tag} with other files or another source commit than this run "
                               "published; nothing was written; check the repository")
        _check_recorded(world_dir, settings, hub, entry, fetch, run)       # another run published the same version
        if moved:
            write_card_and_index(settings, card, hub, versions, head, f"Move the published versions to "
                                 f"{index_path(settings)} and rewrite {README}", held)
        log(f"release {tag} is already published with these files")
        remove_release_folder(world_dir, tag, log)
        return "already done"
    now = clock().astimezone(dt.timezone.utc).strftime(INDEX_TIME_FORMAT)
    newest = newest_version(versions)
    if newest is not None and now <= newest["published"]:
        raise ReleaseError(f"the machine's clock gives {now}, which is not later than the newest recorded publish "
                           f"time {newest['published']} ({newest['tag']}); check the machine's clock; the uploaded "
                           "files stay and a later run finishes")
    version = {"tag": tag, "published": now, "source_commit": commit, "files": new_files}
    write_card_and_index(settings, card, hub, versions + [version], head, f"List release {tag}", held)
    log(f"published {tag}: {len(by_name)} files, the record file and the card of {settings['host']['repository']}")
    remove_release_folder(world_dir, tag, log)
    return "published"


# ------------------------------------------------------------------ cli

def main(argv=None, environ=None, make_client=None, fetch=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("readme", help="write the repository's card (README.md) whole; it shows the newest release from "
                                      "the record file index.json, and an old version list on the card is moved into it")
    r.add_argument("--world", type=Path, required=True)
    r.add_argument("--apply", action="store_true", help="commit (default: say what would be done)")
    s = sub.add_parser("pictures", help="commit the linked pictures to the repository")
    s.add_argument("--world", type=Path, required=True)
    s.add_argument("--apply", action="store_true", help="commit (default: print the plan)")
    s.add_argument("--override", action="append", default=[], metavar="ADDRESS=FILE",
                   help="commit FILE at an existing ADDRESS for this run instead of the world's picture")
    b = sub.add_parser("build", help="write one release file")
    b.add_argument("--world", type=Path, required=True)
    b.add_argument("--content", required=True)
    b.add_argument("--pictures", choices=["linked", "packed"], required=True)
    b.add_argument("--tag", help="the release tag (required, except for a subset package, which takes none)")
    b.add_argument("--characters", nargs="*", metavar="ID",
                   help="a subset package: only these character ids (the cardId of the world file), for a trial import")
    b.add_argument("--locations", nargs="*", metavar="SLUG", help="a subset package: only these location slugs")
    b.add_argument("--fleet", type=Path, help="a fleet plugin folder; a subset package runs its own model read through "
                                              "it when the subset has none")
    b.add_argument("--unconverted", action="store_true",
                   help="pack each picture's own bytes, with no conversion to WebP (a packed build only)")
    b.add_argument("--without-model-read", metavar="REASON",
                   help="build without a passing model read and record REASON, one full sentence on one line, in the "
                        "package report; only on the owner's decision for these packages (standard 12); refused for a "
                        "subset package")
    for name in ("tag-source", "publish"):
        t = sub.add_parser(name)
        t.add_argument("--world", type=Path, required=True)
        t.add_argument("--tag", required=True)
    a = p.parse_args(argv)
    try:
        check_dependencies(hub=a.cmd not in ("tag-source",) and not (a.cmd == "build" and a.pictures == "packed"))
    except ReleaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    env = os.environ if environ is None else environ
    secrets = [env.get(TOKEN_VAR)]
    make_client = make_client or (lambda settings, e: hub_from_env(settings, e))
    extra = {"fetch": fetch} if fetch else {}
    try:
        if a.cmd == "readme":
            client = make_client(load_settings(a.world, HOST_BLOCKS, "`readme`"), env) if a.apply else None
            cmd_readme(a.world, a.apply, client, **extra)
        elif a.cmd == "pictures":
            overrides = {}
            for o in a.override:
                addr, _, f = o.partition("=")
                if not f:
                    raise ReleaseError(f"--override takes ADDRESS=FILE, not {o!r}")
                overrides[addr] = Path(f)
            client = make_client(load_settings(a.world, HOST_BLOCKS, "`pictures`"), env) if a.apply else None
            cmd_pictures(a.world, a.apply, overrides, client, **extra)
        elif a.cmd == "build":
            build_release(a.world, a.content, a.pictures, a.tag, characters=a.characters, locations=a.locations,
                          fleet=a.fleet, unconverted=a.unconverted, without_model_read=a.without_model_read)
        elif a.cmd == "tag-source":
            tag_source(a.world, a.tag)
        else:
            publish_release(a.world, a.tag, make_client(load_settings(a.world, HOST_BLOCKS, "`publish`"), env), **extra)
    except (ReleaseError, sbtool.ToolError) as exc:
        print(f"error: {redact(exc, secrets)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
