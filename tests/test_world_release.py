"""Tests for world_release.py: the release command for a world kept as a world repository.

Run: python -m pytest tests/test_world_release.py
The tests use a tiny world fixture built in a temporary folder, real git on local folders, a recording stand-in for
the GitHub tool, and a local http.server for the address checks. They never reach the live web.
"""
import functools
import http.server
import json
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

OWNER = "pubowner"
PICS = f"{OWNER}/The-World"
SOURCE = "srcowner/The-World-source"
BASE = f"https://raw.githubusercontent.com/{PICS}/main/"
GIT_ENV = ["-c", "user.name=T", "-c", "user.email=t@example.invalid"]


def git(cwd, *args):
    r = subprocess.run(["git", *GIT_ENV, *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def png(path: Path, color, size=(8, 8)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, color).save(path)


def make_world(root: Path, releases_repo=PICS):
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
    (root / "release.json").write_text(json.dumps({
        "name": "The-World",
        "contents": {"club": {"world_file": "club/world.json"}, "gemini": {"world_file": "gemini/world.json"}},
        "pictures": {"repository": PICS, "branch": "main", "linked_kinds": ["sprite", "location", "menu"]},
        "releases": {"repository": releases_repo}}), encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text("art/\nexports/\n", encoding="utf-8")
    git(root, "add", ".gitignore", "release.json", "club", "gemini")
    git(root, "commit", "-q", "-m", "world")
    return root


def make_clone(path: Path, identity=True):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    if identity:
        git(path, "config", "--local", "user.name", "Pub")
        git(path, "config", "--local", "user.email", "pub@example.invalid")
    return path


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path / "world")


@pytest.fixture
def clone(tmp_path):
    return make_clone(tmp_path / "pics")


def slots_of(world_dir):
    return wr.all_slots(world_dir, wr.load_settings(world_dir))


def published_clone(world, clone):
    """The clone after one full, committed publication of the world's pictures."""
    wr.apply_plan(wr.sync_pictures(slots_of(world), clone), clone)
    return clone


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


# ---------------------------------------------------------------- sync_pictures

def test_first_sync_adds_every_address_once(world, clone):
    plan = wr.sync_pictures(slots_of(world), clone)
    assert len(plan.add) == 8 and not plan.replace and not plan.same and not plan.unused


def test_changed_picture_keeps_its_address_and_is_replaced(world, clone):
    published_clone(world, clone)
    png(world / "art/n/aoife.png", (200, 0, 0, 255))
    plan = wr.sync_pictures(slots_of(world), clone)
    assert [i.address for i in plan.replace] == ["sprites/aoife/default/neutral.png"]
    assert not plan.add
    wr.apply_plan(plan, clone)
    assert (clone / "sprites/aoife/default/neutral.png").read_bytes() == (world / "art/n/aoife.png").read_bytes()


def test_dropped_slot_stays_in_clone_and_records(world, clone):
    published_clone(world, clone)
    p = world / "club/world.json"
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        w = json.loads(pw.read_text(encoding="utf-8"))
        w["mainMenuBackgroundThumbnail"] = ""
        pw.write_text(json.dumps(w), encoding="utf-8")
    plan = wr.sync_pictures(slots_of(world), clone)
    assert plan.unused == ["menu/thumbnail.png"]
    wr.apply_plan(plan, clone)
    assert (clone / "menu/thumbnail.png").is_file()
    assert "menu/thumbnail.png" in wr.read_records(clone)


def test_no_file_in_the_clone_is_removed_or_renamed(world, clone, monkeypatch):
    published_clone(world, clone)
    png(world / "art/n/aoife.png", (201, 0, 0, 255))
    for name in ("club", "gemini"):
        pw = world / name / "world.json"
        w = json.loads(pw.read_text(encoding="utf-8"))
        w["mainMenuBackgroundThumbnail"] = ""
        pw.write_text(json.dumps(w), encoding="utf-8")

    def refuse(*a, **k):
        raise AssertionError("a file was removed or renamed")
    for obj, name in ((Path, "unlink"), (Path, "rename"), (Path, "replace"), (Path, "rmdir"),
                      (wr.os, "remove"), (wr.os, "unlink"), (wr.os, "rename"), (wr.os, "replace"),
                      (wr.shutil, "move"), (wr.shutil, "rmtree")):
        monkeypatch.setattr(obj, name, refuse)
    before = sorted(p.relative_to(clone).as_posix() for p in clone.rglob("*") if ".git" not in p.parts)
    plan = wr.sync_pictures(slots_of(world), clone)
    wr.apply_plan(plan, clone)
    after = set(p.relative_to(clone).as_posix() for p in clone.rglob("*") if ".git" not in p.parts)
    assert set(before) <= after


def test_override_replaces_one_address_and_the_next_call_restores(world, clone, tmp_path):
    published_clone(world, clone)
    inverted = tmp_path / "inv.png"
    png(inverted, (0, 255, 255, 255))
    addr = "sprites/aoife/default/neutral.png"
    plan = wr.sync_pictures(slots_of(world), clone, {addr: inverted})
    assert [i.address for i in plan.replace] == [addr]
    wr.apply_plan(plan, clone)
    assert (clone / addr).read_bytes() == inverted.read_bytes()
    plan2 = wr.sync_pictures(slots_of(world), clone)  # without the override
    assert [i.address for i in plan2.replace] == [addr]
    wr.apply_plan(plan2, clone)
    assert (clone / addr).read_bytes() == (world / "art/n/aoife.png").read_bytes()


def test_override_for_an_unknown_address_is_refused(world, clone, tmp_path):
    f = tmp_path / "x.png"
    png(f, (1, 1, 1, 255))
    with pytest.raises(wr.ReleaseError, match="does not have"):
        wr.sync_pictures(slots_of(world), clone, {"sprites/nobody/default/neutral.png": f})


def test_clone_without_its_own_git_identity_is_refused(world, tmp_path, monkeypatch):
    bare = make_clone(tmp_path / "noid", identity=False)
    with pytest.raises(wr.ReleaseError, match="no git user"):  # only the clone's own (local) config counts
        wr.sync_pictures(slots_of(world), bare)


def test_apply_commits_in_batches_under_the_limit(world, clone):
    plan = wr.sync_pictures(slots_of(world), clone)
    size = max(i.size for i in plan.add)
    commits = wr.apply_plan(plan, clone, limit=size * 3)
    assert len(commits) == 3  # eight files, three per commit at most
    assert git(clone, "rev-list", "--count", "HEAD") == "3"
    assert not git(clone, "status", "--porcelain")
    assert len(wr.read_records(clone)) == 8


def test_apply_refuses_a_dirty_clone(world, clone):
    (clone / "stray.txt").write_text("x")
    with pytest.raises(wr.ReleaseError, match="uncommitted"):
        wr.apply_plan(wr.sync_pictures(slots_of(world), clone), clone)


def test_metadata_keys_counts_names(tmp_path):
    from PIL import PngImagePlugin
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "secret")
    im = Image.new("RGBA", (2, 2))
    im.save(tmp_path / "a.png", pnginfo=meta)
    Image.new("RGBA", (2, 2)).save(tmp_path / "b.png")
    counts = wr.metadata_keys([tmp_path / "a.png", tmp_path / "b.png"])
    assert counts == {"Comment": 1}


def test_push_one_commit_at_a_time_and_sample(world, clone, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(clone, "remote", "add", "origin", str(remote))
    plan = wr.sync_pictures(slots_of(world), clone)
    size = max(i.size for i in plan.add)
    wr.apply_plan(plan, clone, limit=size * 3)
    pushed = wr.push_commits(clone, "main")
    assert len(pushed) == 3
    assert git(remote, "rev-parse", "main") == git(clone, "rev-parse", "HEAD")
    assert wr.push_commits(clone, "main") == []  # nothing left to push
    sample = wr.sample_addresses(clone, pushed)
    assert len(sample) == 8 and "pictures.json" not in sample  # three per commit covers all eight here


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


@pytest.mark.parametrize("content", ["club", "gemini"])
def test_linked_build_holds_only_addresses_and_no_asset(world, clone, content):
    published_clone(world, clone)
    out = wr.build_release(world, content, "linked", "v1", clone)
    manifest, w, names, files = read_archive(out)
    assert manifest["bundledAssets"] == [] and not [n for n in names if n.startswith("assets/") and n != "assets/"]
    assert w["characters"][0]["spriteSets"][0]["expressions"]["happy"] == BASE + "sprites/aoife/default/happy.png"
    assert w["locations"]["Day"][0]["url"] == BASE + "locations/foyer_day.png"
    assert w["mainMenuBackground"] == BASE + "menu/background.png"
    assert w["characters"][0]["image"] == BASE + "sprites/aoife/default/neutral.png"
    rec = json.loads(out.with_suffix(".record.json").read_text(encoding="utf-8"))
    assert rec["picture_commit"] == git(clone, "rev-parse", "HEAD") and rec["source_changed"] is False
    assert rec["sha256"] == wr.sha256_file(out) and rec["tag"] == "v1"
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_unlisted_kind_is_packed_inside_a_linked_file(world, clone):
    s = json.loads((world / "release.json").read_text(encoding="utf-8"))
    s["pictures"]["linked_kinds"] = ["sprite"]
    (world / "release.json").write_text(json.dumps(s), encoding="utf-8")
    published_clone(world, clone)
    out = wr.build_release(world, "club", "linked", "v1", clone)
    manifest, w, _, _ = read_archive(out)
    assert w["locations"]["Day"][0]["url"].startswith(wr.PREFIX)
    assert w["characters"][0]["spriteSets"][0]["expressions"]["happy"].startswith(BASE)
    assert {e["kind"] for e in manifest["bundledAssets"]} == {"location", "main_menu_background", "main_menu_thumbnail"}
    assert wr.check_release_archive(out, "linked", BASE) == []


def test_existing_output_is_refused(world):
    wr.build_release(world, "club", "packed", "v1")
    with pytest.raises(wr.ReleaseError, match="exists"):
        wr.build_release(world, "club", "packed", "v1")


def test_linked_build_refuses_a_missing_or_stale_record(world, clone):
    with pytest.raises(wr.ReleaseError, match="not in the picture clone"):
        wr.build_release(world, "club", "linked", "v1", clone)
    published_clone(world, clone)
    png(world / "art/n/aoife.png", (99, 0, 0, 255))
    with pytest.raises(wr.ReleaseError, match="differs from the world's picture"):
        wr.build_release(world, "club", "linked", "v1", clone)
    assert not (world / "exports/releases/v1").exists() or not list((world / "exports/releases/v1").iterdir())


def test_linked_pictures_are_the_original_png_bytes(world, clone):
    published_clone(world, clone)
    assert (clone / "menu/background.png").read_bytes() == (world / "art/menu_bg.png").read_bytes()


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


def test_check_archive_finds_each_breakage(world, clone, tmp_path):
    published_clone(world, clone)
    packed = wr.build_release(world, "club", "packed", "v1")
    linked = wr.build_release(world, "club", "linked", "v1", clone)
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


# ---------------------------------------------------------------- login, tag_source, publish

class FakeGH:
    """A recording stand-in for the GitHub tool and the git commands that tag-source and publish run."""

    def __init__(self, login=OWNER, source=SOURCE, public=True, commits=(), local_tags=None, fail_at=None,
                 sizes_wrong=False):
        self.login, self.source, self.public = login, source, public
        self.commits = set(commits)
        self.local_tags = dict(local_tags or {})
        self.remote_tags = {}
        self.releases = {}
        self.refs = set()
        self.calls, self.mutations, self.fail_at = [], 0, fail_at
        self.next_id = 1
        self.sizes = {}

    def mutate(self, what):
        self.mutations += 1
        if self.fail_at == self.mutations:
            raise RuntimeError(f"broken at {what}")

    def ok(self, out=""):
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    def fail(self, err="HTTP 404: Not Found"):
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
            return self.ok(self.local_tags[tag] + "\n") if tag in self.local_tags else self.fail("")
        if a[:2] == ["git", "ls-remote"]:
            lines = [f"{c}\trefs/tags/{t}" for t, c in self.remote_tags.items()]
            return self.ok("\n".join(lines))
        if a[:2] == ["git", "tag"]:
            self.local_tags[a[2]] = a[3]
            return self.ok()
        if a[:2] == ["git", "push"]:
            self.mutate("push")
            tag = a[-1].split("/")[-1]
            self.remote_tags[tag] = self.local_tags[tag]
            return self.ok()
        if a[0] == "gh" and a[1] == "api" and "commits" in a[2]:
            sha = a[2].split("/")[-1]
            return self.ok(sha) if sha in self.commits else self.fail("No commit found for SHA")
        if a[0] == "gh" and a[1] == "api" and a[2] == "--paginate":
            return self.ok(json.dumps([list(self.releases.values())]))
        if a[0] == "gh" and a[1] == "api" and "/git/ref/tags/" in a[2]:
            return self.ok("{}") if a[2].split("/")[-1] in self.refs else self.fail()
        if a[:3] == ["gh", "api", "-X"]:
            self.mutate("delete asset")
            aid = int(a[4].split("/")[-1])
            for rel in self.releases.values():
                assert rel["draft"], "an asset of a published release was removed"
                rel["assets"] = [x for x in rel["assets"] if x["id"] != aid]
            return self.ok()
        if a[:3] == ["gh", "release", "create"]:
            self.mutate("create")
            tag = a[3]
            self.releases[tag] = {"tag_name": tag, "draft": "--draft" in a, "assets": [], "target": a[a.index("--target") + 1],
                                  "notes": a[a.index("--notes") + 1]}
            return self.ok()
        if a[:3] == ["gh", "release", "upload"]:
            self.mutate("upload")
            rel = self.releases[a[3]]
            assert rel["draft"], "an upload went to a published release"
            f = Path(a[4])
            size = f.stat().st_size - (1 if f.name in self.sizes else 0)
            rel["assets"].append({"id": self.next_id, "name": f.name, "size": size, "state": "uploaded",
                                  "digest": "sha256:" + wr.sha256_file(f),
                                  "browser_download_url": f"https://dl.invalid/{f.name}"})
            self.next_id += 1
            return self.ok()
        if a[:3] == ["gh", "release", "edit"]:
            self.mutate("publish")
            self.releases[a[3]]["draft"] = False
            return self.ok()
        if a[:3] == ["gh", "repo", "view"]:
            return self.ok("PUBLIC\n" if self.public else "PRIVATE\n")
        raise AssertionError(f"unexpected call {a}")


def build_all(world, clone):
    for content in ("club", "gemini"):
        for mode in ("linked", "packed"):
            wr.build_release(world, content, mode, "v1", clone)
    return wr.read_release_records(world, "v1")


@pytest.fixture
def built(world, clone):
    published_clone(world, clone)
    recs = build_all(world, clone)
    pic_commit = git(clone, "rev-parse", "HEAD")
    return world, recs, pic_commit, recs[0]["source_commit"]


def fetcher(world):
    def fetch(urls):
        d = world / "exports/releases/v1"
        return {u: (200, "application/octet-stream", (d / u.rsplit("/", 1)[1]).read_bytes()) for u in urls}
    return fetch


@pytest.mark.parametrize("login,repo,ok", [(OWNER, PICS, True), ("srcowner", PICS, False),
                                           ("srcowner", SOURCE, True), (OWNER, SOURCE, False)])
def test_require_login_follows_the_repository_owner(login, repo, ok):
    gh = FakeGH(login=login)
    if ok:
        assert wr.require_login(repo, gh) == login
    else:
        with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
            wr.require_login(repo, gh)


@pytest.mark.parametrize("release_repo", [PICS, SOURCE])
def test_each_writing_subcommand_passes_under_its_owner_and_is_refused_under_the_other(tmp_path, release_repo):
    world = make_world(tmp_path / "w", release_repo)
    clone = make_clone(tmp_path / "c")
    published_clone(world, clone)
    build_all(world, clone)
    pic = git(clone, "rev-parse", "HEAD")
    commit = wr.read_release_records(world, "v1")[0]["source_commit"]
    owner_of = lambda repo: repo.split("/")[0]
    # publish: under the release repository's owner only
    right = FakeGH(login=owner_of(release_repo), commits={pic}, local_tags={"v1": commit})
    assert wr.publish_release(world, "v1", right, fetch=fetcher(world), log=lambda *_: None) == "published"
    wrong_login = SOURCE.split("/")[0] if owner_of(release_repo) == OWNER else OWNER
    wrong = FakeGH(login=wrong_login, commits={pic}, local_tags={"v1": commit})
    with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
        wr.publish_release(world, "v1", wrong, fetch=fetcher(world), log=lambda *_: None)
    assert not [c for c in wrong.calls if c[:3] in (["gh", "release", "create"], ["gh", "release", "upload"])]
    # tag-source: under the source owner only (nothing to do when the release repository is the source)
    if release_repo == PICS:
        ok = FakeGH(login=owner_of(SOURCE))
        assert wr.tag_source(world, "v1", ok, log=lambda *_: None) == "pushed"
        bad = FakeGH(login=OWNER)
        with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
            wr.tag_source(world, "v1", bad, log=lambda *_: None)
        assert not bad.remote_tags


def test_tag_source_is_idempotent_and_refuses_another_commit(built):
    world, recs, pic, commit = built
    gh = FakeGH(login="srcowner")
    assert wr.tag_source(world, "v1", gh, log=lambda *_: None) == "pushed"
    assert gh.remote_tags == {"v1": commit}
    again = FakeGH(login="srcowner", local_tags={"v1": commit})
    again.remote_tags = {"v1": commit}
    assert wr.tag_source(world, "v1", again, log=lambda *_: None) == "already done"
    assert not [c for c in again.calls if c[:2] == ["git", "push"]]
    other = FakeGH(login="srcowner")
    other.remote_tags = {"v1": "f" * 40}
    with pytest.raises(wr.ReleaseError, match="not at the recorded"):
        wr.tag_source(world, "v1", other, log=lambda *_: None)
    local_other = FakeGH(login="srcowner", local_tags={"v1": "e" * 40})
    with pytest.raises(wr.ReleaseError, match="locally"):
        wr.tag_source(world, "v1", local_other, log=lambda *_: None)


def test_tag_source_has_nothing_to_do_when_release_repo_is_the_source(tmp_path):
    world = make_world(tmp_path / "w", SOURCE)
    wr.build_release(world, "club", "packed", "v1")
    gh = FakeGH(login="nobody")
    assert wr.tag_source(world, "v1", gh, log=lambda *_: None) == "nothing to do"
    assert not [c for c in gh.calls if c[:2] == ["git", "push"]]


def publish(world, gh, **kw):
    return wr.publish_release(world, "v1", gh, fetch=fetcher(world), log=lambda *_: None, **kw)


def test_publish_makes_one_release_with_all_files(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit})
    assert publish(world, gh) == "published"
    assert list(gh.releases) == ["v1"]
    rel = gh.releases["v1"]
    assert not rel["draft"] and rel["target"] == pic
    assert sorted(a["name"] for a in rel["assets"]) == sorted(r["file"] for r in recs) and len(recs) == 4
    assert str(world) not in rel["notes"] and "exports" not in rel["notes"]
    creates = [c for c in gh.calls if c[:3] == ["gh", "release", "create"]]
    assert len(creates) == 1 and "--draft" in creates[0]


@pytest.mark.parametrize("break_at", [1, 2, 3, 5])
def test_a_broken_run_finishes_on_the_second_run(built, break_at):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit}, fail_at=break_at)  # 1 create, 2-5 uploads, 6 publish
    with pytest.raises(RuntimeError):
        publish(world, gh)
    gh.fail_at = None
    assert publish(world, gh) == "published"
    rel = gh.releases["v1"]
    names = [a["name"] for a in rel["assets"]]
    assert len(gh.releases) == 1 and len(names) == len(set(names)) == 4 and not rel["draft"]


