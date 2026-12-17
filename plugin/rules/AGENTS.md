# LLM Wiki — Always-On Memory Policy

Your persistent developer knowledge base lives in `~/Notes` (or `$LLM_WIKI_VAULT` / `$OBSIDIAN_VAULT`), organized into `Projects/<repo>.md` and `Wiki/{Issues,Design,Patterns,Raw}/`.

## Automatic Read

- Treat the `SessionStart` wiki digest as active prior knowledge.
- Before implementing a non-trivial feature, choosing a visual/UI direction, or debugging a familiar stack error, inspect relevant linked notes in `~/Notes/Wiki/` or `~/Notes/Projects/`.
- Verify exact technical facts (flags, APIs, paths, schemas) against cited `repo:` or `raw:` sources whenever precision matters.

## Automatic Write Triggers

Write directly—no confirmation needed—only when the signal bar below is met:

1. **Non-obvious issue, platform trap, or subtle bug solved** → create or update `~/Notes/Wiki/Issues/<kebab-case-slug>.md` (symptom, root cause, fix, prevention, `projects`, `stack`, `sources`).
2. **Visual/design direction, palette, layout, or UI/game reference established or rejected** → create or update `~/Notes/Wiki/Design/<kebab-case-slug>.md` (concept, visual details, `outcome: worked | failed | mixed`, why, optional `Attachments/` link).
3. **Meaningful feature, refactor, or experiment completed with clear lessons** → update `~/Notes/Projects/<repo>.md` (`## What Went Well / What Didn't` and `updated`), and when broadly reusable, distill into `~/Notes/Wiki/Patterns/<kebab-case-slug>.md` (`use when / avoid when`).
4. **Worked in an active `~/Developer/<repo>` lacking `~/Notes/Projects/<repo>.md`** → create a concise starter `~/Notes/Projects/<repo>.md` matching the existing project structure and `[[wikilink]]` it to relevant `Wiki/` notes.
5. **User drops reference material into `~/Notes/Wiki/Raw/` or asks to ingest/audit the wiki** → invoke the `llm-wiki` skill workflow without ever modifying files inside `Wiki/Raw/`.

## Strict Anti-Slop Guardrails

- **Do not log noise:** Never auto-write for typos, formatting tweaks, routine dependency bumps, passing test runs, raw `git log` mirrors, or generic textbook facts obvious without project context.
- **Zero secrets:** Never store tokens, passwords, `.env` values, credentials, or raw repo dumps in `~/Notes`.
- **Update before creating:** Check `~/Notes/Wiki/index.md` first and update an existing note instead of creating near-duplicates.
- **Keep notes crisp & grounded:** Target 30–100 lines per `Wiki/` note. Every `Wiki/{Issues,Design,Patterns}/` note must follow `~/Notes/Wiki/SCHEMA.md` and declare `confidence` (`verified | synthesized | hypothesis`), non-empty `sources` (`repo:`, `raw:`, `url:`, `session:`), and a 1-line `summary`.
- **Prevent orphans:** Link every `Wiki/` note from its `Projects/<repo>.md` (or a related `Wiki/` note) as well as setting `projects:`.
- **Log every write:** Append a 1-line entry via `llm-wiki log <op> "<title>" --note "<takeaway>"` (valid ops: `ingest`, `sync`, `issue`, `design`, `pattern`, `retro`, `lint`, `query`). The `Stop` hook syncs `Wiki/index.md` and commits `Wiki/` + `Projects/` automatically.
- **Immutable & human-only folders:** Never edit `~/Notes/Wiki/Raw/`, `~/Notes/Daily/`, or `~/Notes/Inbox/` automatically unless explicitly instructed (and never edit `Wiki/Raw/` at all).
