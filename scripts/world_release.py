#!/usr/bin/env python3
"""Release command for a world kept as a world repository.

A world folder holds built world files (their picture fields are paths to source pictures) and a settings file
release.json at its root:

    {"name": "My-World",
     "contents": {"club": {"world_file": "club/world.json"}},
     "host": {"kind": "b2", "bucket": "BUCKET", "download_base": "https://HOST/file/BUCKET"},
     "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
     "releases": {"prefix": "releases"}}

The command names no world, account or bucket: all of that is in release.json. The settings hold no key. The key is
read only from the environment variables B2_APPLICATION_KEY_ID and B2_APPLICATION_KEY, and its value is never written
to a file, a record, a log line or an error message.

Usage:
    python world_release.py pictures --world W [--apply] [--override ADDRESS=FILE ...]
    python world_release.py build --world W --content NAME --pictures linked|packed --tag TAG
    python world_release.py tag-source --world W --tag TAG
    python world_release.py publish --world W --tag TAG

Every picture field of a world file is a slot; its address comes from its place in the world, never from the source
file's name:
    sprites/<character>/<sprite set>/<expression>.png    (a set's base picture uses its neutral's address)
    locations/<location entry name>.png
    menu/background.png    menu/thumbnail.png

`pictures` uploads each added or replaced picture to <pictures prefix>/<address> and records it in
published/pictures.json (address, SHA-256, size, upload time), tracked in the source repository. `publish` uploads
the files of one tag to <releases prefix>/<tag>/ and then lists the tag in releases/index.html. No code path deletes
or hides a B2 file version, or deletes or renames a picture address: a replaced name gets a new version and B2 keeps
the older ones. `tag-source` keeps its GitHub login check: the active login must own the source repository.
Output is non-destructive: an existing release file is refused, never overwritten. Needs Pillow (WebP conversion and
the PNG metadata count) and, for tag-source, git and the GitHub command-line tool.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import html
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
from html.parser import HTMLParser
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
COMPONENT = re.compile(r"^[A-Za-z0-9._-]+$")
BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{4,61}[a-z0-9]$")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TECHNICAL_KEYS = {"icc_profile", "gamma", "dpi", "chromaticity", "srgb", "aspect", "transparency", "interlace"}
KEY_ID_VAR, KEY_VAR = "B2_APPLICATION_KEY_ID", "B2_APPLICATION_KEY"
PICTURE_CACHE_CONTROL = "max-age=300"
INDEX_CACHE_CONTROL = "max-age=60"
SAMPLE_SIZE = 20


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
        host = s["host"]
        if host["kind"] != "b2":
            raise ReleaseError(f"host.kind {host['kind']!r} is not supported; only b2 is")
        if not BUCKET_NAME.match(host["bucket"]):
            raise ReleaseError(f"host.bucket {host['bucket']!r} is not a bucket name")
        base = host["download_base"]
        if not isinstance(base, str) or not re.fullmatch(
                r"https://[a-z0-9-]+(\.[a-z0-9-]+)*\.backblazeb2\.com/file/" + re.escape(host["bucket"]), base.rstrip("/")):
            raise ReleaseError("host.download_base must be https://<host>.backblazeb2.com/file/<bucket> "
                               f"with the bucket {host['bucket']}")
        host["download_base"] = base.rstrip("/")
        check_component(s["pictures"]["prefix"], "pictures.prefix")
        check_component(s["releases"]["prefix"], "releases.prefix")
        if s["pictures"]["prefix"] == s["releases"]["prefix"]:
            raise ReleaseError("pictures.prefix and releases.prefix must be different")
        bad = [k for k in s["pictures"]["linked_kinds"] if k not in KINDS]
        if bad:
            raise ReleaseError(f"linked_kinds {bad} are not among {list(KINDS)}")
    except (KeyError, TypeError) as exc:
        raise ReleaseError(f"release.json is missing or malformed: {exc!r}")
    return s


def base_address(settings: dict) -> str:
    """The start of every linked picture's address: <download_base>/<pictures prefix>/."""
    return f"{settings['host']['download_base']}/{settings['pictures']['prefix']}/"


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



# ------------------------------------------------------------------ the B2 client and the key

def redact(text: str, secrets) -> str:
    """Remove every secret (and the Basic header built from the pair) from a message."""
    out = str(text)
    secrets = [s for s in secrets if s]
    if len(secrets) == 2:
        secrets = [base64.b64encode(f"{secrets[0]}:{secrets[1]}".encode()).decode()] + secrets
    for s in sorted(secrets, key=len, reverse=True):
        out = out.replace(s, "[removed]")
    return out