def test_a_run_broken_just_before_publishing_finishes(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit}, fail_at=6)
    with pytest.raises(RuntimeError):
        publish(world, gh)
    assert gh.releases["v1"]["draft"] and len(gh.releases["v1"]["assets"]) == 4
    gh.fail_at = None
    assert publish(world, gh) == "published"


def test_a_wrong_sized_file_on_a_draft_is_replaced(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit}, fail_at=3)
    with pytest.raises(RuntimeError):
        publish(world, gh)
    rel = gh.releases["v1"]
    rel["assets"][0]["size"] -= 1  # a broken upload leaves a short file
    short = rel["assets"][0]["name"]
    gh.fail_at = None
    assert publish(world, gh) == "published"
    assert [c for c in gh.calls if c[:3] == ["gh", "api", "-X"]]
    fixed = next(a for a in gh.releases["v1"]["assets"] if a["name"] == short)
    assert fixed["size"] == (world / "exports/releases/v1" / short).stat().st_size


def test_a_published_release_equal_to_the_records_is_done(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit})
    publish(world, gh)
    gh.calls.clear()
    assert publish(world, gh) == "already done"
    assert not [c for c in gh.calls if c[:2] in (["gh", "release"],) or c[:3] == ["gh", "api", "-X"]]


def test_a_published_release_that_differs_is_refused_and_never_changed(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit})
    publish(world, gh)
    gh.releases["v1"]["assets"][0]["size"] += 1
    gh.calls.clear()
    with pytest.raises(wr.ReleaseError, match="never replaced"):
        publish(world, gh)
    assert not [c for c in gh.calls if c[:2] == ["gh", "release"] or c[:3] == ["gh", "api", "-X"]]


