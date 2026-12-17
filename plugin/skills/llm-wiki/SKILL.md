---
name: llm-wiki
description: Maintain and query the personal developer wiki in ~/Notes (or $LLM_WIKI_VAULT): ingest immutable sources from Wiki/Raw/ or Inbox/, onboard and sync Projects/<repo>.md notes, capture high-signal issues/design refs/retros, answer questions with raw-source fallback and write-back, and run two-stage deterministic + semantic lint audits.
---

# LLM Wiki Playbook

Use this skill for deep maintenance and structured workflows on the personal Obsidian developer wiki (`~/Notes` by default, resolved via `$LLM_WIKI_VAULT` → `$OBSIDIAN_VAULT` → `~/.config/llm-wiki/config.json` → `~/Notes`).

Before editing any wiki file, respect `~/Notes/Wiki/SCHEMA.md`:
- `Projects/<repo-dir-name>.md` matches the exact directory name under `~/Developer/`.
- `Wiki/{Issues,Design,Patterns}/<kebab-case-slug>.md` uses lowercase kebab-case filenames and must declare `type`, `title`, `status`, `confidence` (`verified | synthesized | hypothesis`), non-empty `sources` (`repo:`, `raw:`, `url:`, or `session:`), `updated`, and a 1-line `summary` (plus optional `outcome` (`resolved | worked | failed | mixed`), especially for `Design/` notes).
- **Never edit or delete files in `~/Notes/Wiki/Raw/`.**
- **Never edit `~/Notes/Daily/` or `~/Notes/Inbox/` automatically** unless the user explicitly instructs you to process or archive a specific file.

---

## Workflow 1: Raw Source Ingestion (`Wiki/Raw/` & `Inbox/`)

Use when the user drops an article, spec, benchmark, or reference into `~/Notes/Wiki/Raw/` (or asks to ingest a clipped source or `Inbox/` note).

1. **Read the source untouched:** Read the target file in `~/Notes/Wiki/Raw/` (and any referenced images in `~/Notes/Attachments/`). Never edit the raw file.
2. **Survey existing knowledge:** Read `~/Notes/Wiki/index.md` and `~/Notes/Wiki/SCHEMA.md` to check existing `Projects/`, `Wiki/`, and `aliases` so you update existing notes instead of duplicating them.
3. **Distill and integrate:**
   - Extract durable takeaways, platform constraints, visual/design guidance, or architectural patterns.
   - Update existing `Wiki/` / `Projects/` pages or create new `Wiki/{Issues,Design,Patterns}/<slug>.md` pages using the templates in `~/Notes/Templates/Wiki *.md`.
   - Set `sources: ["raw:Wiki/Raw/<filename>"]`, appropriate `confidence` (`synthesized` for distilled takeaways, `verified` if directly reproduced in code), and a crisp 1-line `summary`.
   - Add bidirectional `[[wikilinks]]` from relevant `Projects/<repo>.md` or sibling `Wiki/` pages so no new page is an orphan.
   - Flag any contradictions with older wiki claims explicitly (and mark superseded notes `status: superseded` with a link to the replacement).
4. **Sync, log, and verify:**
   ```bash
   llm-wiki sync-index
   llm-wiki log ingest "<Source Title>" --note "<Key pages created/updated>"
   llm-wiki lint --json
   ```

---

## Workflow 2: Project Onboarding & Sync (`~/Developer/<repo>` ↔ `Projects/<repo>.md`)

Use when onboarding an uncataloged repo (e.g., flagged by `[INFO] uncataloged-project` in `llm-wiki lint`) or bringing a stale `Projects/<repo>.md` up to date.

1. **Inspect the repo lightly:** Check `~/Developer/<repo>/` for its README, `AGENTS.md`, manifest (`Package.swift`, `package.json`, `pyproject.toml`, `Cargo.toml`, `project.godot`, etc.), and recent changes to determine `project_type` (`web-app | webpage | macos-app | game | tooling`) and `stack` tags.
2. **Create or non-destructively update `~/Notes/Projects/<repo>.md`:**
   - Keep existing frontmatter keys (`status`, `created`, `updated`, `repo`, `local_path`, `tags`) and preserve existing human prose.
   - Add or update `project_type`, `stack`, `summary` (or `> [!info] Summary` callout), `updated: YYYY-MM-DD`, `## Guardrails`, `## What Went Well / What Didn't` (omit or leave blank rather than inventing retros if none happened yet), and `## Related` links to relevant `Wiki/` pages.
3. **Sync and log:**
   ```bash
   llm-wiki sync-index
   llm-wiki log sync "<repo>" --note "Onboarded/synced project hub note"
   llm-wiki lint
   ```

---

## Workflow 3: Capturing Issues, Design References, and Retros Cleanly

Use when you solve a non-obvious bug, evaluate a visual/UI direction, or wrap up a meaningful milestone.

