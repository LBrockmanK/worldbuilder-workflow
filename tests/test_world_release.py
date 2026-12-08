"""Tests for world_release.py: the release command for a world kept as a world repository.

Run: python -m pytest tests/test_world_release.py
The tests use a tiny world fixture built in a temporary folder, real git on local folders, a recording stand-in for
the B2 client (FakeB2) and for the git/GitHub commands (FakeGit), and a local http.server for the address checks.
They never reach a bucket, the network or GitHub. The key values in them are stand-ins.
"""
import functools
import hashlib
import http.server
import inspect
import json
import random
import re
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import world_release as wr  # noqa: E402

BUCKET = "the-bucket-abc123"
DOWNLOAD = f"https://f000.backblazeb2.com/file/{BUCKET}"
BASE = f"{DOWNLOAD}/pictures/"
SOURCE = "srcowner/The-World-source"
KEY_ID = "stand-in-key-id-000111"
KEY = "stand-in-application-key-222333"
ENV = {"B2_APPLICATION_KEY_ID": KEY_ID, "B2_APPLICATION_KEY": KEY}
GIT_ENV = ["-c", "user.name=T", "-c", "user.email=t@example.invalid"]


def git(cwd, *args):
    r = subprocess.run(["git", *GIT_ENV, *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def png(path: Path, color, size=(8, 8)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, color).save(path)


def make_world(root: Path):
    """A world folder: two content versions on the same pictures, three characters' worth of slots."""
    root.mkdir(parents=True)
    pics = {
        "art/n/aoife.png": (255, 0, 0, 255), "art/e/aoife_happy.png": (0, 255, 0, 255),
        "art/n/bo_a.png": (0, 0, 255, 255), "art/n/bo_b.png": (10, 10, 10, 255),
        "art/l/foyer_day.png": (1, 2, 3, 255), "art/l/foyer_night.png": (4, 5, 6, 255),
        "art/menu_bg.png": (7, 8, 9, 255), "art/menu_thumb.png": (9, 8, 7, 255),
    }
    for rel, color in pics.items():
        png(root / rel, color)

    def world(text):
        return {
            "worldName": "The World", "worldId": "the_world", "settingSummary": text, "moods": ["a", "b"],
            "characters": [
                {"name": "Aoife", "cardId": "aoife", "image": "", "spriteSets": [
                    {"name": "default", "baseImage": "art/n/aoife.png",
                     "expressions": {"neutral": "art/n/aoife.png", "happy": "art/e/aoife_happy.png"}}]},
                {"name": "Bo Peep", "image": "", "spriteSets": [
                    {"name": "default", "baseImage": "art/n/bo_a.png", "expressions": {"neutral": "art/n/bo_a.png"}},
                    {"name": "alt", "baseImage": "art/n/bo_b.png", "expressions": {"neutral": "art/n/bo_b.png"}}]},
            ],
            "storyTriggers": [{"name": "t", "kind": "character", "justification": "because"}],
            "locations": {"Day": [{"name": "foyer_day", "url": "art/l/foyer_day.png", "prompt": "x"}],
                          "Night": [{"name": "foyer_night", "url": "art/l/foyer_night.png", "prompt": "y"}]},
            "mainMenuBackground": "art/menu_bg.png", "mainMenuBackgroundThumbnail": "art/menu_thumb.png",
        }
    for name, text in (("club", "club text"), ("gemini", "gemini text")):
        (root / name).mkdir()
        (root / name / "world.json").write_text(json.dumps(world(text), indent=2), encoding="utf-8")
    (root / "release.json").write_text(json.dumps(settings_dict()), encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text("art/\nexports/\n", encoding="utf-8")
    git(root, "add", ".gitignore", "release.json", "club", "gemini")
    git(root, "commit", "-q", "-m", "world")
    return root


def settings_dict():
    return {
        "name": "The-World",
        "contents": {"club": {"world_file": "club/world.json"}, "gemini": {"world_file": "gemini/world.json"}},
        "host": {"kind": "b2", "bucket": BUCKET, "download_base": DOWNLOAD},
        "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
        "releases": {"prefix": "releases"}}


def sha1_of(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


class FakeB2:
    """A recording stand-in for the B2 client. It keeps every version of every name and has no way to delete."""

    def __init__(self, buckets=((BUCKET, "id1"),), capabilities=("listFiles", "readFiles", "writeFiles"), fail_at=None,
                 report_wrong_sha1=()):
        self.buckets = [{"id": i, "name": n} for n, i in buckets] if buckets is not None else None
        self.capabilities = list(capabilities)
        self.versions = {}      # name -> list of {"data", "content_type", "cache_control"}
        self.uploads = []       # names, in upload order
        self.mutations, self.fail_at = 0, fail_at
        self.report_wrong_sha1 = set(report_wrong_sha1)

    def authorize(self):
        return {"buckets": self.buckets, "capabilities": self.capabilities}

    def upload(self, name, source, content_type, cache_control=None):
        self.mutations += 1
        if self.fail_at == self.mutations:
            raise RuntimeError(f"broken at upload {self.mutations}")
        data = Path(source).read_bytes() if isinstance(source, Path) else bytes(source)
        self.versions.setdefault(name, []).append(
            {"data": data, "content_type": content_type, "cache_control": cache_control})
        self.uploads.append(name)
        return self._report(name)

    def _report(self, name):
        data = self.versions[name][-1]["data"]
        sha1 = "0" * 40 if name in self.report_wrong_sha1 else sha1_of(data)
        return {"name": name, "size": len(data), "sha1": sha1, "uploaded": 1_700_000_000_000}

    def list_files(self, prefix):
        return [self._report(n) for n in sorted(self.versions) if n.startswith(prefix)]

    def read(self, name):
        return self.versions[name][-1]["data"] if name in self.versions else None

    def newest(self, name):
        return self.versions[name][-1]["data"]


def served(b2):
    """The anonymous fetch function of the tests: serves the newest version of each name under DOWNLOAD."""
    def fetch(urls):
        out = {}
        for u in urls:
            name = u[len(DOWNLOAD) + 1:]
            out[u] = (200, "x", b2.versions[name][-1]["data"]) if name in b2.versions else (404, "", b"")
        return out
    return fetch


class FakeGit:
    """A recording stand-in for git and the GitHub tool, for tag-source and for publish's source-tag check."""

    def __init__(self, login="srcowner", source=SOURCE, local_tags=None, remote_tags=None):
        self.login, self.source = login, source
        self.local_tags, self.remote_tags = dict(local_tags or {}), dict(remote_tags or {})
        self.calls = []

    def ok(self, out=""):
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    def fail(self, err=""):
        return SimpleNamespace(returncode=1, stdout="", stderr=err)

    def __call__(self, argv, cwd=None):
        self.calls.append(list(argv))
        a = list(argv)
        if a[:3] == ["gh", "api", "user"]:
            return self.ok(self.login + "\n")
        if a[:3] == ["git", "remote", "get-url"]:
            return self.ok(f"https://github.com/{self.source}.git\n")
        if a[:2] == ["git", "rev-parse"]:
            tag = a[-1].split("/")[-1].split("^")[0]
            return self.ok(self.local_tags[tag] + "\n") if tag in self.local_tags else self.fail()
        if a[:2] == ["git", "ls-remote"]:
            return self.ok("\n".join(f"{c}\trefs/tags/{t}" for t, c in self.remote_tags.items()))
        if a[:2] == ["git", "tag"]:
            self.local_tags[a[2]] = a[3]
            return self.ok()
        if a[:2] == ["git", "push"]:
            tag = a[-1].split("/")[-1]
            self.remote_tags[tag] = self.local_tags[tag]
            return self.ok()
        raise AssertionError(f"unexpected call {a}")


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path / "world")


@pytest.fixture
def b2():
    return FakeB2()


def slots_of(world_dir):
    return wr.all_slots(world_dir, wr.load_settings(world_dir))


def run_pictures(world, b2, overrides=None, **kw):
    kw.setdefault("log", lambda *_: None)
    kw.setdefault("rng", random.Random(1))
    return wr.cmd_pictures(world, apply=True, overrides=overrides, b2=b2, fetch=served(b2), **kw)


def published_world(world, b2):
    """The world after one full publication of its pictures, with the record committed in the source repository."""
    run_pictures(world, b2)
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "pictures record")
    return world


def record_of(world):
    return wr.read_record(world)



# ---------------------------------------------------------------- settings and the key

def write_settings(world, edit):
    s = settings_dict()
    edit(s)
    (world / "release.json").write_text(json.dumps(s), encoding="utf-8")


def test_settings_have_the_b2_shape(world):
    s = wr.load_settings(world)
    assert s["host"] == {"kind": "b2", "bucket": BUCKET, "download_base": DOWNLOAD}
    assert s["pictures"]["prefix"] == "pictures" and s["releases"]["prefix"] == "releases"
    assert wr.base_address(s) == BASE


@pytest.mark.parametrize("edit,match", [
    (lambda s: s["host"].update(kind="github"), "host.kind"),
    (lambda s: s["host"].pop("bucket"), "malformed"),
    (lambda s: s["host"].update(bucket="Bad Bucket"), "bucket"),
    (lambda s: s["host"].update(download_base="http://f000.backblazeb2.com/file/" + BUCKET), "download_base"),
    (lambda s: s["host"].update(download_base="https://example.com/file/" + BUCKET), "download_base"),
    (lambda s: s["host"].update(download_base="https://f000.backblazeb2.com/file/another-bucket-zzz"), "download_base"),
    (lambda s: s["host"].update(download_base="https://f000.backblazeb2.com"), "download_base"),
    (lambda s: s["pictures"].update(prefix="a/b"), "not plain letters"),
    (lambda s: s["releases"].update(prefix="pictures"), "different"),
    (lambda s: s["pictures"].update(linked_kinds=["video"]), "linked_kinds"),
    (lambda s: s.pop("host"), "malformed"),
])
def test_bad_settings_are_refused(world, edit, match):
    write_settings(world, edit)
    with pytest.raises(wr.ReleaseError, match=match):
        wr.load_settings(world)


def test_the_client_is_not_made_without_both_environment_variables():
    s = settings_dict()
    for env in ({}, {"B2_APPLICATION_KEY_ID": KEY_ID}, {"B2_APPLICATION_KEY": KEY}):
        with pytest.raises(wr.ReleaseError, match="B2_APPLICATION_KEY_ID and B2_APPLICATION_KEY") as e:
            wr.b2_from_env(s, env)
        assert KEY not in str(e.value) and KEY_ID not in str(e.value)
    assert wr.b2_from_env(s, ENV) is not None


def test_require_bucket_key_passes_for_a_key_restricted_to_the_bucket(world, b2):
    wr.require_bucket_key(wr.load_settings(world), b2)


def test_require_bucket_key_is_refused_with_no_key(world):
    with pytest.raises(wr.ReleaseError, match="no application key"):
        wr.require_bucket_key(wr.load_settings(world), None)


@pytest.mark.parametrize("fake,match", [
    (FakeB2(buckets=(("another-bucket", "id9"),)), "another bucket"),
    (FakeB2(buckets=None), "not restricted to one bucket"),
    (FakeB2(buckets=((BUCKET, "id1"), ("another-bucket", "id9"))), "not restricted to one bucket"),
    (FakeB2(capabilities=("listFiles",)), "writeFiles"),
])
def test_require_bucket_key_is_refused_for_the_wrong_key(world, fake, match):
    with pytest.raises(wr.ReleaseError, match=match) as e:
        wr.require_bucket_key(wr.load_settings(world), fake)
    assert KEY not in str(e.value) and KEY_ID not in str(e.value)


# ---------------------------------------------------------------- the B2 client over a stand-in transport

class FakeHTTP:
    """Records each request and answers like B2's native API (version 3, as understood; checked on the first live run)."""

    def __init__(self, upload_failures=0, echo_key_in_errors=False):
        self.requests, self.upload_failures, self.echo = [], upload_failures, echo_key_in_errors
        self.stored = {}

    def __call__(self, method, url, headers, body=None):
        body_bytes = body.read() if hasattr(body, "read") else body
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body_bytes})
        j = lambda obj, status=200: (status, {}, json.dumps(obj).encode())
        if url.endswith("/b2_authorize_account"):
            if self.echo:
                return j({"code": "unauthorized", "message": f"bad credentials {headers['Authorization']} {KEY}"}, 401)
            return j({"apiInfo": {"storageApi": {
                "apiUrl": "https://api999.example.invalid", "downloadUrl": "https://f999.example.invalid",
                "allowed": {"capabilities": ["listFiles", "writeFiles"], "namePrefix": None,
                            "buckets": [{"id": "id1", "name": BUCKET}]}}},
                "authorizationToken": "account-token"})
        if url.endswith("/b2_get_upload_url"):
            return j({"uploadUrl": "https://pod.example.invalid/upload", "authorizationToken": "upload-token"})
        if url == "https://pod.example.invalid/upload":
            if self.upload_failures:
                self.upload_failures -= 1
                return j({"code": "service_unavailable", "message": "try again"}, 503)
            self.stored[headers["X-Bz-File-Name"]] = body_bytes
            return j({"fileName": headers["X-Bz-File-Name"], "contentLength": len(body_bytes),
                      "contentSha1": headers["X-Bz-Content-Sha1"], "uploadTimestamp": 5})
        if url.endswith("/b2_list_file_names"):
            req = json.loads(body_bytes)
            if not req.get("startFileName"):
                return j({"files": [{"fileName": "p/a", "contentLength": 1, "contentSha1": "x", "uploadTimestamp": 1,
                                     "action": "upload"}], "nextFileName": "p/b"})
            return j({"files": [{"fileName": "p/b", "contentLength": 2, "contentSha1": "y", "uploadTimestamp": 2,
                                 "action": "upload"}], "nextFileName": None})
        if "/file/" in url:
            name = url.split(f"/file/{BUCKET}/", 1)[1]
            return (200, {}, self.stored[name]) if name in self.stored else j({"code": "not_found"}, 404)
        raise AssertionError(url)


