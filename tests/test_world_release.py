"""Tests for world_release.py: the release command for a world kept as a world repository.

Run: python -m pytest tests/test_world_release.py
The tests use a tiny world fixture built in a temporary folder, real git on local folders, a recording stand-in for
the Hugging Face client (FakeHub) and for the git/GitHub commands (FakeGit), and a local http.server for the address
checks. They never reach the Hub, the network or GitHub. The token value in them is a stand-in.
"""
import datetime as dt
import functools
import hashlib
import http.server
import inspect
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import world_release as wr  # noqa: E402

REAL_ANONYMOUS_HUB = wr.anonymous_hub       # the autouse guard below replaces wr.anonymous_hub in every test

REPO = "someowner/the-world-test"
RESOLVE = f"https://huggingface.co/datasets/{REPO}/resolve/main/"
BASE = f"{RESOLVE}pictures/"
SOURCE = "srcowner/The-World-source"
STANDIN = "stand-in-hub-secret-222333"
ENV = {"HF_TOKEN": STANDIN}
GIT_ENV = ["-c", "user.name=T", "-c", "user.email=t@example.invalid"]
MATURE = wr.MATURE_TAG
INDEX = "releases/index.json"         # the record file's path in the settings_dict() world
C1, C2 = "9a" * 20, "5b" * 20
README_WITH_TAG = f"---\ntags:\n- {MATURE}\n---\nOne line about the repository.\n"


def git(cwd, *args):
    r = subprocess.run(["git", *GIT_ENV, *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def png(path: Path, color, size=(8, 8)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, color).save(path)


SUMMARY_FILLER = " and the rest of a summary that is long enough for the platform to start a game on it, twenty words"  # the export standard needs 20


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
            "worldName": "The World", "worldId": "the_world", "settingSummary": text + SUMMARY_FILLER, "moods": ["a", "b"],
            "genre": "A test genre.", "authorCredit": "Made by the test author.",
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
        "host": {"kind": "huggingface", "repository": REPO, "branch": "main", "mature": True},
        "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
        "releases": {"prefix": "releases"},
        "card": {"art_model": "Sprites and locations: a test model.",
                 "description": "A longer description of the test world.",
                 "attributions": ["Music by a test composer."],
                 "license": {"id": "cc-by-nc-4.0"},
                 "versions": {"club": "The club version.", "gemini": "The gemini version."}}}


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeHub:
    """A recording stand-in for the Hub client. It keeps every version of every path, takes only files to add or
    replace, and has no way to delete. `no_sha` names paths (or "all") for which the Hub reports no SHA-256, as it
    does for files kept outside its large-file storage; `wrong_sha` names paths for which it reports a wrong one."""

    def __init__(self, user="someowner", role="write", scoped=None, fail_at=None, no_sha=(), wrong_sha=(),
                 readme=README_WITH_TAG):
        self.user, self.role, self.scoped = user, role, scoped
        self.versions = {}      # path -> list of {"data": bytes}
        self.uploads = []       # paths, in commit order
        self.commits = []       # one entry per commit: the list of its paths
        self.mutations, self.fail_at = 0, fail_at
        self.no_sha, self.wrong_sha = set(no_sha), set(wrong_sha)
        self.validated = []     # the text of each card given to validate_card
        self.refuse_card = None  # a message: validate_card refuses every card with it
        self.events = []        # "validate" and "commit", in order
        self.times = {}         # path -> the UTC time of its last commit, as the Hub would give it
        self.tick = 0           # a counter that stamps each commit one second later than the one before
        self.listed = []        # the folder prefixes asked of list_files
        self.time_calls = []    # the path lists asked of last_commit_times
        if readme is not None:
            self.versions["README.md"] = [{"data": readme.encode("utf-8")}]

    def whoami(self):
        auth = {"role": self.role}
        if self.role == "fineGrained":
            auth["fineGrained"] = {"scoped": self.scoped or [], "global": []}
        return {"name": self.user, "orgs": [], "auth": {"type": "access_token", "accessToken": auth}}

    def head_revision(self):
        return f"rev{len(self.commits)}"

    def validate_card(self, text):
        self.validated.append(text)
        self.events.append("validate")
        if self.refuse_card:
            raise wr.ReleaseError(f"Hugging Face refused the card: {self.refuse_card}")

    def commit(self, files, message, parent_commit=None):
        self.events.append("commit")
        if parent_commit is not None and parent_commit != self.head_revision():
            raise wr.RevisionConflict(f"moved past {parent_commit}")
        if parent_commit is not None:       # as HubClient.commit: an add equal to the existing file is a dropped no-op
            for path, source in files:
                data = Path(source).read_bytes() if isinstance(source, Path) else bytes(source)
                if path in self.versions and self.versions[path][-1]["data"] == data:
                    raise wr.ReleaseError("this call made no commit on top of revision "
                                          f"{parent_commit}; nothing was committed by this call")
        self.mutations += 1
        if self.fail_at == self.mutations:
            raise RuntimeError(f"broken at commit {self.mutations}")
        assert 0 < len(files) <= 500, "a commit holds 1 to 500 files"
        assert isinstance(message, str) and message
        for path, source in files:
            data = Path(source).read_bytes() if isinstance(source, Path) else bytes(source)
            self.versions.setdefault(path, []).append({"data": data})
            self.uploads.append(path)
        self.commits.append([p for p, _ in files])
        self.tick += 1
        for path, _ in files:
            self.times[path] = self.stamp(self.tick)

    @staticmethod
    def stamp(n):
        return f"2026-11-01T00:{n // 60 % 60:02d}:{n % 60:02d}Z"

    def last_commit_times(self, paths):
        self.time_calls.append(list(paths))
        return {p: self.times.get(p, "2026-01-01T00:00:00Z") for p in paths if p in self.versions}

    def _info(self, path):
        data = self.versions[path][-1]["data"]
        if "all" in self.no_sha or path in self.no_sha:
            sha = None
        elif path in self.wrong_sha:
            sha = "0" * 64
        else:
            sha = sha256_of(data)
        return {"size": len(data), "sha256": sha}

    def file_info(self, paths):
        return {p: self._info(p) for p in paths if p in self.versions}

    def list_files(self, prefix):
        self.listed.append(prefix)
        return {p: self._info(p) for p in sorted(self.versions) if p.startswith(prefix)}

    def read(self, path):
        return self.versions[path][-1]["data"] if path in self.versions else None

    def newest(self, path):
        return self.versions[path][-1]["data"]


def served(hub, wrong=False, seen=None):
    """The anonymous fetch function of the tests: serves the newest version of each path under the resolve address.
    With `wrong`, every file but the README serves other bytes. `seen` collects the addresses asked for, README apart."""
    def fetch(urls):
        out = {}
        for u in urls:
            path = urllib.parse.unquote(u[len(RESOLVE):])
            if seen is not None and path != "README.md":
                seen.append(u)
            if path not in hub.versions:
                out[u] = (404, "", b"")
            elif wrong and path != "README.md":
                out[u] = (200, "x", b"wrong")
            else:
                out[u] = (200, "x", hub.versions[path][-1]["data"])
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


@pytest.fixture(autouse=True)
def audit_gate_stands_in(monkeypatch):
    """These tests are about pictures, records, hosting and publishing, on a small world that carries no model
    report. The release command's audit gate and its package report are tested for real in test_release_build.py; here
    the three functions that touch the audit reports are replaced, and everything else in `build` runs."""
    gate = wr.Gate(Path("script-report.txt"), Path("model-report.txt"))
    monkeypatch.setattr(wr, "audit_gate", lambda *a, **k: gate)
    monkeypatch.setattr(wr, "audit_shipped", lambda *a, **k: Path("shipped-report.txt"))
    monkeypatch.setattr(wr, "write_package_report", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """No test reaches the Hub or any other network service: the client with no login is never made for real, and
    only the local test server may be fetched. (Every test client gets a stand-in package API.)"""
    def refuse_anonymous_hub(settings):
        raise AssertionError("a test made the real client with no login; give cmd_readme a reader stand-in")

    real_urlopen = wr.urllib.request.urlopen

    def local_only(req, *a, **kw):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        assert url.startswith("http://127.0.0.1"), f"a test reached the network: {url}"
        return real_urlopen(req, *a, **kw)
    monkeypatch.setattr(wr, "anonymous_hub", refuse_anonymous_hub)
    monkeypatch.setattr(wr.urllib.request, "urlopen", local_only)


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path / "world")


@pytest.fixture
def hub():
    return FakeHub()


@pytest.fixture
def one_per_commit(monkeypatch):
    """Commits of one picture each, so a test can break a run between pictures."""
    monkeypatch.setattr(wr, "FILES_PER_COMMIT", 1)


def slots_of(world_dir):
    return wr.all_slots(world_dir, wr.load_settings(world_dir))


def run_pictures(world, hub, overrides=None, **kw):
    kw.setdefault("log", lambda *_: None)
    kw.setdefault("rng", random.Random(1))
    kw.setdefault("fetch", served(hub))
    return wr.cmd_pictures(world, apply=True, overrides=overrides, hub=hub, **kw)


def published_world(world, hub):
    """The world after one full publication of its pictures, with the record committed in the source repository."""
    run_pictures(world, hub)
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "pictures record")
    return world


def record_of(world):
    return wr.read_record(world)


# ---------------------------------------------------------------- settings and the token

def write_settings(world, edit):
    s = settings_dict()
    edit(s)
    (world / "release.json").write_text(json.dumps(s), encoding="utf-8")


def test_settings_have_the_hugging_face_shape(world):
    s = wr.load_settings(world)
    assert s["host"] == {"kind": "huggingface", "repository": REPO, "branch": "main", "mature": True}
    assert s["pictures"]["prefix"] == "pictures" and s["releases"]["prefix"] == "releases"
    assert wr.base_address(s) == BASE
    assert wr.file_url(s, "releases/v1/a b.sbworld") == RESOLVE + "releases/v1/a%20b.sbworld"


@pytest.mark.parametrize("edit,match", [
    (lambda s: s["host"].update(kind="b2"), "host.kind"),
    (lambda s: s["host"].pop("repository"), "malformed"),
    (lambda s: s["host"].update(repository="no-owner"), "host.repository"),
    (lambda s: s["host"].update(repository="a/b/c"), "host.repository"),
    (lambda s: s["host"].update(repository="OWNER/NAME"), "host.repository"),
    (lambda s: s["host"].update(branch="a/b"), "not plain letters"),
    (lambda s: s["host"].pop("branch"), "malformed"),
    (lambda s: s["host"].update(mature="yes"), "host.mature"),
    (lambda s: s["host"].pop("mature"), "malformed"),
    (lambda s: s["pictures"].update(prefix="a/b"), "not plain letters"),
    (lambda s: s["releases"].update(prefix="pictures"), "different"),
    (lambda s: s["pictures"].update(linked_kinds=["video"]), "linked_kinds"),
    (lambda s: s.pop("contents"), "malformed"),
        (lambda s: s["host"].pop("branch"), "malformed"),
])
def test_bad_settings_are_refused(world, edit, match):
    write_settings(world, edit)
    with pytest.raises(wr.ReleaseError, match=match):
        wr.load_settings(world)


def test_the_hub_client_is_not_made_without_the_token_variable():
    s = settings_dict()
    with pytest.raises(wr.ReleaseError, match="HF_TOKEN must be set") as e:
        wr.hub_from_env(s, {})
    assert STANDIN not in str(e.value)
    assert wr.hub_from_env(s, ENV) is not None


def test_require_repo_token_passes_for_a_token_that_can_write_to_the_repository(world, hub):
    wr.require_repo_token(wr.load_settings(world), hub)
    scoped = [{"entity": {"type": "dataset", "name": REPO}, "permissions": ["repo.content.read", "repo.write"]}]
    wr.require_repo_token(wr.load_settings(world), FakeHub(role="fineGrained", scoped=scoped))
    namespace = [{"entity": {"type": "user", "name": "someowner"}, "permissions": ["repo.write"]}]
    wr.require_repo_token(wr.load_settings(world), FakeHub(role="fineGrained", scoped=namespace))


class OrgHub(FakeHub):
    def whoami(self):
        who = super().whoami()
        who["orgs"] = [{"name": "someowner"}]     # a member of the repository's owner organization
        return who


@pytest.mark.parametrize("role,scoped", [
    ("write", None),
    ("fineGrained", [{"entity": {"type": "dataset", "name": REPO}, "permissions": ["repo.write"]}]),
    ("fineGrained", [{"entity": {"type": "org", "name": "someowner"}, "permissions": ["repo.write"]}]),
])
def test_an_organization_repository_is_refused_even_for_a_member(world, role, scoped):
    with pytest.raises(wr.ReleaseError, match="organization|own") as e:
        wr.require_repo_token(wr.load_settings(world), OrgHub(user="member", role=role, scoped=scoped))
    assert STANDIN not in str(e.value)


def test_require_repo_token_is_refused_with_no_token(world):
    with pytest.raises(wr.ReleaseError, match="no token"):
        wr.require_repo_token(wr.load_settings(world), None)


@pytest.mark.parametrize("fake,match", [
    (FakeHub(user="someone-else"), "cannot write to"),
    (FakeHub(role="read"), "cannot write to"),
    (FakeHub(role="fineGrained", scoped=[
        {"entity": {"type": "dataset", "name": "someowner/another"}, "permissions": ["repo.write"]}]), "cannot write to"),
    (FakeHub(role="fineGrained", scoped=[
        {"entity": {"type": "dataset", "name": REPO}, "permissions": ["repo.content.read"]}]), "cannot write to"),
    (FakeHub(role="fineGrained", scoped=None), "cannot write to"),
])
def test_require_repo_token_is_refused_for_the_wrong_token(world, fake, match):
    with pytest.raises(wr.ReleaseError, match=match) as e:
        wr.require_repo_token(wr.load_settings(world), fake)
    assert STANDIN not in str(e.value)


# ---------------------------------------------------------------- the Hub client over a stand-in package API

class FakeApi:
    """Stands in for huggingface_hub.HfApi: records each call and answers with the package's own result types."""

    def __init__(self, files=None):
        self.calls = []
        self.files = files or {}   # path -> (bytes, lfs sha256 or None)

    def whoami(self, **kw):
        self.calls.append(("whoami", kw))
        return {"name": "someowner"}

    def create_commit(self, **kw):
        self.calls.append(("create_commit", kw))

    def _repo_file(self, path):
        from huggingface_hub.hf_api import RepoFile
        data, sha, *when = self.files[path]
        lfs = {"size": len(data), "oid": sha, "pointerSize": 130} if sha else None
        extra = {"lastCommit": {"id": "c" * 40, "title": "t", "date": when[0]}} if when else {}
        return RepoFile(path=path, size=len(data), oid="b" * 40, lfs=lfs, **extra)

    def get_paths_info(self, repo_id, paths, **kw):
        self.calls.append(("get_paths_info", {"repo_id": repo_id, "paths": paths, **kw}))
        return [self._repo_file(p) for p in paths if p in self.files]

    def list_repo_tree(self, repo_id, path_in_repo=None, **kw):
        self.calls.append(("list_repo_tree", {"repo_id": repo_id, "path_in_repo": path_in_repo, **kw}))
        prefix = (path_in_repo or "") + "/"
        found = [self._repo_file(p) for p in sorted(self.files) if p.startswith(prefix)]
        if not found:
            from huggingface_hub.errors import RemoteEntryNotFoundError
            raise RemoteEntryNotFoundError("not found", response=SimpleNamespace(
                headers={}, status_code=404, text="", request=None, url="x"))
        return iter(found)

    def hf_hub_download(self, repo_id, filename, **kw):
        self.calls.append(("hf_hub_download", {"repo_id": repo_id, "filename": filename, **kw}))
        if filename not in self.files:
            from huggingface_hub.errors import RemoteEntryNotFoundError
            raise RemoteEntryNotFoundError("not found", response=SimpleNamespace(
                headers={}, status_code=404, text="", request=None, url="x"))
        target = Path(kw["local_dir"]) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.files[filename][0])
        return str(target)


def hub_client(api):
    return wr.HubClient(STANDIN, REPO, "main", api=api)


def test_the_client_commits_only_add_operations_to_the_dataset_branch(tmp_path):
    from huggingface_hub import CommitOperationAdd
    f = tmp_path / "a.png"
    f.write_bytes(b"PNG")
    api = FakeApi()
    hub_client(api).commit([("pictures/a.png", f), ("README.md", b"text")], "Add things")
    (name, kw), = api.calls
    assert name == "create_commit" and kw["repo_id"] == REPO and kw["repo_type"] == "dataset"
    assert kw["revision"] == "main" and kw["commit_message"] == "Add things" and kw["token"] == STANDIN
    assert [type(o) for o in kw["operations"]] == [CommitOperationAdd, CommitOperationAdd]
    assert [o.path_in_repo for o in kw["operations"]] == ["pictures/a.png", "README.md"]


def test_the_client_has_no_way_to_delete_or_move_a_file():
    public = {n for n, _ in inspect.getmembers(wr.HubClient, inspect.isfunction) if not n.startswith("_")}
    assert public == {"whoami", "head_revision", "commit", "file_info", "list_files", "last_commit_times", "read",
                      "validate_card"}
    source = Path(wr.__file__).read_text(encoding="utf-8")
    for word in ("CommitOperationDelete", "CommitOperationCopy", "delete_file", "delete_folder", "delete_repo",
                 "super_squash", "move_repo", "rename_repo"):
        assert word not in source


def test_the_client_reports_size_and_the_sha256_the_hub_holds():
    api = FakeApi({"pictures/a.png": (b"AAA", sha256_of(b"AAA")), "README.md": (b"hi", None)})
    info = hub_client(api).file_info(["pictures/a.png", "README.md", "pictures/none.png"])
    assert info == {"pictures/a.png": {"size": 3, "sha256": sha256_of(b"AAA")}, "README.md": {"size": 2, "sha256": None}}
    listed = hub_client(api).list_files("pictures/")
    assert list(listed) == ["pictures/a.png"] and listed["pictures/a.png"]["sha256"] == sha256_of(b"AAA")
    assert hub_client(api).list_files("releases/v1/") == {}


def test_the_client_reads_a_file_and_gives_none_for_a_missing_one():
    api = FakeApi({"README.md": (b"hello", None)})
    assert hub_client(api).read("README.md") == b"hello" and hub_client(api).read("nope.md") is None


def test_the_client_error_messages_never_hold_the_token():
    class Leaky(FakeApi):
        def create_commit(self, **kw):
            raise RuntimeError(f"401 for token {kw['token']}")
    with pytest.raises(wr.ReleaseError) as e:
        hub_client(Leaky()).commit([("a", b"x")], "m")
    assert "401" in str(e.value) and STANDIN not in str(e.value)


# ---------------------------------------------------------------- the two imports

def test_a_missing_package_is_refused_with_the_install_line():
    def importer(name):
        if name == "huggingface_hub":
            raise ImportError("no such package")
    with pytest.raises(wr.ReleaseError) as e:
        wr.check_dependencies(importer)
    assert "huggingface_hub" in str(e.value) and "python -m pip install --user huggingface_hub Pillow" in str(e.value)
    with pytest.raises(wr.ReleaseError, match="PIL|Pillow"):
        wr.check_dependencies(lambda name: (_ for _ in ()).throw(ImportError()) if name == "PIL" else None)
    wr.check_dependencies(lambda name: None)


def test_tag_source_needs_no_hub_package(world, capsys, monkeypatch):
    real = wr.importlib.import_module

    def missing(name, *a, **k):
        if name == "huggingface_hub":
            raise ImportError("no such package")
        return real(name, *a, **k)
    monkeypatch.setattr(wr.importlib, "import_module", missing)
    wr.main(["tag-source", "--world", str(world / "nowhere"), "--tag", "v1"], environ={})
    assert "cannot be imported" not in capsys.readouterr().err


def test_main_checks_the_imports_before_anything_else(world, capsys, monkeypatch):
    real = wr.importlib.import_module

    def missing(name, *a, **k):
        if name == "huggingface_hub":
            raise ImportError("no such package")
        return real(name, *a, **k)
    monkeypatch.setattr(wr.importlib, "import_module", missing)
    assert wr.main(["pictures", "--world", str(world / "nowhere")], environ={}) == 1
    assert "python -m pip install --user huggingface_hub Pillow" in capsys.readouterr().err


def test_only_the_release_command_imports_the_hub_package():
    root = Path(wr.__file__).resolve().parents[1]
    for p in list((root / "scripts").glob("*.py")) + list((root / "skills").rglob("*.py")):
        if p.name != "world_release.py":
            assert "huggingface_hub" not in p.read_text(encoding="utf-8", errors="replace"), p


