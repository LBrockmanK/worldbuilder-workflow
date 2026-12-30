"""Tests that the instruction files, the type roster and the check scripts
state the same rules.

An obligation or a prohibition is held as whole sentences: `CLAUSES` lists,
for each rule, every sentence, list item or table row that states it, with its
condition, subject and verb. One test reads them on the branch. One test
removes each and reverses its polarity, and expects the rule to fail.

A second place can state the opposite of a rule without touching the listed
sentences. For those topics, a census lists every statement of a set of files
that matches the topic (`CENSUS`, and `fixtures/instruction_census.json`).

The other checks are one function over the text it reads, so the same function
runs on the real files and on a mutation that puts an old conflict back.
"""
import ast
import glob
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import check_notes as check_notes_script  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def flat(text):
    """Lower-case the text and join wrapped lines, so a phrase may wrap."""
    return re.sub(r'\s+', ' ', text).lower()


def section(text, title):
    """The text under the heading `title`, at any level, up to the next
    heading of the same or a shallower level."""
    start = re.search(r'^(#+) ' + re.escape(title) + r'[ \t]*$', text, re.M)
    assert start, 'missing section: ' + title
    rest = text[start.end():]
    end = re.search(r'^#{1,%d} ' % len(start.group(1)), rest, re.M)
    return rest[:end.start()] if end else rest


def mutate(text, old, new):
    """`text` with `old` replaced once; fails when `old` is not there, so a
    mutation never passes by changing nothing."""
    assert old in text, 'nothing to mutate: ' + old
    return text.replace(old, new, 1)


def assert_rejected(check, *texts):
    try:
        check(*texts)
    except AssertionError:
        return
    raise AssertionError('mutation accepted by ' + check.__name__)


# -- whole sentences and their reversals -------------------------------------

def statements(text):
    """The sentences, list items, table rows and headings of `text`, each on
    one line and lower-case."""
    text = re.sub(r'(?m)^(#+ .*)$', r'\n\1\n', text)
    found = []
    for block in re.split(r'\n[ \t]*\n|\n(?=[ \t]*(?:[-*] |\d+\. |\|))', text):
        block = re.sub(r'^\s*(?:(?:[-*]|\d+\.|#+)(?: \[ \])? )*', '', block)
        found += re.split(
            r'(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+|(?<=[.!?]["\'`)])\s+',
            flat(block).strip())
    return [s for s in found if s]


def holds(text, *clauses):
    """Each clause stands in `text` as whole statements: nothing is added
    before, inside or after it."""
    joined = '\0' + '\0'.join(statements(text)) + '\0'
    for clause in clauses:
        assert '\0' + '\0'.join(statements(clause)) + '\0' in joined, clause


NEGATIONS = (
    (r'\bnever\b', 'always'), (r'\bdo not\b', 'do'), (r'\bdoes not\b', 'does'),
    (r'\bnot\b ', ''), (r'\bno\b', 'a'), (r'\bunless\b', 'when'),
    (r'\bonly\b ', ''), (r'\bnothing\b', 'anything'),
    (r'\bneither\b', 'either'), (r'\bnone\b', 'one'),
)
EXCEPTION = ' unless the human says otherwise'


def reversals(said):
    """`said` removed, and `said` with its polarity reversed."""
    yield ''
    lowered = said[0].lower() + said[1:]
    for opening in ('Do not ', 'Never ', 'Unless the human says otherwise, ',
                    'The step skips this: '):
        yield opening + lowered
    stop = said[-1] if said.endswith(('.', '?', '!')) else ''
    yield said[:len(said) - len(stop)] + EXCEPTION + stop
    for old, new in NEGATIONS:
        changed = re.sub(old, new, said, count=1, flags=re.I)
        if changed != said:
            yield changed


def assert_reversals_rejected(check, text, clause, within=None):
    """`check` rejects `text` with `clause` removed or reversed, wherever it
    stands in the part of `text` that `within` names."""
    part = within(text) if within else text
    start = text.index(part)
    pattern = re.compile(r'\s+'.join(map(re.escape, clause.split())), re.I)
    found = pattern.search(part)
    assert found, 'nothing to mutate: ' + clause
    for index in range(len(list(reversals(found.group(0))))):
        changed = pattern.sub(
            lambda m: list(reversals(m.group(0)))[index], part)
        assert changed != part, clause
        assert_rejected(check, text[:start] + changed + text[start + len(part):])


def group(text, title):
    """The text under the bold line `title`, up to the next bold line or
    heading."""
    start = re.search(r'^' + re.escape(title) + r'[ \t]*$', text, re.M)
    assert start, 'missing group: ' + title
    rest = text[start.end():]
    end = re.search(r'^(\*\*|#)', rest, re.M)
    return rest[:end.start()] if end else rest


def part_of(text, titles):
    for title in titles:
        if title.startswith('**'):
            text = group(text, title)
        elif title == 'Updating an Existing Export':
            # not `section`: a comment in a code block reads as a heading there
            text = text.split('## ' + title, 1)[1].split('\n## ', 1)[0]
        else:
            text = section(text, title)
    return text