def client(http):
    return wr.B2Client(KEY_ID, KEY, BUCKET, http=http, sleep=lambda n: None)


def test_client_authorizes_and_reports_the_allowed_buckets():
    http = FakeHTTP()
    info = client(http).authorize()
    assert info["buckets"] == [{"id": "id1", "name": BUCKET}] and "writeFiles" in info["capabilities"]
    assert http.requests[0]["headers"]["Authorization"].startswith("Basic ")


def test_client_upload_sends_hash_type_and_cache_control():
    http = FakeHTTP()
    c = client(http)
    out = c.upload("pictures/sprites/a b.png", b"PNGDATA", "image/png", "max-age=300")
    up = http.requests[-1]
    assert up["headers"]["X-Bz-Content-Sha1"] == sha1_of(b"PNGDATA") == out["sha1"]
    assert up["headers"]["Content-Type"] == "image/png"
    assert up["headers"]["X-Bz-Info-b2-cache-control"] == "max-age=300"
    assert up["headers"]["X-Bz-File-Name"] == "pictures/sprites/a%20b.png"
    assert up["headers"]["Authorization"] == "upload-token" and out["size"] == 7


def test_client_upload_reads_a_file_and_retries_a_busy_server(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"abc")
    http = FakeHTTP(upload_failures=2)
    out = client(http).upload("releases/v1/x.bin", f, "application/octet-stream")
    assert out["sha1"] == sha1_of(b"abc")
    assert len([r for r in http.requests if r["url"].endswith("/b2_get_upload_url")]) == 3  # a fresh address per try
    assert "X-Bz-Info-b2-cache-control" not in http.requests[-1]["headers"]


