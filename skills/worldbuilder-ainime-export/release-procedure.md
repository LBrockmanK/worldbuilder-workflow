# Release Procedure

*Reference file for `worldbuilder-ainime-export`. It covers a world kept as a world repository: one set of source files that produces every release variant. It does not replace the archive build in `export-procedure.md` section 7; use that for a world whose archive is tracked as files.*

---

## What the release command does

`scripts/world_release.py` (resolve `<worldbuilder>` as `export-procedure.md` describes) builds one `.sbworld` file from two settings: the content version and the picture mode.

- **Content version:** a name in the world's `release.json`, each with its own built world file. Versions differ in text; they share pictures and the world id.
- **Picture mode:** `packed` converts each picture to WebP and bundles it in the archive. `linked` points each picture field at a web address and bundles nothing, so the file stays small and a fixed picture reaches an installed world without a new import.

The command names no world, account or repository. All of that is in `release.json` at the root of the world folder:

```json
{
  "name": "My-World",
  "contents": {"club": {"world_file": "club/world.json"}, "gemini": {"world_file": "gemini/world.json"}},
  "pictures": {"repository": "OWNER/My-World", "branch": "main", "linked_kinds": ["sprite", "location", "menu"]},
  "releases": {"repository": "OWNER/My-World"}
}
```

A picture's address comes from its place in the world, never from its file name, so a redrawn picture keeps its address: `sprites/<character>/<sprite set>/<expression>.png`, `locations/<location entry name>.png`, `menu/background.png`, `menu/thumbnail.png`. A picture is replaced at its address and never deleted or renamed there.

## Steps

Each step that writes to GitHub checks that the active GitHub login owns the one repository it writes to, and refuses otherwise. No step writes to two repositories. Log the GitHub tool in as the right account before each step.

1. **Publish the linked pictures.** `python "<worldbuilder>/scripts/world_release.py" pictures --world <world> --clone <picture clone>` prints what it would add, replace and keep, and the PNG metadata keys it found (names only). Read that list before anything goes public: a public picture cannot be taken back. Then run it again with `--apply --push`; it commits in batches under 1 GiB, pushes them one at a time and checks that the host serves the pushed bytes.
2. **Build each variant.** `... build --world <world> --content <name> --pictures linked --clone <picture clone> --tag v1`, and again with `--pictures packed` (no clone needed). Files land in `<world>/exports/releases/<tag>/` with a record beside each. An existing file is refused. Commit the world's tracked files first: a record made from changed files cannot be published.
3. **Tag the source.** `... tag-source --world <world> --tag v1` pushes the source commit's tag. When the release repository is the source repository there is nothing to do.
4. **Publish the release.** `... publish --world <world> --tag v1` makes one GitHub release for the tag, as a draft, attaches every file of the tag, checks sizes and digests, then publishes. A run that stops part-way is run again and finishes the draft. A published release is never changed.

`pictures --override ADDRESS=FILE` publishes a given file at an existing address for one run, which tests that an installed world picks up a replaced picture; the next run without it puts the world's picture back.

## Limits

- The command reads world files whose picture fields are paths to source pictures, not the tracked `asset://` exports of this skill.
- It runs no audit. Run the checks in `export-procedure.md` section 6a on each content version first.
- The packing rules (lossy WebP, quality 90, method 4, mode kept, EXIF orientation applied) are held equal to the world packer's by hand.