def urllib_http(method, url, headers, body=None, timeout=600):
    """(status, headers, body bytes). A network failure gives status 0 with the error text as the body."""
    req = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, dict(e.headers or {}), e.read()
        finally:
            e.close()
    except Exception as e:  # network errors are findings, not crashes
        return 0, {}, f"{type(e).__name__}".encode()


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class B2Client:
    """The four calls of B2's native API that the command needs: authorize, upload, list file names, read a file.

    It has no call that deletes, hides or copies a file. Tests pass a recording stand-in with the same four methods.
    Request shapes follow Backblaze's native API version 3 as understood; the first live run checks them."""

    API = "https://api.backblazeb2.com"

    def __init__(self, key_id, key, bucket, http=urllib_http, sleep=time.sleep):
        self._key_id, self._key, self.bucket = key_id, key, bucket
        self._http, self._sleep = http, sleep
        self._auth = None

    # -- plumbing
    def _fail(self, what, status, body):
        detail = ""
        try:
            j = json.loads(body.decode("utf-8"))
            detail = f" {j.get('code', '')} {j.get('message', '')}".rstrip()
        except Exception:
            pass
        raise ReleaseError(redact(f"B2 {what} failed: HTTP {status}{detail}", [self._key_id, self._key]))

    def _authorize(self):
        if self._auth is None:
            token = base64.b64encode(f"{self._key_id}:{self._key}".encode()).decode()
            status, _h, body = self._http("GET", f"{self.API}/b2api/v3/b2_authorize_account", {"Authorization": f"Basic {token}"})
            if status != 200:
                self._fail("authorize", status, body)
            j = json.loads(body.decode("utf-8"))
            storage = j["apiInfo"]["storageApi"]
            allowed = storage.get("allowed") or {}
            buckets = allowed.get("buckets")
            self._auth = {"token": j["authorizationToken"], "api": storage["apiUrl"], "download": storage["downloadUrl"],
                          "buckets": buckets, "capabilities": allowed.get("capabilities") or []}
        return self._auth

    def _bucket_id(self):
        for b in self._authorize()["buckets"] or []:
            if b.get("name") == self.bucket:
                return b["id"]
        raise ReleaseError(f"the key does not name the bucket {self.bucket}")

    def _post(self, what, call, payload):
        a = self._authorize()
        status, _h, body = self._http("POST", f"{a['api']}/b2api/v3/{call}",
                                      {"Authorization": a["token"], "Content-Type": "application/json"},
                                      json.dumps(payload).encode("utf-8"))
        if status != 200:
            self._fail(what, status, body)
        return json.loads(body.decode("utf-8"))

    # -- the four calls
    def authorize(self) -> dict:
        """{"buckets": [{"id", "name"}] or None when the key is not restricted, "capabilities": [...]}."""
        a = self._authorize()
        return {"buckets": a["buckets"], "capabilities": list(a["capabilities"])}

    def upload(self, name, source, content_type, cache_control=None) -> dict:
        """Upload bytes or a file under `name` (a new version when the name exists). Returns name, size, sha1, uploaded."""
        if isinstance(source, Path):
            sha1, size = sha1_file(source), source.stat().st_size
        else:
            source = bytes(source)
            sha1, size = hashlib.sha1(source).hexdigest(), len(source)
        last = (0, b"")
        for attempt in range(3):
            if attempt:
                self._sleep(2 ** attempt)
            slot = self._post("get upload address", "b2_get_upload_url", {"bucketId": self._bucket_id()})
            headers = {"Authorization": slot["authorizationToken"],
                       "X-Bz-File-Name": urllib.parse.quote(name, safe="/"),
                       "Content-Type": content_type, "Content-Length": str(size), "X-Bz-Content-Sha1": sha1}
            if cache_control:
                headers["X-Bz-Info-b2-cache-control"] = cache_control
            if isinstance(source, Path):
                with open(source, "rb") as fh:
                    status, _h, body = self._http("POST", slot["uploadUrl"], headers, fh)
            else:
                status, _h, body = self._http("POST", slot["uploadUrl"], headers, source)
            if status == 200:
                j = json.loads(body.decode("utf-8"))
                return {"name": j["fileName"], "size": j["contentLength"], "sha1": j["contentSha1"],
                        "uploaded": j.get("uploadTimestamp")}
            last = (status, body)
            if not (status in (0, 408, 429) or status >= 500):
                break
        self._fail(f"upload of {name}", *last)

    def list_files(self, prefix) -> list:
        """The newest version of every file name that starts with `prefix`: name, size, sha1, uploaded."""
        out, start = [], None
        while True:
            payload = {"bucketId": self._bucket_id(), "prefix": prefix, "maxFileCount": 1000}
            if start:
                payload["startFileName"] = start
            j = self._post("list file names", "b2_list_file_names", payload)
            out += [{"name": f["fileName"], "size": f["contentLength"], "sha1": f.get("contentSha1"),
                     "uploaded": f.get("uploadTimestamp")} for f in j["files"] if f.get("action", "upload") == "upload"]
            start = j.get("nextFileName")
            if not start:
                return out

    def read(self, name):
        """The newest version of a file as bytes with the key, or None when the name does not exist."""
        a = self._authorize()
        url = f"{a['download']}/file/{self.bucket}/{urllib.parse.quote(name, safe='/')}"
        status, _h, body = self._http("GET", url, {"Authorization": a["token"]})
        if status == 404:
            return None
        if status != 200:
            self._fail(f"read of {name}", status, body)
        return body


