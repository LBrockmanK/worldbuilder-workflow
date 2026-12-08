#!/usr/bin/env python3
"""Release command for a world kept as a world repository.

A world folder holds built world files (their picture fields are paths to source pictures) and a settings file
release.json at its root:

    {"name": "My-World",
     "contents": {"club": {"world_file": "club/world.json"}},
     "pictures": {"repository": "OWNER/Pictures", "branch": "main", "linked_kinds": ["sprite", "location", "menu"]},
     "releases": {"repository": "OWNER/Pictures"}}

The command names no world, account or repository: all of that is in release.json.

Usage:
    python world_release.py pictures --world W --clone C [--apply] [--push] [--override ADDRESS=FILE ...]
    python world_release.py build --world W --content NAME --pictures linked|packed --tag TAG [--clone C]
    python world_release.py tag-source --world W --tag TAG
    python world_release.py publish --world W --tag TAG

Every picture field of a world file is a slot; its address comes from its place in the world, never from the source
file's name:
    sprites/<character>/<sprite set>/<expression>.png    (a set's base picture uses its neutral's address)
    locations/<location entry name>.png
    menu/background.png    menu/thumbnail.png

Each subcommand that writes to GitHub checks, before it writes, that the active GitHub login owns the one repository
it writes to. The picture clone is only ever added to or replaced in: no code path deletes or renames a file there.
Output is non-destructive: an existing release file is refused, never overwritten. Needs Pillow (WebP conversion and
the PNG metadata count) and, for pictures, publish and tag-source, git and the GitHub command-line tool.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sbworld_tool as sbtool  # noqa: E402

PREFIX = "asset://sandboxWorldAssets/"
IMAGE_EXTENSIONS = (".png", ".webp", ".jpg", ".jpeg")
MIME = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
KINDS = ("sprite", "location", "menu")
ASSET_KIND = {"sprite": "character_sprite", "location": "location"}
DEFAULT_WEBP_QUALITY = 90
GIB = 1 << 30
COMPONENT = re.compile(r"^[A-Za-z0-9._-]+$")
REPOSITORY = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TECHNICAL_KEYS = {"icc_profile", "gamma", "dpi", "chromaticity", "srgb", "aspect", "transparency", "interlace"}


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


def _exists(r) -> bool:
    """True for a successful lookup, False for a clean not-found; any other failure is an error."""
    if r.returncode == 0:
        return True
    text = f"{r.stderr or ''}{r.stdout or ''}"
    if "404" in text or "Not Found" in text:
        return False
    raise ReleaseError(f"lookup failed: {text.strip()[:300]}")


def check_component(value, what: str) -> str:
    if not isinstance(value, str) or not COMPONENT.match(value) or value in (".", ".."):
        raise ReleaseError(f"{what} {value!r} is not plain letters, digits, dots, hyphens and underscores; "
                           "an address is never made from it")
    return value


def character_slug(character: dict) -> str:
    card = character.get("cardId")
    if card:
        return check_component(card, "a character's cardId")
    slug = re.sub(r"[^a-z0-9._-]+", "-", str(character.get("name", "")).lower()).strip("-")
    return check_component(slug, f"the character name {character.get('name')!r} as an address")


# ------------------------------------------------------------------ settings

def load_settings(world_dir: Path) -> dict:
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
        p = s["pictures"]
        for key in (p["repository"], s["releases"]["repository"]):
            if not REPOSITORY.match(key):
                raise ReleaseError(f"{key!r} is not OWNER/NAME")
        check_component(p["branch"], "pictures.branch")
        bad = [k for k in p["linked_kinds"] if k not in KINDS]
        if bad:
            raise ReleaseError(f"linked_kinds {bad} are not among {list(KINDS)}")
    except (KeyError, TypeError) as exc:
        raise ReleaseError(f"release.json is missing or malformed: {exc!r}")
    return s


def base_address(settings: dict) -> str:
    p = settings["pictures"]
    return f"https://raw.githubusercontent.com/{p['repository']}/{p['branch']}/"


def load_world(world_dir: Path, settings: dict, content: str) -> dict:
    if content not in settings["contents"]:
        raise ReleaseError(f"no content version {content!r}; known: {sorted(settings['contents'])}")
    raw = sbtool.normalize_eol((Path(world_dir) / settings["contents"][content]["world_file"]).read_bytes())
    return json.loads(raw.decode("utf-8"))


# ------------------------------------------------------------------ slots

@dataclass
class Slot:
    kind: str                # sprite, location or menu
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


def picture_slots(world: dict, base: Path | None = None) -> list[Slot]:
    """Every picture field of a world file with its kind, address and source path.

    Raises when a component is unsafe, when two slots map to one address with different pictures, or when a picture
    path sits in a field this function does not know."""
    slots: list[Slot] = []

    def add(kind, address, source, locator, asset_kind):
        slots.append(Slot(kind, address, source, locator, asset_kind, (Path(base) / source) if base else None))

    for ci, c in enumerate(world.get("characters", [])):
        slug = character_slug(c)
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
    for seg, entries in world.get("locations", {}).items():
        for i, e in enumerate(entries):
            name = check_component(e.get("name"), "a location entry name")
            if e.get("url"):
                add("location", f"locations/{name}.png", e["url"], ("locations", seg, i, "url"), "location")
    for key, address, asset_kind in (("mainMenuBackground", "menu/background.png", "main_menu_background"),
                                     ("mainMenuBackgroundThumbnail", "menu/thumbnail.png", "main_menu_thumbnail")):
        if world.get(key):
            add("menu", address, world[key], (key,), asset_kind)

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
            _merge_slot(by_address, s)
    return sorted(by_address.values(), key=lambda s: s.address)


# ------------------------------------------------------------------ picture clone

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


def _git(clone, *args, run=default_run) -> str:
    return _must(run, ["git", *args], cwd=clone)


def require_git_identity(clone: Path, run=default_run) -> None:
    for key in ("user.name", "user.email"):
        r = run(["git", "config", "--local", "--get", key], cwd=clone)
        if r.returncode != 0 or not (r.stdout or "").strip():
            raise ReleaseError(f"the picture clone has no git {key} of its own; set it with "
                               f"`git config --local {key} ...` in {clone}")


def read_records(clone: Path) -> dict:
    path = Path(clone) / "pictures.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("pictures", {})


def sync_pictures(slots, clone, overrides=None, run=default_run) -> Plan:
    """The plan of files to add, replace and keep. Nothing is written, and nothing in the plan removes a file."""
    clone = Path(clone)
    require_git_identity(clone, run)
    overrides = dict(overrides or {})
    addresses = {s.address for s in slots}
    stray = sorted(set(overrides) - addresses)
    if stray:
        raise ReleaseError(f"an override names an address the world does not have: {stray[0]}")
    records = read_records(clone)
    plan = Plan()
    for s in sorted(slots, key=lambda s: s.address):
        src = Path(overrides.get(s.address) or s.path)
        if not src.is_file():
            raise ReleaseError(f"the picture {src} for {s.address} is missing")
        if src.suffix.lower() != ".png":
            raise ReleaseError(f"{src} is not a PNG file; linked pictures are the original PNG bytes")
        item = Item(s.address, src, sha256_file(src), src.stat().st_size)
        target = clone / s.address
        if not target.is_file():
            plan.add.append(item)
        elif sha256_file(target) != item.sha256:
            plan.replace.append(item)
        else:
            plan.same.append(item)
    plan.unused = sorted(set(records) - addresses)
    return plan


def apply_plan(plan: Plan, clone, limit: int = GIB, run=default_run) -> list[str]:
    """Copy each planned file to its address and commit, in commits of at most `limit` bytes. Returns the commit ids."""
    clone = Path(clone)
    if _git(clone, "status", "--porcelain", run=run).strip():
        raise ReleaseError(f"the picture clone has uncommitted changes: {clone}")
    items = sorted(plan.add + plan.replace, key=lambda i: i.address)
    batches, current, size = [], [], 0
    for it in items:
        if current and size + it.size > limit:
            batches.append(current)
            current, size = [], 0
        current.append(it)
        size += it.size
    if current:
        batches.append(current)
    records = read_records(clone)
    commits = []
    for n, batch in enumerate(batches, 1):
        for it in batch:
            dest = clone / it.address
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(it.source, dest)
            records[it.address] = {"sha256": it.sha256, "size": it.size}
        with open(clone / "pictures.json", "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"pictures": records}, fh, indent=2, sort_keys=True)
            fh.write("\n")
        _git(clone, "add", "--", "pictures.json", *[i.address for i in batch], run=run)
        _git(clone, "commit", "-q", "-m", f"Publish {len(batch)} pictures (batch {n} of {len(batches)})", run=run)
        commits.append(_git(clone, "rev-parse", "HEAD", run=run).strip())
    return commits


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


def wait_for_addresses(urls, expected, minutes=10, every=30, log=print, sleep=time.sleep):
    """Retry every `every` seconds until each address answers 200 with the expected bytes or the time is up.

    `expected` is the bytes every address must serve, or a dict of url -> bytes.
    Returns {url: (status, content type, bytes equal, seconds)}."""
    deadline = time.monotonic() + minutes * 60
    start = time.monotonic()
    final = {}
    pending = list(urls)
    while True:
        for url, (status, ctype, body) in check_addresses(pending).items():
            want = expected[url] if isinstance(expected, dict) else expected
            final[url] = (status, ctype, body == want, round(time.monotonic() - start))
            log(f"{url} -> {status} {ctype} bytes-equal={body == want} after {final[url][3]}s")
        pending = [u for u in urls if not (final[u][0] == 200 and final[u][2])]
        if not pending or time.monotonic() + every > deadline:
            return final
        sleep(every)


# ------------------------------------------------------------------ logins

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


# ------------------------------------------------------------------ pictures command

def metadata_keys(paths) -> Counter:
    """How many PNG files carry each embedded metadata key (key names only)."""
    count: Counter = Counter()
    for p in paths:
        with Image.open(p) as im:
            keys = set(im.info) | ({"exif"} if im.getexif() else set())
        count.update(keys)
    return count


def push_commits(clone, branch, run=default_run) -> list[str]:
    """Push the local commits one at a time; returns the pushed commit ids. Then check remote equals local."""
    clone = Path(clone)
    remote = _git(clone, "ls-remote", "origin", f"refs/heads/{branch}", run=run).split()
    if remote:
        _git(clone, "fetch", "-q", "origin", branch, run=run)
        if run(["git", "merge-base", "--is-ancestor", remote[0], "HEAD"], cwd=clone).returncode != 0:
            raise ReleaseError("the remote branch is not an ancestor of the local branch; nothing was pushed")
        rng = f"{remote[0]}..HEAD"
    else:
        rng = "HEAD"
    commits = _git(clone, "rev-list", "--reverse", rng, run=run).split()
    for sha in commits:
        _git(clone, "push", "-q", "origin", f"{sha}:refs/heads/{branch}", run=run)
    head = _git(clone, "rev-parse", "HEAD", run=run).strip()
    now = _git(clone, "ls-remote", "origin", f"refs/heads/{branch}", run=run).split()
    if not now or now[0] != head:
        raise ReleaseError(f"the remote branch is not at the local commit {head} after the push")
    return commits


def sample_addresses(clone, commits, run=default_run, per_commit=3, replaced_cap=20) -> list[str]:
    """Three added addresses per commit and every replaced address (up to twenty)."""
    out, replaced = [], []
    for sha in commits:
        lines = _git(clone, "diff-tree", "--root", "--no-commit-id", "--name-status", "-r", sha, run=run).splitlines()
        added = [ln.split("\t", 1)[1] for ln in lines if ln.startswith("A\t")]
        replaced += [ln.split("\t", 1)[1] for ln in lines if ln.startswith("M\t")]
        out += [a for a in added if a != "pictures.json"][:per_commit]  # the record file is not a picture
    out += [a for a in replaced if a != "pictures.json"][:replaced_cap]
    return list(dict.fromkeys(out))


def cmd_pictures(world_dir, clone, apply=False, push=False, overrides=None, run=default_run,
                 limit=GIB, minutes=10, every=30, log=print) -> Plan:
    world_dir, clone = Path(world_dir), Path(clone)
    settings = load_settings(world_dir)
    p = settings["pictures"]
    slots = [s for s in all_slots(world_dir, settings) if s.kind in p["linked_kinds"]]
    plan = sync_pictures(slots, clone, overrides, run)
    log(f"{len(plan.add)} to add, {len(plan.replace)} to replace, {len(plan.same)} unchanged, "
        f"{len(plan.unused)} no longer used by the world (kept)")
    keys = metadata_keys(i.source for i in plan.add + plan.replace)
    log("PNG metadata keys in files to publish: " + (", ".join(f"{k}={n}" for k, n in sorted(keys.items())) or "none"))
    other = sorted(set(keys) - TECHNICAL_KEYS)
    if other:
        log(f"keys beyond the technical ones: {other}")
    if not (apply or push):
        log("dry run: nothing written (pass --apply to commit, --push to publish)")
        return plan
    require_login(p["repository"], run)
    commits = apply_plan(plan, clone, limit, run) if apply else []
    if push:
        origin = _git(clone, "remote", "get-url", "origin", run=run).strip()
        if not origin.removesuffix(".git").rstrip("/").lower().endswith(p["repository"].lower()):
            raise ReleaseError(f"the clone's origin {origin} is not {p['repository']}")
        pushed = push_commits(clone, p["branch"], run)
        urls = [base_address(settings) + a for a in sample_addresses(clone, pushed, run)]
        expected = {u: (clone / u[len(base_address(settings)):]).read_bytes() for u in urls}
        result = wait_for_addresses(urls, expected, minutes, every, log)
        bad = [u for u, (st, _, eq, _) in result.items() if not (st == 200 and eq)]
        if bad:
            raise ReleaseError(f"{len(bad)} sampled addresses did not serve the published bytes: {bad[:3]}")
        log(f"pushed {len(pushed)} commits; {len(urls)} sampled addresses serve the published bytes")
    else:
        log(f"committed {len(commits)} commits locally (not pushed)")
    return plan


# ------------------------------------------------------------------ build

def convert_to_webp(src: Path, dest: Path, quality: int = DEFAULT_WEBP_QUALITY) -> None:
    """Lossy WebP at dest, mode kept, EXIF orientation applied; src is only read."""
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


def build_release(world_dir, content, pictures, tag, clone=None, now=None) -> Path:
    """One .sbworld from two settings: the content version and linked or packed pictures. Returns the file."""
    world_dir = Path(world_dir)
    if pictures not in ("linked", "packed"):
        raise ReleaseError(f"pictures must be linked or packed, not {pictures!r}")
    if not TAG.match(tag or ""):
        raise ReleaseError(f"{tag!r} is not a usable tag")
    settings = load_settings(world_dir)
    world = load_world(world_dir, settings, content)
    slots = picture_slots(world, world_dir)
    linked_kinds = set(settings["pictures"]["linked_kinds"]) if pictures == "linked" else set()
    base = base_address(settings)
    out_dir = release_dir(world_dir, tag)
    stem = f"{settings['name']}_{content}_{pictures}_{tag}"
    out, record_path = out_dir / f"{stem}.sbworld", out_dir / f"{stem}.record.json"
    for target in (out, record_path):
        if target.exists():
            raise ReleaseError(f"refusing to build: {target} exists")

    picture_commit = None
    if linked_kinds:
        if clone is None:
            raise ReleaseError("a linked build needs the picture clone (--clone)")
        records = read_records(Path(clone))
        for s in slots:
            if s.kind not in linked_kinds:
                continue
            if not s.path.is_file():
                raise ReleaseError(f"the picture {s.path} for {s.address} is missing")
            if s.path.suffix.lower() != ".png":
                raise ReleaseError(f"{s.path} is not a PNG file; linked pictures are the original PNG bytes")
            rec = records.get(s.address)
            if rec is None:
                raise ReleaseError(f"{s.address} is not in the picture clone's pictures.json; run `pictures` first")
            if rec["sha256"] != sha256_file(s.path):
                raise ReleaseError(f"{s.address} in pictures.json differs from the world's picture {s.source}; "
                                   "publish it with `pictures` first")
        picture_commit = _git(Path(clone), "rev-parse", "HEAD").strip()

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
                convert = ext != ".webp"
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
            if sets and "neutral" in sets[0].get("expressions", {}):
                c["image"] = sets[0]["expressions"]["neutral"]
        for t in world.get("storyTriggers", []):
            for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS:
                t.pop(k, None)
        when = now or dt.datetime.now(dt.timezone.utc)
        manifest = {
            "format": "sandbox-world", "formatVersion": 2,
            "worldId": world["worldId"], "worldName": world["worldName"],
            "exportedAt": when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z",
            "counts": {"characters": len(world.get("characters", [])), "moods": len(world.get("moods", [])),
                       "bundledAudio": 0, "bundledAssets": len(entries)},
            "bundledMusic": [], "bundledAssets": entries, "missingAssets": 0,
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        (staging / "world.json").write_bytes(
            (json.dumps(world, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        sbtool.cmd_build(staging / "world.json", staging / "manifest.json", assets, out, False, False, False)
    finally:
        staging_ctx.cleanup()
    problems = check_release_archive(out, pictures, base)
    if problems:
        out.unlink(missing_ok=True)
        raise ReleaseError("the release file failed its check and was removed:\n  " + "\n  ".join(problems))
    commit, changed = git_state(world_dir)
    record = {
        "tag": tag, "name": settings["name"], "content": content, "pictures": pictures, "file": out.name,
        "sha256": sha256_file(out), "size": out.stat().st_size,
        "source_commit": commit, "source_changed": changed,
        "picture_commit": picture_commit, "picture_repository": settings["pictures"]["repository"],
    }
    with open(record_path, "x", encoding="utf-8", newline="\n") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    print(f"built {out} ({record['size']:,} bytes)")
    return out


def check_release_archive(path, mode, base) -> list[str]:
    """Problems found re-reading a built archive; empty when it is sound."""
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
        used, links = set(), 0
        for p, s in _walk_strings(world):
            where = ".".join(map(str, p))
            if s.startswith(PREFIX):
                used.add(s[len(PREFIX):])
                if s[len(PREFIX):] not in ids:
                    problems.append(f"reference {s} has no manifest entry")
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
        if mode == "linked" and not links:
            problems.append("a linked file holds no link")
        for c in world.get("characters", []):
            if "cardId" in c:
                problems.append(f"{c.get('name')}: audit-only key cardId left in")
            sets = c.get("spriteSets") or []
            if sets and c.get("image") != sets[0].get("expressions", {}).get("neutral"):
                problems.append(f"{c.get('name')}: image is not the first set's neutral")
        for t in world.get("storyTriggers", []):
            if any(k in t for k in sbtool.AUDIT_ONLY_TRIGGER_KEYS):
                problems.append("audit-only trigger keys left in")
                break
    return problems


# ------------------------------------------------------------------ records, tag-source, publish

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


def tag_source(world_dir, tag, run=default_run, log=print) -> str:
    """Give the source commit named in the tag's records a git tag and push it to the source repository."""
    world_dir = Path(world_dir)
    settings = load_settings(world_dir)
    recs = read_release_records(world_dir, tag)
    commit = recs[0]["source_commit"]
    source = origin_repository(world_dir, run)
    if settings["releases"]["repository"].lower() == source.lower():
        log("the release repository is the source repository: its own release tag is the source tag; nothing to do")
        return "nothing to do"
    require_login(source, run)
    remote = _git(world_dir, "ls-remote", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}", run=run).split("\n")
    shas = {ln.split()[1]: ln.split()[0] for ln in remote if ln.strip()}
    remote_commit = shas.get(f"refs/tags/{tag}^{{}}") or shas.get(f"refs/tags/{tag}")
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


