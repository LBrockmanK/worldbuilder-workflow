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
  "contents": {"club": {"world_file": "club/world.json"}, "extended": {"world_file": "extended/world.json"}},
  "host": {"kind": "huggingface", "repository": "OWNER/NAME", "branch": "main", "mature": true},
  "pictures": {"prefix": "pictures", "linked_kinds": ["sprite", "location", "menu"]},
  "releases": {"prefix": "releases"},
  "card": {
    "art_model": "Sprites: [model name]. Locations and menu pictures: [model name].",
    "description": "A longer description of the world.",
    "attributions": ["Music by NAME."],
    "license": {"id": "cc-by-nc-4.0"},
    "versions": {"club": "One line on this content version.", "extended": "One line on this content version."}
  }
}
```

The host is a Hugging Face dataset repository, public. A linked picture's address is `https://huggingface.co/datasets/<repository>/resolve/<branch>/<pictures prefix>/<address>`; the command builds it from the settings. A picture's address comes from its place in the world, never from its file name, so a redrawn picture keeps its address: `sprites/<character>/<sprite set>/<expression>.png`, `locations/<location entry name>.png`, `menu/background.png`, `menu/thumbnail.png`. A replaced picture is committed under the same name; the repository's history keeps the older versions, and the address serves the newest at once. The command builds only add-or-replace commits to the host: no code path deletes or renames anything in the host repository, and no address is ever deleted or renamed.

**Mature repositories.** When `mature` is true, the repository's `README.md` must carry the tag `not-for-all-audiences` in its metadata block before any picture goes up. `pictures --apply` fetches the README with no login first and refuses when the tag is missing. A new repository has no README, so the first one comes from `readme --apply`, which writes the full card; run it once, before the first `pictures --apply`. Every README the command writes keeps the tag.

**The card.** The repository's `README.md` is the world's dataset card. The command writes it whole, in one form for every world, from `release.json` and the world file. Only the published version list is not generated: `publish` writes that list, and the next write of the card keeps it. An edit made on the website is overwritten at the next write, so change the card in `release.json` or in the world file, and write it again.

The `card` block of `release.json` holds the words the world file does not:

- `art_model` (text, required): which models made the pictures, as the world's author states it. The card prints it as written. A statement for each picture kind, such as sprites, locations and menu pictures, is the usual form.
- `description` (text, optional): a longer description, printed after the genre.
- `attributions` (a list of one-line texts, optional): credits beyond the world file's `authorCredit`, one list entry for each line.
- `license` (optional): either `{"id": "<Hugging Face licence id>"}`, or `{"name": "<name>", "link": "<address>"}` for a licence the Hub does not list. The name is lowercase letters, digits, dots and hyphens only, because the Hub accepts no other form. The link is one `http` or `https` address.
- `versions` (a map from each content version name to one line of text): required, with an entry for every content version, when the world has two or more content versions, and optional otherwise. The card prints one line for each version, in the order of `contents`.

A part whose source is absent is left out of the card. The command refuses to write, and writes nothing, when `art_model` is missing, when a field has the wrong shape, when the block holds a key that is not listed above, or when `versions` is incomplete or names a content version the world lacks. It makes three more refusals:

- No card text may hold a line of the form `## <one word>`, or a line shaped like a file entry of the version list. The card texts are the world's name, setting summary, genre and author credit, and the block's art model, description, attributions and version lines. The reader of the version list would take such a line for part of the list. A heading of two or more words is fine.
- A world with `menu` in `linked_kinds` must name a main-menu thumbnail in its world file, because the card shows that picture from its linked address.
- The Hub validates the full card before the command writes anything: `publish` before its first upload, and `readme --apply` before its commit. A licence id the Hub does not know therefore stops the run with nothing written.

Each part of the card is read from one place, in the card's order:

- The metadata block: the mature tag from `host.mature`, and the licence from `card.license` when the block names one.
- The picture: the world's main-menu thumbnail at its linked address, when `menu` is a linked kind. With no linked `menu` kind the card shows no picture.
- The title, the setting summary, the genre and the author credit: the world file of the first content version in `contents`. When another content version's world file differs in one of these, the command prints a warning and goes on.
- The longer description, the further attributions, the art model and the per-version lines: the `card` block.
- The text on linked and packed files, and the text on downloading a `.sbworld` file and importing it in Ainime: the command, the same on every card. The import text points to Ainime and its own instructions.
- The published version list, with each version's source commit and file links: the card on the host.

**The token.** The command reads the token only from the environment variable `HF_TOKEN`, and never writes it to a file, a record, a log line or an error message. A subcommand that writes to the repository refuses to run when it is missing. Before it writes, it asks the Hub who the token belongs to and refuses unless that token can write to the settings' repository. Make a fine-grained token with write access to that one repository, and put it into the environment yourself.

