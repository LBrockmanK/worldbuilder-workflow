# Card Assembly — ainime `baseProfile` and `futureStorySeeds`

*Sub-file for `worldbuilder-ainime-export`. Read this when assembling a character's `baseProfile` and `futureStorySeeds` fields.*

---

## Overview

A character's card ships into two fields. The `baseProfile` field carries the character's complete profile — everything the engine reads as "who this character is": the preamble, Background, Body, Soul, Relationships and Voice / Dialogue, in that order. The `futureStorySeeds` field carries the Future Storylines, rewritten from the note's Story Seeds. Intimate Dynamics and Design Notes do not ship.

The two fields have different readers. The platform describes `futureStorySeeds` as possibilities the Arc Manager, which plans later story arcs, can develop into later arcs, not established facts or instructions to play a scene now. The Dungeon Master, the AI that plays scenes, does not receive it. Future Storylines therefore go into `futureStorySeeds` and never into `baseProfile`. History, motives, relationships and secrets stay in `baseProfile`, as the platform asks.

In `baseProfile`, every section after the preamble opens with a plain-text heading line: the heading words alone on a line, with no markdown heading marks (no `#`) and no `---` dividers between sections. `futureStorySeeds` has no heading line: it holds the storylines alone. Future Storylines are required for every character.

Shipped profile sections and `futureStorySeeds` are plain text. The export strips markdown emphasis markers (bold `**...**` and italic `*...*`) from them, so a relationship entry written as `**Eiland:**` on the card ships as `Eiland:`. List bullets (`- `) stay. The engine format below (`_asterisks_`, `(parentheses)`, backticks) is engine syntax, not markdown, and stays.

Apart from those markers, do not rewrite, paraphrase, weave into prose, or otherwise transform the source content. The character note is the card.

Source material: the character note in `notes/`.

---

## Sections

Each section from the character note ships as-is, apart from the markdown markers the export strips, opening with its plain-text heading line. Preserve the content — every fact, every behavioral detail, every "because" clause, every dialogue line. Two things are removed from the content: the relationship archetype labels (see Relationships) and the working mark `*(invented)*` after a Story Seeds title, which is removed whole, words and parentheses with it. Do not summarize, merge, drop entries, or reword.

**Preamble** — the opening text before the first heading. Ships without a heading.

**Background** — ships with heading.

**Body** — ships with heading.

**Soul** — ships with heading. Every psychological driver and its internal logic must survive intact.

**Relationships** — ships with heading. Every named relationship with its full behavioral description, without its archetype label. Exports carry no relationship archetype labels. Remove both card forms: a trailing italic label such as `*(Kin)*`, and a label in the entry's lead-in such as `Adeline — Kin:`, which ships as `Adeline:`. Labels in other sections, such as the Soul section's parenthetical labels, ship unchanged.

**Voice / Dialogue** — ships with heading. Every dialogue situation with its label, scene context, and full dialogue lines. Engine format applies to dialogue and narration within scenes.

**Story Seeds → Future Storylines in `futureStorySeeds`** — the one transformation, and the one section that ships outside `baseProfile`. Story Seeds are reframed as Future Storylines: the title becomes the storyline label, and the scenario prose is reframed from definite to possibility-style ("may", "could", "might"). Do not script outcomes — give the engine material to work from. Do not drop lines or sentences from source seeds.

**Intimate Dynamics** — excluded. Does not ship.

**Design Notes** — excluded. Does not ship.

---

## Engine format

Used in Voice / Dialogue and Future Storylines:

- Speech: plain text
- Narration/action that appears in play: `_asterisks_`
- Context for the reader (does not appear in play): `(parentheses)`
- Internal thought: `` `backticks` ``

---

## Register rules

These apply to the one section that is rewritten (Future Storylines) and to any minor cleanup of source text:

- **Write plainly. No flair.** The card's prose style becomes the engine's narration style.
- **No literary flair or metaphor** in descriptive text — that register belongs in dialogue.
- **Numbers as numerals.** 27, not twenty-seven.
- **Pronouns follow the `sex` field.** The character note's `sex` frontmatter field is internal worldbuilder schema and never ships in the card. Read it before reframing Story Seeds, and keep every pronoun for the character in agreement with it.

---

## Self-Check

- [ ] Preamble present
- [ ] Background section present — every fact from source
- [ ] Body section present — physical description and every behavioral tic from source
- [ ] Soul section present — every psychological driver with its full internal logic
- [ ] Relationships section present — every named entry with its full description, and no archetype labels
- [ ] Voice / Dialogue section present — every dialogue situation with all lines
- [ ] `futureStorySeeds` present — every Story Seed accounted for, phrased as possibility, no lines dropped
- [ ] Introduction storyline present in `futureStorySeeds`
- [ ] No `(invented)` mark in any storyline label: `*(invented)*` is removed whole
- [ ] `baseProfile` ends with Voice / Dialogue and holds no Future Storylines
- [ ] Intimate Dynamics and Design Notes excluded
- [ ] Each `baseProfile` section after the preamble opens with a plain-text heading line; no markdown heading marks, no `---` dividers
- [ ] `futureStorySeeds` has no heading line
- [ ] No markdown emphasis markers in any shipped section or in `futureStorySeeds`; relationship names plain (`Eiland:`, not `**Eiland:**`)
- [ ] No content rewritten, paraphrased, or summarized beyond the Story Seeds → Future Storylines reframing
- [ ] Factual accuracy — no reversed attributions, no invented details
- [ ] Pronouns agree with the character note's `sex` field
