"""Tests for sbworld_tool.py: the .sbworld extract and prune tool (archives are built by the release command).

Run: python -m pytest tests/test_sbworld_tool.py
"""
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sbworld_tool as tool  # noqa: E402

# The real-archive round trip runs only when SBWORLD_ARCHIVE names an existing
# .sbworld; the plugin ships no archive.
_real = os.environ.get("SBWORLD_ARCHIVE")
REAL_ARCHIVE = Path(_real) if _real else None

A1, A2, A3 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"


def make_fixture(root: Path, ids=(A1, A2), referenced=(A1, A2, A3), missing=1, counts_assets=None):
    """A tiny extracted-archive layout (world.json, manifest.json, assets/)."""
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
        "bundledAssets": [{"id": i, "path": f"assets/{i}.png", "mime": "image/png", "kind": "character_sprite"} for i in ids],
        "missingAssets": missing,
    }
    (root / "world.json").write_text(json.dumps(world, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return root


def make_archive(fx: Path, out: Path) -> Path:
    """A small .sbworld written by hand, so the tests of extract do not depend on any writer."""
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("manifest.json", (fx / "manifest.json").read_bytes())
        z.writestr("world.json", (fx / "world.json").read_bytes())
        z.writestr("assets/", b"")
        for p in sorted((fx / "assets").iterdir()):
            z.writestr(f"assets/{p.name}", p.read_bytes())
    return out


def test_extract_refuses_existing_target(tmp_path):
    fx = make_fixture(tmp_path / "fx")
    out = make_archive(fx, tmp_path / "a.sbworld")
    target = tmp_path / "there"
    target.mkdir()
    assert tool.main(["extract", str(out), "--into", str(target)]) == 1
    assert list(target.iterdir()) == []


def test_extract_unpacks_the_members(tmp_path):
    fx = make_fixture(tmp_path / "fx")
    out = make_archive(fx, tmp_path / "a.sbworld")
    ex = tmp_path / "ex"
    assert tool.main(["extract", str(out), "--into", str(ex)]) == 0
    assert (ex / "world.json").read_bytes() == (fx / "world.json").read_bytes()
    assert (ex / "manifest.json").read_bytes() == (fx / "manifest.json").read_bytes()
    assert sorted(p.name for p in (ex / "assets").iterdir()) == sorted(p.name for p in (fx / "assets").iterdir())


def test_build_is_not_a_command_and_names_the_release_commands_build(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx")
    assert tool.main(["build", "--world", str(fx / "world.json")]) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "world_release.py build" in err[0]
    assert list(tmp_path.glob("**/*.sbworld")) == []


def test_the_module_opens_no_zip_for_writing():
    source = Path(tool.__file__).read_text(encoding="utf-8")
    assert 'ZIP_STORED' not in source and 'writestr' not in source and 'ZipFile(archive)' in source

def prune_args(fx, *extra):
    return ["prune", "--world", str(fx / "world.json"), "--manifest", str(fx / "manifest.json"),
            "--assets", str(fx / "assets"), *extra]


def test_prune_dry_run_lists_and_writes_nothing(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    before = sorted(p.name for p in fx.rglob("*"))
    original = (fx / "manifest.json").read_bytes()
    assert tool.main(prune_args(fx)) == 0
    assert A2 in capsys.readouterr().out
    assert sorted(p.name for p in fx.rglob("*")) == before
    assert (fx / "manifest.json").read_bytes() == original


def test_prune_apply_quarantines_files_and_writes_manifest_copy(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    original = (fx / "manifest.json").read_bytes()
    assert tool.main(prune_args(fx, "--apply")) == 0
    assert (fx / "manifest.json").read_bytes() == original
    assert not (fx / "assets" / f"{A2}.png").exists() and (fx / "assets" / f"{A1}.png").exists()
    quarantine = list(fx.glob("assets-pruned-*"))
    assert len(quarantine) == 1 and (quarantine[0] / f"{A2}.png").read_bytes() == b"png-" + A2.encode()
    copies = list(fx.glob("manifest-pruned-*.json"))
    assert len(copies) == 1
    m = json.loads(copies[0].read_text(encoding="utf-8"))
    assert [a["id"] for a in m["bundledAssets"]] == [A1] and m["counts"]["bundledAssets"] == 1


def test_prune_apply_in_place_rewrites_the_manifest(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 0
    m = json.loads((fx / "manifest.json").read_text(encoding="utf-8"))
    assert [a["id"] for a in m["bundledAssets"]] == [A1]
    assert not list(fx.glob("manifest-pruned-*.json"))


def test_prune_apply_failure_midway_restores_files_and_manifest(tmp_path, monkeypatch):
    fx = make_fixture(tmp_path / "fx", ids=(A1, A2, A3), referenced=(), missing=0)
    original = (fx / "manifest.json").read_bytes()
    real_move = tool.shutil.move
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk says no")
        return real_move(src, dst)

    monkeypatch.setattr(tool.shutil, "move", flaky)
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 1
    monkeypatch.undo()
    assert (fx / "manifest.json").read_bytes() == original
    for i in (A1, A2, A3):
        assert (fx / "assets" / f"{i}.png").read_bytes() == b"png-" + i.encode()
    assert not list(fx.glob("manifest-pruned-*.json"))


def test_prune_apply_refuses_when_manifest_target_exists(tmp_path, monkeypatch):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    monkeypatch.setattr(tool, "stamp", lambda: "fixed")
    (fx / "manifest-pruned-fixed.json").write_text("keep", encoding="utf-8")
    assert tool.main(prune_args(fx, "--apply")) == 1
    assert (fx / "assets" / f"{A2}.png").exists()
    assert (fx / "manifest-pruned-fixed.json").read_text(encoding="utf-8") == "keep"


def test_prune_apply_loses_a_quarantine_race_without_touching_anything(tmp_path, monkeypatch):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    monkeypatch.setattr(tool, "stamp", lambda: "fixed")
    quarantine = fx / "assets-pruned-fixed"
    quarantine.mkdir()
    (quarantine / "theirs.txt").write_text("keep", encoding="utf-8")
    original = (fx / "manifest.json").read_bytes()
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self: False if self == quarantine else real_exists(self))
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 1
    monkeypatch.undo()
    assert (fx / "manifest.json").read_bytes() == original
    assert (fx / "assets" / f"{A2}.png").exists() and (fx / "assets" / f"{A1}.png").exists()
    assert [p.name for p in quarantine.iterdir()] == ["theirs.txt"]
    assert not list(fx.glob("manifest-pruned-*.json"))


class _FailingWrite:
    """File wrapper whose write fails after the real exclusive open succeeded."""

    def __init__(self, fh):
        self._fh = fh

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._fh.close()
        return False

    def write(self, data):
        self._fh.write(b"partial")
        raise OSError("disk full")

    def close(self):
        self._fh.close()


def _fail_manifest_writes(monkeypatch):
    real_open = open

    def fake_open(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        if "x" in mode and "manifest" in Path(path).name and not str(path).endswith("prune-lock"):
            return _FailingWrite(fh)
        return fh

    monkeypatch.setattr(tool, "open", fake_open, raising=False)


def test_prune_apply_in_place_write_failure_leaves_original_manifest_and_no_temp(tmp_path, monkeypatch):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    original = (fx / "manifest.json").read_bytes()
    _fail_manifest_writes(monkeypatch)
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 1
    monkeypatch.undo()
    assert (fx / "manifest.json").read_bytes() == original
    assert sorted(p.name for p in fx.iterdir()) == ["assets", "manifest.json", "world.json"]
    assert (fx / "assets" / f"{A2}.png").exists()


def test_prune_apply_new_target_write_failure_leaves_no_partial_manifest(tmp_path, monkeypatch):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    _fail_manifest_writes(monkeypatch)
    assert tool.main(prune_args(fx, "--apply")) == 1
    monkeypatch.undo()
    assert sorted(p.name for p in fx.iterdir()) == ["assets", "manifest.json", "world.json"]
    assert (fx / "assets" / f"{A2}.png").exists()


def test_prune_apply_refuses_when_lock_file_exists(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    lock = fx / "manifest.json.prune-lock"
    lock.write_text("other run", encoding="utf-8")
    original = (fx / "manifest.json").read_bytes()
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 1
    assert lock.read_text(encoding="utf-8") == "other run"
    assert (fx / "manifest.json").read_bytes() == original
    assert (fx / "assets" / f"{A2}.png").exists() and not list(fx.glob("assets-pruned-*"))


def test_prune_apply_removes_its_lock_when_done(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    assert tool.main(prune_args(fx, "--apply")) == 0
    assert not (fx / "manifest.json.prune-lock").exists()


def test_prune_in_place_keeps_a_style_reference_asset_and_removes_an_unreferenced_one(tmp_path):
    # Layout shape: what `extract` writes. Manifest kind `style_reference` and the field
    # `artStyle.<portion>.style_reference` are shown by docs/target-system.md (the Art Style fields).
    style_id, loose_id = A1, A2
    fx = tmp_path / "fx"
    (fx / "assets").mkdir(parents=True)
    for aid in (style_id, loose_id):
        (fx / "assets" / f"{aid}.webp").write_bytes(b"webp-" + aid.encode())
    world = {"characters": [], "moods": [],
             "artStyle": {"sprite": {"style_prefix": "x", "style_reference": f"asset://sandboxWorldAssets/{style_id}"}}}
    manifest = {
        "format": "sandbox-world", "worldName": "T", "exportedAt": "2026-12-22T10:00:00.000Z",
        "counts": {"characters": 0, "moods": 0, "bundledAudio": 0, "bundledAssets": 2}, "bundledMusic": [],
        "bundledAssets": [{"id": style_id, "path": f"assets/{style_id}.webp", "mime": "image/webp", "kind": "style_reference"},
                          {"id": loose_id, "path": f"assets/{loose_id}.webp", "mime": "image/webp", "kind": "character_sprite"}],
        "missingAssets": 0}
    (fx / "world.json").write_text(json.dumps(world, indent=2), encoding="utf-8", newline="\n")
    (fx / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")

    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 0

    kept = json.loads((fx / "manifest.json").read_text(encoding="utf-8"))
    assert [(a["id"], a["kind"]) for a in kept["bundledAssets"]] == [(style_id, "style_reference")]
    assert (fx / "assets" / f"{style_id}.webp").is_file()
    assert not (fx / "assets" / f"{loose_id}.webp").exists()
    after = json.loads((fx / "world.json").read_text(encoding="utf-8"))
    assert after["artStyle"]["sprite"]["style_reference"] == f"asset://sandboxWorldAssets/{style_id}"