CLAUSES = {
    'displaced-content': ('skills/worldbuilder-character/relationships.md', ('Displaced content',), (
        'Anything you remove is not simply deleted.',
        "Return it with your step's results as a Blueprint note that names the other character.",
        'A worker writes nothing outside its own notes.',
        "The session that dispatched the workers writes the returned items into that character's entry of the cast plan once, after all workers of the batch have returned.",
        "A person with no entry in the cast plan gets none made: the session keeps the note in the item's record and lists it for the human.",
    )),
    'displaced-content-check': ('skills/worldbuilder-character/relationships.md', (), (
        "When writing a relationship entry reveals something true about the other person — a behavioral pattern, a motivation, a likely reaction — that insight is displaced content: return it with your step's results (Displaced content, below).",
        'Treat it as displaced content (below).',
        "Return it with your step's results as a Blueprint note that names the other character.",
    )),
    'batch-worker-steps': ('skills/worldbuilder-character/automated-workflow.md', ('Creative step',), (
        'One worker per character.',
        'Reads ALL files from the Required Reading Set',
        'Reads 2-3 exemplar relationship sections from completed cast members',
        "Reads the reference material, and from the character's own card only what `SKILL.md`, Source isolation, allows while drafting (the Core sections are not read)",
        'Writes entries following `relationships.md` — behavioral engines, not anecdote lists; dual archetypes where the relationship carries competing dynamics; perspective-focus with the card owner as grammatical subject',
        'Runs the self-review from `relationships.md` (perspective focus, archetype distribution, coverage validation)',
        'Edits the character card',
        'Runs the verification pass of `SKILL.md`, Source isolation',
        'Reports: entries written, distribution, uncertainties, displaced content (`relationships.md`, Displaced content) and any count over an archetype limit with a proposed change',
    )),
    'batch-read-for-character': ('skills/worldbuilder-character/automated-workflow.md', ('For the character itself',), (
        '| Character card | Frontmatter and the Relationships section, for what the note already holds.',
        'The Core sections are not read while drafting when reference material exists; the verification pass reads the whole card (`SKILL.md`, Source isolation) |',
    )),
    'isolation-rule': ('skills/worldbuilder-character/SKILL.md', ('Source isolation',), (
        "Do not read the character's existing Core sections.",
        'Isolation binds the drafting of entries.',
        'After the entries are drafted, a verification pass reads the whole card for the Completion Checklist and the evidence readback, and does not rewrite the Core sections.',
    )),
    'isolation-relationships': ('skills/worldbuilder-character/relationships.md', (), (
        "Do not read the character's existing Core sections (Background, Body, Soul) while forming entries.",
    )),
    'isolation-relationships-skill': ('skills/worldbuilder-character/SKILL.md', (), (
        "Do not read the character's existing Core sections while writing relationships.",
    )),
    'writer-readback': ('skills/source-extraction-standard.md', ('The evidence readback',), (
        'After a card is written, the writer re-reads every Background, Soul and Voice / Dialogue entry against the evidence its ledger row cites; an `inferred:` row is read back against the facts and addresses its cell names.',
    )),
    'limit-repairs': ('skills/worldbuilder-character/relationships.md', (), (
        'The writer keeps each relationship as it is and returns the lack of variety to the human as a question, with a proposed change.',
        "A count over a limit (Archetype Distribution, Limits) goes to the human as a question with a proposed change.",
    )),
    'isolation-handover': ('skills/worldbuilder-character/SKILL.md', (), (
        'Run the verification pass, then hand on to the critic.',
    )),
    'isolation-start': ('skills/creative-step.md', ('How a creative step starts',), (
        "Read the whole item: its Specification, its Work section and the entity notes written so far, except as the character skill's Source isolation says.",
    )),
    'batch-second-archetype': ('skills/worldbuilder-character/automated-workflow.md', ('Failure Modes This Workflow Prevents',), (
        '**Missed second archetypes.**',
        "Workers left out a second archetype where a relationship earned one, because the brief didn't include `relationships.md`, which explains that a single relationship can carry more than one archetype and shows when to use them.",
    )),
    'batch-limits': ('skills/worldbuilder-character/automated-workflow.md', ('Creative revision step',), (
        "**Distribution:** count each character's archetypes against the limits in `relationships.md`, Archetype Distribution.",
        'A count over a limit goes to the human as that section says; this step does not repair it.',
    )),
    'intimate-skill': ('skills/worldbuilder-character/SKILL.md', (), (
        "**Intimate Dynamics:** Include the block only when the human asks for it for this character, and record the request in the item's Specification.",
        'Never raise it or ask about it.',
    )),
    'intimate-card': ('skills/worldbuilder-character/card-format.md', (), (
        "Written only when the human asks for it for this character, and the item's Specification records the request.",
        'Never raise it or ask about it.',
    )),
    'intimate-reference': ('skills/worldbuilder-character/intimate.md', (), (
        "Only read this if the item's Specification records that the human asked for Intimate Dynamics for this character.",
        'Otherwise skip this file entirely.*',
        "The block is written only when the human asks for it for that character, in the item's Specification (`card-format.md`, Addon blocks, Intimate Dynamics).",
        'Never raise it or ask about it.',
    )),
    'evidence-readback-check': ('skills/worldbuilder-character/card-format.md', ('Checks', '**Document-level:**'), (
        'Evidence readback, for a note with a coverage ledger (`skills/source-extraction-standard.md`, The evidence readback).',
        'Violation: an entry that says more than the evidence its row cites.',
    )),
    'seeds-hold-setups': ('skills/worldbuilder-character/card-format.md', ('Starting world state',), (
        '**Story sections:** Story Seeds holds the setups for the events and characters that arrive after that point.',
    )),
    'derived-copies': ('skills/source-extraction-standard.md', (), (
        '`Derived copies` names in plain words the places outside the card that reproduce the fact, so a correction visits every copy: for example "the exported appearance text" (from the Body preamble), "the exported role line" (from occupations) and "the exported sprite set descriptions" (from ownership and appearance).',
        'The ledger sits in a world note, so a cell holds no platform field name.',
    )),
    'feeling-exception': ('skills/writing-style.md', ('Style Model',), (
        "An entry may state the character's own feelings about the other person and readings of them.",
        'It still says what the feeling makes the character do, and it never states what the other person thinks or feels.',
    )),
    'feeling-pointer': ('skills/worldbuilder-character/relationships.md', (), (
        "This character's feelings about the other person and interpretations of what they observe are legitimate content, under the condition in `../writing-style.md`, Style Model.",
    )),
    'seed-structure-checks': ('skills/worldbuilder-character/card-format.md', ('Checks', '**Story Seeds entries:**'), (
        'Block form, a short title (this document, Addon blocks — Story Seeds). Violation: a seed with no title.',
        'Block form, a trigger/condition note (same section). Violation: a seed with no trigger or condition.',
        'Block form, 2-4 sentences of scenario prose (same section). Violation: no scenario prose, 1 sentence, or more than 4.',
        'Mark of an invented seed (same section, Invented seeds), read against the `invented` rows of the ledger where the note has one. Violation: a row reads `invented` and the seed has no `*(invented)*` mark, or a marked seed\'s row cites a source.',
    )),
    'seed-section-check': ('skills/worldbuilder-character/card-format.md', ('Checks', '**Document-level:**'), (
        'Story Seeds section and its Introduction entry present (this document, Addon blocks — Story Seeds), both unless `introduction` is waived. Violation: missing section or entry with no recorded waiver.',
    )),
    'introduction-waiver': ('skills/worldbuilder-character/card-format.md', ('Story Seeds',), (
        '**The `introduction` waiver:** under a recorded `introduction` waiver, neither the Introduction entry nor the Story Seeds section is required, and the critic raises neither as missing.',
        'The waiver lets the note pass its check and its review.',
        'It does not reach the export: the export requires an Introduction entry for every character it ships, so a waived character gets its entry before the export.',
    )),
    'introduction-waiver-checklist': ('skills/worldbuilder-character/SKILL.md', ('Completion Checklist',), (
        'Story Seeds section present with its Introduction entry, both unless `introduction` is waived; the waiver does not reach the export (`card-format.md`, Story Seeds; target range there)',
    )),
    'entry-decides': ('skills/worldbuilder-character/card-format.md', ('Story Seeds',), (
        'The Introduction entry decides the first meeting.',
        'An introduction story note is an optional, longer working-out of it (`../worldbuilder-story/note-format.md`) and must agree with the entry.',
        'When the first meeting changes, correct the entry first and the story note after it.',
    )),
    'entry-decides-skill': ('skills/worldbuilder-character/SKILL.md', ('Story Notes',), (
        'It is optional, and the Introduction entry decides the first meeting (`card-format.md`, Story Seeds).',
    )),
    'invented-seeds': ('skills/worldbuilder-character/card-format.md', ('Story Seeds',), (
        '**Invented seeds:** an invented seed is the one claim a writer may make with no source and no answer behind it (`../source-extraction-standard.md`, The gap rule).',
        "Mark it with the working annotation `*(invented)*` after the seed's title.",
        "In a note with a coverage ledger, the seed's row reads `invented` in the Source cell.",
        'Every invented seed goes to the human as one list, as a question to keep or strike each, and the answer comes before the note takes `complete`.',
        'For an entity item, the creative step returns the list and the human answers in the revision step.',
        "For a note written in bulk, the session that dispatched the writer puts the list to the human and applies the answers with the corrections after that item's review of the note.",
        'A struck seed is removed with all its ledger rows; a seed with several claims has several rows.',
        'The ledger numbers entries by position, so renumber the rows of every later seed to the new positions.',
        "When the struck seed is an invented Introduction entry, replace the entry, or have the item's Specification waive `introduction` with a recorded reason, before the note takes `complete`.",
        'After a strike, run the check scripts on the final state, with the replacement or the waiver in place: `check_notes.py` always (with `--waive introduction` where it is waived), and `check_coverage.py` when the note has a coverage ledger.',
        'A replacement Introduction entry is new text.',
        "The critic reads it against this document's Checks, and an existing introduction note is brought into agreement with it, before the note takes `complete`.",
    )),
    'invented-seed-gap': ('skills/source-extraction-standard.md', ('The gap rule',), (
        'The writer never fills a gap from invention, with one exception: a Story Seed may be invented, marked and listed for the human as `worldbuilder-character/card-format.md`, Story Seeds, sets out.',
    )),
    'invented-seed-writer': ('agents/writer.md', (), (
        'When a note needs something your sources do not hold after the steps the brief requires, do not invent it.',
        'The one exception is a Story Seed, which may be invented as `skills/worldbuilder-character/card-format.md`, Addon blocks, Story Seeds, sets out: mark it, and list every invented seed in your return.',
        'Every other claim stays under the rule above.',
    )),
    'invented-seed-bulk': ('skills/creative-step.md', ('Planning world notes written in bulk',), (
        'The session that dispatched the writer puts the invented Story Seeds to the human and applies the answers (`worldbuilder-character/card-format.md`, Story Seeds).',
    )),
    'invented-seed-checklist': ('skills/worldbuilder-character/SKILL.md', ('Completion Checklist',), (
        "Every invented seed marked and listed in the step's return; the answer comes before `complete` (`card-format.md`, Story Seeds)",
    )),
    'invented-seed-hand-on': ('skills/creative-step.md', ('Hand on',), (
        'The creative step ends by returning: the paths of the notes it wrote or changed, any questions, every invented Story Seed as one list (`worldbuilder-character/card-format.md`, Story Seeds), and the spin-off proposals.',
    )),
    'invented-seed-revision': ('skills/creative-step.md', ('Revision step',), (
        "Apply the human's answer on each invented Story Seed, a struck seed included, as `worldbuilder-character/card-format.md`, Story Seeds, sets out.",
    )),
    'invented-mark-at-export': ('skills/worldbuilder-ainime-export/card-assembly.md', (), (
        '2 things are removed from the content: the relationship archetype labels (see Relationships) and the working mark `*(invented)*` after a Story Seeds title, which is removed whole, words and parentheses with it.',
        'No `(invented)` mark in any storyline label: `*(invented)*` is removed whole',
    )),
    'archetype-limits': ('skills/worldbuilder-character/relationships.md', ('Archetype Distribution',), (
        'No archetype more than twice for one character, and Community Thread once.',
        "A count over a limit flags the likeness for the human's decision: return it as a question with a proposed change.",
        'It does not fail the card, and neither the writer nor the session repairs it without that decision.',
        'A likeness the human keeps is recorded in the item with the answer and passes the check from then on.',
    )),
    'archetype-limits-check': ('skills/worldbuilder-character/card-format.md', ('Checks', '**Relationship entries:**'), (
        'Archetype limits (`relationships.md`, Archetype Distribution, Limits).',
        'Violation: a count over a limit with no recorded answer of the human; always `escalate`.',
    )),
    'critic-inputs': ('skills/worldbuilder-review/SKILL.md', ('Inputs',), (
        "**Recorded decisions** (when the item records any) — the waivers that the item's Specification records, with their reasons, and a relationship likeness the human kept (`card-format.md`, Checks, Relationship entries).",
        'They are an input also when source material replaces the interview.',
    )),
    'findings-share-a-repair': ('skills/worldbuilder-review/SKILL.md', ('Phase 4: Write the report',), (
        'Findings on the same text carry the same **Quoted text**, and when each is `auto-fix`, the same **Repair text**, which settles them all.',
        'If one of them is `escalate`, they all are.',
        'A finding that escalates only because another finding on the same text escalates says so in its **Repair text** field (`escalated with finding <n>`) in place of the failed part of the test, and may still offer its repair.',
        'This goes before any "always auto-fix" classification of a format document.',
    )),
    'findings-are-one-replacement': ('skills/creative-step.md', ('Revision step',), (
        'Findings that share both texts are one replacement.',
    )),
    'one-finding-per-rule': ('skills/worldbuilder-review/SKILL.md', ('Phase 2: Review',), (
        'An entry that violates 2 rules gets 2 findings, one per rule, also when one repair would settle both.',
    )),
    'critic-readback': ('skills/worldbuilder-review/SKILL.md', ('Phase 2: Review',), (
        'For a note with a coverage ledger, read each Background, Soul and Voice / Dialogue entry against the evidence its ledger row cites (`../source-extraction-standard.md`, The evidence readback).',
        'The ledger is read as evidence and is not itself reviewed, although it sits in the exempt Design Notes.',
    )),
    'background-positive-check': ('skills/worldbuilder-character/card-format.md', ('Checks', '**Background entries:**'), (
        'Positive statements (`skills/writing-style.md`, Write positive statements and Four Failure Modes).',
        'Violation: either half of the pair says what is not there or does not happen ("not", "never", "without") instead of what is or does.',
    )),
    'concept-body-check': ('skills/worldbuilder-concept/note-format.md', ('Review criteria', 'Checks', '**Lore:**'), (
        'Lore content written (this document, Lore).',
        'Violation: no statement of what is true about the thing.',
    )),
    'event-body-check': ('skills/worldbuilder-event/note-format.md', ('Review criteria', 'Checks', '**What Happens:**'), (
        'Origin stated (this document, What Happens).',
        'Violation: no statement of what the event commemorates or why it exists.',
    )),
    'faction-body-check': ('skills/worldbuilder-faction/note-format.md', ('Review criteria', 'Checks', '**Origin & Structure:**'), (
        'Founding stated (this document, Origin & Structure).',
        'Violation: no account of how the faction came to exist or of its original purpose.',
    )),
    'story-body-check': ('skills/worldbuilder-story/note-format.md', ('Review criteria', 'Checks', '**Situation:**'), (
        'Introduction elements, for an introduction note (this document, Situation).',
        'Each of these is a violation of its own: no where; no when; no statement of who else is present; no circumstances that make it a natural first meeting.',
    )),
    'concept-description': ('skills/worldbuilder-concept/note-format.md', (), (
        '**Description.**',
        '1–2 sentences covering what this piece of world knowledge is and when it matters in scenes.',
        'A description that does not say when the lore activates is incomplete.',
        'Written last (`../../CONTEXT.md`, Properties).',
    )),
    'concept-description-check': ('skills/worldbuilder-concept/note-format.md', ('Review criteria', 'Checks', '**Frontmatter:**'), (
        'Description (this document, Note structure — Frontmatter), unless `concept-description` is waived.',
        'Violation: more than 2 sentences, or it does not say what the knowledge is, or it does not say when it matters in scenes.',
    )),
    'event-description': ('skills/worldbuilder-event/note-format.md', (), (
        '**Description.**',
        '1–2 sentences on what this event does to the community, not what it is.',
        'Written last (`../../CONTEXT.md`, Properties).',
    )),
    'event-description-check': ('skills/worldbuilder-event/note-format.md', ('Review criteria', 'Checks', '**Frontmatter:**'), (
        'Description (this document, Note structure — Frontmatter).',
        'Violation: more than 2 sentences, or it says what the event is and not what it does to the community.',
    )),
    'faction-description': ('skills/worldbuilder-faction/note-format.md', (), (
        '**Description.**',
        '1–2 sentences on what this group is, what it does to scenes and what a player can expect from any member, behavioral rather than descriptive.',
        'A reader who sees only this field knows what to expect when the faction enters a scene.',
        'Written last (`../../CONTEXT.md`, Properties).',
    )),
    'faction-description-check': ('skills/worldbuilder-faction/note-format.md', ('Review criteria', 'Checks', '**Frontmatter:**'), (
        'Description (this document, Note structure — Frontmatter).',
        'Violation: more than 2 sentences, or it describes the faction in the abstract and not what a player meets in scenes.',
    )),
    'location-description': ('skills/worldbuilder-location/note-format.md', (), (
        '**Description.**',
        "1–2 sentences on what this place is, what makes it distinctive and what role it plays in the setting's social and narrative life.",
        'It is not a physical description, which goes in Form & History, and it holds no design rationale and no export recommendation.',
        'Written last (`../../CONTEXT.md`, Properties).',
    )),
    'location-description-check': ('skills/worldbuilder-location/note-format.md', ('Review criteria', 'Checks', '**Frontmatter:**'), (
        'Description (this document, Note structure — Frontmatter).',
        'Violation: more than 2 sentences, a physical description in place of what makes the place distinctive, design rationale or an export recommendation.',
    )),
    'concept-description-pointer': ('skills/worldbuilder-concept/SKILL.md', (), (
        '`note-format.md` is the governing document for the note structure, entry formats, required entries and section-scoped writing rules.',
        '**Description field:** the world navigation summary.',
        'Its rule is in `note-format.md`, Note structure — Frontmatter.',
        'Written per `note-format.md`, Note structure — Frontmatter, or waived in the Specification (waiver: `../creative-step.md`, Required entries and waivers)',
    )),
    'event-description-pointer': ('skills/worldbuilder-event/SKILL.md', (), (
        '`note-format.md` is the governing document for the note structure, entry formats, required entries and section-scoped writing rules.',
        '**Description field:** the world navigation summary.',
        'Its rule is in `note-format.md`, Note structure — Frontmatter.',
        'Written per `note-format.md`, Note structure — Frontmatter',
    )),
    'faction-description-pointer': ('skills/worldbuilder-faction/SKILL.md', (), (
        '`note-format.md` is the governing document for the note structure, entry formats, required entries and section-scoped writing rules.',
        '**Description field:** the world navigation summary.',
        'Its rule is in `note-format.md`, Note structure — Frontmatter.',
        'Written per `note-format.md`, Note structure — Frontmatter',
    )),
    'location-description-pointer': ('skills/worldbuilder-location/SKILL.md', (), (
        '`note-format.md` is the governing document for the note structure, entry formats, required entries and section-scoped writing rules.',
        '**Description field:** the world navigation summary.',
        'Its rule is in `note-format.md`, Note structure — Frontmatter.',
        'Written per `note-format.md`, Note structure — Frontmatter',
    )),
    'concept-description-waiver': ('skills/worldbuilder-concept/SKILL.md', ('Concept Note Lifecycle',), (
        'Verify every note has `aliases` and `description` filled or waived (`layer` is optional)',
    )),
    'layer-optional': ('skills/worldbuilder-concept/note-format.md', (), (
        '**Layer rationale:** for a concept with a `layer`, why it is classified surface, mid or deep, and what would be lost one layer higher or lower.',
        'A concept with no `layer` gets none.',
        '`layer` is optional.',
        'When set, it takes `surface` (freely shareable), `mid` (contextual) or `deep` (revealed late).',
        'The tones below apply to a concept that has a `layer`.',
        'Layer tone, for a concept with a `layer` (this document, Lore — The three-layer structure).',
        'A concept with no `layer` is not judged.',
    )),
    'layer-optional-skill': ('skills/worldbuilder-concept/SKILL.md', (), (
        "`aliases` is complete and `layer` is set when the concept has one; other fields follow the concept entry in the plugin's type roster.",
        'Present with both subsections; narrative purpose stated, and a layer rationale for a concept with a `layer` (`note-format.md`, Design Notes)',
        'For a concept with a `layer`, content written at that layer tone; iceberg split present if the belief/truth gap is narratively live (`note-format.md`, Lore)',
    )),
    'layer-optional-words': ('CONTEXT.md', (), (
        '`layer` (event, concept, text) — the knowledge layer: surface, mid or deep.',
    )),
    'ingestion-review': ('skills/worldbuilder-source-ingestion/SKILL.md', ('Review',), (
        '**Criteria:** The No-Inference Principle and the Reference Document Structure sections of this skill; per-piece provenance (Extraction Guidance) and the Source Absence Notes; and for a character corpus, the source map, the asset inventory and that the sweep is complete (`../source-extraction-standard.md`).',
    )),
    'ingestion-source-links': ('skills/worldbuilder-source-ingestion/SKILL.md', (), (
        'Write each source in the frontmatter `sources` field as a link to its file or web page.',
        'A path that holds a space goes between angle brackets inside the link.',
    )),
    'faction-not-exported': ('skills/worldbuilder-faction/SKILL.md', (), (
        'Faction notes are not exported yet.',
    )),
    'location-export-reach': ('skills/worldbuilder-location/SKILL.md', (), (
        'The export reads a location note for its picture prompts.',
        'Its other text is not exported yet.',
    )),
    'introduction-note-parent': ('skills/worldbuilder-story/note-format.md', ('Note structure',), (
        'It is an optional, longer working-out of the Introduction entry in the character note, which decides the first meeting (`../worldbuilder-character/card-format.md`, Story Seeds).',
        'The note agrees with the entry and is corrected after it.',
        "The parent of an arc is the direction document; the parent of an intention is its arc; the parent of an introduction is the character's own note.",
    )),
    'introduction-note-checks': ('skills/worldbuilder-story/note-format.md', ('Review criteria', 'Checks', '**Frontmatter:**'), (
        "For an introduction the parent is the character's own note, so a link to another character's note is a violation.",
        "Agreement with the Introduction entry, for an introduction note (this document, Note structure — Frontmatter), read against the character's note, given as reference material. Violation: the place, time, people or circumstances of the meeting differ from the entry.",
    )),
    'introduction-note-words': ('CONTEXT.md', (), (
        "`up` (story, text) — the parent note: the direction document for an arc, the arc for an intention, the character's own note for an introduction.",
    )),
    'closure': ('skills/creative-step.md', ('Closure',), (
        'The note is open until it carries a closure tag (`../CONTEXT.md`, Status lifecycle).',
        "Passing the entity skill's self-check makes a note ready for the critic and does not close it.",
        "A note takes `complete` at the end of the revision step, after the critic's report is applied and no escalated finding is open.",
        "A world note written in bulk under a work item's Plan takes it after that item's review of the note and its corrections.",
        'A substantive edit of a note that carries `complete` takes the tag off in the same edit.',
        "The note takes the tag again only after the critic has read the edited note and the corrections are applied with no escalated finding open; on the bulk route, after that item's review of the edited note and its corrections.",
        'An edit is substantive when it changes what an entry or a property says.',
        'A corrected spelling or a repaired link is not.',
        'Until the tag is back, the note is not exported.',
    )),
    'closure-words': ('CONTEXT.md', ('Status lifecycle',), (
        'An entity note takes `complete` after the critic has read it and the corrections are applied, and loses it at a substantive edit (`skills/creative-step.md`, Closure).',
        '`project/foundation.md` and `project/direction.md` take it when the human confirms them.',
    )),
    'character-ready-for-critic': ('skills/worldbuilder-character/SKILL.md', ('Completion Checklist',), (
        'A note that passes every item below is ready for the critic.',
        'It takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'concept-ready-for-critic': ('skills/worldbuilder-concept/SKILL.md', (), (
        'A note that passes every item is ready for the critic and takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'event-ready-for-critic': ('skills/worldbuilder-event/SKILL.md', (), (
        'A note that passes every item is ready for the critic and takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'faction-ready-for-critic': ('skills/worldbuilder-faction/SKILL.md', (), (
        'A note that passes every item is ready for the critic and takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'location-ready-for-critic': ('skills/worldbuilder-location/SKILL.md', (), (
        'A note that passes every item is ready for the critic and takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'story-ready-for-critic': ('skills/worldbuilder-story/SKILL.md', (), (
        'A note that passes every item is ready for the critic and takes `complete` later (`../creative-step.md`, Closure).',
    )),
    'phase-tags': ('skills/worldbuilder-world-foundation/SKILL.md', ('Phase completion criteria',), (
        '**Concept and event notes complete** — all three layers present (surface, mid, deep); background NPC guidelines concept note written; event notes written for all named recurring events; each note is `complete` (`../creative-step.md`, Closure).',
        '**Story notes complete** — opening arc note written (evocative, not scripted); key intention notes written for major story possibilities; each note is `complete` (`../creative-step.md`, Closure).',
        '**Location notes complete** — every named location from the foundation document has a note; each note is `complete` (`../creative-step.md`, Closure).',
        '**Faction notes complete** — every household cluster from the foundation document has a faction note; each note is `complete` (`../creative-step.md`, Closure).',
    )),
    'export-review-criteria': ('skills/worldbuilder-ainime-export/SKILL.md', ('Review',), (
        '**Criteria:** the pre-flight check, the can-this-ever-fire detection, the derived-output check and the two-part audit in `export-procedure.md`.',
    )),
    'export-review-inputs': ('skills/worldbuilder-ainime-export/SKILL.md', ('Review',), (
        "**Reference inputs:** the Wide-phase notes the export was built from; the reference sheets; the audit settings (`config.json`), the current audit reports and `audit/dispositions.json` (`export-procedure.md`, sections 6 and 6a); the Export item's record (recorded omissions, waivers and justifications) and the export report; `../../docs/target-system.md`.",
    )),
    'lore-day': ('skills/worldbuilder-ainime-export/SKILL.md', ('Lorebook Entries',), (
        'A concept with no `layer` gets no `availableFromDay`, so the game may use the entry from the first day.',
        'Name each such concept in the export report, so that a forgotten secret is seen before release.',
    )),
    'lore-day-preflight': ('skills/worldbuilder-ainime-export/export-procedure.md', (), (
        "`availableFromDay` is set per layer on every entry whose concept note has a `layer`, and is at most the world's own limit: three years of calendar length, unless the world's settings file sets another.",
        'An entry from a concept with no `layer` carries none, and the export report names each such concept.',
    )),
    'direction-complete': ('skills/worldbuilder-world-foundation/SKILL.md', ('Phase completion criteria',), (
        "**Direction complete** — `project/direction.md` has the sections the story skill's Ongoing Story Direction names, each present when it applies to the world (romance pacing only when the world weighs in on romance; the hidden layer only when the world has one; quiet scenes always), and the opening arc sketched at a broad level (the story skill's Opening arc sketch).",
        'A brief but complete document beats a detailed stub.',
    )),
    'direction-tagged': ('skills/worldbuilder-world-foundation/SKILL.md', ('Foundation Document',), (
        'When the human confirms the foundation document is complete, set its status tag to `complete`.',
        'Do the same for `project/direction.md`, once `worldbuilder-story` has filled it and the human confirms it.',
    )),
    'arc-sketch': ('skills/worldbuilder-story/SKILL.md', ('Opening arc sketch',), (
        'The direction document holds a broad sketch of the opening arc until the opening arc note is complete.',
        "Both take the situation the player arrives into from the foundation document's Opening Situation, and once the arc note exists, who is involved and what happens in the arc follow it (`../worldbuilder-ainime-export/SKILL.md`, Which copy counts).",
        'The completion action that completes that note removes the sketch from `project/direction.md` and lists the removal among its changes.',
        "That action is the revision step of the entity item, or, for a note written in bulk, the corrections after that item's review of the note (`../creative-step.md`, Closure).",
        'Removing the sketch does not take the `complete` tag off `project/direction.md`: the arc note that replaces the sketch has been reviewed, and the rest of the document is unchanged.',
    )),
    'arc-sketch-hand-on': ('skills/worldbuilder-story/SKILL.md', (), (
        'Completing the opening arc note also changes `project/direction.md` (Opening arc sketch, below).',
    )),
    'arc-sketch-export': ('skills/worldbuilder-ainime-export/SKILL.md', ('Prerequisites',), (
        'Once the opening arc note is `complete`, `project/direction.md` holds no sketch of the opening arc (`../worldbuilder-story/SKILL.md`, Opening arc sketch)',
    )),
    'foundation-outputs-questions': ('skills/worldbuilder-world-foundation/SKILL.md', ('Interview',), (
        "What is the setting's wound?",
        "What is the community's character?",
        "What is the player's connection to this place?",
        "What is the setting's hidden layer?",
        'What is the era?',
        'How many household clusters, and what are they?',
        'Ask for each of these, and record the answers in the Specification:',
        'For each household: where is it, what is its function, its internal tension, its trajectory, its narrative hook, and its named connection to another household, and how are the 2 connected?',
        'Which source games and media inspire the world, and what is drawn from each?',
        'Which films, books, music or anime give the tonal inspirations, and what tone is borrowed from each?',
        'Which 8–12 tropes and themes recur in this world?',
        'Which locations does the world need, 10–14 of them, and what is each for?',
        'What art style should the world have?',
        'What music should the world have?',
        'Does the world take after cozy farm games, so that the archetype lists under Cast Architecture apply, and does it weigh in on romance?',
        'The builder writes Setting Summary, Genre and Tone, Community, World Introduction and Opening Situation from the answers to all the questions.',
    )),
    'event-waits': ('skills/worldbuilder-event/SKILL.md', ('Lifecycle',), (
        'An event may be proposed as a spin-off in any phase; the note is written once `project/direction.md` is `complete`.',
    )),
    'wide-phase-waits': ('skills/worldbuilder-world-foundation/SKILL.md', ('Parallel execution',), (
        'Once the foundation document and the direction document are both `complete`, concept, event, story, location, and faction notes are all independent of each other — any can proceed in any order, in parallel.',
        'The direction document, tagged `complete`, comes before any Wide-phase notes.',
    )),
    'wide-phase-waits-story': ('skills/worldbuilder-story/SKILL.md', ('Overview',), (
        '**Arc, intention, and introduction notes (Wide phase):** Once the direction document is tagged `complete`, this skill creates the story notes that extend it.',
        'That the file exists is not enough, because setup creates it empty.',
    )),
    'archetype-scope': ('skills/worldbuilder-world-foundation/SKILL.md', ('Cast Architecture',), (
        'The other archetypes and the count of characters with hostile content below apply to a world that takes after cozy farm games.',
        'The romance slots and the anti-redundancy check apply when such a world also weighs in on romance.',
        "The definer records in the Foundation item's Specification whether they apply.",
        'Another world may use the lists as prompts when its human asks for them, never as a gate.',
    )),
    'archetype-coverage': ('skills/worldbuilder-world-foundation/SKILL.md', (), (
        'For a world that takes after cozy farm games (Cast Architecture), verify also:',
        'When that world also weighs in on romance: all 6 romance archetype slots filled across gender presentations, with no two romance candidates filling the same slot with the same execution',
        "Non-romance archetypes placed: authority figure, mentor/elder, elderly anchor, child or teen, outcast/philosopher, practitioner, the one who left (or didn't), the secret-carrier",
        '2–3 characters with meaningful negative-track content',
    )),
    'ingestion-pointer-readme': ('README.md', (), (
        'Run `worldbuilder-source-ingestion` first, then the craft skills work from the reference documents it produces.',
    )),
    'ingestion-pointer-foundation': ('skills/worldbuilder-world-foundation/SKILL.md', (), (
        'Run `worldbuilder-source-ingestion` first — each source becomes a reference document with provenance before anything is extracted from it',
    )),
    'ownership-readme': ('README.md', (), (
        'Scraibe owns file management: frontmatter enforcement, status lifecycle, inbox, triage, audit.',
        'Its skills write notes directly, with the frontmatter the roster defines.',
    )),
    'ownership-claude': ('CLAUDE.md', (), (
        'Runs on the scraibe base plugin (hard dependency): scraibe owns file management — frontmatter enforcement, status lifecycle, inbox, triage, audit.',
        'Skills in this plugin write notes directly, with the frontmatter the roster defines.',
    )),
    'ownership-words': ('CONTEXT.md', (), (
        'This plugin defines the worldbuilding types and deliverables for the ainime-games.com world builder platform; scraibe owns all file management — frontmatter enforcement, status lifecycle, inbox, triage, audit.',
        'Skills in this plugin write notes directly, with the frontmatter the roster defines; the generated Templater templates stamp the same frontmatter.',
    )),
    'export-field-names': ('skills/worldbuilder-ainime-export/SKILL.md', ('Overview',), (
        "This skill is the only one in the worldbuilder workflow that writes ainime-games field names into a world's files.",
    )),
    'tag-prerequisite': ('skills/worldbuilder-ainime-export/SKILL.md', ('Prerequisites',), (
        'Every note in `notes/` of a type the Field Map names as a source (character, concept, event, location and story notes) is tagged `complete`',
        'A `complete` tag counts only with a review behind it.',
        "Where the item that wrote or last changed a note holds no critic's report and no review of the note, the critic reads the note first, and the tag counts after the corrections.",
    )),
    'which-copy': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        'Content that states a fact of the world has its home in the note.',
        'A correction goes to the home first and is then carried to `world.json`.',
        'Content that exists only for the platform has its home in `world.json` and is edited there.',
        "A world built from fan settings (`build-from-cards.md`, which says which input holds what) makes that edit in the build's inputs (`authored.json`, `events.json`, `config.json`, the locations file that `build-from-cards.md` names for the world's layout, or `storylines/<game>/<character id>.txt`), never in the built `world.json`, because the next build replaces it.",
        '| Source in the Field Map | Corrected at its home first | Edited in `world.json` |',
        '| `project/foundation.md`: Setting Summary, Genre and Tone, Inspirations, Tonal Inspirations, Key Tropes and Themes, Community, World Introduction, era | All of it: these fields follow the foundation document | Nothing |',
        '| `project/foundation.md`: Opening Situation | The situation the player arrives into; once the opening arc note exists, who is involved and what happens in the arc follow that note (below) | An expansion written only for the platform |',
        '| `project/foundation.md`: art style, expression tier, music reference, weather | The look, the tier, the music and the weather the document states | The prompt wording written from them |',
        '| `project/direction.md` and story arc notes | The story direction and what each life stage says happens | Keys and wording that only the platform needs |',
        '| intention story notes and event notes | What happens, when and to whom, and the calendar summary | Ids, `kind`, `justification`, `hiddenFromPlayer`, and prompt or blurb wording that adds no fact |',
        '| concept notes | The lore, the `keywords` a note states and the `layer` | Ids, derived keywords, `enabled` |',
        '| character notes, with the cast plan | What the card says of the character, and `type` from `project/plan.md` | `role` wording, `startingInfluence`, `color`, `availableFromDay`, picture paths and generation prompts |',
        '| location notes | What the place looks like | Location names, picture paths and final prompts |',
        '| builder-specified fields, and standard 13 in `standards.md` | Nothing: no note states them | All of it, except the daily directive (below) |',
    )),
    'derived-fields': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        '`export_diff.py` derives fields from the foundation and direction documents, and each follows its document.',
        "An `inspirations` or `tonalInspirations` entry ships as plain text: a link ships as its title, without the address, because the player's world cannot open a project note.",
        'The script copies the line as it stands, so replace the link with its title in `world.json` after the field is applied.',
        '3 of those fields can hold both kinds of content.',
    )),
    'protected-opening-arc': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        '| `project/foundation.md`: Opening Situation | The situation the player arrives into; once the opening arc note exists, who is involved and what happens in the arc follow that note (below) | An expansion written only for the platform |',
        '**The opening story arc (`initialStoryArc`).**',
        "The situation the player arrives into follows the foundation document's Opening Situation section.",
        'Once the opening arc note exists, who is involved and what happens in the arc follow that note.',
        'A manual expansion written only for the platform stays in the world file.',
        'Once the field holds an expansion, correct a fact at its home first (the foundation document or the arc note), then in the affected passage of the world file.',
        'Do not apply the field whole from the document, because that overwrites the expansion.',
    )),
    'protected-daily-directive': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        '**The daily directive (`dailyPlannerDirective`).**',
        'It follows the foundation document when that document has a Daily Directive section.',
        'When it has none, the directive is platform-only content and is edited in the world file.',
        "Where the field holds the document's text and an addition made only for the platform, the rule for the opening story arc applies: correct the document first, then the affected passage of the world file, and do not apply the field whole.",
    )),
    'protected-story-direction': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        '**The story direction (`arcManagerGuidance`).**',
        'It follows `project/direction.md`, and at export it also carries the intentions with no concrete trigger day (Story Direction and Triggers), and the home of each is its intention story note.',
        'Correct the direction text in the document and a carried intention in its note, then the affected passage of the world file.',
        'While the field holds a carried intention, do not apply it whole.',
    )),
    'protected-apply-all': ('skills/worldbuilder-ainime-export/SKILL.md', ('Updating an Existing Export',), (
        'While any of these 3 fields holds such an expansion, addition or carried intention, do not run `--apply-all`: it writes every differing field that it would not clear, these among them.',
        'Name the other fields with `--apply`.',
    )),
    'title-links': ('skills/worldbuilder-world-foundation/SKILL.md', ('Sections',), (
        'A title stays plain text.',
        'Add a link only where a note or a web page for it exists.',
    )),
    'story-self-check': ('skills/worldbuilder-story/SKILL.md', (), (
        "State of affairs before player involvement stated; preconditions named for arc and intention notes only; for an introduction note, each of its elements present and agreement with the character's Introduction entry (`note-format.md`, Situation; Note structure — Frontmatter)",
    )),
    'concept-self-check': ('skills/worldbuilder-concept/SKILL.md', (), (
        'The Lore section is written (`note-format.md`, Lore)',
    )),
    'event-self-check': ('skills/worldbuilder-event/SKILL.md', (), (
        'The Origin is written (`note-format.md`, What Happens)',
    )),
}


