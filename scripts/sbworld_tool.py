#!/usr/bin/env python3
"""Extract and prune tool for ainime .sbworld export archives.

An .sbworld is a stored (uncompressed) zip: manifest.json, world.json, an
assets/ directory entry, then assets/<id>.<ext> files. This tool reads
archives and trims an extracted layout. It writes no archive: the release
command (world_release.py build) is the only builder of the format.

Usage:
    python sbworld_tool.py extract <archive> [--into DIR]
    python sbworld_tool.py prune --world W --manifest M --assets A
                                 [--apply [--in-place]]

What each mode writes. Standard library only.

extract unpacks into a temporary folder beside the target and gives it the
target's name when every member is written; a target that exists is refused.
A failed run removes only what it created; when something else stands in the
temporary folder, the folder stays and the error line names it.

prune refuses a manifest or a world file that repeats a key, and a manifest
with a number that writing it again would change.

prune without --apply is a dry run and writes nothing. --apply writes a new,
dated manifest beside the manifest and moves no picture. --apply --in-place is
the one mode that changes the folder: it copies the manifest
(manifest.before-prune.json) and the dropped pictures into
assets-pruned-<date and time>/ beside the assets folder, replaces the manifest
in one step, and only then renames each dropped picture onto its own copy. No
picture content and no manifest leaves the disk.

A run that stops in place. Before the manifest is replaced, the manifest and
every picture are as they were; a failed run removes its unchanged copies, a
killed run leaves them. After the replace the new manifest is in force and
dropped pictures may still stand in the assets folder; prune then refuses and
names each assets-pruned-* folder that holds manifest.before-prune.json. It
cannot tell whether such a folder belongs to the pictures it found. Three ways
out, by hand; the first two hold only for a folder you have found to belong to
this state. Undo: put manifest.before-prune.json back as the manifest and move
the quarantined pictures that the assets folder lacks back into it. Finish:
compare each picture the manifest does not list with the file of the same name
in the quarantine folder, and move it out only when the two have the same
bytes; a picture without an equal copy stays, and a person has to look at it,
because the tool cannot tell why the two differ. Or unpack the archive again into
a new folder. A killed run also leaves its two lock files (<manifest
name>.prune-lock and <assets folder name>.prune-lock), which you remove by hand
when no prune run is active.

Gaps that the standard library cannot close: a program that saves the manifest
between the last comparison and the replace, or saves a copy between its last
comparison and the rename onto it or its removal, is not seen. Where the assets
folder is a link to another disk, the rename fails after the replace; the tool
reports the state and deletes nothing.
"""
from __future__ import annotations

import argparse
import datetime as dt
from decimal import Decimal
import json
import os
import re
import sys
import zipfile
import zlib
from pathlib import Path
from typing import NamedTuple

ASSET_URI = re.compile(r"asset://sandboxWorldAssets/([0-9A-Za-z-]+)")
ASSET_PATH = re.compile(r"^assets/([0-9A-Za-z-]+)\.([A-Za-z0-9]+)$")


class ToolError(Exception):
    """A refusal or validation failure; message is shown to the user."""


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def normalize_eol(raw: bytes) -> bytes:
    """CRLF -> LF. Safe for JSON (raw newlines cannot occur inside strings).

    A git checkout with autocrlf turns the versioned files into CRLF while
    the archive carries LF; the archive form is LF.
    """
    return raw.replace(b"\r\n", b"\n")


# ---------------------------------------------------------------- extract

