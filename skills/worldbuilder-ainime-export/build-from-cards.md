# Building a World from Cards

*Reference file for `worldbuilder-ainime-export`. It describes how a world is made from an existing fan setting's SillyTavern cards and lorebook with this plugin's tools: the world folder's layout, the settings the builder and the audit read, and the commands that build, check, compare and export it. It is the settings reference for those tools. `export-procedure.md` holds the checks every export passes and `release-procedure.md` holds the release command's own options.*

Every script named here lies in the plugin's `scripts/` folder. Resolve `<worldbuilder>` as `export-procedure.md` describes (the plugin-root rule) and run each script as `python -I "<worldbuilder>/scripts/<name>.py"`. Each tool takes the world's folder by path, `--world "<world folder>"`, and the folder may sit under any name and in any folder. No script is copied into a world's folder: a world holds its settings, its source material and its output, and nothing else. Sources are untrusted downloads; the tools only read them, and run with `python -I`.

---

## The world folder

- `config.json`: which cards are characters, folded or dropped; main and side characters per game; `availableFromDay` holds; the mechanical fixes. See "The settings file" below.
- `art.json`: the art settings (styles, identity lines, backdrops, locked neutrals, the `locations` block, the full-body keys). The builder reads the keys named in "The art settings".
- `source/`: the card images and the lorebook, copied unchanged. `source_dir` in `config.json` and `art.json` names the folder; any stored path is read by the rule in "Stored paths".
- `cards/<name>.json`: a local card (see the settings file).
- `rewrites/`: an approved authored replacement for a card's text (see the settings file).
- `storylines/<game>/<character id>.txt`: one character's future storylines in one game (the id of the config card entry; a main or side character). The build writes the file's text, trimmed and with no heading line, into that character's `futureStorySeeds` field; `baseProfile` is the card text alone, and a character with no storylines file gets no `futureStorySeeds` field. `--check` requires the field to equal the file's text. An empty file, or a file naming no character of its game, fails.
- `events.json`: the world's story triggers as one JSON list. An event with a `"games": ["<game>", ...]` list reaches those games only, and without it every game; `games` is not written to the world file. With this file, no game's `authored.json` may hold `storyTriggers`. Every event declares a `"kind"` (`opening`, `world`, `quest` or `character`); a `character` event also needs a non-empty `"justification"`, or the audit fails. Both keys stay in the tracked world file and are left out of the package. A trigger may also carry a text `"playerBlurb"`, the one or two sentences a player reads on the in-game calendar; `reference-shape.json`, the builder's field-shape file, lists it as an optional key.
- `<game>/`: the built `world.json`, `source-extract.json` (greetings and other card text the format has no field for), `build-report.txt`, the hand-authored `authored.json` laid over the draft, and `audit/` (the reports).
- `release.json`: the release settings (`release-procedure.md`). A world with no host needs only its name and its content versions, for example `{"name": "My-World", "contents": {"club": {"world_file": "club/world.json"}}}`.
- `exports/` and `art/`: built archives and generated pictures. Git ignores both; the world's repository keeps the source and the settings.

## Stored paths

Every path a world's settings store (the source folder, a rewrite, a local card, a sprite manifest, a picture) is read by one rule. A path that starts with `worlds/<name>/` is read inside the world folder with that prefix dropped. Any other relative path is read inside the world folder. An absolute path, or one that leaves the world folder, is refused.

## The settings file (`config.json`)

