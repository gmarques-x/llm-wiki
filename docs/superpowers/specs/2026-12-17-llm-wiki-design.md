# LLM Wiki Design Specification

**Date:** 2026-12-17  
**Workspace:** `~/Developer/llm-wiki` (toolkit repo) + `~/Notes` (live Obsidian vault)  
**Status:** Ready for user approval (builder-checked)

---

## 1. Intent & Why

Turn the user's existing Obsidian vault (`~/Notes`) into a **persistent, compounding LLM-maintained developer wiki** inspired by Andrej Karpathy's [llm-wiki.md](../../../llm-wiki.md) pattern, serving two linked goals simultaneously:

1. **Human-browsable developer wiki for `~/Developer/`:** Track every project built under `~/Developer/` (webpages, web apps, macOS apps, games, CLI/tooling), extending the structured house style already established in `~/Notes/Projects/dotfiles.md`, `~/Notes/Projects/agent-skills.md`, and `~/Notes/Projects.base`.
2. **Automatic auxiliary memory & context support for coding agents:** Give agents working inside any `~/Developer/<repo>` persistent cross-project memory—specifically surfacing and accumulating:
   - **Past issues on similar implementations** (platform traps, non-obvious bugs, root causes, verified fixes)
   - **Design styles & references** (visual directions, palettes, typography, UI/game inspirations, and why they worked or fell flat)
   - **Candid retros on what went well vs. what didn't** (per-project lessons and reusable cross-project patterns)

The user chose **fully automatic read and write**: agents should automatically receive relevant wiki context when starting work and automatically write back durable lessons, issues, design notes, and retros without requiring manual prompts each session.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Unified Obsidian vault (`~/Notes`):** Keep a single vault preserving `Daily/`, `Inbox/`, `Projects/`, `Projects.base`, `Templates/`, `Attachments/`, Graph View, Minimal theme, and the user's **core-plugins-only** setup (native Obsidian **Bases**, no community plugins).
- **Cross-project compounding `Wiki/` layer:** Add `Wiki/` (`index.md`, `log.md`, `SCHEMA.md`, `Issues/`, `Design/`, `Patterns/`, `Raw/`) plus native `Wiki.base` views and note templates.
- **Reliable automatic read:** Use a native Antigravity `SessionStart` hook (`~/.gemini/config/plugins/llm-wiki/`) to inject a concise, workspace-aware context digest (matching project note + stack-relevant issues, design references, and patterns + index pointers) at startup.
- **Reliable, safe automatic write:** Combine a compact always-on plugin rule (`rules/AGENTS.md`) enforcing a strict signal-quality bar with a fast, non-blocking `Stop` hook that deterministically syncs `Wiki/index.md` and auto-commits `Wiki/` and `Projects/` edits into a **private local Git repo** in `~/Notes`.
- **Lean, public-safe companion toolkit (`~/Developer/llm-wiki`):** Match the engineering conventions of sibling repos (`dotfiles` and `agent-skills`): standalone Bash 3.2 `install.sh` with `--uninstall`, `--demo` (zero-write preview), and `--plain`/`--non-interactive` flags, Python 3.9+ stdlib CLI (`~/.local/bin/llm-wiki`), read-only health check registered in `~/.config/dotfiles/doctor.d/llm-wiki`, and a sandboxed test suite.
- **Multi-agent ready:** First-class plugin/hook integration on Antigravity (currently installed), with CLI + optional per-skill symlink support for Claude Code (`~/.claude/skills`) and Codex (`~/.agents/skills`) when present.
- **Day-one live rollout & seeding:** After all sandboxed tests pass, run `./install.sh` against the live environment (`~`, `~/.gemini`, `~/Notes`), create `~/Notes/Projects/llm-wiki.md`, distill 2–3 starter `Wiki/` notes from `Projects/dotfiles.md` and `Projects/agent-skills.md`, and add non-destructive `project_type`/`stack` metadata + inbound `Wiki/` links to those two live project notes (leaving `What Went Well / What Didn't` empty rather than inventing retros, and leaving public `~/Developer/dotfiles/obsidian-vault/` untouched) so `llm-wiki-doctor` passes cleanly on day one.