def release_notes(settings: dict, tag: str, recs: list[dict]) -> str:
    lines = [f"{settings['name']} {tag}", "", "Files in this release:"]
    for r in sorted(recs, key=lambda r: r["file"]):
        lines.append(f"- {r['file']}: content {r['content']}, {r['pictures']} pictures, "
                     f"{r['size']:,} bytes, sha256 {r['sha256']}")
    lines += ["", f"Source commit: {recs[0]['source_commit']}"]
    pc = sorted({r["picture_commit"] for r in recs if r.get("picture_commit")})
    if pc:
        lines.append(f"Picture commit: {', '.join(pc)}")
    return "\n".join(lines) + "\n"


def _list_release(run, repo: str, tag: str):
    out = _must(run, ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"])
    pages = json.loads(out or "[]")
    flat = [r for page in pages for r in (page if isinstance(page, list) else [page])]
    return next((r for r in flat if r.get("tag_name") == tag), None)


def _asset_matches(asset: dict, rec: dict) -> bool:
    if asset.get("size") != rec["size"]:
        return False
    if asset.get("state") not in (None, "uploaded"):
        return False
    digest = asset.get("digest")
    return not digest or digest.split(":")[-1] == rec["sha256"]


def publish_release(world_dir, tag, run=default_run, fetch=check_addresses, log=print) -> str:
    """One GitHub release for the tag with every release file attached, made as a draft and published when complete."""
    world_dir = Path(world_dir)
    d = release_dir(world_dir, tag)
    settings = load_settings(world_dir)
    recs = read_release_records(world_dir, tag)
    repo = settings["releases"]["repository"]
    if any(r["source_changed"] for r in recs):
        raise ReleaseError("a record says the world folder had changed tracked files when it was built; "
                           "commit them and build again")
    source = origin_repository(world_dir, run)
    pictures_repo = settings["pictures"]["repository"]
    commit = recs[0]["source_commit"]
    for pc in sorted({r["picture_commit"] for r in recs if r.get("picture_commit")}):
        r = run(["gh", "api", f"repos/{pictures_repo}/commits/{pc}", "--jq", ".sha"])
        if r.returncode != 0:
            raise ReleaseError(f"the picture commit {pc} is not on {pictures_repo}; push the pictures first "
                               f"({(r.stderr or '').strip()[:120]})")
    if repo.lower() != source.lower():
        local = run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}"], cwd=world_dir)
        if local.returncode != 0 or local.stdout.strip() != commit:
            raise ReleaseError(f"the local source clone has no tag {tag} at the recorded commit {commit}; run tag-source first")
    if repo.lower() == source.lower():
        target = commit
    elif repo.lower() == pictures_repo.lower():
        target = next(r["picture_commit"] for r in recs if r.get("picture_commit")) if any(
            r.get("picture_commit") for r in recs) else None
    else:
        target = None
    if target is None:
        raise ReleaseError(f"cannot choose the commit the release of {repo} points at: it is the source repository "
                           "or the picture repository with a recorded picture commit, or nothing")
    require_login(repo, run)

    rel = _list_release(run, repo, tag)
    by_name = {r["file"]: r for r in recs}
    if rel is not None and not rel.get("draft"):
        have = {a["name"]: a for a in rel.get("assets", [])}
        if set(have) == set(by_name) and all(_asset_matches(have[n], by_name[n]) for n in by_name):
            log(f"release {tag} is already published with these files")
            return "already done"
        raise ReleaseError(f"a published release {tag} exists on {repo} and differs from the records; "
                           "it is never replaced")
    if rel is None:
        if _exists(run(["gh", "api", f"repos/{repo}/git/ref/tags/{tag}"])):
            raise ReleaseError(f"a git tag {tag} exists on {repo} with no release; it is not touched")
        _must(run, ["gh", "release", "create", tag, "--repo", repo, "--draft", "--target", target,
                    "--title", f"{settings['name']} {tag}", "--notes", release_notes(settings, tag, recs)])
        rel = _list_release(run, repo, tag)
        if rel is None:
            raise ReleaseError("the draft release was created but cannot be found")
    have = {a["name"]: a for a in rel.get("assets", [])}
    extra = sorted(set(have) - set(by_name))
    if extra:
        raise ReleaseError(f"the draft holds files that are not in the records: {extra}")
    for name, rec in sorted(by_name.items()):
        a = have.get(name)
        if a is not None and not _asset_matches(a, rec):
            _must(run, ["gh", "api", "-X", "DELETE", f"repos/{repo}/releases/assets/{a['id']}"])  # draft only
            a = None
        if a is None:
            _must(run, ["gh", "release", "upload", tag, str(d / name), "--repo", repo])
    rel = _list_release(run, repo, tag)
    have = {a["name"]: a for a in rel.get("assets", [])}
    wrong = [n for n, r in by_name.items() if n not in have or not _asset_matches(have[n], r)]
    if wrong:
        raise ReleaseError(f"files on the draft do not match the local files: {wrong}")
    _must(run, ["gh", "release", "edit", tag, "--repo", repo, "--draft=false"])
    log(f"published release {tag} on {repo} with {len(by_name)} files")

    visibility = _must(run, ["gh", "repo", "view", repo, "--json", "visibility", "--jq", ".visibility"]).strip()
    rel = _list_release(run, repo, tag)
    have = {a["name"]: a for a in rel.get("assets", [])} if rel else {}
    wrong = [n for n, r in by_name.items() if n not in have or not _asset_matches(have[n], r)]
    if wrong or (rel and rel.get("draft")):
        raise ReleaseError(f"the published release does not match the records: {wrong}")
    if visibility.upper() == "PUBLIC":
        linked = [r for r in recs if r["pictures"] == "linked"]
        urls = {have[r["file"]]["browser_download_url"]: r for r in linked}
        for url, (status, _ctype, body) in fetch(list(urls)).items():
            if status != 200 or sha256_bytes(body) != urls[url]["sha256"]:
                raise ReleaseError(f"the public download {url} did not serve the recorded bytes (status {status})")
        log(f"{len(urls)} linked files download with no login and match their digests")
    return "published"


