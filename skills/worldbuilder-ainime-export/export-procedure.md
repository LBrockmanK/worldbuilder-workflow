# Export Procedure

*Reference file for `worldbuilder-ainime-export`. It holds the checks and steps that run after `world.json` is written and before the `.sbworld` archive is built. The skill's field sections say what to write; this file says how to prove the result is sound. It carries the lessons of the Fields of Mistria export.*

---

## Order of the steps

1. On a re-export, when an `.sbworld` already exists: do the picture preservation steps (section 2) first, so the existing pictures are inventoried and kept as picture files in the project before anything is built.
2. Write or edit the project's versioned `exports/ainime/world.json` (see "Updating an Existing Export" in the skill). Its picture fields are paths to picture files inside the project (see "What the export keeps" below).
3. Reconcile each character's `baseProfile` with its card (section 5).
4. Run the pre-flight check (section 1). Every line is pass or fail. A failure blocks the export until resolved.
5. Run the can-this-ever-fire detection (section 3). It runs only after the pre-flight check passes.
6. Run the derived-output check (section 6) when the world has `reference/sheets/`.
7. Run the two-part audit (section 6a) on the final `world.json` (the model read gives way only to `--without-model-read`, section 7).
8. Build the archive with the release command (section 7).

When the export needs condensing, use the adjustment order in section 4, then repeat from step 3.

**Running the plugin's scripts.** The scripts belong to the plugin, not the project. Resolve the plugin root, called `<worldbuilder>`, the way the setup skill's Step 2 does, by the first route that works. Call the working tree the session runs in `<session-root>`. (1) `${CLAUDE_PLUGIN_ROOT}`, when it is set and contains `scripts/sbworld_tool.py`. (2) Otherwise read `~/.claude/plugins/installed_plugins.json` and take the `installPath` of the entry whose key starts with `worldbuilder-workflow@`. That entry is a list of installs: when it holds more than one, take the install whose `projectPath` equals `<session-root>`, and the first otherwise. (3) Otherwise glob `~/.claude/plugins/cache/*/worldbuilder-workflow/*/scripts/sbworld_tool.py` and take the directory two levels above the newest match. If no route resolves, stop and tell the user: "The worldbuilder-workflow plugin is not installed where Claude Code can find it. Run `fleet:setup` at `<session-root>`." Run every script as `python "<worldbuilder>/scripts/<name>.py"` and pass the project's paths explicitly, with `<project-root>` the directory that holds `project/`, `notes/` and `exports/`.

**Running the audit tool.** The script check and the model read of the audit (section 6a) run from this plugin: `python -I "<worldbuilder>/scripts/audit_world.py" ...`, with the commands `script`, `model-read` and `check-model`. Call the fleet plugin folder that holds `scripts/role_runner.py` `<fleet>`, resolved the same way as `<worldbuilder>` with the `fleet@` entry of `installed_plugins.json`.

**What the export keeps.** A project's export is these files, all under version control:

- `exports/ainime/world.json`, the world file. Every picture field (a sprite expression, a sprite set's `baseImage`, a location's `url`, `mainMenuBackground`, `mainMenuBackgroundThumbnail`, a character's own `image` and each `artStyle.<portion>.style_reference`) holds a path, relative to the project root, to a picture file inside the project, for example `exports/ainime/assets/<name>.png`. The world file holds no `asset://` reference and the project keeps no `manifest.json` and no asset ids: the release command writes both when it builds.
- `exports/ainime/config.json`, beside the world file: `segments` (the day segment names, standard 1 in `standards.md`) and any `audit` settings (the waived checks with their reasons, the known names, the phrase lists). The audit tool and the release command read it from there.
- `release.json` at the project root, the release settings. A project that has no host needs only a name and one content version, for example `{"name": "My-World", "contents": {"main": {"world_file": "exports/ainime/world.json"}}}`. `release-procedure.md` describes the rest of the file.
- The picture files the world file names, usually in `exports/ainime/assets/`.

The built archive and its record stay out of git: the release command writes them under `exports/releases/<tag>/`, and a subset package for a trial import under `exports/trial/`. The audit reports of the world file are written to `exports/ainime/audit/`, which the project keeps under version control with the world file.

**Calendar year length.** In every check below, the calendar year is `len(calendarConfig.seasons) × calendarConfig.daysPerSeason` for the world's own `calendarConfig`. Never assume a fixed number of days.

---

## 1. Pre-flight check

### Structural completeness

- [ ] `worldName`, `settingSummary`, `genre`, `inspirations`, `tonalInspirations`, `keyTropesAndThemes`, `communityDescription`, `introText`, `initialStoryArc`, `arcManagerGuidance` and `availableExpressions` are non-empty.
- [ ] `settingSummary` is detailed and holds at least 20 words (the platform warns below that). `communityDescription` is a player-facing blurb, not an in-game description. `introText` sets the scene for a new player.
- [ ] `inspirations` and `tonalInspirations` are arrays, one item per source. `keyTropesAndThemes` has 8–12 entries.
- [ ] `calendarConfig` has `seasons`, `daysPerSeason`, `daysOfWeek` and `daySegments`. `eraReminder` is populated, or blank on purpose for a world with no technology restriction.
- [ ] `daySegments` match the segment names the world declares (standard 1 in `standards.md`).
- [ ] `weatherPools` covers every season × segment combination, with no missing cell.
- [ ] `eventCalendarSummary` is populated and matches the story triggers and calendar events.
- [ ] `dailyPlannerDirective` is set if the world has standing daily-structure rules.
- [ ] `dailyInfluenceCapGain` and `dailyInfluenceCapLoss` are written as split keys. `startingYear` and `baseYear` are equal.
- [ ] `influenceMagnitudeTiers` rungs are written in the world's own terms, if set.

### Characters

- [ ] A new world sets `stage.mode`, `stage.spriteFraming` and `stage.spriteShape` as standard 13 in `standards.md` says, and every look has a full-body set (`framing: "full"`, its own set or a version set) with transparent backgrounds. An existing world keeps the `stage` it has.
- [ ] Every character has a non-empty `name`. `lastName` is optional: the live Fields of Mistria export leaves it empty for all 38 characters, and the platform does not need it.
- [ ] Every character has `role`, `baseProfile`, `futureStorySeeds`, `appearance`, `type` and `availableFromDay`.
- [ ] Every character has at least one sprite set, and its Casual set is named `default`. Fewer than the two standardized sets (Casual and Working/Active) is allowed.
- [ ] Every sprite set carries a `neutral` expression, and every expression key in every sprite set is named in `availableExpressions`. A set need not carry all of them: the live Fields of Mistria export has no set with all 28 names, and the most any set carries is 18. The tier a project chooses at the start sets how many expressions to generate (`expression-standard.md`); it is not a pre-flight check, because an existing list may predate the tiers.
- [ ] No character has `availableFromDay` greater than the calendar year length.
- [ ] Each character's introduction scenario is plausible on or after that character's `availableFromDay`, and no trigger introduces the character before that day.
- [ ] `appearance` contains physical description only, with no story content and no personality, and states the apparent age (the age they appear to be, never the real age; rule in `../worldbuilder-character/card-format.md`).
- [ ] Every sprite set has its own `appearance`, starting with the character's unchanged physical-features preamble.
- [ ] `baseImage` matches the set's `expressions.neutral` where both exist.
- [ ] `color` follows standard 7 in `standards.md`. `startingInfluence` is an integer or absent.
- [ ] Every pronoun in `appearance`, per-set `appearance` and `futureStorySeeds` agrees with the note's `sex` field.
- [ ] `baseProfile` prose is complete and in the target range (about 900 tokens supporting, about 1500 major).
- [ ] Each `baseProfile` passes the reconciliation comparison in section 5.

### Story triggers and events

- [ ] Every non-recurring trigger has `triggerOnDay` of at most the world's own limit: three years of calendar length, unless the world's settings file (`config.json`) sets another in `audit.trigger_day_limit_years`. A day past one year is a later-year scene: it is allowed up to the world's limit and listed in section 3. The same ceiling applies to lore entries.
- [ ] Two non-recurring triggers may share a day. The tone-conflict check in section 3 covers them. The live Fields of Mistria export has four such days, including two arrival-day scenes.
- [ ] Every trigger declares `recurrence` (`once`, `yearly`, `seasonal`, `weekly` or `interval`), and every `interval` trigger has a positive `recurrenceIntervalDays`. A repeating trigger is one entry whose `triggerOnDay` is its first occurrence, inside the calendar year.
- [ ] Every trigger has a non-empty `promptInjection`, every trigger the player can see (not `hiddenFromPlayer: true`) has a non-empty `playerBlurb`, a hidden trigger needs none, and no `playerBlurb` gives away a surprise its `promptInjection` holds (standard 2 in `standards.md`).
- [ ] All festival and observance events have `storyTriggers` entries with a repeating `recurrence`.
- [ ] The calendar holds only what standard 2 in `standards.md` allows. Every returned character event and every other exception carries a written justification, and each justification names one of the reasons standard 2 lists.
- [ ] `hiddenFromPlayer: true` is used only as standard 2 in `standards.md` allows.
- [ ] Story intention notes with concrete triggers have `storyTriggers` entries, or stay in the character's Future Storylines (`futureStorySeeds`) under standard 2 in `standards.md`.
- [ ] `arcManagerGuidance` is creative compass guidance, not a game-master prompt.

### Lore entries

- [ ] Every major location has a concept note and a lore entry. The Background NPC guidelines entry is present.
- [ ] Every lore entry has non-empty `content`, and every entry that fires by keyword (neither `alwaysOn` nor `dice`) has at least one keyword.
- [ ] `enabled` is explicitly set on every entry.
- [ ] `availableFromDay` is set per layer on every entry whose concept note has a `layer`, and is at most the world's own limit: three years of calendar length, unless the world's settings file sets another. An entry from a concept with no `layer` carries none, and the export report names each such concept.
- [ ] Keywords are specific whole words. The platform matches whole words only, so every form an entry needs (singular and plural) is listed. No multi-word compound keywords that need an unlikely exact match.

### Locations

- [ ] `locations` is an object keyed by day segment, and a segment's list may be empty.
- [ ] In a world that ships location pictures, each segment named in `daySegments` has at least one location image.
- [ ] Location prompts, in a world that ships location pictures, describe a ground-level perspective, not an aerial or establishing shot.
- [ ] Every location entry has a `name`, and location names use the slug format, in the order place, time of day, then any version (`cafe_night_rain`).

### Art style

- [ ] `artStyle.background` has `style_prefix`, `style_suffix`, `negative_prompt` and a `time_contexts` entry for every day segment, keyed as standard 1 in `standards.md` says.
- [ ] `artStyle.background` passes the background check in standard 9 in `standards.md`. A world that ships no location pictures has no packaged picture to set beside the test sheet, so the world's owner approves the test sheet by itself.
- [ ] `artStyle.sprite` has `style_prefix`, `style_suffix` and `negative_prompt`, tuned for emergent characters (standard 9 in `standards.md`).
- [ ] `artStyle.vnScene` is set and approved (standard 10 in `standards.md`).
- [ ] `artStyle.sprite.clothingRules`, when the world has world-wide costume rules, is a string array with one rule per entry.
- [ ] Negative prompts are written knowing that image models without negative-prompt support ignore them.
- [ ] Sprite prompts do not reference other characters, and location prompts do not reference other locations.
- [ ] Every sprite expression, and every set's `baseImage`, holds the path of a drawn picture that exists in the project. A generation prompt that stood in an expression while the pictures were drawn is replaced by the picture's path first: the release command packs the file a path names and refuses a path with no file.

---

## 2. Picture preservation (re-export only)

An existing `.sbworld` holds generated pictures (location images, character sprites). A re-export must carry forward every existing picture that is not being deliberately replaced. The project keeps those pictures as files and names each one by its path in the world file; the archive's own `manifest.json` lists every bundled asset by `id`, `path`, `mime` and `kind`, and the release command writes a new one at every build.

- [ ] Inventory the existing pictures before rewriting the world file: `python "<worldbuilder>/scripts/sbworld_tool.py" extract <archive> --into exports/ainime/extract-<name>/` unpacks `world.json`, `manifest.json` and `assets/` of an archive into a new folder, so its world file and pictures can be read or taken. It leads to no build: to keep a picture, copy its file into the project's pictures folder and write that path in the world file. Keep the `extract-` prefix: the project's `.gitignore` ignores only folders named `exports/ainime/extract-*/`, so a folder named otherwise would show up to git. `sbworld_tool.py prune --apply` leaves out of an extracted layout's manifest the assets that its world file no longer references: it writes a new, dated manifest and moves no picture, and with `--in-place` it replaces the manifest and moves those pictures into an `assets-pruned-<date and time>/` folder.
- [ ] Carry forward the picture files of all locations unless the location was removed or its picture is being regenerated.
- [ ] Carry forward the pictures of every location set (9:16 and 1:1 beside 16:9). How a set is stored, and its manifest kind, are unverified, so check the picture count per set.
- [ ] Carry forward the picture files of all character sprites unless the sprite is being replaced.
- [ ] The export writes the three Style Reference Images from the world's authored `artStyle.<portion>.style_reference` paths (`background`, `sprite`, `vnScene`), each packed as manifest kind `style_reference`. Carry forward the `style_reference`-kind picture of the old archive only for a portion whose picture the world does not name, unless that reference is being replaced.
- [ ] Verify the asset count in the built archive's `manifest.json`: old count, minus removals, plus additions.
- [ ] Use the project's versioned `world.json` as the source of truth, never the copy inside an old archive.

---

## 3. Can-this-ever-fire detection

Run after the pre-flight check passes. It finds content that will never reach the player.

**Lore entry keyword analysis.** Search for each lore entry's keywords in the whole world file, in two parts: outside the lore entries, and in the content of the other lore entries. Neither part counts a keyword list, the entry's own or another entry's.

*Will never fire (CRITICAL):*
- Keywords that appear nowhere else in the export. If no in-world content would naturally mention the term, the player never meets it and the entry is dead content.

*Unlikely to fire (WARNING):*
- Keywords that appear only in other lore entries. This is a circular dependency: entry A fires only if entry B fires first, and B may be gated too.
- Multi-word compound keywords that need an exact phrase match in conversation.
- Proper nouns that are not character names, location names or terms introduced in the opening arc.

*Fires too often (WARNING):*
- Keywords that are common English words. The platform matches whole words only, so a keyword no longer fires inside a longer word. A missing plural or other form (`dragon` without `dragons`) is the usual cause of an entry that fires too seldom.
- Keywords shorter than 4 characters.

*Timing conflicts (WARNING):*
- An `availableFromDay` that delays a lore entry past the point where its keywords would come up in the story (for example, festival lore gated to after the festival's trigger day).

**Story trigger analysis.**

*Will never fire (CRITICAL):*
- A non-recurring `triggerOnDay` greater than the world's own limit: three years of calendar length, unless the world's settings file sets another. This is the same ceiling as the pre-flight check.

*Listed, not failed:*
- A non-recurring trigger past the first calendar year and within the world's limit is a later-year scene. List each one with the year of play in which it happens, so the human sees that it fires only then.

*Sequencing concerns (WARNING):*
- A trigger's `promptInjection` references a character whose `availableFromDay` is after the trigger day. The character is not introduced yet.
- A trigger references content from a lore entry whose `availableFromDay` is after the trigger day.
- Two triggers on the same day whose prompt injections conflict in tone or plot direction.

---

## 4. Adjustment priority order

When the export needs condensing or tuning, adjust in this order. Earlier items are cheaper to change.

| Priority | Target | Adjustment type | Risk of degradation |
|---|---|---|---|
| 1 | Lore entry keywords | Add synonyms, broaden terms, remove overly specific phrases | Low: keywords are metadata, not prose |
| 2 | Lore entry content | Condense, clarify, remove redundancy with `settingSummary` | Low: lore is supplementary context |
| 3 | Story trigger `promptInjection` | Condense injection text, tighten narrative focus | Medium: injections shape plot direction |
| 4 | Character `baseProfile` | Condense the character note's sections, then re-export. Never edit the profile alone. | Medium: profiles are the AI's primary character knowledge |
| 5 | `settingSummary` | Condense, move detailed lore to lore entries | Medium: always-active context, core to AI behavior |
| 6 | `arcManagerGuidance` | Tighten creative direction, remove redundancy with `settingSummary` | Medium-high: guides the whole narrative engine |
| 7 | `eventCalendarSummary` / `weatherPools` | Condense prose descriptions | Low: supplementary atmosphere, rarely needed |
| 8 | Art style prompts | Do not adjust unless generation quality requires it | High: generation quality is sensitive to prompt changes |

The general principle: adjust metadata and supplementary content first (keywords, lore, weather). Adjust core narrative content (profiles, summary, guidance) only when supplementary adjustments are insufficient. Never adjust art prompts for size reasons.

---

## 5. `baseProfile` and `futureStorySeeds` reconciliation

**Decision, recorded here:** the export settles drift in a character's two card fields by reconciliation, not by derivation. `baseProfile` is a near-verbatim copy of the card, which the export re-assembles and compares. `futureStorySeeds` is writing, not a mechanical copy: Future Storylines are rewritten from Story Seeds, so a generator would need a new card-to-field contract. Reconciliation keeps the card-assembly contract and makes the export prove it.

**The contract** is `card-assembly.md`:

- Verbatim from the character note, apart from the markdown emphasis markers the export strips (shipped profile sections are plain text, so `**Eiland:**` ships as `Eiland:`): the preamble (no heading), Background, Body, Soul, Relationships and Voice / Dialogue. The one change of content is that Relationships ships without its archetype labels (`card-assembly.md`, Relationships).
- Transformed: Future Storylines, rewritten from Story Seeds into the separate `futureStorySeeds` field. Rewrite them when Story Seeds changed since the last export. Keep the exported field otherwise. A profile from an earlier export that still ends with a Future Storylines section has that section moved into `futureStorySeeds` at the next export.
- Never shipped: Intimate Dynamics and Design Notes.

**At every export, first or repeat:**

1. Re-assemble each character's `baseProfile` from the current card under the contract.
2. Diff the result against the exported `baseProfile` and apply the differences to the versioned `world.json`.
3. On a first export, write each character's `futureStorySeeds` from the current Story Seeds. On a repeat export, the last export is the most recent commit that changed the versioned `exports/ainime/world.json`; find it with `git log -1 -- exports/ainime/world.json`. Compare each character's Story Seeds with that character note's Story Seeds at that commit. Where they changed, or the character is new, rewrite that character's `futureStorySeeds` from the current Story Seeds. Then check that every Story Seed title appears as a storyline label in `futureStorySeeds`, and that every storyline label there matches a current Story Seed.
4. Pre-flight comparison: for each profile, compare the preamble and each of the five verbatim sections with the card's, after whitespace normalisation, after removing markdown emphasis markers (`**` and `*`) from the card's text, and, for Relationships, after removing the card's archetype labels. A marker or label left in a profile's Relationships section fails the check. Require a non-empty `futureStorySeeds`, and fail a profile that still holds a Future Storylines section.

**Condensing is made in the card.** If a profile must be shorter (adjustment order, item 4), shorten the character note and re-export. The next export then reproduces the change. A profile edited alone is overwritten by the next export.

**Consequence.** A profile that abbreviates Relationships or condenses Voice / Dialogue by hand deviates from the contract. The next export replaces those sections with the card's. If the abbreviations are wanted, make them in the card first.

---

## 6. Derived-output check

When the world has `reference/sheets/`, run the checker after `world.json` is written and reconciled, and before the archive is built:

```bash
python "<worldbuilder>/scripts/check_coverage.py" export --world-root "<project-root>" --world-json "<project-root>/exports/ainime/world.json"
```

A FAIL line (or a non-zero exit) blocks the build. Fix the card or the export and run the check again. List any FLAGGED and PENDING lines in the Export item's record so the human sees them.

A world with no `reference/sheets/` folder skips this step. The step is not a pre-flight line, because the check needs the sheets and the checker stops at once without the folder.

---

## 6a. The two-part audit

Every export, for a full world as for a quick world, passes the audit in standard 12 in `standards.md` before the archive is built (for the model read, see `--without-model-read` in standard 12). Run it on the final `world.json`, after the pre-flight check, the can-this-ever-fire detection and the derived-output check. A world edit made to fix a finding makes earlier reports stale, so run both parts again after it (with `--without-model-read`, the script check only).

- **Part 1, script check.** A script reads `world.json` and reports pass or fail for each check in standard 12, naming the field and the offending text. The plugin's audit tool runs it on every world; it takes a world file by path (`--file`) or a world folder with a game (`--world <world folder> [--game <game>]`). For a full world:
  ```bash
  python -I "<worldbuilder>/scripts/audit_world.py" script --file "<project-root>/exports/ainime/world.json" --segments <the names from calendarConfig.daySegments> [--patterns "<file of exact strings to flag, one per line>"]
  ```

  `--patterns` is optional; use it to name the card-text strings the world strips (standard 4), because a full world has no fix list. The tool reads the segment names and any `audit` settings from the `config.json` beside the world file (`--config` names another file), and `--segments` overrides the names. `--segments` is required when no `config.json` declares the segments, because the audit has no default names. With no `config.json` the other audit settings use their defaults, and the colour check then covers the world file's own cast. The tool exits with status 1 when a check fails and writes a new timestamped report to the `audit/` folder beside the world file.
- **Part 2, model read.** A model reads the whole world file and reports contradictions and references to information the file does not hold. It edits nothing. The tool runs it, then checks the pass condition:

  ```bash
  python -I "<worldbuilder>/scripts/audit_world.py" model-read --file "<project-root>/exports/ainime/world.json" --fleet "<fleet>"
  python -I "<worldbuilder>/scripts/audit_world.py" check-model --file "<project-root>/exports/ainime/world.json"
  ```

  The first command stores the report in the same `audit/` folder, opening with the digest of the file it read. `check-model` exits with status 1 and names each finding that has no disposition. Dispositions go in `audit/dispositions.json`, one full sentence each, of at least six words and with a full stop at the end, keyed by the finding's quote key: the first text between straight or curly double quotation marks, or, for a finding that quotes nothing, its text up to the first full stop that a space follows, with the spaces at its ends removed (the whole text when there is no such full stop). When two or more findings of the report share a quote key, the value under that key is a JSON object with one sentence per finding under the sub-key `<place>: <text>`: the place counts the findings that share the key from 1 in report order, and the text is the finding's text without its number, its lines joined by one space. A sentence stored under the key itself then clears none of them, and `check-model` prints each missing sub-key ready to paste.

The audit passes when the script report shows no failure and the model report is current for the file's digest, with every finding fixed or carrying a recorded disposition. Record both reports and the dispositions in the Export item (with the option there is no model report to record: the package report's line with the reason is the evidence). A failure in either part blocks the build, except that `build --without-model-read "<reason>"` records a reason in place of the model read (standard 12). The release command's `build` (section 7) runs the script check on the world file again with the settings file (`config.json`) alone, and checks that the model read is current for the file's digest, so a world that has not passed them is never packed (with the option, only the script check is required). The run of the script check with `--patterns`, `--segments` or another settings file stays a manual step: the build does not repeat it.

---

## 7. Build

Build the archive with the release command. It is the only builder of the `.sbworld` format. It reads the world file and the picture files the world file names, and needs the project's `release.json` and the `config.json` beside the world file (see "What the export keeps"). The built `.sbworld` archive is the one build output that stays out of git.

```bash
python "<worldbuilder>/scripts/world_release.py" build --world "<project-root>" --content main --pictures packed --tag <tag>
```

`--content` names the content version in `release.json`, and the tag names the folder: the archive lands in `<project-root>/exports/releases/<tag>/`, with a record file beside it. Add `--unconverted` to pack each picture as it is, with its own bytes and type; without it each picture is converted to WebP. The command refuses an existing output and never overwrites one.

Before it writes anything, `build` runs the audit gate. It refuses a world file that lacks the export standard's required fields (a `settingSummary`, and for a full-body world the `stage` block's `mode`, `spriteFraming` and `spriteShape`), a world file that is stale against the art settings' `locations` block, and a world file that has not passed both audit parts (section 6a) as the file stands on disk (`--without-model-read "<reason>"` replaces the model read only, standard 12). The build then packs each picture the world file names, turns each path into an `asset://` reference, writes the manifest and the stored (uncompressed) zip the platform requires, and checks the archive. It strips the audit-only `kind` and `justification` keys from each `storyTriggers` entry and the audit-only `cardId` key from each character (standard 2 in `standards.md`), asserts that the shipped file differs from the audited one only by those keys, the picture references and, for a character with no `image`, an `image` equal to the first sprite set's neutral, and runs the script audit again on the shipped bytes. A new file in `exports/ainime/audit/` then records the archive's name, the digests of both files, the accepted reports, the source picture of each sprite and the source of each character's own picture. `release-procedure.md` describes the subset packages for a trial import, the settings of a world with no host, and the packing options.