1. **Pass the signal bar:** Skip typos, routine dependency bumps, trivial refactors, and generic textbook trivia. Never write secrets, tokens, or `.env` values.
2. **Check `~/Notes/Wiki/index.md` first:** If a note with the same root cause, design direction, or pattern already exists, **update it** (refresh `updated`, `sources`, `confidence`, and body) instead of creating a duplicate.
3. **Choose the right target and template:**
   - **Bug / platform trap** → `Wiki/Issues/<slug>.md` (`Templates/Wiki Issue.md`: Symptom, Root Cause, Fix, Prevention, `outcome: resolved`).
   - **Visual / UI / game design ref** → `Wiki/Design/<slug>.md` (`Templates/Wiki Design.md`: Concept & Direction, Visual / Interaction Details, What Worked / What Didn't, `outcome: worked | failed | mixed`, optional `![[image.png]]` in `Attachments/`).
   - **Milestone retro** → update `## What Went Well / What Didn't` on `Projects/<repo>.md` with candid wins and friction. When a lesson transfers across projects, distill it into `Wiki/Patterns/<slug>.md` (`Templates/Wiki Pattern.md`: Overview, Use When / Avoid When, Implementation Sketch).
4. **Prevent orphans & record provenance:** Add `projects: ["[[<repo>]]"]` and `sources: [...]` in frontmatter, and add `[[<slug>]]` backlinks inside `Projects/<repo>.md` (or a related `Wiki/` page).
5. **Log and sync:**
   ```bash
   llm-wiki log <issue|design|pattern|retro> "<Title>" --note "<1-line takeaway>"
   llm-wiki sync-index
   ```

---

## Workflow 4: Querying with Raw-Source Fallback & Filing Answers Back

Use when the user asks a cross-project question, comparison, or architectural lookup against the wiki.

1. **Locate candidates:** Read `~/Notes/Wiki/index.md` (and optionally run `llm-wiki context --cwd <dir>`) to identify matching `Projects/` and `Wiki/` pages.
2. **Read & verify against raw sources:** Read the relevant `Wiki/` notes. Whenever exact APIs, flags, numbers, or `confidence: hypothesis` claims matter, verify them directly against the cited `repo:<repo>/<path>` or `raw:Wiki/Raw/<file>` sources.
3. **Synthesize with citations:** Answer the user clearly, citing the `[[note]]` and `repo:`/`raw:` sources used.
4. **Compound valuable answers back into the wiki:** If the query produced a non-obvious comparison, architecture decision, or synthesis worth keeping, file it as a new or updated note in `Wiki/Patterns/` or `Wiki/Design/` (`confidence: synthesized`, linked from relevant `Projects/`), then run:
   ```bash
   llm-wiki sync-index
   llm-wiki log query "<Topic>" --note "Filed synthesis into [[<slug>]]"
   ```

---

## Workflow 5: Two-Stage Lint (Deterministic + Semantic Audit)

Use periodically or when asked to health-check the wiki.

### Stage 1: Deterministic Structural Lint
1. Run `llm-wiki lint --json` (or `llm-wiki lint`).
2. Resolve every reported finding:
   - `broken-link` → fix the `[[wikilink]]` target or add the missing note/alias.
   - `invalid-frontmatter` → supply missing `type`, `status`, `confidence`, `sources`, `summary`, or `updated` per `Wiki/SCHEMA.md`.
   - `duplicate-alias` → disambiguate colliding titles or `aliases`.
   - `index-out-of-sync` → run `llm-wiki sync-index`.
   - `orphan-note` → add an inbound `[[wikilink]]` from a relevant `Projects/<repo>.md` or `Wiki/` page.
   - `uncataloged-project` → onboard via Workflow 2 if it is an active project (ignore deliberate sandboxes/scratch dirs if appropriate).
   - `raw-modified` → inspect `git -C ~/Notes diff -- Wiki/Raw/` and restore the immutable raw file if accidentally edited.

### Stage 2: Semantic Audit (LLM Pass)
Read `~/Notes/Wiki/index.md` and inspect related notes across `Wiki/{Issues,Design,Patterns}/` and `Projects/` to catch what deterministic checks cannot:
1. **Contradictions & staleness:** If a newer pattern/issue supersedes an older claim, update the older note to `status: superseded` and link to the replacement.
2. **Hypothesis promotion:** Check `confidence: hypothesis` notes against current code in `~/Developer/`; promote confirmed ones to `verified` (with `repo:` sources) or retire disproven ones.
3. **Consolidation & missing hubs:** Merge near-duplicate pages (preserving aliases) and suggest or create missing `Wiki/` pages for recurring concepts mentioned across multiple notes.
4. **Finalize:**
   ```bash
   llm-wiki sync-index
   llm-wiki log lint "Two-stage wiki health audit" --note "<Summary of fixes and semantic updates>"
   llm-wiki lint --json
   llm-wiki commit --scope auto --message "wiki(lint): two-stage health audit"
   ```
