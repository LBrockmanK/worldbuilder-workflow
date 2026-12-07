# Ainime Default prompt set, snapshot of 2026-12-07

The shipped Default prompt set of ainime-games.com, exported on 2026-12-07 from World Builder -> Prompts -> Default (read-only), one file per persona through each persona's Export button.

- `game-ai/` holds the 15 game AI personas (Dungeon Master, Relationship Analyst, Arc Manager and the rest). The file name carries the game's own short code: `preset-dm.json` is the Dungeon Master, `preset-ra.json` the Relationship Analyst.
- `generators/` holds the 28 World Builder generators (`preset-wb_*.json`).

Each file is `{persona, cachedZones, blocks}`; each block has `id`, `label`, `kind` (`static`, `context` or `dynamic`), `zone` (`system` or `user`), `content` and `enabled`.

**Check before use.** Ainime changes its prompts often, and these files are a snapshot, not the live set. Before any prompt work relies on them, export the persona again from the game and compare it with the file here. If it changed, add a new dated snapshot folder beside this one rather than overwriting this one.

Collected for the Ainime relationship-system trial; a readable extract of the Dungeon Master, the Relationship Analyst and the influence- and relationship-related blocks of the rest was made from these files for that work.