### Non-Goals
- Installing Obsidian community plugins (Dataview, Marp, Templater, etc.).
- Setting up vector/embedding RAG infrastructure (`qmd`, Chroma, local embedding models) in v1. `Wiki/index.md` + deterministic stack/tag matching covers ~20–300 pages cleanly while preserving a clean seam to plug in `qmd` later if the vault outgrows context.
- Multi-user collaboration, cloud sync, or auto-pushing `~/Notes` to a remote Git host (local private Git repo only).
- Modifying `~/Developer/dotfiles` or `~/Developer/agent-skills` source code (only registering the standard `~/.config/dotfiles/doctor.d/llm-wiki` symlink).
- Indexing or storing secrets, credentials, `.env` values, or raw source dumps of entire repositories inside `~/Notes`.

### Anti-Goals (Failure Modes to Prevent)
- **"AI slop" wiki bloat:** Automatic writes recording trivial edits ("fixed typo", "ran tests") or mirroring raw `git log` commits instead of durable lessons.
- **Epistemic drift & hallucination compounding:** Mixing unverified speculation with verified code/source facts without provenance (`sources`) or confidence labels.
- **Context-window bloat:** Injecting the whole vault on session start or injecting wiki context into unrelated non-developer chats.
- **Blocking or fragile hooks:** Slow hooks (>1–2s), hooks that fail closed on malformed Markdown, or a `Stop` hook that forces loop continuation or commits unrelated human drafts in `Daily/` or `Inbox/`.
- **Public/private leakage:** Committing personal notes, vault contents, or hardcoded `/Users/<name>` paths into `~/Developer/llm-wiki` (or into public `dotfiles/obsidian-vault/`).

---

## 3. Constraints

- **OS & Runtime:** macOS; Bash 3.2 compatible (`/bin/bash`) for shell scripts; Python 3.9+ stdlib only (zero pip dependencies, compatible with `/usr/bin/python3`).
- **Obsidian Vault:** Core plugins only (`bases`, `graph`, `backlink`, `canvas`, `properties`, `daily-notes`, `templates`, `slash-command`). All `.base` files must follow Obsidian Bases YAML rules (`note.<prop>` prefix under top-level `properties:`, valid YAML quoting, uppercase `ASC`/`DESC` sort directions).
- **Non-destructive vault seeding:** Existing files in `~/Notes` (`Projects/dotfiles.md`, `Projects/agent-skills.md`, `Projects.base`, `Templates/*`, `Daily/*`, `.obsidian/*`) must never be overwritten destructively. Seeding is copy-if-missing; any additions to existing project notes (such as optional frontmatter fields or a retro section) happen cleanly and stay reversible in Git.
- **Antigravity Plugin Contract:**
  - Installed via per-plugin symlink `~/.gemini/config/plugins/llm-wiki -> <repo>/plugin` (never symlinking the parent `plugins/` dir and **never modifying `~/.gemini/config/config.json`**—discovered plugins in `~/.gemini/config/plugins/` are enabled by default and toggleable anytime via `agy plugin enable/disable llm-wiki`).
  - Verified against `agy plugin validate --strict`.
  - `hooks.json` must live directly at the plugin root (`plugin/hooks.json`).
  - `rules/AGENTS.md` must stay compact (target <4 KB, well under the 24 KB rule cap and 20k-token global rules budget).
  - Hook stdin/stdout uses strict camelCase protojson (`workspacePaths`, `cwd`, `conversationId`, `terminationReason`, `injectSteps`, `toolCall`). Hooks always exit `0` and fail open with `{}` on unexpected errors.
