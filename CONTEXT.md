# RPG World Builder Skills

Craft skills plus a type roster, running on the scraibe base plugin. This plugin defines the worldbuilding types and deliverables for the ainime-games.com world builder platform; scraibe owns all file management — frontmatter enforcement, status lifecycle, inbox, triage, audit. Skills in this plugin write notes directly, with the frontmatter the roster defines; the generated Templater templates stamp the same frontmatter.

Phases 1 and 2 are platform-agnostic. Only the Export phase produces ainime-specific output.

## Vault layout

A player project after `worldbuilder-setup`:

```
<project>/
  .obsidian/            ← scraibe defaults + app.json overlay (attachmentFolderPath)
  _templates/           ← generated (generate_templates.py)
  Home.md  _bases/  _attachments/   ← chrome
  project/              ← foundation.md, plan.md, direction.md
  notes/                ← all entity notes, flat
  reference/            ← sweep documents, sheets/ (type reference)
```

A world has three scope folders. `notes/` holds world content, `project/` holds the project documents, and `reference/` holds extracted source material and the reference sheets in `reference/sheets/` (see `skills/source-extraction-standard.md`). A folder decides scope and never type: the type of a note comes from its `type` property, and the worldbuilder keeps its own type roster in this plugin rather than adopting the main vault's schema.

No configuration file is written into the project: the project is a worldbuilder project because scraibe and this plugin are enabled for it, which `fleet:setup` records. Scraibe's corpus rule excludes reserved spaces (`+/`, `repo/`, `.claude/`, `Imports/`); everything else is a vault document. Chrome at the root — `Home.md` and the Bases — carries no frontmatter, and that is fine.

## Types

Defined in `defaults/types.json`, this plugin's internal roster. Entity types live in `notes/`; project types live in `project/`; the `reference` type lives in `reference/`.

**character** — the comprehensive Wide-phase behavioral specification for one character; the source every export card derives from. _Avoid_: blueprint, draft card.

**location** — a named place as behavioral specification: who comes here, how the place pushes back on scenes.

**faction** — a named group's shared behavioral specification: collective mask, variation axes, inter-faction web.

**event** — a recurring world event (festival, observance, ritual) and what it does to scenes. Timing lives in the opening of its What Happens section, not in frontmatter.

**concept** — a discrete piece of world knowledge, optionally layer-tagged (surface, mid, deep); packaged as a lorebook entry at export. _Avoid_: lorebook entry (for the Wide-phase artifact).

**story** — a narrative note with a `scope` of arc, intention, or introduction, linked to its parent via `up`.

**foundation** — the world foundation document (`project/foundation.md`), produced by `worldbuilder-world-foundation` in the Foundation phase.

**plan** — the project plan (`project/plan.md`): the cast plan.

**direction** — the standing creative brief (`project/direction.md`); the story engine's primary guard rail, exported verbatim as `arcManagerGuidance`.

**reference** — ingested external material with provenance, or a reference sheet distilled from it; lives in `reference/`.

## Properties

A world property enters use only after it is designed, approved and documented here. Each fact in a world has one home, and every other place refers to it. The roster in `defaults/types.json` holds each property's name and value kind; this section holds its meaning. The universal keys come first, then the type's own fields.

- `type` — the note's type, from the roster; written by the generated template.
- `title` — the note's title; written by the generated template.
- `description` — a summary of the note in one or two sentences, written last by the creative step.
- `tags` — the status tag list; born empty, and a closure tag closes the note.
- `created` — the creation date as a date link; written by the generated template.
- `resources` — links or paths to the sources the note draws on.
- `aliases` (optional, list) — the realistic phrasings that refer to the note. The concept and event skills write it. For a concept note, the export derives keyword triggers from it, except for a note with a filled `keywords` list (`keywords`, below).
- `factions` (character, list) — links to the faction notes the character belongs to.
- `sex` (character, text) — the character's sex: `female`, `male`, or a short free-text value. The creative step sets it when it writes the character note. The export reads it only to keep pronouns right and never exports it.
- `region` (location, text) — the larger place the location sits in.
- `function` (location, faction, text) — what the place or the group does in the world.
- `primary-characters` (location, list) — links to the characters most tied to the place.
- `members` (faction, list) — links to the member character notes.
- `characters` (event, list) — links to the characters the event involves.
- `location` (event, text) — the place the event happens.
- `layer` (event, concept, text) — the knowledge layer: surface, mid or deep. Optional on both.
- `keywords` (concept, list) — explicit keywords the export uses for the lorebook entry. A filled list is used whole in place of the keywords the export otherwise derives from the note's `aliases` and from key terms in the note body, so that neither source is then read for keywords.
- `scope` (story, text, required) — arc, intention or introduction.
- `up` (story, text) — the parent note: the direction document for an arc, the arc for an intention, the character's own note for an introduction.

## Status lifecycle

A typed document is open while it carries no status tag, and born open with an empty `tags` list. It carries at most one status tag, and that tag closes it: `complete`, `deprecated`, `abandoned` or `archived` (`priority` and `deferred` are behavioral, not statuses).

For creative notes: a note stays open (no status tag) while it is being built and reviewed. An entity note takes `complete` after the critic has read it and the corrections are applied, and loses it at a substantive edit (`skills/creative-step.md`, Closure). `project/foundation.md` and `project/direction.md` take it when the human confirms them. Export gates on the tag (`skills/worldbuilder-ainime-export/SKILL.md`, Prerequisites).

## Phases

The three phases are kinds of tracked item, not a mechanical lock. A tracked item is a note in the world's Anima domain folder that records one unit of work from its approved Specification to its final review.

- **Foundation phase** — a work item whose builder uses `worldbuilder-world-foundation` to produce the foundation document; `worldbuilder-story` fills the direction document. _Avoid_: setup phase.
- **Wide phase** — a set of entity items, one per related group of entities. All creative decisions live here. _Avoid_: development phase, building phase.
- **Export phase** — a work item whose builder runs `worldbuilder-ainime-export` to package Wide-phase notes into ainime format; the only phase that writes ainime field names. _Avoid_: deliverables phase, finalization phase.

No further item type exists. Phase progress is read from the world's items in its Anima domain folder; the export skill gates itself via its status-tag preflight. Session flow belongs to scraibe: `scraibe:orient` for briefings, `scraibe:triage` for pending work, `scraibe:audit` for health checks.

## Terms

- **foundation document** — the world's founding file, `project/foundation.md`, produced by `worldbuilder-world-foundation`.
- **seed note** — a spin-off tracking note in the world's Anima domain folder, born from a creative step's proposal (a home, an implied faction, a lore entry). It tracks an idea to explore.
- **entity item** — a tracked item that writes, checks and revises the entity notes of a related group of entities (for example a household and its home). The definer sets its size per item. Its steps are a creative step, a critic step (`worldbuilder-review`) and a creative revision step.
- **Foundation item** — the work item of the Foundation phase.
- **Export item** — the work item of the Export phase.

## Pointers

- Spec for this architecture: the note "2026-07-04-retool-worldbuilder-skills-on-scraibe-base" in the Anima vault's worldbuilder-workflow domain
- Type roster: `defaults/types.json`, with type bodies in `defaults/templates/*.md`; both hand-edited, no build step. `scripts/generate_templates.py` reads them to emit a project's Templater templates.
- Target platform field reference: `docs/target-system.md`