def cmd_extract(archive: Path, into: Path | None) -> Path:
    if not archive.is_file():
        raise ToolError(f"archive not found: {archive}")
    if into is None:
        into = archive.parent / f"extract-{archive.stem}-{stamp()}"
    if into.exists():
        raise ToolError(f"refusing to extract: target exists: {into}")
    try:
        with zipfile.ZipFile(archive) as zf:
            members = zf.infolist()
            for info in members:  # zipfile cuts a name at a null and, on Windows, turns a backslash into a slash
                if info.orig_filename != info.filename:
                    raise ToolError(f"archive member name is not in its plain form: {info.orig_filename!r}")
            check_members([info.filename for info in members])
            into.parent.mkdir(parents=True, exist_ok=True)
            partial = into.parent / f"{into.name}.partial-{stamp()}-{os.getpid()}"
            partial.mkdir()  # exclusive: from here on the folder is this run's own
            made: list[Path] = []  # the files and, after them, the folder that this run created inside it
            try:
                (partial / "assets").mkdir()
                made.append(partial / "assets")
                for info in members:
                    if info.filename != "assets/":
                        write_new(partial / info.filename, zf.read(info))  # never over a file that stands there
                        made.append(partial / info.filename)
                os.rename(partial, into)
            except BaseException as exc:
                if _remove_own(made, partial) or not isinstance(exc, Exception):
                    raise
                raise ToolError(f"cannot extract {archive}: {exc}; left in place, because it holds what this run "
                                f"did not create or could not remove: {partial}")
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError,
            ValueError) as exc:  # ValueError: a member name that is not in the encoding it declares
        raise ToolError(f"cannot extract {archive}: {exc}")
    print(f"extracted {len(members)} members to {into}")
    return into


def _remove_own(made: list[Path], folder: Path) -> bool:
    """Remove this run's files and then its folders, a folder only when empty; say whether all of it is gone."""
    for path in [*reversed(made), folder]:
        try:
            path.rmdir() if path.is_dir() else path.unlink(missing_ok=True)
        except OSError:
            pass
    return not os.path.lexists(folder)


def check_members(names: list[str]) -> None:
    """Refuse, before anything is written, a member list that is not the archive's format."""
    seen: dict[str, str] = {}
    for name in names:
        if name not in ("manifest.json", "world.json", "assets/") and not ASSET_PATH.match(name):
            raise ToolError(f"unexpected archive member: {name!r}")
        if name.casefold() in seen:
            raise ToolError(f"archive members repeat a name (letter case ignored): "
                            f"{seen[name.casefold()]!r} and {name!r}")
        seen[name.casefold()] = name
    for required in ("manifest.json", "world.json", "assets/"):
        if required not in names:
            raise ToolError(f"archive has no {required!r} member")


# ---------------------------------------------------------------- shared

def read_json(path: Path, **hooks) -> tuple[dict, bytes]:
    """The parsed object and the file's unmodified bytes; the hooks go to json.loads."""
    if not path.is_file():
        raise ToolError(f"file not found: {path}")
    try:
        data = path.read_bytes()
        value = json.loads(normalize_eol(data).decode("utf-8"), **hooks)
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8 or not JSON
        raise ToolError(f"cannot read {path} as JSON: {exc}")
    if not isinstance(value, dict):
        raise ToolError(f"{path}: the top level is not a JSON object")
    return value, data


def rewrite_hooks(path: Path, numbers: bool) -> dict:
    """json.loads hooks that refuse what parsing would lose: a repeated key, and with numbers a changed number."""
    def pairs(items):
        keys = set()
        for key, _ in items:
            if key in keys:
                raise ToolError(f"{path}: repeated key {key!r}")
            keys.add(key)
        return dict(items)

    def refuse(text):
        raise ToolError(f"{path}: the number {text} would change when the file is written again")

    def number(text):
        value = float(text)
        if Decimal(text) != Decimal(repr(value)):  # also a number too large, which reads as infinity
            refuse(text)
        return value

    if not numbers:
        return {"object_pairs_hook": pairs}
    return {"object_pairs_hook": pairs, "parse_float": number, "parse_constant": refuse}


def load_json(path: Path) -> tuple[dict, bytes]:
    value, data = read_json(path)
    return value, normalize_eol(data)


AUDIT_ONLY_TRIGGER_KEYS = ("kind", "justification")