def test_client_lists_every_page_and_reads_by_name():
    http = FakeHTTP()
    c = client(http)
    assert [f["name"] for f in c.list_files("p/")] == ["p/a", "p/b"]
    c.upload("releases/index.html", b"<html>", "text/html")
    assert c.read("releases/index.html") == b"<html>" and c.read("releases/none.html") is None


def test_client_error_messages_never_hold_the_key():
    http = FakeHTTP(echo_key_in_errors=True)
    with pytest.raises(wr.ReleaseError) as e:
        client(http).authorize()
    text = str(e.value)
    assert "401" in text and KEY not in text and KEY_ID not in text
    import base64
    assert base64.b64encode(f"{KEY_ID}:{KEY}".encode()).decode() not in text


def test_the_client_has_no_way_to_delete_or_hide_a_file_version():
    public = {n for n, _ in inspect.getmembers(wr.B2Client, inspect.isfunction) if not n.startswith("_")}
    assert public == {"authorize", "upload", "list_files", "read"}
    source = Path(wr.__file__).read_text(encoding="utf-8")
    for word in ("b2_delete", "b2_hide", "delete_file", "hide_file", "b2_copy", "b2_cancel"):
        assert word not in source


# ---------------------------------------------------------------- picture_slots

def test_picture_slots_count_per_kind_and_addresses(world):
    w = wr.load_world(world, wr.load_settings(world), "club")
    slots = wr.picture_slots(w, world)
    kinds = {k: sorted(s.address for s in slots if s.kind == k) for k in wr.KINDS}
    assert kinds["location"] == ["locations/foyer_day.png", "locations/foyer_night.png"]
    assert kinds["menu"] == ["menu/background.png", "menu/thumbnail.png"]
    assert kinds["sprite"] == sorted([
        "sprites/aoife/default/neutral.png", "sprites/aoife/default/neutral.png", "sprites/aoife/default/happy.png",
        "sprites/bo-peep/default/neutral.png", "sprites/bo-peep/default/neutral.png",
        "sprites/bo-peep/alt/neutral.png", "sprites/bo-peep/alt/neutral.png"])


def test_base_picture_shares_its_neutral_address(world):
    w = wr.load_world(world, wr.load_settings(world), "club")
    base = [s for s in wr.picture_slots(w, world) if s.locator[-1] == "baseImage"]
    neutral = {s.address for s in wr.picture_slots(w, world) if s.locator[-1] == "neutral"}
    assert base and all(s.address in neutral for s in base)


def test_unknown_picture_field_is_reported(world):
    w = wr.load_world(world, wr.load_settings(world), "club")
    w["somethingNew"] = {"banner": "art/banner.png"}
    with pytest.raises(wr.ReleaseError, match="somethingNew.banner"):
        wr.picture_slots(w, world)


@pytest.mark.parametrize("bad", ["../x", "a/b", "a b", "", "..", "é"])
def test_unsafe_component_is_refused(world, bad):
    w = wr.load_world(world, wr.load_settings(world), "club")
    w["characters"][0]["spriteSets"][0]["name"] = bad
    with pytest.raises(wr.ReleaseError, match="not plain letters"):
        wr.picture_slots(w, world)


def test_two_different_pictures_on_one_address_are_refused(world):
    w = wr.load_world(world, wr.load_settings(world), "club")
    w["characters"][0]["spriteSets"][0]["baseImage"] = "art/n/bo_a.png"  # a base that differs from the neutral
    with pytest.raises(wr.ReleaseError, match="two different pictures"):
        wr.picture_slots(w, world)


def test_same_bytes_under_two_file_names_are_one_picture(world):
    (world / "art/n/aoife_copy.png").write_bytes((world / "art/n/aoife.png").read_bytes())
    w = wr.load_world(world, wr.load_settings(world), "club")
    w["characters"][0]["spriteSets"][0]["baseImage"] = "art/n/aoife_copy.png"
    wr.picture_slots(w, world)


def test_conflict_across_content_versions_is_refused(world):
    p = world / "gemini/world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    w["mainMenuBackground"] = "art/menu_thumb.png"
    p.write_text(json.dumps(w), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="menu/background.png"):
        slots_of(world)



# ---------------------------------------------------------------- sync_pictures and the upload

def test_first_sync_adds_every_address_once(world):
    plan = wr.sync_pictures(slots_of(world), {})
    assert len(plan.add) == 8 and not plan.replace and not plan.same and not plan.unused


def test_changed_picture_keeps_its_address_and_is_replaced(world, b2):
    run_pictures(world, b2)
    png(world / "art/n/aoife.png", (200, 0, 0, 255))
    plan = wr.sync_pictures(slots_of(world), record_of(world))
    assert [i.address for i in plan.replace] == ["sprites/aoife/default/neutral.png"] and not plan.add
    b2.uploads.clear()
    run_pictures(world, b2)
    name = "pictures/sprites/aoife/default/neutral.png"
    assert b2.uploads == [name]
    assert len(b2.versions[name]) == 2 and b2.newest(name) == (world / "art/n/aoife.png").read_bytes()
    assert b2.versions[name][0]["data"] != b2.versions[name][1]["data"]  # the old version is still there