def test_the_ci_install_step_names_the_hub_package():
    ci = (Path(wr.__file__).resolve().parents[1] / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    assert re.search(r"pip install .*pillow.*huggingface_hub|pip install .*huggingface_hub.*pillow", ci, re.I)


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


def test_changed_picture_keeps_its_address_and_is_replaced(world, hub):
    run_pictures(world, hub)
    png(world / "art/n/aoife.png", (200, 0, 0, 255))
    plan = wr.sync_pictures(slots_of(world), record_of(world))
    assert [i.address for i in plan.replace] == ["sprites/aoife/default/neutral.png"] and not plan.add
    hub.uploads.clear()
    run_pictures(world, hub)
    name = "pictures/sprites/aoife/default/neutral.png"
    assert hub.uploads == [name]
    assert len(hub.versions[name]) == 2 and hub.newest(name) == (world / "art/n/aoife.png").read_bytes()
    assert hub.versions[name][0]["data"] != hub.versions[name][1]["data"]  # the old version is still there


def test_dropped_slot_stays_in_the_record_and_the_repository(world, hub):
    run_pictures(world, hub)
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        w = json.loads(pw.read_text(encoding="utf-8"))
        w["mainMenuBackgroundThumbnail"] = ""
        pw.write_text(json.dumps(w), encoding="utf-8")
    plan = wr.sync_pictures(slots_of(world), record_of(world))
    assert plan.unused == ["menu/thumbnail.png"]
    run_pictures(world, hub)
    assert "menu/thumbnail.png" in record_of(world) and "pictures/menu/thumbnail.png" in hub.versions


def test_pictures_run_removes_and_renames_no_file(world, hub, monkeypatch):
    run_pictures(world, hub)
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
    run_pictures(world, hub)
    after = {p.relative_to(world).as_posix() for p in world.rglob("*") if ".git" not in p.parts}
    assert before <= after


def test_the_record_holds_digest_size_and_upload_time_per_address(world, hub):
    run_pictures(world, hub)
    rec = record_of(world)
    assert len(rec) == 8
    e = rec["menu/background.png"]
    src = (world / "art/menu_bg.png").read_bytes()
    assert e["sha256"] == hashlib.sha256(src).hexdigest() and e["size"] == len(src)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e["uploaded"])
    assert json.loads((world / "published/pictures.json").read_text(encoding="utf-8"))["pictures"] == rec


def test_uploads_are_the_original_bytes_in_one_commit_of_at_most_500_files(world, hub):
    run_pictures(world, hub)
    v = hub.versions["pictures/menu/background.png"][-1]
    assert v["data"] == (world / "art/menu_bg.png").read_bytes()
    assert len(hub.commits) == 1 and len(hub.commits[0]) == 8
    assert sorted(hub.uploads) == sorted(f"pictures/{s.address}" for s in slots_of(world))


@pytest.mark.parametrize("break_at", [1, 4, 8])
def test_a_broken_run_resumes_with_no_duplicate_upload(world, break_at, one_per_commit):
    hub = FakeHub(fail_at=break_at)
    with pytest.raises(RuntimeError):
        run_pictures(world, hub)
    assert len(record_of(world)) == break_at - 1   # the record is written after each commit
    hub.fail_at = None
    run_pictures(world, hub)
    assert len(hub.uploads) == 8 and len(set(hub.uploads)) == 8
    assert len(record_of(world)) == 8


def test_a_second_run_with_nothing_changed_uploads_nothing(world, hub):
    run_pictures(world, hub)
    hub.uploads.clear()
    run_pictures(world, hub)
    assert hub.uploads == []


def test_override_replaces_one_address_and_the_next_call_restores(world, hub, tmp_path):
    run_pictures(world, hub)
    inverted = tmp_path / "inv.png"
    png(inverted, (0, 255, 255, 255))
    addr = "sprites/aoife/default/neutral.png"
    name = f"pictures/{addr}"
    plan = wr.sync_pictures(slots_of(world), record_of(world), {addr: inverted})
    assert [i.address for i in plan.replace] == [addr]
    run_pictures(world, hub, {addr: inverted})
    assert hub.newest(name) == inverted.read_bytes()
    plan2 = wr.sync_pictures(slots_of(world), record_of(world))   # without the override
    assert [i.address for i in plan2.replace] == [addr]
    run_pictures(world, hub)
    assert hub.newest(name) == (world / "art/n/aoife.png").read_bytes() and len(hub.versions[name]) == 3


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


def test_writing_is_refused_for_a_token_of_another_user(world):
    with pytest.raises(wr.ReleaseError, match="cannot write to"):
        run_pictures(world, FakeHub(user="someone-else"))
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


def test_the_run_fetches_the_sample_with_no_login_and_fails_when_bytes_differ(world, hub):
    seen = []
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, wrong=True, seen=seen), minutes=0, every=1,
                        sleep=lambda n: None, log=lambda *_: None, rng=random.Random(1))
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
def test_linked_build_holds_only_addresses_and_no_asset(world, hub, content):
    published_world(world, hub)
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


def test_unlisted_kind_is_packed_inside_a_linked_file(world, hub):
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=["sprite"]))
    git(world, "add", "release.json")
    git(world, "commit", "-q", "-m", "kinds")
    published_world(world, hub)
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


def test_linked_build_refuses_a_missing_or_stale_record_entry(world, hub):
    with pytest.raises(wr.ReleaseError, match="not in published/pictures.json"):
        wr.build_release(world, "club", "linked", "v1")
    published_world(world, hub)
    record = json.loads((world / "published/pictures.json").read_text(encoding="utf-8"))
    del record["pictures"]["menu/thumbnail.png"]
    (world / "published/pictures.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="menu/thumbnail.png is not in"):
        wr.build_release(world, "club", "linked", "v1")
    run_pictures(world, hub)   # puts the entry back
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


def test_check_archive_finds_each_breakage(world, hub, tmp_path):
    published_world(world, hub)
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
def built(world, hub, tmp_path):
    published_world(world, hub)
    recs = build_all(world)
    commit = recs[0]["source_commit"]
    snapshot = tmp_path / "snapshot-v1"
    shutil.copytree(world / "exports/releases/v1", snapshot)
    return SimpleNamespace(world=world, hub=hub, recs=recs, commit=commit, snapshot=snapshot,
                           git=FakeGit(local_tags={"v1": commit}, remote_tags={"v1": commit}),
                           snapshot_names=sorted(p.name for p in snapshot.iterdir()))


def restore_folder(bt, tag="v1"):
    """Put back the tag's folder as built, after a publish removed it (the case of a listed tag with its folder)."""
    target = bt.world / "exports/releases" / tag
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(bt.snapshot, target)


def folder_state_of(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()}


def folder_state(bt, tag="v1"):
    """The tag's local folder as {relative name: bytes}, or None when the folder is absent."""
    d = bt.world / "exports/releases" / tag
    return folder_state_of(d) if d.is_dir() else None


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


def test_a_card_in_the_old_form_lists_each_tag_with_a_link_per_file_and_the_old_reader_reads_it_back(world):
    listed = {"v1": {"commit": "a" * 40, "files": [{"name": "a b.sbworld", "size": 5, "sha256": "ab" * 32},
                                                  {"name": "c.sbworld", "size": 6, "sha256": "cd" * 32}]},
              "v2": {"commit": None, "files": [{"name": "d.sbworld", "size": 7, "sha256": "ef" * 32}]}}
    page = old_render(world, listed)
    assert f"({RESOLVE}releases/v1/a%20b.sbworld)" in page
    assert f"({RESOLVE}releases/v2/d.sbworld)" in page
    assert wr.parse_readme(page) == listed
    assert wr.parse_readme("") == {} and str(world) not in page


def test_the_readme_carries_the_mature_tag_when_set_and_not_otherwise(world):
    s = wr.load_settings(world)
    card, _ = wr.load_card(world, s)
    page = wr.render_readme(s, card, [])
    assert wr.readme_has_tag(page, MATURE) and page.startswith("---\n")
    s["host"]["mature"] = False
    off = wr.render_readme(s, card, [])
    assert not wr.readme_has_tag(off, MATURE) and "tags: []" in off


@pytest.mark.parametrize("text,has", [
    (README_WITH_TAG, True),
    ("---\ntags: [a, not-for-all-audiences]\n---\nx", True),
    ("---\ntags:\n- other\n---\nx", False),
    ("---\ntags: []\n---\nx", False),
    ("no block\ntags:\n- not-for-all-audiences\n", False),
    ("# a heading that says not-for-all-audiences\n", False),
    ("", False),
])
def test_the_mature_tag_is_read_from_the_metadata_block_only(text, has):
    assert wr.readme_has_tag(text, MATURE) is has


# ---------------------------------------------------------------- publish_release

T0 = "2026-12-08T17:42:10Z"


def at(text, minutes=0):
    when = dt.datetime.strptime(text, wr.INDEX_TIME_FORMAT) + dt.timedelta(minutes=minutes)
    return when.strftime(wr.INDEX_TIME_FORMAT)


def clock_of(text):
    when = dt.datetime.strptime(text, wr.INDEX_TIME_FORMAT).replace(tzinfo=dt.timezone.utc)
    return lambda: when


def auto_clock(hub):
    """A clock one minute after the newest recorded publish time on the stand-in, or T0 when none is recorded."""
    def clock():
        newest = max((v["published"] for v in index_of(hub).values()), default=None)
        return clock_of(at(newest, 1) if newest else T0)()
    return clock


def publish(bt, tag="v1", **kw):
    kw.setdefault("hub", bt.hub)
    kw.setdefault("run", bt.git)
    kw.setdefault("clock", auto_clock(kw["hub"]))
    return wr.publish_release(bt.world, tag, fetch=served(kw["hub"]), log=lambda *_: None, minutes=0, every=1,
                              sleep=lambda n: None, **kw)


def folder_names(hub, tag="v1"):
    return sorted(n for n in hub.versions if n.startswith(f"releases/{tag}/"))


def index_of(hub):
    """The stand-in's record file as {tag: version}, or {} when it holds none."""
    return {v["tag"]: v for v in wr.parse_index(hub.newest(INDEX))} if INDEX in hub.versions else {}


def listed_tags(hub):
    """The published versions in the record file, as {tag: {"commit", "files"}}."""
    return {t: {"commit": v["source_commit"], "files": v["files"]} for t, v in index_of(hub).items()}


def test_publish_makes_one_folder_per_tag_and_the_readme(built):
    local = folder_state(built)
    assert publish(built) == "published"
    hub = built.hub
    files = sorted(r["file"] for r in built.recs)
    assert len(files) == 4 and folder_names(hub) == [f"releases/v1/{f}" for f in files]
    assert [len(c) for c in hub.commits[1:]] == [1, 1, 1, 1, 2]   # after the pictures: one commit per file, then both
    for r in built.recs:
        assert hub.newest(f"releases/v1/{r['file']}") == local[r["file"]]
    page = hub.newest("README.md").decode("utf-8")
    listed = listed_tags(hub)
    assert sorted(f["name"] for f in listed["v1"]["files"]) == files and listed["v1"]["commit"] == built.commit
    assert all(f"({RESOLVE}releases/v1/{f})" in page for f in files if "_linked_" in f or "_packed_" in f)
    assert str(built.world) not in page and "exports" not in page
    assert wr.readme_has_tag(page, MATURE)


@pytest.mark.parametrize("break_at", [1, 2, 3, 4, 5])   # four files, then the README
def test_a_broken_run_finishes_on_the_second_run(built, break_at):
    hub = built.hub
    hub.fail_at = hub.mutations + break_at
    with pytest.raises(RuntimeError):
        publish(built)
    assert "v1" not in listed_tags(hub)   # the tag is not recorded until the record file is written
    assert folder_state(built) == folder_state_of(built.snapshot)   # a broken run removes nothing
    hub.fail_at = None
    before = len(hub.uploads)
    assert publish(built) == "published"
    names = [n for n in hub.uploads[before:]]
    assert len(names) == len(set(names))                      # no name uploaded twice in the second run
    assert len(hub.uploads[before:]) == (4 - (break_at - 1) if break_at <= 4 else 0) + 2
    assert all(len(hub.versions[n]) == 1 for n in folder_names(hub))   # nothing in the folder was uploaded again
    assert "v1" in listed_tags(hub) and wr.readme_has_tag(hub.newest("README.md").decode("utf-8"), MATURE)


def test_a_differing_file_in_the_folder_is_uploaded_again_before_the_readme_lists_the_tag(built):
    hub, rec = built.hub, built.recs[0]
    name = f"releases/v1/{rec['file']}"
    hub.versions[name] = [{"data": b"short"}]
    local = folder_state(built)
    assert publish(built) == "published"
    assert len(hub.versions[name]) == 2
    assert hub.newest(name) == local[rec["file"]]


def test_a_listed_tag_equal_to_the_records_is_done_and_uploads_nothing(built):
    publish(built)
    restore_folder(built)
    built.hub.uploads.clear()
    assert publish(built) == "already done"
    assert built.hub.uploads == []


def test_a_listed_tag_that_differs_is_refused_and_nothing_is_uploaded(built):
    publish(built)
    restore_folder(built)
    hub = built.hub
    versions = wr.parse_index(hub.newest(INDEX))
    versions[0]["files"][0]["sha256"] = "0" * 64
    hub.versions[INDEX].append({"data": wr.render_index(versions)})
    refuse(built, "differs from the records")


def test_the_readme_keeps_earlier_tags_and_the_mature_tag_when_a_second_tag_is_published(built):
    publish(built)
    recs2 = build_all(built.world, "v2")
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = recs2[0]["source_commit"]
    assert publish(built, "v2") == "published"
    listed = listed_tags(built.hub)
    assert wr.readme_has_tag(built.hub.newest("README.md").decode("utf-8"), MATURE)
    assert sorted(listed) == ["v1", "v2"] and len(listed["v1"]["files"]) == len(listed["v2"]["files"]) == 4
    assert len(folder_names(built.hub, "v1")) == len(folder_names(built.hub, "v2")) == 4


def refuse(bt, match, writes=False, **kw):
    """Assert a publish is refused; with writes=False nothing reached the host first. Either way every local file of
    the tag stays, byte for byte."""
    count = len(bt.hub.uploads)
    other_hub = kw.get("hub", bt.hub)
    count_other = len(other_hub.uploads)
    before = folder_state(bt, kw.get("tag", "v1"))
    with pytest.raises(wr.ReleaseError, match=match) as e:
        publish(bt, **kw)
    if not writes:
        assert len(bt.hub.uploads) == count and len(other_hub.uploads) == count_other   # refused before it wrote
    assert folder_state(bt, kw.get("tag", "v1")) == before                          # and removed nothing
    assert STANDIN not in str(e.value)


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


def test_publish_refuses_a_token_for_another_user(built):
    refuse(built, "cannot write to", hub=FakeHub(user="someone-else"))


def test_publish_refuses_a_read_only_token(built):
    refuse(built, "cannot write to", hub=FakeHub(role="read"))


def test_publish_refuses_a_release_file_that_changed_since_the_build(built):
    f = next((built.world / "exports/releases/v1").glob("*.sbworld"))
    f.write_bytes(f.read_bytes() + b"x")
    refuse(built, "differs from its record")


def test_publish_refuses_when_the_hub_reports_another_size_or_hash(built):
    name = f"releases/v1/{built.recs[0]['file']}"
    built.hub.wrong_sha.add(name)
    with pytest.raises(wr.ReleaseError, match="the Hub reports"):
        publish(built)
    assert "v1" not in listed_tags(built.hub)     # the tag is not listed
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_publish_refuses_stray_files_in_the_tag_folder(built):
    built.hub.versions["releases/v1/stray.txt"] = [{"data": b"x"}]
    with pytest.raises(wr.ReleaseError, match="not in the records"):
        publish(built)
    assert "v1" not in listed_tags(built.hub)
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_a_linked_file_that_does_not_download_with_its_bytes_is_not_listed(built):
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub, wrong=True),
                           log=lambda *_: None, minutes=0, every=1, sleep=lambda n: None)
    assert "v1" not in listed_tags(built.hub)
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_publish_fetches_only_the_linked_files_with_no_login(built):
    seen = []
    fetch = served(built.hub, seen=seen)
    wr.publish_release(built.world, "v1", built.hub, built.git, fetch=fetch, log=lambda *_: None,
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


def test_the_dry_run_needs_no_token(world, capsys):
    assert wr.main(["pictures", "--world", str(world)], environ={}) == 0
    assert "dry run" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["pictures", "--apply"], ["publish", "--tag", "v1"]])
def test_a_writing_subcommand_is_refused_without_the_token(world, capsys, argv):
    assert wr.main([argv[0], "--world", str(world), *argv[1:]], environ={}) == 1
    err = capsys.readouterr().err
    assert "HF_TOKEN" in err
    assert not (world / "published").exists()


def test_the_push_flag_is_gone(world):
    with pytest.raises(SystemExit):
        wr.main(["pictures", "--world", str(world), "--push"])


def test_no_output_record_or_file_holds_the_token_value(world, hub, capsys):
    rc = wr.main(["pictures", "--world", str(world), "--apply"], environ=ENV,
                 make_client=lambda settings, env: hub, fetch=served(hub))
    assert rc == 0
    out = capsys.readouterr()
    for text in (out.out, out.err, (world / "published/pictures.json").read_text(encoding="utf-8")):
        assert STANDIN not in text
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "r")
    build_all(world)
    for p in list(world.rglob("*.json")) + list(world.rglob("*.record.json")):
        assert STANDIN not in p.read_text(encoding="utf-8", errors="replace")
    for versions in hub.versions.values():
        assert STANDIN.encode() not in versions[-1]["data"]


def test_main_removes_the_token_from_a_message_that_holds_it(world, capsys):
    class Leaky(FakeHub):
        def whoami(self):
            raise wr.ReleaseError(f"the server said: {STANDIN} is wrong")
    rc = wr.main(["pictures", "--world", str(world), "--apply"], environ=ENV, make_client=lambda s, e: Leaky())
    err = capsys.readouterr().err
    assert rc == 1 and STANDIN not in err and "is wrong" in err


def test_a_wrong_repository_stops_pictures_before_any_upload(world, hub):
    write_settings(world, lambda s: s["host"].update(repository="not a repository"))
    with pytest.raises(wr.ReleaseError, match="host.repository"):
        run_pictures(world, hub)
    assert hub.uploads == [] and hub.mutations == 0


def test_the_digest_helpers_are_defined_once():
    source = Path(wr.__file__).read_text(encoding="utf-8")
    assert source.count("def sha256_file(") == 1 and source.count("def sha256_bytes(") == 1


# ---------------------------------------------------------------- fix wave: crash gap, verified marks, completeness

def test_a_crash_between_upload_and_record_makes_no_duplicate_version(world, hub, monkeypatch, one_per_commit):
    real = wr.write_record
    calls = []

    def crash_on_third(world_dir, record):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("stopped after the commit, before the record")
        return real(world_dir, record)
    monkeypatch.setattr(wr, "write_record", crash_on_third)
    with pytest.raises(RuntimeError):
        run_pictures(world, hub)
    assert len(hub.uploads) == 3 and len(record_of(world)) == 2
    monkeypatch.setattr(wr, "write_record", real)
    run_pictures(world, hub)
    assert len(hub.uploads) == 8 and len(set(hub.uploads)) == 8     # the third picture was not uploaded again
    assert all(len(v) == 1 for v in hub.versions.values() if v[0]["data"] != README_WITH_TAG.encode())
    assert len(record_of(world)) == 8


def test_a_changed_picture_is_still_uploaded_when_an_older_version_exists(world, hub):
    run_pictures(world, hub)
    png(world / "art/n/aoife.png", (3, 3, 3, 255))
    run_pictures(world, hub)
    assert len(hub.versions["pictures/sprites/aoife/default/neutral.png"]) == 2


def test_the_record_marks_each_address_verified_after_the_fetch_passes(world, hub):
    run_pictures(world, hub)
    assert all(e["verified"] is True for e in record_of(world).values())
    assert not any("replaced" in e for e in record_of(world).values())


def test_a_failed_fetch_leaves_the_addresses_unverified_and_a_resumed_run_checks_them(world, hub):
    with pytest.raises(wr.ReleaseError, match="did not serve"):
        wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, wrong=True), minutes=0, every=1,
                        sleep=lambda n: None, log=lambda *_: None, rng=random.Random(1))
    assert all(e["verified"] is False for e in record_of(world).values())
    seen = []
    hub.uploads.clear()
    wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, seen=seen), log=lambda *_: None,
                    rng=random.Random(1))
    assert hub.uploads == [] and len(seen) == 8                    # nothing uploaded again, all eight fetched
    assert all(e["verified"] is True for e in record_of(world).values())


def test_a_broken_run_is_verified_by_the_resumed_run(world, one_per_commit):
    hub = FakeHub(fail_at=6)
    seen = []
    with pytest.raises(RuntimeError):
        run_pictures(world, hub)
    hub.fail_at = None
    wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, seen=seen), log=lambda *_: None,
                    rng=random.Random(1))
    assert len(set(seen)) == 8                                   # the five uploaded before the break too


def test_replaced_addresses_stay_in_the_sample_after_a_failed_fetch(world, hub):
    run_pictures(world, hub)
    png(world / "art/n/aoife.png", (50, 0, 0, 255))
    with pytest.raises(wr.ReleaseError):
        wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, wrong=True), minutes=0, every=1,
                        sleep=lambda n: None, log=lambda *_: None, rng=random.Random(1))
    rec = record_of(world)["sprites/aoife/default/neutral.png"]
    assert rec["verified"] is False and rec["replaced"] is True
    seen = []
    wr.cmd_pictures(world, apply=True, hub=hub, fetch=served(hub, seen=seen), log=lambda *_: None,
                    rng=random.Random(1))
    assert BASE + "sprites/aoife/default/neutral.png" in seen
    assert record_of(world)["sprites/aoife/default/neutral.png"]["verified"] is True