def referenced_ids(world_raw: bytes) -> set[str]:
    """Ids named in the raw text, and in the decoded keys and strings, where a slash may be written escaped."""
    text = world_raw.decode("utf-8")
    found = set(ASSET_URI.findall(text))
    try:
        rest = [json.loads(text)]
    except (ValueError, RecursionError):
        return found
    while rest:  # a loop, so that a deeply nested file cannot exhaust the stack here
        value = rest.pop()
        if isinstance(value, str):
            found.update(ASSET_URI.findall(value))
        elif isinstance(value, dict):
            rest.extend(value)
            rest.extend(value.values())
        elif isinstance(value, list):
            rest.extend(value)
    return found


def serialize_manifest(manifest: dict, had_trailing_newline: bool) -> bytes:
    text = json.dumps(manifest, indent=2, ensure_ascii=False)
    if had_trailing_newline:
        text += "\n"
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ToolError(f"the manifest holds text that cannot be written as UTF-8 ({exc})")


def derived_counts(manifest: dict, world: dict) -> dict:
    """Counts that can be derived from the data; the rest stay as recorded."""
    counts = manifest.get("counts", {})
    if not isinstance(counts, dict):
        raise ToolError("manifest counts is not an object")
    counts = dict(counts)
    counts["bundledAssets"] = len(bundled_entries(manifest))
    for key in ("characters", "moods"):
        if key in counts:
            if not isinstance(world.get(key, []), list):
                raise ToolError(f"world file {key} is not a list")
            counts[key] = len(world.get(key, []))
    # bundledAudio is not derivable from world.json or the asset folder
    # (it counts audio files, of which the archive has no members); kept.
    return counts


def bundled_entries(manifest: dict) -> list:
    """The manifest's asset entries, each with a text id and a text path; a manifest without the list has none."""
    entries = manifest.get("bundledAssets", [])
    if not isinstance(entries, list) or not all(
            isinstance(a, dict) and isinstance(a.get("id"), str) and isinstance(a.get("path"), str) for a in entries):
        raise ToolError("manifest bundledAssets is not a list of objects that each hold a text id and a text path")
    return entries


def missing_assets(manifest: dict, world_raw: bytes) -> int:
    bundled = {a["id"] for a in bundled_entries(manifest)}
    return len(referenced_ids(world_raw) - bundled)


def check_asset_files(manifest: dict, assets: Path) -> None:
    if not assets.is_dir():
        raise ToolError(f"assets folder not found: {assets}")
    entries = bundled_entries(manifest)
    ids = [a["id"] for a in entries]
    if len(ids) != len(set(ids)):
        raise ToolError("manifest bundledAssets has duplicate ids")
    try:
        on_disk = {p.name: p.is_file() for p in assets.iterdir()}
    except OSError as exc:
        raise ToolError(f"cannot list the assets folder {assets}: {exc}")
    expected = {}
    for a in entries:
        m = ASSET_PATH.match(a["path"])
        if not m or m.group(1) != a["id"]:
            raise ToolError(f"bundledAssets entry has unexpected path: {a}")
        expected[a["path"][len("assets/"):]] = a
    missing = sorted(set(expected) - set(on_disk))
    extra = sorted(set(on_disk) - set(expected))
    unusable = sorted(name for name in expected if not on_disk.get(name, True))
    problems = []
    if unusable:
        problems.append(f"{len(unusable)} manifest entries name something that is not a file (first: {unusable[0]})")
    if missing:
        problems.append(f"{len(missing)} manifest entries have no file (first: {missing[0]})")
    if extra:
        problems.append(f"{len(extra)} files have no manifest entry (first: {extra[0]})")
    if problems:
        raise ToolError("; ".join(problems))


# ---------------------------------------------------------------- prune

MANIFEST_COPY = "manifest.before-prune.json"  # two full stops: no asset file can carry this name

WAYS_OUT = (
    "Three ways out, each done by hand; the first two hold only for a quarantine folder that you have found to "
    f"belong to this state. To undo the run: put {MANIFEST_COPY} back as the manifest, and move the pictures in the "
    "quarantine folder that the assets folder lacks back into the assets folder. To finish the run: first compare each "
    "picture that the manifest does not list with the file of the same name in the quarantine folder, and move a "
    "picture out of the assets folder only when that file is there and has the same bytes; a picture with no equal "
    "copy stays in the assets folder, and a person has to look at it, because the tool cannot tell why the two "
    "differ. Or leave the folder and unpack the archive again into a new folder.")