@pytest.mark.parametrize('rule', CLAUSES)
def test_the_rule_is_stated(rule):
    path, titles, clauses = CLAUSES[rule]
    holds(part_of(read(*path.split('/')), titles), *clauses)


@pytest.mark.parametrize('rule', CLAUSES)
def test_a_removed_or_reversed_rule_is_caught(rule):
    path, titles, clauses = CLAUSES[rule]

    def check_rule(text):
        holds(part_of(text, titles), *clauses)

    text = read(*path.split('/'))
    for clause in clauses:
        assert_reversals_rejected(check_rule, text, clause,
                                  lambda whole: part_of(whole, titles))


# F15: the character phase closes on reviewed notes, whatever its roster

def check_character_phase(skill):
    line = flat(next(line for line in skill.splitlines()
                     if line.startswith('**Character notes complete**')))
    assert re.fullmatch(
        r"\*\*character notes complete\*\* — for each character[^,.;]*, the "
        r"character's note is `complete` \(`\.\./creative-step\.md`, closure\)\.",
        line.strip()), line


def test_the_character_phase_closes_on_reviewed_notes():
    check_character_phase(read('skills', 'worldbuilder-world-foundation',
                               'SKILL.md'))


def test_any_roster_of_the_character_phase_is_accepted():
    check_character_phase(mutate(
        foundation(), 'for each character,', 'for each character in the cast plan,'))