@pytest.mark.parametrize("content,mode", [("club", "linked"), ("club", "packed"), ("gemini", "linked"), ("gemini", "packed")])
def test_publish_refuses_a_tag_missing_a_variant(built, content, mode):
    d = built.world / "exports/releases/v1"
    rec = next(p for p in d.glob("*.record.json") if f"_{content}_{mode}_" in p.name)
    sb = d / json.loads(rec.read_text(encoding="utf-8"))["file"]
    rec.unlink()
    sb.unlink()
    refuse(built, rf"lack these variants.*{content} {mode}")
    assert not [n for n in built.hub.uploads if n.startswith("releases/")]   # refused before it wrote


def test_an_already_done_tag_is_refused_when_a_remote_file_changed_or_is_missing(built):
    publish(built)
    restore_folder(built)
    name = f"releases/v1/{built.recs[0]['file']}"
    built.hub.versions[name].append({"data": b"replaced"})
    built.hub.uploads.clear()
    with pytest.raises(wr.ReleaseError, match="differs"):
        publish(built)
    assert built.hub.uploads == []
    assert folder_state(built) == folder_state_of(built.snapshot)
    del built.hub.versions[name]
    with pytest.raises(wr.ReleaseError, match="missing"):
        publish(built)
    assert built.hub.uploads == []
    assert folder_state(built) == folder_state_of(built.snapshot)


# ---------------------------------------------------------------- second fix wave: the Hub host

def test_every_commit_of_a_full_run_has_at_most_500_files_and_only_adds(world, hub):
    run_pictures(world, hub)
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "r")
    assert all(0 < len(c) <= 500 for c in hub.commits)
    assert not hasattr(hub, "delete") and not hasattr(hub, "remove")
    png(world / "art/n/aoife.png", (77, 0, 0, 255))
    run_pictures(world, hub)
    for path, versions in hub.versions.items():
        assert versions                                           # nothing was ever removed
    assert len(hub.versions["pictures/sprites/aoife/default/neutral.png"]) == 2


def test_more_pictures_than_the_commit_limit_go_in_several_commits(world, hub, monkeypatch):
    monkeypatch.setattr(wr, "FILES_PER_COMMIT", 3)
    run_pictures(world, hub)
    assert [len(c) for c in hub.commits] == [3, 3, 2]
    assert len(record_of(world)) == 8


def test_a_picture_with_no_sha256_from_the_hub_is_checked_by_its_fetched_bytes(world, one_per_commit, monkeypatch):
    hub = FakeHub(no_sha="all")
    real = wr.write_record
    calls = []

    def crash_on_third(world_dir, record):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("stopped after the commit, before the record")
        return real(world_dir, record)
    monkeypatch.setattr(wr, "write_record", crash_on_third)
    with pytest.raises(RuntimeError):
        run_pictures(world, hub)
    monkeypatch.setattr(wr, "write_record", real)
    third = sorted(s.address for s in slots_of(world))[2]
    seen = []
    run_pictures(world, hub, fetch=served(hub, seen=seen))
    assert BASE + third in seen                                    # the Hub gave no digest: its bytes were fetched
    assert len(hub.uploads) == 8 and len(set(hub.uploads)) == 8    # and the third picture was not committed again


def test_a_file_with_no_sha256_and_other_bytes_is_replaced_not_trusted(world):
    hub = FakeHub(no_sha="all")
    src = world / "art/menu_bg.png"
    hub.versions["pictures/menu/background.png"] = [{"data": b"X" * src.stat().st_size}]   # same size, other bytes
    run_pictures(world, hub)
    assert len(hub.versions["pictures/menu/background.png"]) == 2
    assert hub.newest("pictures/menu/background.png") == src.read_bytes()


def test_publish_checks_a_release_file_with_no_hub_sha256_by_its_fetched_bytes(built):
    built.hub.no_sha = {"all"}
    seen = []
    wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub, seen=seen),
                       log=lambda *_: None, minutes=0, every=1, sleep=lambda n: None)
    assert len(seen) >= 4 and all(u.startswith(RESOLVE + "releases/v1/") or u.startswith(BASE) for u in seen)
    restore_folder(built)
    again = wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub),
                               log=lambda *_: None, minutes=0, every=1, sleep=lambda n: None)
    assert again == "already done"


def test_a_stale_release_file_of_equal_size_with_no_hub_sha256_is_replaced_not_trusted(built):
    built.hub.no_sha = {"all"}
    name = f"releases/v1/{built.recs[0]['file']}"
    built.hub.versions[name] = [{"data": b"x" * built.recs[0]["size"]}]    # same size, other bytes
    local = folder_state(built)
    wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub),
                       log=lambda *_: None, minutes=0, every=1, sleep=lambda n: None)
    assert built.hub.newest(name) == local[built.recs[0]["file"]]


@pytest.mark.parametrize("readme", [None, "---\ntags:\n- other\n---\nx\n", "no block\n"])
def test_pictures_apply_refuses_when_the_remote_readme_lacks_the_mature_tag(world, readme):
    hub = FakeHub(readme=readme)
    with pytest.raises(wr.ReleaseError, match="not-for-all-audiences"):
        run_pictures(world, hub)
    assert hub.uploads == [] and not (world / "published").exists()


def test_the_mature_check_fetches_the_readme_with_no_login(world, hub):
    seen_urls = []

    def fetch(urls):
        seen_urls.extend(urls)
        return served(hub)(urls)
    run_pictures(world, hub, fetch=fetch)
    assert seen_urls[0] == RESOLVE + "README.md"


def test_a_world_that_is_not_mature_needs_no_readme_tag(world):
    write_settings(world, lambda s: s["host"].update(mature=False))
    hub = FakeHub(readme=None)
    run_pictures(world, hub)
    assert len(record_of(world)) == 8


def test_publish_refuses_a_missing_import_before_anything_else(world, capsys, monkeypatch):
    real = wr.importlib.import_module

    def missing(name, *a, **k):
        if name == "PIL":
            raise ImportError("no such package")
        return real(name, *a, **k)
    monkeypatch.setattr(wr.importlib, "import_module", missing)
    assert wr.main(["publish", "--world", str(world), "--tag", "v1"], environ=ENV) == 1
    assert "python -m pip install --user huggingface_hub Pillow" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["pictures", "--apply"], ["publish", "--tag", "v1"]])
def test_other_hub_token_variables_and_cached_logins_are_never_used(world, capsys, monkeypatch, argv):
    other = {"HUGGING_FACE_TOKEN": "another-account-value", "HUGGING_FACE_HUB_TOKEN": "another-account-value-2"}
    for k, v in other.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    assert wr.main([argv[0], "--world", str(world), *argv[1:]]) == 1       # the real environment, no stand-in
    err = capsys.readouterr().err
    assert "HF_TOKEN must be set" in err and not any(v in err for v in other.values())
    with pytest.raises(wr.ReleaseError, match="HF_TOKEN must be set"):
        wr.hub_from_env(settings_dict(), other)
    assert not (world / "published").exists()
    source = Path(wr.__file__).read_text(encoding="utf-8")
    assert "HUGGING_FACE" not in source and "get_token" not in source


def test_every_hub_call_passes_the_token_explicitly():
    api = FakeApi({"README.md": (b"x", None, "2026-12-01T00:00:00.000Z"), "pictures/a.png": (b"A", None)})
    c = hub_client(api)
    c.whoami(); c.commit([("a", b"x")], "m"); c.file_info(["README.md"]); c.list_files("pictures/"); c.read("README.md")
    c.last_commit_times(["README.md"])
    assert [n for n, _ in api.calls] == ["whoami", "create_commit", "get_paths_info", "list_repo_tree", "hf_hub_download",
                                         "get_paths_info"]
    assert all(kw.get("token") == STANDIN for _, kw in api.calls)


def test_a_linked_build_with_nothing_to_link_is_a_valid_all_packed_archive(world):
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=[]))
    git(world, "add", "release.json")
    git(world, "commit", "-q", "-m", "no linked kinds")
    out = wr.build_release(world, "club", "linked", "v1")
    manifest, w, names, _ = read_archive(out)
    assert len(manifest["bundledAssets"]) == 8 and not any(s.startswith("http") for _, s in wr._walk_strings(w))
    assert wr.check_release_archive(out, "linked", BASE, expect_links=False) == []
    assert any("holds no link" in p for p in wr.check_release_archive(out, "linked", BASE))   # the default still checks


def test_an_extra_file_in_a_listed_tags_folder_makes_the_already_done_path_refuse(built):
    publish(built)
    restore_folder(built)
    built.hub.versions["releases/v1/stray.txt"] = [{"data": b"x"}]
    built.hub.uploads.clear()
    refuse(built, "not in the record file")


def test_a_linked_file_with_nothing_to_link_publishes_with_a_picture_record_present(world, hub):
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=[]))
    (world / "published").mkdir()
    (world / "published/pictures.json").write_text('{"pictures": {}}' + chr(10), encoding="utf-8")
    git(world, "add", "release.json", "published")
    git(world, "commit", "-q", "-m", "no linked kinds")
    recs = build_all(world)
    assert all(r["pictures_record_sha256"] is None for r in recs if r["pictures"] == "linked")
    commit = recs[0]["source_commit"]
    gh = FakeGit(local_tags={"v1": commit}, remote_tags={"v1": commit})
    assert wr.publish_release(world, "v1", hub, gh, fetch=served(hub), log=lambda *_: None, minutes=0, every=1,
                              sleep=lambda n: None) == "published"
    assert len(folder_names(hub)) == 4


def sprites_only_world(world, linked=("location",)):
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        w = json.loads(pw.read_text(encoding="utf-8"))
        w["locations"] = {}
        w["mainMenuBackground"] = w["mainMenuBackgroundThumbnail"] = ""
        pw.write_text(json.dumps(w), encoding="utf-8")
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=list(linked)))
    git(world, "add", "release.json", "club", "gemini")
    git(world, "commit", "-q", "-m", "sprites only")


def test_a_kind_the_world_lacks_builds_all_packed_with_no_picture_record(world):
    sprites_only_world(world)
    assert not (world / "published").exists()
    out = wr.build_release(world, "club", "linked", "v1")
    manifest, w, _, _ = read_archive(out)
    assert manifest["bundledAssets"] and not any(s.startswith("http") for _, s in wr._walk_strings(w))
    rec = json.loads(out.with_suffix(".record.json").read_text(encoding="utf-8"))
    assert rec["pictures_record_sha256"] is None


def test_a_kind_the_world_lacks_records_no_dependency_on_a_present_picture_record(world, hub):
    sprites_only_world(world)
    (world / "published").mkdir()
    rec_file = world / "published/pictures.json"
    rec_file.write_text('{"pictures": {}}' + chr(10), encoding="utf-8")
    git(world, "add", "published")
    git(world, "commit", "-q", "-m", "record")
    recs = build_all(world)
    assert all(r["pictures_record_sha256"] is None for r in recs)
    rec_file.write_text('{"pictures": {"x": {}}}' + chr(10), encoding="utf-8")     # the record changes after the build
    commit = recs[0]["source_commit"]
    gh = FakeGit(local_tags={"v1": commit}, remote_tags={"v1": commit})
    assert wr.publish_release(world, "v1", hub, gh, fetch=served(hub), log=lambda *_: None, minutes=0, every=1,
                              sleep=lambda n: None) == "published"


# ---------------------------------------------------------------- readme command

def run_readme(world, hub, **kw):
    kw.setdefault("log", lambda *_: None)
    kw.setdefault("run", FakeGit())
    kw.setdefault("fetch", served(hub))
    return wr.cmd_readme(world, apply=True, hub=hub, **kw)


def test_readme_confirms_the_tag_served_with_no_login(world):
    hub = FakeHub(readme=None)
    with pytest.raises(wr.ReleaseError, match="do not run readme again"):
        run_readme(world, hub, fetch=lambda urls: {u: (404, "", b"") for u in urls}, minutes=0)


def test_readme_is_refused_for_a_token_of_another_user(world):
    hub = FakeHub(user="someoneelse", readme=None)
    with pytest.raises(wr.ReleaseError, match="cannot write"):
        run_readme(world, hub)
    assert hub.mutations == 0


def test_readme_needs_the_token_and_never_prints_it(world, capsys):
    assert wr.main(["readme", "--world", str(world), "--apply"], environ={}) == 1
    assert "HF_TOKEN" in capsys.readouterr().err
    hub = FakeHub(readme=None)
    rc = wr.main(["readme", "--world", str(world), "--apply"], environ=ENV,
                 make_client=lambda s, e: hub, fetch=served(hub))
    out = capsys.readouterr()
    assert rc == 0 and hub.commits == [["README.md"]]
    assert STANDIN not in out.out and STANDIN not in out.err and STANDIN.encode() not in hub.newest("README.md")


def test_readme_tag_check_retries_failed_fetches_without_sleeping(world):
    hub = FakeHub(readme=None)
    good, calls, naps = served(hub), [], []

    def fetch(urls):
        calls.append(1)
        return {u: (404, "", b"") for u in urls} if len(calls) < 3 else good(urls)
    run_readme(world, hub, fetch=fetch, sleep=naps.append)
    assert len(calls) == 3 and naps == [30, 30]


def test_readme_tag_check_fails_after_its_bound(world, monkeypatch):
    hub = FakeHub(readme=None)
    clock = [1000.0]
    monkeypatch.setattr(wr.time, "monotonic", lambda: clock[0])
    calls = []

    def fetch(urls):
        calls.append(1)
        return {u: (404, "", b"") for u in urls}
    with pytest.raises(wr.ReleaseError, match="do not run readme again"):
        run_readme(world, hub, fetch=fetch, minutes=2, every=30, sleep=lambda n: clock.__setitem__(0, clock[0] + n))
    assert len(calls) == 5 and hub.commits == [["README.md"]]


def test_the_client_passes_the_parent_commit_and_turns_a_stale_one_into_a_conflict():
    class Api(FakeApi):
        head = "abc123"

        def repo_info(self, repo_id, **kw):
            self.calls.append(("repo_info", kw))
            return SimpleNamespace(sha=self.head)

        def create_commit(self, **kw):
            super().create_commit(**kw)
            if kw["parent_commit"] == "stale":
                raise Stale()
            return SimpleNamespace(oid="new456")

        def list_repo_commits(self, repo_id, **kw):
            self.calls.append(("list_repo_commits", {"repo_id": repo_id, **kw}))
            return [SimpleNamespace(commit_id=kw["revision"]), SimpleNamespace(commit_id="abc123")]

    class Stale(Exception):
        response = SimpleNamespace(status_code=412)
    api = Api()
    c = hub_client(api)
    assert c.head_revision() == "abc123" and api.calls[-1][1]["token"] == STANDIN
    c.commit([("README.md", b"x")], "m", parent_commit="abc123")
    kinds = [k for k, _ in api.calls]
    assert api.calls[kinds.index("create_commit")][1]["parent_commit"] == "abc123"
    assert api.calls[-1][0] == "list_repo_commits" and api.calls[-1][1]["token"] == STANDIN
    with pytest.raises(wr.RevisionConflict):
        c.commit([("README.md", b"x")], "m", parent_commit="stale")


def test_a_no_op_commit_answered_with_the_current_head_is_refused_by_the_client_and_the_readme_path():
    """The package drops an add equal to the remote file and returns the head without checking the parent."""
    class NoOpApi(FakeApi):
        def create_commit(self, **kw):
            self.calls.append(("create_commit", kw))      # no operation recorded as sent
            return SimpleNamespace(oid="head999")

        def list_repo_commits(self, repo_id, **kw):
            self.calls.append(("list_repo_commits", {"repo_id": repo_id, **kw}))
            return [SimpleNamespace(commit_id="head999"), SimpleNamespace(commit_id="winner1")]
    c = hub_client(NoOpApi())
    with pytest.raises(wr.ReleaseError, match="nothing was committed by this call"):
        c.commit([("README.md", b"x")], "m", parent_commit="abc123")


def test_readme_apply_reports_a_refusal_not_success_when_the_commit_was_a_no_op(world):
    class NoOpHub(FakeHub):
        def commit(self, files, message, parent_commit=None):
            raise wr.ReleaseError("this call made no commit on top of revision x; nothing was committed by this call")
    hub = NoOpHub(readme=None)
    logged = []
    with pytest.raises(wr.ReleaseError, match="made no commit"):
        run_readme(world, hub, log=logged.append)
    assert not any("committed the first" in str(m) for m in logged)


def test_a_no_op_that_is_a_direct_child_of_the_checked_head_is_refused():
    """Another writer commits the identical README C on top of P; create_commit drops our add and returns C."""
    class DirectChildApi(FakeApi):
        def create_commit(self, **kw):
            self.calls.append(("create_commit", kw))
            for op in kw["operations"]:
                op._upload_mode = "regular"
                op._remote_oid = op._local_oid      # the identical file is already on the Hub: the package drops the add
            return SimpleNamespace(oid="C")

        def list_repo_commits(self, repo_id, **kw):
            return [SimpleNamespace(commit_id="C"), SimpleNamespace(commit_id="P")]
    with pytest.raises(wr.ReleaseError, match="nothing was committed by this call"):
        hub_client(DirectChildApi()).commit([("README.md", b"x")], "m", parent_commit="P")


def test_an_update_of_an_existing_file_with_other_bytes_is_accepted():
    """The pre-upload step sets _remote_oid on any add whose path exists; only an equal oid is a dropped no-op."""
    class UpdateApi(FakeApi):
        def create_commit(self, **kw):
            self.calls.append(("create_commit", kw))
            for op in kw["operations"]:
                op._upload_mode = "regular"
                op._remote_oid = "0" * 40          # the old file's oid: not the new bytes' oid
            return SimpleNamespace(oid="N")

        def list_repo_commits(self, repo_id, **kw):
            return [SimpleNamespace(commit_id="N"), SimpleNamespace(commit_id="P")]
    hub_client(UpdateApi()).commit([("README.md", b"new bytes")], "m", parent_commit="P")


def test_an_update_whose_new_commit_is_not_on_top_of_the_parent_is_still_refused():
    class MovedApi(FakeApi):
        def create_commit(self, **kw):
            self.calls.append(("create_commit", kw))
            for op in kw["operations"]:
                op._upload_mode = "regular"
                op._remote_oid = "0" * 40
            return SimpleNamespace(oid="N")

        def list_repo_commits(self, repo_id, **kw):
            return [SimpleNamespace(commit_id="N"), SimpleNamespace(commit_id="other")]
    with pytest.raises(wr.ReleaseError, match="nothing was committed by this call"):
        hub_client(MovedApi()).commit([("README.md", b"new bytes")], "m", parent_commit="P")


def test_the_fake_hub_refuses_a_guarded_add_equal_to_the_existing_file():
    hub = FakeHub(readme="same")
    with pytest.raises(wr.ReleaseError, match="nothing was committed by this call"):
        hub.commit([("README.md", b"same")], "m", parent_commit=hub.head_revision())
    hub.commit([("README.md", b"other")], "m", parent_commit=hub.head_revision())


def test_a_real_commit_with_no_remote_oid_is_accepted():
    class GoodApi(FakeApi):
        def create_commit(self, **kw):
            self.calls.append(("create_commit", kw))
            assert all(op._remote_oid is None for op in kw["operations"])
            return SimpleNamespace(oid="N")

        def list_repo_commits(self, repo_id, **kw):
            return [SimpleNamespace(commit_id="N"), SimpleNamespace(commit_id="P")]
    hub_client(GoodApi()).commit([("README.md", b"x")], "m", parent_commit="P")


# ---------------------------------------------------------------- no local release files after a checked publish

LEGACY_README = (
    "---\ntags:\n- not-for-all-audiences\n---\n\n# The-World releases\n\n"
    "Release files of The-World, a world for Ainime, and the pictures its linked files load.\n\n"
    f"## v1\n\n- [a.sbworld]({RESOLVE}releases/v1/a.sbworld) (5 bytes, sha256 {'ab' * 32})\n"
    f"- [b.sbworld]({RESOLVE}releases/v1/b.sbworld) (1,234 bytes, sha256 {'cd' * 32})\n")


def reserved(bt, tag="v1"):
    return bt.world / "exports/releases" / f".removing-{tag}"


def list_legacy(bt, commit_of_v1=None):
    """Put the host README in today's form (no commit line) for v1 with the files of the built records."""
    listed = {"v1": {"commit": commit_of_v1,
                     "files": [{"name": r["file"], "size": r["size"], "sha256": r["sha256"]} for r in bt.recs]}}
    text = render(bt.world, listed)
    if commit_of_v1 is None:
        assert "Source commit" not in text
    bt.hub.versions["README.md"].append({"data": text.encode("utf-8")})
    for r in bt.recs:       # the files are on the host too
        bt.hub.versions.setdefault(f"releases/v1/{r['file']}", [{"data": (bt.snapshot / r["file"]).read_bytes()}])


def readme_text(bt):
    return bt.hub.newest("README.md").decode("utf-8")


def test_a_first_publish_removes_the_tags_local_folder_and_says_so(built):
    local = folder_state(built)
    messages = []
    assert wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub), log=messages.append,
                              minutes=0, every=1, sleep=lambda n: None) == "published"
    assert not (built.world / "exports/releases/v1").exists() and not reserved(built).exists()
    assert any("removed" in str(m) and "v1" in str(m) for m in messages)
    for name, data in local.items():
        if name.endswith(".sbworld"):
            assert built.hub.newest(f"releases/v1/{name}") == data
    assert listed_tags(built.hub)["v1"]["commit"] == built.commit
    assert built.commit not in readme_text(built)       # the card names no source commit