def publish_new(temp_path: Path, final_path: Path) -> None:
    """Give a finished temporary file its name. A hard link refuses a taken name and never replaces anything."""
    os.link(temp_path, final_path)
    try:
        os.unlink(temp_path)
    except OSError as exc:  # the file is published; only the spare name stays
        print(f"warning: temporary file left behind: {temp_path} ({exc})", file=sys.stderr)


def write_new(path: Path, data: bytes) -> None:
    """Create path in exclusive mode and write it; remove it again when the write fails."""
    fh = open(path, "xb")  # FileExistsError leaves the other file alone: it is not ours
    try:
        with fh:
            fh.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def copy_checked(source: Path, copy: Path, data: bytes | None, mine: list) -> None:
    """Copy one file (or the bytes already read from it) and compare the copy. The pair goes into mine as
    soon as this run has created the copy, and not before."""
    if data is None:
        data = source.read_bytes()
    write_new(copy, data)
    mine.append((source, copy))
    if copy.read_bytes() != data:
        raise ToolError(f"copy differs from its source: {copy}")


def take_out(picture: Path, copy: Path) -> None:
    """Rename a picture onto this run's copy of it, after comparing the two once more."""
    if picture.read_bytes() != copy.read_bytes():
        raise ToolError(f"{picture.name} and its copy {copy} differ now; neither was replaced")
    os.replace(picture, copy)


def locked_message(lock: Path) -> str:
    return (f"refusing to prune: lock file exists: {lock}. When no prune run is active, an earlier run was stopped; "
            f"remove the lock by hand and run prune again, which then works or says what state the folder is in")


def take_locks(manifest_lock: Path, assets_lock: Path) -> None:
    """Create both lock files, the manifest's first; wait for neither."""
    taken: list[Path] = []
    try:
        for lock in (manifest_lock, assets_lock):
            try:
                with open(lock, "xb"):
                    pass
            except FileExistsError:
                raise ToolError(locked_message(lock))
            except OSError as exc:
                raise ToolError(f"cannot create the lock file {lock}: {exc}")
            taken.append(lock)
    except BaseException:
        for lock in taken:
            lock.unlink(missing_ok=True)
        raise


class PruneState(NamedTuple):
    """One reading of the inputs of a prune, checked."""
    world: dict
    world_raw: bytes     # line ends normalized
    manifest: dict
    original: bytes      # the manifest file's bytes as read
    keep: list
    drop: list


def read_state(world_path: Path, manifest_path: Path, assets: Path, apply: bool) -> PruneState:
    """Every check of prune that needs no write, on files read by this call."""
    world, world_bytes = read_json(world_path, **rewrite_hooks(world_path, numbers=False))
    manifest, original = read_json(manifest_path, **rewrite_hooks(manifest_path, numbers=True))
    if "bundledAssets" not in manifest:
        raise ToolError(f"manifest has no bundledAssets list: {manifest_path}")
    try:
        check_asset_files(manifest, assets)
    except ToolError as exc:
        raise ToolError(f"{exc}{stopped_run_hint(manifest, assets)}")
    derived_counts(manifest, world)
    for key in ("characters", "moods"):
        if key not in world and manifest.get("counts", {}).get(key, 0) != 0:
            raise ToolError(f"manifest counts {key}, but the world file has no {key} list: {world_path}")
    world_raw = normalize_eol(world_bytes)
    refs = referenced_ids(world_raw)
    keep, drop = [], []
    for a in manifest["bundledAssets"]:
        (keep if a["id"] in refs else drop).append(a)
    if apply and drop and not keep:
        raise ToolError(f"refusing to prune: the world file names none of the {len(drop)} assets the manifest lists")
    return PruneState(world, world_raw, manifest, original, keep, drop)


def kind_of(entry: dict) -> str:
    """The entry's kind, in a form that can always be printed."""
    return str(entry.get("kind", "no kind")).encode("utf-8", "backslashreplace").decode("utf-8")