@pytest.mark.parametrize('new, old', [
    ("the character's note is `complete`", "the character's note is drafted"),
    ("the character's note is `complete`", "the character's note is never `complete`"),
    ("the character's note is `complete` (`../creative-step.md`, Closure)",
     "the character's note is `complete`"),
])
def test_a_character_phase_without_the_reviewed_note_is_caught(new, old):
    assert_rejected(check_character_phase, mutate(foundation(), new, old))


# F8: the reversed predicates of the structure and agreement checks

@pytest.mark.parametrize('rule, new, old', [
    ('seed-structure-checks', '2-4 sentences of scenario prose',
     '3-5 sentences of scenario prose'),
    ('seed-structure-checks', 'Block form, a short title', 'Block form, no title'),
    ('introduction-note-checks', 'differ from the entry', 'match the entry'),
])
def test_a_reversed_predicate_of_a_check_is_caught(rule, new, old):
    path, titles, clauses = CLAUSES[rule]
    changed = mutate(read(*path.split('/')), new, old)
    assert_rejected(lambda text: holds(part_of(text, titles), *clauses), changed)


# F9: a check of a group belongs to that group

def test_a_check_moved_to_another_group_is_caught():
    path, titles, clauses = CLAUSES['background-positive-check']
    card = read(*path.split('/'))
    start = card.index('- Positive statements (`skills/writing-style.md`')
    end = card.index('\n\n', start)
    item = card[start:end].split('\n- ')[0]
    moved = mutate(card.replace(item + '\n', '', 1), '**Body preamble:**\n',
                   '**Body preamble:**\n' + item + '\n')
    assert_rejected(lambda text: holds(part_of(text, titles), *clauses), moved)


# -- every statement on a topic ---------------------------------------------

CHARACTER_GLOB = 'skills/worldbuilder-character/*.md'
INSTRUCTIONS = ('skills/**/*.md', 'agents/*.md', 'CONTEXT.md')
EXPORT_SKILL = ('skills/worldbuilder-ainime-export/SKILL.md',
                'skills/worldbuilder-ainime-export/export-procedure.md')

# name: the topic, the files it covers, a statement against the rule
CENSUS = {
    'cast-plan': (
        r'project/plan\.md|cast plan|blueprint note',
        (CHARACTER_GLOB, 'agents/writer.md'),
        'Each worker writes its own Blueprint notes into project/plan.md.'),
    'core-sections': (
        r'isolation|core sections?|(?=.*\b(re-?)?read(s|ing)?\b)'
        r'(?=.*\b(core|background|body|soul|card)\b)',
        (CHARACTER_GLOB, 'skills/creative-step.md'),
        'Read Background, Body and Soul while forming entries.'),
    'evidence-readback': (
        r'read[- ]?back|re-?reads?\b|against the evidence',
        ('skills/source-extraction-standard.md',
         'skills/worldbuilder-review/SKILL.md', CHARACTER_GLOB),
        'The writer never re-reads every Background, Soul and Voice / '
        'Dialogue entry.'),
    'archetype-limits': (
        r'\blimits?\b|variety|\b(chang|repair|fix)\w*\b[^.]*'
        r'\b(relationship|archetype)',
        (CHARACTER_GLOB,),
        'A count over a limit is repaired by the worker.'),
    'field-apply': (
        r'--apply', EXPORT_SKILL, 'Name these 3 fields with `--apply`.'),
    'intimate-request': (
        r'intimate dynamics',
        (CHARACTER_GLOB, 'skills/worldbuilder-world-foundation/SKILL.md',
         'skills/creative-step.md', 'agents/writer.md'),
        'Add Intimate Dynamics when the project plan flags it.'),
    'first-meeting': (
        r'first meeting|introduction entry|introduction (story )?note',
        INSTRUCTIONS,
        'The introduction note decides the first meeting.'),
    'complete-tag': (
        r'`complete`', INSTRUCTIONS,
        'Mark it `complete` when the self-check passes.'),
    'arc-sketch': (
        r'sketch', INSTRUCTIONS,
        'Keep the sketch after the arc note is complete.'),
    'feelings': (
        r'feelings?\b', (CHARACTER_GLOB, 'skills/writing-style.md'),
        "An entry may state the other person's feelings."),
    'description-length': (
        r'\d sentences?\b|description[^.]*\bsentences?\b',
        tuple('skills/worldbuilder-%s/*.md' % name for name in
              ('concept', 'event', 'faction', 'location')),
        'The description runs to 3 sentences.'),
    'concept-layer': (
        r'`layer`',
        ('skills/worldbuilder-concept/*.md', 'CONTEXT.md') + EXPORT_SKILL,
        'Every concept note sets a `layer`.'),
    'export-reach': (
        r'export',
        ('skills/worldbuilder-faction/*.md',
         'skills/worldbuilder-location/*.md'),
        'Export skills derive their output from this note.'),
    'correction-home': (
        r'source of truth|which copy counts|every edit|correction goes',
        ('skills/worldbuilder-ainime-export/*.md',),
        'The world file is the source of truth for every edit.'),
}
# held by `check_character_phase`, which leaves the roster open
HELD_ELSEWHERE = '**character notes complete**'


def census_texts(name):
    paths = []
    for pattern in CENSUS[name][1]:
        found = glob.glob(pattern, root_dir=ROOT, recursive=True)
        assert found, pattern
        paths += [path.replace(os.sep, '/') for path in found]
    return {path: read(*path.split('/')) for path in sorted(set(paths))}


def census_found(name, texts):
    """Each statement of `texts` on the topic, by file."""
    topic = CENSUS[name][0]
    found = {}
    for path, text in texts.items():
        said = [s for s in statements(text) if re.search(topic, s)
                and not s.startswith(HELD_ELSEWHERE)]
        if said:
            found[path] = sorted(said)
    return found


def check_census(name, texts):
    listed = json.loads(read('tests', 'fixtures', 'instruction_census.json'))
    assert census_found(name, texts) == listed[name], name