@pytest.mark.parametrize("break_at", [1, 3, 5])
def test_a_run_broken_at_a_commit_removes_nothing(built, break_at):
    built.hub.fail_at = built.hub.mutations + break_at
    with pytest.raises(RuntimeError):
        publish(built)
    assert folder_state(built) == folder_state_of(built.snapshot) and not reserved(built).exists()


def test_a_hub_that_reports_another_digest_removes_nothing(built):
    built.hub.wrong_sha.add(f"releases/v1/{built.recs[0]['file']}")
    with pytest.raises(wr.ReleaseError, match="the Hub reports"):
        publish(built)
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_a_move_that_fails_leaves_the_folder_whole_and_a_second_publish_removes_it(built, monkeypatch):
    real = wr.os.rename

    def refuse_rename(src, dst):
        raise PermissionError("held open")
    monkeypatch.setattr(wr.os, "rename", refuse_rename)
    with pytest.raises(wr.ReleaseError, match="published") as e:
        publish(built)
    assert "could not be removed" in str(e.value)
    assert folder_state(built) == folder_state_of(built.snapshot) and not reserved(built).exists()
    assert "v1" in listed_tags(built.hub)
    monkeypatch.setattr(wr.os, "rename", real)
    built.hub.uploads.clear()
    assert publish(built) == "already done"
    assert not (built.world / "exports/releases/v1").exists() and built.hub.uploads == []


def test_a_delete_that_fails_after_the_move_names_the_reserved_folder_and_a_later_publish_clears_it(built, monkeypatch):
    real = wr.shutil.rmtree

    def broken(path, *a, **k):
        raise OSError("held open")
    monkeypatch.setattr(wr.shutil, "rmtree", broken)
    with pytest.raises(wr.ReleaseError, match=r"\.removing-v1") as e:
        publish(built)
    assert "next publish of v1 removes it" in str(e.value) and "by hand" not in str(e.value)
    assert not (built.world / "exports/releases/v1").exists() and reserved(built).is_dir()
    assert "v1" in listed_tags(built.hub)
    monkeypatch.setattr(wr.shutil, "rmtree", real)
    assert sorted(p.name for p in reserved(built).glob("*.sbworld")) == sorted(f for f in built.snapshot_names if f.endswith(".sbworld"))
    built.hub.uploads.clear()
    assert publish(built) == "already done"      # no tag folder: only the reserved folder is left to remove
    assert not reserved(built).exists() and not (built.world / "exports/releases/v1").exists()
    assert built.hub.uploads == []


def test_a_tag_folder_that_appears_after_the_no_folder_decision_is_left_whole_and_reported(built, monkeypatch):
    publish(built)
    assert not (built.world / "exports/releases/v1").exists()
    original = wr._check_host_files

    def appear(*a, **k):
        original(*a, **k)
        restore_folder(built)       # a build of the tag appears after publish decided there was no local folder
    monkeypatch.setattr(wr, "_check_host_files", appear)
    messages = []
    assert wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub), log=messages.append,
                              minutes=0, every=1, sleep=lambda n: None) == "already done"
    assert folder_state(built) == folder_state_of(built.snapshot) and not reserved(built).exists()
    assert any("v1" in str(m) and "left" in str(m) for m in messages)


def test_a_leftover_reserved_folder_is_still_removed_when_no_tag_folder_exists(built):
    publish(built)
    reserved(built).mkdir()
    (reserved(built) / "x.sbworld").write_bytes(b"x")
    assert publish(built) == "already done"
    assert not reserved(built).exists()


def test_a_reserved_folder_that_cannot_be_deleted_leaves_the_tags_folder_whole(built, monkeypatch):
    publish(built)
    restore_folder(built)
    reserved(built).mkdir()
    (reserved(built) / "x").write_bytes(b"x")

    def broken(path, *a, **k):
        raise OSError("held open")
    monkeypatch.setattr(wr.shutil, "rmtree", broken)
    with pytest.raises(wr.ReleaseError, match="could not be removed"):
        publish(built)
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_a_listed_tag_with_its_folder_is_done_and_the_folder_removed(built):
    publish(built)
    restore_folder(built)
    built.hub.uploads.clear()
    assert publish(built) == "already done"
    assert built.hub.uploads == [] and not (built.world / "exports/releases/v1").exists()


def test_a_listed_tag_with_a_changed_local_file_is_refused_and_nothing_removed(built):
    publish(built)
    restore_folder(built)
    f = next((built.world / "exports/releases/v1").glob("*.sbworld"))
    f.write_bytes(f.read_bytes() + b"x")
    before = folder_state(built)
    with pytest.raises(wr.ReleaseError, match="differs from its record"):
        publish(built)
    assert folder_state(built) == before


def test_a_listed_tag_whose_record_differs_from_the_readme_is_refused_and_nothing_removed(built):
    publish(built)
    restore_folder(built)
    rec_file = next((built.world / "exports/releases/v1").glob("*.record.json"))
    data = json.loads(rec_file.read_text(encoding="utf-8"))
    data["sha256"] = "0" * 64
    rec_file.write_text(json.dumps(data), encoding="utf-8")
    before = folder_state(built)
    with pytest.raises(wr.ReleaseError):
        publish(built)
    assert folder_state(built) == before


def test_a_listed_tag_whose_commit_differs_from_the_records_is_refused_and_nothing_removed(built):
    publish(built)
    restore_folder(built)
    other = "9" * 40
    built.hub.versions["README.md"].append({"data": readme_text(built).replace(built.commit, other).encode("utf-8")})
    built.git.remote_tags["v1"] = other
    with pytest.raises(wr.ReleaseError, match="commit"):
        publish(built)
    assert folder_state(built) == folder_state_of(built.snapshot)


def test_a_listed_tag_whose_host_file_differs_is_refused_with_the_folder_whole(built):
    publish(built)
    restore_folder(built)
    built.hub.versions[f"releases/v1/{built.recs[0]['file']}"].append({"data": b"replaced"})
    built.hub.uploads.clear()
    with pytest.raises(wr.ReleaseError, match="differs"):
        publish(built)
    assert built.hub.uploads == [] and folder_state(built) == folder_state_of(built.snapshot)


def test_a_listed_tag_with_no_folder_is_done_with_nothing_uploaded(built):
    publish(built)
    built.hub.uploads.clear()
    count = len(built.hub.commits)
    assert publish(built) == "already done"
    assert built.hub.uploads == [] and len(built.hub.commits) == count     # the entry names its commit: no write


@pytest.mark.parametrize("damage", ["differs", "missing", "extra"])
def test_a_listed_tag_with_no_folder_is_refused_when_the_host_files_differ(built, damage):
    publish(built)
    name = f"releases/v1/{built.recs[0]['file']}"
    if damage == "differs":
        built.hub.versions[name].append({"data": b"replaced"})
    elif damage == "missing":
        del built.hub.versions[name]
    else:
        built.hub.versions["releases/v1/stray.txt"] = [{"data": b"x"}]
    built.hub.uploads.clear()
    with pytest.raises(wr.ReleaseError):
        publish(built)
    assert built.hub.uploads == []


@pytest.mark.parametrize("remote", [{}, {"v1": "e" * 40}])
def test_a_listed_tag_with_no_folder_is_refused_when_the_remote_tag_is_missing_or_moved(built, remote):
    publish(built)
    built.git.remote_tags = dict(remote)
    with pytest.raises(wr.ReleaseError, match="tag"):
        publish(built)


def test_a_second_publish_does_not_repeat_the_record_only_checks_with_no_folder(built):
    publish(built)
    p = built.world / "published/pictures.json"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert publish(built) == "already done"


def folder_tree(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()}


def test_a_second_publish_leaves_the_pictures_the_record_and_other_tags_alone(built):
    publish(built)
    restore_folder(built)
    recs2 = build_all(built.world, "v2")
    c2 = recs2[0]["source_commit"]
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = c2
    others = {"v2": folder_state(built, "v2"),
              "record": (built.world / "published/pictures.json").read_bytes(),
              "art": folder_tree(built.world / "art")}
    assert others["art"], "the fixture's picture masters are under art/"
    before = {p: len(v) for p, v in built.hub.versions.items()}
    assert publish(built) == "already done"
    assert folder_state(built, "v2") == others["v2"]
    assert (built.world / "published/pictures.json").read_bytes() == others["record"]
    assert folder_tree(built.world / "art") == others["art"]      # the picture masters, byte for byte
    assert all(p in built.hub.versions and len(built.hub.versions[p]) >= n for p, n in before.items())


def test_a_build_that_is_never_published_is_left_in_place(built):
    recs2 = build_all(built.world, "v2")
    publish(built)
    assert (built.world / "exports/releases/v2").is_dir() and len(list((built.world / "exports/releases/v2").iterdir())) == 8


@pytest.mark.parametrize("tag", ["..", "a/b", "", ".hidden", "a\\b"])
def test_publish_refuses_a_tag_of_the_wrong_form_and_removes_nothing(built, tag):
    before = folder_state(built)
    with pytest.raises(wr.ReleaseError, match="not a usable tag"):
        publish(built, tag)
    assert folder_state(built) == before and (built.world / "exports").is_dir()


def test_only_publishs_checked_path_deletes_a_local_release_file():
    src = inspect.getsource(wr)
    assert src.count("rmtree(") == 2 and "def remove_release_folder" in src


# ---------------------------------------------------------------- the dataset card: its source and its text

THUMB = f"{BASE}menu/thumbnail.png"


def edit_world(world, content, edit):
    path = world / content / "world.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def card_of(world):
    return wr.load_card(world, wr.load_settings(world))


def minimal_world(world):
    """One content version, not mature, `menu` not linked, a card block with art_model only, no author credit."""
    def edit(s):
        s["contents"] = {"club": s["contents"]["club"]}
        s["host"]["mature"] = False
        s["pictures"]["linked_kinds"] = ["sprite", "location"]
        s["card"] = {"art_model": "A minimal model line."}
    write_settings(world, edit)
    edit_world(world, "club", lambda w: w.pop("authorCredit"))
    return world


def render(world, versions=None):
    card, _warnings = card_of(world)
    return wr.render_readme(wr.load_settings(world), card, versions or [])


def old_render(world, listed):
    """A full card in the form written before this change: the same parts, then the list of every published version
    ({tag: {"commit", "files"}}) under the heading `## Published versions`."""
    text = render(world)
    head = text[:text.index(wr.RELEASE_HEADING)]
    lines = [wr.PUBLISHED_HEADING, ""]
    if not listed:
        lines += ["No version is published yet.", ""]
    for tag in sorted(listed):
        lines += [f"## {tag}", ""]
        if listed[tag].get("commit"):
            lines += [f"Source commit: {listed[tag]['commit']}", ""]
        lines += [f"- [{f['name']}]({wr.release_url(wr.load_settings(world), tag, f['name'])}) "
                  f"({f['size']:,} bytes, sha256 {f['sha256']})" for f in sorted(listed[tag]["files"], key=lambda f: f["name"])]
        lines.append("")
    return head + chr(10).join(lines).rstrip(chr(10)) + chr(10)


def test_a_full_card_holds_every_part_in_order(world):
    text = render(world)
    parts = ["---\nlicense: cc-by-nc-4.0\ntags:\n- not-for-all-audiences\n---", f"![Main menu picture]({THUMB})",
             "# The World", "club text", "## Genre & Tone", "A test genre.", "A longer description of the test world.",
             "## Who made what", "Made by the test author.", "- Music by a test composer.", "## Art model",
             "Sprites and locations: a test model.", "## Content versions", "- `club`: The club version.",
             "- `gemini`: The gemini version.", "## Linked and packed files", "## Download and install",
             "(https://ainime-games.com)", "## Newest release", "No version is published yet."]
    positions = [text.index(p) for p in parts]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)
    assert text.startswith("---\n") and text.endswith("\n") and not text.endswith("\n\n")
    assert text.count("license:") == 1 and "gemini text" not in text
    assert "Genre: " not in text and "## Genre & Tone\n\nA test genre.\n\nA longer" in text


def test_the_two_standard_texts_are_the_same_on_every_card(world):
    linked = ("Each release comes in two forms that hold the same world. A file with `packed` in its name holds every "
              "picture inside the file, so it is large. A file with `linked` in its name holds the web addresses of "
              "pictures in this repository instead of the pictures, so it is small, and Ainime needs an internet "
              "connection to show those pictures. Take either one.")
    install = ("Download one `.sbworld` file of the newest release below. Then go to "
               "[Ainime](https://ainime-games.com) and follow Ainime's own instructions for importing a world file.")
    assert linked in render(world) and install in render(world)
    assert linked in render(minimal_world(world)) and install in render(world)


@pytest.mark.parametrize("license_block,lines", [
    ({"id": "cc-by-4.0"}, ["license: cc-by-4.0"]),
    ({"name": "sample-licence-1.0", "link": "https://example.invalid/licence"},
     ["license: other", "license_name: sample-licence-1.0", "license_link: https://example.invalid/licence"]),
])
def test_the_metadata_block_holds_the_licence_in_either_form(world, license_block, lines):
    write_settings(world, lambda s: s["card"].update(license=license_block))
    text = render(world)
    block = text.split("\n---\n", 1)[0].split("\n")
    assert block[0] == "---" and all(line in block for line in lines)
    assert wr.metadata_tags(text) == [MATURE]


def test_a_minimal_card_leaves_out_every_optional_part(world):
    text = render(minimal_world(world))
    assert text.startswith("---\ntags: []\n---\n") and "license" not in text
    assert "![" not in text and "A longer" not in text and "## Who made what" not in text
    assert "## Content versions" not in text
    for present in ("# The World", "club text", "## Genre & Tone", "A test genre.", "## Art model", "A minimal model line.",
                    "## Linked and packed files", "## Download and install", "## Newest release"):
        assert present in text


def test_the_who_made_what_section_follows_what_is_present(world):
    only_credit = render(world)
    assert "Made by the test author." in only_credit
    write_settings(world, lambda s: s["card"].pop("attributions"))
    assert "## Who made what" in render(world) and "- Music" not in render(world)
    edit_world(world, "club", lambda w: w.pop("authorCredit"))
    assert "## Who made what" not in render(world)
    write_settings(world, lambda s: None)
    assert "## Who made what" in render(world) and "- Music by a test composer." in render(world)


def test_the_card_shows_the_first_content_versions_text_and_warns_of_a_different_one(world):
    card, warnings = card_of(world)
    assert len(warnings) == 1 and "settingSummary" in warnings[0] and "gemini" in warnings[0] and "club" in warnings[0]
    assert "club text" in wr.render_readme(wr.load_settings(world), card, [])
    edit_world(world, "gemini", lambda w: w.update(settingSummary="club text" + SUMMARY_FILLER))
    assert card_of(world)[1] == []
    edit_world(world, "gemini", lambda w: w.pop("authorCredit"))
    assert len(card_of(world)[1]) == 1 and "authorCredit" in card_of(world)[1][0]


def test_the_card_can_be_written_while_a_version_differs(world):
    hub = FakeHub(readme=None)
    logged = []
    run_readme(world, hub, log=logged.append)
    assert hub.commits == [["README.md"]] and any("warning" in str(m) and "settingSummary" in str(m) for m in logged)


def test_the_content_version_lines_follow_the_order_of_contents(world):
    text = render(world)
    assert text.index("`club`") < text.index("`gemini`")


# a refusal of load_card, by cause: (edit of the settings, edit of the club world file, text the message holds)
def _s(edit):
    return (edit, None)


def _w(edit):
    return (None, edit)


REFUSALS = [
    ("no card block", _s(lambda s: s.pop("card")), "card"),
    ("card is not an object", _s(lambda s: s.update(card=["x"])), "card"),
    ("unknown key", _s(lambda s: s["card"].update(licence={"id": "mit"})), "licence"),
    ("art_model missing", _s(lambda s: s["card"].pop("art_model")), "art_model"),
    ("art_model not text", _s(lambda s: s["card"].update(art_model=3)), "art_model"),
    ("art_model empty", _s(lambda s: s["card"].update(art_model="  ")), "art_model"),
    ("description not text", _s(lambda s: s["card"].update(description=3)), "description"),
    ("description empty", _s(lambda s: s["card"].update(description="")), "description"),
    ("attributions not a list", _s(lambda s: s["card"].update(attributions="a")), "attributions"),
    ("attribution not text", _s(lambda s: s["card"].update(attributions=[1])), "attributions"),
    ("attribution empty", _s(lambda s: s["card"].update(attributions=[""])), "attributions"),
    ("attribution with a line break", _s(lambda s: s["card"].update(attributions=["a\nb"])), "attributions"),
    ("license not an object", _s(lambda s: s["card"].update(license="mit")), "license"),
    ("license with both forms", _s(lambda s: s["card"].update(license={"id": "mit", "name": "x"})), "license"),
    ("license id with capitals", _s(lambda s: s["card"].update(license={"id": "MIT"})), "license"),
    ("license name with capitals",
     _s(lambda s: s["card"].update(license={"name": "My Licence", "link": "https://a.invalid/x"})), "license"),
    ("license name without link", _s(lambda s: s["card"].update(license={"name": "my-licence-1"})), "license"),
    ("license link not http",
     _s(lambda s: s["card"].update(license={"name": "my-licence-1", "link": "ftp://a.invalid/x"})), "license"),
    ("license link with a space",
     _s(lambda s: s["card"].update(license={"name": "my-licence-1", "link": "https://a.invalid/x y"})), "license"),
    ("versions not a map", _s(lambda s: s["card"].update(versions=["a"])), "versions"),
    ("versions lacks an entry", _s(lambda s: s["card"]["versions"].pop("gemini")), "versions"),
    ("versions missing with two versions", _s(lambda s: s["card"].pop("versions")), "versions"),
    ("versions names an unknown version", _s(lambda s: s["card"]["versions"].update(other="x")), "versions"),
    ("versions line empty", _s(lambda s: s["card"]["versions"].update(club=" ")), "versions"),
    ("versions null", _s(lambda s: s["card"].update(versions=None)), "versions"),
    ("license id with a trailing newline", _s(lambda s: s["card"].update(license={"id": "custom\n"})), "license"),
    ("license name with a trailing newline",
     _s(lambda s: s["card"].update(license={"name": "custom\n", "link": "https://a.invalid/x"})), "license"),
    ("license link with a trailing newline",
     _s(lambda s: s["card"].update(license={"name": "custom", "link": "https://example.invalid/license\n"})),
     "license"),
    ("license link with no host",
     _s(lambda s: s["card"].update(license={"name": "custom", "link": "https:///x"})), "license"),
    ("license link with a bad bracket authority",
     _s(lambda s: s["card"].update(license={"name": "custom", "link": "https://[x]"})), "license"),
    ("license link with an open bracket",
     _s(lambda s: s["card"].update(license={"name": "custom", "link": "https://["})), "license"),
    ("worldName missing", _w(lambda w: w.pop("worldName")), "worldName"),
    ("settingSummary empty", _w(lambda w: w.update(settingSummary="")), "settingSummary"),
    ("genre missing", _w(lambda w: w.pop("genre")), "genre"),
    ("genre not text", _w(lambda w: w.update(genre=["a"])), "genre"),
    ("genre over two lines", _w(lambda w: w.update(genre="Fantasy\n\n## Download and install")), "genre"),
    ("genre with a carriage return", _w(lambda w: w.update(genre="Fantasy\rdrama")), "genre"),
    ("genre starting with ***", _w(lambda w: w.update(genre='***')), "genre"),
    ("genre starting with ___", _w(lambda w: w.update(genre='___')), "genre"),
    ("genre bare dash", _w(lambda w: w.update(genre='-')), "genre"),
    ("genre bare number", _w(lambda w: w.update(genre='1.')), "genre"),
    ("genre starting with a tab", _w(lambda w: w.update(genre='\tFantasy')), "genre"),
    ("genre starting with a space", _w(lambda w: w.update(genre=' Fantasy')), "genre"),
    ("genre being a link definition", _w(lambda w: w.update(genre='[tone]: https://example.com')), "genre"),
    ("genre being a numbered list item", _w(lambda w: w.update(genre='1. Fantasy')), "genre"),
    ("genre starting a heading", _w(lambda w: w.update(genre='## Heading')), "genre"),
    ("genre starting a list", _w(lambda w: w.update(genre='  - Fantasy')), "genre"),
    ("genre starting a rule", _w(lambda w: w.update(genre='---')), "genre"),
    ("authorCredit not text", _w(lambda w: w.update(authorCredit=5)), "authorCredit"),
    ("menu linked and no thumbnail", _w(lambda w: w.pop("mainMenuBackgroundThumbnail")), "thumbnail"),
]


def apply_refusal_edits(world, case):
    s_edit, w_edit = case
    if s_edit:
        write_settings(world, s_edit)
    if w_edit:
        edit_world(world, "club", w_edit)