def test_dropped_slot_stays_in_the_record_and_the_bucket(world, b2):
    run_pictures(world, b2)
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        w = json.loads(pw.read_text(encoding="utf-8"))
        w["mainMenuBackgroundThumbnail"] = ""
        pw.write_text(json.dumps(w), encoding="utf-8")
    plan = wr.sync_pictures(slots_of(world), record_of(world))
    assert plan.unused == ["menu/thumbnail.png"]
    run_pictures(world, b2)
    assert "menu/thumbnail.png" in record_of(world) and "pictures/menu/thumbnail.png" in b2.versions


def test_pictures_run_removes_and_renames_no_file(world, b2, monkeypatch):
    run_pictures(world, b2)
    png(world / "art/n/aoife.png", (201, 0, 0, 255))
    record = world / "published" / "pictures.json"
    real_replace = wr.os.replace

    def only_the_record(src, dst):
        assert Path(dst) == record, f"a file other than the record was renamed over: {dst}"
        return real_replace(src, dst)

    def refuse(*a, **k):
        raise AssertionError("a file was removed or renamed")
    for obj, name in ((Path, "unlink"), (Path, "rename"), (Path, "replace"), (Path, "rmdir"),
                      (wr.os, "remove"), (wr.os, "unlink"), (wr.os, "rename"),
                      (wr.shutil, "move"), (wr.shutil, "rmtree")):
        monkeypatch.setattr(obj, name, refuse)
    monkeypatch.setattr(wr.os, "replace", only_the_record)
    before = {p.relative_to(world).as_posix() for p in world.rglob("*") if ".git" not in p.parts}
    run_pictures(world, b2)
    after = {p.relative_to(world).as_posix() for p in world.rglob("*") if ".git" not in p.parts}
    assert before <= after


def test_the_record_holds_digest_size_and_upload_time_per_address(world, b2):
    run_pictures(world, b2)
    rec = record_of(world)
    assert len(rec) == 8
    e = rec["menu/background.png"]
    src = (world / "art/menu_bg.png").read_bytes()
    assert e["sha256"] == hashlib.sha256(src).hexdigest() and e["size"] == len(src)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e["uploaded"])
    assert json.loads((world / "published/pictures.json").read_text(encoding="utf-8"))["pictures"] == rec


def test_uploads_are_the_original_bytes_with_type_and_cache_control(world, b2):
    run_pictures(world, b2)
    v = b2.versions["pictures/menu/background.png"][-1]
    assert v["data"] == (world / "art/menu_bg.png").read_bytes()
    assert v["content_type"] == "image/png" and v["cache_control"] == "max-age=300"
    assert sorted(b2.uploads) == sorted(f"pictures/{s.address}" for s in slots_of(world))


@pytest.mark.parametrize("break_at", [1, 4, 8])
def test_a_broken_run_resumes_with_no_duplicate_upload(world, break_at):
    b2 = FakeB2(fail_at=break_at)
    with pytest.raises(RuntimeError):
        run_pictures(world, b2)
    assert len(record_of(world)) == break_at - 1   # the record is written after each upload
    b2.fail_at = None
    run_pictures(world, b2)
    assert len(b2.uploads) == 8 and len(set(b2.uploads)) == 8
    assert len(record_of(world)) == 8


def test_a_second_run_with_nothing_changed_uploads_nothing(world, b2):
    run_pictures(world, b2)
    b2.uploads.clear()
    run_pictures(world, b2)
    assert b2.uploads == []


def test_override_replaces_one_address_and_the_next_call_restores(world, b2, tmp_path):
    run_pictures(world, b2)
    inverted = tmp_path / "inv.png"
    png(inverted, (0, 255, 255, 255))
    addr = "sprites/aoife/default/neutral.png"
    name = f"pictures/{addr}"
    plan = wr.sync_pictures(slots_of(world), record_of(world), {addr: inverted})
    assert [i.address for i in plan.replace] == [addr]
    run_pictures(world, b2, {addr: inverted})
    assert b2.newest(name) == inverted.read_bytes()
    plan2 = wr.sync_pictures(slots_of(world), record_of(world))   # without the override
    assert [i.address for i in plan2.replace] == [addr]
    run_pictures(world, b2)
    assert b2.newest(name) == (world / "art/n/aoife.png").read_bytes() and len(b2.versions[name]) == 3


def test_override_for_an_unknown_address_is_refused(world, tmp_path):
    f = tmp_path / "x.png"
    png(f, (1, 1, 1, 255))
    with pytest.raises(wr.ReleaseError, match="does not have"):
        wr.sync_pictures(slots_of(world), {}, {"sprites/nobody/default/neutral.png": f})


def test_a_picture_that_is_not_a_png_is_refused(world):
    (world / "art/n/aoife.png").rename(world / "art/n/aoife.jpg")
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        pw.write_text(pw.read_text(encoding="utf-8").replace("art/n/aoife.png", "art/n/aoife.jpg"), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="not a PNG"):
        wr.sync_pictures(slots_of(world), {})


def test_the_dry_run_prints_the_plan_and_the_key_count_and_touches_nothing(world):
    lines = []
    wr.cmd_pictures(world, log=lines.append)    # no flag, no client
    text = "\n".join(lines)
    assert "8 to add" in text and "0 to replace" in text and "0 unchanged" in text
    assert "metadata keys" in text and "dry run" in text
    assert not (world / "published").exists()


def test_writing_is_refused_for_a_key_of_another_bucket(world):
    with pytest.raises(wr.ReleaseError, match="another bucket"):
        run_pictures(world, FakeB2(buckets=(("other-bucket", "id2"),)))
    assert not (world / "published").exists()


def test_metadata_keys_counts_names(tmp_path):
    from PIL import PngImagePlugin
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "secret")
    im = Image.new("RGBA", (2, 2))
    im.save(tmp_path / "a.png", pnginfo=meta)
    Image.new("RGBA", (2, 2)).save(tmp_path / "b.png")
    counts = wr.metadata_keys([tmp_path / "a.png", tmp_path / "b.png"])
    assert counts == {"Comment": 1}


def test_the_sample_is_twenty_random_unverified_addresses_and_every_replaced_one_up_to_twenty():
    unverified = {f"a{n}": {"verified": False} for n in range(30)}
    unverified.update({f"r{n}": {"verified": False, "replaced": True} for n in range(3)})
    picked = wr.choose_sample(unverified, random.Random(5))
    assert len(picked) == 23 and len(set(picked)) == 23 and {"r0", "r1", "r2"} <= set(picked)
    assert len([n for n in picked if n.startswith("a")]) == 20
    many = {f"r{n}": {"verified": False, "replaced": True} for n in range(30)}
    assert len(wr.choose_sample(many, random.Random(5))) == 20
    assert len(wr.choose_sample({f"a{n}": {"verified": False} for n in range(5)}, random.Random(5))) == 5
    assert wr.choose_sample({}, random.Random(5)) == []