- **Local Vault Git Signing:** Global Git config on this machine sets `commit.gpgsign=true`. Automated local commits in `~/Notes` must explicitly disable signing (`git config commit.gpgsign false` in `~/Notes` during `init`, plus `-c commit.gpgsign=false` on every automated commit) so headless `Stop` hooks never hang or silently fail on `ssh-agent`/Keychain.
- **Sandbox testing:** Tests must run entirely against temporary `$HOME`, `$LLM_WIKI_VAULT`, and `$LLM_WIKI_DEV_DIR` fixtures and never mutate real `~` or real `~/Notes`.
- **No unrequested pushes:** Never `git push` any repo unless explicitly requested by the user.

---

## 4. Approaches Considered

| Approach | Summary | Trade-offs | Verdict |
|---|---|---|---|
| **A. Companion Toolkit Repo + Native Antigravity Plugin + Living Wiki in `~/Notes`** | Keep unified private Obsidian vault in `~/Notes` (local Git-backed). Build `~/Developer/llm-wiki` as a lean stdlib Python CLI + native Antigravity plugin (`rules/AGENTS.md`, `SessionStart` + `Stop` hooks, `SKILL.md`) + `install.sh` / doctor seam. | Reliable automatic read/write via native lifecycle hooks, single-plugin enable/disable toggle, deterministic index/lint without LLM drift, automatic per-session Git commits as safety net, clean public/private split. Adds one small toolkit repo; hook depth is richest on Antigravity (other agents use CLI + skill). | **Chosen** |
| **B. Pure Markdown & Prompts (No Hooks, No CLI)** | Scaffold `Wiki/` in `~/Notes`, add a skill to `agent-skills`, and rely purely on global Markdown rules for automatic reads/writes. | Zero scripts/hooks, simplest moving parts. Fails reliability for fully automatic read/write: models forget to check `~/Notes`, drift `index.md`, leave broken wikilinks, have no automatic Git commit safety net, and clash with `agent-skills`'s "never touch global agent configs" rule. | Rejected |
| **C. Separate Wiki Repo + Local Search MCP (`qmd` / SQLite FTS)** | Make `~/Developer/llm-wiki` the private wiki repo itself (second vault or symlinked) with a local MCP search server. | Scales best past 300–500+ pages and isolates wiki Git history from `Daily/`. Premature complexity for a vault starting with 2 project notes (`qmd` not installed), fragments Obsidian Graph View and `Daily/`/`Projects.base` links. `qmd` can be added to Approach A later if needed. | Rejected |

---

## 5. Architecture & Detailed Design

### 5.1 Vault Layout (`~/Notes`, resolved via `LLM_WIKI_VAULT` → `OBSIDIAN_VAULT` → `~/Notes`)