def b2_from_env(settings: dict, environ=None, http=urllib_http) -> B2Client:
    """The client for the settings' bucket, with the key read only from the two environment variables."""
    env = os.environ if environ is None else environ
    key_id, key = env.get(KEY_ID_VAR), env.get(KEY_VAR)
    if not key_id or not key:
        raise ReleaseError(f"{KEY_ID_VAR} and {KEY_VAR} must both be set in the environment to write to the bucket")
    return B2Client(key_id, key, settings["host"]["bucket"], http=http)


def require_bucket_key(settings: dict, b2) -> None:
    """Refuse unless the key is restricted to the settings' bucket and can list and write files."""
    if b2 is None:
        raise ReleaseError("no application key: set the two environment variables to write to the bucket")
    info = b2.authorize()
    buckets = info.get("buckets")
    if not buckets or len(buckets) != 1:
        raise ReleaseError("the application key is not restricted to one bucket; make a key for the bucket alone")
    if buckets[0].get("name") != settings["host"]["bucket"]:
        raise ReleaseError(f"the application key belongs to another bucket than {settings['host']['bucket']}")
    missing = [c for c in ("listFiles", "writeFiles") if c not in info.get("capabilities", [])]
    if missing:
        raise ReleaseError(f"the application key lacks the capabilities {missing}")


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


def apply_plan(plan: Plan, b2, settings: dict, world_dir, log=print) -> list[Item]:
    """Upload each added or replaced picture and write the record after each, so a broken run resumes.

    Before an upload the name is listed on B2: when its newest version already has the source's SHA-1 (a run stopped
    after the upload and before the record), the picture is recorded without a second upload. New entries are
    recorded as not yet verified anonymously."""
    record = read_record(world_dir)
    prefix = settings["pictures"]["prefix"]
    done = []
    replaced = {i.address for i in plan.replace}
    for it in sorted(plan.add + plan.replace, key=lambda i: i.address):
        name = f"{prefix}/{it.address}"
        have = next((f for f in b2.list_files(name) if f["name"] == name), None)
        if have is not None and have["size"] == it.size and have["sha1"] == sha1_file(it.source):
            log(f"{name} is already in the bucket with these bytes; recorded without an upload")
        else:
            b2.upload(name, it.source, "image/png", PICTURE_CACHE_CONTROL)
        entry = {"sha256": it.sha256, "size": it.size, "verified": False,
                 "uploaded": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        if it.address in replaced:
            entry["replaced"] = True
        record[it.address] = entry
        write_record(world_dir, record)
        done.append(it)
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


# ------------------------------------------------------------------ pictures command

def metadata_keys(paths) -> Counter:
    """How many PNG files carry each embedded metadata key (key names only)."""
    count: Counter = Counter()
    for p in paths:
        with Image.open(p) as im:
            keys = set(im.info) | ({"exif"} if im.getexif() else set())
        count.update(keys)
    return count


def cmd_pictures(world_dir, apply=False, overrides=None, b2=None, fetch=check_addresses, minutes=10, every=30,
                 log=print, sleep=time.sleep, rng=random) -> Plan:
    world_dir = Path(world_dir)
    settings = load_settings(world_dir)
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
    require_bucket_key(settings, b2)
    done = apply_plan(plan, b2, settings, world_dir, log)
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
    log(f"uploaded {len(done)} pictures; {len(expected)} sampled addresses serve the uploaded bytes with no login")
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


def build_release(world_dir, content, pictures, tag, now=None) -> Path:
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

    pictures_record_sha256 = None
    if linked_kinds:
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
        "pictures_record_sha256": pictures_record_sha256,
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


def index_name(settings: dict) -> str:
    return f"{settings['releases']['prefix']}/index.html"


def tag_folder(settings: dict, tag: str) -> str:
    return f"{settings['releases']['prefix']}/{tag}/"


def release_url(settings: dict, tag: str, name: str) -> str:
    return f"{settings['host']['download_base']}/{tag_folder(settings, tag)}{urllib.parse.quote(name)}"


def render_index(settings: dict, listed: dict) -> str:
    """The one index page: each published version with a link to each of its files. No local path appears in it."""
    esc = html.escape
    lines = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             f"<title>{esc(settings['name'])} releases</title></head><body>", f"<h1>{esc(settings['name'])} releases</h1>"]
    for tag in sorted(listed):
        lines.append(f'<section data-tag="{esc(tag)}"><h2>{esc(tag)}</h2><ul>')
        for f in sorted(listed[tag], key=lambda f: f["name"]):
            lines.append(f'<li data-name="{esc(f["name"])}" data-size="{f["size"]}" data-sha256="{esc(f["sha256"])}">'
                         f'<a href="{esc(release_url(settings, tag, f["name"]))}">{esc(f["name"])}</a> '
                         f'({f["size"]:,} bytes, sha256 {esc(f["sha256"])})</li>')
        lines.append("</ul></section>")
    lines.append("</body></html>")
    return "\n".join(lines) + "\n"


