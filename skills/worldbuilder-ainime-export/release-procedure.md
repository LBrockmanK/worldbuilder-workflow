# Release Procedure

*Reference file for `worldbuilder-ainime-export`. It covers a world kept as a world repository: one set of source files that produces every release variant. It does not replace the archive build in `export-procedure.md` section 7; use that for a world whose archive is tracked as files.*

---

## What the release command does

`scripts/world_release.py` (resolve `<worldbuilder>` as `export-procedure.md` describes) builds one `.sbworld` file from two settings: the content version and the picture mode.

- **Content version:** a name in the world's `release.json`, each with its own built world file. Versions differ in text; they share pictures and the world id.
- **Picture mode:** `packed` converts each picture to WebP and bundles it in the archive. `linked` points each picture field of a kind listed in `linked_kinds` at a web address and bundles nothing for it; each kind not listed there is packed inside the file as in `packed`. A linked file stays small. Whether an installed world shows a replaced picture at a linked address without a new import is unverified until the pilot's refresh test has run in Ainime.

The command names no world, account or bucket. All of that is in `release.json` at the root of the world folder. The settings hold no key.

```json
{
  "name": "My-World",
  "contents": {"club": {"world_file": "club/world.json"}, "gemini": {"world_file": "gemini/world.json"}},
  "host": {"kind": "b2", "bucket": "BUCKET", "download_base": "https://HOST/file/BUCKET"},
  "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
  "releases": {"prefix": "releases"}
}
```

The host is a Backblaze B2 public bucket. A linked picture's address is `<download_base>/<pictures prefix>/<address>`. A picture's address comes from its place in the world, never from its file name, so a redrawn picture keeps its address: `sprites/<character>/<sprite set>/<expression>.png`, `locations/<location entry name>.png`, `menu/background.png`, `menu/thumbnail.png`. A replaced picture is uploaded under the same name and B2 keeps the older version. The command never deletes or hides a file version and never deletes or renames an address.

**The key.** The command reads the key only from the environment variables `B2_APPLICATION_KEY_ID` and `B2_APPLICATION_KEY`, and never writes either value to a file, a record, a log line or an error message. A subcommand that writes to the bucket refuses to run when either variable is missing. Before it writes, it authorizes with the key and refuses unless the key is restricted to the settings' bucket. Make the key as an application key for that one bucket, with read and write access, and put its two parts into the environment yourself.

**The record.** `published/pictures.json` in the world folder lists each uploaded address with its SHA-256 digest, size and upload time. Track it in the source repository. A linked build refuses a picture that the record lacks or whose digest differs, and the build's own record holds the digest of `published/pictures.json`.

## Steps

1. **Upload the linked pictures.** `python "<worldbuilder>/scripts/world_release.py" pictures --world <world>` prints what it would add, replace and keep, and the PNG metadata keys it found (names only). Read that list before anything goes public: a public picture cannot be taken back. Then run it again with `--apply`. It uploads each picture as its original bytes (`image/png`, `Cache-Control: max-age=300`) and writes the record after each upload, so a broken run is run again and resumes. It then fetches with no login twenty random addresses not yet verified and every unverified replaced address (up to twenty), so a resumed run also checks the broken run's work, and marks each passing address `verified` in the record; a picture already in the bucket with the right bytes is recorded without a second upload. The fetch retries every 30 seconds for at most 10 minutes. Commit `published/pictures.json`.
2. **Build each variant.** `... build --world <world> --content <name> --pictures linked --tag v1`, and again with `--pictures packed`. Files land in `<world>/exports/releases/<tag>/` with a record beside each. An existing file is refused. Commit the world's tracked files first: a record made from changed files cannot be published.
3. **Tag the source.** `... tag-source --world <world> --tag v1` pushes the source commit's tag to the source repository. It checks that the active GitHub login owns that repository.
4. **Publish the release.** `... publish --world <world> --tag v1` uploads every file of the tag to `<releases prefix>/<tag>/`, checks size and SHA-1 against what B2 reports, fetches each linked file with no login and compares its SHA-256, then writes `<releases prefix>/index.html`, a short page that lists each published version with a link to each of its files. A tag is published once the index lists it. A run that stops before then is run again and finishes. A listed tag whose files equal the records is reported as done. A listed tag that differs is refused, and nothing is uploaded again. `publish` refuses a record built from changed files, a `published/pictures.json` that differs from the one the linked files were built with, and a tag that the source repository does not hold at the recorded commit.

`pictures --apply --override ADDRESS=FILE` uploads a given file at an existing address for one run, which tests that an installed world picks up a replaced picture; the next run without it uploads the world's picture again as one more version.

## Limits

- The command reads world files whose picture fields are paths to source pictures, not the tracked `asset://` exports of this skill.
- It runs no audit. Run the checks in `export-procedure.md` section 6a on each content version first.
- The packing rules (lossy WebP, quality 90, method 4, mode kept, EXIF orientation applied) are held equal to the world packer's by hand.
