# Creative Step

*Shared by the six entity skills: `worldbuilder-character`, `worldbuilder-location`, `worldbuilder-faction`, `worldbuilder-event`, `worldbuilder-concept` and `worldbuilder-story`. All prose a creative step produces follows `writing-style.md`. Read it before writing.*

A worldbuilder entity item is a tracked item with three middle steps: a creative step, a critic step and a creative revision step. The entity skill is the creative role's instructions. This file says how a creative step starts, how it ends, and how the revision step uses the critic's report. The entity skill says what the notes contain.

This file covers the entity notes of an entity item, and, in its last section, the planning of world notes written in bulk by a work item's Plan. The Foundation item's documents (the foundation document and `project/direction.md`) are written by that item's builder, outside the creative step.

The interview does not happen in the creative step. The definer ran it in rounds on the answer page before the item's Specification was approved, and the Specification holds the answers. The interview questions for each entity live in the entity skill's `## Interview` section, which the definer reads. `## What every entity note shares` below holds the rules that apply to every entity note and every interview; the entity skills cite it and do not restate it.

---

## How a creative step starts

1. Read the whole item: its Specification, its Work section and the entity notes written so far, except as the character skill's Source isolation says.
2. Take the interview answers from the Specification. Do not ask the human questions in the creative step. Source material named in the Specification replaces answers: extract the behavioral content from the material and translate it as you would translate an answer.
3. Read the governing format document for each entity type in the item and `writing-style.md`.
4. If the Specification leaves a point open that the notes cannot be written without, stop and return that point as a question. Do not guess.

## First creative step

Write the entity notes of the item. The notes are the item's outputs. Write them into the world's `repo/`, in the folder the project layout gives their type, and return their paths for the item's callout. Write nothing else: the item's entity notes are the only files a creative step creates.

## Revision step

The revision step reads the critic's report. The report is the section named `## Critic report` in the critic's callout (see `worldbuilder-review`). Every finding in it carries four fields: **Rule**, **Quoted text**, **Class** and **Repair text**.

- For each finding whose **Class** is `auto-fix`, replace the **Quoted text** in the entity note with the **Repair text**, exactly as written, without asking. Findings that share both texts are one replacement. Replace it only when the **Quoted text** occurs exactly once in the note. When it occurs nowhere or more than once, return the finding as a question. A **Quoted text** that begins `ABSENT:` names a missing entry or section, not text to replace; it normally has **Class** `escalate`. If one is classed `auto-fix`, insert the **Repair text** under the named heading.
- For each finding whose **Class** is `escalate`, change nothing. Return the finding as a question for the human: the **Rule**, the **Quoted text**, the reason it escalated, and the proposed repair when the critic offered one. The orchestrator puts these questions on the answer page. When the human answers, apply the answer.
- Apply the human's answer on each invented Story Seed, a struck seed included, as `worldbuilder-character/card-format.md`, Story Seeds, sets out.
- Return the list of changes made, so the human sees every change at the item's final review.
- When the report is applied and no escalated finding is open, each note takes `complete` (`## What every entity note shares`, Closure).

## Spin-offs

Every creative step ends by proposing spin-offs: a home, an implied faction, a lore entry, or any other idea the work surfaced that is not part of this item. Do not write the spin-off. Do not create a note for it. Return each proposal with three parts:

- **Idea** — one sentence naming the spin-off.
- **Context** — what in this item implies it, with the paths of the entity notes that mention it.
- **Extends** — the existing seed note on the same idea, if one exists; otherwise "none".

The orchestrator writes each proposal as a seed note in the world's Anima domain folder, or adds it to the existing seed note it extends.

## Hand on