class _IndexReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.listed, self._tag = {}, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section" and "data-tag" in a:
            self._tag = a["data-tag"]
            self.listed[self._tag] = []
        elif tag == "li" and self._tag is not None and "data-name" in a:
            self.listed[self._tag].append({"name": a["data-name"], "size": int(a["data-size"]), "sha256": a["data-sha256"]})

    def handle_endtag(self, tag):
        if tag == "section":
            self._tag = None


def parse_index(text: str) -> dict:
    """{tag: [{"name", "size", "sha256"}]} read back from an index page; empty for no page."""
    reader = _IndexReader()
    reader.feed(text or "")
    return reader.listed


def _files_of(recs: list[dict]) -> dict:
    return {r["file"]: (r["size"], r["sha256"]) for r in recs}


def publish_release(world_dir, tag, b2, run=default_run, fetch=check_addresses, log=print, minutes=10, every=30,
                    sleep=time.sleep) -> str:
    """Upload the tag's release files to <releases prefix>/<tag>/, then list the tag in the index.

    A tag is published once the index lists it. Before that a second run finishes a broken one."""
    world_dir = Path(world_dir)
    d = release_dir(world_dir, tag)
    settings = load_settings(world_dir)
    recs = read_release_records(world_dir, tag)
    if any(r["source_changed"] for r in recs):
        raise ReleaseError("a record says the world folder had changed tracked files when it was built; "
                           "commit them and build again")
    record_file = pictures_record_file(world_dir)
    current = sha256_file(record_file) if record_file.is_file() else None
    for r in recs:
        if r["pictures"] == "linked" and r.get("pictures_record_sha256") != current:
            raise ReleaseError(f"published/pictures.json differs from the one {r['file']} was built with; "
                               "build the files again")
    have_variants = {(r["content"], r["pictures"]) for r in recs}
    lacking = sorted((c, m) for c in settings["contents"] for m in ("linked", "packed") if (c, m) not in have_variants)
    if lacking:
        raise ReleaseError(f"the records of tag {tag} lack these variants: "
                           + ", ".join(f"{c} {m}" for c, m in lacking) + "; build them first")
    commit = recs[0]["source_commit"]
    if remote_tag_commit(world_dir, tag, run) != commit:
        raise ReleaseError(f"the source repository does not hold the tag {tag} at the recorded commit {commit}; "
                           "run tag-source first")
    require_bucket_key(settings, b2)

    by_name = {r["file"]: r for r in recs}
    index = index_name(settings)
    listed = parse_index((b2.read(index) or b"").decode("utf-8"))
    if tag in listed:
        if {f["name"]: (f["size"], f["sha256"]) for f in listed[tag]} == _files_of(recs):
            on_b2 = {f["name"]: f for f in b2.list_files(tag_folder(settings, tag))}
            for name, rec in sorted(by_name.items()):
                e = on_b2.get(tag_folder(settings, tag) + name)
                if e is None:
                    raise ReleaseError(f"{name} of the listed tag {tag} is missing from the bucket")
                if e["size"] != rec["size"] or e["sha1"] != sha1_file(d / name):
                    raise ReleaseError(f"{name} of the listed tag {tag} in the bucket differs from the records")
            log(f"release {tag} is already published with these files")
            return "already done"
        raise ReleaseError(f"the index lists {tag} and it differs from the records; "
                           "a published tag is never uploaded again")

    folder = tag_folder(settings, tag)
    existing = {f["name"]: f for f in b2.list_files(folder)}
    extra = sorted(n[len(folder):] for n in set(existing) - {folder + n for n in by_name})
    if extra:
        raise ReleaseError(f"the folder {folder} holds files that are not in the records: {extra}")
    local_sha1 = {}
    for name, rec in sorted(by_name.items()):
        local_sha1[name] = sha1_file(d / name)
        e = existing.get(folder + name)
        if e is not None and e["size"] == rec["size"] and e["sha1"] == local_sha1[name]:
            log(f"{folder}{name} is already in the bucket")
            continue
        b2.upload(folder + name, d / name, "application/octet-stream")
        log(f"uploaded {folder}{name}")

    reported = {f["name"]: f for f in b2.list_files(folder)}
    wrong = [n for n, r in by_name.items()
             if reported.get(folder + n) is None or reported[folder + n]["size"] != r["size"]
             or reported[folder + n]["sha1"] != local_sha1[n]]
    if wrong:
        raise ReleaseError(f"B2 reports another size or SHA-1 than the local files for {wrong}; the tag is not listed")

    linked = {release_url(settings, tag, r["file"]): (d / r["file"]).read_bytes() for r in recs if r["pictures"] == "linked"}
    if linked:
        result = wait_for_addresses(list(linked), linked, minutes, every, log, sleep, fetch)
        bad = [u for u, (st, _, eq, _) in result.items() if not (st == 200 and eq)]
        if bad:
            raise ReleaseError(f"{len(bad)} linked release files did not serve the recorded bytes with no login: {bad[:2]}")

    listed[tag] = [{"name": n, "size": r["size"], "sha256": r["sha256"]} for n, r in sorted(by_name.items())]
    b2.upload(index, render_index(settings, listed).encode("utf-8"), "text/html; charset=utf-8", INDEX_CACHE_CONTROL)
    back = parse_index((b2.read(index) or b"").decode("utf-8"))
    if tag not in back:
        raise ReleaseError("the index was uploaded but does not list the tag when read back")
    log(f"published {tag}: {len(by_name)} files and the index {settings['host']['download_base']}/{index}")
    return "published"