def test_the_run_fetches_the_sample_with_no_login_and_fails_when_bytes_differ(world, b2):
    seen = []

    def fetch(urls):
        seen.extend(urls)
        return {u: (200, "image/png", b"wrong") for u in urls}
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.cmd_pictures(world, apply=True, b2=b2, fetch=fetch, minutes=0, every=1, sleep=lambda n: None,
                        log=lambda *_: None, rng=random.Random(1))
    assert seen and all(u.startswith(BASE) for u in seen)


# ---------------------------------------------------------------- build_release

def read_archive(path):
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist()}
    return json.loads(files["manifest.json"]), json.loads(files["world.json"]), list(files), files


@pytest.mark.parametrize("content", ["club", "gemini"])
def test_packed_build_holds_only_asset_references(world, content):
    out = wr.build_release(world, content, "packed", "v1")
    assert out.name == f"The-World_{content}_packed_v1.sbworld"
    assert out.parent == world / "exports" / "releases" / "v1"
    manifest, w, names, files = read_archive(out)
    strings = [s for _, s in wr._walk_strings(w) if s.lower().endswith(wr.IMAGE_EXTENSIONS) or s.startswith(wr.PREFIX)]
    assert strings and all(s.startswith(wr.PREFIX) for s in strings)
    assert len(manifest["bundledAssets"]) == 8  # one per distinct picture, the base shares its neutral's asset
    for e in manifest["bundledAssets"]:
        assert e["path"].endswith(".webp") and e["mime"] == "image/webp"
        assert files[e["path"]][:4] == b"RIFF"
    assert manifest["worldId"] == "the_world"
    assert "cardId" not in w["characters"][0]
    assert "kind" not in w["storyTriggers"][0] and "justification" not in w["storyTriggers"][0]
    assert w["characters"][0]["image"] == w["characters"][0]["spriteSets"][0]["expressions"]["neutral"]
    assert wr.check_release_archive(out, "packed", BASE) == []
    rec = json.loads(out.with_suffix(".record.json").read_text(encoding="utf-8"))
    assert rec["pictures_record_sha256"] is None


@pytest.mark.parametrize("content", ["club", "gemini"])
def test_linked_build_holds_only_addresses_and_no_asset(world, b2, content):
    published_world(world, b2)
    out = wr.build_release(world, content, "linked", "v1")
    manifest, w, names, files = read_archive(out)
    assert manifest["bundledAssets"] == [] and not [n for n in names if n.startswith("assets/") and n != "assets/"]
    assert w["characters"][0]["spriteSets"][0]["expressions"]["happy"] == BASE + "sprites/aoife/default/happy.png"
    assert w["locations"]["Day"][0]["url"] == BASE + "locations/foyer_day.png"
    assert w["mainMenuBackground"] == BASE + "menu/background.png"
    assert w["characters"][0]["image"] == BASE + "sprites/aoife/default/neutral.png"
    rec = json.loads(out.with_suffix(".record.json").read_text(encoding="utf-8"))
    assert rec["pictures_record_sha256"] == wr.sha256_file(world / "published/pictures.json")
    assert "picture_commit" not in rec and rec["source_changed"] is False
    assert rec["sha256"] == wr.sha256_file(out) and rec["tag"] == "v1"
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_unlisted_kind_is_packed_inside_a_linked_file(world, b2):
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=["sprite"]))
    git(world, "add", "release.json")
    git(world, "commit", "-q", "-m", "kinds")
    published_world(world, b2)
    out = wr.build_release(world, "club", "linked", "v1")
    manifest, w, _, _ = read_archive(out)
    assert w["locations"]["Day"][0]["url"].startswith(wr.PREFIX)
    assert w["characters"][0]["spriteSets"][0]["expressions"]["happy"].startswith(BASE)
    assert {e["kind"] for e in manifest["bundledAssets"]} == {"location", "main_menu_background", "main_menu_thumbnail"}
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_existing_output_is_refused(world):
    wr.build_release(world, "club", "packed", "v1")
    with pytest.raises(wr.ReleaseError, match="exists"):
        wr.build_release(world, "club", "packed", "v1")