@pytest.mark.parametrize("name,case,match", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_load_card_refuses_each_wrong_card_source_naming_the_field(world, name, case, match):
    apply_refusal_edits(world, case)
    with pytest.raises(wr.ReleaseError, match=match):
        card_of(world)


def test_a_genre_with_inline_emphasis_still_loads(world):
    edit_world(world, "club", lambda w: w.update(genre="Dark *fantasy* romance"))
    assert "## Genre & Tone\n\nDark *fantasy* romance\n" in render(world)


@pytest.mark.parametrize("genre", ["1920s noir romance", "Fantasy"])
def test_a_genre_starting_with_a_letter_or_digit_loads(world, genre):
    edit_world(world, "club", lambda w: w.update(genre=genre))
    assert f"## Genre & Tone\n\n{genre}\n" in render(world)


def test_optional_card_fields_may_be_absent_and_a_one_version_world_needs_no_versions(world):
    def one_version(s):
        s["contents"] = {"club": s["contents"]["club"]}
    write_settings(world, lambda s: (one_version(s), s.update(card={"art_model": "x"})))
    card_of(world)
    write_settings(world, lambda s: (one_version(s), s.update(card={"art_model": "x", "versions": {"club": "ok"}})))
    card_of(world)
    write_settings(world, lambda s: (one_version(s), s.update(card={"art_model": "x", "versions": {"gemini": "x"}})))
    with pytest.raises(wr.ReleaseError, match="versions"):
        card_of(world)


def test_the_thumbnail_is_needed_only_when_menu_is_a_linked_kind(world):
    edit_world(world, "club", lambda w: w.pop("mainMenuBackgroundThumbnail"))
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=["sprite"]))
    assert "![" not in render(world)


SHAPE = "- [a.sbworld](https://example.invalid/a) (5 bytes, sha256 " + "ab" * 32 + ")"
FIELDS = [("worldName", "w"), ("settingSummary", "w"), ("genre", "w"), ("authorCredit", "w"),
          ("art_model", "s"), ("description", "s"), ("attributions", "s"), ("versions", "s")]


def set_text(world, field, where, text):
    if where == "w":
        edit_world(world, "club", lambda w: w.update({field: text}))
    elif field == "attributions":
        write_settings(world, lambda s: s["card"].update(attributions=[text]))
    elif field == "versions":
        write_settings(world, lambda s: s["card"]["versions"].update(club=text))
    else:
        write_settings(world, lambda s: s["card"].update({field: text}))


# The genre is one line and starts no block (checked by its own refusals above), so these multi-line cases skip it.
MULTI_LINE_FIELDS = [f for f in FIELDS if f[0] != "genre"]


@pytest.mark.parametrize("field,where", MULTI_LINE_FIELDS)
@pytest.mark.parametrize("bad", ["## v9", SHAPE])
def test_a_card_text_with_a_line_the_version_list_reader_would_read_is_refused(world, field, where, bad):
    text = bad if field in ("attributions", "versions") else f"fine line\n{bad}\nmore"
    set_text(world, field, where, text)
    with pytest.raises(wr.ReleaseError, match=field) as e:
        card_of(world)
    assert bad.split(" (")[0] in str(e.value)


@pytest.mark.parametrize("field,where", MULTI_LINE_FIELDS)
@pytest.mark.parametrize("fine", ["## Two words", "about ## inside a line", "- [a](b) is not a file line"])
def test_a_heading_of_two_words_or_marks_inside_a_line_are_accepted(world, field, where, fine):
    set_text(world, field, where, fine if field in ("attributions", "versions") else f"fine\n{fine}")
    card_of(world)


_OLD_TAG, _OLD_COMMIT = re.compile(r"^## (\S+)$"), re.compile(r"^Source commit: ([0-9a-f]{40})$")
_OLD_FILE = re.compile(r"^- \[([^\]]+)\]\([^)]*\) \(([\d,]+) bytes, sha256 ([0-9a-f]{64})\)$")


def old_reader(text):
    """The reader from before this change: the three line patterns over the whole text."""
    listed, tag = {}, None
    for line in text.replace("\r\n", "\n").split("\n"):
        if m := _OLD_TAG.match(line):
            tag = m.group(1)
            listed[tag] = {"commit": None, "files": []}
        elif tag is None:
            continue
        elif m := _OLD_COMMIT.match(line):
            listed[tag]["commit"] = m.group(1)
        elif m := _OLD_FILE.match(line):
            listed[tag]["files"].append({"name": m.group(1), "size": int(m.group(2).replace(",", "")),
                                         "sha256": m.group(3)})
    return listed


LISTED = {"v1": {"commit": "a" * 40, "files": [{"name": "a b.sbworld", "size": 5, "sha256": "ab" * 32},
                                              {"name": "c.sbworld", "size": 1234, "sha256": "cd" * 32}]},
          "v2": {"commit": None, "files": [{"name": "d.sbworld", "size": 7, "sha256": "ef" * 32}]}}


def test_a_card_in_the_old_form_reads_back_the_same_list_under_the_new_and_the_old_reader(world):
    for listed in (LISTED, {}):
        text = old_render(world, listed)
        assert wr.parse_readme(text) == listed and old_reader(text) == listed


def test_in_a_full_card_the_one_word_headings_are_exactly_the_version_headings_of_an_old_list(world):
    heads = [line for line in old_render(world, LISTED).split("\n") if re.match(r"^## \S+$", line)]
    assert heads == ["## v1", "## v2"]
    assert [line for line in render(world).split("\n") if re.match(r"^## \S+$", line)] == []


def test_the_card_with_no_version_says_so_and_parses_to_nothing(world):
    text = render(world)
    assert text.rstrip().endswith("## Newest release\n\nNo version is published yet.")
    assert wr.parse_readme(text) == {} and wr.parse_readme("") == {}
    old = old_render(world, {})
    assert old.rstrip().endswith("## Published versions\n\nNo version is published yet.") and wr.parse_readme(old) == {}


def test_the_new_reader_reads_only_after_the_last_published_versions_line():
    text = ("## v9\n\nSource commit: " + "9" * 40 + "\n\n" + SHAPE + "\n\n## Published versions\n\n## v1\n\n" + SHAPE
            + "\n")
    parsed = wr.parse_readme(text)
    assert list(parsed) == ["v1"] and len(parsed["v1"]["files"]) == 1
    twice = "## Published versions\n\n## v3\n\n" + text
    assert list(wr.parse_readme(twice)) == ["v1"]


def test_a_card_from_before_this_change_still_parses_and_a_new_card_keeps_its_list(world):
    parsed = wr.parse_readme(LEGACY_README)
    assert parsed["v1"]["commit"] is None and [f["name"] for f in parsed["v1"]["files"]] == ["a.sbworld", "b.sbworld"]
    assert parsed["v1"]["files"][1]["size"] == 1234
    assert wr.parse_readme(old_render(world, parsed)) == parsed


# ---------------------------------------------------------------- the card's validation by the Hub (the client)

class CardDouble:
    """Stands in for huggingface_hub.DatasetCard: records the text it is made from and what validate was called with."""
    made, kwargs, outcome = [], [], None

    def __init__(self, text):
        CardDouble.made.append(text)

    def validate(self, *args, **kw):
        CardDouble.kwargs.append((args, kw))
        if CardDouble.outcome is not None:
            raise CardDouble.outcome


@pytest.fixture
def card_double(monkeypatch):
    import huggingface_hub
    CardDouble.made, CardDouble.kwargs, CardDouble.outcome = [], [], None
    monkeypatch.setattr(huggingface_hub, "DatasetCard", CardDouble)
    return CardDouble


def test_the_client_passes_the_card_text_on_to_the_package_unchanged_and_gives_it_no_token(card_double):
    hub_client(FakeApi()).validate_card("the card text")
    assert card_double.made == ["the card text"]
    (args, kw), = card_double.kwargs
    assert "token" not in kw and STANDIN not in repr((args, kw))


def test_a_card_the_hub_refuses_is_the_commands_own_refusal_quoting_the_hubs_message(card_double):
    card_double.outcome = ValueError('"license" must be a license identifier from the Hub list')
    with pytest.raises(wr.ReleaseError, match="refused the card.*must be a license identifier") as e:
        hub_client(FakeApi()).validate_card("x")
    assert STANDIN not in str(e.value)


def test_a_validation_call_that_fails_is_a_refusal_too_and_never_shows_the_token(card_double):
    card_double.outcome = ConnectionError(f"cannot reach the host with {STANDIN}")
    with pytest.raises(wr.ReleaseError, match="could not be validated") as e:
        hub_client(FakeApi()).validate_card("x")
    assert STANDIN not in str(e.value)


# ---------------------------------------------------------------- readme: the card of a new repository and a rewrite

def host_files(hub, tag="v1", names=("a.sbworld", "b.sbworld"), at=None, commit=None):
    """Put release files on the stand-in host and return the old card's list entry for them. `at` is the time of the
    files' last commit: one text for every file, or a map from file name to text."""
    entry = {"commit": commit, "files": []}
    for n in names:
        data = f"bytes of {n}".encode()
        hub.versions[f"releases/{tag}/{n}"] = [{"data": data}]
        when = at.get(n) if isinstance(at, dict) else at
        if when:
            hub.times[f"releases/{tag}/{n}"] = when
        entry["files"].append({"name": n, "size": len(data), "sha256": sha256_of(data)})
    return {tag: entry}


def recorded(world, hub, tags_times, commit=C1):
    """Put release files on the stand-in host and write the record file and the card for them; returns the versions."""
    versions = []
    for tag, when in tags_times:
        entry = host_files(hub, tag)[tag]
        versions.append({"tag": tag, "published": when, "source_commit": commit, "files": entry["files"]})
    hub.versions[INDEX] = [{"data": wr.render_index(versions)}]
    hub.versions["README.md"] = [{"data": render(world, versions).encode("utf-8")}]
    return versions


def legacy_card(settings, listed):
    """A card in the form written before this change: tags, a title, one line, then the list."""
    lines = []
    for tag in sorted(listed):
        lines += [f"## {tag}", ""]
        lines += [f"- [{f['name']}]({wr.release_url(settings, tag, f['name'])}) ({f['size']:,} bytes, sha256 {f['sha256']})"
                  for f in listed[tag]["files"]] + [""]
    return ("---\ntags:\n- not-for-all-audiences\n---\n\n# The-World releases\n\nRelease files.\n\n"
            + "\n".join(lines))


def test_readme_on_a_new_repository_writes_the_full_card_in_one_commit_and_pictures_then_passes(world):
    hub = FakeHub(readme=None)
    text = run_readme(world, hub)
    assert hub.commits == [["README.md"]] and hub.newest("README.md") == text.encode("utf-8")
    assert text == render(world) and wr.readme_has_tag(text, MATURE) and wr.parse_readme(text) == {}
    assert hub.validated == [text]
    run_pictures(world, hub)        # the mature-tag check of pictures --apply passes against the new card


def test_readme_rewrites_a_card_of_the_new_form_after_a_change_of_the_card_block(world):
    hub = FakeHub(readme=None)
    run_readme(world, hub)
    write_settings(world, lambda s: s["card"].update(art_model="A different art model line."))
    text = run_readme(world, hub)
    assert len(hub.commits) == 2 and "A different art model line." in hub.newest("README.md").decode("utf-8")
    assert text == render(world)


def test_readme_leaves_a_card_that_is_already_current_alone(world):
    hub = FakeHub(readme=None)
    run_readme(world, hub)
    logged = []
    text = run_readme(world, hub, log=logged.append)
    assert len(hub.commits) == 1 and len(hub.validated) == 1 and text == render(world)
    assert any("already current" in str(m) for m in logged)


def test_readme_refuses_a_branch_that_moved_between_the_read_and_the_commit(world):
    class Moving(FakeHub):
        def validate_card(self, text):
            super().validate_card(text)
            self.versions["README.md"].append({"data": b"theirs"})     # another writer commits meanwhile
            self.commits.append(["README.md"])
    hub = Moving(readme=None)
    hub.versions["README.md"] = [{"data": b"first card"}]
    with pytest.raises(wr.ReleaseError, match="changed while this run was working.*again"):
        run_readme(world, hub)
    assert hub.newest("README.md") == b"theirs" and hub.mutations == 0


def test_readme_refuses_an_entry_with_no_file_and_writes_nothing(world):
    hub = FakeHub(readme="---\ntags: []\n---\n\n## v1\n\nSource commit: " + "a" * 40 + "\n")
    with pytest.raises(wr.ReleaseError, match="v1.*no file"):
        run_readme(world, hub)
    assert hub.mutations == 0 and hub.validated == []