@pytest.mark.parametrize('name', CENSUS)
def test_every_statement_on_the_topic_is_listed(name):
    check_census(name, census_texts(name))


@pytest.mark.parametrize('name', CENSUS)
def test_an_added_statement_on_the_topic_is_caught(name):
    texts = census_texts(name)
    listed = json.loads(read('tests', 'fixtures', 'instruction_census.json'))
    said = next(iter(listed[name]))
    others = [p for p in texts if p not in listed[name]] or [
        p for p in texts if p != said]
    # in another section of a file that states the topic, and in another file
    for path in [said] + others[:1]:
        changed = dict(texts)
        changed[path] += '\n\n## Later\n\n' + CENSUS[name][2] + '\n'
        assert_rejected(check_census, name, changed)


@pytest.mark.parametrize('name', CENSUS)
def test_a_changed_or_removed_statement_on_the_topic_is_caught(name):
    texts = census_texts(name)
    listed = json.loads(read('tests', 'fixtures', 'instruction_census.json'))
    for path, said in listed[name].items():
        for statement in said:
            pattern = re.compile(
                r'\s+'.join(map(re.escape, statement.split())), re.I)
            assert pattern.search(texts[path]), statement
            for new in ('', 'Never ' + statement):
                changed = dict(texts)
                changed[path] = pattern.sub(lambda m: new, texts[path], count=1)
                assert_rejected(check_census, name, changed)


# -- loaders ----------------------------------------------------------------

def character(name):
    return read('skills', 'worldbuilder-character', name)


def standard():
    return read('skills', 'source-extraction-standard.md')


def style():
    return read('skills', 'writing-style.md')


def skill_text(name):
    return read('skills', 'worldbuilder-' + name, 'SKILL.md')


def note_format(name):
    return read('skills', 'worldbuilder-' + name, 'note-format.md')


def creative():
    return read('skills', 'creative-step.md')


def review():
    return read('skills', 'worldbuilder-review', 'SKILL.md')


def context():
    return read('CONTEXT.md')


def foundation():
    return skill_text('world-foundation')


def export():
    return skill_text('ainime-export')


def card_assembly():
    return read('skills', 'worldbuilder-ainime-export', 'card-assembly.md')


ENTITY_TYPES = ('character', 'concept', 'event', 'faction', 'location',
                'story')


# -- concept layer is optional (01-L118) -----------------------------------

def check_layer_not_required(roster):
    types = json.loads(roster)['types']
    for name in ('concept', 'event'):
        assert not types[name]['fields']['layer'].get('required'), name


def test_the_roster_does_not_require_a_layer():
    check_layer_not_required(read('defaults', 'types.json'))


def test_a_required_layer_in_the_roster_is_caught():
    data = json.loads(read('defaults', 'types.json'))
    data['types']['concept']['fields']['layer']['required'] = True
    assert_rejected(check_layer_not_required, json.dumps(data))


def accepted_waivers(tree):
    """The `WAIVER_TYPE` mapping of a parsed script."""
    return next(
        ast.literal_eval(node.value) for node in tree.body
        if isinstance(node, ast.Assign)
        and node.targets[0].id == 'WAIVER_TYPE')


def check_waiver_names(script):
    """The waiver names the script's own description lists are the ones it
    accepts, and none waives the optional layer."""
    tree = ast.parse(script)
    accepted = accepted_waivers(tree)
    sentence = re.search(r'checks that can be waived are (.*?)\.',
                         flat(ast.get_docstring(tree))).group(1)
    assert set(re.findall(r'`([\w-]+)`', sentence)) == set(accepted)
    assert 'concept-layer' not in accepted


def test_the_script_describes_the_waivers_it_accepts():
    check_waiver_names(read('scripts', 'check_notes.py'))


def test_a_returned_layer_waiver_is_caught():
    script = read('scripts', 'check_notes.py')
    assert_rejected(check_waiver_names, mutate(
        script, "'concept-aliases': 'concept',",
        "'concept-layer': 'concept', 'concept-aliases': 'concept',"))
    assert_rejected(check_waiver_names, mutate(
        script, '`concept-aliases` and', '`concept-layer`, `concept-aliases` and'))


def check_creative_waivers(step, script):
    """The creative step's waivers are the script's (01-L118)."""
    named = re.search(r'checks that the note\'s work item waives in its '
                      r'specification: (.*?)\.', flat(step)).group(1)
    accepted = accepted_waivers(ast.parse(script))
    assert set(re.findall(r'`([\w-]+)`', named)) == set(accepted)


def test_the_creative_step_names_the_waivers_the_script_accepts():
    check_creative_waivers(creative(), read('scripts', 'check_notes.py'))


def test_a_retired_waiver_in_the_creative_step_is_caught():
    assert_rejected(check_creative_waivers, mutate(
        creative(), '`concept-aliases`', '`concept-layer`, `concept-aliases`'),
        read('scripts', 'check_notes.py'))


def check_no_required_layer(fmt, skill, words):
    """Layer rules apply only where a layer exists."""
    for text in (fmt, skill, words):
        low = flat(text)
        assert 'required on a concept' not in low
        assert '`layer`, `aliases`' not in low
        assert '`layer` set and' not in low
    for line in (fmt + '\n' + skill).splitlines():
        low = line.lower()
        if 'layer rationale' in low or 'layer tone' in low:
            assert re.search(r'(has|with) (a |no )?`layer`', low), line


def layer_texts():
    return [note_format('concept'), skill_text('concept'), context()]


def test_no_instruction_requires_a_layer():
    check_no_required_layer(*layer_texts())


def test_a_required_layer_in_the_instructions_is_caught():
    fmt, skill, words = layer_texts()
    assert_rejected(check_no_required_layer, fmt, skill,
                    words + '\nRequired on a concept.\n')
    assert_rejected(check_no_required_layer,
                    fmt + '\n- **Layer rationale:** why.\n', skill, words)
    assert_rejected(check_no_required_layer, fmt,
                    skill + '\n- [ ] Correct layer tone\n', words)


# -- character instructions -------------------------------------------------

CHARACTER_FILES = ('SKILL.md', 'card-format.md', 'relationships.md',
                   'automated-workflow.md', 'intimate.md')


# 01-L93: displaced content is returned, never written into the cast plan

def check_no_cast_plan_write(*texts):
    write = re.compile(
        r'(goes into|logged?|log it)\b[^.]*\b(blueprint note|cast plan)')
    for text in texts:
        assert not write.search(flat(text))


def check_workers_never_touch_the_plan(batch):
    """No worker step of a batch names the cast plan or its file."""
    steps = flat(section(batch, 'Creative step'))
    assert 'project/plan.md' not in steps
    assert 'cast plan' not in steps


def test_no_worker_writes_into_the_cast_plan():
    check_no_cast_plan_write(*map(character, CHARACTER_FILES))
    check_workers_never_touch_the_plan(character('automated-workflow.md'))


def test_a_worker_write_into_the_cast_plan_is_caught():
    assert_rejected(check_no_cast_plan_write, character('relationships.md') + (
        '\nDisplaced content should be logged as a Blueprint note in the '
        'cast plan.\n'))
    batch = character('automated-workflow.md')
    for new in ('Edits the character card and writes its own Blueprint notes '
                'into project/plan.md',
                'Edits the character card\n7. Adds its notes to the cast plan'):
        assert_rejected(check_workers_never_touch_the_plan,
                        mutate(batch, 'Edits the character card', new))


# 01-L94: batch mode reads what source isolation allows

def check_batch_isolation(batch):
    text = flat(batch)
    assert 'existing content (background, body, soul)' not in text
    assert "reads the character's own card and" not in text


def test_batch_mode_follows_source_isolation():
    check_batch_isolation(character('automated-workflow.md'))


def test_a_batch_read_of_the_core_sections_is_caught():
    assert_rejected(check_batch_isolation, mutate(
        character('automated-workflow.md'), '| Character card |',
        '| Character card | Existing content (Background, Body, Soul) |\n|'))


def check_verification_order(batch):
    """The verification pass runs after the edit and before the report."""
    steps = [flat(line) for line in
             section(batch, 'Creative step').splitlines()
             if re.match(r'\d+\. ', line)]
    order = [next(i for i, step in enumerate(steps) if part in step)
             for part in ('edits the character card',
                          'runs the verification pass', 'reports:')]
    assert order == sorted(order), order


def test_the_verification_pass_stands_between_edit_and_report():
    check_verification_order(character('automated-workflow.md'))


def test_a_verification_pass_out_of_order_is_caught():
    batch = character('automated-workflow.md')
    lines = batch.split('\n')
    at = {part: next(i for i, line in enumerate(lines) if part in line)
          for part in ('. Edits the character card',
                       '. Runs the verification pass', '. Reports:')}
    for other in ('. Edits the character card', '. Reports:'):
        swapped = list(lines)
        a, b = at['. Runs the verification pass'], at[other]
        swapped[a], swapped[b] = lines[b], lines[a]
        assert_rejected(check_verification_order, '\n'.join(swapped))


# 01-L95: the failure is a missed second archetype

def check_second_archetype(batch):
    failures = flat(section(batch, 'Failure Modes This Workflow Prevents'))
    assert 'one archetype per entry' not in failures
    assert 'no dual archetypes' not in failures


def test_one_archetype_per_entry_is_no_failure():
    check_second_archetype(character('automated-workflow.md'))


def test_one_archetype_per_entry_as_a_failure_is_caught():
    assert_rejected(check_second_archetype, mutate(
        character('automated-workflow.md'), 'Missed second archetypes.',
        'No dual archetypes.'))


# 01-L96: intimate dynamics only on the human's request

def check_no_intimate_flag(*texts):
    for text in texts:
        low = flat(text)
        assert 'project-plan flag' not in low
        assert 'project planning' not in low
        assert 'intimate dynamics: yes' not in low


def intimate_texts():
    return [character(n) for n in
            ('SKILL.md', 'intimate.md', 'card-format.md')]


def test_intimate_dynamics_has_no_flag():
    check_no_intimate_flag(*intimate_texts())


def test_a_returned_intimate_flag_is_caught():
    skill, reference, card = intimate_texts()
    assert_rejected(check_no_intimate_flag,
                    skill + '\nCheck the project-plan flag.', reference, card)
    assert_rejected(check_no_intimate_flag, skill, reference,
                    card + '\nThe user decides at project planning.\n')


def check_no_intimate_question(skill):
    assert 'intimate' not in flat(skill)


def test_the_foundation_asks_no_intimate_question():
    check_no_intimate_question(foundation())


def test_a_returned_scope_question_is_caught():
    assert_rejected(check_no_intimate_question,
                    foundation() + '\n### Intimate-dynamics scope\n')


# 01-L97, 01-L98: the card format's own examples follow its rules

def examples(card, heading):
    block = section(card, heading).split('**Example entries:**', 1)[1]
    found = re.findall(r'^- (.+)$', block.split('\n###')[0], re.M)
    assert found, heading
    return found


def check_body_examples(card):
    for entry in examples(card, 'Body'):
        assert len(re.findall(r'[.!?](\s|$)', entry)) == 1, entry
        assert not re.search(r'\b(confident|doubts|feels|afraid|nervous|angry)\b',
                             entry, re.I), entry


def check_background_examples(card):
    for entry in examples(card, 'Background'):
        assert not re.search(r'\b(not|never|without|lacks|no)\b', entry,
                             re.I), entry
        result = entry.split('\u2192')[1]
        assert not re.search(r'\b(only|keeps|stays|stayed|avoids|refuses|always'
                             r'|usually|often|whenever)\b', result, re.I), entry


def test_every_body_example_is_one_sentence():
    check_body_examples(character('card-format.md'))


def test_a_two_sentence_body_example_is_caught():
    assert_rejected(check_body_examples, mutate(
        character('card-format.md'), 'finds a wall or corner and',
        'finds a wall or corner. She'))


def test_an_internal_state_in_a_body_example_is_caught():
    assert_rejected(check_body_examples, mutate(
        character('card-format.md'), 'when he explains his trade',
        'when he is confident'))


def test_background_examples_have_no_negative_construction():
    check_background_examples(character('card-format.md'))


def test_a_negative_background_example_is_caught():
    assert_rejected(check_background_examples, mutate(
        character('card-format.md'), 'was the day she left',
        'was never made'))


def test_a_behavioral_background_result_is_caught():
    for new, old in (
            ('was the day she left', 'is why she keeps away'),
            ("holds a scribe's licence and reads legal documents in 2 languages",
             'writes legal documents only for friends')):
        assert_rejected(check_background_examples,
                        mutate(character('card-format.md'), new, old))


# 01-L99: Story Seeds hold setups

def check_no_outcomes_in_seeds(card):
    assert 'outcomes' not in flat(section(card, 'Starting world state'))


def test_story_seeds_hold_no_outcomes():
    check_no_outcomes_in_seeds(character('card-format.md'))