# ------------------------------------------------------------------ cli

def main(argv=None, environ=None, make_client=None, fetch=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pictures", help="upload the linked pictures to the bucket")
    s.add_argument("--world", type=Path, required=True)
    s.add_argument("--apply", action="store_true", help="upload (default: print the plan)")
    s.add_argument("--override", action="append", default=[], metavar="ADDRESS=FILE",
                   help="upload FILE at an existing ADDRESS for this run instead of the world's picture")
    b = sub.add_parser("build", help="write one release file")
    b.add_argument("--world", type=Path, required=True)
    b.add_argument("--content", required=True)
    b.add_argument("--pictures", choices=["linked", "packed"], required=True)
    b.add_argument("--tag", required=True)
    for name in ("tag-source", "publish"):
        t = sub.add_parser(name)
        t.add_argument("--world", type=Path, required=True)
        t.add_argument("--tag", required=True)
    a = p.parse_args(argv)
    env = os.environ if environ is None else environ
    secrets = [env.get(KEY_ID_VAR), env.get(KEY_VAR)]
    make_client = make_client or (lambda settings, e: b2_from_env(settings, e))
    extra = {"fetch": fetch} if fetch else {}
    try:
        if a.cmd == "pictures":
            overrides = {}
            for o in a.override:
                addr, _, f = o.partition("=")
                if not f:
                    raise ReleaseError(f"--override takes ADDRESS=FILE, not {o!r}")
                overrides[addr] = Path(f)
            client = make_client(load_settings(a.world), env) if a.apply else None
            cmd_pictures(a.world, a.apply, overrides, client, **extra)
        elif a.cmd == "build":
            build_release(a.world, a.content, a.pictures, a.tag)
        elif a.cmd == "tag-source":
            tag_source(a.world, a.tag)
        else:
            publish_release(a.world, a.tag, make_client(load_settings(a.world), env), **extra)
    except (ReleaseError, sbtool.ToolError) as exc:
        print(f"error: {redact(exc, secrets)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
