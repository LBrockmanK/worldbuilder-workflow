# Extraction Reliability Map

Reference classifying every ainime export field by extraction method.
Maintained alongside the export skill. See the note
"2026-08-10-export-standards-review-keywords-field-and-extraction-reliability-map"
in the Anima vault's worldbuilder-workflow domain.

## Categories

- **Structural** — deterministic extraction from a known section,
  frontmatter field, or filename. No agent interpretation.
- **Derived** — agent interpretation, constrained by note section
  structure.
- **Constructed** — no source in notes. Configured or generated at
  export time (includes export-time defaults).

## Classification rules

- Every field the export workflow writes appears exactly once.
- Compound fields (storyTriggers[], loreEntries[], characters[],
  calendarConfig.weatherPools, artStyle.*, spriteSets[], moods[],
  yearContexts) are classified at leaf-field granularity — each child
  gets its own row.
- Categories are mutually exclusive. When a field has a primary path
  and a fallback (e.g., keywords: explicit field or derived from
  body), classify by the primary path and note the fallback in the
  Source column.
- Fields appearing in multiple export sections (e.g., storyTriggers[]
  from both event and intention story notes) are placed in one table
  only — use the primary export section.
- Platform-managed fields (IDs, generated images, UI theme, custom
  prompts) are out of scope.
- `moods[].id` and `moods[].updatedAt` are an ID and a platform time
  stamp, `moods[].referenceImage` has an unverified stored form that the
  export does not write, and a track the platform generates from a
  `prompt` is generated media, so each of these gets no row.

## Setting fields

| Field | Category | Source |
|-------|----------|--------|
| `worldName` | Constructed | builder-specified |
| `settingSummary` | Structural | `project/foundation.md` — Setting Summary section (verbatim) |
| `genre` | Structural | `project/foundation.md` — Genre and Tone section (verbatim) |
| `inspirations` | Structural | `project/foundation.md` — Inspirations section (one entry per line item) |
| `tonalInspirations` | Structural | `project/foundation.md` — Tonal Inspirations section (one entry per line item) |
| `keyTropesAndThemes` | Structural | `project/foundation.md` — Key Tropes and Themes section (one entry per line item) |
| `communityDescription` | Structural | `project/foundation.md` — Community section (verbatim) |
| `introText` | Structural | `project/foundation.md` — World Introduction section (verbatim) |
| `authorCredit` | Constructed | builder-specified |
| `author` | Constructed | `scripts/build_world.py` writes the `author` of the world's `config.json`; an authored overlay may not replace it |

## Adventure fields

| Field | Category | Source |
|-------|----------|--------|
| `initialStoryArc` | Structural | `project/foundation.md` — Opening Situation section (verbatim) |
| `arcManagerGuidance` | Structural | `project/direction.md` (verbatim) |
| `storyTriggers[].id` | Constructed | Export-time generated UUID |
| `storyTriggers[].name` | Structural | Event or intention note title |
| `storyTriggers[].triggerOnDay` | Derived | Agent assigns absolute calendar day from timing language in event note's What Happens section or intention note trigger condition |
| `storyTriggers[].promptInjection` | Derived | Agent converts event note Scene Effects or intention note content into active engine direction |
| `storyTriggers[].recurrence` | Derived | Agent determines from event note how the event repeats (`yearly`, `seasonal`, `weekly`, `interval`) or that it happens `once`; intention story triggers default to `once` |
| `storyTriggers[].playerBlurb` | Derived | Agent writes the player-facing calendar text from the event note, keeping back any surprise the `promptInjection` holds |
| `storyTriggers[].hiddenFromPlayer` | Derived | Agent decides from the event or intention note whether the event is hidden, within standard 2 in `skills/worldbuilder-ainime-export/standards.md` |
| `storyTriggers[].recurrenceIntervalDays` | Derived | Agent reads the interval from the event note, for `interval` recurrence |
| `storyTriggers[].recurring` | Constructed | True exactly when the entry's `recurrence` is `yearly` |
| `storyTriggers[].kind` | Derived | Agent classes the event under standard 2; audit-only, the build strips it |
| `storyTriggers[].justification` | Derived | Agent writes why a character event is on the calendar; audit-only, the build strips it |

## Calendar fields