def test_linked_build_refuses_a_missing_or_stale_record_entry(world, b2):
    with pytest.raises(wr.ReleaseError, match="not in published/pictures.json"):
        wr.build_release(world, "club", "linked", "v1")
    published_world(world, b2)
    record = json.loads((world / "published/pictures.json").read_text(encoding="utf-8"))
    del record["pictures"]["menu/thumbnail.png"]
    (world / "published/pictures.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="menu/thumbnail.png is not in"):
        wr.build_release(world, "club", "linked", "v1")
    run_pictures(world, b2)   # puts the entry back
    png(world / "art/n/aoife.png", (99, 0, 0, 255))
    with pytest.raises(wr.ReleaseError, match="differs from the world's picture"):
        wr.build_release(world, "club", "linked", "v1")
    assert not (world / "exports/releases/v1").exists() or not list((world / "exports/releases/v1").iterdir())


def test_build_records_changed_tracked_files(world):
    (world / "release.json").write_text((world / "release.json").read_text() + " ", encoding="utf-8")
    out = wr.build_release(world, "club", "packed", "v1")
    assert json.loads(out.with_suffix(".record.json").read_text(encoding="utf-8"))["source_changed"] is True


def test_unknown_content_and_bad_tag_are_refused(world):
    with pytest.raises(wr.ReleaseError, match="no content version"):
        wr.build_release(world, "nope", "packed", "v1")
    with pytest.raises(wr.ReleaseError, match="usable tag"):
        wr.build_release(world, "club", "packed", "../v1")



# ---------------------------------------------------------------- check_release_archive

def rewrite_archive(src, dst, edit_world=None, edit_manifest=None, drop=(), compress=False):
    with zipfile.ZipFile(src) as z:
        items = [(i.filename, z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED) as out:
        for name, data in items:
            if name in drop:
                continue
            if name == "world.json" and edit_world:
                w = json.loads(data)
                edit_world(w)
                data = json.dumps(w).encode()
            if name == "manifest.json" and edit_manifest:
                m = json.loads(data)
                edit_manifest(m)
                data = json.dumps(m).encode()
            out.writestr(name, data)


def test_check_archive_finds_each_breakage(world, b2, tmp_path):
    published_world(world, b2)
    packed = wr.build_release(world, "club", "packed", "v1")
    linked = wr.build_release(world, "club", "linked", "v1")
    n = [0]

    def broken(src, mode, **kw):
        n[0] += 1
        dst = tmp_path / f"b{n[0]}.sbworld"
        rewrite_archive(src, dst, **kw)
        return wr.check_release_archive(dst, mode, BASE)

    def rel_path(w): w["mainMenuBackground"] = "art/menu_bg.png"
    def bad_ref(w): w["mainMenuBackground"] = wr.PREFIX + "nope"
    def card(w): w["characters"][0]["cardId"] = "aoife"
    def trig(w): w["storyTriggers"][0]["kind"] = "character"
    def image(w): w["characters"][0]["image"] = "x"
    def count(m): m["counts"]["bundledAssets"] = 99
    def foreign(w): w["mainMenuBackground"] = "https://example.invalid/menu_bg.png"
    def nolink(w):
        for c in w["characters"]:
            c["image"] = ""
    asset = next(n for n in zipfile.ZipFile(packed).namelist() if n.endswith(".webp"))
    assert any("relative picture path" in p for p in broken(packed, "packed", edit_world=rel_path))
    assert any("no manifest entry" in p for p in broken(packed, "packed", edit_world=bad_ref))
    assert any("cardId" in p for p in broken(packed, "packed", edit_world=card))
    assert any("trigger" in p for p in broken(packed, "packed", edit_world=trig))
    assert any("image is not" in p for p in broken(packed, "packed", edit_world=image))
    assert any("bundledAssets" in p for p in broken(packed, "packed", edit_manifest=count))
    assert any("has no file" in p for p in broken(packed, "packed", drop=(asset,)))
    assert any("not stored" in p for p in broken(packed, "packed", compress=True))
    assert any("does not start with the base" in p for p in broken(linked, "linked", edit_world=foreign))
    assert any("holds a link" in p for p in broken(linked, "packed"))
    assert any("holds no link" in p for p in broken(packed, "linked"))



# ---------------------------------------------------------------- tag_source and the release index

def build_all(world, tag="v1"):
    for content in ("club", "gemini"):
        for mode in ("linked", "packed"):
            wr.build_release(world, content, mode, tag)
    return wr.read_release_records(world, tag)


@pytest.fixture
def built(world, b2):
    published_world(world, b2)
    recs = build_all(world)
    commit = recs[0]["source_commit"]
    return SimpleNamespace(world=world, b2=b2, recs=recs, commit=commit,
                           git=FakeGit(local_tags={"v1": commit}, remote_tags={"v1": commit}))


def test_tag_source_pushes_under_the_source_owners_login(built):
    gh = FakeGit(login="srcowner")
    assert wr.tag_source(built.world, "v1", gh, log=lambda *_: None) == "pushed"
    assert gh.remote_tags == {"v1": built.commit}
    bad = FakeGit(login="someoneelse")
    with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
        wr.tag_source(built.world, "v1", bad, log=lambda *_: None)
    assert not bad.remote_tags


def test_tag_source_is_idempotent_and_refuses_another_commit(built):
    world, commit = built.world, built.commit
    again = FakeGit(local_tags={"v1": commit}, remote_tags={"v1": commit})
    assert wr.tag_source(world, "v1", again, log=lambda *_: None) == "already done"
    assert not [c for c in again.calls if c[:2] == ["git", "push"]]
    other = FakeGit(remote_tags={"v1": "f" * 40})
    with pytest.raises(wr.ReleaseError, match="not at the recorded"):
        wr.tag_source(world, "v1", other, log=lambda *_: None)
    local_other = FakeGit(local_tags={"v1": "e" * 40})
    with pytest.raises(wr.ReleaseError, match="locally"):
        wr.tag_source(world, "v1", local_other, log=lambda *_: None)


def test_require_login_follows_the_repository_owner():
    assert wr.require_login(SOURCE, FakeGit(login="srcowner")) == "srcowner"
    with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
        wr.require_login(SOURCE, FakeGit(login="other"))


def test_the_index_lists_each_tag_with_a_link_per_file_and_reads_back(world):
    s = wr.load_settings(world)
    listed = {"v1": [{"name": "a b.sbworld", "size": 5, "sha256": "ab" * 32}, {"name": "c.sbworld", "size": 6, "sha256": "cd" * 32}],
              "v2": [{"name": "d.sbworld", "size": 7, "sha256": "ef" * 32}]}
    page = wr.render_index(s, listed)
    assert f'href="{DOWNLOAD}/releases/v1/a%20b.sbworld"' in page
    assert f'href="{DOWNLOAD}/releases/v2/d.sbworld"' in page
    assert wr.parse_index(page) == listed
    assert wr.parse_index("") == {} and str(world) not in page


# ---------------------------------------------------------------- publish_release

def publish(bt, tag="v1", **kw):
    kw.setdefault("b2", bt.b2)
    kw.setdefault("run", bt.git)
    return wr.publish_release(bt.world, tag, fetch=served(kw["b2"]), log=lambda *_: None, minutes=0, every=1,
                              sleep=lambda n: None, **kw)


def folder_names(b2, tag="v1"):
    return sorted(n for n in b2.versions if n.startswith(f"releases/{tag}/"))


def test_publish_makes_one_folder_per_tag_and_the_index(built):
    assert publish(built) == "published"
    b2 = built.b2
    files = sorted(r["file"] for r in built.recs)
    assert len(files) == 4 and folder_names(b2) == [f"releases/v1/{f}" for f in files]
    for r in built.recs:
        assert b2.newest(f"releases/v1/{r['file']}") == (built.world / "exports/releases/v1" / r["file"]).read_bytes()
    page = b2.newest("releases/index.html").decode("utf-8")
    listed = wr.parse_index(page)
    assert sorted(f["name"] for f in listed["v1"]) == files
    assert all(f"{DOWNLOAD}/releases/v1/{f}" in page for f in files)
    assert str(built.world) not in page and "exports" not in page


@pytest.mark.parametrize("break_at", [1, 2, 3, 4, 5])   # four files, then the index
def test_a_broken_run_finishes_on_the_second_run(built, break_at):
    b2 = built.b2
    b2.fail_at = b2.mutations + break_at
    with pytest.raises(RuntimeError):
        publish(built)
    assert "releases/index.html" not in b2.versions   # the tag is not listed until the index is written
    b2.fail_at = None
    before = len(b2.uploads)
    assert publish(built) == "published"
    names = [n for n in b2.uploads[before:]]
    assert len(names) == len(set(names))                      # no name uploaded twice in the second run
    assert len(b2.uploads[before:]) == (4 - (break_at - 1) if break_at <= 4 else 0) + 1
    assert all(len(b2.versions[n]) == 1 for n in folder_names(b2))   # nothing in the folder was uploaded again
    assert "v1" in wr.parse_index(b2.newest("releases/index.html").decode("utf-8"))


def test_a_differing_file_in_the_folder_is_uploaded_again_before_the_index_lists_the_tag(built):
    b2, rec = built.b2, built.recs[0]
    name = f"releases/v1/{rec['file']}"
    b2.versions[name] = [{"data": b"short", "content_type": "x", "cache_control": None}]
    assert publish(built) == "published"
    assert len(b2.versions[name]) == 2
    assert b2.newest(name) == (built.world / "exports/releases/v1" / rec["file"]).read_bytes()


def test_a_listed_tag_equal_to_the_records_is_done_and_uploads_nothing(built):
    publish(built)
    built.b2.uploads.clear()
    assert publish(built) == "already done"
    assert built.b2.uploads == []


def test_a_listed_tag_that_differs_is_refused_and_nothing_is_uploaded(built):
    publish(built)
    b2 = built.b2
    listed = wr.parse_index(b2.newest("releases/index.html").decode("utf-8"))
    listed["v1"][0]["sha256"] = "0" * 64
    b2.versions["releases/index.html"].append(
        {"data": wr.render_index(wr.load_settings(built.world), listed).encode("utf-8"), "content_type": "x", "cache_control": None})
    b2.uploads.clear()
    with pytest.raises(wr.ReleaseError, match="differs from the records"):
        publish(built)
    assert b2.uploads == []


def test_the_index_keeps_earlier_tags_when_a_second_tag_is_published(built):
    publish(built)
    recs2 = build_all(built.world, "v2")
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = recs2[0]["source_commit"]
    assert publish(built, "v2") == "published"
    listed = wr.parse_index(built.b2.newest("releases/index.html").decode("utf-8"))
    assert sorted(listed) == ["v1", "v2"] and len(listed["v1"]) == len(listed["v2"]) == 4
    assert len(folder_names(built.b2, "v1")) == len(folder_names(built.b2, "v2")) == 4


def refuse(bt, match, **kw):
    count = len(bt.b2.uploads)
    other_b2 = kw.get("b2", bt.b2)
    count_other = len(other_b2.uploads)
    with pytest.raises(wr.ReleaseError, match=match) as e:
        publish(bt, **kw)
    assert len(bt.b2.uploads) == count and len(other_b2.uploads) == count_other   # refused before it wrote
    assert KEY not in str(e.value) and KEY_ID not in str(e.value)


def test_publish_refuses_a_record_of_changed_files(built):
    rec_file = next((built.world / "exports/releases/v1").glob("*.record.json"))
    data = json.loads(rec_file.read_text(encoding="utf-8"))
    data["source_changed"] = True
    rec_file.write_text(json.dumps(data), encoding="utf-8")
    refuse(built, "changed tracked files")


def test_publish_refuses_a_picture_record_that_differs_from_the_one_built_with(built):
    p = built.world / "published/pictures.json"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    refuse(built, "differs from the one")


@pytest.mark.parametrize("remote", [{}, {"v1": "e" * 40}])
def test_publish_refuses_a_source_tag_that_is_missing_or_at_another_commit(built, remote):
    built.git.remote_tags = dict(remote)
    refuse(built, "tag-source")


def test_publish_refuses_a_key_for_another_bucket(built):
    refuse(built, "another bucket", b2=FakeB2(buckets=(("other-bucket", "id2"),)))


def test_publish_refuses_a_release_file_that_changed_since_the_build(built):
    f = next((built.world / "exports/releases/v1").glob("*.sbworld"))
    f.write_bytes(f.read_bytes() + b"x")
    refuse(built, "differs from its record")


def test_publish_refuses_when_b2_reports_another_size_or_hash(built):
    name = f"releases/v1/{built.recs[0]['file']}"
    built.b2.report_wrong_sha1.add(name)
    with pytest.raises(wr.ReleaseError, match="B2 reports"):
        publish(built)
    assert "releases/index.html" not in built.b2.versions     # the tag is not listed


def test_publish_refuses_stray_files_in_the_tag_folder(built):
    built.b2.versions["releases/v1/stray.txt"] = [{"data": b"x", "content_type": "x", "cache_control": None}]
    with pytest.raises(wr.ReleaseError, match="not in the records"):
        publish(built)
    assert "releases/index.html" not in built.b2.versions


def test_a_linked_file_that_does_not_download_with_its_bytes_is_not_listed(built):
    def bad_fetch(urls):
        return {u: (200, "x", b"wrong") for u in urls}
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.publish_release(built.world, "v1", built.b2, built.git, fetch=bad_fetch, log=lambda *_: None,
                           minutes=0, every=1, sleep=lambda n: None)
    assert "releases/index.html" not in built.b2.versions


def test_publish_fetches_only_the_linked_files_with_no_login(built):
    seen = []

    def fetch(urls):
        seen.extend(urls)
        return served(built.b2)(urls)
    wr.publish_release(built.world, "v1", built.b2, built.git, fetch=fetch, log=lambda *_: None,
                       minutes=0, every=1, sleep=lambda n: None)
    linked = sorted(r["file"] for r in built.recs if r["pictures"] == "linked")
    assert sorted(u.rsplit("/", 1)[1] for u in seen) == linked and len(linked) == 2


# ---------------------------------------------------------------- check_addresses / wait_for_addresses

@pytest.fixture
def server(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    (root / "a.png").write_bytes(b"AAA")
    (root / "b.png").write_bytes(b"BBB")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=str(root))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield SimpleNamespace(root=root, url=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def test_check_addresses_reports_status_type_and_bytes(server):
    res = wr.check_addresses([f"{server.url}/a.png", f"{server.url}/missing.png", "http://127.0.0.1:1/x"])
    assert res[f"{server.url}/a.png"][0] == 200 and res[f"{server.url}/a.png"][2] == b"AAA"
    assert res[f"{server.url}/missing.png"][0] == 404
    assert res["http://127.0.0.1:1/x"][0] is None


def test_wait_for_addresses_succeeds_when_the_bytes_arrive(server):
    urls = [f"{server.url}/a.png", f"{server.url}/b.png"]
    waits = []

    def sleep(n):
        waits.append(n)
        (server.root / "b.png").write_bytes(b"AAA")  # the host catches up while the command waits
    res = wr.wait_for_addresses(urls, b"AAA", minutes=1, every=30, log=lambda *_: None, sleep=sleep)
    assert all(st == 200 and eq for st, _, eq, _ in res.values())
    assert waits == [30]


def test_wait_for_addresses_gives_up_and_takes_per_address_bytes(server):
    urls = [f"{server.url}/a.png", f"{server.url}/b.png"]
    res = wr.wait_for_addresses(urls, {urls[0]: b"AAA", urls[1]: b"nope"}, minutes=0, every=30,
                                log=lambda *_: None, sleep=lambda n: None)
    assert res[urls[0]][2] is True and res[urls[1]][2] is False



# ---------------------------------------------------------------- cli

def test_main_reports_a_refusal_with_exit_code_one(world, capsys):
    assert wr.main(["build", "--world", str(world), "--content", "nope", "--pictures", "packed", "--tag", "v1"]) == 1
    assert "no content version" in capsys.readouterr().err
    assert wr.main(["build", "--world", str(world), "--content", "club", "--pictures", "packed", "--tag", "v1"]) == 0


def test_the_dry_run_needs_no_key(world, capsys):
    assert wr.main(["pictures", "--world", str(world)], environ={}) == 0
    assert "dry run" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["pictures", "--apply"], ["publish", "--tag", "v1"]])
def test_a_writing_subcommand_is_refused_without_the_key(world, capsys, argv):
    assert wr.main([argv[0], "--world", str(world), *argv[1:]], environ={}) == 1
    err = capsys.readouterr().err
    assert "B2_APPLICATION_KEY_ID" in err and "B2_APPLICATION_KEY" in err
    assert not (world / "published").exists()


def test_the_push_flag_is_gone(world):
    with pytest.raises(SystemExit):
        wr.main(["pictures", "--world", str(world), "--push"])


def test_no_output_record_or_file_holds_the_key_value(world, b2, capsys):
    rc = wr.main(["pictures", "--world", str(world), "--apply"], environ=ENV,
                 make_client=lambda settings, env: b2, fetch=served(b2))
    assert rc == 0
    out = capsys.readouterr()
    for text in (out.out, out.err, (world / "published/pictures.json").read_text(encoding="utf-8")):
        assert KEY not in text and KEY_ID not in text
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "r")
    build_all(world)
    for p in list(world.rglob("*.json")) + list(world.rglob("*.record.json")):
        assert KEY not in p.read_text(encoding="utf-8", errors="replace")
    for versions in b2.versions.values():
        assert KEY.encode() not in versions[-1]["data"] and KEY_ID.encode() not in versions[-1]["data"]


