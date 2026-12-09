# Release Procedure

*Reference file for `worldbuilder-ainime-export`. It covers a world kept as a world repository: one set of source files that produces every release variant. It does not replace the archive build in `export-procedure.md` section 7; use that for a world whose archive is tracked as files.*

---

## What the release command does

`scripts/world_release.py` (resolve `<worldbuilder>` as `export-procedure.md` describes) builds one `.sbworld` file from two settings: the content version and the picture mode.

- **Content version:** a name in the world's `release.json`, each with its own built world file. Versions differ in text; they share pictures and the world id.
- **Picture mode:** `packed` converts each picture to WebP and bundles it in the archive. `linked` points each picture field of a kind listed in `linked_kinds` at a web address and bundles nothing for it; each kind not listed there is packed inside the file as in `packed`. A linked file stays small. Whether an installed world shows a replaced picture at a linked address without a new import is unverified until the pilot's refresh test has run in Ainime.

The command names no world, account or repository. All of that is in `release.json` at the root of the world folder. The settings hold no token.

**Install.** The command needs the `huggingface_hub` and Pillow packages. Install them on a local machine with `python -m pip install --user huggingface_hub Pillow`. The command checks both imports before anything else and refuses, printing that line, when either is missing.

```json
{
  "name": "My-World",
  "contents": {"club": {"world_file": "club/world.json"}, "gemini": {"world_file": "gemini/world.json"}},
  "host": {"kind": "huggingface", "repository": "OWNER/NAME", "branch": "main", "mature": true},
  "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
  "releases": {"prefix": "releases"}
}
```

The host is a Hugging Face dataset repository, public. A linked picture's address is `https://huggingface.co/datasets/<repository>/resolve/<branch>/<pictures prefix>/<address>`; the command builds it from the settings. A picture's address comes from its place in the world, never from its file name, so a redrawn picture keeps its address: `sprites/<character>/<sprite set>/<expression>.png`, `locations/<location entry name>.png`, `menu/background.png`, `menu/thumbnail.png`. A replaced picture is committed under the same name; the repository's history keeps the older versions, and the address serves the newest at once. The command builds only add-or-replace commits to the host: no code path deletes or renames anything in the host repository, and no address is ever deleted or renamed.

**Mature repositories.** When `mature` is true, the repository's `README.md` must carry the tag `not-for-all-audiences` in its metadata block before any picture goes up. `pictures --apply` fetches the README with no login first and refuses when the tag is missing. A new repository has no README, so the first one comes from `readme --apply`, which commits the empty, tagged form that `publish` later replaces; run it once, before the first `pictures --apply`. Every README the command writes keeps the tag.

**The token.** The command reads the token only from the environment variable `HF_TOKEN`, and never writes it to a file, a record, a log line or an error message. A subcommand that writes to the repository refuses to run when it is missing. Before it writes, it asks the Hub who the token belongs to and refuses unless that token can write to the settings' repository. Make a fine-grained token with write access to that one repository, and put it into the environment yourself.

**The record.** `published/pictures.json` in the world folder lists each uploaded address with its SHA-256 digest, size and upload time. Track it in the source repository. A linked build refuses a picture that the record lacks or whose digest differs, and the build's own record holds the digest of `published/pictures.json`.

## Steps

1. **Commit the first README.** `python "<worldbuilder>/scripts/world_release.py" readme --world <world>` says what it would do and commits nothing. Run it again with `--apply` on a new repository: it commits one `README.md` (the metadata block with the tag when `mature` is true, and no version listed), then fetches it with no login and confirms the tag. It refuses, and writes nothing, when the repository already holds a `README.md`. Skip this step for a repository that already has a tagged README.
2. **Upload the linked pictures.** `python "<worldbuilder>/scripts/world_release.py" pictures --world <world>` prints what it would add, replace and keep, and the PNG metadata keys it found (names only). Read that list before anything goes public: a public picture cannot be taken back. Then run it again with `--apply`. It commits each picture as its original bytes, at most 500 files per commit, and writes the record after each commit, so a broken run is run again and resumes. It then fetches with no login twenty random addresses not yet verified and every unverified replaced address (up to twenty), so a resumed run also checks the broken run's work, and marks each passing address `verified` in the record; a picture already in the repository with the right bytes is recorded without a second upload (the Hub's SHA-256 is compared; where the Hub reports none, the file is fetched with no login and hashed). The fetch retries every 30 seconds for at most 10 minutes. Commit `published/pictures.json`.
3. **Build each variant.** `... build --world <world> --content <name> --pictures linked --tag v1`, and again with `--pictures packed`. Files land in `<world>/exports/releases/<tag>/` with a record beside each. An existing file is refused. A build folder that will not be published may be deleted by hand. Commit the world's tracked files first: a record made from changed files cannot be published.
4. **Tag the source.** `... tag-source --world <world> --tag v1` pushes the source commit's tag to the source repository. That git tag is the source commit of the release, and the README names it. It checks that the active GitHub login owns that repository.
5. **Publish the release.** `publish` runs only on Kevin's approval. `... publish --world <world> --tag v1` commits every file of the tag to `<releases prefix>/<tag>/`, one commit per file, checks size and SHA-256 against what the Hub reports (or against the fetched bytes where it reports none), fetches each linked file with no login and compares its SHA-256, then commits the repository's `README.md`: the metadata block and a short list of each published version with its source commit (`Source commit: <hash>`, the source repository's git tag of that name) and a link to each of its files. It reads the README back, and when every check has passed it removes the tag's local folder `exports/releases/<tag>/` and says so, with no further question: no release file is stored locally, the pictures stay local as the master copy, and a world is rebuilt from its source when needed. The repository's page on the Hub is the link to share. A tag is published once the README lists it. A run that stops before then removes nothing, is run again and finishes. A second `publish` of a listed tag checks the host files against the README listing, and the listing's commit against the source repository's remote tag. With the local folder present it also checks each local file against its record and the records against the listing, then removes the folder; without it, it repeats none of the record-only checks, which the first publish passed. A listed tag whose host files differ is refused, and nothing is committed again. When a listed entry names no commit (a README written before commits were named), `publish` fills it from the source repository's remote tag and refuses if that tag is missing. `publish` refuses a record built from changed files, a `published/pictures.json` that differs from the one the linked files were built with, and a tag that the source repository does not hold at the recorded commit. When the folder cannot be removed (another program holds a file open), it stays whole and the next `publish` removes it. When a failed delete leaves a folder named `.removing-<tag>` in `exports/releases`, the next `publish` of that tag removes it. Delete no release folder by hand, except a build that will not be published. The README write is guarded by the Hub revision it was read at; when the repository changed meanwhile, `publish` leaves the README unwritten, removes nothing locally, and is run again; on a first publish the release files may already be uploaded, and the run finishes them.

`pictures --apply --override ADDRESS=FILE` commits a given file at an existing address for one run, which tests that an installed world picks up a replaced picture; the next run without it commits the world's picture again as one more version.

## Limits

- The command reads world files whose picture fields are paths to source pictures, not the tracked `asset://` exports of this skill.
- It runs no audit. Run the checks in `export-procedure.md` section 6a on each content version first.
- The packing rules (lossy WebP, quality 90, method 4, mode kept, EXIF orientation applied) are held equal to the world packer's by hand.