@pytest.mark.parametrize("name,case,match", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_readme_apply_writes_nothing_for_each_refusal_of_the_card_source(world, name, case, match):
    apply_refusal_edits(world, case)
    hub = FakeHub(readme=None)
    with pytest.raises(wr.ReleaseError, match=match):
        run_readme(world, hub)
    assert hub.commits == [] and hub.mutations == 0 and hub.validated == []


def test_readme_refuses_before_it_uses_the_token(world):
    write_settings(world, lambda s: s["card"].pop("art_model"))

    class Counting(FakeHub):
        calls = 0

        def whoami(self):
            Counting.calls += 1
            return super().whoami()
    with pytest.raises(wr.ReleaseError, match="art_model"):
        run_readme(world, Counting(readme=None))
    assert Counting.calls == 0


def test_the_hub_validates_the_exact_text_readme_commits_before_it_commits(world):
    hub = FakeHub(readme=None)
    text = run_readme(world, hub)
    assert hub.validated == [text] and hub.events == ["validate", "commit"]


@pytest.mark.parametrize("existing", [False, True])
def test_a_card_the_hub_refuses_stops_readme_with_nothing_committed(world, existing):
    hub = FakeHub(readme=None)
    if existing:
        listed = host_files(hub, at=T_OLD1)
        hub.versions["README.md"] = [{"data": legacy_card(wr.load_settings(world), listed).encode("utf-8")}]
    hub.refuse_card = '"license" must be a license identifier'
    before = list(hub.commits)
    with pytest.raises(wr.ReleaseError, match="refused the card.*license identifier"):
        run_readme(world, hub, run=FakeGit(remote_tags={"v1": C1}))
    assert hub.commits == before and hub.mutations == 0


def test_the_dry_run_prints_the_card_commits_nothing_and_needs_no_token(world, capsys):
    hub = FakeHub(readme=None)
    text = wr.cmd_readme(world, apply=False, hub=hub, fetch=served(hub))
    out = capsys.readouterr().out
    assert hub.mutations == 0 and hub.validated == [] and text == render(world)
    assert "dry run" in out and "first card" in out and text in out
    assert wr.main(["readme", "--world", str(world)], environ={}, fetch=served(hub)) == 0


def test_the_dry_run_says_whether_it_would_rewrite_or_leave_the_card(world, capsys):
    hub = FakeHub(readme=None)
    versions = recorded(world, hub, [("v1", T_OLD1)])
    wr.cmd_readme(world, apply=False, hub=hub, fetch=served(hub))
    assert "already current" in capsys.readouterr().out
    write_settings(world, lambda s: s["card"].update(art_model="Another model line."))
    text = wr.cmd_readme(world, apply=False, hub=hub, fetch=served(hub))
    out = capsys.readouterr().out
    assert "rewrite" in out and "record file exists" in out and "Another model line." in text
    assert hub.mutations == 0 and hub.validated == [] and hub.newest(INDEX) == wr.render_index(versions)


def test_the_dry_run_refuses_a_wrong_card_source_and_an_unreadable_card(world):
    hub = FakeHub(readme=None)
    with pytest.raises(wr.ReleaseError, match="unreachable"):
        wr.cmd_readme(world, apply=False, hub=hub, fetch=lambda urls: {u: (None, "unreachable", b"") for u in urls})
    write_settings(world, lambda s: s["card"].pop("art_model"))
    with pytest.raises(wr.ReleaseError, match="art_model"):
        wr.cmd_readme(world, apply=False, hub=hub, fetch=served(hub))


# ---------------------------------------------------------------- publish writes the same card

def test_publish_writes_the_same_card_with_the_new_version_added(built):
    publish(built)
    versions = list(index_of(built.hub).values())
    assert readme_text(built) == render(built.world, versions) and [v["tag"] for v in versions] == ["v1"]


def test_publish_keeps_every_earlier_version_after_a_rewrite_of_the_card(built):
    publish(built)
    write_settings(built.world, lambda s: s["card"].update(art_model="Changed after the first release."))
    run_readme(built.world, built.hub)
    assert "Changed after the first release." in readme_text(built) and list(listed_tags(built.hub)) == ["v1"]
    git(built.world, "commit", "-q", "-am", "card block")
    recs2 = build_all(built.world, "v2")
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = recs2[0]["source_commit"]
    assert publish(built, "v2") == "published"
    listed = listed_tags(built.hub)
    assert sorted(listed) == ["v1", "v2"] and len(listed["v1"]["files"]) == len(listed["v2"]["files"]) == 4
    assert "Changed after the first release." in readme_text(built)


def test_publish_has_the_card_validated_before_its_first_upload(built):
    hub = built.hub
    first = len(hub.events)
    publish(built)
    events = hub.events[first:]
    assert events == ["validate"] + ["commit"] * 4 + ["validate", "commit"]    # check, four files, check, card
    assert hub.validated[0] == hub.validated[1] and hub.validated[0].count("_v1.sbworld](") == 4


def test_a_card_the_hub_refuses_stops_publish_before_any_upload(built):
    built.hub.refuse_card = "no such licence"
    refuse(built, "refused the card.*no such licence")


@pytest.mark.parametrize("name,edit", [
    ("art_model missing", lambda s: s["card"].pop("art_model")),
    ("a versions entry missing", lambda s: s["card"]["versions"].pop("gemini")),
    ("an unknown key", lambda s: s["card"].update(licence={"id": "mit"})),
])
def test_publish_refuses_a_wrong_card_block_before_it_reads_a_record_or_uploads(built, name, edit):
    write_settings(built.world, edit)
    refuse(built, "card")


def test_publish_goes_on_with_a_warning_when_a_version_differs(built):
    logged = []
    assert wr.publish_release(built.world, "v1", built.hub, built.git, fetch=served(built.hub), log=logged.append,
                              minutes=0, every=1, sleep=lambda n: None) == "published"
    assert any("warning" in str(m) and "settingSummary" in str(m) for m in logged)


def test_an_optional_card_part_that_is_absent_does_not_stop_publish(built):
    write_settings(built.world, lambda s: s["card"].update(art_model="x") or [s["card"].pop(k) for k in
                                                                              ("description", "attributions", "license")])
    assert publish(built) == "published" and "A longer description" not in readme_text(built)


def test_a_null_versions_is_refused_on_a_one_version_world_too(world):
    def edit(s):
        s["contents"] = {"club": s["contents"]["club"]}
        s["card"] = {"art_model": "x", "versions": None}
    write_settings(world, edit)
    with pytest.raises(wr.ReleaseError, match="versions"):
        card_of(world)
    hub = FakeHub(readme=None)
    with pytest.raises(wr.ReleaseError, match="versions"):
        run_readme(world, hub)
    assert hub.commits == [] and hub.mutations == 0


def test_a_world_file_that_is_not_an_object_is_the_commands_own_refusal(world):
    (world / "club" / "world.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="club/world.json"):
        card_of(world)


# ================================================================ the record file and the newest-only card



def ver(tag="v1", published="2026-12-08T17:42:10Z", commit=C1, files=None):
    files = files if files is not None else [
        {"name": f"My-World_club_linked_{tag}.sbworld", "size": 50000, "sha256": "ab" * 32},
        {"name": f"My-World_club_packed_{tag}.sbworld", "size": 31400000, "sha256": "cd" * 32}]
    return {"tag": tag, "published": published, "source_commit": commit, "files": files}


@pytest.mark.parametrize("size,text", [(31_400_000, "31.40 MB"), (50_000, "0.05 MB"), (5_000, "0.01 MB"),
                                       (4_999, "0.00 MB"), (1_234_567_890, "1234.57 MB"), (0, "0.00 MB")])
def test_a_size_is_written_in_decimal_megabytes_with_two_places_rounded_half_up(size, text):
    assert wr.format_mb(size) == text


def test_the_record_file_has_one_fixed_form():
    sample = [ver("v1", "2026-12-08T17:42:10Z"), ver("v2", "2026-12-09T08:00:00Z", C2)]
    expected = (
        '{\n  "format": 1,\n  "versions": [\n    {\n      "tag": "v1",\n      "published": "2026-12-08T17:42:10Z",\n'
        f'      "source_commit": "{C1}",\n      "files": [\n        {{\n          "name": "My-World_club_linked_v1.sbworld",\n'
        '          "size": 50000,\n          "sha256": "' + "ab" * 32 + '"\n        },\n        {\n'
        '          "name": "My-World_club_packed_v1.sbworld",\n          "size": 31400000,\n          "sha256": "'
        + "cd" * 32 + '"\n        }\n      ]\n    },\n    {\n      "tag": "v2",\n      "published": "2026-12-09T08:00:00Z",\n'
        f'      "source_commit": "{C2}",\n      "files": [\n        {{\n          "name": "My-World_club_linked_v2.sbworld",\n'
        '          "size": 50000,\n          "sha256": "' + "ab" * 32 + '"\n        },\n        {\n'
        '          "name": "My-World_club_packed_v2.sbworld",\n          "size": 31400000,\n          "sha256": "'
        + "cd" * 32 + '"\n        }\n      ]\n    }\n  ]\n}\n')
    assert wr.render_index(sample).decode("utf-8") == expected


def test_the_same_versions_in_another_order_give_the_same_bytes_and_read_back_in_the_fixed_order():
    a, b = ver("v1", "2026-12-08T17:42:10Z"), ver("v2", "2026-12-09T08:00:00Z", C2)
    shuffled_b = {**b, "files": list(reversed(b["files"]))}
    assert wr.render_index([b, a]) == wr.render_index([a, shuffled_b]) == wr.render_index([a, b])
    assert wr.parse_index(wr.render_index([b, a])) == [a, b]
    assert wr.INDEX_NAME == "index.json" and wr.index_path(settings_dict()) == "releases/index.json"


def _drop(path):
    def edit(root):
        node = root
        for key in path[:-1]:
            node = node[key]
        node.pop(path[-1])
    return edit


def _set(path, value):
    def edit(root):
        node = root
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    return edit


def _two_versions(root):
    root["versions"].append(json.loads(json.dumps(root["versions"][0])))
    root["versions"][1]["tag"] = "v2"
    root["versions"][1]["published"] = "2026-12-09T08:00:00Z"


def _good_root():
    return json.loads(wr.render_index([ver()]))


INDEX_REFUSALS = [
    ("not json", None, "not JSON"),
    ("root is a list", lambda r: [r], "object"),
    ("root key missing", _drop(["format"]), "format"),
    ("root key unknown", _set(["extra"], 1), "extra"),
    ("version key missing", _drop(["versions", 0, "source_commit"]), "source_commit"),
    ("version key unknown", _set(["versions", 0, "extra"], 1), "extra"),
    ("file key missing", _drop(["versions", 0, "files", 0, "size"]), "size"),
    ("file key unknown", _set(["versions", 0, "files", 0, "extra"], 1), "extra"),
    ("format is 2", _set(["format"], 2), "format"),
    ("format is true", _set(["format"], True), "format"),
    ("versions is not a list", _set(["versions"], {}), "versions"),
    ("two versions with one tag", lambda r: (_two_versions(r), _set(["versions", 1, "tag"], "v1")(r)), "v1"),
    ("the tag index.json", _set(["versions", 0, "tag"], "index.json"), "index.json"),
    ("a tag of the wrong form", _set(["versions", 0, "tag"], "a/b"), "tag"),
    ("publish time in another form", _set(["versions", 0, "published"], "2026-12-08 17:42:10"), "published"),
    ("publish time that is no date", _set(["versions", 0, "published"], "2026-13-40T99:00:00Z"), "published"),
    ("two versions with one publish time",
     lambda r: (_two_versions(r), _set(["versions", 1, "published"], "2026-12-08T17:42:10Z")(r)), "published"),
    ("source commit too short", _set(["versions", 0, "source_commit"], "ab12"), "source_commit"),
    ("source commit in capitals", _set(["versions", 0, "source_commit"], "9A" * 20), "source_commit"),
    ("empty files", _set(["versions", 0, "files"], []), "files"),
    ("a file name used twice",
     lambda r: _set(["versions", 0, "files", 1, "name"], r["versions"][0]["files"][0]["name"])(r), "name"),
    ("a file name with a folder", _set(["versions", 0, "files", 0, "name"], "a/b.sbworld"), "name"),
    ("a negative size", _set(["versions", 0, "files", 0, "size"], -1), "size"),
    ("a fractional size", _set(["versions", 0, "files", 0, "size"], 1.5), "size"),
    ("a truth value for a size", _set(["versions", 0, "files", 0, "size"], True), "size"),
    ("a SHA-256 of the wrong form", _set(["versions", 0, "files", 0, "sha256"], "AB" * 32), "sha256"),
    ("a short SHA-256", _set(["versions", 0, "files", 0, "sha256"], "ab" * 31), "sha256"),
]


@pytest.mark.parametrize("name,edit,match", INDEX_REFUSALS, ids=[r[0] for r in INDEX_REFUSALS])
def test_a_record_file_that_breaks_a_rule_is_refused_naming_the_fault(name, edit, match):
    if edit is None:
        data = b"{not json"
    else:
        root = _good_root()
        replaced = edit(root)
        data = json.dumps(replaced if isinstance(replaced, list) else root).encode("utf-8")
    with pytest.raises(wr.ReleaseError, match=match):
        wr.parse_index(data)


def test_the_newest_version_is_the_one_with_the_latest_publish_time():
    a, b = ver("v2", "2026-12-08T17:42:10Z"), ver("v1", "2026-12-09T00:00:00Z", C2)
    assert wr.newest_version([a, b]) == b and wr.newest_version([b, a]) == b and wr.newest_version([]) is None


def render_new(world, versions=None):
    card, _w = card_of(world)
    return wr.render_readme(wr.load_settings(world), card, versions or [])


def test_the_card_shows_only_the_newest_release_with_dates_links_and_decimal_megabytes(world):
    older = ver("v2", "2026-12-07T09:00:00Z", C2)      # the lower publish time has the higher tag and stands first
    newest = ver("v1", "2026-12-08T23:59:59Z")
    text = render_new(world, [older, newest])
    section = text.split("## Newest release\n", 1)[1]
    assert text.rstrip().endswith(section.rstrip()) and "## Published versions" not in text
    assert [ln for ln in text.split("\n") if ln.startswith("Published ")] == ["Published 2026-12-08"]
    lines = [ln for ln in section.split("\n") if ln]
    assert lines == [
        "Published 2026-12-08",
        f"- [My-World_club_linked_v1.sbworld]({RESOLVE}releases/v1/My-World_club_linked_v1.sbworld) (0.05 MB)",
        f"- [My-World_club_packed_v1.sbworld]({RESOLVE}releases/v1/My-World_club_packed_v1.sbworld) (31.40 MB)"]
    visible = re.sub(r"\]\([^)]*\)", "](...)", section)
    assert visible.replace("My-World_club_linked_v1.sbworld", "").replace("My-World_club_packed_v1.sbworld", "")\
        .count("v1") == 0
    for banned in ("bytes", "sha256", "Source commit", C1, C2, "ab" * 32, "v2"):
        assert banned not in visible
    assert not re.search(r"\b[0-9a-f]{40}\b|\b[0-9a-f]{64}\b", visible)
    assert "My-World_club_linked_v2" not in text and "My-World_club_packed_v2" not in text


def test_the_files_of_the_newest_release_are_in_name_order(world):
    files = [{"name": "z.sbworld", "size": 1, "sha256": "ab" * 32}, {"name": "a.sbworld", "size": 2, "sha256": "ab" * 32}]
    text = render_new(world, [ver(files=files)])
    assert text.index("[a.sbworld]") < text.index("[z.sbworld]")


def test_with_no_version_the_card_says_none_is_published_yet(world):
    text = render_new(world, [])
    assert text.rstrip().endswith("## Newest release\n\nNo version is published yet.")


def test_the_download_text_no_longer_names_a_list_of_published_versions(world):
    text = render_new(world, [ver()])
    assert "Download one `.sbworld` file of the newest release below." in text
    assert "list of published versions" not in text and "Published versions" not in text
    assert "list of published versions" not in wr.INSTALL_TEXT


@pytest.mark.parametrize("versions", [[], [ver()]])
def test_a_card_in_the_new_form_is_read_as_empty_by_both_readers(world, versions):
    text = render_new(world, versions)
    assert wr.parse_readme(text) == {} and old_reader(text) == {}


def test_the_client_reads_last_commit_times_in_batches_of_fifty_and_combines_the_answers():
    class TimedApi(FakeApi):
        def _repo_file(self, path):
            from huggingface_hub.hf_api import RepoFile
            data, sha, when = self.files[path]
            return RepoFile(path=path, size=len(data), oid="b" * 40, lfs=None,
                            lastCommit={"id": "c" * 40, "title": "t", "date": when})
    paths = [f"releases/v1/f{i:03d}.sbworld" for i in range(120)]
    api = TimedApi({p: (b"x", None, f"2026-12-0{1 + i % 8}T10:20:30.000Z") for i, p in enumerate(paths)})
    got = hub_client(api).last_commit_times(paths)
    assert len(got) == 120
    assert got[paths[0]] == "2026-12-01T10:20:30Z" and got[paths[7]] == "2026-12-08T10:20:30Z"
    calls = [kw for name, kw in api.calls if name == "get_paths_info"]
    assert [len(c["paths"]) for c in calls] == [50, 50, 20]
    assert all(c["expand"] is True and c["repo_type"] == "dataset" and c["revision"] == "main"
               and c["token"] == STANDIN and c["repo_id"] == REPO for c in calls)


def test_a_missing_path_is_left_out_of_the_last_commit_times():
    class TimedApi(FakeApi):
        def _repo_file(self, path):
            from huggingface_hub.hf_api import RepoFile
            return RepoFile(path=path, size=1, oid="b" * 40, lfs=None,
                            lastCommit={"id": "c" * 40, "title": "t", "date": "2026-12-08T10:00:00.000Z"})
    got = hub_client(TimedApi({"a": (b"x", None)})).last_commit_times(["a", "missing"])
    assert got == {"a": "2026-12-08T10:00:00Z"}


def test_a_time_with_an_offset_is_given_in_utc():
    import datetime as dt

    class OffsetApi(FakeApi):
        def _repo_file(self, path):
            from huggingface_hub.hf_api import RepoFile
            item = RepoFile(path=path, size=1, oid="b" * 40, lfs=None)
            item.last_commit = SimpleNamespace(date=dt.datetime(2026, 12, 8, 23, 30, tzinfo=dt.timezone(dt.timedelta(hours=2))))
            return item
    assert hub_client(OffsetApi({"a": (b"x", None)})).last_commit_times(["a"]) == {"a": "2026-12-08T21:30:00Z"}


def test_a_client_made_for_reading_with_no_login_passes_the_token_false_on_every_call():
    api = FakeApi({"a": (b"x", None)})
    anon = REAL_ANONYMOUS_HUB(settings_dict())
    assert anon.repository == REPO and anon.branch == "main" and anon._token is False
    c = wr.HubClient(False, REPO, "main", api=api)
    api.files["a"] = (b"x", None, "2026-12-01T00:00:00.000Z")
    c.file_info(["a"]); c.list_files("pictures/"); c.read("a"); c.last_commit_times(["a"])
    assert all(kw.get("token") is False for _, kw in api.calls) and len(api.calls) == 4


# ================================================================ publish: the record file and the card in one commit

class HookHub(FakeHub):
    """A stand-in whose branch another writer changes at chosen moments: `hooks` maps the number of a head_revision
    call to a function that is run just before that call answers; `move_at` makes another writer commit just before
    the card is validated for the n-th time (after this run's reads)."""
    hooks, move_at, head_calls = None, None, 0

    def head_revision(self):
        self.head_calls += 1
        hook = (self.hooks or {}).get(self.head_calls)
        if hook:
            hook(self)
        return super().head_revision()

    def validate_card(self, text):
        super().validate_card(text)
        if len(self.validated) == self.move_at:
            FakeHub.commit(self, [("another-writer.txt", b"theirs")], "another writer")


class LyingHub(FakeHub):
    """After the guarded commit, serves other bytes for the path in `lie`."""
    lie, armed = None, False

    def commit(self, files, message, parent_commit=None):
        super().commit(files, message, parent_commit)
        if parent_commit is not None and any(p == self.lie for p, _ in files):
            self.armed = True

    def read(self, path):
        return b"other bytes" if self.armed and path == self.lie else super().read(path)


def test_a_first_publish_ends_with_one_commit_of_the_record_file_and_the_card(built):
    hub, first = built.hub, len(built.hub.events)
    local = folder_state(built)
    assert publish(built, clock=clock_of(T0)) == "published"
    files = sorted(r["file"] for r in built.recs)
    assert folder_names(hub) == [f"releases/v1/{f}" for f in files]
    assert [len(c) for c in hub.commits[1:]] == [1, 1, 1, 1, 2]       # after the pictures: four files, then both
    assert sorted(hub.commits[-1]) == sorted([INDEX, "README.md"])
    entry = index_of(hub)["v1"]
    assert entry == {"tag": "v1", "published": T0, "source_commit": built.commit,
                     "files": [{"name": r["file"], "size": r["size"], "sha256": r["sha256"]}
                               for r in sorted(built.recs, key=lambda r: r["file"])]}
    assert hub.newest(INDEX) == wr.render_index([entry]) and readme_text(built) == render(built.world, [entry])
    assert "Published 2026-12-08" in readme_text(built) and wr.readme_has_tag(readme_text(built), MATURE)
    for r in built.recs:
        assert hub.newest(f"releases/v1/{r['file']}") == local[r["file"]]
    assert hub.events[first:] == ["validate"] + ["commit"] * 4 + ["validate", "commit"]
    assert hub.validated[0] == hub.validated[1] == readme_text(built)       # the exact text, before and at the commit
    assert str(built.world) not in readme_text(built)


def test_the_card_that_is_committed_was_validated_even_when_the_clock_crosses_utc_midnight_between_its_reads(built):
    times = iter([clock_of("2026-12-08T23:59:59Z")(), clock_of("2026-12-09T00:00:01Z")()])
    assert publish(built, clock=lambda: next(times)) == "published"
    assert "Published 2026-12-09" in readme_text(built) and "Published 2026-12-08" in built.hub.validated[0]
    assert built.hub.validated[-1] == readme_text(built)          # the exact committed text, validated before its commit
    assert built.hub.events[-2:] == ["validate", "commit"]


def test_a_second_version_adds_to_the_record_file_and_the_card_shows_only_it(built):
    publish(built)
    first = index_of(built.hub)["v1"]
    recs2 = build_all(built.world, "v2")
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = recs2[0]["source_commit"]
    assert publish(built, "v2") == "published"
    index = index_of(built.hub)
    assert sorted(index) == ["v1", "v2"] and index["v1"] == first and index["v2"]["published"] > first["published"]
    page = readme_text(built)
    assert "_v2.sbworld" in page and "_v1.sbworld" not in page
    assert len(folder_names(built.hub, "v1")) == len(folder_names(built.hub, "v2")) == 4
    assert all(len(built.hub.versions[n]) == 1 for n in folder_names(built.hub, "v1"))   # the first files stand


def test_publish_refuses_when_the_branch_moved_and_overwrites_nothing(built):
    built.hub.__class__ = HookHub
    built.hub.move_at = 2           # the second validation is the one before the commit of the record file and card
    refuse(built, "changed while this run was working.*run the same command again", writes=True)
    assert built.hub.newest("another-writer.txt") == b"theirs" and INDEX not in built.hub.versions
    assert "Published" not in readme_text(built).replace("## Published versions", "")


@pytest.mark.parametrize("path", [INDEX, "README.md"])
def test_a_stand_in_that_serves_other_bytes_after_the_commit_makes_publish_refuse_with_the_folder_whole(built, path):
    built.hub.__class__ = LyingHub
    built.hub.lie = path
    refuse(built, "read back", writes=True)


def test_a_clock_not_later_than_the_newest_recorded_time_is_refused_after_the_uploads_and_a_later_clock_finishes(built):
    publish(built, clock=clock_of(T0))
    recs2 = build_all(built.world, "v2")
    built.git.remote_tags["v2"] = built.git.local_tags["v2"] = recs2[0]["source_commit"]
    index_bytes, hub = built.hub.newest(INDEX), built.hub
    for bad in (T0, at(T0, -5)):
        with pytest.raises(wr.ReleaseError, match=rf"{T0}.*clock|clock.*{T0}") as e:
            publish(built, "v2", clock=clock_of(bad))
        assert hub.newest(INDEX) == index_bytes and "v2" not in index_of(hub)
        assert len(folder_names(hub, "v2")) == 4 and (built.world / "exports/releases/v2").is_dir()
        assert STANDIN not in str(e.value)
    uploads = len(hub.uploads)
    assert publish(built, "v2", clock=clock_of(at(T0, 1))) == "published"
    assert hub.uploads[uploads:] == [INDEX, "README.md"] or sorted(hub.uploads[uploads:]) == sorted([INDEX, "README.md"])
    assert all(len(hub.versions[n]) == 1 for n in folder_names(hub, "v2"))


def test_a_release_file_replaced_before_the_revision_read_is_refused_and_never_recorded(built):
    name = f"releases/v1/{built.recs[0]['file']}"
    built.hub.__class__ = HookHub
    built.hub.hooks = {2: lambda h: FakeHub.commit(h, [(name, b"replaced meanwhile")], "replace")}
    with pytest.raises(wr.ReleaseError, match="differs"):
        publish(built)
    assert INDEX not in built.hub.versions and built.hub.commits[-1] == [name]      # nothing committed after it
    assert folder_state(built) == folder_state_of(built.snapshot)


def other_run_records(bt, **change):
    """What another run of the same publish writes between this run's first read and its revision read."""
    entry = {"tag": "v1", "published": "2026-12-08T16:00:00Z", "source_commit": bt.commit,
             "files": [{"name": r["file"], "size": r["size"], "sha256": r["sha256"]}
                       for r in sorted(bt.recs, key=lambda r: r["file"])]}
    entry.update(change)

    def hook(h):
        FakeHub.commit(h, [(INDEX, wr.render_index([entry])), ("README.md", render(bt.world, [entry]).encode("utf-8"))],
                       "another run lists v1")
    return entry, hook


def test_the_same_version_published_meanwhile_is_reported_as_already_published_and_adds_nothing(built):
    entry, hook = other_run_records(built)
    built.hub.__class__ = HookHub
    built.hub.hooks = {2: hook}
    mine = "2026-12-08T17:42:10Z"
    assert publish(built, clock=clock_of(mine)) == "already done"
    assert index_of(built.hub) == {"v1": entry} and mine not in built.hub.newest(INDEX).decode("utf-8")
    assert built.hub.commits[-1] == [INDEX, "README.md"] and built.hub.commits.count([INDEX, "README.md"]) == 1
    assert not (built.world / "exports/releases/v1").exists()
    assert len([c for c in built.git.calls if c[:2] == ["git", "ls-remote"]]) >= 2      # the remote tag was checked again


@pytest.mark.parametrize("change", [{"source_commit": "7" * 40}, {"files": "one file differs"}])
def test_a_version_published_meanwhile_with_other_figures_is_refused_with_the_folder_whole(built, change):
    if change.get("files"):
        entry, _ = other_run_records(built)
        files = [dict(f) for f in entry["files"]]
        files[0]["size"] += 1
        change = {"files": files}
    _entry, hook = other_run_records(built, **change)
    built.hub.__class__ = HookHub
    built.hub.hooks = {2: hook}
    with pytest.raises(wr.ReleaseError):
        publish(built, clock=clock_of(T0))
    assert built.hub.commits[-1] == [INDEX, "README.md"] and built.hub.commits.count([INDEX, "README.md"]) == 1
    assert folder_state(built) == folder_state_of(built.snapshot)


@pytest.mark.parametrize("with_folder", [True, False])
def test_a_second_publish_of_a_recorded_tag_uploads_and_commits_nothing(built, with_folder):
    publish(built)
    if with_folder:
        restore_folder(built)
    commits, uploads = len(built.hub.commits), len(built.hub.uploads)
    assert publish(built) == "already done"
    assert len(built.hub.commits) == commits and len(built.hub.uploads) == uploads
    assert not (built.world / "exports/releases/v1").exists()


@pytest.mark.parametrize("with_folder", [True, False])
@pytest.mark.parametrize("damage", ["differs", "missing", "extra"])
def test_a_second_publish_of_a_recorded_tag_refuses_a_host_file_that_differs_is_missing_or_is_extra(built, damage, with_folder):
    publish(built)
    if with_folder:
        restore_folder(built)
    name = f"releases/v1/{built.recs[0]['file']}"
    if damage == "differs":
        built.hub.versions[name].append({"data": b"replaced"})
    elif damage == "missing":
        del built.hub.versions[name]
    else:
        built.hub.versions["releases/v1/stray.txt"] = [{"data": b"x"}]
    commits = len(built.hub.commits)
    with pytest.raises(wr.ReleaseError):
        publish(built)
    assert len(built.hub.commits) == commits
    if with_folder:
        assert folder_state(built) == folder_state_of(built.snapshot)


@pytest.mark.parametrize("with_folder", [True, False])
@pytest.mark.parametrize("remote", [{}, {"v1": "e" * 40}])
def test_a_second_publish_of_a_recorded_tag_refuses_a_remote_tag_that_is_missing_or_at_another_commit(built, remote, with_folder):
    publish(built)
    if with_folder:
        restore_folder(built)
    built.git.remote_tags = dict(remote)
    with pytest.raises(wr.ReleaseError, match="tag"):
        publish(built)
    if with_folder:
        assert folder_state(built) == folder_state_of(built.snapshot)


def test_a_second_publish_with_the_folder_refuses_build_records_that_differ_from_the_record_file(built):
    publish(built)
    restore_folder(built)
    rec_file = next((built.world / "exports/releases/v1").glob("*.record.json"))
    data = json.loads(rec_file.read_text(encoding="utf-8"))
    data["sha256"] = "0" * 64
    rec_file.write_text(json.dumps(data), encoding="utf-8")
    before = folder_state(built)
    with pytest.raises(wr.ReleaseError):
        publish(built)
    assert folder_state(built) == before


def test_a_tag_neither_built_nor_recorded_is_refused(built):
    with pytest.raises(wr.ReleaseError, match="no release records.*record file"):
        publish(built, "v9")


def test_the_tag_index_json_is_refused_by_build_tag_source_and_publish_before_anything_is_read_or_written(built):
    commits, git_calls = len(built.hub.commits), FakeGit()
    with pytest.raises(wr.ReleaseError, match="index.json"):
        wr.build_release(built.world, "club", "linked", "index.json")
    assert not (built.world / "exports/releases/index.json").exists()
    with pytest.raises(wr.ReleaseError, match="index.json"):
        wr.tag_source(built.world, "index.json", git_calls, log=lambda *_: None)
    assert git_calls.calls == []
    with pytest.raises(wr.ReleaseError, match="index.json"):
        publish(built, "index.json")
    assert len(built.hub.commits) == commits and built.hub.listed == [] and built.git.calls == []


# ---------------------------------------------------------------- the record file is the only source of the published versions

def test_with_a_record_file_the_card_is_never_read_for_versions_by_readme_or_publish(built):
    publish(built)
    hub = built.hub
    other = host_files(hub, "v7", at="2026-10-01T10:00:00Z", commit=C2)
    hub.versions["README.md"].append({"data": old_render(built.world, other).encode("utf-8")})   # an old card lists v7
    commits = len(hub.commits)
    assert publish(built) == "already done" and len(hub.commits) == commits and hub.time_calls == []
    text = run_readme(built.world, hub)
    assert hub.time_calls == [] and "_v1.sbworld" in text and "v7" not in text and "_v7" not in readme_text(built)
    assert sorted(index_of(hub)) == ["v1"] and hub.commits[-1] == ["README.md"]


def test_a_record_file_that_breaks_its_form_stops_readme_and_publish_and_the_card_is_not_used(built):
    hub = built.hub
    hub.versions[INDEX] = [{"data": b'{"format": 1}'}]
    other = host_files(hub, "v7", at="2026-10-01T10:00:00Z", commit=C2)
    hub.versions["README.md"].append({"data": old_render(built.world, other).encode("utf-8")})
    commits = len(hub.commits)
    with pytest.raises(wr.ReleaseError, match="record file"):
        run_readme(built.world, hub)
    with pytest.raises(wr.ReleaseError, match="record file"):
        publish(built)
    assert len(hub.commits) == commits and folder_state(built) == folder_state_of(built.snapshot)


# ---------------------------------------------------------------- readme --apply with recorded versions

@pytest.mark.parametrize("damage", ["differs", "missing", "extra"])
def test_readme_apply_checks_the_files_of_the_newest_version_only(world, damage):
    hub = FakeHub(readme=None)
    recorded(world, hub, [("v1", "2026-10-01T10:00:00Z"), ("v2", "2026-10-02T10:00:00Z")])
    write_settings(world, lambda s: s["card"].update(art_model="A different art model line."))
    index_bytes = hub.newest(INDEX)
    older = {"differs": lambda: hub.versions["releases/v1/a.sbworld"].append({"data": b"x"}),
             "missing": lambda: hub.versions.pop("releases/v1/b.sbworld"),
             "extra": lambda: hub.versions.update({"releases/v1/stray.txt": [{"data": b"x"}]})}[damage]
    older()
    text = run_readme(world, hub)
    assert hub.listed == ["releases/v2/"] and hub.commits == [["README.md"]]       # the older version is not looked at
    assert hub.newest(INDEX) == index_bytes and "A different art model line." in text and "_v1" not in text
    # the same damage to the newest version is refused with nothing committed
    hub2 = FakeHub(readme=None)
    recorded(world, hub2, [("v1", "2026-10-01T10:00:00Z"), ("v2", "2026-10-02T10:00:00Z")])
    {"differs": lambda: hub2.versions["releases/v2/a.sbworld"].append({"data": b"x"}),
     "missing": lambda: hub2.versions.pop("releases/v2/b.sbworld"),
     "extra": lambda: hub2.versions.update({"releases/v2/stray.txt": [{"data": b"x"}]})}[damage]()
    with pytest.raises(wr.ReleaseError, match="a.sbworld|b.sbworld|stray"):
        run_readme(world, hub2)
    assert hub2.commits == [] and hub2.mutations == 0


def test_readme_apply_leaves_a_current_card_and_record_file_alone_with_no_validation(world):
    hub = FakeHub(readme=None)
    recorded(world, hub, [("v1", "2026-10-01T10:00:00Z")])
    logged = []
    run_readme(world, hub, log=logged.append)
    assert hub.commits == [] and hub.validated == [] and any("already current" in str(m) for m in logged)


def test_readme_apply_refuses_when_the_branch_moved_before_the_commit_of_the_card(world):
    hub = FakeHub(readme=None)
    recorded(world, hub, [("v1", "2026-10-01T10:00:00Z")])
    write_settings(world, lambda s: s["card"].update(art_model="Another model line."))
    hub.__class__ = HookHub
    hub.move_at = 1
    with pytest.raises(wr.ReleaseError, match="changed while this run was working.*run the same command again"):
        run_readme(world, hub)
    assert hub.newest("another-writer.txt") == b"theirs" and "Another model line." not in hub.newest("README.md").decode()


# ---------------------------------------------------------------- the move of an old list

T_OLD1, T_OLD2, T_OLD3 = "2026-10-01T10:00:00Z", "2026-10-02T11:30:00Z", "2026-10-03T12:00:00Z"


def old_host(world, hub, form="full", **kw):
    """The host as an old command left it: files of two versions, a card that lists them, no record file. v1 lists no
    source commit; v2 lists one. The latest last commit of v1 is T_OLD2 and of v2 T_OLD3."""
    listed = host_files(hub, "v1", at={"a.sbworld": T_OLD1, "b.sbworld": T_OLD2}, commit=None)
    listed.update(host_files(hub, "v2", at=T_OLD3, commit=C2))
    text = old_render(world, listed) if form == "full" else legacy_card(wr.load_settings(world), listed)
    hub.versions["README.md"] = [{"data": text.encode("utf-8")}]
    return listed


@pytest.mark.parametrize("form", ["full", "legacy"])
def test_readme_apply_moves_an_old_list_into_the_record_file_in_one_commit(world, form):
    hub = FakeHub(readme=None)
    listed = old_host(world, hub, form)
    # the card of the legacy form lists no source commit at all, so v2's commit then comes from the remote tag too
    git_stand_in = FakeGit(remote_tags={"v1": C1, "v2": "f" * 40 if form == "full" else C2})
    text = run_readme(world, hub, run=git_stand_in)
    assert len(hub.commits) == 1 and sorted(hub.commits[0]) == sorted([INDEX, "README.md"])
    index = index_of(hub)
    assert sorted(index) == ["v1", "v2"] and [v["published"] for v in wr.parse_index(hub.newest(INDEX))] == [T_OLD2, T_OLD3]
    assert index["v1"]["source_commit"] == C1                  # none listed: the remote tag's commit
    assert index["v2"]["source_commit"] == C2                  # listed (full form): kept, the remote tag is not used
    assert index["v1"]["files"] == [{"name": f["name"], "size": f["size"], "sha256": f["sha256"]} for f in listed["v1"]["files"]]
    assert hub.newest("README.md") == text.encode("utf-8") == render(world, list(index.values())).encode("utf-8")
    assert "Published 2026-10-03" in text and "_v1" not in text and wr.parse_readme(text) == {} and old_reader(text) == {}
    assert hub.validated == [text]


def test_a_move_takes_each_publish_time_from_the_latest_last_commit_of_the_versions_files(world):
    hub = FakeHub(readme=None)
    old_host(world, hub)
    hub.times["releases/v1/a.sbworld"] = "2026-10-04T00:00:00Z"        # a replaced file: the latest commit of v1
    run_readme(world, hub, run=FakeGit(remote_tags={"v1": C1}))
    assert index_of(hub)["v1"]["published"] == "2026-10-04T00:00:00Z"


@pytest.mark.parametrize("name,spoil", [
    ("a version with no source commit and no remote tag", lambda w, h: None),
    ("a version that lists no file", lambda w, h: h.versions.update({"README.md": [{"data": (
        old_render(w, {"v1": {"commit": C1, "files": []}})).encode("utf-8")}]})),
    ("a listed file that is not on the host", lambda w, h: h.versions.pop("releases/v1/a.sbworld")),
    ("two versions with one publish time", lambda w, h: h.times.update({"releases/v1/b.sbworld": T_OLD3})),
])
def test_a_move_that_must_refuse_writes_nothing(world, name, spoil):
    hub = FakeHub(readme=None)
    old_host(world, hub)
    spoil(world, hub)
    remote = {"v1": C1} if name != "a version with no source commit and no remote tag" else {}
    with pytest.raises(wr.ReleaseError):
        run_readme(world, hub, run=FakeGit(remote_tags=remote))
    assert hub.commits == [] and hub.mutations == 0 and INDEX not in hub.versions


@pytest.mark.parametrize("damage", ["differs", "missing"])
def test_a_move_then_checks_the_files_of_the_newest_version_and_refuses_a_difference(world, damage):
    hub = FakeHub(readme=None)
    old_host(world, hub)
    if damage == "differs":
        hub.versions["releases/v2/a.sbworld"].append({"data": b"replaced"})
    else:
        del hub.versions["releases/v2/b.sbworld"]
    with pytest.raises(wr.ReleaseError, match="a.sbworld|b.sbworld"):
        run_readme(world, hub, run=FakeGit(remote_tags={"v1": C1}))
    assert hub.commits == [] and INDEX not in hub.versions


def test_a_move_refuses_the_tag_index_json(world):
    hub = FakeHub(readme=None)
    listed = host_files(hub, "index.json", at=T_OLD1, commit=C1)
    hub.versions["README.md"] = [{"data": old_render(world, listed).encode("utf-8")}]
    with pytest.raises(wr.ReleaseError, match="index.json"):
        run_readme(world, hub)
    assert hub.commits == []


def test_a_move_of_a_version_with_fifty_one_files_takes_the_time_of_the_last_file_in_name_order(world):
    names = [f"f{i:02d}.sbworld" for i in range(51)]
    stamps = {f"releases/v1/{n}": (b"x", None, "2026-10-01T10:00:00.000Z") for n in names}
    stamps["releases/v1/f50.sbworld"] = (b"x", None, "2026-10-05T10:00:00.000Z")
    api = FakeApi(stamps)
    listed = {"v1": {"commit": C1, "files": [{"name": n, "size": 1, "sha256": "ab" * 32} for n in names]}}
    versions = wr.move_old_list(world, wr.load_settings(world), listed, hub_client(api), FakeGit())
    assert [v["published"] for v in versions] == ["2026-10-05T10:00:00Z"]
    assert [len(kw["paths"]) for name, kw in api.calls if name == "get_paths_info"] == [50, 1]


def test_publish_of_a_new_tag_on_a_world_with_an_old_list_moves_the_list_in_the_same_commit(built):
    hub = built.hub
    listed = host_files(hub, "v0", at=T_OLD1, commit=None)
    hub.versions["README.md"].append({"data": old_render(built.world, listed).encode("utf-8")})
    built.git.remote_tags["v0"] = C2
    assert publish(built) == "published"
    assert sorted(hub.commits[-1]) == sorted([INDEX, "README.md"])
    index = index_of(hub)
    assert sorted(index) == ["v0", "v1"] and index["v0"]["published"] == T_OLD1 and index["v0"]["source_commit"] == C2
    assert index["v1"]["published"] > T_OLD1 and "_v1.sbworld" in readme_text(built) and "v0" not in readme_text(built)


@pytest.mark.parametrize("with_folder", [True, False])
def test_publish_of_a_tag_the_old_list_holds_writes_the_record_file_and_the_card_in_one_commit(built, with_folder):
    hub = built.hub
    for r in built.recs:
        hub.versions[f"releases/v1/{r['file']}"] = [{"data": (built.snapshot / r["file"]).read_bytes()}]
        hub.times[f"releases/v1/{r['file']}"] = T_OLD1
    listed = {"v1": {"commit": None, "files": [{"name": r["file"], "size": r["size"], "sha256": r["sha256"]} for r in built.recs]}}
    hub.versions["README.md"].append({"data": old_render(built.world, listed).encode("utf-8")})
    if not with_folder:
        shutil.rmtree(built.world / "exports/releases/v1")
    commits, uploads = len(hub.commits), len(hub.uploads)
    assert publish(built) == "already done"
    assert len(hub.commits) == commits + 1 and sorted(hub.commits[-1]) == sorted([INDEX, "README.md"])
    assert [p for p in hub.uploads[uploads:] if p.startswith("releases/v1/")] == []
    entry = index_of(hub)["v1"]
    assert entry["published"] == T_OLD1 and entry["source_commit"] == built.commit
    assert not (built.world / "exports/releases/v1").exists()


def test_a_move_that_must_refuse_stops_a_new_publish_before_its_first_upload(built):
    hub = built.hub
    listed = host_files(hub, "v0", at=T_OLD1, commit=None)
    hub.versions["README.md"].append({"data": old_render(built.world, listed).encode("utf-8")})
    uploads = len(hub.uploads)
    with pytest.raises(wr.ReleaseError, match="v0"):
        publish(built)          # no remote tag v0 to take its source commit from
    assert len(hub.uploads) == uploads and folder_state(built) == folder_state_of(built.snapshot)


# ---------------------------------------------------------------- the dry run of readme

class FailingReader:
    def last_commit_times(self, paths):
        raise AssertionError("the dry run must not read the history here")


def test_the_dry_run_of_a_move_prints_the_record_file_and_the_card_and_apply_writes_exactly_those_bytes(world):
    hub = FakeHub(readme=None)
    old_host(world, hub)
    logged = []
    git_stand_in = FakeGit(remote_tags={"v1": C1})
    text = wr.cmd_readme(world, apply=False, hub=None, fetch=served(hub), log=logged.append, run=git_stand_in, reader=hub)
    out = "\n".join(str(m) for m in logged)
    assert hub.mutations == 0 and hub.commits == [] and hub.validated == [] and INDEX not in hub.versions
    assert "dry run" in out and "record file" in out and text in out
    run_readme(world, hub, run=git_stand_in)
    assert hub.newest(INDEX).decode("utf-8") in out and hub.newest("README.md") == text.encode("utf-8")


def test_the_dry_run_makes_no_call_to_the_reader_with_a_record_file_or_on_a_new_repository(world):
    hub = FakeHub(readme=None)
    wr.cmd_readme(world, apply=False, hub=None, fetch=served(hub), log=lambda *_: None, reader=FailingReader())
    recorded(world, hub, [("v1", T_OLD1)])
    logged = []
    wr.cmd_readme(world, apply=False, hub=None, fetch=served(hub), log=logged.append, reader=FailingReader())
    assert any("record file exists" in str(m) for m in logged) and any("already current" in str(m) for m in logged)


def test_the_dry_run_with_no_reader_makes_the_client_with_no_login_only_for_a_move(world, monkeypatch):
    made = []
    hub = FakeHub(readme=None)
    monkeypatch.setattr(wr, "anonymous_hub", lambda settings: made.append(settings) or hub)
    wr.cmd_readme(world, apply=False, hub=None, fetch=served(hub), log=lambda *_: None)
    assert made == []
    old_host(world, hub)
    wr.cmd_readme(world, apply=False, hub=None, fetch=served(hub), log=lambda *_: None, run=FakeGit(remote_tags={"v1": C1}))
    assert len(made) == 1


# ---------------------------------------------------------------- the texts

PLUGIN = Path(wr.__file__).resolve().parents[1]
PROCEDURE = PLUGIN / "skills" / "worldbuilder-ainime-export" / "release-procedure.md"


def test_the_command_description_and_the_procedure_describe_the_record_file_and_the_newest_only_card():
    doc, procedure = wr.__doc__, PROCEDURE.read_text(encoding="utf-8")
    for text in (doc, procedure):
        assert "index.json" in text and "newest release" in text
        assert "list of published versions" not in text.replace("an old card's list of published versions", "")
    assert "The picture record" in procedure and "\n**The record.**" not in procedure
    assert "Newest release" in wr.RELEASE_HEADING and "readme" in wr.__doc__


def test_the_command_description_and_the_procedure_state_the_twenty_word_summary_rule():   # R10.F13
    for text in (wr.__doc__, PROCEDURE.read_text(encoding="utf-8")):
        assert "settingSummary" in text and "20 words" in text


def test_the_plugin_version_paragraph_holds_exactly_one_commit_hash_and_the_steps_say_to_update_first():
    nl = chr(10)
    procedure = PROCEDURE.read_text(encoding="utf-8").replace(chr(13), "")
    paragraph = next(p for p in procedure.split(nl * 2) if p.startswith("**Plugin version.**"))
    hashes = re.findall(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", paragraph)
    assert len(hashes) >= 1 and len(set(hashes)) == 1          # one commit, named in the text and in the check command
    steps = procedure.split("## Steps", 1)[1].lstrip().split(nl, 1)[0]
    assert "update the plugin" in steps.lower()


# ------------------------------------------------------------------ style reference pictures

STYLE_PORTIONS = ("background", "sprite", "vnScene")
STYLE_COLOURS = {"background": (230, 230, 30, 255), "sprite": (30, 230, 230, 255), "vnScene": (230, 30, 230, 255)}   # yellow, cyan, magenta: far from each other and from every version picture (R12.F2)


def add_style_references(world, content="club", portions=STYLE_PORTIONS, edit=None):
    """Give a content version a style reference picture for each portion (pictures made here)."""
    p = world / content / "world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    w["artStyle"] = {}
    for portion in portions:
        png(world / f"art/style/{portion}.png", STYLE_COLOURS[portion])
        w["artStyle"][portion] = {"style_prefix": "x", "style_reference": f"art/style/{portion}.png"}
    if edit:
        edit(w)
    p.write_text(json.dumps(w, indent=2), encoding="utf-8")


def test_each_style_portion_is_packed_with_kind_style_reference(world):
    add_style_references(world)
    out = wr.build_release(world, "club", "packed", "v1")
    manifest, w, _, files = read_archive(out)
    by_id = {e["id"]: e for e in manifest["bundledAssets"]}
    for portion in STYLE_PORTIONS:
        ref = w["artStyle"][portion]["style_reference"]
        assert ref.startswith(wr.PREFIX)
        e = by_id[ref[len(wr.PREFIX):]]
        assert e["kind"] == "style_reference" and e["mime"] == "image/webp" and files[e["path"]][:4] == b"RIFF"
        assert w["artStyle"][portion]["style_prefix"] == "x"
    assert sum(e["kind"] == "style_reference" for e in manifest["bundledAssets"]) == 3
    assert wr.check_release_archive(out, "packed", BASE) == []


def test_a_linked_build_still_packs_the_style_references(world, hub):
    add_style_references(world)
    git(world, "add", "club")
    git(world, "commit", "-q", "-m", "style")
    published_world(world, hub)
    out = wr.build_release(world, "club", "linked", "v1")
    manifest, w, _, _ = read_archive(out)
    assert [e["kind"] for e in manifest["bundledAssets"]] == ["style_reference"] * 3
    for portion in STYLE_PORTIONS:
        assert w["artStyle"][portion]["style_reference"].startswith(wr.PREFIX)
    assert w["mainMenuBackground"] == BASE + "menu/background.png"
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_style_slots_have_kind_style_and_are_not_a_linked_kind(world):
    add_style_references(world)
    w = wr.load_world(world, wr.load_settings(world), "club")
    style = [s for s in wr.picture_slots(w, world) if s.kind == "style"]
    assert sorted(s.locator for s in style) == sorted(("artStyle", p, "style_reference") for p in STYLE_PORTIONS)
    assert {s.asset_kind for s in style} == {"style_reference"}
    assert "style" not in wr.KINDS
    assert all(s.kind != "style" for s in slots_of(world))


def test_linked_kinds_naming_style_is_refused(world):
    write_settings(world, lambda s: s["pictures"].update(linked_kinds=["sprite", "style"]))
    with pytest.raises(wr.ReleaseError, match="linked_kinds"):
        wr.load_settings(world)


def test_a_missing_style_picture_is_refused(world):
    add_style_references(world)
    (world / "art/style/sprite.png").unlink()
    with pytest.raises(wr.ReleaseError, match="sprite.png"):
        wr.build_release(world, "club", "packed", "v1")


@pytest.mark.parametrize("bad", ["../outside.png", "art/../../outside.png", "/abs/style.png", "C:/abs/style.png",
                                 "C:style.png", r"art\..\..\outside.png", r"\\server\share\style.png"])
def test_a_style_path_that_escapes_the_folder_is_refused(world, bad):
    def edit(w):
        w["artStyle"]["background"]["style_reference"] = bad
    add_style_references(world, edit=edit)
    wld = wr.load_world(world, wr.load_settings(world), "club")
    with pytest.raises(wr.ReleaseError, match="artStyle.background.style_reference"):
        wr.picture_slots(wld, world)
    with pytest.raises(wr.ReleaseError, match="artStyle.background.style_reference"):
        wr.build_release(world, "club", "packed", "v1")


def _link_dir(link, target):
    """A directory link (a junction on Windows, which needs no privilege; a symlink elsewhere), or a skip."""
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"cannot make a directory link here: {e}")


def test_a_style_path_that_escapes_through_a_link_is_refused(world, tmp_path):
    outside = tmp_path / "outside"
    png(outside / "secret.png", (1, 2, 3, 255))
    (world / "art").mkdir(exist_ok=True)
    _link_dir(world / "art" / "linked", outside)

    def edit(w):
        w["artStyle"]["background"]["style_reference"] = "art/linked/secret.png"
    add_style_references(world, edit=edit)
    wld = wr.load_world(world, wr.load_settings(world), "club")
    with pytest.raises(wr.ReleaseError, match="artStyle.background.style_reference"):
        wr.picture_slots(wld, world)
    with pytest.raises(wr.ReleaseError, match="artStyle.background.style_reference"):
        wr.build_release(world, "club", "packed", "v1")


@pytest.mark.parametrize("bad", [None, False, 0, [], {}, 5])
def test_a_style_reference_that_is_not_text_is_refused(world, bad):
    def edit(w):
        w["artStyle"]["sprite"]["style_reference"] = bad
    add_style_references(world, edit=edit)
    wld = wr.load_world(world, wr.load_settings(world), "club")
    with pytest.raises(wr.ReleaseError, match="artStyle.sprite.style_reference"):
        wr.picture_slots(wld, world)


def test_a_world_with_no_style_reference_is_unchanged(world):
    w = wr.load_world(world, wr.load_settings(world), "club")
    w["artStyle"] = {"background": {"style_prefix": "x", "style_reference": ""}, "sprite": {}}
    slots = wr.picture_slots(w, world)
    assert not [s for s in slots if s.kind == "style"] and len(slots) == 11
    out = wr.build_release(world, "club", "packed", "v1")
    manifest, _, _, _ = read_archive(out)
    assert len(manifest["bundledAssets"]) == 8
    assert "style_reference" not in {e["kind"] for e in manifest["bundledAssets"]}


# ------------------------------------------------------------------ the picture kinds of criterion 5
#
# Evidence (2026-12-22): the newest platform exports of Aegis Academy (20261209T194709) and Voruun (20261208T1745)
# hold manifest kinds character_sprite, location, main_menu_background and main_menu_thumbnail only, and no
# style_reference, cutouts, mood referenceImage, persona, quick slot or second location set. So only two of the
# kinds criterion 5 lists are established, both by docs/target-system.md:
#   style references:    field artStyle.<portion>.style_reference, manifest kind `style_reference` (Art Style fields)
#   version sprite sets: a sprite set with `versionOf` and its own baseImage and expressions, which are sprite
#                        pictures (the sprite sets table); the Aegis Academy export holds 60 such sets
# Sprite cut-outs and mood reference images have a field in the target document but no manifest kind; persona,
# quick-slot and location-set pictures have neither. Nothing is built for those kinds.

VERSION_NEUTRAL, VERSION_HAPPY = (220, 20, 20, 255), (20, 220, 20, 255)   # far apart, so a swapped reference shows after the lossy conversion


def picture_colour(data: bytes):
    return Image.open(io.BytesIO(data)).convert("RGB").getpixel((0, 0))


def assert_colour(data: bytes, expected):
    got = picture_colour(data)
    assert all(abs(g - e) <= 12 for g, e in zip(got, expected[:3])), (got, expected)


def add_version_set(world, content="club"):
    p = world / content / "world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    png(world / "art/v/aoife_full.png", VERSION_NEUTRAL)
    png(world / "art/v/aoife_full_happy.png", VERSION_HAPPY)
    w["characters"][0]["spriteSets"].append(
        {"name": "default--full", "versionOf": "default", "baseImage": "art/v/aoife_full.png",
         "expressions": {"neutral": "art/v/aoife_full.png", "happy": "art/v/aoife_full_happy.png"}})
    p.write_text(json.dumps(w, indent=2), encoding="utf-8")


def established_kinds_world(world):
    add_style_references(world)
    add_version_set(world)
    git(world, "add", "club")
    git(world, "commit", "-q", "-m", "style and version set")


def test_a_packed_build_packs_a_style_reference_and_a_version_set_and_every_reference_resolves(world):
    established_kinds_world(world)
    out = wr.build_release(world, "club", "packed", "v1")
    manifest, w, _, files = read_archive(out)
    by_id = {e["id"]: e for e in manifest["bundledAssets"]}
    version = next(s for s in w["characters"][0]["spriteSets"] if s["name"] == "default--full")
    assert version["versionOf"] == "default"
    expected = [(version["baseImage"], VERSION_NEUTRAL), (version["expressions"]["neutral"], VERSION_NEUTRAL),   # R10.F14
                (version["expressions"]["happy"], VERSION_HAPPY), ] + [(w["artStyle"][p]["style_reference"], STYLE_COLOURS[p]) for p in STYLE_PORTIONS]   # R11.F7
    for ref, colour in expected:
        assert ref.startswith(wr.PREFIX) and ref[len(wr.PREFIX):] in by_id
        assert files[by_id[ref[len(wr.PREFIX):]]["path"]][:4] == b"RIFF"
        assert_colour(files[by_id[ref[len(wr.PREFIX):]]["path"]], colour)
    assert by_id[version["expressions"]["happy"][len(wr.PREFIX):]]["kind"] == "character_sprite"
    assert by_id[w["artStyle"]["sprite"]["style_reference"][len(wr.PREFIX):]]["kind"] == "style_reference"
    assert manifest["missingAssets"] == 0
    assert wr.check_release_archive(out, "packed", BASE) == []


def test_a_linked_build_links_the_version_set_and_packs_the_style_reference(world, hub):
    established_kinds_world(world)
    published_world(world, hub)
    out = wr.build_release(world, "club", "linked", "v1")
    manifest, w, _, _ = read_archive(out)
    version = next(s for s in w["characters"][0]["spriteSets"] if s["name"] == "default--full")
    assert version["expressions"]["happy"] == BASE + "sprites/aoife/default--full/happy.png"
    assert version["baseImage"] == BASE + "sprites/aoife/default--full/neutral.png"
    assert version["expressions"]["neutral"] == BASE + "sprites/aoife/default--full/neutral.png"   # R10.F14
    for address, source in ((version["baseImage"], "art/v/aoife_full.png"),   # R11.F6: the served bytes are the fixture pictures
                            (version["expressions"]["neutral"], "art/v/aoife_full.png"),
                            (version["expressions"]["happy"], "art/v/aoife_full_happy.png")):
        assert address.startswith(BASE)
        assert hub.newest("pictures/" + address[len(BASE):]) == (world / source).read_bytes()
    assert [e["kind"] for e in manifest["bundledAssets"]] == ["style_reference"] * 3
    assert all(w["artStyle"][p]["style_reference"].startswith(wr.PREFIX) for p in STYLE_PORTIONS)
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_a_picture_path_in_an_unknown_field_is_refused_by_name_in_both_builds(world, hub):
    p = world / "club" / "world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    w["personas"] = [{"name": "Wanderer", "portrait": "art/n/aoife.png"}]   # a field no export or document shows
    p.write_text(json.dumps(w, indent=2), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match=r"personas\.0\.portrait"):
        wr.build_release(world, "club", "packed", "v1")
    with pytest.raises(wr.ReleaseError, match=r"personas\.0\.portrait"):
        wr.picture_slots(wr.load_world(world, wr.load_settings(world), "club"), world)


def test_text_that_mentions_a_picture_file_name_is_shipped_unchanged_in_both_builds(world, hub):
    sentence = "The file art/n/aoife.png is her portrait, and art/menu_bg.png is the menu."
    p = world / "club" / "world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    w["introText"] = sentence
    p.write_text(json.dumps(w, indent=2), encoding="utf-8")
    git(world, "add", "club")
    git(world, "commit", "-q", "-m", "intro")
    published_world(world, hub)
    for mode in ("packed", "linked"):
        out = wr.build_release(world, "club", mode, "v1")
        _, shipped, _, _ = read_archive(out)
        assert shipped["introText"] == sentence
        assert wr.check_release_archive(out, mode, BASE) == []


def test_a_mood_reference_image_in_the_link_form_is_shipped_unchanged(world, hub):
    p = world / "club" / "world.json"
    w = json.loads(p.read_text(encoding="utf-8"))
    w["moods"] = [{"name": "aoife_theme", "category": "character_theme", "referenceImage": "character:Aoife"}]
    p.write_text(json.dumps(w, indent=2), encoding="utf-8")
    git(world, "add", "club")
    git(world, "commit", "-q", "-m", "mood")
    published_world(world, hub)
    for mode in ("packed", "linked"):
        _, shipped, _, _ = read_archive(wr.build_release(world, "club", mode, "v1"))
        assert shipped["moods"][0]["referenceImage"] == "character:Aoife"


# ------------------------------------------------------------------ the size limit of a packed build

def packed_size(world, tag):
    return wr.build_release(world, "club", "packed", tag).stat().st_size


def test_the_limit_is_ten_billion_bytes_in_one_constant():
    assert wr.PACKED_SIZE_LIMIT == 10_000_000_000


def test_a_packed_build_over_the_limit_is_refused_before_anything_is_written(world, monkeypatch):
    monkeypatch.setattr(wr, "PACKED_SIZE_LIMIT", 2_000)
    written = []
    real = wr.write_archive
    monkeypatch.setattr(wr, "write_archive", lambda *a, **k: written.append(a) or real(*a, **k))
    with pytest.raises(wr.ReleaseError) as caught:
        wr.build_release(world, "club", "packed", "v1")
    message = str(caught.value)
    assert not written
    assert "2,000" in message and "--pictures linked" in message and "MB" in message
    assert not list((world / "exports" / "releases" / "v1").glob("*.sbworld"))
    assert not list((world / "exports" / "releases" / "v1").glob("*.record.json"))


def test_an_archive_over_the_limit_after_writing_is_removed_and_refused(world, monkeypatch):
    size = packed_size(world, "v1")
    # the staged members add up to less than the archive file (zip headers), so a limit one byte under the file
    # size passes the check before writing and fails the one after it
    monkeypatch.setattr(wr, "PACKED_SIZE_LIMIT", size - 1)
    with pytest.raises(wr.ReleaseError) as caught:
        wr.build_release(world, "club", "packed", "v2")
    message = str(caught.value)
    assert f"{size:,}" in message and f"{size - 1:,}" in message and "--pictures linked" in message
    assert not list((world / "exports" / "releases" / "v2").glob("*"))


def test_a_build_of_exactly_the_limit_passes(world, monkeypatch):
    size = packed_size(world, "v1")
    monkeypatch.setattr(wr, "PACKED_SIZE_LIMIT", size)
    out = wr.build_release(world, "club", "packed", "v2")
    assert out.stat().st_size == size


def test_a_linked_build_of_the_same_world_is_not_refused(world, hub, monkeypatch):
    published_world(world, hub)
    monkeypatch.setattr(wr, "PACKED_SIZE_LIMIT", 2_000)
    with pytest.raises(wr.ReleaseError, match="--pictures linked"):
        wr.build_release(world, "club", "packed", "v1")
    out = wr.build_release(world, "club", "linked", "v1")
    assert out.is_file()


# ------------------------------------------------------------------ the fan-work notice of the dataset card

FAN_NOTICE = ("This is an unofficial fan work of {p}. It is not affiliated with the rights holders of {p}. "
              "Its characters belong to their owners.")


def write_config(world, release):
    (world / "config.json").write_text(json.dumps({"release": release}), encoding="utf-8")


def card_text(world):
    settings = wr.load_settings(world)
    card, _ = wr.load_card(world, settings)
    return wr.render_readme(settings, card, [])


def test_a_world_with_fan_work_of_gets_the_notice_in_its_card(world):
    write_config(world, {"fan_work_of": "Example Quest"})
    assert FAN_NOTICE.format(p="Example Quest") in card_text(world)
    assert wr.fan_work_notice("Example Quest") == FAN_NOTICE.format(p="Example Quest")


def test_a_world_without_the_setting_gets_no_notice(world):
    assert "fan work" not in card_text(world)
    write_config(world, {})
    assert "fan work" not in card_text(world)


def test_an_unknown_key_in_the_release_block_is_refused_by_name(world):
    write_config(world, {"fan_work": "Example Quest"})
    with pytest.raises(wr.ReleaseError, match="fan_work"):
        card_text(world)


@pytest.mark.parametrize("bad", ["", "   ", "Two\nlines", "Two\rlines", None, 5, ["Example Quest"]])
def test_an_empty_or_multi_line_fan_work_of_is_refused(world, bad):
    write_config(world, {"fan_work_of": bad})
    with pytest.raises(wr.ReleaseError, match="fan_work_of"):
        card_text(world)


def test_a_release_block_that_is_not_an_object_is_refused(world):
    write_config(world, ["fan_work_of"])
    with pytest.raises(wr.ReleaseError, match="release"):
        card_text(world)


@pytest.mark.parametrize("root", [[], ["release"], None, "text", 5])
def test_a_config_root_that_is_not_an_object_is_refused_by_name(world, root):   # R10.F12
    (world / "config.json").write_text(json.dumps(root), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="config.json"):
        card_text(world)


@pytest.mark.parametrize("root", [[], ["release"], None])
@pytest.mark.parametrize("mode", ["packed", "linked"])
def test_the_build_entry_point_refuses_a_config_root_that_is_not_an_object(world, root, mode):   # R11.F5
    (world / "config.json").write_text(json.dumps(root), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="config.json"):
        wr.build_release(world, "club", mode, "v1")


def test_a_present_release_block_of_null_is_refused(world):   # R10.F12
    write_config(world, None)
    with pytest.raises(wr.ReleaseError, match="release"):
        card_text(world)


# ---- the archive writer (moved from the archive tool; the release command is the only builder of the format)

W1, W2, W3 = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
              "33333333-3333-3333-3333-333333333333")


def writer_fixture(root: Path, ids=(W1, W2), referenced=(W1, W2, W3), missing=1, counts_assets=None):
    """A tiny layout for the archive writer: world.json, manifest.json and assets/."""
    root.mkdir()
    assets = root / "assets"
    assets.mkdir()
    for i in ids:
        (assets / f"{i}.png").write_bytes(b"png-" + i.encode())
    world = {"characters": [{"x": f"asset://sandboxWorldAssets/{r}"} for r in referenced], "moods": ["a"]}
    manifest = {
        "format": "sandbox-world", "worldName": "T", "exportedAt": "2026-09-14T13:56:34.422Z",
        "counts": {"characters": len(referenced), "moods": 1, "bundledAudio": 0,
                   "bundledAssets": len(ids) if counts_assets is None else counts_assets},
        "bundledMusic": [],
        "bundledAssets": [{"id": i, "path": f"assets/{i}.png", "mime": "image/png", "kind": "character_sprite"}
                          for i in ids],
        "missingAssets": missing,
    }
    (root / "world.json").write_text(json.dumps(world, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8",
                                        newline="\n")
    return root


def write_it(fx: Path, out: Path):
    return wr.write_archive(fx / "world.json", fx / "manifest.json", fx / "assets", out)


def crc_map(path: Path):
    with zipfile.ZipFile(path) as z:
        return sorted((i.filename, i.CRC, i.file_size) for i in z.infolist())


def test_writer_round_trip_is_stored_with_the_manifest_first(tmp_path):
    from sbworld_tool import main as tool_main
    fx = writer_fixture(tmp_path / "fx")
    out = tmp_path / "a.sbworld"
    write_it(fx, out)
    ex = tmp_path / "ex"
    assert tool_main(["extract", str(out), "--into", str(ex)]) == 0
    assert (ex / "world.json").read_bytes() == (fx / "world.json").read_bytes()
    assert (ex / "manifest.json").read_bytes() == (fx / "manifest.json").read_bytes()
    out2 = tmp_path / "b.sbworld"
    write_it(ex, out2)
    assert crc_map(out) == crc_map(out2)
    with zipfile.ZipFile(out2) as z:
        assert [i.filename for i in z.infolist()][:3] == ["manifest.json", "world.json", "assets/"]
        assert {i.compress_type for i in z.infolist()} == {zipfile.ZIP_STORED}
        assert {i.date_time for i in z.infolist()} == {(2026, 9, 14, 13, 56, 34)}


def test_writer_normalizes_crlf(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    for f in ("world.json", "manifest.json"):
        p = fx / f
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    out = tmp_path / "a.sbworld"
    write_it(fx, out)
    with zipfile.ZipFile(out) as z:
        assert b"\r" not in z.read("world.json") and b"\r" not in z.read("manifest.json")


def test_writer_refuses_an_existing_output(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    out = tmp_path / "a.sbworld"
    out.write_bytes(b"keep")
    with pytest.raises(wr.sbtool.ToolError, match="output exists"):
        write_it(fx, out)
    assert out.read_bytes() == b"keep"


def test_writer_fails_when_the_manifest_lists_a_missing_file(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    (fx / "assets" / f"{W2}.png").unlink()
    with pytest.raises(wr.sbtool.ToolError, match="no file"):
        write_it(fx, tmp_path / "a.sbworld")
    assert not (tmp_path / "a.sbworld").exists()


def test_writer_fails_on_a_file_without_an_entry(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    (fx / "assets" / f"{W3}.png").write_bytes(b"x")
    with pytest.raises(wr.sbtool.ToolError, match="no manifest entry"):
        write_it(fx, tmp_path / "a.sbworld")


def test_writer_fails_when_the_counts_disagree(tmp_path):
    fx = writer_fixture(tmp_path / "fx", counts_assets=5)
    with pytest.raises(wr.sbtool.ToolError, match="counts disagrees"):
        write_it(fx, tmp_path / "a.sbworld")


def test_writer_fails_when_missing_assets_disagree(tmp_path):
    fx = writer_fixture(tmp_path / "fx", missing=0)
    with pytest.raises(wr.sbtool.ToolError, match="missingAssets"):
        write_it(fx, tmp_path / "a.sbworld")


def test_writer_never_rewrites_the_manifest_it_was_given(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    before = (fx / "manifest.json").read_bytes()
    write_it(fx, tmp_path / "a.sbworld")
    assert (fx / "manifest.json").read_bytes() == before


def test_a_failed_write_never_deletes_a_file_it_did_not_create(tmp_path, monkeypatch):
    fx = writer_fixture(tmp_path / "fx")
    out = tmp_path / "a.sbworld"
    out.write_bytes(b"someone else's archive")
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self: False if self == out else real_exists(self))
    with pytest.raises(wr.sbtool.ToolError, match="output exists"):
        write_it(fx, out)
    monkeypatch.undo()
    assert out.read_bytes() == b"someone else's archive"


def test_a_failed_write_removes_the_file_it_created(tmp_path, monkeypatch):
    fx = writer_fixture(tmp_path / "fx")
    out = tmp_path / "a.sbworld"
    real_read = Path.read_bytes

    def boom(self):
        if self.suffix == ".png":
            raise OSError("disk gone")
        return real_read(self)
    monkeypatch.setattr(Path, "read_bytes", boom)
    with pytest.raises(OSError):
        write_it(fx, out)
    monkeypatch.undo()
    assert not out.exists()


def test_writer_strips_the_audit_only_keys_from_story_triggers(tmp_path):
    fx = writer_fixture(tmp_path / "fx")
    world = json.loads((fx / "world.json").read_text(encoding="utf-8"))
    world["storyTriggers"] = [
        {"id": "t1", "name": "Fair", "triggerOnDay": 3, "kind": "world"},
        {"id": "t2", "name": "Visit", "triggerOnDay": 5, "kind": "character", "justification": "Paces the days."},
    ]
    (fx / "world.json").write_text(json.dumps(world, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    out = tmp_path / "a.sbworld"
    write_it(fx, out)
    with zipfile.ZipFile(out) as z:
        shipped = json.loads(z.read("world.json").decode("utf-8"))
    assert [set(t) for t in shipped["storyTriggers"]] == [{"id", "name", "triggerOnDay"}] * 2
    assert "kind" in json.loads((fx / "world.json").read_text(encoding="utf-8"))["storyTriggers"][0]


@pytest.mark.skipif(not os.environ.get("SBWORLD_ARCHIVE") or not Path(os.environ["SBWORLD_ARCHIVE"]).exists(),
                    reason="set SBWORLD_ARCHIVE to a real .sbworld to run this test")
def test_a_real_archive_round_trips_through_extract_and_the_writer(tmp_path):
    from sbworld_tool import main as tool_main
    real = Path(os.environ["SBWORLD_ARCHIVE"])
    ex = tmp_path / "ex"
    assert tool_main(["extract", str(real), "--into", str(ex)]) == 0
    out = tmp_path / "rebuilt.sbworld"
    write_it(ex, out)
    with zipfile.ZipFile(real) as a, zipfile.ZipFile(out) as b:
        for name in ("world.json", "manifest.json"):
            assert a.read(name) == b.read(name)
        assert sorted((i.filename, i.CRC, i.file_size) for i in a.infolist()) == \
            sorted((i.filename, i.CRC, i.file_size) for i in b.infolist())


def test_a_packed_build_needs_no_hub_package(world, capsys, monkeypatch):
    real = wr.importlib.import_module

    def missing(name, *a, **k):
        if name == "huggingface_hub":
            raise ImportError("no such package")
        return real(name, *a, **k)
    monkeypatch.setattr(wr.importlib, "import_module", missing)
    wr.main(["build", "--world", str(world / "nowhere"), "--content", "x", "--pictures", "packed", "--tag", "v1"], environ={})
    assert "huggingface_hub" not in capsys.readouterr().err
    assert wr.main(["build", "--world", str(world / "nowhere"), "--content", "x", "--pictures", "linked", "--tag", "v1"],
                   environ={}) == 1
    assert "huggingface_hub" in capsys.readouterr().err