def test_main_removes_the_key_from_a_message_that_holds_it(world, capsys):
    class Leaky(FakeB2):
        def authorize(self):
            raise wr.ReleaseError(f"the server said: {KEY_ID}:{KEY} is wrong")
    rc = wr.main(["pictures", "--world", str(world), "--apply"], environ=ENV, make_client=lambda s, e: Leaky())
    err = capsys.readouterr().err
    assert rc == 1 and KEY not in err and KEY_ID not in err and "is wrong" in err


def test_a_wrong_download_base_stops_pictures_before_any_upload(world, b2):
    write_settings(world, lambda s: s["host"].update(download_base="https://example.com/file/" + BUCKET))
    with pytest.raises(wr.ReleaseError, match="download_base"):
        run_pictures(world, b2)
    assert b2.uploads == [] and b2.mutations == 0


def test_the_digest_helpers_are_defined_once():
    source = Path(wr.__file__).read_text(encoding="utf-8")
    assert source.count("def sha256_file(") == 1 and source.count("def sha256_bytes(") == 1


# ---------------------------------------------------------------- fix wave: crash gap, verified marks, completeness

def test_a_crash_between_upload_and_record_makes_no_duplicate_version(world, b2, monkeypatch):
    real = wr.write_record
    calls = []

    def crash_on_third(world_dir, record):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("stopped after the upload, before the record")
        return real(world_dir, record)
    monkeypatch.setattr(wr, "write_record", crash_on_third)
    with pytest.raises(RuntimeError):
        run_pictures(world, b2)
    assert len(b2.uploads) == 3 and len(record_of(world)) == 2
    monkeypatch.setattr(wr, "write_record", real)
    run_pictures(world, b2)
    assert len(b2.uploads) == 8 and len(set(b2.uploads)) == 8     # the third picture was not uploaded again
    assert all(len(v) == 1 for v in b2.versions.values()) and len(record_of(world)) == 8