def test_a_bare_git_tag_is_refused(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit})
    gh.refs.add("v1")
    with pytest.raises(wr.ReleaseError, match="no release"):
        publish(world, gh)
    assert not gh.releases


def test_publish_refuses_changed_files_unpushed_pictures_missing_tag_and_wrong_login(built):
    world, recs, pic, commit = built
    with pytest.raises(wr.ReleaseError, match="picture commit"):
        publish(world, FakeGH(commits=set(), local_tags={"v1": commit}))
    with pytest.raises(wr.ReleaseError, match="run tag-source first"):
        publish(world, FakeGH(commits={pic}))
    with pytest.raises(wr.ReleaseError, match="run tag-source first"):
        publish(world, FakeGH(commits={pic}, local_tags={"v1": "e" * 40}))
    with pytest.raises(wr.ReleaseError, match="log the GitHub tool in as"):
        publish(world, FakeGH(login="someone", commits={pic}, local_tags={"v1": commit}))
    rec_file = next((world / "exports/releases/v1").glob("*.record.json"))
    data = json.loads(rec_file.read_text(encoding="utf-8"))
    data["source_changed"] = True
    rec_file.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(wr.ReleaseError, match="changed tracked files"):
        publish(world, FakeGH(commits={pic}, local_tags={"v1": commit}))


def test_publish_refuses_a_release_file_that_changed_since_the_build(built):
    world, recs, pic, commit = built
    f = next((world / "exports/releases/v1").glob("*.sbworld"))
    f.write_bytes(f.read_bytes() + b"x")
    with pytest.raises(wr.ReleaseError, match="differs from its record"):
        publish(world, FakeGH(commits={pic}, local_tags={"v1": commit}))


def test_private_release_repository_skips_the_anonymous_download(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit}, public=False)

    def no_fetch(urls):
        raise AssertionError("no anonymous fetch for a private repository")
    assert wr.publish_release(world, "v1", gh, fetch=no_fetch, log=lambda *_: None) == "published"


def test_public_download_with_wrong_bytes_is_reported(built):
    world, recs, pic, commit = built
    gh = FakeGH(commits={pic}, local_tags={"v1": commit})
    bad = lambda urls: {u: (200, "x", b"wrong") for u in urls}
    with pytest.raises(wr.ReleaseError, match="did not serve the recorded bytes"):
        wr.publish_release(world, "v1", gh, fetch=bad, log=lambda *_: None)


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