# ------------------------------------------------------------------ cli

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pictures", help="publish the linked pictures to the picture clone")
    s.add_argument("--world", type=Path, required=True)
    s.add_argument("--clone", type=Path, required=True)
    s.add_argument("--apply", action="store_true", help="copy and commit (default: print the plan)")
    s.add_argument("--push", action="store_true", help="push the commits and check the host serves them")
    s.add_argument("--override", action="append", default=[], metavar="ADDRESS=FILE",
                   help="publish FILE at an existing ADDRESS for this run instead of the world's picture")
    b = sub.add_parser("build", help="write one release file")
    b.add_argument("--world", type=Path, required=True)
    b.add_argument("--content", required=True)
    b.add_argument("--pictures", choices=["linked", "packed"], required=True)
    b.add_argument("--tag", required=True)
    b.add_argument("--clone", type=Path, help="the picture clone (a linked build needs it)")
    for name in ("tag-source", "publish"):
        t = sub.add_parser(name)
        t.add_argument("--world", type=Path, required=True)
        t.add_argument("--tag", required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "pictures":
            overrides = {}
            for o in a.override:
                addr, _, f = o.partition("=")
                if not f:
                    raise ReleaseError(f"--override takes ADDRESS=FILE, not {o!r}")
                overrides[addr] = Path(f)
            cmd_pictures(a.world, a.clone, a.apply or a.push, a.push, overrides)
        elif a.cmd == "build":
            build_release(a.world, a.content, a.pictures, a.tag, a.clone)
        elif a.cmd == "tag-source":
            tag_source(a.world, a.tag)
        else:
            publish_release(a.world, a.tag)
    except (ReleaseError, sbtool.ToolError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