def test_seeds_holding_outcomes_is_caught():
    assert_rejected(check_no_outcomes_in_seeds, mutate(
        character('card-format.md'), 'holds the setups for the events',
        'holds the events, outcomes'))


# 01-L100: no approved example uses a listed phrase

# a bullet of the checklist that says when its phrase counts
BY_CONTEXT = re.compile(r'\((when|in the) ')
# the interpretive pattern: the verb and `as`, anywhere in one sentence; an
# `as` that a subject and a verb follow says when, not what the thing is read as
INTERPRETIVE = re.compile(
    r'\b(reads?|frames?|positions?)\b[^.!?]*?\bas\b'
    r'(?!\s+(?:he|she|they|it|(?-i:[A-Z]\w+))\s+\w+)', re.I)


def slop_patterns(checklist):
    """The interpretive pattern, and one pattern for each other quoted phrase
    of the checklist's bullet lines. A phrase without a placeholder is matched
    word for word; a bracketed placeholder stands for any words of one
    sentence. A phrase that the checklist qualifies by context ("she carries
    [X]" when X is abstract, "register" in the communication sense) is not
    matched: a script cannot judge it. The advice lines that start with
    "Fix:" list replacements and are no bullet. The examples that a qualified
    bullet quotes are matched word for word."""
    found = [INTERPRETIVE]
    for line in checklist.splitlines():
        if not line.startswith('- '):
            continue
        context = BY_CONTEXT.search(line)
        if context:
            # the examples the bullet quotes as banned, word for word
            found += [re.compile(r'(?<![\w])' + re.escape(e.rstrip(',')) +
                                 r'(?![\w])', re.I)
                      for e in re.findall(r'"([^"]+)"', line[context.start():])]
            continue
        for phrase in re.findall(r'"([^"]+)"', line):
            if INTERPRETIVE.search(phrase.replace('[X]', 'x')):
                continue
            parts = re.split(r'(\[[^\]]*\])', phrase.rstrip(','))
            found.append(re.compile(r'(?<![\w])' + ''.join(
                r'[^.!?]+?' if part.startswith('[') else
                re.escape(part) for part in parts) + r'(?![\w])', re.I))
    assert len(found) > 35
    return found


def approved_examples(guide, card):
    found = re.findall(r'"([^"]+)" is perspective', guide)
    found += re.findall(r'^```\n(.*?)^```', guide, re.M | re.S)
    for heading in ('Background', 'Body', 'Soul'):
        found += examples(card, heading)
    assert len(found) > 8
    return found


def check_examples_without_slop(guide, card):
    patterns = slop_patterns(read('docs', 'slop-phrases.md'))
    for text in approved_examples(guide, card):
        for pattern in patterns:
            assert not pattern.search(' '.join(text.split())), (
                pattern.pattern, text)


def with_sentence(sentence):
    """The guide with `sentence` added to an approved example."""
    return mutate(character('relationships.md'), 'She takes his visits',
                  sentence + ' She takes his visits')


def test_approved_examples_use_no_listed_phrase():
    assert '"reads [X] as"' in read('docs', 'slop-phrases.md')
    check_examples_without_slop(character('relationships.md'),
                                character('card-format.md'))


@pytest.mark.parametrize('sentence', [
    'She carries grief.', 'She has no language for it.', 'There is something cold about him.',
    'The dock serves as her home.',
    'She reads his weekly visits to her shop as threats.',
    'He frames every late payment from the ferry landing as theft.',
    'She has never named what she owes the family of her late father to '
    'herself.'])
def test_a_listed_phrase_in_an_example_is_caught(sentence):
    assert_rejected(check_examples_without_slop, with_sentence(sentence),
                    character('card-format.md'))


@pytest.mark.parametrize('sentence', [
    'She carries a rope.', 'She reads the ledger. She sits as he talks.',
    'She reads the ledger aloud as he rows.'])
def test_a_plain_action_is_accepted(sentence):
    check_examples_without_slop(with_sentence(sentence),
                                character('card-format.md'))


# 01-L101: the template points at the appearance preamble

def check_preamble_pointer(template):
    body = section(template, 'Body')
    assert re.search(r'^_Appearance preamble.*card-format\.md.*_\n\n-',
                     body, re.M)


def test_the_template_names_the_appearance_preamble():
    check_preamble_pointer(read('defaults', 'templates', 'character.md'))


def test_a_template_without_the_preamble_pointer_is_caught():
    assert_rejected(check_preamble_pointer, mutate(
        read('defaults', 'templates', 'character.md'),
        '_Appearance preamble', '_Entries'))


def test_the_readback_that_the_checks_cite_exists():
    section(standard(), 'The evidence readback')


# 01-L108, 01-L807: the Story Seeds checks are not optional, and the waiver
# reaches as far in the script as in the instructions

def check_seed_checks_apply(card):
    checks = flat(section(card, 'Checks'))
    assert '(when included):**' not in checks.split('**story seeds', 1)[1]
    assert 'story seeds entries (when included)' not in checks


def test_the_story_seeds_checks_always_apply():
    check_seed_checks_apply(character('card-format.md'))


def test_optional_story_seeds_checks_are_caught():
    assert_rejected(check_seed_checks_apply, mutate(
        character('card-format.md'), '**Story Seeds entries:**',
        '**Story Seeds entries (when included):**'))


def test_the_script_waiver_covers_the_section_and_the_entry(tmp_path):
    note = tmp_path / 'Ada.md'
    note.write_text(
        '---\ntype: character\n---\n\n## Background\n\n- a\n\n## Body\n\n'
        '- b\n\n## Soul\n\n- c\n', encoding='utf-8')
    command = [sys.executable, os.path.join(ROOT, 'scripts', 'check_notes.py'),
               '--world-root', str(tmp_path), str(note)]
    plain = subprocess.run(command, capture_output=True, text=True)
    assert 'section Story Seeds is missing' in plain.stdout
    waived = subprocess.run(command + ['--waive', 'introduction'],
                            capture_output=True, text=True)
    assert waived.returncode == 0, waived.stdout


# 01-L751: the old section name is gone

def shipped_texts():
    for folder in ('skills', 'docs'):
        for base, _, names in os.walk(os.path.join(ROOT, folder)):
            for name in names:
                if name.endswith(('.md', '.json')):
                    yield read(base, name)


def check_no_story_beats(*texts):
    for text in texts:
        assert not re.search(r'Story\s+Beats?\b', text)


def test_the_old_section_name_is_gone():
    check_no_story_beats(*shipped_texts())


def test_the_old_section_name_is_caught():
    assert_rejected(check_no_story_beats, 'A Story\nBeat can reference it.')


# 01-L757: the ledger's Derived copies column takes plain words

def check_derived_copies(rules):
    bullet = next(line for line in rules.splitlines()
                  if line.startswith('- `Derived copies`'))
    for name in ('`appearance`', '`role`', 'spriteSets'):
        assert name not in bullet, name


def test_derived_copies_name_no_field():
    check_derived_copies(standard())


def test_a_field_name_as_a_derived_copy_is_caught():
    assert_rejected(check_derived_copies, mutate(
        standard(), '"the exported role line"', '`role`'))


# 01-L758: relationship entries may state the character's own feelings

def check_no_bare_feeling(rules, guide):
    assert 'the one exception' not in flat(section(rules, 'Style Model'))
    bare = 'she trusts jonas more than she admits, and resents that she does.'
    for text in (rules, guide):
        assert bare not in flat(text)


def test_no_example_states_a_feeling_alone():
    check_no_bare_feeling(style(), character('relationships.md'))


def test_a_feeling_with_no_behavior_as_right_is_caught():
    assert_rejected(check_no_bare_feeling, mutate(
        style(), ', resents that she does, and checks his work herself before '
        'she relies on it.', ', and resents that she does.'),
        character('relationships.md'))


def test_an_exception_called_the_only_one_is_caught():
    assert_rejected(check_no_bare_feeling, mutate(
        style(), '**Relationship entries.**',
        '**Relationship entries are the one exception.**'),
        character('relationships.md'))


# 01-L760: the archetype limits go to the human

def check_no_repair_of_limits(guide, batch):
    for text in (guide, batch):
        low = flat(text)
        assert 'fix any that does' not in low
        assert 'change what one of them is' not in low
        assert 'changing the relationship so' not in low
    assert 'more than 2x' not in flat(batch)


def test_no_step_repairs_a_count_over_a_limit():
    check_no_repair_of_limits(character('relationships.md'),
                              character('automated-workflow.md'))


def test_a_repair_of_an_archetype_limit_is_caught():
    assert_rejected(check_no_repair_of_limits, character('relationships.md') + (
        '\nNo archetype may appear more than twice, fix any that does.\n'),
        character('automated-workflow.md'))


# R3.F35: the whole strike policy stands in the card format alone

def check_callers_cite_the_seed_policy(step, writer):
    for text in (flat(section(step, 'Hand on')),
                 flat(section(step, 'Revision step')),
                 flat(writer.split('The one exception is', 1)[1])):
        for part in ('keep or strike', 'ledger and the scripts',
                     'takes `complete`. every other'):
            assert part not in text, part
        assert 'card-format.md`' in text


def test_the_callers_cite_the_seed_policy():
    check_callers_cite_the_seed_policy(creative(), read('agents', 'writer.md'))


def test_a_caller_that_restates_the_seed_policy_is_caught():
    writer = read('agents', 'writer.md')
    assert_rejected(check_callers_cite_the_seed_policy, mutate(
        creative(), 'as one list (', 'as one list to keep or strike each ('),
        writer)
    assert_rejected(check_callers_cite_the_seed_policy, mutate(
        creative(), 'a struck seed included,',
        'and follow up the ledger and the scripts,'), writer)


# R3.F3: the checklist does not wait for the answer on an invented seed

def check_checklist_does_not_wait(skill):
    assert 'marked, listed for the human and answered' not in flat(
        section(skill, 'Completion Checklist'))


def test_the_checklist_does_not_ask_for_the_answer():
    check_checklist_does_not_wait(character('SKILL.md'))


def test_a_checklist_that_asks_for_the_answer_is_caught():
    assert_rejected(check_checklist_does_not_wait, mutate(
        character('SKILL.md'), "marked and listed in the step's return",
        'marked, listed for the human and answered'))


# R3.F13: the export removes the working mark whole

def check_no_single_removal(assembly):
    assert 'the one removal of content' not in flat(assembly)


def test_the_export_names_both_removals():
    check_no_single_removal(card_assembly())


def test_an_export_with_one_removal_is_caught():
    assert_rejected(check_no_single_removal,
                    card_assembly() + '\nThe one removal of content is it.\n')


# -- the other note types, the critic and the completion tag ---------------

# R3.F14, 01-L110: each description rule lives in its format document

def check_no_description_rule_in_the_skill(skill):
    line = next(line for line in skill.splitlines()
                if line.startswith('**Description field:**'))
    assert 'sentences' not in line


DESCRIBED = ('concept', 'event', 'faction', 'location')


def test_no_skill_restates_a_description_rule():
    for name in DESCRIBED:
        check_no_description_rule_in_the_skill(skill_text(name))
    assert 'one-line summary' not in flat(context())


def test_a_description_rule_left_in_a_skill_is_caught():
    for name in DESCRIBED:
        assert_rejected(check_no_description_rule_in_the_skill, mutate(
            skill_text(name), '**Description field:**',
            '**Description field:** 1–2 sentences,'))


# R3.F32: the description examples follow the no-em-dash rule

def check_description_examples(*formats):
    found = [example for fmt in formats
             for example in re.findall(r'^\*\*Description\.\*\*.*?Example: "([^"]*)"',
                                       fmt, re.M)]
    assert found
    for example in found:
        assert '\u2014' not in example, example


def test_no_description_example_holds_an_em_dash():
    check_description_examples(*map(note_format, DESCRIBED))


def test_an_em_dash_in_a_description_example_is_caught():
    assert_rejected(check_description_examples, mutate(
        note_format('event'), 'distances. Introductions',
        'distances \u2014 introductions'))


# 01-L764: a source is a link

def check_source_links(skill):
    block = skill.split('```yaml', 1)[1].split('```', 1)[0]
    entry = block.split('sources:', 1)[1].strip().splitlines()[0]
    assert re.match(r'- "\[[^\]]+\]\(<?[^)]+>?\)"$', entry), entry


def test_ingestion_writes_sources_as_links():
    check_source_links(skill_text('source-ingestion'))


def test_a_bare_source_path_is_caught():
    skill = skill_text('source-ingestion')
    start = skill.index('  - "[')
    end = skill.index('\n', start)
    assert_rejected(check_source_links,
                    skill[:start] + '  - <source path>' + skill[end:])


# 01-L117: no skill promises an export the field map lacks

def check_no_promised_export(faction, location, export):
    assert 'faction notes in `notes/`' not in flat(export)
    for text in (faction, location):
        assert 'export skills derive' not in flat(text)