def stopped_run_hint(manifest: dict, assets: Path) -> str:
    """What to add to a refusal when unlisted pictures stand beside a kept manifest copy; else nothing."""
    if not assets.is_dir():
        return ""
    listed = {a["path"][len("assets/"):] for a in bundled_entries(manifest)}
    try:
        if all(p.name in listed for p in assets.iterdir()):
            return ""
        found = sorted(str(p) for p in assets.parent.glob("assets-pruned-*") if (p / MANIFEST_COPY).is_file())
    except OSError:  # the refusal this is added to says what is wrong
        return ""
    if not found:
        return ""
    return (f". Found beside the assets folder: {', '.join(found)}. This can be what an in-place run leaves when it "
            f"was stopped after it replaced the manifest; the tool cannot tell whether a folder named here belongs "
            f"to the pictures found, because a finished run leaves such a folder too. {WAYS_OUT}")


def cmd_prune(world_path: Path, manifest_path: Path, assets: Path, in_place: bool, apply: bool = False) -> Path | None:
    """Dry run by default. With apply: write a new dated manifest and move nothing;
    with in_place too: replace the manifest and take the dropped pictures out."""
    for path in (world_path, manifest_path):  # "." has no name to build a lock file's name from
        if not path.is_file():
            raise ToolError(f"file not found: {path}")
    manifest_lock = manifest_path.with_name(manifest_path.name + ".prune-lock")
    real_assets = assets.resolve()  # two spellings of one folder give one lock
    assets_lock = real_assets.parent / f"{real_assets.name}.prune-lock"
    for lock in (manifest_lock, assets_lock):
        if os.path.lexists(lock):
            raise ToolError(locked_message(lock))
    state = read_state(world_path, manifest_path, assets, apply)
    if not apply:
        for a in state.drop:
            print(f"would remove {a['id']} ({kind_of(a)})")
        print(f"dry run: {len(state.drop)} assets would be removed; nothing written (pass --apply)")
        return None
    take_locks(manifest_lock, assets_lock)
    try:
        # the folder may have changed before the locks were ours: read and check everything again
        state = read_state(world_path, manifest_path, assets, apply)
        return _apply_prune(state, manifest_path, assets, in_place)
    finally:
        assets_lock.unlink(missing_ok=True)
        manifest_lock.unlink(missing_ok=True)


def _apply_prune(state: PruneState, manifest_path: Path, assets: Path, in_place: bool) -> Path:
    world, world_raw, manifest, original, keep, drop = state
    for a in drop:
        verb = "removing" if in_place else "leaving out of the new manifest"
        print(f"{verb} {a['id']} ({kind_of(a)})")
    new_manifest = json.loads(json.dumps(manifest))
    new_manifest["bundledAssets"] = keep
    new_manifest["counts"] = derived_counts(new_manifest, world)
    new_manifest["missingAssets"] = missing_assets(new_manifest, world_raw)
    normalized = normalize_eol(original)
    if new_manifest == manifest:
        manifest_bytes = normalized
    else:
        manifest_bytes = serialize_manifest(new_manifest, normalized.endswith(b"\n"))
    stamp_ = stamp()
    if in_place:
        return _prune_in_place(manifest_bytes, original, drop, manifest_path, assets, stamp_)
    target = manifest_path.with_name(f"manifest-pruned-{stamp_}.json")
    if target.exists():
        raise ToolError(f"refusing to write: target exists: {target}")
    temp = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    try:
        write_new(temp, manifest_bytes)
        try:
            publish_new(temp, target)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    except FileExistsError as exc:
        raise ToolError(f"refusing to write: target exists: {exc.filename2 or exc.filename}")
    except OSError as exc:
        raise ToolError(f"prune failed: cannot publish a new file in {target.parent} ({exc})")
    print(f"wrote a manifest without {len(drop)} assets to {target}; no picture moved and {manifest_path} "
          f"is unchanged")
    return target


