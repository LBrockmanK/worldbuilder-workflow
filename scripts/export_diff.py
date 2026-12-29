#!/usr/bin/env python3
"""Diff-based update for ainime .sbworld exports.

Reads the project's source documents (foundation.md, direction.md), generates
candidate field values, and diffs them against the project's versioned
exports/ainime/world.json.  That is the versioned file the archive is built from
(with the release command's `build`, world_release.py); the .sbworld archive is never edited here.
Which copy a correction goes to first is stated in the export skill, "Which copy counts".
This script writes world.json only and never reads or writes an archive.

Changes are never applied silently -- the diff is shown first, and only
named fields are updated.

Usage:
    python export_diff.py <project-root>                     # show diff
    python export_diff.py <project-root> --apply field ...   # apply named fields
    python export_diff.py <project-root> --apply-all         # apply everything

<project-root> is the project root that setup created: project/ sits directly
under it.  If it does not, the script falls back to the first subdirectory
that has a project/ folder.  It reads project/foundation.md and
project/direction.md there, and world.json inside <project-root>/exports/ainime/.
"""

import argparse
import difflib
import json
import os
import re
import sys
import tempfile
import textwrap

# -- field map (source document -> world.json) -------------------------

FOUNDATION_TEXT_FIELDS = [
    ("Setting Summary", "settingSummary"),
    ("Genre and Tone", "genre"),
    ("Community", "communityDescription"),
    ("World Introduction", "introText"),
    ("Opening Situation", "initialStoryArc"),
    ("Era", "calendarConfig.eraReminder"),
    # the platform reads this key at the top level only; a copy under calendarConfig is ignored and never read here
    ("Daily Directive", "dailyPlannerDirective"),
]

FOUNDATION_LIST_FIELDS = [
    ("Inspirations", "inspirations"),
    ("Tonal Inspirations", "tonalInspirations"),
    ("Key Tropes and Themes", "keyTropesAndThemes"),
]

# -- helpers -----------------------------------------------------------

def load_world(world_path):
    """Read the versioned world.json.  Returns (world, eol, trailing_newline)
    so a write can keep the file's line endings and final newline."""
    with open(world_path, "rb") as f:
        raw = f.read()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    trailing = raw.endswith(b"\n")
    return json.loads(raw.decode("utf-8")), eol, trailing


def save_world(world_path, world, eol, trailing):
    """Write world.json with the layout the file had (2-space indent)."""
    text = json.dumps(world, indent=2, ensure_ascii=False)
    if trailing:
        text += "\n"
    data = text.replace("\n", eol).encode("utf-8")
    # a unique temp file created exclusively by this call; only it is removed
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(world_path)),
                               prefix="world.json.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, world_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def extract_section(content, heading):
    """Text between a ## heading and the next ## heading or EOF."""
    pattern = rf"^## {re.escape(heading)}\n\n(.*?)(?=\n^## |\Z)"
    m = re.search(pattern, content, re.DOTALL | re.MULTILINE)
    return m.group(1).strip() if m else None


def extract_list_items(content, heading):
    """Markdown list items under a ## heading, as a string array."""
    section = extract_section(content, heading)
    if section is None:
        return None
    return [line.strip()[2:] for line in section.split("\n")
            if line.strip().startswith("- ")]


def resolve_nested(obj, dotted_key):
    """Read a dotted key like 'calendarConfig.eraReminder' from a dict."""
    for part in dotted_key.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def set_nested(obj, dotted_key, value):
    """Write a dotted key into a nested dict."""
    parts = dotted_key.split(".")
    for part in parts[:-1]:
        obj = obj[part]
    obj[parts[-1]] = value


def field_diff(name, old, new):
    """Human-readable diff for one field.  Returns None if identical."""
    if old == new:
        return None

    if isinstance(old, list) and isinstance(new, list):
        removed = [x for x in old if x not in new]
        added = [x for x in new if x not in old]
        if not removed and not added:
            return None
        lines = []
        for r in removed:
            lines.append(f"  - {r}")
        for a in added:
            lines.append(f"  + {a}")
        return "\n".join(lines)

    if isinstance(old, str) and isinstance(new, str):
        diff = list(difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{name} (world.json)",
            tofile=f"{name} (source doc)",
            lineterm="",
        ))
        return "\n".join(diff) if diff else None

    return f"  world.json: {repr(old)[:200]}\n  source:     {repr(new)[:200]}"