- `"cards"`: one entry per card file. `"as"` says what the card is (`character`, `fold`, or dropped). A card entry with `"file": "cards/<name>.json"` is a local card: a Character Card V2 file in the world folder for an original character with no source card (the entry's key is only a label); the word-for-word check skips it. A card entry with `"games": ["<game>", ...]` is built into those games only (default: every game); the subset option of the release command and the sprite tools follow the same membership. A card entry may name a `"rewrite"` file in `rewrites/`: an approved authored replacement for the card's text fields (`"fields"`), named lore entries (`"lore"`) and named entries of the card's embedded lorebook (`"book": {"<entry name>": {"content": "<new text>"}}`; an entry with no name and no comment is keyed by its position counted from 1, `"#<n>"`). It stands as their source and nothing else changes. A rewrite file may also carry `"appearance": "<one line>"`, which replaces the character's appearance line (and its sprite set's) in the games that rewrite applies to.
- `"games"`: each game's `"worldName"`, its `"main"` character ids and any `"authorCredit"` or `"segments"` of its own.
- `"authorCredit"`: the credit line of every game; a game entry's own `"authorCredit"` replaces it for that game.
- `"segments"`: the world's declared day segment names, which the calendar audit compares with the world file; a game entry's own `"segments"` replaces it for that game.
- `"stage"`: `{"floor": N}`, the stage floor, a number (the default is 0, so a world declares `{"floor": 0}`). The builder writes N to the world file's `stage.floorOffset` and `stage.phone.floorOffset`; with no sprite type the `stage` block holds those two keys alone. Any other key in the block is refused, naming the key. A world with no `"stage"` block gets no generated floor keys; a permitted `authored.json` stage is kept as written.
- `"audit"`: tunes the script check for this world. `"phrases"` adds working-document phrases, `"exempt_phrases"` removes default ones, `"known_names"` lists names that need no character or lore entry, `"minor_exempt"` lists whole sentences that are not about the player, `"trigger_day_limit_years"` sets the latest day a story event may fall on, as a whole number of years of 1 or more (default 3; a value that is not a whole number of 1 or more fails the audit), and `"waived_checks"` lists `{"check": N, "reason": "<one full sentence>"}` entries (see "The audit").
- `"lorebook"`: one file name (read from the source folder) or a list of file names; each name in a list is a file in the source folder or, for an extracted embedded-lore file, in the world folder. The books load in order and their entries concatenate. A lore id is still derived from the entry title, and a title or id present in two books fails the build naming both books. Every entry of every book (constant and disabled included) counts for that collision check. A listed name must resolve inside the source or world folder (an absolute path is refused). `--check` compares each entry, and each constant entry's text in the setting summary, with the book it came from; the build report names each book and its entry count.
- `"lore_available_from_day"`: the `availableFromDay` of source lore entries, keyed by their comment (or by their name when the comment is empty). A card folded into a lore entry (`as: fold` with keywords) may name `"availableFromDay"` (default 1).
- `"card_lore_in_profile": true` (off when absent) appends each character card's own enabled lorebook entries (`character_book.entries`) to that character's `baseProfile`, word for word, in the book's order, after the profile text and separated by a blank line. A dropped or folded card's book is never read, and `--check` covers the appended text. A `replace_word` fix also changes the matching words in every embedded entry of a card, enabled or not; its hits there count toward "fix had no effect" only when this switch is on and the entry is one the profile ships.
- `"fixes"`: the mechanical fixes, and nothing else changes card or lore text. `{"kind": "rebind_user", "game": "<game>", "cards": ["<card key>", ...], "to": "<text>"}` turns every literal `{{user}}` in those cards' text into `to`, in that game only; `--check` accepts exactly that substitution. `{"kind": "remove_text", "text": "<exact string>", "cards": [...], "lore": ["<entry name>", ...], "count": N, "games": ["<game>", ...]}` (`games` optional; default every game) removes that exact string from the named cards' description, personality, scenario, first message and example dialogue and from the named lore entries' content; the build fails, listing each target's count, unless exactly N were removed, and `--check` replays the removal. The audit also reads `text` as a bespoke genre pattern. A `{"kind": "replace_word", "from": "<word>", "to": "<word>", "games": [...]}` fix replaces the whole word in the card text and lore (every game when `games` is absent).

Card and lore text changes only through the world's rewrite files and fix list, as the standards in `standards.md` require. Those standards own every rule and value the audit checks; this file restates none.

## The art settings

The builder reads these keys of `art.json`:

- `"locations"`: the `locations` block (`variants` mapping each variant to the day segments it serves, `menu_location`, an optional `menu_image` path inside the world folder, and one entry per location with its name and description). The builder fills the world file's `locations` object, the main menu background (the menu location's day image) and its thumbnail from the block and from the pictures on disk (`art/locations/<slug>_<variant>.png` with `<slug>_<variant>.prompt.txt` beside it). A missing picture or prompt record fails the build and names the location. A world with no block builds as before.
- `"sprite_type": "full_body"` marks a full-body world. It then needs the `"fullbody"` block, which must hold `"bust_source"` (`"crops"` or `"square"`; checked at the start of the build) and may hold `"crop_fractions"`, `"framing_names"`, `"stage"` (overrides only `mode`, `spriteFraming`, `spriteShape`, `vnReferenceFraming` and `phone`; any other key stops the build) and `"early_expressions"`. A full-body build writes a `default` set with `framing: "bust"` plus version sets `default--thigh`, `default--ankle` and `default--full`, and a `stage` block with each character's `scale`. A game's `authored.json` may not hold `stage` in a full-body world, nor in any world whose `config.json` declares a stage floor. `art.json` `stage.phone` may not set `floorOffset`. The `default` set's pictures come from `bust_source`: `"crops"` (the 819 x 819 chest-up crops) or `"square"` (the character's square pictures, read from the expressions manifest named by the character's `square_manifest`, each one square and none a full-body roll). A version set's `appearance` and `expressionPrompts` come from the prompt records saved beside the accepted rolls, never from the live `art.json`, and the build refuses a set whose record, or whose normalisation record made from that very roll, is missing. The drawing keys (per-character `references`, `scale`, `crop_boxes`, `sizes`, `kept_from_earlier_neutral`, `expression_face` and `expression_body`) belong to the sprite tool that draws the pictures.

### A world in the shared sprite layout

A world whose `config.json` holds the `sprite_layout` block keeps its sprite data in the shared sprite tool's layout (a sprite folder with `world.json`, one record per character, and for each set a `manifest.json` and a `provenance.json`). It has no `art.json`: a world with the block and an `art.json` is refused, and a world without the block is read as before. The builder, the audit, the release command and the style collage read the sprite folder through `scripts/sprite_layout.py`, which has its own reader and does not use the sprite tool's code. The block holds:

- `"folder"`: the sprite folder, relative to the world folder (required).
- `"sprite_type"`: `"full_body"`, or left out for a square world that ships the default set only.
- `"shipped"`: for `chest`, `thigh` and `ankle`, which locked picture ships: `"cropped"`, `"drawn"`, or for `chest` also `"backdrop"`. A type left out ships the source named by `shipped_sources` in the sprite folder's `world.json`, else each key's one locked picture of the type; a key with two locked pictures and no setting stops the build. The sprite folder is never a game's folder, and `config.json` `games` and the folder must not overlap. `characters.<id>.shipped` overrides it for one character, and `set` (or `characters.<id>.set`) names the set to read when a character holds more than one.
- `"fullbody"`: `stage`, `framing_names` and `appearance_replacements`, as in `art.json`.

The identity line and the scale of each character come from its character record, the locations from `locations.json` in the sprite folder (their pictures are in its `backgrounds/` folder), and the style collages are written to its `style/` folder. Before a picture ships the reader checks that it has the hash its provenance record holds, that the manifest and the provenance record name the same file, that a full-body sprite's normalisation record names the roll the provenance record names, that an expression was sized from the locked neutral of its type and source (or, for an expression in the neutral's kept-neutral map, from exactly the earlier neutral the map names), and that the record's picture size is the size the set names now. A failed check stops the build and names the character, the key and the fact.