def _prune_in_place(manifest_bytes, original, drop, manifest_path, assets, stamp_) -> Path:
    quarantine = assets.parent / f"assets-pruned-{stamp_}"
    if quarantine.exists():
        raise ToolError(f"refusing to quarantine: folder exists: {quarantine}")
    try:
        quarantine.mkdir()  # atomic: success is the ownership claim
    except FileExistsError:
        raise ToolError(f"refusing to quarantine: folder exists: {quarantine}")
    except OSError as exc:
        raise ToolError(f"prune failed: cannot create {quarantine} ({exc})")
    pictures = [(assets / a["path"][len("assets/"):], quarantine / a["path"][len("assets/"):]) for a in drop]
    copies: list[tuple[Path, Path]] = []  # (source, copy) pairs whose copy this run created
    temp: Path | None = None              # temporary manifest, once this run has created it
    try:
        for source, copy, data in [(manifest_path, quarantine / MANIFEST_COPY, original),
                                   *((s, c, None) for s, c in pictures)]:
            copy_checked(source, copy, data, copies)
        name = manifest_path.with_name(manifest_path.name + f".tmp-{stamp_}")
        write_new(name, manifest_bytes)
        temp = name
        if (quarantine / MANIFEST_COPY).read_bytes() != original:
            raise ToolError(f"{quarantine / MANIFEST_COPY} changed during the run; the manifest was not replaced")
        if manifest_path.read_bytes() != original:
            raise ToolError(f"{manifest_path} changed during the run; it was not replaced")
        os.replace(temp, manifest_path)  # the only step that changes what the folder means
    except BaseException as exc:
        left = _clean_up(temp, copies, quarantine)
        if isinstance(exc, (OSError, ToolError)):
            note = f"; left in {quarantine}: {', '.join(left)}" if left else ""
            raise ToolError(f"prune failed ({exc}); the manifest and the pictures were not changed by this run{note}")
        raise
    try:
        for picture, copy in pictures:
            take_out(picture, copy)
    except (OSError, ToolError) as exc:
        raise ToolError(f"prune stopped after it replaced the manifest ({exc}). This run's own quarantine folder is "
                        f"{quarantine}; it holds {MANIFEST_COPY} and a copy or the picture itself for each dropped "
                        f"asset. {WAYS_OUT}")
    print(f"pruned {len(drop)} assets (moved to {quarantine}); manifest written to {manifest_path}")
    return manifest_path


def _clean_up(temp: Path | None, copies: list, quarantine: Path) -> list[str]:
    """After a failure before the replace: remove what is still only this run's; return what stays."""
    left = []
    if temp is not None:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    for source, copy in copies:
        if not os.path.lexists(copy):
            continue  # its own write failed and it is gone already
        try:
            if copy.read_bytes() == source.read_bytes():
                copy.unlink()
                continue
        except OSError:
            pass
        left.append(copy.name)
    try:
        quarantine.rmdir()  # succeeds only when empty
    except OSError:
        pass
    return left


# ---------------------------------------------------------------- cli

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="unpack an archive into a new directory")
    e.add_argument("archive", type=Path)
    e.add_argument("--into", type=Path)

    def common(sp):
        sp.add_argument("--world", type=Path, required=True)
        sp.add_argument("--manifest", type=Path, required=True)
        sp.add_argument("--assets", type=Path, required=True)

    sub.add_parser("build", help="not a command: the release command builds archives")

    r = sub.add_parser("prune", help="remove assets no world.json field references")
    common(r)
    r.add_argument("--apply", action="store_true",
                   help="write the pruned manifest; without --in-place a new dated file, and no picture moves (default: dry run)")
    r.add_argument("--in-place", action="store_true",
                   help="with --apply, replace the manifest and move dropped pictures to assets-pruned-<stamp>/")

    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "build":  # whatever follows is ignored: no option of the old build is parsed
        print("error: build is not a command of this tool; build an archive with the release command: "
              "python world_release.py build --world <world folder> --content NAME --pictures packed",
              file=sys.stderr)
        return 1
    a = p.parse_args(argv)
    try:
        if a.cmd == "extract":
            cmd_extract(a.archive, a.into)
        else:
            cmd_prune(a.world, a.manifest, a.assets, a.in_place, a.apply)
    except ToolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