```text
~/Notes/
├── .gitignore                 # Ignores .obsidian (symlinked to dotfiles), .trash/, .DS_Store
├── Projects/                  # One hub note per ~/Developer/<repo>
│   ├── dotfiles.md            # Existing (preserved)
│   ├── agent-skills.md        # Existing (preserved)
│   └── llm-wiki.md            # New project page for this toolkit
├── Projects.base              # Existing project Base (preserved)
├── Wiki.base                  # Native Obsidian Base (All Wiki, Issues, Design Refs, Patterns)
├── Wiki/
│   ├── SCHEMA.md              # Concise vault contract & authoring conventions
│   ├── index.md               # Auto-synced categorized 1-line catalog of Projects & Wiki notes
│   ├── log.md                 # Append-only grep-friendly log: `## [YYYY-MM-DD] <op> | <title>`
│   ├── Issues/                # Past bugs, platform traps & root-cause fixes
│   ├── Design/                # Visual styles, palettes, typography, UI/game refs + worked/didn't
│   ├── Patterns/              # Reusable implementations & "use when / avoid when" guidance
│   └── Raw/                   # Immutable clipped articles, specs, benchmarks (LLM read-only)
├── Daily/                     # Existing daily notes (untouched by auto-commits)
├── Inbox/                     # Existing quick captures (untouched by auto-commits)
├── Templates/
│   ├── Daily Note.md          # Existing (preserved)
│   ├── Project.md             # Existing (preserved)
│   ├── Wiki Issue.md          # Template for Wiki/Issues/
│   ├── Wiki Design.md         # Template for Wiki/Design/
│   └── Wiki Pattern.md        # Template for Wiki/Patterns/
└── Attachments/               # Existing local screenshots/images for Design refs & Issues
```

### 5.2 Note Schema, Naming & Provenance Contract

To address epistemic drift and duplicate-page fragmentation under automatic writes:

- **Filenames:**
  - `Projects/<repo-dir-name>.md` — matches the exact directory name under `~/Developer/` (e.g., `dotfiles.md`, `agent-skills.md`, `llm-wiki.md`).
  - `Wiki/{Issues,Design,Patterns}/<kebab-case-slug>.md` — descriptive lowercase slugs (e.g., `macos-tcc-local-signing-cert.md`, `zen-tui-stdlib-protocol.md`).
- **Frontmatter for `Wiki/{Issues,Design,Patterns}/*.md`:**
  ```yaml
  ---
  type: issue | design | pattern
  title: "<Human-readable title>"
  status: active | superseded | draft
  confidence: verified | synthesized | hypothesis
  outcome: resolved | worked | failed | mixed
  stack:
    - swift
    - macos
  projects:
    - "[[dotfiles]]"
  sources:
    - "repo:dotfiles/apps/build-app.sh"
  aliases:
    - "<optional alternate name>"
  created: YYYY-MM-DD
  updated: YYYY-MM-DD
  summary: "<One-line takeaway synced into Wiki/index.md>"
  tags:
    - wiki
    - issue
  ---
  ```
  - **Provenance invariant:** Every `Wiki/` note must declare `confidence` and at least one `sources` entry (`repo:<repo>/<path>`, `raw:Wiki/Raw/<file>`, `url:<url>`, or `session:<YYYY-MM-DD>`). Unverified hunches must be marked `confidence: hypothesis`.
  - **Index sync invariant:** `summary` is the single source of truth used by `llm-wiki sync-index` to populate `Wiki/index.md`.
- **Frontmatter extension for `Projects/*.md` (backwards-compatible):**
  - Preserves all existing keys (`status`, `created`, `updated`, `repo`, `local_path`, `tags`).
  - Supports optional `project_type` (`web-app`, `webpage`, `macos-app`, `game`, `tooling`), `stack` (list), and `summary` (1-line string; falls back to the `> [!info] Summary` callout if omitted).
  - Supports a `## What Went Well / What Didn't` section (and cross-links to `Wiki/` notes) so retros stay right on the project hub and surface automatically on `SessionStart`.

### 5.3 Toolkit Repository (`~/Developer/llm-wiki`)

```text
~/Developer/llm-wiki/
├── AGENTS.md                  # Repo rules (verified commands, ownership, done-means, never rules)
├── README.md                  # Overview, installation, CLI reference, Obsidian & agent workflow
├── llm-wiki.md                # Karpathy's original idea file (retained as reference)
├── install.sh                 # Standalone Bash 3.2 installer (no Zen TUI; --plain, --non-interactive, --demo, --uninstall, --vault, --no-git)
├── bin/
│   ├── llm-wiki               # Executable Python 3.9+ CLI entrypoint (symlinked to ~/.local/bin/llm-wiki)
│   └── llm-wiki-doctor        # Read-only health check (symlinked to ~/.config/dotfiles/doctor.d/llm-wiki)
├── lib/
│   └── llm_wiki/              # Python 3.9+ stdlib package
│       ├── __init__.py
│       ├── config.py          # Config & env resolution (vault path, dev dir, budgets)
│       ├── parser.py          # Frontmatter, wikilink, callout, and section extraction
│       ├── index.py           # Deterministic Wiki/index.md sync & Wiki/log.md writer
│       ├── context.py         # Workspace detector, stack inferrer, token-budgeted digest builder
│       ├── lint.py            # Structural linter (links, orphans, schema, index sync, stale projects)
│       ├── vault.py           # Copy-if-missing vault seeder, local git init, locked scoped auto-commit
│       └── cli.py             # CLI subcommand router & Antigravity hook JSON adapters
├── plugin/                    # Native Antigravity plugin (symlinked to ~/.gemini/config/plugins/llm-wiki)
│   ├── plugin.json
│   ├── hooks.json             # SessionStart + PostToolUse (vault-touch marker) + Stop hooks
│   ├── hooks/
│   │   ├── session-start.sh   # Invokes `llm-wiki hook session-start`
│   │   ├── post-tool-use.sh   # Invokes `llm-wiki hook post-tool-use` (marks session if vault touched)
│   │   └── session-stop.sh    # Invokes `llm-wiki hook stop` (locked sync-index + auto-commit if touched)
│   ├── rules/
│   │   └── AGENTS.md          # Always-on rule (<4 KB): auto-read + high-signal auto-write policy
│   └── skills/
│       └── llm-wiki/
│           └── SKILL.md       # Deep workflows: Raw ingest, project sync, retro capture, semantic lint
├── templates/                 # Public-safe seed files (copy-if-missing into vault)
│   ├── Wiki.base
│   ├── SCHEMA.md
│   ├── index.md
│   ├── log.md
│   ├── gitignore
│   └── Templates/
│       ├── Wiki Issue.md
│       ├── Wiki Design.md
│       └── Wiki Pattern.md
└── tests/
    ├── install.test.sh        # Sandboxed temp-$HOME installer, uninstall, doctor, zero-leak tests
    └── test_llm_wiki.py       # Unit/integration tests for parser, index, context, lint, hooks, git commit
```

### 5.4 CLI Specification (`llm-wiki`)

All subcommands accept `--vault <dir>` (defaulting to `$LLM_WIKI_VAULT` → `$OBSIDIAN_VAULT` → `~/.config/llm-wiki/config.json` → `~/Notes`) and `--dev-dir <dir>` (defaulting to `$LLM_WIKI_DEV_DIR` → `~/Developer`).

1. **`llm-wiki init [--no-git]`**
   - Copies missing files from `templates/` into the vault (strictly copy-if-missing).
   - Creates `Wiki/{Issues,Design,Patterns,Raw}/` and `Projects/` if missing.
   - Runs `sync-index`.
   - Unless `--no-git` is set, initializes a local Git repo in the vault if `.git` does not exist, installs `.gitignore` (copy-if-missing; ignores `.obsidian`, `.trash/`, `.DS_Store`), sets repo-local `commit.gpgsign false`, and creates an initial unsigned commit staging the entire non-ignored vault baseline (if no commits exist yet and Git user name/email are configured; otherwise prints a clear note and continues without failing).
2. **`llm-wiki context [--cwd <dir>] [--budget-chars 4000] [--json]`**
   - Resolves whether `cwd` is inside `<dev-dir>/<repo>`, inside `<vault>`, or elsewhere.
   - Infers active stack tags from project frontmatter (if `Projects/<repo>.md` exists) and lightweight repo markers (e.g., `Package.swift`, `*.xcodeproj`, `package.json`, `tsconfig.json`, `Cargo.toml`, `pyproject.toml`, `project.godot`, `install.sh`, `*.swift`).
   - Builds a deterministic, strictly budgeted markdown digest (default ≤ 4,000 chars):
     - **In `<dev-dir>/<repo>`:** Current project summary, Guardrails, `What Went Well / What Didn't`, plus ranked `Wiki/Issues/`, `Wiki/Design/`, and `Wiki/Patterns/` entries matching the project or overlapping stack tags (each shown as `[[slug]]` + path + outcome + 1-line summary), plus pointers to `Wiki/index.md` and `Wiki/SCHEMA.md`.
     - **In `<vault>`:** Compact overview of vault counts, recent `Wiki/log.md` entries, and unread `Inbox/` count.
     - **Outside both:** Short 2-line pointer noting the vault location (`~/Notes/Wiki/index.md`) so non-dev sessions pay near-zero token overhead.
3. **`llm-wiki sync-index [--check]`**
   - Regenerates the auto-managed catalog block inside `Wiki/index.md` (between `<!-- llm-wiki:index:start -->` and `<!-- llm-wiki:index:end -->`) grouped by Projects, Issues, Design References, Patterns, and Raw Sources, sorted deterministically.
   - Preserves any human/agent prose outside the markers.
   - With `--check`, exits `0` if up to date and `1` if drift is detected (no writes).
4. **`llm-wiki lint [--json]`**
   - Deterministic structural health check (zero LLM calls):
     - Broken `[[wikilinks]]` inside `Projects/` and `Wiki/` (resolving against basenames, relative paths, and frontmatter `aliases`).
     - Orphan `Wiki/{Issues,Design,Patterns}/` pages with zero inbound links from other notes (excluding `Wiki/index.md` and `Wiki/log.md`).
     - Missing or invalid required frontmatter fields (`type`, `status`, `confidence`, `sources`, `summary`, `updated`) and invalid enum values.
     - Duplicate titles or colliding `aliases`.
     - `Wiki/index.md` out-of-sync check.
     - Uncataloged repos in `<dev-dir>/` (directories with `.git` or project files lacking `Projects/<name>.md`) reported as informational warnings.
     - `Wiki/Raw/` immutability warning if tracked raw files have uncommitted modifications in Git.
5. **`llm-wiki log <op> <title> [--note <text>]`**
   - Appends `## [YYYY-MM-DD] <op> | <title>` (where `<op>` is one of `ingest`, `sync`, `issue`, `design`, `pattern`, `retro`, `lint`, `query`) plus optional bullet note to `Wiki/log.md`.
6. **`llm-wiki commit [--message <msg>] [--scope auto|all]`**
   - Runs with `-c commit.gpgsign=false` under an advisory file lock (`fcntl.flock` on `<vault>/.git/llm-wiki.lock`) so concurrent agent/subagent turns never race.
   - Default `--scope auto`: stages and commits **only** LLM-managed wiki paths (`Wiki/index.md`, `Wiki/log.md`, `Wiki/SCHEMA.md`, `Wiki/Issues/`, `Wiki/Design/`, `Wiki/Patterns/`, `Projects/`, `Wiki.base`, `Projects.base`, `Templates/Wiki *.md`). Deliberately **excludes** `Wiki/Raw/` (so `lint` can catch accidental edits to immutable raw files and large raw drops aren't silently committed mid-session) as well as human drafts in `Daily/` and `Inbox/`.
   - `--scope all`: stages all non-ignored vault files (for manual user snapshots including `Daily/`, `Inbox/`, `Attachments/`, and new `Wiki/Raw/` drops).
   - No-op with exit `0` if scoped paths are clean or if the vault is not a Git repo.
7. **`llm-wiki hook session-start` / `llm-wiki hook post-tool-use` / `llm-wiki hook stop`**
   - **`session-start`:** Reads Antigravity `SessionStart` stdin JSON (`cwd`, `workspacePaths`), runs `context`, and emits `{"injectSteps": [{"systemMessage": {"systemMessage": "<digest>"}}]}` (or `{}` if disabled/empty/error).
   - **`post-tool-use`:** Matched in `hooks.json` on `write_file|edit_file|run_command`. Fast (<15 ms) check: if `toolCall.args` references the resolved vault path (or `~/Notes` or `llm-wiki log`/`init`/`sync-index`), writes a tiny marker file `<artifactDirectoryPath>/scratch/.llm-wiki-touched` (falling back to `${TMPDIR:-/tmp}/llm-wiki-touched-<conversationId>` if `artifactDirectoryPath` is absent). Always outputs `{}`.
   - **`stop`:** Reads Antigravity `Stop` stdin JSON. Only proceeds when `terminationReason == "NO_TOOL_CALL"`, `continuationActive` is false, **and** either (a) the session's `.llm-wiki-touched` marker exists or (b) `cwd` is inside `<vault>`. Acquires the vault lock, checks whether `--scope auto` paths are dirty, and if so runs `sync-index` + `commit --scope auto --message "wiki(auto): <workspace> (<date>)"`, removes the marker, and prints `{}`. Never returns `"decision": "continue"`, never commits in-progress human edits during unrelated chats/subagent runs, and always fails open on error.

### 5.5 Automatic Write Policy (`plugin/rules/AGENTS.md`)

Because writes are fully automatic, `plugin/rules/AGENTS.md` (kept concise, ~2.5–3.5 KB) establishes strict behavioral rules:

- **Automatic Read:** Treat the `SessionStart` wiki digest as active prior knowledge. Before implementing a non-trivial feature, picking a visual/UI direction, or debugging a familiar stack error, read any relevant linked note in `~/Notes/Wiki/` or `~/Notes/Projects/` and verify exact technical details against `repo:`/`raw:` sources when precision matters.
- **Automatic Write Triggers (write directly—no confirmation needed—only when signal bar is met):**
  1. **Solved a non-obvious issue / platform trap / subtle bug** → create or update `Wiki/Issues/<slug>.md` (root cause, fix, prevention, `sources`, `projects`, `stack`).
  2. **Established, evaluated, or rejected a visual/design style, palette, layout, or UI/game reference** → create or update `Wiki/Design/<slug>.md` (what it looks/feels like, `outcome: worked|failed|mixed`, why, optional `Attachments/` link).
  3. **Completed a significant feature, refactor, or experiment with clear lessons** → update `Projects/<repo>.md` (`What Went Well / What Didn't` + `updated` date) and, when broadly reusable, distill into `Wiki/Patterns/<slug>.md`.
  4. **Worked in a `~/Developer/<repo>` that has no `Projects/<repo>.md` yet** → create a concise starter `Projects/<repo>.md` matching the existing project structure.
  5. **User drops reference material into `Wiki/Raw/` or asks to ingest a source** → invoke the `llm-wiki` skill workflow without ever editing files inside `Wiki/Raw/`.
- **Strict Anti-Slop Guardrails:**
  - Never auto-write for typos, minor formatting, routine dependency bumps, or generic textbook facts already obvious without project context.
  - Prefer **updating an existing note** over creating near-duplicates (check `Wiki/index.md` first).
  - Keep wiki notes crisp (target 30–100 lines), cite `sources`, set `confidence`, append a 1-line entry via `llm-wiki log`, and never write secrets or credentials.
  - Never edit `Daily/` or `Inbox/` automatically unless explicitly asked.

### 5.6 Installer, Coexistence & Health Checks

- **`install.sh`** (standalone Bash 3.2 script—no vendored Zen TUI; keeps the repo lean):
  - Symlinks `~/.local/bin/llm-wiki -> <repo>/bin/llm-wiki`.
  - Symlinks `~/.gemini/config/plugins/llm-wiki -> <repo>/plugin` (if `~/.gemini` exists; never touches sibling plugins or `~/.gemini/config/config.json`).
  - Optionally symlinks `~/.claude/skills/llm-wiki -> <repo>/plugin/skills/llm-wiki` if `~/.claude` exists and `~/.agents/skills/llm-wiki -> <repo>/plugin/skills/llm-wiki` if `~/.codex` or `~/.agents/skills` exists (per-skill symlinks only, never parent `skills/` dirs).
  - Registers `~/.config/dotfiles/doctor.d/llm-wiki -> <repo>/bin/llm-wiki-doctor`.
  - Runs `llm-wiki init` against the target vault (copy-if-missing + local Git init unless `--no-git`).
  - Archives any colliding non-owned files/symlinks under `~/.local/state/llm-wiki/backup/<timestamp>/`.
  - `--uninstall` removes only symlinks owned by `llm-wiki`; **never deletes `~/Notes` or any user notes**.
  - `--demo` prints a plain zero-write preview of all actions; `--plain` / `--non-interactive` keep scripting parity with sibling repos.
- **`bin/llm-wiki-doctor`:** Read-only check verifying CLI symlink, Antigravity plugin symlink (and warning if disabled in `~/.gemini/config/config.json`), optional sibling agent skill symlinks, vault structure, Git repo status, and `llm-wiki lint` summary (exit `0` clean, exit `1` on warnings, matching `agent-skills-doctor` output format).

---

## 6. Explicit Calls Made in This Design

*(Defaults settled here—flag any you want changed before implementation)*

1. **Symlink-only Antigravity plugin (no `config.json` writes):** `~/.gemini/config/plugins/llm-wiki` is discovered and enabled by default without mutating `~/.gemini/config/config.json`; `agy plugin disable/enable llm-wiki` works natively, and `llm-wiki-doctor` warns if disabled.
2. **Standalone plain-Bash `install.sh` (no vendored Zen TUI):** Skips vendoring the 122 KB `install-tui.py` from `dotfiles`/`agent-skills` since `llm-wiki` only sets up a few symlinks + vault init; keeps `--demo`, `--plain`, `--non-interactive`, and `--uninstall` flags.
3. **Vault Git boundaries (`.obsidian` ignored, `Wiki/Raw/` excluded from auto-commits, full baseline on `init`):** `~/Notes/.gitignore` ignores `.obsidian` (symlinked to `dotfiles`), `.trash/`, and `.DS_Store`. `llm-wiki init` commits the current clean vault baseline once; `Stop` auto-commits (`--scope auto`) stage **only** LLM-owned paths (`Wiki/{index.md,log.md,SCHEMA.md,Issues,Design,Patterns}`, `Projects/`, `*.base`, `Templates/Wiki *.md`), excluding `Wiki/Raw/` (so `lint` catches accidental raw edits) as well as personal `Daily/` and `Inbox/` drafts.
4. **Unsigned local vault auto-commits (`commit.gpgsign=false`):** Disables SSH signing for `~/Notes` local auto-commits so headless `Stop` hooks never hang or fail silently on `ssh-agent`/Keychain.
5. **Write-gated, locked `Stop` hook (via `PostToolUse` touch marker):** A lightweight `PostToolUse` hook records when an agent session touches the vault, and `Stop` acquires a file lock and only runs `sync-index` + auto-commit when that session actually wrote to the vault (or ran inside `~/Notes`)—preventing subagents or unrelated chats from racing or sweeping up in-progress human edits in Obsidian.
6. **Non-blocking `Stop` hook & workspace-scoped `SessionStart`:** `Stop` never forces extra agent turns (`{}` only). `SessionStart` injects the full project + stack digest inside `~/Developer/*` and `~/Notes`, and only a 2-line pointer elsewhere.
7. **Live rollout + day-one seeding in `~/Notes`:** Implementation includes running `./install.sh` live (after sandbox tests pass), creating `Projects/llm-wiki.md`, distilling 2–3 starter `Wiki/` notes from `dotfiles.md` and `agent-skills.md`, and adding `project_type`/`stack` frontmatter + backlinks to those two live project notes (without inventing retros or touching public `dotfiles/obsidian-vault/`) so `llm-wiki-doctor` starts green.

---

## 7. Left to the Builder

- Exact hand-rolled YAML frontmatter & Markdown parser implementation details (keeping stdlib-only, Python 3.9+ compatible, handling quoted strings, lists, wikilinks inside YAML strings, and preserving arbitrary note bodies).
- Exact stack-inference marker table (`Package.swift`, `package.json`, `project.godot`, `Cargo.toml`, `pyproject.toml`, etc.) and ranking heuristic in `context.py`.
- Exact wording and formatting of `plugin/rules/AGENTS.md`, `plugin/skills/llm-wiki/SKILL.md`, `templates/SCHEMA.md`, and `templates/Wiki.base` (subject to the <4 KB rule budget, Obsidian Bases YAML rules, and signal-quality guardrails above).
- Exact CLI flag ergonomics and error messages, plus comprehensive fixture test cases in `tests/test_llm_wiki.py` and `tests/install.test.sh`.