**The record.** `published/pictures.json` in the world folder lists each uploaded address with its SHA-256 digest, size and upload time. Track it in the source repository. A linked build refuses a picture that the record lacks or whose digest differs, and the build's own record holds the digest of `published/pictures.json`.

## Steps

1. **Write the card.** `python "<worldbuilder>/scripts/world_release.py" readme --world <world>` prints the card it would write and commits nothing. Run it again with `--apply`: on a new repository it commits the first full card, with no version listed, and on a repository that has a card it rewrites that card and keeps its published version list. The command first checks the card's source (the `card` block and the world file) and refuses, writing nothing, on a refusal listed under The card. It has the Hub validate the card, commits on top of the Hub revision it read (when the repository changed meanwhile it writes nothing and is run again), and fetches the card with no login to confirm the tag. It checks the files of every listed version on the host before a rewrite and refuses on a difference. A card that is already current is left alone. Run it once on a new repository before the first `pictures --apply`, and again after every change to the `card` block or to the world file's card text (name, setting summary, genre, author credit).
2. **Upload the linked pictures.** `python "<worldbuilder>/scripts/world_release.py" pictures --world <world>` prints what it would add, replace and keep, and the PNG metadata keys it found (names only). Read that list before anything goes public: a public picture cannot be taken back. Then run it again with `--apply`. It commits each picture as its original bytes, at most 500 files per commit, and writes the record after each commit, so a broken run is run again and resumes. It then fetches with no login twenty random addresses not yet verified and every unverified replaced address (up to twenty), so a resumed run also checks the broken run's work, and marks each passing address `verified` in the record; a picture already in the repository with the right bytes is recorded without a second upload (the Hub's SHA-256 is compared; where the Hub reports none, the file is fetched with no login and hashed). The fetch retries every 30 seconds for at most 10 minutes. Commit `published/pictures.json`.
3. **Build each variant.** `... build --world <world> --content <name> --pictures linked --tag v1`, and again with `--pictures packed`. Files land in `<world>/exports/releases/<tag>/` with a record beside each. An existing file is refused. A build folder that will not be published may be deleted by hand. Commit the world's tracked files first: a record made from changed files cannot be published.
4. **Tag the source.** `... tag-source --world <world> --tag v1` pushes the source commit's tag to the source repository. That git tag is the source commit of the release, and the README names it. It checks that the active GitHub login owns that repository.
5. **Publish the release.** `publish` runs only on Kevin's approval. `... publish --world <world> --tag v1` commits every file of the tag to `<releases prefix>/<tag>/`, one commit per file, checks size and SHA-256 against what the Hub reports (or against the fetched bytes where it reports none), fetches each linked file with no login and compares its SHA-256, then commits the repository's `README.md`: the same full card that `readme` writes, with the new version added to the list of published versions, each with its source commit (`Source commit: <hash>`, the source repository's git tag of that name) and a link to each of its files. It reads the README back, and when every check has passed it removes the tag's local folder `exports/releases/<tag>/` and says so, with no further question: no release file is stored locally, the pictures stay local as the master copy, and a world is rebuilt from its source when needed. The repository's page on the Hub is the link to share. A tag is published once the README lists it. A run that stops before then removes nothing, is run again and finishes. A second `publish` of a listed tag checks the host files against the README listing, and the listing's commit against the source repository's remote tag. With the local folder present it also checks each local file against its record and the records against the listing, then removes the folder; without it, it repeats none of the record-only checks, which the first publish passed. A listed tag whose host files differ is refused, and nothing is committed again. When a listed entry names no commit (a README written before commits were named), `publish` fills it from the source repository's remote tag and refuses if that tag is missing. `publish` refuses a record built from changed files, a `published/pictures.json` that differs from the one the linked files were built with, and a tag that the source repository does not hold at the recorded commit. When the folder cannot be removed (another program holds a file open), it stays whole and the next `publish` removes it. When a failed delete leaves a folder named `.removing-<tag>` in `exports/releases`, the next `publish` of that tag removes it. Delete no release folder by hand, except a build that will not be published. The README write is guarded by the Hub revision it was read at; when the repository changed meanwhile, `publish` leaves the README unwritten, removes nothing locally, and is run again; on a first publish the release files may already be uploaded, and the run finishes them.

`pictures --apply --override ADDRESS=FILE` commits a given file at an existing address for one run, which tests that an installed world picks up a replaced picture; the next run without it commits the world's picture again as one more version.

## Limits

- The command reads world files whose picture fields are paths to source pictures, not the tracked `asset://` exports of this skill.
- It runs no audit. Run the checks in `export-procedure.md` section 6a on each content version first.
- The packing rules (lossy WebP, quality 90, method 4, mode kept, EXIF orientation applied) are held equal to the world packer's by hand.
