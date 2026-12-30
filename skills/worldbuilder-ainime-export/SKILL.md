---
name: worldbuilder-ainime-export
description: Use when exporting a completed Wide-phase worldbuilding project to ainime-games.com format. Requires complete character notes, a complete project/foundation.md, and Wide-phase concept and story notes.
---

# Ainime Export

## Overview

This skill is the only one in the worldbuilder workflow that writes ainime-games field names into a world's files. Another instruction may name a field to explain what the export does with a section. Every skill before this phase writes platform-agnostic notes. This skill reads those notes and packages them into the ainime `world.json` format.

Full JSON schema reference: `../../docs/target-system.md`.

The export standards (calendar defaults, what may sit on a calendar, colours, emergent-character art, scene style and the two-part audit) are in `standards.md`, this skill's reference file. Every other file here points to it for those values and restates none. `build-from-cards.md` is the reference file for a world assembled from existing fan settings: it describes the world folder, the settings the builder and the audit read, and the commands that build, check, compare and export it with this plugin's tools.

---

## Prerequisites

This skill is the builder's instruction for the Export work item. Before running export, verify:
- [ ] `project/foundation.md` tagged `complete` (all sections present)
- [ ] `project/direction.md` tagged `complete`
- [ ] Every note in `notes/` of a type the Field Map names as a source (character, concept, event, location and story notes) is tagged `complete`
- [ ] Once the opening arc note is `complete`, `project/direction.md` holds no sketch of the opening arc (`../worldbuilder-story/SKILL.md`, Opening arc sketch)
- [ ] Every character has an Introduction entry in Story Seeds

A `complete` tag counts only with a review behind it. Where the item that wrote or last changed a note holds no critic's report and no review of the note, the critic reads the note first, and the tag counts after the corrections.

If any prerequisite is incomplete, return to the relevant Wide-phase skill rather than exporting a partial world.

---

## Field Map

Each field is marked **req** (required) or **opt** (optional), and a conditionally required field names its condition in parentheses. "Required" is this plugin's standard: the pre-flight check in `export-procedure.md` or the audit script asks for each required field, except for the list `characters[]`, which no gate demands. The platform itself requires fewer fields. Optional fields are included when the world needs them.

**Where the sources live.** All entity notes (character, location, faction, event, concept and story) sit in the project's flat `notes/` folder, and each note's `type` property says which kind it is. The two named documents are `project/foundation.md` and `project/direction.md`. Extracted source material is in `reference/` and is not export input.