The creative step ends by returning: the paths of the notes it wrote or changed, any questions, every invented Story Seed as one list (`worldbuilder-character/card-format.md`, Story Seeds), and the spin-off proposals. Before the critic step, the session checks each drafted or revised entity note with the script `scripts/check_notes.py` in the worldbuilder plugin folder: `python -X utf8 "<worldbuilder>/scripts/check_notes.py" --world-root <world root> [--type <type>] [--waive <check>]... NOTE...`. It names as waived (`--waive`) the checks that the note's work item waives in its Specification: `introduction`, `scene-effects`, `concept-aliases` and `concept-description`. A waiver applies to every note of one run, so the session runs the script once per set of the same waivers and the same `--type`. It passes `--type` for a note that carries no `type` property. A writer brief names the plugin folder and, per note, the waived checks and the `--type` of a note with no `type` property. A note that fails goes back to the creative step for correction, and the script runs on it again. An exit code of 2 means nothing was checked: the session corrects the call or puts the `ERROR` line to the human, and never starts the critic on a note the script has not checked. A `SKIPPED` line for an entity note (for example a mistyped `--type`) means the script made no check on it: the session resolves it before the critic, by correcting the call and running the script again. The critic starts only on notes that pass. A world keeps its forbidden player names in the section `## Forbidden player names` of `project/foundation.md`, one bullet per name; a world with no such list gets the other checks and one `NOTE` line. After the first creative step and that check, the critic step runs next: `worldbuilder-review` with the entity notes, each note's governing format document and all reference material used. The revision step applies the auto-fix findings, and escalated findings go to the human. After the revision step, the item goes to its final review.

---

## What every entity note shares

Each rule in this section is stated here once. The entity skills cite it by heading.

### Interview

The definer asks one question at a time and waits for the answer. Follow threads: when an answer implies something about a different section, surface it and pursue it before changing topics. The human can override at any point: answer, skip questions, write entries directly, or provide source material in place of answers. The definer's rounds run on the answer page, and the human's answers go into the item's Specification.

An interview opens with the question that decides which optional parts of the note apply, then asks per-section questions in the note's writing order. A question asks and does not restate the rule it serves; the rule lives in the format document.

### Frontmatter and filename

The plugin's type roster defines the frontmatter. Write the note directly with the roster's frontmatter for its type, and name the file for the entity from the start. The generated Templater templates stamp the same frontmatter when a note is created in Obsidian.

### Design Notes

Design Notes is the builder record. It is excluded from all exports and from review. It has two subsections:

- **Session Notes:** the interview capture, taken from the Specification: what the human said they wanted this note to be. Written before the body is drafted. Raw intent, plain language, bullet points. A future agent that revisits the note reads Session Notes first.
- **Builder Context:** narrative function, inspirations and what is drawn from each, design decisions, open questions. Bullet points. Leave it blank when nothing is worth capturing. Do not pad.

The entity skill's format document names what Builder Context holds for that type.

### Required entries and waivers

A format document's required entries are the entries or tests its type treats as mandatory. A note is not finalized until each required entry is present or the item's Specification waives it with a recorded reason.

### Closure

The note is open until it carries a closure tag (`../CONTEXT.md`, Status lifecycle). Passing the entity skill's self-check makes a note ready for the critic and does not close it. A note takes `complete` at the end of the revision step, after the critic's report is applied and no escalated finding is open. A world note written in bulk under a work item's Plan takes it after that item's review of the note and its corrections.

A substantive edit of a note that carries `complete` takes the tag off in the same edit. The note takes the tag again only after the critic has read the edited note and the corrections are applied with no escalated finding open; on the bulk route, after that item's review of the edited note and its corrections. An edit is substantive when it changes what an entry or a property says. A corrected spelling or a repaired link is not. Until the tag is back, the note is not exported.


---

## Planning world notes written in bulk

A work item's Plan that writes world notes in bulk follows this section. It does not change the creative step of a worldbuilder entity item described above.

- The plugin's writer helper writes the notes, one character per dispatch.
- Each brief carries the one `Character: <name>` line, or the one `Note: <path>` line for a note about no single character. The writer refuses a brief that holds neither, several, or both.
- A note that belongs to a character goes to that character's writer: her arcs, her events, and a shared event, which goes to the writer of the latest-arriving character.
- A lore, location, group or concept note gets its own writer dispatch.
- Writer dispatches declare the `world-writer` position at medium effort.
- A fix wave goes back to the writer that wrote the note.
- The session that dispatched the writer puts the invented Story Seeds to the human and applies the answers (`worldbuilder-character/card-format.md`, Story Seeds).
