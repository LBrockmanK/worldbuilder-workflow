---
name: worldbuilder-setup
description: Use when starting a new worldbuilding project. Installs the vault chrome and creation templates onto a scraibe-enabled project and hands off to worldbuilder-world-foundation.
---

# Worldbuilder Setup

## Overview

This skill turns a directory into a worldbuilding project: an Obsidian vault with worldbuilder's creation templates wired in, and the three project documents created. Run it once per project, before any other worldbuilder skill.

Scraibe owns file management from here on — document creation, frontmatter enforcement, status lifecycle, inbox, audit. This skill only installs the chrome and templates, then gets out of the way. It asks no creative questions; genre, tone, cast, and setting belong to `worldbuilder-world-foundation`.

**This skill writes no plugin configuration into the project.** (Step 4 adds git ignore lines, which are not plugin configuration.) The worldbuilder type roster lives in this plugin, at `defaults/types.json`, and is read from there whenever it is needed. A project does not get a copy. What makes worldbuilder available is that scraibe and this plugin are *enabled for the session* — in the working tree the session runs in or in the user-level settings (`~/.claude/settings.json`); see Step 2.

Two directories matter and they are usually different. The **project root** is where the vault content goes: the directory the user names for their world. The **session root** is the working tree the session is running in, whose `.claude/settings.json` carries the project-level plugin enablement (user-level settings can add to it); for a project that lives inside a larger vault, that is the vault root, not the project folder. Step 3 looks at the world's domain folder, Steps 4 through 7 operate on the project root, and only Step 2 looks at the session root.

## Steps

### Step 1: Check scraibe

Resolve the scraibe plugin root — the directory containing `scripts/validate.py`:

1. Read `~/.claude/plugins/installed_plugins.json` and take the `installPath` of the entry whose key starts with `scraibe@`.
2. If that file or key is missing, fall back to globbing `~/.claude/plugins/marketplaces/*/*/scripts/validate.py`. The plugin's directory is not necessarily named `scraibe`, so keep a match only when `.claude-plugin/plugin.json` in the directory that holds its `scripts/` folder has `"name": "scraibe"`. If more than one match survives, ask the user which one to use.

If nothing resolves, stop: "This plugin requires the scraibe plugin. Install it first."

Record the resolved root as `<scraibe>` — later steps use its scripts and defaults. Never hardcode this path; resolve it fresh each run.

### Step 2: Check enablement at the working tree root

Adoption is plugin enablement, and fleet:setup is its sole writer.

**Check the working tree the session is running in, not the project directory.** These are usually not the same place. A project inside a vault is not an independent session: the session runs at the vault root, so the vault root's `.claude/settings.json` is the enablement that is actually live. A project folder's own settings are inert in that case, and checking them would fail a correctly-enabled setup.

Determine that root first: it is the directory the session was started in — the working tree containing the `.claude/` whose settings apply. For a vault-homed project this is the vault root, well above `<project>`. If in doubt, ask the user which directory they launched the session from. Call it `<session-root>`.

A plugin counts as enabled when the session root's effective selection enables it, or when the user-level settings enable it and the session root does not disable it. A disable at the session root, or no selection recorded there, still stops.

Resolve this plugin's root, called `<worldbuilder>` (the name Steps 4 to 6 use), by the first route that works:

1. `${CLAUDE_PLUGIN_ROOT}`, when it is set and contains `scripts/check_enablement.py`.
2. Otherwise read `~/.claude/plugins/installed_plugins.json` and take the `installPath` of the entry whose key starts with `worldbuilder-workflow@`. That entry is a list of installs: when it holds more than one, take the install whose `projectPath` equals `<session-root>`, and the first otherwise.
3. Otherwise glob `~/.claude/plugins/cache/*/worldbuilder-workflow/*/scripts/check_enablement.py` and take the directory two levels above the newest match.

Step 1's fallback does not apply here: it globs for scraibe's `scripts/validate.py` and finds nothing of this plugin. If no route resolves, **stop** and tell the user: "The worldbuilder-workflow plugin is not installed where Claude Code can find it. Run `fleet:setup` at `<session-root>`; its first step reinstalls the roster plugins."

Then run:

```
python "<worldbuilder>/scripts/check_enablement.py" --session-root "<session-root>" scraibe worldbuilder-workflow
```

The marketplace suffix varies by install (`scraibe@<marketplace>`); the script matches on the plugin name before the `@`. It prints one line per plugin: the name, `enabled`, `disabled` or `missing`, and the layer that decided it (`project`, `user` or `-`).

- Exit 0: both plugins are enabled. Continue.
- Exit 1: **stop** and show the user the script's message. It tells them to run `fleet:setup` at `<session-root>`, and to clear a disable through `fleet:setup`.
- Exit 2: a settings file is not readable JSON, or is valid JSON whose root is not an object. **Stop** and show the user the file the script named.

Do not work around a failed check by writing config into the project or into the user-level settings file — fleet:setup is the sole writer of plugin enablement, and proceeding would make "adopted" mean nothing.

Then ask: "What is the name of your world or project?"

### Step 3: Check the world's domain folder

A world's tracking notes (work items, entity items, seed notes) live in the world's domain folder of the Anima vault, for example `<vault>/Projects/<world name>/`. The project root sits inside that folder's `repo/`. Resolve the domain folder as the parent of the `repo/` directory that contains the project root. If no ancestor of the project root is named `repo`, ask the human for the domain folder's path, then check that the project root lies under that folder's `repo/`. If it does not, stop with this message: "The project root `<root>` is not under `<folder>/repo/`. Move the project there or name a different folder, then run setup again."