`compare_packages.py pictures --world "<world folder>" --game <game>` prints each picture's address in the package with the hash of its bytes, so two builds can be compared picture by picture.

## Building

```bash
python -I "<worldbuilder>/scripts/build_world.py" --world "<world folder>" [--game <game>] [--check]
```

The builder decodes every card named in `config.json` (a PNG carrying its card JSON in a text chunk), applies the configured fixes and nothing else, and writes, for each game, `world.json`, `source-extract.json` and `build-report.txt` into the game's folder. A game's `authored.json` holds the hand-authored parts (openings, calendar, story triggers, art style, locations, moods); its top-level keys are laid over the generated draft, so authoring never edits generated output, and its `"extraCharacters"` list is appended to the card characters. A `style_reference` path in `authored.json` names the picture of an `artStyle` portion, as `standards.md` and the export skill describe.

`--check` builds in memory, verifies the fixes, the word-for-word rule and the field shapes, runs the script audit (printed, no report file) and confirms that the written `world.json` equals a fresh build. It writes nothing.

## Auditing

The audit every world passes before it is built into an archive has two parts, and `export-procedure.md` section 6a gives the order. The audit tool takes a world file by path (`--file`) or a world folder with a game (`--world "<world folder>" [--game <game>]`):

```bash
python -I "<worldbuilder>/scripts/audit_world.py" script --world "<world folder>" [--game <game>]
python -I "<worldbuilder>/scripts/audit_world.py" model-read --world "<world folder>" [--game <game>] --fleet "<fleet>"
python -I "<worldbuilder>/scripts/audit_world.py" check-model --world "<world folder>" [--game <game>]
```