| Source | ainime JSON field(s) | Req? |
|---|---|---|
| builder-specified | `worldName` | **req** |
| `project/foundation.md` — Setting Summary | `settingSummary` | **req** |
| `project/foundation.md` — Genre and Tone | `genre` | **req** |
| `project/foundation.md` — Inspirations | `inspirations[]` | **req** |
| `project/foundation.md` — Tonal Inspirations | `tonalInspirations[]` | **req** |
| `project/foundation.md` — Key Tropes and Themes | `keyTropesAndThemes[]` | **req** |
| `project/foundation.md` — Community | `communityDescription` | **req** |
| `project/foundation.md` — World Introduction | `introText` | **req** |
| `project/foundation.md` — Opening Situation | `initialStoryArc` | **req** |
| builder-specified | `authorCredit` | opt |
| `project/foundation.md` — calendar structure | `calendarConfig.seasons`, `daysPerSeason`, `daysOfWeek`, `daySegments` | **req** |
| `project/foundation.md` — era (from story direction or foundation) | `calendarConfig.eraReminder` | **req** (a world with a technology restriction) |
| builder-specified | `calendarConfig.startingYear`, `calendarConfig.baseYear` | opt |
| builder-specified | `calendarConfig.dailyInfluenceCapGain`, `calendarConfig.dailyInfluenceCapLoss` | opt |
| builder-specified (derived from the world's stakes) | `calendarConfig.influenceMagnitudeTiers` | opt |
| builder-specified | `calendarConfig.earliestClosePrompts`, `minPromptsBeforeTransition`, `usualMaxPrompts` | opt |
| builder-specified | `dailyPlannerDirective` (top level of the world file) | **req** (a world with standing daily-structure rules) |
| `project/direction.md` + story arc notes in `notes/` | `yearContexts` | opt |
| builder-specified (set in the platform's Adventure tab; preserved on re-export) | `generateSideCharacterOnNewGame`, `randomizedStart`, `romancePair`, `choices`, `quickSlots`, the world's personas (key unverified) | opt |
| standard 13 in `standards.md` (new worlds) | `stage.mode`, `stage.spriteFraming`, `stage.spriteShape` | **req** (new world; full-body world) |
| the world's `config.json`, `"stage": {"floor": N}`, which the card builder writes (`build-from-cards.md`); a world with no such block gets no generated floor keys, and a permitted `authored.json` stage is kept as written | `stage.floorOffset`, `stage.phone.floorOffset` | opt |
| `project/direction.md` | `arcManagerGuidance` | **req** |
| intention story notes + event notes in `notes/` | `storyTriggers[]` (including `hiddenFromPlayer`) | **req** (a world with festival or observance events) |
| `project/foundation.md` and the world's setting | `calendarConfig.weatherPools` | **req** |
| event notes in `notes/` | `eventCalendarSummary` | **req** |
| concept notes in `notes/` | `loreEntries[]` | **req** |
| character notes in `notes/` | `characters[]` | **req** |
| `project/foundation.md` — Art style | the prompt texts (prefix, suffix, negative prompt) of `artStyle.background.*` and `artStyle.sprite.*` | **req** |
| `project/foundation.md` — Art style | `artStyle.background.time_contexts` (keyed by day segment, as standard 1 says) | **req** |
| `project/foundation.md` — Art style, character sprites | `artStyle.vnScene` | **req** |
| `project/foundation.md` — Art style (world-wide dress guidance for invented characters) | `artStyle.sprite.clothingRules[]` | **req** (a world with world-wide costume rules) |
| `project/foundation.md` — expression tier | `availableExpressions[]` | **req** |
| builder-specified | `locations` (an object keyed by day segment; a segment's list may be empty) | **req** |
| builder-specified | `locations.<segment>[].name` | **req** (every entry that exists) |
| location notes in `notes/` (image prompts), builder-specified (picture paths) | `locations.<segment>[].url`, `locations.<segment>[].prompt` | opt |
| `project/foundation.md` — music reference | `musicStyle.prefix`, `musicStyle.suffix` | opt |
| builder-specified | `moods` | opt |
| builder-specified (the platform's UI tab; preserved on re-export) | `uiTheme`, other `stage` keys (all but the three of standard 13 and the two floor keys) | opt |
| builder-specified (preserved on re-export) | `customPrompts` | opt |

---

## Updating an Existing Export

Every Ainime project exports by one method. The project keeps `exports/ainime/world.json` under version control, with a `config.json` beside it, a `release.json` at the project root and the picture files the world file names. Each picture field of the world file is a path to a picture file inside the project; the world file holds no `asset://` reference, and the project keeps no manifest and no asset ids. `export-procedure.md` ("What the export keeps") lists the files. The `.sbworld` archive and the scratch folders of the extract and prune commands are git-ignored. The archive is built from the versioned `world.json` and the picture files, never edited in place. The archive is what the ainime platform consumes. Where a correction is made first is set under Which copy counts, below.

An exported world accumulates manual tweaks: expanded opening arcs, rewritten lore entries, adjusted character cards. A re-export must never overwrite those changes silently.

**An archive made elsewhere.** `sbworld_tool.py extract` unpacks an archive so that its world file and pictures can be read or taken (`export-procedure.md`, section 2). It leads to no build: a world is built from its own world file and picture files, never from an unpacked archive.

**Use the diff workflow.** `export_diff.py` (in the plugin's `scripts/`; `export-procedure.md` says how to resolve `<worldbuilder>`) generates candidate field values from the source documents (foundation.md, direction.md) and diffs them against the versioned `world.json`. Only the fields you name are updated. It never reads or writes an archive. An empty section, or a direction document with no text, shows as clearing its field; only `--apply <field>` does that, and `--apply-all` skips it. A list section holding a line that is no plain list item is reported, and its field is not compared; indented code, a number of more than nine digits, and a thematic break, fence or heading, also inside an item, are none, and neither is a wrapped line. A section ends at the next first- or second-level heading. A heading that stands twice is reported, and its field is not compared. Headings inside comments and fenced blocks are no headings. A line of three or more hyphens directly under text makes that text a heading (under a table, or under the further text of a list item, it does not), so a section that ends at one is reported with the text above the hyphens, and its field is not compared, unless the section's own heading is written that way; for a horizontal rule, leave a blank line above the hyphens. A missing direction.md is reported, and its field is not compared. With no `project/` under the root, the script uses the one subfolder that has one and no world file of its own, prints the pair, and otherwise stops. A lock keeps two applying runs apart and a comparison before the write catches an edit saved during the run, and one of its own temporary file, but a program that saves `world.json` between that comparison and the write loses its edit.

```bash
# show what differs between source docs and the current world.json
python "<worldbuilder>/scripts/export_diff.py" "<project-root>"

# apply specific fields
python "<worldbuilder>/scripts/export_diff.py" "<project-root>" --apply communityDescription arcManagerGuidance

# apply every differing field that clears none (only after reviewing the diff)
python "<worldbuilder>/scripts/export_diff.py" "<project-root>" --apply-all
```

Fields the script does not cover (characters, lore entries, calendar events) are changed in `world.json` one field at a time, never by regenerating the whole file. Which copy counts, below, says when a note or sheet is corrected first.

**Build the archive last.** After the checks in `export-procedure.md` pass, build with the release command, `python "<worldbuilder>/scripts/world_release.py" build --world "<project-root>" --content main --pictures packed --tag <tag>`, as `export-procedure.md` section 7 gives. The release command's `build` runs the audit gate, refuses to overwrite an existing archive and writes the archive under `exports/releases/<tag>/`, so a build always lands under a new tag. An edit that stops at `world.json` has changed nothing the platform will see until the archive is rebuilt.

**World repositories.** A world kept as a world repository builds its releases per content version and picture mode with `scripts/world_release.py`, the same command the build above uses; `release-procedure.md` gives the steps. A world made from existing fan settings is built, checked and exported with the plugin's tools as `build-from-cards.md` describes.

### Which copy counts

- Content that states a fact of the world has its home in the note. Where `../source-extraction-standard.md`, One home for a fact, gives the fact its home in a reference sheet, the sheet is that home. A correction goes to the home first and is then carried to `world.json`.
- Content that exists only for the platform has its home in `world.json` and is edited there. A world built from fan settings (`build-from-cards.md`, which says which input holds what) makes that edit in the build's inputs (`authored.json`, `events.json`, `config.json`, the locations file that `build-from-cards.md` names for the world's layout, or `storylines/<game>/<character id>.txt`), never in the built `world.json`, because the next build replaces it.

| Source in the Field Map | Corrected at its home first | Edited in `world.json` |
|---|---|---|
| `project/foundation.md`: Setting Summary, Genre and Tone, Inspirations, Tonal Inspirations, Key Tropes and Themes, Community, World Introduction, era | All of it: these fields follow the foundation document | Nothing |
| `project/foundation.md`: Opening Situation | The situation the player arrives into; once the opening arc note exists, who is involved and what happens in the arc follow that note (below) | An expansion written only for the platform |
| `project/foundation.md`: art style, expression tier, music reference | The look, the tier and the music the document states | The prompt wording written from them |
| `project/direction.md` and story arc notes | The story direction and what each life stage says happens | Keys and wording that only the platform needs |
| intention story notes and event notes | What happens, when and to whom, weather and the calendar summary | Ids, `kind`, `justification`, `hiddenFromPlayer`, and prompt or blurb wording that adds no fact |
| concept notes | The lore, the `keywords` a note states and the `layer` | Ids, derived keywords, `enabled` |
| character notes, with the cast plan | What the card says of the character, and `type` from `project/plan.md` | `role` wording, `startingInfluence`, `color`, `availableFromDay`, picture paths and generation prompts |
| location notes | What the place looks like | Location names, picture paths and final prompts |
| builder-specified fields, and standard 13 in `standards.md` | Nothing: no note states them | All of it, except the daily directive (below) |

`export_diff.py` derives fields from the foundation and direction documents, and each follows its document. An `inspirations` or `tonalInspirations` entry ships as plain text: a link ships as its title, without the address, because the player's world cannot open a project note. The script copies the line as it stands, so replace the link with its title in `world.json` after the field is applied. 3 of those fields can hold both kinds of content.

- **The opening story arc (`initialStoryArc`).** The situation the player arrives into follows the foundation document's Opening Situation section. Once the opening arc note exists, who is involved and what happens in the arc follow that note. A manual expansion written only for the platform stays in the world file. Once the field holds an expansion, correct a fact at its home first (the foundation document or the arc note), then in the affected passage of the world file. Do not apply the field whole from the document, because that overwrites the expansion.
- **The daily directive (`dailyPlannerDirective`).** It follows the foundation document when that document has a Daily Directive section. When it has none, the directive is platform-only content and is edited in the world file. Where the field holds the document's text and an addition made only for the platform, the rule for the opening story arc applies: correct the document first, then the affected passage of the world file, and do not apply the field whole.
- **The story direction (`arcManagerGuidance`).** It follows `project/direction.md`, and at export it also carries the intentions with no concrete trigger day (Story Direction and Triggers), and the home of each is its intention story note. Correct the direction text in the document and a carried intention in its note, then the affected passage of the world file. While the field holds a carried intention, do not apply it whole.

While any of these 3 fields holds such an expansion, addition or carried intention, do not run `--apply-all`: it writes every differing field that it would not clear, these among them. Name the other fields with `--apply`.

---

## Setting and Adventure Fields

Read `project/foundation.md` and extract the following. The section names in the foundation document map directly.

**`settingSummary`** (required) — The AI's primary reference for every scene. Describe the world in detail: where and when the story takes place, technology level and what exists (and what doesn't), cultural norms, social structure, daily life, and the general feel of the world. The more detail, the more consistent and immersive the AI's scenes. Setting Summary section from the foundation document, verbatim.

**`genre`** (required) — Genre and Tone section verbatim.

**`inspirations`** (required) — Inspirations section as a string array. One entry per line item.

**`tonalInspirations`** (required) — Tonal Inspirations section as a string array. One entry per line item.

**`keyTropesAndThemes`** (required) — Key Tropes and Themes section as a string array. One entry per line item.

**`communityDescription`** (required) — Short blurb shown in the community world list. This is a description for potential players browsing the ainime community, not an in-game description of the setting's social dynamics. Community section from the foundation document, verbatim.

**`introText`** (required) — Shown to players when starting a new game. Set the scene: what do they need to know before they step into the world? World Introduction section from the foundation document, verbatim.

**`initialStoryArc`** (required) — Seeds the main plot at game start — the "global adventure arc," a multi-character web of drama that runs for roughly 14 in-game days. The specific story you want to unfold: who is involved, what's the inciting incident, what's the tension. Can be very specific (naming characters, situations) or thematic. On the platform an empty value gives a randomised opening arc; this plugin's exports always write an opening arc. Opening Situation section from the foundation document on initial export; commonly expanded manually afterward to include the full scripted opening sequence. The diff workflow preserves those expansions.

**`authorCredit`** (optional) — Your name or Discord handle, shown when sharing your world in the community.

**`calendarConfig.eraReminder`** (required for a world with a technology restriction) — Injected into AI context every day to keep the technology level consistent. Extract from the foundation document's era description. Leave blank for no restriction.

**`calendarConfig.seasons`, `daysPerSeason`, `daysOfWeek`, `daySegments`** — Structural calendar configuration. Season length and day segments follow standard 1 in `standards.md`, which also says where the world declares its segment names. Seasons and day names follow the world's own cycle.

**`calendarConfig.startingYear`** / **`calendarConfig.baseYear`** (optional, integer) — The calendar year Day 1 starts in. Use 1400 for medieval, 3025 for sci-fi, etc. A fresh world on the platform carries `baseYear` only. Write `baseYear`. Whether `startingYear` is still read is unverified, so a world that already has both keeps them equal.

**`generateSideCharacterOnNewGame`** (optional, boolean) — The Adventure tab's "AI generate side character" toggle. When `true`, the platform has the AI generate a side character at New Game (how many, and on what basis, is not yet verified against the platform). This is a builder choice, not world content: no note supplies it, and the export never sets it from the notes. A re-export preserves whatever value the existing `.sbworld` holds. The Adventure tab's other New Game options (`randomizedStart`, `romancePair`, `choices`, the quick starts in `quickSlots` and the world's personas, whose key is unverified) are also saved in the world; they are builder choices too, and a re-export preserves them the same way (`../../docs/target-system.md`, Adventure tab).

---

## Calendar Configuration

Read `calendar.md` (this skill's reference file) for design guidance on weather pools, festival layout, and day-segment defaults before building this section.

**`calendarConfig.dailyInfluenceCapGain`** (optional, integer) — Maximum positive influence a character can gain per day. Lower values mean slower relationship growth. Default is 5.

**`calendarConfig.dailyInfluenceCapLoss`** (optional, integer) — Maximum negative influence a character can lose per day. Lower values mean slower relationship decay. Default is 5.

The platform still writes a single `calendarConfig.dailyInfluenceCap` field beside the split keys, in a fresh world as well as in older exports. The split keys take precedence; write the split keys and leave the single key as found.

**`calendarConfig.influenceMagnitudeTiers`** (optional, multi-line string) — The influence magnitude ladder: one rung per line, value first, each naming the kind of act worth that many points in this world. The highest rung is the ceiling the AI cannot pass, and each rung spends that many points of the daily cap. Write the rungs in the world's own terms:

```
±1: A small daily kindness or friction — a compliment on their work, a careless remark
±2: A meaningful gesture or genuine hurt — a thoughtful gift, a broken confidence
±3: A life-shaping act — saving someone from danger, a deep betrayal of trust
```

**Scene-ending guidance** (optional, integers) — `calendarConfig.earliestClosePrompts` (the earliest prompt count at which a scene may close cleanly), `calendarConfig.minPromptsBeforeTransition` (the usual minimum), and `calendarConfig.usualMaxPrompts` (the usual maximum). Platform defaults are 5, 8 and 12, and a fresh world holds those values. Change them only when the world's scenes should run deliberately shorter or longer.

**`dailyPlannerDirective`** (required for a world with standing daily-structure rules) — Standing rules about daily structure. It is a top-level key of the world file: a fresh world holds it there, and `calendarConfig` has no such key. The platform UI labels it "Daily Directive", and its help text says the AI reads the rules at the start of each day, before that day's events. Examples: "On weekdays, morning and afternoon MUST be classroom lessons. Evenings are free." / "Every day must include at least one scene in the guild hall." / "Weekend days are fully open for character-driven activities."

**`calendarConfig.weatherPools`** (required) — Nested object: season → day segment → string array. Each string is a one-line weather description. 10–16 entries per season/segment. The segments must match the project's `daySegments` configuration. Derive from `project/foundation.md` and the world's setting; see `calendar.md` for writing guidance.

```json
{
  "Spring": {
    "<segment 1>": ["Light fog lifting...", "Crisp clean air..."],
    "<segment 2>": ["..."],
    "<segment 3>": ["..."],
    "<segment 4>": ["..."]
  }
}
```

Every season carries one key per declared segment name (standard 1 in `standards.md`).

**`eventCalendarSummary`** (required) — Prose overview of the event calendar for LLM reference. Summarize the festival calendar and its emotional rhythms after all events are written.

**`storyTriggers[]` (calendar events)** — Which events sit on the calendar, and which character events return with a written justification, is set by standard 2 in `standards.md`, which also sets the `recurrence` every event carries and the `playerBlurb` every event the player can see carries (an event hidden from the player needs none). See `calendar.md` for how to derive `triggerOnDay` and `recurrence` from the timing language that opens each event note's What Happens section, and how to write effective `promptInjection` and `playerBlurb` content.

```json
{
  "id": "uuid",
  "name": "Event name",
  "kind": "world",
  "triggerOnDay": 8,
  "promptInjection": "Active creative direction injected on this day.",
  "playerBlurb": "What the player reads about this event on the in-game calendar.",
  "recurrence": "yearly",
  "recurring": true,
  "hiddenFromPlayer": false
}
```

**`playerBlurb`** (string) — The player sees each upcoming event's `name` and `playerBlurb` on the in-game calendar; the `promptInjection` stays private. An event with `hiddenFromPlayer: true` is not on the calendar and needs no `playerBlurb`. **`recurrence`** (string) — `once`, `yearly`, `seasonal`, `weekly`, or `interval` with `recurrenceIntervalDays`. The older boolean `recurring` is read by the platform only when `recurrence` is absent; the export writes `recurrence`. The export always writes `recurring`, as true for `yearly` and false for every other recurrence, as the card builder's shape check and the audit script ask.

Every trigger declares a `kind`, and a `character` trigger also carries a `justification`. Both are audit-only keys that the build strips (standard 2 in `standards.md`).

`triggerOnDay` is the absolute calendar day, counted from day 1 of the first year. Its bounds differ for a trigger that does not repeat and for a repeating trigger: the two pre-flight lines on a trigger's day, under "Story triggers and events" in `export-procedure.md`, give each. `promptInjection` is active direction to the story engine, not a neutral description of the event.

**`hiddenFromPlayer`** (optional, boolean) — Hides the event from the player's calendar entirely. That it still fires and injects its `promptInjection` is inferred from how worlds use it, not confirmed against the platform. Which events may use it, and which character events stay off the calendar, is set by standard 2 in `standards.md`.

### Life Stages (`yearContexts`, optional)

Life stages describe how the world changes from one in-game year to the next, as a top-level `yearContexts` object with one entry per year. Read `life-stages-and-prompts.md` (this skill's reference file) for the entry shape and the purpose of each field before writing it. A world with no year-over-year change omits `yearContexts`.

---

## Story Direction and Triggers

**`arcManagerGuidance`** — General creative direction that steers the AI throughout the entire game. Not a specific plot — a creative compass. What kinds of adventures should it create after the opening arc concludes? What themes should it keep coming back to? Read `project/direction.md` and export verbatim; do not summarize. The platform's own examples of what belongs here:

- Keep things grounded — no supernatural elements.
- Romance should always be complicated by external pressures.
- Lean into political intrigue between factions.
- After major arcs, give characters breathing room with slice-of-life moments.
- Lean into moral ambiguity. No clear villains — everyone has reasons.

**`storyTriggers[]` (story events)** — One entry per intention story note where a trigger condition can be expressed as a calendar day or a story moment, subject to standard 2 in `standards.md`: an intention that moves one character's story stays in that character's Future Storylines unless it returns with a written justification. Intentions without a concrete trigger day do not produce `storyTriggers` entries; they remain in the `arcManagerGuidance` as ongoing direction instead.

---

## Lorebook Entries

Read all concept notes in `notes/`. Each note produces one `loreEntry`.

```json
{
  "id": "lore_{timestamp}_{random}",
  "keywords": ["keyword1", "keyword2+keyword3"],
  "content": "Lore text injected when keywords match.",
  "enabled": true
}
```

**Entry scope** — A lore entry should provide specific, non-obvious information the AI needs at the moment a topic arises. Do not create entries for concepts self-evident to any player (what calendars are, what fishing means, what weather does). Do not create entries for systems already handled by other fields — homestead setup belongs in the setting summary, town restoration guidance in arc manager direction, weather in calendar config. Prefer seasonal entries naming specific in-world items (crops, forageables, fish, insects by season) over generic activity descriptions.

**Explicit keywords.** If a concept note has a non-empty `keywords`
frontmatter field, use those values directly as the entry's
`keywords[]`. Do not derive from aliases or body terms — the author
has specified the trigger words. When the field is absent or empty,
fall back to the derivation rules below.

**Keywords** — Derive from the note's `aliases` frontmatter and any key terms in the note body. Use `+` between words for AND (both must appear together). Single terms are OR with other array entries. The platform matches whole words only, ignoring case, so list every form the entry needs (`dragon`, `dragons`); Japanese, Chinese and Korean keywords match anywhere. A Keyword window setting on the Lore tab sets how many recent day segments the engine searches (`../../docs/target-system.md`, Lore tab). Keep keywords specific enough that they only fire when the topic is actually relevant.

**Content** — Summarize the concept note into a precise, dense lore injection. 50 tokens of exact context beats 300 tokens of vague description. Aim for what the AI most needs to know at the moment the topic arises.

**`availableFromDay`** — Set based on the note's `layer` frontmatter:
- `surface` — active from day 1
- `mid` — active from half a season in (compute the day from the world's season length)
- `deep` — active from two seasons in (compute the day from the world's season length)
Adjust thresholds based on world pacing if these defaults don't fit. A concept with no `layer` gets no `availableFromDay`, so the game may use the entry from the first day. Name each such concept in the export report, so that a forgotten secret is seen before release.

**Enabled** — All entries default to `true`. Set `false` only for entries that should exist in the export but never activate.

**Always-on and rolled entries** — An entry can instead fire on every scene (`alwaysOn: true`) or by a random roll (`dice`), as `../../docs/target-system.md` describes under the Lore tab. Concept notes map to keyword entries, so the export writes neither kind.

---

## Character Export

For each character note in `notes/`, produce a character record. Process one character at a time; read `card-assembly.md` before writing the card.

| Character note field | ainime JSON field | Req? |
|---|---|---|
| Character name | `name` | **req** |
| Character name | `lastName` | opt |
| Major/Supporting (cast plan entry in `project/plan.md`) | `type`: `"main"` or `"side"` | **req** |
| Derived by export skill | `role` | **req** |
| Assembled card prose | `baseProfile` | **req** |
| Story Seeds, rewritten as Future Storylines | `futureStorySeeds` | **req** |
| Body preamble | `appearance` | **req** |
| Sprite sets (see below) | `spriteSets[]` | **req** |
| Available Day (see below) | `availableFromDay` | **req** |
| Builder-specified | `startingInfluence` | opt |
| Builder-specified (from the character's palette) | `color` | **req** |
| `sex` frontmatter field | none — read for pronoun accuracy, never exported | — |

**`name`** (required) / **`lastName`** (optional) — Extract from the character note filename.

**`type`** (required) — `"main"` for major characters, `"side"` for supporting. Mains are optional, and side characters are written at the same depth as mains. The one difference: a main gets a personal story arc from the start, and a side character gets one only when play promotes them, which happens to the characters the player spends time with. All characters are romanceable. Maps from the character's Major/Supporting designation in the cast plan (`project/plan.md`).

**`role`** (required) — Not stored in the character note. Derive from the character's function as established by the character note content (their position in the world, their relationship to the player, their narrative role). Write as plain text. Examples: "The player's mysterious neighbor; a hacker with a heart of gold." In a world with reference sheets, `role` names every occupation the character's sheet lists, in the sheet's words (the derived-output check in `../source-extraction-standard.md`).

**`baseProfile`** (required) — The character card prose. Include personality, psychology, backstory, motivations, quirks, speech patterns. Each section opens with a plain-text heading line (no markdown heading marks, no dividers). Shipped profile sections are plain text: the export strips markdown emphasis markers from them, so a relationship name written as `**Eiland:**` on the card ships as `Eiland:`. The profile ends with Voice / Dialogue; Future Storylines ship in `futureStorySeeds` instead. See `card-assembly.md` for full assembly guidance. This is the most complex field; do not attempt it without reading that file.

**`appearance`** (required) — Used for sprite generation and as context for all in-game AIs. Copy the Body section's appearance preamble of the character note word for word, in every world. The preamble covers species/type and sex if relevant, apparent age and body type, notable features and clothing style; when it lacks one of them, correct the card and export again. For a long-lived character state the age they appear to be, never their real age (rule in `../worldbuilder-character/card-format.md`).

**`startingInfluence`** (optional, integer) — Initial relationship value for this character, which may be negative (`-10` for a character who starts out hostile to the player). The range is -50 to 100. Omit the key to let the platform assign its default; the UI shows the omitted state as "Auto". Never write the string `"Auto"`.

**`color`** (required, string) — The character's name color in dialogue, as a Tailwind CSS text-color class of the form `text-<hue>-<shade>`. Pick a hue from the character's own palette (hair, signature garment). The allowed shades, the uniqueness rule and the classes the platform defines are in standard 7 in `standards.md`. Do not write a hex value or a bare color name.

**`sex`** (internal, character note only) — The character note's `sex` field records the character's sex so every generated text uses the right pronouns. It is worldbuilder schema, not ainime schema: the export never writes a `sex` key to `world.json`. Read it before writing `appearance`, per-set `appearance` and `futureStorySeeds`, and check that every pronoun in those fields agrees with it. Where the character's sex matters to how they look, state it in the card's Body preamble, which `appearance` copies, in plain words.

**Body preamble → appearance:** The Body appearance preamble provides
the character's physical description for the appearance field.

**`futureStorySeeds`** (required, string) — The character's Future Storylines: possibilities the Arc Manager can develop into later arcs. The Dungeon Master, the AI that plays scenes, does not receive this field. Labelled "Future story ideas" in the platform's character editor. See `card-assembly.md`.

**Story Seeds → Future Storylines:** Each Story Seed entry maps to
a future storyline in `futureStorySeeds`. The export transforms definite scenario prose to
possibility-style framing. Trigger conditions that the platform
cannot mechanically enforce are woven into the storyline context as
narrative framing.

---

## Available Day Assignment

`availableFromDay` controls the earliest day the player can encounter this character. Assign based on narrative logic, not the export skill's defaults — the right day varies by world.

Guidelines:
- Day 1–3: characters the player would plausibly meet on arrival
- Day 7–14: characters tied to weekly routines or early story beats
- Day 15 to the end of the second season: characters the player needs to seek out or earn access to
- From the third season on: characters behind story gates or late-world reveals

Check all introduction notes to ensure each character's introduction scene can occur on or after the character's `availableFromDay`.

---

## Sprite Sets

`spriteSets` are named visual states for artwork — not emotional expressions. Expressions exist within states; states are the costume/context categories.

```json
[
  {
    "name": "default",
    "description": "Casual, at rest — the character's natural default state",
    "expressions": {
      "neutral": "exports/ainime/assets/<name>_neutral.png"
    },
    "appearance": "Physical-features preamble, then this set's outfit.",
    "baseImage": "exports/ainime/assets/<name>_neutral.png",
    "basePrompt": "image generation prompt for this set's base image"
  }
]
```

Each sprite set carries three fields beyond `name`, `description` and `expressions`:

- **`appearance`** (required, string) — What the character looks like in this set. Start with the character's physical-features preamble (hair, eyes, skin, build, species features), written identically in every set, then describe this set's outfit. Only the outfit part varies between sets. No personality, story or pose content. The character-level `appearance` is the Body preamble word for word; the default set's `appearance` is the physical features and that set's outfit.
- **`baseImage`** (optional, string) — The set's reference image: the path of a picture file inside the project, as every picture field of the world file holds (never an `asset://` reference; the release command writes those when it builds). Set it to the same path as the set's `expressions.neutral` when that picture exists, so the platform generates the other expressions from the same base.
- **`basePrompt`** (optional, string) — The image-generation prompt for the set's base image. Not yet seen in an inspected export: the purpose here is read from the field name and its pairing with `baseImage`, and is unverified. Until it is confirmed, write it from the set's `appearance` only when the platform is to generate the base image, and leave it out when `baseImage` points to a bundled asset.

**Sprite type.** In a new world every look has a full-body cut-out set: `framing: "full"`, 9:16 pictures with transparent backgrounds (standard 13 in `standards.md`). It is the look's own set, or a version set beside square chest-up pictures. A set drawn in a second sprite type is a version set (`versionOf` and `framing`), described in `../../docs/target-system.md` under the Characters tab. An existing world keeps the sprites it has.

Two sets are standardized for convenience:
- **Casual** (`name: "default"`) — at rest, natural state
- **Working/Active** — doing their primary activity

A character may ship with fewer, down to one `default` set. A single-set character, such as an animal, needs no second set.

Add additional states only where they're meaningfully distinct from these (Formal for a character who attends ceremonial occasions; Combat for a fighter, etc.). Do not create states for transient emotional conditions.

The `description` drives art generation context, and the story reads each set's `name` and `description` to pick a set for every line (the `default` set is used when it picks none), so it also says when the look fits. Keep it concrete and consistent with the character's Body preamble. Each value of `expressions` is the path of the drawn picture for that state and expression: the release command packs the file the path names and refuses a path whose file is missing, so a generation prompt written there while the pictures are being drawn is replaced by the drawn picture's path before the archive is built. The `neutral` picture is the base picture of that state.

### Expression tier

The number of expressions per sprite set depends on the project's chosen expression tier: **Essential**, **Standard** or **Expansive**, each a strict superset of the one before. Standard is the recommended default; Essential suits large casts or tight generation budgets; Expansive gives the full emotional range. The tier names carry no counts on purpose, so a change in membership never renames a tier.

The tier membership, narrative roles, cost table and the hyphen-case to snake_case mapping are in `expression-standard.md` (this skill's reference file). Read it when choosing the tier, then write the chosen tier's expressions to `availableExpressions` (snake_case, as the platform requires).

---

## Art Style Prompts

Read the Art style section of `project/foundation.md`. Translate the plain-language reference into prompt-engineering format. These prompts are prepended/appended to every AI-generated image.

### Time-of-Day Lighting (required)

`artStyle.background.time_contexts` is an object keyed by day segment, keyed as standard 1 in `standards.md` says. Its per-segment lighting descriptions are injected into every background prompt between the scene description and the style suffix. The final prompt is: `prefix + scene + lighting + suffix`. One entry per declared day segment (standard 1 in `standards.md`). Leave empty for segments that don't need specific lighting direction. The platform can AI-generate these from the world's setting.

### Background Generation

**`artStyle.background.style_prefix`** (required) — Prepended to all background prompts. Should establish the visual style consistently: rendering style, color palette tendencies, era cues. Include ground-level perspective direction (eye-level, first-person viewpoint) — backgrounds are seen from the player's position, not from above.

**`artStyle.background.style_suffix`** (required) — Appended to background prompts. Typically quality modifiers and technical parameters. Reinforce perspective (ground-level shot) and emptiness (no people, uninhabited).

**`artStyle.background.negative_prompt`** (required) — Elements to suppress across all backgrounds. Only image models that take a negative prompt use it. Always include people/person/figure/crowd/character — location backgrounds are empty scenes with no people unless a specific location is deliberately designed to include them. Suppress aerial perspectives: overhead view, isometric, bird's eye view, top-down, aerial view.

### Sprite Generation

**`artStyle.sprite.style_prefix`** / **`style_suffix`** / **`negative_prompt`** (required) — Same structure for character sprites. Sprite style should be consistent with background style but may have different technical requirements (consistent character proportions). Write the `style_suffix` background text from the Background rule in `expression-standard.md`: a transparent background for cut-out sprites, and one fixed two-colour gradient per set for sprites drawn on a backdrop. The exported text is a derived copy of that rule. Only image models that take a negative prompt use it; the others ignore it.

**`artStyle.sprite.clothingRules`** (required for a world with world-wide costume rules, string array) — Clothing directives for sprite generation, one rule per array entry (the UI shows one per line). The platform uses them only when the story generates a portrait for a character it invents; they are not added to every sprite, and canon sprite sets keep their own clothes. Use them as world-wide guidance for such characters: how each role or group dresses, a uniform element a faction always wears, a ban on copying costumes from existing franchises. Derive them from the foundation document's art style reference and the world's setting. The character notes' Body sections do not feed them: canon characters' clothes live in their own sprite sets.

**`artStyle.sprite.same_character_consistency`** (optional, boolean) — When enabled, the platform appends "Same character, same background." to expression pictures and to Iterate Sprite, and not to New Sprite, to improve visual consistency across expressions. It is set in the platform and preserved on re-export.

**Style Reference Images** (`artStyle.background.style_reference`, `artStyle.sprite.style_reference`, `artStyle.vnScene.style_reference`, each with a `style_reference_enabled` switch) — A picture in the wanted look, sent with every picture of that kind the world draws. Three portions take a picture: backgrounds, sprites and visual-novel scenes. The export writes them: a world names its pictures under `artStyle.<portion>.style_reference` (`background`, `sprite`, `vnScene`) in its authored settings, as a path inside the world's own folder, and the release command turns each into an `asset://sandboxWorldAssets/<id>` string whose picture sits in the archive as a WebP with manifest kind `style_reference`. The release command always packs them inside the archive, in a linked build as in a packed one (`release-procedure.md`); `style_reference_enabled` is written only when the switch is off, and absent means on. A re-export carries forward any of these assets that the world does not name (`export-procedure.md`, section 2). Not every image model uses them: NovelAI uses one only on V4.5, and not on a background it repaints.

**`artStyle.sprite` and emergent characters.** Ainime draws characters it invents during play from the sprite guidance alone. Tune `artStyle.sprite` for them under standard 9 in `standards.md`.

**`artStyle.background` style text.** The background style text must pass the background check in standard 9 in `standards.md`.

### Visual-Novel Scene Style

**`artStyle.vnScene`** (object) — The separate art style for visual-novel scenes, where characters stand inside a location. It sits in `artStyle` beside `background` and `sprite`. Keys: `enabled` (boolean), `style_prefix` (string), `style_suffix` (string) and `negative_prompt` (string). Every world sets it, and standard 10 in `standards.md` says how to write the value and when it passes.

Do not attempt to write `artStyle` content during Wide-phase work — this is a prompt-engineering output that belongs here.

---

## Locations

Stock locations are optional — when image generation is enabled in-game, the AI creates locations on the fly. Stock locations are used in hybrid mode (AI picks from stock when a match exists, generates when it doesn't) or when image generation is turned off entirely (stock images are the only backgrounds). The export always writes the `locations` object with one key per declared day segment, and a world with no stock locations writes an empty list under each.

**Naming matters.** The location name is the **only thing the AI sees** when choosing a background — make it descriptive. Use underscores to separate words. Include the place, its vibe or details, and optionally a character owner. Examples: `cafe_cozy_morning`, `hidden_shrine_ruins_morning_mist`, `alex_apartment_livingroom_evening`, `rooftop_bar_cityview_evening`. The more descriptive the name, the better the AI matches scenes to locations.

`locations` is an object keyed by day segment; each segment holds a list of entries with `name`, `url` and `prompt` (one background image per segment per location). The AI Location Builder can generate location names and image prompts from the world's setting, arcs, characters, and lorebook. It runs iteratively — the first run creates the most essential locations, each subsequent run fills in more niche and atmospheric spots.

A world can also hold location pictures in other shapes (9:16 and 1:1 sets beside the 16:9 one), described in `../../docs/target-system.md` under the Locations tab. How a set is stored is unverified. A re-export keeps every set's pictures.

---

## Moods

Audio tracks for the world. The `moods` array holds the three system moods and the gameplay moods. Each gameplay mood carries a `category`: `standard`, `ambient` or `character_theme`.

### System Moods (optional)

Three fixed slots triggered by the game engine (not the AI). Author one audio track per slot — leave any slot empty for silence at that moment. Slots cannot be renamed or removed.

- **Main Menu** (`main_menu`) — plays on the title screen, during new-game generation, and on the endgame/credits screen.
- **Segment Transition** (`segment_transition`) — brief musical transition between day segments (from one declared segment to the next).
- **Day Transition** (`day_transition`) — plays when the day ends and transitions to the next day (going to sleep).

### Gameplay Moods (optional)

AI-picked moods. The AI chooses the best-fitting mood name each turn from this list. Add as many as you want — more specific moods give the AI richer choices. The player's Jukebox shows each mood's name as a title and its `description` beside the track, so write descriptions that read well to a player as well as steer the selector. Each entry has a `category` with one of three values:

- **`standard`**: Scene music the AI picks by season, time of day, weather, event or story beat. The `description` says when it fits, for example "Outdoor daytime during Spring. Fresh, optimistic."
- **`ambient`**: An atmospheric bed for the world, named `*_ambient` as the platform's Mood Builder names it (`classroom_ambient`). The platform says these are not one per place; the `description` says what setting the bed suits. Whether the engine requires the suffix is unverified.
- **`character_theme`**: One character's signature theme. The `description` names the character and the track. The entry also sets `characterRef` to the character's name. Any mood can carry a `referenceImage`, and the World Builder can link it to the main menu picture, a character or a location picture; the stored form of every link, the character link included, is unverified (`../../docs/target-system.md`, Moods tab). A mood can also override the world's music prefix and suffix and hold extra instructions; those keys are unverified.

---

## UI tab (optional; formerly Theme)

Visual customization of the game UI. Not world content — purely presentation.

- **Custom Colors** — Primary Accent (borders, glows), Secondary Accent (UI text, labels), textbox gradient colors.
- **Typography** — custom font for dialogue text. When "Override player font" is on, this font applies to everyone who plays this world.
- **Stage and text box** — the sprite layout, sprite types, the text box mode (Automatic, Classic or Log) and, for the Portraits layout, a picture size and a frame. Standard 13 sets three of the `stage` keys, and the card builder writes the two floor keys, `stage.floorOffset` and `stage.phone.floorOffset`, from the world's `config.json`; the rest are tuned in the platform and preserved on re-export. The stored keys for the text box mode and the Portraits settings are unverified (`../../docs/target-system.md`, UI tab).

---

## Prompts (optional)

Per-AI-persona prompt overrides, on the platform's Prompts tab. Most worlds do not need them, and the export does not produce prompt sets: it leaves `activePromptSet` as it finds it. Read `life-stages-and-prompts.md` for the personas, how prompt sets are stored, and when custom prompts are worth writing.
---

## Self-Check Before Export Complete

Before reporting the export done, run the pre-flight check in `export-procedure.md` (section 1). Every line is pass or fail, and a failure blocks the export. It carries the setting, calendar, lorebook, story, character and art-style checks.

---

## Can-This-Ever-Fire Detection

After the pre-flight check passes, run the detection in `export-procedure.md` (section 3). It finds lore entries and story triggers that will never reach the player.

---

## Adjustment Priority Order

When an export needs condensing or reformatting, follow the order in `export-procedure.md` (section 4): lowest-risk targets first, art style prompts never for size. The same file holds the `baseProfile` reconciliation (section 5), the derived-output check (section 6) and the build step (section 7).

---

## Review

The exported world file is a deliverable of the Export item. The scraibe adversarial-review skill defines this block's shape and runs the loop.

- **Deliverable:** the exported `.sbworld` file, built from the versioned `world.json`.
- **Shape:** document — the rounds are capped and the human's approval is the gate.
- **Criteria:** the pre-flight check, the can-this-ever-fire detection, the derived-output check and the two-part audit in `export-procedure.md`.
- **Scope:** named file — the exported `.sbworld`, reviewed through the versioned `world.json` it was built from.
- **Reference inputs:** the Wide-phase notes the export was built from; the reference sheets; the audit settings (`config.json`), the current audit reports and `audit/dispositions.json` (`export-procedure.md`, sections 6 and 6a); the Export item's record (recorded omissions, waivers and justifications) and the export report; `../../docs/target-system.md`.
- **Stakes default:** durable.
- **Overrides:** none.