If the domain folder does not exist, stop with this message: "The world's domain folder `<folder>` does not exist. Create it first (scraibe's dispatch births a domain from a grill), then run setup again." This skill does not create the folder.

### Step 4: Install the chrome

`<project>` is the project root written out in full, and `<Name>` is the name asked for in Step 2.

**Check first.** Run these three commands before any command that writes. Run each line on its own and note its exit code. They write nothing.

```
python "<worldbuilder>/scripts/install_chrome.py" --project-root "<project>" --name "<Name>" --scraibe "<scraibe>" --check
python "<worldbuilder>/scripts/create_project_docs.py" --project-root "<project>" --name "<Name>" --check
python "<worldbuilder>/scripts/generate_templates.py" --out "<project>" --dir "notes/=character,location,faction,event,concept,story" --dir "project/=foundation,plan,direction" --dir "reference/=reference" --obsidian --check
```

- Exit code 2 from any of the three comes first, even when another check gave 1. It is an error in the installation or the input: **stop** and show the message.
- Otherwise, exit code 1 from any of the three means that files exist that setup would not write. Show the human the listed files and ask whether to keep them and add only what is missing, or to stop. On "keep", run the writing commands of Steps 4 to 6, which are the lines without `--check`, with `--keep-existing` added to each. Do not add it to a `--check` line: the two options exclude each other.
- When all three give exit code 0, go on.

**Then install the chrome:**

```
python "<worldbuilder>/scripts/install_chrome.py" --project-root "<project>" --name "<Name>" --scraibe "<scraibe>"
```

It installs scraibe's default Obsidian settings with this skill's `worldvault/.obsidian/` laid over them (app config, community-plugin registration, the vendored Templater plugin), `Home.md` with the world's name, and `_bases/`. It creates the empty directories `notes/`, `project/`, `reference/` and `_attachments/`, and replaces no file.

It also adds to `<project>/.gitignore` whichever of these lines the file lacks. They keep the built archives, the trial packages and the extract and prune scratch folders out of git. The world file under `exports/ainime/`, its `config.json` and the picture files it names stay tracked, and the project keeps no manifest.

```
exports/releases/
exports/trial/
exports/ainime/extract-*/
exports/ainime/assets-pruned-*/
```

Chrome lives at the vault root — `Home.md` and the Bases carry no vault frontmatter, and that is correct. Scraibe's corpus rule excludes reserved spaces (`+/`, `repo/`, `.claude/`, `Imports/`), so nothing there is validated as a vault document.

### Step 5: Create the project documents

```
python "<worldbuilder>/scripts/create_project_docs.py" --project-root "<project>" --name "<Name>"
```

This creates `project/foundation.md`, `project/plan.md`, `project/direction.md` with correct frontmatter (an empty `tags` list), body templates from `defaults/types.json`.

Verify that all three files exist and that `project/plan.md` contains the `## Cast Plan` heading.

### Step 6: Generate the creation templates

```
python "<worldbuilder>/scripts/generate_templates.py" --out "<project>" --dir "notes/=character,location,faction,event,concept,story" --dir "project/=foundation,plan,direction" --dir "reference/=reference" --obsidian
```

The generator reads its type roster from this plugin's own
`defaults/types.json` — there is no `--config`, and nothing is read from
the project.

This writes `_templates/` (one template per type plus a type-picker per
directory) and points the vendored Templater's folder attachments at
them. From here on, a note created in `notes/`, `project/` or `reference/` inside
Obsidian receives compliant frontmatter and its type body at creation —
the type-picker asks one question in mixed directories.

This holds unless the chrome installer (Step 4) listed a kept file (a line
that starts with `Kept `) or the generator listed a kept setting or template
(a line that starts with `kept:`). A kept
`.obsidian/community-plugins.json` without Templater leaves every new note
empty. In either case, do not say that these folders are ready: tell the
human what was kept.

This applies to notes created from here on, and only inside Obsidian. It
does not reach back to the three documents Step 5 already created, which
is why Step 5 applies their bodies itself.

To regenerate the templates later, add `--replace-existing` to this command.
Close the vault in Obsidian before that run. Setup itself never uses the
option.

### Step 7: Validate and hand off

```
python "<scraibe>/scripts/validate.py" project --root "<project>" --format human
```

There is no rules-generation step: scraibe retired `generate_rules.py` and the generated-rules mechanism with it. Project conventions live in the project's own agent-conventions file, which `scraibe:setup` maintains.

Report the validation result to the user. Tell them the vault is ready to open in Obsidian ('Open folder as vault' on the project root; Bases and the vendored Templater need Obsidian 1.12.2+ with community plugins enabled for this vault). Then say where the world's records live: its tracking notes (work items, entity items, seed notes) in the world's domain folder, and its entity notes in the world's `repo/`. Then hand off to `worldbuilder-world-foundation`: the definer of the world's Foundation work item draws on its interview section, and the item's builder writes the foundation document.

## What this skill does not do

- No creative questions — those belong to `worldbuilder-world-foundation`.
- No migration of pre-scraibe worldbuilder vaults — that is a `scraibe:setup` migration run.
- No plugin enablement — that is `fleet:setup`'s job. This skill only checks it.
- No Obsidian Sync configuration, plugin installation, or cloud integration.

## Review

None here — setup installs chrome and templates and checks off nothing; no deliverable checks off at this skill.