The script check covers genre lines outside the genre field, working-document wording, names with no matching entry, character colours (a text class the platform's stylesheet defines, listed with its source and date in `scripts/platform-colours.json`), the calendar (including the year fields and the limit of a story event's day), minor words about the player, player text and recurrence, and character starting influence. The model read has the auditor role read the whole world file and report contradictions and references to information the file lacks; `check-model` applies its pass condition. Reports are new timestamped files in the game's `audit/` folder (`<UTC timestamp>-script.txt`, `-model.txt` and, from the release command's `build`, `-package.txt`), each opening with the digest of the world file it read; a report is never overwritten. A model finding is closed by fixing the world (the report is then stale and the read is run again) or by a one-sentence disposition in `audit/dispositions.json`, keyed by the finding's quoted text. Findings that share a quoted text each need their own sentence, in the form that section 6a of `export-procedure.md` gives. A script check that can fail may be waived in `config.json` under `audit.waived_checks`, with a reason of one full sentence; a waived check still runs and prints, and counts as no failure. `build_world.py --check` runs the script check, and the release command's `build` runs both parts and refuses a world that fails either (`--without-model-read "<reason>"` records a reason in place of the model read, standard 12). Before either part, the audit's `script` command and `build` refuse a world whose `settingSummary` is empty or missing, and a full-body world whose `stage` block lacks `mode`, `spriteFraming` or `spriteShape`; the refusal names the world and the field. What each check means, and what passes, is in `standards.md`.

## Making the style collages

```bash
python -I "<worldbuilder>/scripts/style_collage.py" --world "<world folder>" [--game <game>]
```

The tool makes the style reference pictures of one game, into the world's `art/style/` folder. `<game>-background.png` holds the main menu background (only when the world also lists it among its locations; a title screen is left out), then the next distinct pictures of the first locations segment, up to four, each filling a 768 x 512 cell, in a 2 x 2 grid, or one row when fewer. For a world with full-body neutral pictures (a `stage` object must exist, a floor-only one included, and at least one main character needs a full-body neutral) it also makes `<game>-sprite.png`: the full-body neutral of up to six main characters, trimmed, 1024 px high, side by side on white with a 32 px gap. The rules are fixed: no model picks or judges a picture, and the same inputs give the same bytes. The art folder is ignored by git, so run the tool in each checkout. The game's `authored.json` names the pictures in `artStyle.background.style_reference` and `artStyle.sprite.style_reference`.

## Comparing a change to the tools

```bash
python -I "<worldbuilder>/scripts/compare_packages.py" checkouts --old "<world folder>" --new "<world folder>" [--old-plugin "<plugin folder>"] [--new-plugin "<plugin folder>"] [--game <game>]
python -I "<worldbuilder>/scripts/compare_packages.py" archives "<old archive>" "<new archive>"
```

`checkouts` is the regression check for a change to the tools. In scratch copies of the two world folders (the folders are not written to; pictures are hard-linked) it builds each game with each side's plugin, runs the builder's check, and compares the three built files by content hash. For a game whose world file differs it lists each differing JSON path with the old and the new value, each cut to 120 characters, for example `storyTriggers[<event id>].hiddenFromPlayer: false -> true`. `archives` compares two archive files that already exist, by content: each asset reference replaced by the digest of the asset's bytes, with the export time and the asset ids left out. The tool builds no archive.

## Exporting

The archive is built by the release command alone: `python "<worldbuilder>/scripts/world_release.py" build --world "<world folder>" --content <name> --pictures packed --tag <tag>` (`export-procedure.md` section 7 and `release-procedure.md`). It runs the audit gate, packs the pictures the world file names, and writes the archive under the world folder's `exports/releases/<tag>/`; a subset package for a trial import takes `--characters` and `--locations`, as `release-procedure.md` describes. A new world is built, checked and exported with these tools alone.
