"""Tests for sbworld_tool.py: the .sbworld extract and prune tool (archives are built by the release command).

Run: python -m pytest tests/test_sbworld_tool.py
"""
import json
import os
import subprocess
import sys
import warnings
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
    assert (fx / "assets" / f"{A2}.png").exists() and (fx / "assets" / f"{A1}.png").exists()
    assert not list(fx.glob("assets-pruned-*"))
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


def check_mode_descriptions(text):
    """The opening description says what each writing mode of prune does."""
    joined = " ".join(text.split())
    default, rest = joined.split("--apply writes", 1)[1].split("--apply --in-place is", 1)
    in_place = rest.split("No picture content", 1)[0]
    assert "dated manifest beside the manifest and moves no picture" in default, default
    assert "replaces the manifest" in in_place and "renames each dropped picture" in in_place, in_place
    assert "into assets-pruned-" in in_place, in_place
    assert "nothing existing is overwritten" not in joined


def test_the_description_and_help_say_what_each_prune_mode_does(capsys, monkeypatch):
    # The behaviour they describe is held by the two tests above.
    check_mode_descriptions(tool.__doc__)
    text = ("--apply writes a new, dated manifest beside the manifest and moves no picture. "
            "--apply --in-place is the one mode that copies pictures into assets-pruned-<time>/, "
            "replaces the manifest and renames each dropped picture. No picture content leaves.")
    check_mode_descriptions(text)
    for old, new in (("moves no picture", "moves the dropped pictures"),
                     ("replaces the manifest", "keeps the manifest"),
                     ("assets-pruned-<time>/", "the original assets folder")):
        assert old in text
        with pytest.raises(AssertionError):
            check_mode_descriptions(text.replace(old, new))
    # A fixed width, or the terminal's own decides where the help text wraps.
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit):
        tool.main(["prune", "--help"])
    printed = " ".join(capsys.readouterr().out.split())
    assert "without --in-place a new dated file, and no picture moves" in printed
    assert "with --apply, replace the manifest and move dropped pictures" in printed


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


# ------------------------------------------------------------ extract: member lists, damage, partial folders

def write_zip(path: Path, members) -> Path:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # a repeated name is the point of one case
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
            for name, data in members:
                z.writestr(name, data)
    return path


GOOD = [("manifest.json", b"{}"), ("world.json", b"{}"), ("assets/", b""), ("assets/a.png", b"one")]

BAD_LISTS = {
    "empty": [],
    "pictures-only": [("assets/a.png", b"one")],
    "two-world-files": GOOD + [("world.json", b"{}")],
    "no-assets-entry": [m for m in GOOD if m[0] != "assets/"],
    "names-differ-in-case": GOOD + [("assets/A.png", b"two")],
}


def one_error(capsys) -> str:
    err = capsys.readouterr().err
    lines = err.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("error: ") and "Traceback" not in err, err
    return lines[0]


@pytest.mark.parametrize("case", sorted(BAD_LISTS))
def test_extract_refuses_a_bad_member_list(tmp_path, capsys, case):
    out = write_zip(tmp_path / "a.sbworld", BAD_LISTS[case])
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    one_error(capsys)
    assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]


def test_extract_damaged_member_leaves_no_folder_and_a_second_run_works(tmp_path, capsys):
    out = write_zip(tmp_path / "a.sbworld", GOOD[:3] + [("assets/a.png", b"PICTUREBYTES")])
    out.write_bytes(out.read_bytes().replace(b"PICTUREBYTES", b"PICTUREBYTEZ"))
    ex = tmp_path / "ex"
    assert tool.main(["extract", str(out), "--into", str(ex)]) == 1
    one_error(capsys)
    assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]
    write_zip(out, GOOD)
    assert tool.main(["extract", str(out), "--into", str(ex)]) == 0
    assert (ex / "assets" / "a.png").read_bytes() == b"one"


def test_extract_refuses_a_file_that_is_not_a_zip(tmp_path, capsys):
    out = tmp_path / "a.sbworld"
    out.write_bytes(b"not a zip")
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    one_error(capsys)
    assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]


def test_control_clean_round_trip_members_are_byte_equal(tmp_path):
    members = [("manifest.json", b'{"a": 1}\r\n'), ("world.json", '{"n": "é"}\n'.encode()),
               ("assets/", b""), ("assets/a.png", bytes(range(256)))]
    out = write_zip(tmp_path / "a.sbworld", members)
    ex = tmp_path / "ex"
    assert tool.main(["extract", str(out), "--into", str(ex)]) == 0
    for name, data in members:
        if name != "assets/":
            assert (ex / name).read_bytes() == data
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.sbworld", "ex"]


# ------------------------------------------------------------ prune: malformed input

def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None) for p in root.rglob("*")}


def edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")


def _drop_all_assets(fx):
    edit_json(fx / "manifest.json", lambda m: m.pop("bundledAssets"))
    for p in (fx / "assets").iterdir():
        p.unlink()


MALFORMED = {
    "world-not-json": lambda fx: (fx / "world.json").write_bytes(b"{nope"),
    "world-not-utf8": lambda fx: (fx / "world.json").write_bytes(b"\xff\xfe\x00"),
    "manifest-not-json": lambda fx: (fx / "manifest.json").write_bytes(b"{nope"),
    "world-is-a-list": lambda fx: (fx / "world.json").write_bytes(b"[]"),
    "manifest-is-a-list": lambda fx: (fx / "manifest.json").write_bytes(b"[]"),
    "bundled-null": lambda fx: edit_json(fx / "manifest.json", lambda m: m.update(bundledAssets=None)),
    "entry-without-id": lambda fx: edit_json(fx / "manifest.json", lambda m: m["bundledAssets"][0].pop("id")),
    "no-bundled-list": _drop_all_assets,
    "counts-is-text": lambda fx: edit_json(fx / "manifest.json", lambda m: m.update(counts="two")),
    "characters-is-text": lambda fx: edit_json(fx / "world.json", lambda w: w.update(characters="x")),
    "moods-is-null": lambda fx: edit_json(fx / "world.json", lambda w: w.update(moods=None)),
}


@pytest.mark.parametrize("apply", [(), ("--apply",)], ids=["dry", "apply"])
@pytest.mark.parametrize("case", sorted(MALFORMED))
def test_prune_refuses_malformed_input(tmp_path, capsys, case, apply):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    MALFORMED[case](fx)
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *apply)) == 1
    one_error(capsys)
    assert snapshot(fx) == before