| Field | Category | Source |
|-------|----------|--------|
| `calendarConfig.seasons` | Structural | `project/foundation.md` — calendar structure (default: Spring, Summer, Autumn, Winter) |
| `calendarConfig.daysPerSeason` | Structural | `project/foundation.md` — calendar structure (season length per standard 1 in `skills/worldbuilder-ainime-export/standards.md`) |
| `calendarConfig.daysOfWeek` | Structural | `project/foundation.md` — calendar structure (default: standard day names) |
| `calendarConfig.daySegments` | Structural | `project/foundation.md` — calendar structure (segment names per standard 1 in `skills/worldbuilder-ainime-export/standards.md`) |
| `calendarConfig.eraReminder` | Structural | `project/foundation.md` — era description (one phrase) |
| `calendarConfig.weatherPools[season][segment][]` | Derived | Agent creates weather descriptions from world seasonal tone and `project/foundation.md` |
| `eventCalendarSummary` | Derived | Agent writes prose summary of the full event calendar |
| `calendarConfig.startingYear` | Constructed | builder-specified |
| `calendarConfig.baseYear` | Constructed | builder-specified |
| `calendarConfig.dailyInfluenceCapGain` | Constructed | builder-specified |
| `calendarConfig.dailyInfluenceCapLoss` | Constructed | builder-specified |
| `calendarConfig.influenceMagnitudeTiers` | Constructed | builder-specified (derived from the world's stakes) |
| `calendarConfig.earliestClosePrompts` | Constructed | builder-specified |
| `calendarConfig.minPromptsBeforeTransition` | Constructed | builder-specified |
| `calendarConfig.usualMaxPrompts` | Constructed | builder-specified |
| `dailyPlannerDirective` | Structural | `project/foundation.md` — Daily Directive section (verbatim) when the document has one, at the top level of the world file; fallback: Constructed, builder-specified |
| `yearContexts.<year>.name` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.transition_warning_days` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.world_context` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.player_context` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.schedule_context` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.npc_concerns` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.world_pressures` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.sprite_set_guidance` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.transition_context` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.arc_resolution_guidance` | Derived | `project/direction.md` and story arc notes |
| `yearContexts.<year>.next_year_preview` | Derived | `project/direction.md` and story arc notes |

## Lore fields

| Field | Category | Source |
|-------|----------|--------|
| `loreEntries[].id` | Constructed | Export-time generated (`lore_{timestamp}_{random}`) |
| `loreEntries[].keywords[]` | Structural | Concept note `keywords` frontmatter field (when present); fallback: Derived from `aliases` frontmatter + body terms |
| `loreEntries[].content` | Derived | Agent summarizes concept note into dense lore injection |
| `loreEntries[].enabled` | Constructed | Export-time default (`true`) |
| `loreEntries[].availableFromDay` | Derived | Agent sets the day from the concept note `layer` frontmatter by the rule for `availableFromDay` in `skills/worldbuilder-ainime-export/SKILL.md`, and may adjust it for the world's pacing |

## Character fields

| Field | Category | Source |
|-------|----------|--------|
| `characters[].name` | Structural | Character note filename |
| `characters[].lastName` | Structural | Character note filename |
| `characters[].type` | Structural | Cast plan in `project/plan.md` (Major="main", Supporting="side") |
| `characters[].role` | Derived | Agent derives from character note content (position, relationships, narrative function) |
| `characters[].baseProfile` | Derived | Agent assembles from character note preamble, Background, Body, Soul, Relationships and Voice / Dialogue sections per `card-assembly.md` |
| `characters[].futureStorySeeds` | Derived | Agent rewrites the character note's Story Seeds as possibility-style Future Storylines per `card-assembly.md` |
| `characters[].appearance` | Structural | Character note Body preamble (verbatim) |
| `characters[].availableFromDay` | Derived | Agent assigns based on narrative logic and introduction note timing |
| `characters[].startingInfluence` | Constructed | builder-specified |
| `characters[].color` | Constructed | builder-specified (from the character's palette) |
| `characters[].cardId` | Constructed | `scripts/build_world.py` writes the card's `id` in the world's `config.json` into the tracked world file; audit-only, packaging strips it |
| `characters[].spriteSets[].name` | Constructed | Export-time convention ("default" for casual, descriptive name for others) |
| `characters[].spriteSets[].description` | Derived | Agent writes art generation context from character note Appearance section |
| `characters[].spriteSets[].expressions.*` | Derived | Agent writes image generation prompts from character note Appearance section |
| `characters[].spriteSets[].appearance` | Derived | Agent writes the physical features from the character note Body preamble, then the set's outfit |
| `characters[].spriteSets[].baseImage` | Constructed | Path of the drawn picture |
| `characters[].spriteSets[].basePrompt` | Derived | Agent writes it from the set's `appearance` |
| `characters[].spriteSets[].framing` | Constructed | Sprite type of the set, standard 13 in `skills/worldbuilder-ainime-export/standards.md` |
| `characters[].spriteSets[].versionOf` | Constructed | Export-time link from a version set to its look |
| `characters[].spriteSets[].expressionPrompts` | Constructed | written by the card builder from the prompt records of the drawn pictures: `scripts/fullbody_build.py` for a full-body world, `scripts/sprite_layout.py` for a world with the shared sprite layout |
| `availableExpressions` | Structural | `project/foundation.md` expression tier; a world may define its own list instead, and Standard is the default (`skills/worldbuilder-ainime-export/expression-standard.md`); a world built from cards always has the Standard list (`scripts/build_world.py`) |

## Location fields

The `locations` object stores image pools (time-segment-keyed art
assets), not narrative content. Narrative location descriptions are
exported as `loreEntries[]` (see Lore fields above).

| Field | Category | Source |
|-------|----------|--------|
| `locations` | Structural | Object keyed by the declared day segments |
| `locations.<segment>[].name` | Constructed | builder-specified |
| `locations.<segment>[].prompt` | Derived | Location notes (image prompts) |
| `locations.<segment>[].url` | Constructed | Path of the drawn picture |

## Art style fields

| Field | Category | Source |
|-------|----------|--------|
| `artStyle.background.style_prefix` | Derived | Agent translates `project/foundation.md` Art style reference into prompt-engineering format |
| `artStyle.background.style_suffix` | Derived | Agent translates `project/foundation.md` Art style reference into prompt-engineering format |
| `artStyle.background.time_contexts` | Derived | Agent creates per-segment lighting descriptions from `project/foundation.md` Art style reference |
| `artStyle.background.negative_prompt` | Derived | Agent creates negative prompt from `project/foundation.md` Art style reference |
| `artStyle.background.style_reference` | Constructed | The world names a picture in its authored settings, as a path inside the world's folder |
| `artStyle.sprite.style_prefix` | Derived | Agent translates `project/foundation.md` Art style reference into prompt-engineering format |
| `artStyle.sprite.style_suffix` | Derived | Agent translates `project/foundation.md` Art style reference into prompt-engineering format |
| `artStyle.sprite.negative_prompt` | Derived | Agent creates negative prompt from `project/foundation.md` Art style reference |
| `artStyle.sprite.style_reference` | Constructed | The world names a picture in its authored settings, as a path inside the world's folder |
| `artStyle.sprite.clothingRules` | Derived | `project/foundation.md` Art style reference and the world's setting |
| `artStyle.vnScene.enabled` | Constructed | Standard 10 in `skills/worldbuilder-ainime-export/standards.md` |
| `artStyle.vnScene.style_prefix` | Derived | `project/foundation.md` Art style reference, character sprites |
| `artStyle.vnScene.style_suffix` | Derived | `project/foundation.md` Art style reference, character sprites |
| `artStyle.vnScene.negative_prompt` | Derived | `project/foundation.md` Art style reference, character sprites |
| `artStyle.vnScene.style_reference` | Constructed | The world names a picture in its authored settings, as a path inside the world's folder |

## Stage fields

| Field | Category | Source |
|-------|----------|--------|
| `stage.mode` | Constructed | Standard 13 in `skills/worldbuilder-ainime-export/standards.md` |
| `stage.spriteFraming` | Constructed | Standard 13 in `skills/worldbuilder-ainime-export/standards.md` |
| `stage.spriteShape` | Constructed | Standard 13 in `skills/worldbuilder-ainime-export/standards.md` |
| `stage.floorOffset` | Constructed | the card builder (`scripts/build_world.py`) writes the number N of `"stage": {"floor": N}` in the world's `config.json` to this key; optional: a world with no such block gets no generated floor keys, and a permitted `authored.json` stage is kept as written |
| `stage.phone.floorOffset` | Constructed | the card builder (`scripts/build_world.py`) writes the number N of `"stage": {"floor": N}` in the world's `config.json` to this key; optional: a world with no such block gets no generated floor keys, and a permitted `authored.json` stage is kept as written |
| `stage.vnReferenceFraming` | Constructed | the builder of full-body worlds (`scripts/fullbody_build.py`) writes `full` by default, or the value that `fullbody.stage.vnReferenceFraming` in the art settings gives; another world may set it in its `authored.json`, unless its `config.json` declares the stage floor |
| `stage.phone.spriteFraming` | Constructed | the builder of full-body worlds (`scripts/fullbody_build.py`) writes `full` by default; a `fullbody.stage.phone` in the art settings replaces the whole `phone` default, and the key then comes from that value and is absent when it holds none; another world may set it in its `authored.json`, unless its `config.json` declares the stage floor |
| `stage.characters.<name>.scale` | Constructed | the builder of full-body worlds (`scripts/fullbody_build.py`) generates it, from the character's `scale` record in the art settings; another world may set it in its `authored.json`, unless its `config.json` declares the stage floor |

## Music fields

| Field | Category | Source |
|-------|----------|--------|
| `musicStyle.prefix` | Derived | `project/foundation.md` music reference |
| `musicStyle.suffix` | Derived | `project/foundation.md` music reference |
| `moods[].slot` | Constructed | the platform's three fixed slot names; on system moods only |
| `moods[].name` | Constructed | export-time naming convention of the Moods section of `docs/target-system.md` |
| `moods[].description` | Derived | the foundation document's music reference; for a `character_theme` entry, the character note |
| `moods[].category` | Constructed | export-time choice among the three values; absent on system moods |
| `moods[].characterRef` | Structural | the exported `characters[].name`; on `character_theme` entries only |
| `moods[].prompt` | Derived | the foundation document's music reference; for a `character_theme` entry, the character note; empty when `url` holds a link |
| `moods[].url` | Constructed | builder-specified link to existing hosted audio; empty when `prompt` drives generation |

## Multi-target readiness (non-gating)

Additional fields required by non-ainime targets, classified by the
same three categories:

### CCv3 (Character Card V3)

Fields below are V3-specific additions beyond what ainime character
and lore data already covers.

| Field | Category | Candidate source |
|-------|----------|-----------------|
| `personality` | Derived | Character note Foundation and Behavioral Descriptions sections (condensed separately from `description`/baseProfile) |
| `scenario` | Derived | `project/foundation.md` Setting Summary + Opening Situation (combined) |
| `first_mes` | Constructed | No current note source; candidate: character behavior + scenario context |
| `mes_example` | Derived | Character note Influence Thresholds (reformatted as example dialogue) |
| `system_prompt` | Derived | `project/direction.md` (requires target-specific transformation, not verbatim) |
| `post_history_instructions` | Constructed | No current note source |
| `alternate_greetings[]` | Derived | Character note Story Seeds scenario prose, adapted to greeting format; trigger conditions degraded to narrative framing when not mechanically enforceable |
| `creator_notes` | Constructed | Export-time metadata |
| `creator` | Constructed | Export-time metadata |
| `character_version` | Constructed | Export-time metadata |
| `nickname` | Structural | Character note `aliases` frontmatter |
| `assets[]` | Structural | `spriteSets[]` mapped to V3 asset schema |
| `character_book` | Structural | `loreEntries[]` mapped to V3 lorebook schema |
| `group_only_greetings[]` | Constructed | No current note source (empty array) |
| `source[]` | Constructed | Export-time metadata |
| `creation_date` | Constructed | Export-time timestamp |
| `modification_date` | Constructed | Export-time timestamp |

### ST WorldInfo

Fields below are ST-specific additions beyond what ainime
`loreEntries[]` already covers.

| Field | Category | Candidate source |
|-------|----------|-----------------|
| `comment` (entry title) | Structural | Concept note title/filename |
| `keysecondary` | Derived | Concept note secondary terms or AND-compound keywords |
| `selectiveLogic` | Constructed | Export-time default (`and_any`) |
| `order` (priority) | Derived | Concept note `layer` frontmatter (surface/mid/deep mapped to priority tiers) |
| `position` | Constructed | Export-time default (`character`) |
| `depth` | Constructed | Export-time default (4) |
| `role` | Constructed | Export-time default (`system`) |
| `constant` | Constructed | Export-time default (`false`) |
| `scanDepth` | Constructed | Export-time default (use lorebook global) |
| `sticky` | Constructed | Export-time default (0) |
| `cooldown` | Constructed | Export-time default (0) |
| `delay` | Constructed | Export-time default (0) |
| `probability` | Constructed | Export-time default (100) |
| `group` | Derived | Concept note type/category frontmatter |
| `displayIndex` | Constructed | Export-time ordering |
| `excludeRecursion` | Constructed | Export-time default (`false`) |
| `preventRecursion` | Constructed | Export-time default (`false`) |
| `name` (lorebook-level) | Structural | Project name |
| `description` (lorebook-level) | Derived | `project/foundation.md` Setting Summary (condensed) |
| `scan_depth` (lorebook-level) | Constructed | Export-time default (100) |
| `token_budget` (lorebook-level) | Constructed | Export-time default |
| `recursive_scanning` (lorebook-level) | Constructed | Export-time default (`false`) |