def test_a_changed_picture_is_still_uploaded_when_an_older_version_exists(world, b2):
    run_pictures(world, b2)
    png(world / "art/n/aoife.png", (3, 3, 3, 255))
    run_pictures(world, b2)
    assert len(b2.versions["pictures/sprites/aoife/default/neutral.png"]) == 2


def test_the_record_marks_each_address_verified_after_the_fetch_passes(world, b2):
    run_pictures(world, b2)
    assert all(e["verified"] is True for e in record_of(world).values())
    assert not any("replaced" in e for e in record_of(world).values())


def test_a_failed_fetch_leaves_the_addresses_unverified_and_a_resumed_run_checks_them(world, b2):
    bad = lambda urls: {u: (200, "x", b"wrong") for u in urls}
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.cmd_pictures(world, apply=True, b2=b2, fetch=bad, minutes=0, every=1, sleep=lambda n: None,
                        log=lambda *_: None, rng=random.Random(1))
    assert all(e["verified"] is False for e in record_of(world).values())
    seen = []

    def fetch(urls):
        seen.extend(urls)
        return served(b2)(urls)
    b2.uploads.clear()
    wr.cmd_pictures(world, apply=True, b2=b2, fetch=fetch, log=lambda *_: None, rng=random.Random(1))
    assert b2.uploads == [] and len(seen) == 8                    # nothing uploaded again, all eight fetched
    assert all(e["verified"] is True for e in record_of(world).values())


def test_a_broken_run_is_verified_by_the_resumed_run(world):
    b2 = FakeB2(fail_at=6)
    seen = []
    with pytest.raises(RuntimeError):
        run_pictures(world, b2)
    b2.fail_at = None

    def fetch(urls):
        seen.extend(urls)
        return served(b2)(urls)
    wr.cmd_pictures(world, apply=True, b2=b2, fetch=fetch, log=lambda *_: None, rng=random.Random(1))
    assert len(set(seen)) == 8                                   # the five uploaded before the break too


def test_replaced_addresses_stay_in_the_sample_after_a_failed_fetch(world, b2):
    run_pictures(world, b2)
    png(world / "art/n/aoife.png", (50, 0, 0, 255))
    bad = lambda urls: {u: (200, "x", b"wrong") for u in urls}
    with pytest.raises(wr.ReleaseError):
        wr.cmd_pictures(world, apply=True, b2=b2, fetch=bad, minutes=0, every=1, sleep=lambda n: None,
                        log=lambda *_: None, rng=random.Random(1))
    rec = record_of(world)["sprites/aoife/default/neutral.png"]
    assert rec["verified"] is False and rec["replaced"] is True
    seen = []

    def fetch(urls):
        seen.extend(urls)
        return served(b2)(urls)
    wr.cmd_pictures(world, apply=True, b2=b2, fetch=fetch, log=lambda *_: None, rng=random.Random(1))
    assert BASE + "sprites/aoife/default/neutral.png" in seen
    assert record_of(world)["sprites/aoife/default/neutral.png"]["verified"] is True


@pytest.mark.parametrize("content,mode", [("club", "linked"), ("club", "packed"), ("gemini", "linked"), ("gemini", "packed")])
def test_publish_refuses_a_tag_missing_a_variant(built, content, mode):
    d = built.world / "exports/releases/v1"
    rec = next(p for p in d.glob("*.record.json") if f"_{content}_{mode}_" in p.name)
    sb = d / json.loads(rec.read_text(encoding="utf-8"))["file"]
    rec.unlink()
    sb.unlink()
    with pytest.raises(wr.ReleaseError, match="lack these variants") as e:
        publish(built)
    assert f"{content}" in str(e.value) and mode in str(e.value)
    assert not [n for n in built.b2.uploads if n.startswith("releases/")]   # refused before it wrote


def test_an_already_done_tag_is_refused_when_a_remote_file_changed_or_is_missing(built):
    publish(built)
    name = f"releases/v1/{built.recs[0]['file']}"
    built.b2.versions[name].append({"data": b"replaced", "content_type": "x", "cache_control": None})
    built.b2.uploads.clear()
    with pytest.raises(wr.ReleaseError, match="differs"):
        publish(built)
    assert built.b2.uploads == []
    del built.b2.versions[name]
    with pytest.raises(wr.ReleaseError, match="missing"):
        publish(built)
    assert built.b2.uploads == []