def export_texts():
    return [skill_text('faction'), skill_text('location'),
            skill_text('ainime-export')]


def test_no_skill_promises_a_missing_export_step():
    check_no_promised_export(*export_texts())


def test_a_promised_faction_export_is_caught():
    faction, location, export_skill = export_texts()
    assert_rejected(check_no_promised_export, faction + (
        '\nExport skills derive their output from this note.\n'),
        location, export_skill)


# 01-L107: the critic reads back what the writer reads back

def readback_sections(text):
    found = re.search(r'(?:every|each) (background[^.]*?) entr(?:y|ies) against',
                      flat(text))
    assert found, 'no readback'
    return set(re.split(r', | and ', found.group(1)))


def check_critic_readback(critic, rules):
    assert readback_sections(section(critic, 'Phase 2: Review')) == (
        readback_sections(section(rules, 'The evidence readback')))


def test_the_critic_reads_back_the_same_sections():
    check_critic_readback(review(), standard())


def test_a_narrower_critic_readback_is_caught():
    assert_rejected(check_critic_readback, mutate(
        review(), 'Background, Soul and Voice / Dialogue',
        'Background and Soul'), standard())


# 01-L122, 01-L761: no document sets the completion tag at the self-check

def check_no_tag_at_self_check(*texts):
    early = re.compile(r'(mark (it|the note) `complete`|takes `complete`)'
                       r' when [^.]*self-check')
    for text in texts:
        assert not early.search(flat(text))


def test_no_document_sets_the_tag_at_the_self_check():
    check_no_tag_at_self_check(creative(), context(),
                               *map(skill_text, ENTITY_TYPES))


def test_a_tag_at_the_self_check_is_caught():
    assert_rejected(check_no_tag_at_self_check, creative() + (
        '\nMark it `complete` when the entity skill\'s self-check passes.\n'))


def check_phases_name_no_self_check(skill):
    for line in section(skill, 'Phase completion criteria').splitlines():
        if 'notes complete**' in line:
            assert 'self-check' not in line, line


def test_no_phase_closes_on_the_self_check():
    check_phases_name_no_self_check(foundation())


def test_a_phase_closed_on_the_self_check_is_caught():
    assert_rejected(check_phases_name_no_self_check, mutate(
        foundation(), 'is `complete` (`../creative-step.md`, Closure)',
        'passes the self-check'))


# -- foundation, direction, export text and repository documents ------------

# 01-L118: a concept with no layer gets no day (export half)

def check_no_required_layer_at_export(skill):
    assert '`layer` set' not in flat(skill)


def test_the_export_requires_no_layer():
    check_no_required_layer_at_export(export())


def test_a_required_layer_at_export_is_caught():
    assert_rejected(check_no_required_layer_at_export,
                    export() + '\nConcept notes written with `layer` set\n')


# 01-L121: every section a skill calls required is in the direction structure

def check_direction_structure(story):
    structure = section(story, 'Ongoing Story Direction')
    for title in ('Quiet scenes', 'Opening arc sketch'):
        section(structure, title)


def test_the_direction_structure_holds_every_required_section():
    check_direction_structure(skill_text('story'))


def test_a_direction_structure_without_quiet_scenes_is_caught():
    assert_rejected(check_direction_structure, mutate(
        skill_text('story'), '### Quiet scenes', '### Loud scenes'))


# 01-L124: every output "Foundation complete" asks for has a question

# each item of the entry, and the parts of the Interview that supply it
WRITTEN_FROM_ANSWERS = ('the builder writes setting summary, genre and tone, '
                        'community, world introduction and opening situation')
FOUNDATION_OUTPUTS = {
    'six foundational questions': ('the six foundational questions',),
    'setting summary': (WRITTEN_FROM_ANSWERS,),
    'genre': (WRITTEN_FROM_ANSWERS,),
    'inspirations and tonal': ('which source games and media',
                               'give the tonal inspirations'),
    'tropes': ('tropes and themes recur',),
    'community': (WRITTEN_FROM_ANSWERS,),
    'world introduction': (WRITTEN_FROM_ANSWERS,),
    'opening situation': (WRITTEN_FROM_ANSWERS,),
    'locations list': ('which locations',),
    'art style': ('what art style',),
    'musical theme': ('what music',),
    'household clusters': ('how many household clusters',),
    'named connection': ('its named connection to another household',),
}


def check_every_output_is_asked(skill):
    entry = next(line for line in skill.splitlines()
                 if line.startswith('**Foundation complete**'))
    asked = flat(section(skill, 'Interview'))
    for item in entry.split(':', 1)[1].split(';'):
        keys = [k for k in FOUNDATION_OUTPUTS if k in item.lower()]
        assert keys, 'no question for: ' + item
        for key in keys:
            for question in FOUNDATION_OUTPUTS[key]:
                assert question in asked, question


def test_every_foundation_output_is_asked():
    check_every_output_is_asked(foundation())


def test_an_output_with_no_question_is_caught():
    assert_rejected(check_every_output_is_asked, mutate(
        foundation(), '; musical theme;', '; musical theme; a world map;'))


# F15: each foundational question is asked about its own subject

def check_six_subjects(skill):
    asked = section(skill, 'The Six Foundational Questions')
    headings = flat(' '.join(re.findall(r'^#### \d\. (.+)$', asked, re.M)))
    for subject in ('wound', "community's character", "player's connection",
                    'hidden layer', 'the era', 'household clusters'):
        assert subject in headings, subject


def test_each_foundational_question_has_its_subject():
    check_six_subjects(foundation())


def test_a_foundational_question_on_another_subject_is_caught():
    assert_rejected(check_six_subjects, mutate(
        foundation(), 'What is the era?', 'What is the population?'))


# 01-L125: the Wide phase waits for a complete direction document

def check_no_early_start(event, skill, story):
    assert 'written at any phase' not in flat(section(event, 'Lifecycle'))
    assert 'once the foundation document is `complete`, concept' not in flat(
        section(skill, 'Parallel execution'))
    assert 'once the direction document exists' not in flat(
        section(story, 'Overview'))


def test_no_note_starts_before_the_direction_document():
    check_no_early_start(skill_text('event'), foundation(),
                         skill_text('story'))


def test_a_note_at_any_phase_is_caught():
    assert_rejected(check_no_early_start, mutate(
        skill_text('event'), 'An event may be proposed',
        'Event notes can be written at any phase. An event may be proposed'),
        foundation(), skill_text('story'))


# 01-L126: the archetype lists apply to worlds like cozy farm games

def check_archetype_lists_are_conditional(skill):
    cover = skill.split('Coverage check before', 1)[1].split('\n###', 1)[0]
    always, conditional = cover.split('takes after cozy farm games', 1)
    for part in ('romance archetype slots', 'Non-romance archetypes',
                 'negative-track'):
        assert part in conditional and part not in always, part


def test_the_archetype_lists_are_not_universal():
    check_archetype_lists_are_conditional(foundation())


def test_a_universal_archetype_gate_is_caught():
    assert_rejected(check_archetype_lists_are_conditional, mutate(
        foundation(), 'Every household has at least one character assigned',
        'All 6 romance archetype slots filled'))


# 01-L750: the trial method file is tracked, the results are not

def check_method_file_tracked(ignore, method):
    lines = ignore.split()
    assert 'trials/' not in lines
    assert lines.index('trials/*') < lines.index('!trials/METHODOLOGY.md')
    assert '.claude/research' not in method


def test_the_method_file_is_tracked():
    check_method_file_tracked(read('.gitignore'),
                              read('trials', 'METHODOLOGY.md'))


def test_an_ignored_method_file_is_caught():
    assert_rejected(check_method_file_tracked, mutate(
        read('.gitignore'), 'trials/*', 'trials/'),
        read('trials', 'METHODOLOGY.md'))


# 01-L753, 01-L754: the plugin's own ingestion skill, and who writes files

def check_no_old_pointer(readme, skill):
    for text in (readme, skill):
        assert 'run `scraibe:ingest`' not in flat(text)


def test_sources_go_to_the_plugins_ingestion_skill():
    check_no_old_pointer(read('README.md'), foundation())


def test_a_pointer_to_the_general_ingest_is_caught():
    assert_rejected(check_no_old_pointer, mutate(
        read('README.md'), 'Run `worldbuilder-source-ingestion` first',
        'Run `scraibe:ingest` first'), foundation())


def check_ownership(*texts):
    for text in texts:
        low = flat(text)
        assert 'document creation, frontmatter' not in low
        assert 'scraibe owns file management.' not in low


def test_file_ownership_is_stated_one_way():
    check_ownership(read('README.md'), read('CLAUDE.md'), context())


def test_scraibe_creating_the_documents_is_caught():
    assert_rejected(check_ownership, read('README.md') + (
        '\nScraibe owns file management — document creation, frontmatter '
        'enforcement.\n'), read('CLAUDE.md'), context())


# 01-L757: only the export writes field names into a world's files

def check_no_sole_knowledge(skill):
    assert 'knows ainime-games field names' not in flat(
        section(skill, 'Overview'))


def test_the_export_does_not_claim_to_know_the_names_alone():
    check_no_sole_knowledge(export())


def test_an_export_that_alone_knows_field_names_is_caught():
    assert_rejected(check_no_sole_knowledge, mutate(
        export(), "writes ainime-games field names into a world's files",
        'knows ainime-games field names'))


# 01-L761: the export asks for the tag on every note type it reads

def source_cells(skill):
    table = section(skill, 'Field Map')
    cells = [line.split('|')[1].strip() for line in table.splitlines()
             if line.startswith('|')]
    return cells[2:]


def check_tag_prerequisite(skill):
    ready = flat(section(skill, 'Prerequisites'))
    line = re.search(r'every note in `notes/` of a type the field map names as '
                     r'a source \(([^)]*)\) is tagged `complete`', ready)
    assert line, 'no tag prerequisite'
    for cell in source_cells(skill):
        for name in ('character', 'concept', 'event', 'location', 'story',
                     'faction'):
            if re.search(name + r'( arc)? notes', cell):
                assert name in line.group(1), name


def test_the_export_asks_for_the_tag_on_every_source():
    check_tag_prerequisite(export())


def test_a_note_type_exported_without_the_tag_is_caught():
    skill = export()
    start = skill.index('## Prerequisites')
    assert_rejected(check_tag_prerequisite, skill[:start] + mutate(
        skill[start:], 'concept, ', ''))


# 01-L763: which copy a correction goes to first

SOURCE_GROUPS = ('project/foundation.md', 'project/direction.md',
                 'story arc notes', 'intention story notes', 'event notes',
                 'concept notes', 'character notes', 'location notes',
                 'builder-specified', 'standard 13', 'config.json')


def which_copy_text(skill):
    updating = skill.split('### Which copy counts', 1)[1]
    return updating.split('\n## ', 1)[0]


def check_every_source_has_a_home(skill):
    assert 'every edit is made to it' not in flat(skill)
    assert 'is the source of truth' not in flat(
        part_of(skill, ('Updating an Existing Export',)))
    covered = flat(' '.join(line.split('|')[1]
                            for line in which_copy_text(skill).splitlines()
                            if line.startswith('|'))).replace('`', '')
    for cell in source_cells(skill):
        groups = [g for g in SOURCE_GROUPS if g in cell.replace('`', '')]
        assert groups, cell
        for group in groups:
            assert group in covered, group


def test_the_export_says_which_copy_counts():
    check_every_source_has_a_home(export())


def test_one_source_of_truth_for_every_edit_is_caught():
    skill = export()
    assert_rejected(check_every_source_has_a_home, mutate(
        skill, '### Which copy counts',
        'Every edit is made to it.\n\n### Which copy counts'))
    start = skill.index('### Which copy counts')
    assert_rejected(check_every_source_has_a_home, skill[:start] + mutate(
        skill[start:], '| concept notes', '| lore'))


# R3.F2: the build inputs of a built world

def build_bullet(skill):
    """The bullet on content that exists only for the platform."""
    return next(line for line in which_copy_text(skill).splitlines()
                if line.startswith('- Content that exists only'))


def check_no_fixed_location_file(skill):
    """The layout of a world decides which file holds its locations."""
    bullet = build_bullet(skill)
    assert 'art.json' not in bullet and 'locations.json' not in bullet
    assert ('the locations file that `build-from-cards.md` names for the '
            "world's layout") in flat(bullet)


def test_the_build_reference_names_the_locations_file():
    check_no_fixed_location_file(export())


def test_a_fixed_locations_file_is_caught():
    skill = export()
    assert_rejected(check_no_fixed_location_file, mutate(
        skill, "the locations file that `build-from-cards.md` names for the "
        "world's layout", '`art.json` for locations'))
    bullet = build_bullet(skill)
    assert_rejected(check_no_fixed_location_file, mutate(
        skill, bullet, bullet + ' Locations are in `locations.json`.'))


# R3.F30: the arrival follows the foundation document, the arc its note