# -- main --------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Diff source documents against the versioned world.json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              export_diff.py ./repo                                # show diff
              export_diff.py ./repo --apply communityDescription   # one field
              export_diff.py ./repo --apply-all                    # everything
        """),
    )
    parser.add_argument("project_root")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--apply", nargs="+", metavar="FIELD",
        help="apply only the named field(s)",
    )
    group.add_argument(
        "--apply-all", action="store_true",
        help="apply every differing field",
    )
    args = parser.parse_args()

    root = args.project_root

    # locate the project: project/ directly under the root (the setup
    # skill's layout), else inside the first subdirectory that has one
    project_dir = None
    if os.path.isdir(os.path.join(root, "project")):
        project_dir = root
    else:
        for d in sorted(os.listdir(root)):
            if os.path.isdir(os.path.join(root, d, "project")):
                project_dir = os.path.join(root, d)
                break
    if not project_dir:
        sys.exit("No project/ folder found under the project root.")

    foundation_path = os.path.join(project_dir, "project", "foundation.md")
    direction_path = os.path.join(project_dir, "project", "direction.md")
    exports_dir = os.path.join(root, "exports", "ainime")

    if not os.path.exists(foundation_path):
        sys.exit(f"foundation.md not found at {foundation_path}")

    world_path = os.path.join(exports_dir, "world.json")
    if not os.path.exists(world_path):
        sys.exit(f"world.json not found at {world_path}")

    # read sources
    with open(foundation_path, encoding="utf-8") as f:
        foundation = f.read()

    direction = None
    if os.path.exists(direction_path):
        with open(direction_path, encoding="utf-8") as f:
            direction = f.read().rstrip("\n")

    # build candidates from source documents
    candidates = {}
    for heading, field in FOUNDATION_TEXT_FIELDS:
        val = extract_section(foundation, heading)
        if val is not None:
            candidates[field] = val

    for heading, field in FOUNDATION_LIST_FIELDS:
        val = extract_list_items(foundation, heading)
        if val is not None:
            candidates[field] = val

    if direction:
        candidates["arcManagerGuidance"] = direction

    # load the versioned world.json
    world, eol, trailing = load_world(world_path)

    # diff
    diffs = {}
    for field, new_val in candidates.items():
        old_val = resolve_nested(world, field)
        diff_text = field_diff(field, old_val, new_val)
        if diff_text:
            diffs[field] = (old_val, new_val, diff_text)

    if not diffs:
        print("No differences between source documents and world.json.")
        return

    # display
    print(f"\n{'=' * 60}")
    print(f"  {len(diffs)} field(s) differ")
    print(f"{'=' * 60}")

    for field, (_, _, diff_text) in diffs.items():
        print(f"\n-- {field} --")
        print(diff_text)

    print(f"\n{'=' * 60}")
    print(f"  Differing fields: {', '.join(diffs.keys())}")
    print(f"{'=' * 60}\n")

    # apply?
    fields_to_apply = set()
    if args.apply_all:
        fields_to_apply = set(diffs.keys())
    elif args.apply:
        for f in args.apply:
            if f not in diffs:
                print(f"  Skipping {f} -- no difference found.")
            else:
                fields_to_apply.add(f)

    if not fields_to_apply:
        if not args.apply and not args.apply_all:
            print("  Run with --apply <field> ... or --apply-all to update.")
        return

    # apply to the in-memory world, then write world.json only
    for field in fields_to_apply:
        _, new_val, _ = diffs[field]
        set_nested(world, field, new_val)
        print(f"  Updated: {field}")

    save_world(world_path, world, eol, trailing)
    print(f"  Wrote {world_path}")
    print("  Build the archive with the release command (world_release.py build) when the edits are done.")
    print("Done.")


if __name__ == "__main__":
    main()