def test_control_new_manifest_counts_the_lists(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 0
    counts = json.loads((fx / "manifest.json").read_text(encoding="utf-8"))["counts"]
    assert counts["characters"] == 1 and counts["moods"] == 1


def test_prune_entry_without_kind_is_listed_and_pruned(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    edit_json(fx / "manifest.json", lambda m: m["bundledAssets"][1].pop("kind"))
    assert tool.main(prune_args(fx)) == 0
    assert any(A2 in line and "no kind" in line for line in capsys.readouterr().out.splitlines())
    assert tool.main(prune_args(fx, "--apply", "--in-place")) == 0
    assert not (fx / "assets" / f"{A2}.png").exists()


# ------------------------------------------------------------ prune: modes

def test_prune_apply_refuses_a_world_file_that_names_no_asset(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(), missing=0)
    before = snapshot(fx)
    assert tool.main(prune_args(fx)) == 0
    assert A1 in capsys.readouterr().out
    for mode in (("--apply",), ("--apply", "--in-place")):
        assert tool.main(prune_args(fx, *mode)) == 1
        one_error(capsys)
        assert snapshot(fx) == before


def test_prune_default_mode_says_it_moved_nothing(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    before = snapshot(fx)
    assert tool.main(prune_args(fx, "--apply")) == 0
    out = capsys.readouterr().out
    assert "no picture moved" in out and "moved to" not in out
    after = snapshot(fx)
    new = set(after) - set(before)
    assert len(new) == 1 and {k: after[k] for k in before} == before


def test_prune_default_mode_name_taken_at_publication(tmp_path, monkeypatch, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    real_publish = tool.publish_new
    reached = []

    def taken(temp, final):
        Path(final).write_bytes(b"theirs")
        reached.append(Path(final))
        return real_publish(temp, final)

    before = snapshot(fx)
    monkeypatch.setattr(tool, "publish_new", taken)
    assert tool.main(prune_args(fx, "--apply")) == 1
    monkeypatch.undo()
    assert len(reached) == 1 and reached[0].read_bytes() == b"theirs"
    one_error(capsys)
    reached[0].unlink()
    assert snapshot(fx) == before


def test_prune_default_mode_without_hard_links_publishes_nothing(tmp_path, monkeypatch, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    before = snapshot(fx)
    reached = []

    def no_links(src, dst):
        reached.append(dst)
        raise OSError("links are not supported here")

    monkeypatch.setattr(tool.os, "link", no_links)
    assert tool.main(prune_args(fx, "--apply")) == 1
    monkeypatch.undo()
    assert reached
    assert str(fx) in one_error(capsys)
    assert snapshot(fx) == before


# ------------------------------------------------------------ prune: stopped and racing in-place runs

IN_PLACE = ("--apply", "--in-place")


def three(tmp_path):
    return make_fixture(tmp_path / "fx", ids=(A1, A2, A3), referenced=(A1,), missing=0)


def png(i):
    return b"png-" + i.encode()


def quarantines(fx):
    return sorted(fx.glob("assets-pruned-*"))


def failing_at(monkeypatch, name, number, before_raise=None):
    """Wrap one of the tool's step functions so that its Nth call fails; returns the call list."""
    real = getattr(tool, name)
    calls = []

    def wrapper(*args, **kwargs):
        calls.append(args)
        if len(calls) == number:
            if before_raise:
                before_raise(calls)
            raise OSError("injected failure")
        return real(*args, **kwargs)

    monkeypatch.setattr(tool, name, wrapper)
    return calls


def test_in_place_failure_at_the_second_copy_changes_nothing(tmp_path, monkeypatch):
    fx = three(tmp_path)
    before = snapshot(fx)
    calls = failing_at(monkeypatch, "copy_checked", 2)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert len(calls) == 2
    assert snapshot(fx) == before


def test_in_place_changed_copy_is_kept_and_named(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)

    def change_first(calls):  # calls: manifest copy, first picture, second picture
        Path(calls[1][1]).write_bytes(b"somebody else")

    calls = failing_at(monkeypatch, "copy_checked", 3, change_first)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert len(calls) == 3
    [q] = quarantines(fx)
    copy = Path(calls[1][1])
    assert [p.name for p in q.iterdir()] == [copy.name] and copy.read_bytes() == b"somebody else"
    line = one_error(capsys)
    assert copy.name in line and q.name in line
    after = snapshot(fx)
    assert {k: after[k] for k in before} == before
    assert set(after) - set(before) == {q.name, f"{q.name}/{copy.name}"}


def test_in_place_temporary_manifest_write_failure(tmp_path, monkeypatch):
    fx = three(tmp_path)
    before = snapshot(fx)
    original = (fx / "manifest.json").read_bytes()
    seen = []
    real_open = open

    def fake_open(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        if "x" in mode and Path(path).name.startswith("manifest.json.tmp-"):
            seen.append([(q / "manifest.before-prune.json").read_bytes() for q in quarantines(fx)])
            return _FailingWrite(fh)
        return fh

    monkeypatch.setattr(tool, "open", fake_open, raising=False)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    assert seen == [[original]]
    assert snapshot(fx) == before


def test_in_place_temporary_manifest_name_taken(tmp_path, monkeypatch):
    fx = three(tmp_path)
    monkeypatch.setattr(tool, "stamp", lambda: "fixed")
    (fx / "manifest.json.tmp-fixed").write_bytes(b"theirs")
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert snapshot(fx) == before


def test_two_runs_on_one_assets_folder_with_different_manifests(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    other_manifest = fx / "other-manifest.json"
    other_manifest.write_bytes((fx / "manifest.json").read_bytes())
    other_world = fx / "other-world.json"
    other_world.write_bytes((fx / "world.json").read_bytes())
    edit_json(other_world, lambda w: w.update(characters=[{"x": f"asset://sandboxWorldAssets/{i}"} for i in (A1, A2)]))
    second = ["prune", "--world", str(other_world), "--manifest", str(other_manifest), "--assets", str(fx / "assets"),
              *IN_PLACE]
    real_take = tool.take_locks
    inner = []

    def first_run_goes_in_between(*args):
        monkeypatch.setattr(tool, "take_locks", real_take)
        inner.append(tool.main(prune_args(fx, *IN_PLACE)))
        return real_take(*args)

    original = other_manifest.read_bytes()
    monkeypatch.setattr(tool, "take_locks", first_run_goes_in_between)
    assert tool.main(second) == 1
    assert inner == [0]
    assert "manifest entries have no file" in capsys.readouterr().err
    assert other_manifest.read_bytes() == original
    assert [p.name for p in (fx / "assets").iterdir()] == [f"{A1}.png"]
    assert len(quarantines(fx)) == 1
    assert not list(fx.glob("*.prune-lock"))


def test_control_the_second_of_two_runs_alone_completes(tmp_path):
    fx = three(tmp_path)
    other_manifest = fx / "other-manifest.json"
    other_manifest.write_bytes((fx / "manifest.json").read_bytes())
    other_world = fx / "other-world.json"
    other_world.write_bytes((fx / "world.json").read_bytes())
    edit_json(other_world, lambda w: w.update(characters=[{"x": f"asset://sandboxWorldAssets/{i}"} for i in (A1, A2)]))
    assert tool.main(["prune", "--world", str(other_world), "--manifest", str(other_manifest),
                      "--assets", str(fx / "assets"), *IN_PLACE]) == 0
    assert sorted(p.name for p in (fx / "assets").iterdir()) == [f"{A1}.png", f"{A2}.png"]


def finish_by_hand(fx, q):
    listed = {a["path"].split("/")[1] for a in json.loads((fx / "manifest.json").read_bytes())["bundledAssets"]}
    for picture in (fx / "assets").iterdir():
        if picture.name not in listed:
            assert (q / picture.name).read_bytes() == picture.read_bytes()
            picture.unlink()


def test_in_place_failure_at_the_second_take_out_and_finish_by_hand(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    original = (fx / "manifest.json").read_bytes()
    calls = failing_at(monkeypatch, "take_out", 2)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    assert len(calls) == 2
    [q] = quarantines(fx)
    line = one_error(capsys)
    assert q.name in line and "manifest.before-prune.json" in line
    assert [a["id"] for a in json.loads((fx / "manifest.json").read_bytes())["bundledAssets"]] == [A1]
    assert not list(fx.glob("*.prune-lock"))
    assert not (fx / "assets" / f"{A2}.png").exists() and (q / f"{A2}.png").read_bytes() == png(A2)
    assert (fx / "assets" / f"{A3}.png").read_bytes() == png(A3)
    assert tool.main(prune_args(fx)) == 1
    assert q.name in one_error(capsys)
    finish_by_hand(fx, q)
    assert tool.main(prune_args(fx)) == 0
    assert "0 assets would be removed" in capsys.readouterr().out
    assert [p.name for p in (fx / "assets").iterdir()] == [f"{A1}.png"]
    assert (q / f"{A2}.png").read_bytes() == png(A2) and (q / f"{A3}.png").read_bytes() == png(A3)
    assert (q / "manifest.before-prune.json").read_bytes() == original


def test_a_quarantine_folder_of_another_run_is_named_with_the_comparison(tmp_path, capsys):
    fx = three(tmp_path)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0
    [q] = quarantines(fx)
    (fx / "assets" / "added.png").write_bytes(b"new picture")
    before = snapshot(fx)
    capsys.readouterr()
    for mode in ((), ("--apply",)):
        assert tool.main(prune_args(fx, *mode)) == 1
        line = one_error(capsys)
        assert q.name in line and "cannot tell" in line and "compare" in line and "no equal copy stays" in line
        assert snapshot(fx) == before


@pytest.mark.parametrize("changed", ["copy", "picture"])
def test_in_place_change_after_the_check_stops_the_take_out(tmp_path, monkeypatch, capsys, changed):
    fx = three(tmp_path)
    real_take_out = tool.take_out
    calls = []

    def change_then_take(picture, copy):
        calls.append(picture)
        if len(calls) == 2:
            Path(copy if changed == "copy" else picture).write_bytes(b"somebody else")
        return real_take_out(picture, copy)

    monkeypatch.setattr(tool, "take_out", change_then_take)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert len(calls) == 2
    [q] = quarantines(fx)
    picture, copy = fx / "assets" / f"{A3}.png", q / f"{A3}.png"
    assert copy.read_bytes() == (b"somebody else" if changed == "copy" else png(A3))
    assert picture.read_bytes() == (b"somebody else" if changed == "picture" else png(A3))
    line = one_error(capsys)
    assert q.name in line and picture.name in line and "manifest.before-prune.json" in line


CHILD = '''
import os, sys
sys.path.insert(0, sys.argv[1])
import sbworld_tool as tool
step = sys.argv[2]
calls = []

def counting(name, number, after=False):
    real = getattr(tool, name)
    def wrapper(*a, **k):
        calls.append(1)
        if len(calls) == number and not after:
            os._exit(77)
        result = real(*a, **k)
        if len(calls) == number:
            os._exit(77)
        return result
    setattr(tool, name, wrapper)

if step == "second-copy":
    counting("copy_checked", 2)
elif step == "second-take-out":
    counting("take_out", 2)
elif step == "after-last-take-out":
    counting("take_out", 2, after=True)
elif step == "before-replace":
    real = os.replace
    def stop(src, dst):
        if os.path.basename(str(dst)) == "manifest.json":
            os._exit(77)
        return real(src, dst)
    tool.os.replace = stop
sys.exit(tool.main(sys.argv[3:]))
'''


def killed_run(fx, step):
    scripts = str(Path(tool.__file__).parent)
    done = subprocess.run([sys.executable, "-c", CHILD, scripts, step, *prune_args(fx, *IN_PLACE)],
                          capture_output=True, text=True)
    assert done.returncode == 77, done.stderr
    assert sorted(p.name for p in fx.glob("*.prune-lock")) == ["assets.prune-lock", "manifest.json.prune-lock"]


def unlock(fx, capsys):
    assert tool.main(prune_args(fx)) == 1
    assert "prune-lock" in one_error(capsys)
    for lock in fx.glob("*.prune-lock"):
        lock.unlink()


@pytest.mark.parametrize("step", ["second-copy", "before-replace"])
def test_killed_before_the_replace(tmp_path, monkeypatch, capsys, step):
    fx = three(tmp_path)
    before = snapshot(fx)
    killed_run(fx, step)
    assert {k: v for k, v in snapshot(fx).items() if k in before} == before
    [first] = quarantines(fx)
    left = snapshot(first)
    unlock(fx, capsys)
    monkeypatch.setattr(tool, "stamp", lambda: "29991231-235959")
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0
    assert snapshot(first) == left


def test_killed_at_the_second_take_out_and_undo_by_hand(tmp_path, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)
    assert tool.main(prune_args(fx)) == 0
    listed = capsys.readouterr().out
    killed_run(fx, "second-take-out")
    unlock(fx, capsys)
    [q] = quarantines(fx)
    assert tool.main(prune_args(fx)) == 1
    assert q.name in one_error(capsys)
    (fx / "manifest.json").write_bytes((q / "manifest.before-prune.json").read_bytes())
    os.replace(q / f"{A2}.png", fx / "assets" / f"{A2}.png")
    assert {k: v for k, v in snapshot(fx).items() if k in before} == before
    assert tool.main(prune_args(fx)) == 0
    assert capsys.readouterr().out == listed


def test_killed_after_the_last_take_out(tmp_path, capsys):
    fx = three(tmp_path)
    killed_run(fx, "after-last-take-out")
    unlock(fx, capsys)
    assert tool.main(prune_args(fx)) == 0
    assert "0 assets would be removed" in capsys.readouterr().out
    tool.check_asset_files(json.loads((fx / "manifest.json").read_bytes()), fx / "assets")


@pytest.mark.parametrize("spelling", ["assets", "assets/../assets"])
def test_assets_lock_stops_a_run_with_another_manifest(tmp_path, capsys, spelling):
    fx = three(tmp_path)
    (fx / "other-manifest.json").write_bytes((fx / "manifest.json").read_bytes())
    (fx / "assets.prune-lock").write_bytes(b"other run")
    before = snapshot(fx)
    assert tool.main(["prune", "--world", str(fx / "world.json"), "--manifest", str(fx / "other-manifest.json"),
                      "--assets", str(fx / spelling), *IN_PLACE]) == 1
    assert "assets.prune-lock" in one_error(capsys)
    assert snapshot(fx) == before


def test_assets_lock_taken_after_the_look_removes_the_manifest_lock_again(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)
    real_take = tool.take_locks
    reached = []

    def another_run_locks_first(*args):
        reached.append(1)
        (fx / "assets.prune-lock").write_bytes(b"other run")
        return real_take(*args)

    monkeypatch.setattr(tool, "take_locks", another_run_locks_first)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert reached
    assert "assets.prune-lock" in one_error(capsys)
    assert not (fx / "manifest.json.prune-lock").exists()
    assert (fx / "assets.prune-lock").read_bytes() == b"other run"
    (fx / "assets.prune-lock").unlink()
    assert snapshot(fx) == before


@pytest.mark.parametrize("name", ["assets.prune-lock", "manifest.json.prune-lock"])
def test_dry_run_refuses_while_a_lock_exists(tmp_path, capsys, name):
    fx = three(tmp_path)
    (fx / name).write_bytes(b"other run")
    before = snapshot(fx)
    assert tool.main(prune_args(fx)) == 1
    assert name in one_error(capsys)
    assert snapshot(fx) == before


def test_in_place_asset_named_manifest_json_does_not_collide(tmp_path):
    fx = three(tmp_path)
    edit_json(fx / "manifest.json", lambda m: m["bundledAssets"].append(
        {"id": "manifest", "path": "assets/manifest.json", "kind": "x"}))
    (fx / "assets" / "manifest.json").write_bytes(b"a picture")
    original = (fx / "manifest.json").read_bytes()
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0
    [q] = quarantines(fx)
    assert (q / "manifest.json").read_bytes() == b"a picture"
    assert (q / "manifest.before-prune.json").read_bytes() == original


@pytest.mark.parametrize("change", ["content", "line-ends"])
def test_in_place_second_writer_of_the_manifest(tmp_path, monkeypatch, change):
    fx = three(tmp_path)
    original = (fx / "manifest.json").read_bytes()
    theirs = original + b" " if change == "content" else original.replace(b"\n", b"\r\n")
    pictures = snapshot(fx / "assets")
    real_copy = tool.copy_checked
    reached = []

    def second_writer(*args, **kwargs):
        if not reached:
            reached.append(1)
            result = real_copy(*args, **kwargs)
            (fx / "manifest.json").write_bytes(theirs)
            return result
        return real_copy(*args, **kwargs)

    monkeypatch.setattr(tool, "copy_checked", second_writer)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert reached
    assert (fx / "manifest.json").read_bytes() == theirs
    assert snapshot(fx / "assets") == pictures


def test_in_place_keeps_the_old_manifest_with_its_line_ends(tmp_path):
    fx = three(tmp_path)
    crlf = (fx / "manifest.json").read_bytes().replace(b"\n", b"\r\n")
    (fx / "manifest.json").write_bytes(crlf)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0
    [q] = quarantines(fx)
    assert (q / "manifest.before-prune.json").read_bytes() == crlf
    assert b"\r" not in (fx / "manifest.json").read_bytes()


# ------------------------------------------------------------ prune: values a rewrite or a scan would lose

def replace_bytes(path: Path, old: bytes, new: bytes) -> None:
    data = path.read_bytes()
    assert old in data
    path.write_bytes(data.replace(old, new, 1))


@pytest.mark.parametrize("name,old,new", [
    ("manifest.json", b'"format": "sandbox-world",', b'"format": "sandbox-world", "format": "sandbox-world",'),
    ("manifest.json", b'"mime": "image/png",', b'"mime": "image/png", "mime": "image/png",'),
    ("world.json", b'"moods": [', b'"moods": [], "moods": ['),
], ids=["manifest-top", "manifest-nested", "world"])
def test_prune_refuses_a_repeated_key(tmp_path, capsys, name, old, new):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    replace_bytes(fx / name, old, new)
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert "repeated key" in one_error(capsys)
    assert snapshot(fx) == before


@pytest.mark.parametrize("number", [b"0.123456789012345678", b"1e400", b"NaN", b"-Infinity"])
def test_prune_refuses_a_number_the_rewrite_would_change(tmp_path, capsys, number):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    replace_bytes(fx / "manifest.json", b'"bundledMusic": []', b'"bundledMusic": [' + number + b']')
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert "number" in one_error(capsys)
    assert snapshot(fx) == before


def test_control_prune_accepts_a_number_that_only_changes_spelling(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    replace_bytes(fx / "manifest.json", b'"bundledMusic": []', b'"bundledMusic": [1.0, 1.00, 1e2, 0.1]')
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0


def test_prune_keeps_a_picture_referenced_with_an_escaped_slash(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1, A2), missing=0)
    plain = f"asset://sandboxWorldAssets/{A2}".encode()
    replace_bytes(fx / "world.json", plain, plain.replace(b"/", b"\\/"))
    assert tool.main(prune_args(fx)) == 0
    assert "0 assets would be removed" in capsys.readouterr().out


def test_prune_stops_when_the_saved_manifest_changes_before_the_replace(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    original = (fx / "manifest.json").read_bytes()
    pictures = snapshot(fx / "assets")
    real_copy = tool.copy_checked
    calls = []

    def change_saved(*args):
        calls.append(args)
        result = real_copy(*args)
        if len(calls) == 2:
            Path(calls[0][1]).write_bytes(b"somebody else")
        return result

    monkeypatch.setattr(tool, "copy_checked", change_saved)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert len(calls) == 3
    assert "manifest.before-prune.json" in one_error(capsys)
    assert (fx / "manifest.json").read_bytes() == original
    assert snapshot(fx / "assets") == pictures


def test_a_file_at_a_copy_name_stays_when_the_source_cannot_be_read(tmp_path, monkeypatch):
    fx = three(tmp_path)
    monkeypatch.setattr(tool, "stamp", lambda: "fixed")
    source, theirs = fx / "assets" / f"{A2}.png", fx / "assets-pruned-fixed" / f"{A2}.png"
    real_read = Path.read_bytes
    reached = []

    def unreadable_once(self):
        if self == source and not reached:
            reached.append(1)
            theirs.write_bytes(png(A2))  # equal bytes, written by another writer
            raise OSError("injected failure")
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", unreadable_once)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    assert reached and theirs.read_bytes() == png(A2)


@pytest.mark.parametrize("key", ["characters", "moods"])
def test_prune_refuses_a_counted_list_the_world_file_lacks(tmp_path, capsys, key):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    if key == "characters":  # keep one reference, so that the all-assets refusal is not what stops the run
        edit_json(fx / "world.json", lambda w: w.update(cover=f"asset://sandboxWorldAssets/{A1}"))
    edit_json(fx / "world.json", lambda w: w.pop(key))
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert key in one_error(capsys)
    assert snapshot(fx) == before


def test_control_prune_accepts_a_missing_list_counted_as_zero(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    edit_json(fx / "world.json", lambda w: w.pop("moods"))
    edit_json(fx / "manifest.json", lambda m: m["counts"].update(moods=0))
    assert tool.main(prune_args(fx, *IN_PLACE)) == 0


@pytest.mark.parametrize("apply", [(), IN_PLACE], ids=["dry", "in-place"])
def test_prune_refuses_a_folder_in_place_of_a_picture(tmp_path, capsys, apply):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    (fx / "assets" / f"{A1}.png").unlink()
    (fx / "assets" / f"{A1}.png").mkdir()
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *apply)) == 1
    assert "not a file" in one_error(capsys)
    assert snapshot(fx) == before


def test_the_recovery_text_does_not_claim_to_know_where_a_differing_picture_came_from():
    for text in (tool.WAYS_OUT, tool.__doc__):
        assert "did not come from that run" not in text and "cannot tell why" in text


# ------------------------------------------------------------ malformed input ends in one error line

def test_prune_manifest_argument_that_is_a_folder_dot(tmp_path, capsys):
    fx = three(tmp_path)
    assert tool.main(["prune", "--world", str(fx / "world.json"), "--manifest", ".",
                      "--assets", str(fx / "assets"), *IN_PLACE]) == 1
    one_error(capsys)


@pytest.mark.parametrize("apply", [("--apply",), IN_PLACE], ids=["new-file", "in-place"])
def test_prune_refuses_a_lone_surrogate_in_the_manifest(tmp_path, capsys, apply):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    edit_json(fx / "manifest.json", lambda m: m.update(worldName="\ud800"))
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *apply)) == 1
    one_error(capsys)
    assert snapshot(fx) == before


def test_prune_refuses_an_assets_folder_that_cannot_be_listed(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)
    real_iterdir = Path.iterdir
    reached = []

    def denied(self):
        if self.name == "assets":
            reached.append(1)
            raise PermissionError("injected failure")
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", denied)
    assert tool.main(prune_args(fx)) == 1
    monkeypatch.undo()
    assert reached
    one_error(capsys)
    assert snapshot(fx) == before


def patched_zip(path: Path, members, old: bytes, new: bytes) -> Path:
    """A zip whose stored member name is changed after writing; zipfile would not write such a name itself."""
    write_zip(path, members)
    data = path.read_bytes()
    assert data.count(old) == 2 and len(old) == len(new)  # local header and central directory
    path.write_bytes(data.replace(old, new))
    return path


@pytest.mark.parametrize("members,old,new", [
    (GOOD[:3] + [("assets/é.png", b"x")], "é".encode(), b"\xff\xfe"),
    ([GOOD[0], ("world.jsonQQ", b"{}"), *GOOD[2:]], b"world.jsonQQ", b"world.json\x00Q"),
    ([*GOOD[:2], ("assets_", b""), GOOD[3]], b"assets_", b"assets\\"),
], ids=["name-not-utf8", "name-with-null", "name-with-backslash"])
def test_extract_refuses_a_member_name_that_is_not_plain(tmp_path, capsys, members, old, new):
    out = patched_zip(tmp_path / "a.sbworld", members, old, new)
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    one_error(capsys)
    assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]


# ------------------------------------------------------------ extract: another writer in the temporary folder

@pytest.mark.parametrize("theirs,then_fail", [("theirs.txt", True), ("world.json", False)],
                         ids=["extra-file", "member-name"])
def test_extract_keeps_a_file_it_did_not_create(tmp_path, monkeypatch, capsys, theirs, then_fail):
    out = write_zip(tmp_path / "a.sbworld", GOOD)
    real_read = zipfile.ZipFile.read
    reached = []

    def other_writer(self, member, *args):
        if getattr(member, "filename", member) == ("assets/a.png" if then_fail else "world.json"):
            [partial] = tmp_path.glob("ex.partial-*")
            (partial / theirs).write_bytes(b"theirs")
            reached.append(partial)
            if then_fail:
                raise OSError("injected failure")
        return real_read(self, member, *args)

    monkeypatch.setattr(zipfile.ZipFile, "read", other_writer)
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    monkeypatch.undo()
    [partial] = reached
    assert (partial / theirs).read_bytes() == b"theirs"
    assert [p.name for p in partial.rglob("*")] == [theirs]
    assert partial.name in one_error(capsys)
    assert not (tmp_path / "ex").exists()


@pytest.mark.parametrize("how", ["replaced", "rewritten", "folder"])
def test_extract_keeps_what_another_writer_put_in_place_of_its_file(tmp_path, monkeypatch, capsys, how):
    out = write_zip(tmp_path / "a.sbworld", GOOD)
    real_read = zipfile.ZipFile.read
    reached = []

    def other_writer(self, member, *args):
        if getattr(member, "filename", member) == "assets/a.png":
            [partial] = tmp_path.glob("ex.partial-*")
            target = partial / "world.json"
            if how != "rewritten":
                target.unlink()
            if how == "folder":
                target.mkdir()
            else:
                target.write_bytes(b"somebody else")
            reached.append(target)
            raise OSError("injected failure")
        return real_read(self, member, *args)

    monkeypatch.setattr(zipfile.ZipFile, "read", other_writer)
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    monkeypatch.undo()
    [target] = reached
    assert target.is_dir() if how == "folder" else target.read_bytes() == b"somebody else"
    assert target.parent.name in one_error(capsys)


# ------------------------------------------------------------ extract: damage of every kind

def assert_extract_refused(tmp_path, capsys, out):
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    one_error(capsys)
    assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]


@pytest.mark.parametrize("damage", ["not-empty", "bad-checksum", "header-name"])
def test_extract_refuses_a_damaged_assets_member(tmp_path, capsys, damage):
    data = b"" if damage == "header-name" else b"DIRECTORYBYTES"
    out = write_zip(tmp_path / "a.sbworld", [*GOOD[:2], ("assets/", data)])
    if damage == "bad-checksum":
        out.write_bytes(out.read_bytes().replace(b"DIRECTORYBYTES", b"DIRECTORYBYTEZ"))
    elif damage == "header-name":  # the first occurrence is the local header
        out.write_bytes(out.read_bytes().replace(b"assets/", b"assetz/", 1))
    assert_extract_refused(tmp_path, capsys, out)


@pytest.mark.parametrize("method", [m for m in ("ZIP_STORED", "ZIP_DEFLATED", "ZIP_BZIP2", "ZIP_LZMA",
                                                "ZIP_ZSTANDARD") if hasattr(zipfile, m)])
def test_extract_refuses_or_keeps_the_bytes_of_a_member_damaged_at_any_offset(tmp_path, capsys, method):
    original = b"invented words " * 60
    good = tmp_path / "good.sbworld"
    with zipfile.ZipFile(good, "w", compression=getattr(zipfile, method)) as z:
        for name, data in GOOD[:3] + [("assets/a.png", original)]:
            z.writestr(name, data)
    with zipfile.ZipFile(good) as z:
        info = z.getinfo("assets/a.png")
    raw = good.read_bytes()
    at = info.header_offset
    start = at + 30 + int.from_bytes(raw[at + 26:at + 28], "little") + int.from_bytes(raw[at + 28:at + 30], "little")
    size = info.compress_size
    refused = 0
    for offset in sorted(o for o in {0, 1, 2, 4, 5, 6, 9, 12, size // 2, size - 1} if 0 <= o < size):
        folder = tmp_path / f"at-{offset}"
        folder.mkdir()
        bad = bytearray(raw)
        bad[start + offset] ^= 0xFF
        (folder / "a.sbworld").write_bytes(bytes(bad))
        code = tool.main(["extract", str(folder / "a.sbworld"), "--into", str(folder / "ex")])
        if code:
            assert code == 1, offset
            one_error(capsys)
            assert [p.name for p in folder.iterdir()] == ["a.sbworld"], offset
            refused += 1
        else:  # a few header bytes of a compressed stream carry no data
            capsys.readouterr()
            assert (folder / "ex" / "assets" / "a.png").read_bytes() == original, offset
    assert refused


@pytest.mark.parametrize("method", ["ZIP_DEFLATED", "ZIP_BZIP2", "ZIP_LZMA"])
def test_extract_refuses_a_damaged_compressed_member(tmp_path, capsys, method):
    out = tmp_path / "a.sbworld"
    with zipfile.ZipFile(out, "w", compression=getattr(zipfile, method)) as z:
        for name, data in GOOD:
            z.writestr(name, data)
    with zipfile.ZipFile(out) as z:
        info = z.getinfo("assets/a.png")
    raw = bytearray(out.read_bytes())
    at = info.header_offset
    start = at + 30 + int.from_bytes(raw[at + 26:at + 28], "little") + int.from_bytes(raw[at + 28:at + 30], "little")
    damaged = 4 if method == "ZIP_LZMA" else 0  # LZMA: the first byte of the decoder's properties
    raw[start + damaged] = 0xFF
    out.write_bytes(bytes(raw))
    assert_extract_refused(tmp_path, capsys, out)


def test_extract_refuses_a_member_name_that_ends_in_a_newline(tmp_path, capsys):
    out = write_zip(tmp_path / "a.sbworld", [*GOOD[:3], ("assets/a.png\n", b"one")])
    assert_extract_refused(tmp_path, capsys, out)


def test_prune_refuses_a_manifest_path_that_ends_in_a_newline(tmp_path, capsys):
    fx = three(tmp_path)
    edit_json(fx / "manifest.json", lambda m: m["bundledAssets"][0].update(path=f"assets/{A1}.png\n"))
    assert tool.main(prune_args(fx)) == 1
    assert "unexpected path" in one_error(capsys)


# ------------------------------------------------------------ prune: the temporary manifest

@pytest.mark.parametrize("apply,prefix", [(IN_PLACE, "manifest.json.tmp-"), (("--apply",), "manifest-pruned-")],
                         ids=["in-place", "new-file"])
def test_prune_does_not_publish_or_delete_a_changed_temporary_manifest(tmp_path, monkeypatch, capsys, apply, prefix):
    fx = three(tmp_path)
    before = snapshot(fx)
    real_write = tool.write_new
    reached = []

    def change_after(path, data):
        real_write(path, data)
        if path.name.startswith(prefix) and ".tmp-" in path.name:
            path.write_bytes(b"somebody else")
            reached.append(path)

    monkeypatch.setattr(tool, "write_new", change_after)
    assert tool.main(prune_args(fx, *apply)) == 1
    monkeypatch.undo()
    [temp] = reached
    assert temp.read_bytes() == b"somebody else" and temp.name in one_error(capsys)
    temp.unlink()
    assert snapshot(fx) == before


# ------------------------------------------------------------ prune: references, values, links

def test_referenced_ids_reads_only_the_decoded_text_of_a_parsed_file():
    raw = b'{"x": "asset://sandboxWorldAssets/A1\\u0032"}'
    assert tool.referenced_ids(raw) == {"A12"}


def test_control_referenced_ids_scans_text_that_does_not_parse():
    assert tool.referenced_ids(b"{ asset://sandboxWorldAssets/A1 ") == {"A1"}


@pytest.mark.parametrize("apply", [(), IN_PLACE], ids=["dry", "in-place"])
@pytest.mark.parametrize("constant", [b"NaN", b"Infinity", b"-Infinity"])
def test_prune_refuses_a_world_file_with_a_constant_that_is_not_json(tmp_path, capsys, constant, apply):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    replace_bytes(fx / "world.json", b'"moods": [', b'"n": ' + constant + b', "moods": [')
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *apply)) == 1
    assert constant.decode() in one_error(capsys)
    assert snapshot(fx) == before


@pytest.mark.parametrize("name", ["world.json", "manifest.json"])
def test_prune_accepts_or_refuses_a_number_beyond_decimal(tmp_path, capsys, name):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    number = b"1e-999999999999999999999999"
    replace_bytes(fx / name, b"{", b'{"n": ' + number + b",")
    before = snapshot(fx)
    if name == "world.json":  # control: the world file's numbers stay unchecked
        assert tool.main(prune_args(fx)) == 0
    else:
        assert tool.main(prune_args(fx, *IN_PLACE)) == 1
        assert "number" in one_error(capsys)
    assert snapshot(fx) == before


@pytest.mark.parametrize("key", ["characters", "moods"])
def test_prune_refuses_false_as_the_count_of_a_missing_list(tmp_path, capsys, key):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    edit_json(fx / "world.json", lambda w: w.update(cover=f"asset://sandboxWorldAssets/{A1}"))
    edit_json(fx / "world.json", lambda w: w.pop(key))
    edit_json(fx / "manifest.json", lambda m: m["counts"].update({key: False}))
    before = snapshot(fx)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert key in one_error(capsys)
    assert snapshot(fx) == before


@pytest.mark.parametrize("linked", [A1, A2], ids=["kept", "dropped"])
def test_prune_refuses_a_linked_picture_by_stand_in(tmp_path, monkeypatch, capsys, linked):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    before = snapshot(fx)
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == f"{linked}.png" or real(self))
    for mode in ((), IN_PLACE):
        assert tool.main(prune_args(fx, *mode)) == 1
        assert "symbolic link" in one_error(capsys)
    monkeypatch.undo()
    assert snapshot(fx) == before


def test_prune_refuses_a_linked_picture(tmp_path, capsys):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    kept = fx / "assets" / f"{A1}.png"
    kept.unlink()
    try:
        kept.symlink_to(f"{A2}.png")
    except OSError as exc:
        pytest.skip(f"this machine refuses symbolic links: {exc}")
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    assert "symbolic link" in one_error(capsys)
    assert (fx / "assets" / f"{A2}.png").is_file() and kept.is_file()


# ------------------------------------------------------------ prune: locks

def stubborn_locks(monkeypatch, *names):
    real = Path.unlink
    reached = []

    def refuse(self, *args, **kwargs):
        if self.name in names:
            reached.append(self.name)
            raise PermissionError("injected failure")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse)
    return reached


@pytest.mark.parametrize("name", ["assets.prune-lock", "manifest.json.prune-lock"])
@pytest.mark.parametrize("fails", [False, True], ids=["completed", "not-completed"])
def test_prune_reports_a_lock_it_cannot_remove_and_removes_the_other(tmp_path, monkeypatch, capsys, name, fails):
    fx = three(tmp_path)
    if fails:
        failing_at(monkeypatch, "copy_checked", 1)
    reached = stubborn_locks(monkeypatch, name)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    line = one_error(capsys)
    assert reached and name in line
    assert ("prune was not completed" if fails else "prune was completed") in line
    assert not fails or "injected failure" in line
    assert [p.name for p in fx.glob("*.prune-lock")] == [name]


def test_lock_that_cannot_be_removed_after_the_second_was_taken_is_reported(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    real_take = tool.take_locks

    def another_run_locks_first(*args):
        (fx / "assets.prune-lock").write_bytes(b"other run")
        return real_take(*args)

    monkeypatch.setattr(tool, "take_locks", another_run_locks_first)
    reached = stubborn_locks(monkeypatch, "manifest.json.prune-lock")
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    line = one_error(capsys)
    assert reached and "assets.prune-lock" in line and "manifest.json.prune-lock" in line


@pytest.mark.parametrize("lock", ["assets.prune-lock", "manifest.json.prune-lock"])
@pytest.mark.parametrize("gone", ["world.json", "manifest.json"])
def test_a_lock_is_reported_before_a_missing_file(tmp_path, capsys, lock, gone):
    fx = three(tmp_path)
    (fx / gone).unlink()
    (fx / lock).write_bytes(b"other run")
    assert tool.main(prune_args(fx)) == 1
    assert lock in one_error(capsys)


# ------------------------------------------------------------ extract: the last look before the rename

@pytest.mark.parametrize("how", ["removed", "rewritten"])
def test_extract_publishes_nothing_when_a_written_member_changed(tmp_path, monkeypatch, capsys, how):
    out = write_zip(tmp_path / "a.sbworld", GOOD)
    real_read = zipfile.ZipFile.read
    reached = []

    def other_writer(self, member, *args):
        if getattr(member, "filename", member) == "assets/a.png":  # world.json is written by now
            [partial] = tmp_path.glob("ex.partial-*")
            if how == "removed":
                (partial / "world.json").unlink()
            else:
                (partial / "world.json").write_bytes(b"somebody else")
            reached.append(partial)
        return real_read(self, member, *args)

    monkeypatch.setattr(zipfile.ZipFile, "read", other_writer)
    assert tool.main(["extract", str(out), "--into", str(tmp_path / "ex")]) == 1
    monkeypatch.undo()
    [partial] = reached
    assert "world.json" in one_error(capsys)
    assert not (tmp_path / "ex").exists()
    if how == "removed":
        assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]
    else:
        assert [p.name for p in partial.rglob("*")] == ["world.json"]
        assert (partial / "world.json").read_bytes() == b"somebody else"


@pytest.mark.parametrize("leftover", [False, True], ids=["cleaned", "other-file-stays"])
def test_extract_does_not_turn_a_programming_fault_into_its_own_error(tmp_path, monkeypatch, leftover):
    out = write_zip(tmp_path / "a.sbworld", GOOD)
    real_read = zipfile.ZipFile.read
    reached = []

    def faulty(self, member, *args):
        if getattr(member, "filename", member) == "assets/a.png":
            [partial] = tmp_path.glob("ex.partial-*")
            if leftover:
                (partial / "theirs.txt").write_bytes(b"theirs")
            reached.append(partial)
            raise AttributeError("injected fault")
        return real_read(self, member, *args)

    monkeypatch.setattr(zipfile.ZipFile, "read", faulty)
    with pytest.raises(AttributeError, match="injected fault"):
        tool.main(["extract", str(out), "--into", str(tmp_path / "ex")])
    monkeypatch.undo()
    [partial] = reached
    assert not (tmp_path / "ex").exists()
    if leftover:  # the cleanup ran: only what this run did not create is left
        assert [p.name for p in partial.rglob("*")] == ["theirs.txt"]
    else:
        assert [p.name for p in tmp_path.iterdir()] == ["a.sbworld"]


# ------------------------------------------------------------ prune: links at the saved and temporary manifest

def says_link(monkeypatch, match):
    real = Path.is_symlink
    reached = []

    def is_symlink(self):
        if match(self.name):
            reached.append(self)
            return True
        return real(self)

    monkeypatch.setattr(Path, "is_symlink", is_symlink)
    return reached


def test_prune_refuses_a_linked_saved_manifest_by_stand_in(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)
    reached = says_link(monkeypatch, lambda name: name == "manifest.before-prune.json")
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    assert reached and "manifest.before-prune.json" in one_error(capsys)
    assert snapshot(fx) == before


def test_prune_refuses_a_saved_manifest_replaced_by_a_link(tmp_path, monkeypatch, capsys):
    fx = three(tmp_path)
    before = snapshot(fx)
    real_copy = tool.copy_checked
    reached = []

    def link_after(source, copy, data, mine):
        real_copy(source, copy, data, mine)
        if copy.name == "manifest.before-prune.json":
            copy.unlink()
            try:
                copy.symlink_to(source.resolve())
            except OSError as exc:
                pytest.skip(f"this machine refuses symbolic links: {exc}")
            reached.append(copy)

    monkeypatch.setattr(tool, "copy_checked", link_after)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    assert reached and "manifest.before-prune.json" in one_error(capsys)
    assert {k: snapshot(fx)[k] for k in before} == before


@pytest.mark.parametrize("apply", [IN_PLACE, ("--apply",)], ids=["in-place", "new-file"])
def test_prune_refuses_a_linked_temporary_manifest_by_stand_in(tmp_path, monkeypatch, capsys, apply):
    fx = three(tmp_path)
    before = snapshot(fx)
    reached = says_link(monkeypatch, lambda name: ".tmp-" in name)
    assert tool.main(prune_args(fx, *apply)) == 1
    monkeypatch.undo()
    temp = reached[0]
    assert temp.name in one_error(capsys)
    temp.unlink()  # a link is not this run's file: it was left
    assert snapshot(fx) == before


# ------------------------------------------------------------ prune: a lock another run put there

@pytest.mark.parametrize("name", ["assets.prune-lock", "manifest.json.prune-lock"])
@pytest.mark.parametrize("fails", [False, True], ids=["completed", "not-completed"])
def test_prune_leaves_a_lock_that_is_no_longer_its_own(tmp_path, monkeypatch, capsys, name, fails):
    fx = three(tmp_path)
    real_copy = tool.copy_checked
    reached = []

    def another_run_takes_the_name(*args):
        if not reached:
            (fx / name).unlink()
            (fx / name).write_bytes(b"other run")
            reached.append(name)
            if fails:
                raise OSError("injected failure")
        return real_copy(*args)

    monkeypatch.setattr(tool, "copy_checked", another_run_takes_the_name)
    assert tool.main(prune_args(fx, *IN_PLACE)) == 1
    monkeypatch.undo()
    line = one_error(capsys)
    assert reached and name in line and "no longer the one this run created" in line
    assert ("prune was not completed" if fails else "prune was completed") in line
    assert [p.name for p in fx.glob("*.prune-lock")] == [name]
    assert (fx / name).read_bytes() == b"other run"


# ------------------------------------------------------------ output in a small code page

def run_cp1252(*args):
    return subprocess.run([sys.executable, tool.__file__, *args], capture_output=True, timeout=60,
                          env={**os.environ, "PYTHONIOENCODING": "cp1252"})


def test_dry_run_prints_a_kind_the_code_page_lacks(tmp_path):
    fx = make_fixture(tmp_path / "fx", referenced=(A1,), missing=0)
    edit_json(fx / "manifest.json", lambda m: m["bundledAssets"][1].update(kind="\u65e5"))
    done = run_cp1252(*prune_args(fx))
    assert done.returncode == 0, done.stderr
    assert b"\\u65e5" in done.stdout


def test_apply_prints_a_path_the_code_page_lacks(tmp_path):
    fx = make_fixture(tmp_path / "\u65e5", referenced=(A1,), missing=0)
    done = run_cp1252(*prune_args(fx, "--apply"))
    assert done.returncode == 0, done.stderr
    assert b"\\u65e5" in done.stdout


def test_control_error_line_prints_a_path_the_code_page_lacks(tmp_path):
    done = run_cp1252("extract", str(tmp_path / "\u65e5.sbworld"))
    assert done.returncode == 1
    assert done.stderr.startswith(b"error: archive not found") and b"\\u65e5" in done.stderr