def check_no_single_owner(skill):
    assert 'its facts follow the foundation document' not in flat(
        which_copy_text(skill))


def test_the_opening_arc_has_no_single_owner():
    check_no_single_owner(export())


def test_an_arc_fact_owned_by_the_foundation_alone_is_caught():
    assert_rejected(check_no_single_owner, mutate(
        export(), 'A manual expansion', 'Its facts follow the foundation '
        'document. A manual expansion'))


# 01-L763: the diff script names no second rule on which copy wins

def check_diff_script_cites_the_rule(script):
    words = flat(ast.get_docstring(ast.parse(script)))
    assert 'source of truth' not in words
    assert 'the versioned file the archive is built from' in words
    assert 'which copy counts' in words


def test_the_diff_script_cites_which_copy_counts():
    check_diff_script_cites_the_rule(read('scripts', 'export_diff.py'))


def test_a_diff_script_that_calls_the_file_the_truth_is_caught():
    assert_rejected(check_diff_script_cites_the_rule, mutate(
        read('scripts', 'export_diff.py'), 'exports/ainime/world.json.',
        'exports/ainime/world.json.  That file is the source of truth.'))


# -- the synthetic world: the parts a script decides ------------------------

TRACE = os.path.join(ROOT, 'tests', 'fixtures', 'instruction_trace')
SETS = ('valid', 'faulted', 'waived')


def script(name, *args):
    done = subprocess.run(
        [sys.executable, '-X', 'utf8', os.path.join(ROOT, 'scripts', name),
         *args], capture_output=True, text=True, encoding='utf-8')
    return done.returncode, done.stdout


def check_notes(world, *args, only=None):
    folder = os.path.join(world, 'notes')
    names = [only] if only else sorted(os.listdir(folder))
    return script('check_notes.py', '--world-root', world, *args,
                  *[os.path.join(folder, n) for n in names])


@pytest.mark.parametrize('name, count', [('valid', 9), ('faulted', 15)])
def test_a_trace_set_passes_both_scripts(name, count):
    world = os.path.join(TRACE, name)
    code, out = check_notes(world)
    assert code == 0, out
    assert f'{count} note(s) checked, 0 failure(s), 0 skipped' in out
    code, out = script('check_coverage.py', 'world', '--world-root', world)
    assert code == 0, out
    assert '0 failure(s), 0 flagged, 0 pending' in out


def test_the_control_passes_only_under_its_waiver():
    world = os.path.join(TRACE, 'waived')
    code, out = check_notes(world, '--waive', 'introduction')
    assert code == 0, out
    assert 'WAIVED Tessa: introduction' in out
    code, out = script('check_coverage.py', 'world', '--world-root', world)
    assert code == 0, out
    code, out = check_notes(world)
    assert code == 1
    assert 'section Story Seeds is missing' in out


def omit(tmp_path, note, old, new):
    """A copy of the valid world with one change to one note."""
    world = str(tmp_path / 'world')
    shutil.copytree(os.path.join(TRACE, 'valid'), world)
    path = os.path.join(world, 'notes', note)
    with open(path, encoding='utf-8') as handle:
        text = mutate(handle.read(), old, new)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return check_notes(world, only=note)


def test_a_removed_introduction_entry_fails(tmp_path):
    code, out = omit(tmp_path, 'Tessa.md', '**Introduction**', '**First day**')
    assert code == 1
    assert 'Story Seeds has no Introduction entry' in out


def test_a_removed_story_seeds_section_fails(tmp_path):
    code, out = omit(tmp_path, 'Tessa.md', '## Story Seeds', '## Later')
    assert code == 1
    assert 'section Story Seeds is missing' in out


@pytest.mark.parametrize('target, message', [
    ('../project/direction.md', 'which is not a character note'),
    ('Long-Winter.md', 'which is not a character note'),
    ('Salt-Tithe.md', 'which is not a character note'),
    ('Nobody.md', 'cannot be found'),
    ('../reference/sheets/Tessa.md', 'which is not a character note'),
])
def test_a_wrong_parent_of_an_introduction_fails(tmp_path, target, message):
    code, out = omit(tmp_path, 'Tessa-introduction.md', '(Tessa.md)',
                     f'({target})')
    assert code == 1
    assert message in out


def test_a_wrong_layer_fails(tmp_path):
    code, out = omit(tmp_path, 'Lantern-Oath.md', 'layer: mid',
                     'layer: hidden')
    assert code == 1
    assert "property layer is 'hidden'" in out


def ledger_rows(note):
    """The cells of each ledger row."""
    ledger = section(note, 'Coverage ledger')
    rows = [[cell.strip() for cell in line.split('|')[1:-1]]
            for line in ledger.splitlines() if line.startswith('|')]
    return rows[2:]


# a platform field name: in code marks, camel case or snake case
FIELD_NAME = re.compile(r'`|\b[a-z]+[A-Z]|[A-Za-z]_[A-Za-z]')


def check_trace_ledger(note):
    cells = [row[4] for row in ledger_rows(note)]
    assert any(cells)
    for cell in cells:
        assert not FIELD_NAME.search(cell), cell


def trace_note():
    return read('tests', 'fixtures', 'instruction_trace', 'valid', 'notes',
                'Tessa.md')


def test_the_trace_ledger_names_no_platform_field():
    check_trace_ledger(trace_note())


@pytest.mark.parametrize('name', ['`appearance`', 'spriteSets', 'sprite_sets'])
def test_a_field_name_in_the_trace_ledger_is_caught(name):
    assert_rejected(check_trace_ledger, mutate(
        trace_note(), 'the exported appearance text', name))


def test_another_plain_destination_is_accepted():
    check_trace_ledger(mutate(
        trace_note(), 'the exported appearance text', 'the release notes'))


# the claims of each entry of the valid character: one row per claim
CLAIMS = {
    'Background': (5, 5, 6, 3),
    'Body': (2, 2, 3),
    'Soul': (5, 4, 4, 5, 5, 6),
    'Relationships': (4, 5, 3, 5, 4, 4, 5),
    'Story Seeds': (9, 10, 7, 8, 7),
}


def check_every_claim_has_its_row(note):
    found = {}
    for row in ledger_rows(note):
        if not row[1].startswith('preamble'):
            key = (row[0], int(row[1].split('.')[0]))
            found[key] = found.get(key, 0) + 1
    assert found == {(name, number): count
                     for name, counts in CLAIMS.items()
                     for number, count in enumerate(counts, 1)}
    assert len([r for r in ledger_rows(note)
                if r[1].startswith('preamble')]) == 11
    for row in ledger_rows(note):
        if row[0] == 'Story Seeds' and row[1] in ('1.a', '1.b', '1.c'):
            assert 'the introduction story note' in row[4], row


def test_the_valid_character_has_a_row_for_each_claim():
    check_every_claim_has_its_row(trace_note())


def test_a_removed_ledger_row_is_caught():
    note = trace_note()
    lines = [line for line in section(note, 'Coverage ledger').splitlines()
             if line.startswith('|')][2:]
    assert lines
    for line in lines:
        assert_rejected(check_every_claim_has_its_row,
                        mutate(note, line + '\n', ''))


def test_a_meeting_row_without_its_copy_is_caught():
    assert_rejected(check_every_claim_has_its_row, mutate(
        trace_note(), 'first market day | sheets/Tessa.md#Facts | the '
        'introduction story note |', 'first market day | sheets/Tessa.md#Facts '
        '| |'))


# F16: the direction document holds its sketch while the arc note is open

# the arc the direction document's sketch opens; other arcs do not count
OPENING_ARC = 'Long-Winter.md'


def is_complete(note):
    """Whether the note's frontmatter, as the repository reads it, holds the
    `complete` tag."""
    front = check_notes_script.split_frontmatter(note.split('\n'))[0]
    tags = front.get('tags') or []
    return 'complete' in ([tags] if isinstance(tags, str) else tags)


def check_sketch_follows_the_arc(direction, arc):
    """An open opening arc keeps the sketch; a complete one has removed it."""
    sketched = bool(re.search(r'^## Opening arc[ \t]*$', direction, re.M))
    assert sketched != is_complete(arc)
    if sketched:
        assert section(direction, 'Opening arc').strip()


def trace_direction_and_arc(name):
    base = os.path.join(TRACE, name)
    arc = os.path.join(base, 'notes', OPENING_ARC)
    # a set with no arc note yet has an open arc
    return (read(base, 'project', 'direction.md'),
            read(arc) if os.path.exists(arc) else '')


@pytest.mark.parametrize('name', SETS)
def test_the_sketch_follows_the_opening_arc(name):
    check_sketch_follows_the_arc(*trace_direction_and_arc(name))


def test_a_sketch_gone_before_the_arc_note_is_complete_is_caught():
    direction, arc = trace_direction_and_arc('valid')
    assert_rejected(check_sketch_follows_the_arc,
                    mutate(direction, '## Opening arc', '## Later arc'), arc)


@pytest.mark.parametrize('tags', ['tags: [complete]', 'tags:\n  - complete'])
def test_a_complete_arc_removes_its_sketch(tags):
    direction, arc = trace_direction_and_arc('valid')
    complete = mutate(arc, 'tags: []', tags)
    assert_rejected(check_sketch_follows_the_arc, direction, complete)
    check_sketch_follows_the_arc(
        direction.split('## Opening arc')[0], complete)


# -- the right examples of the writing style --------------------------------

def check_right_examples_are_positive(guide):
    """The first quoted text of each line marked Right or Strong."""
    found = [re.search(r'"([^"]*)"', line).group(1)
             for line in guide.splitlines()
             if re.match(r'- (Right|Strong)\b', line)]
    assert found
    negative = re.compile('\\b(not|never|without)\\b|n[\'\u2019]t\\b', re.I)
    spelled = re.compile(r'\b(two|three|four|five|six|seven|eight|nine|ten'
                         r'|eleven|twelve|thirteen|fourteen|fifteen|sixteen'
                         r'|seventeen|eighteen|nineteen|twenty|thirty|forty'
                         r'|fifty|hundred|thousand)\b', re.I)
    for quote in found:
        assert not negative.search(quote), quote
        assert not spelled.search(quote), quote


def test_no_right_example_holds_a_negative_construction():
    check_right_examples_are_positive(style())


@pytest.mark.parametrize('new, old', [
    ('discuss it only in private.', 'have never discussed it publicly.'),
    ('stays quiet until it passes.', "doesn't re-engage until it passes."),
    ('He trusts only people born here.', "He doesn't trust outsiders."),
])
def test_a_negative_right_example_is_caught(new, old):
    assert_rejected(check_right_examples_are_positive,
                    mutate(style(), new, old))


@pytest.mark.parametrize('new, old', [
    ('3 families left', 'Three families left'),
    ('for 20 years', 'for twenty years'),
    ('3 of the 4 founding', 'Three of the four founding'),
])
def test_a_spelled_number_in_a_right_example_is_caught(new, old):
    assert_rejected(check_right_examples_are_positive,
                    mutate(style(), new, old))


# R3.F21: the documents of a set tagged complete meet their own criteria

def check_complete_foundation(text):
    assert 10 <= len(re.findall(r'^- ', section(text, 'Locations list'), re.M)) <= 14
    assert 8 <= len(re.findall(r'^- ', section(text, 'Key Tropes and Themes'), re.M)) <= 12
    for title in ('Inspirations', 'Tonal Inspirations', 'Art style',
                  'Musical theme'):
        assert section(text, title).strip(), title
    households = re.findall(r'^- .+$', section(text, 'Household clusters'), re.M)
    assert 6 <= len(households) <= 8
    for line in households:
        for part in ('Tension:', 'Connections:', 'Trajectory:', 'Hook:',
                     'Named connection:'):
            assert part in line, part
    opening = flat(section(text, 'Opening Situation'))
    for part in (
            "the ferriers are busy and the guild's stores are lower than usual",
            "a ferrier calls a fare from the steps and waits for the player's "
            'answer',
            'the town watches how the player pays what they owe'):
        assert part in opening, part


def trace_foundation(name):
    return read('tests', 'fixtures', 'instruction_trace', name, 'project',
                'foundation.md')


@pytest.mark.parametrize('name', SETS)
def test_a_complete_foundation_holds_its_required_content(name):
    check_complete_foundation(trace_foundation(name))


def test_a_household_without_its_trajectory_is_caught():
    assert_rejected(check_complete_foundation, mutate(
        trace_foundation('valid'), 'Trajectory:', 'Later:'))


@pytest.mark.parametrize('part', [
    # the visible state
    "The ferriers are busy and the guild's stores are lower than usual. ",
    # the invitation to engage
    "A ferrier calls a fare from the steps and waits for the player's answer. ",
    # what the player's arrival means to the community
    ', so the town watches how the player pays what they owe',
])
def test_an_opening_situation_without_one_part_is_caught(part):
    assert_rejected(check_complete_foundation,
                    mutate(trace_foundation('valid'), part, ''))
