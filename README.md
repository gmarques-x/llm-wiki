# llm-wiki

A persistent, compounding developer wiki toolkit for Obsidian (`~/Notes` by default) with zero-dependency Python tooling and automatic read/write agent integration.

## Overview

`llm-wiki` bridges your local repositories (`~/Developer/<repo>`) and a single unified Obsidian vault (`~/Notes`):

- **Automatic read (`SessionStart`):** Detects the current repository and tech stack, then injects a character-budgeted digest of the matching `Projects/<repo>.md` hub note plus relevant `Wiki/{Issues,Design,Patterns}/` entries.
- **High-signal automatic write (`rules/AGENTS.md` + `SKILL.md`):** Guides agents to record non-obvious bugs, visual/design references, project retros, and reusable patterns without noisy commit-log bloat or edits to immutable `Wiki/Raw/` sources.
- **Deterministic sync & safe auto-commit (`PostToolUse` + `Stop`):** Tracks whether a session touched the vault, locks concurrent writes with `fcntl.flock`, updates `Wiki/index.md`, and commits only LLM-managed wiki paths with `commit.gpgsign=false` (leaving `Daily/`, `Inbox/`, `Wiki/Raw/`, and `.obsidian` untouched).

## Architecture

```text
~/Developer/llm-wiki/          (public-safe toolkit repo)
├── install.sh                 Standalone Bash 3.2 installer (--demo, --uninstall)
├── bin/
│   ├── llm-wiki               Python 3.9+ stdlib CLI entrypoint
│   └── llm-wiki-doctor        Read-only health check (dots-doctor compatible)
├── lib/llm_wiki/              Config, parser, index sync, context, lint, vault, CLI
├── plugin/                    Native Antigravity plugin + portable SKILL.md
└── templates/                 Copy-if-missing vault seeds (Wiki.base, SCHEMA.md, etc.)
```

Target vault layout (`$LLM_WIKI_VAULT` → `$OBSIDIAN_VAULT` → `~/.config/llm-wiki/config.json` → `~/Notes`):

```text
~/Notes/
├── Projects/<repo>.md         Per-repo project hubs (with optional retro & stack metadata)
├── Wiki.base                  Core Obsidian Bases views (All Wiki, Issues, Design Refs, Patterns)
└── Wiki/
    ├── SCHEMA.md              Frontmatter, naming, and provenance rules
    ├── index.md               Auto-synced categorized catalog
    ├── log.md                 Append-only chronological activity log
    ├── Issues/                Past bugs, platform traps, root causes, and fixes
    ├── Design/                UI/visual references and worked/failed notes
    ├── Patterns/              Reusable cross-project patterns
    └── Raw/                   Immutable clipped specs & references (read-only to agents)
```

## Installation & Uninstallation

Preview planned symlinks and vault initialization without modifying any files:

```bash
./install.sh --demo
```

Install non-destructively (creates symlinks, copies missing templates into the vault, and initializes a local unsigned Git repo in the vault unless `--no-git` is passed):

```bash
./install.sh
```

Options:
- `--demo`: Zero-write dry-run preview.
- `--plain` / `--non-interactive`: Plain output with no prompts.
- `--vault DIR` / `--dev-dir DIR`: Override target vault or developer root for `init`.
- `--no-git`: Skip Git initialization in the target vault.
- `--uninstall`: Remove **only** symlinks owned by `llm-wiki` (`~/.local/bin/llm-wiki`, `~/.gemini/config/plugins/llm-wiki`, `~/.claude/skills/llm-wiki`, `~/.agents/skills/llm-wiki`, `~/.config/dotfiles/doctor.d/llm-wiki`). Never deletes `~/Notes` or sibling plugins/skills.

Existing non-owned files at symlink destinations are backed up under `~/.local/state/llm-wiki/backup/<timestamp>/`.

## CLI Reference

All subcommands accept `--vault <dir>` and `--dev-dir <dir>`:

- `llm-wiki init [--no-git]`: Copy missing seed templates, sync `Wiki/index.md`, and optionally initialize local Git with `commit.gpgsign=false`.
- `llm-wiki context [--cwd DIR] [--budget-chars 4000] [--json]`: Build the workspace-aware, character-budgeted markdown digest.
- `llm-wiki sync-index [--check]`: Regenerate the marker-delimited catalog in `Wiki/index.md` (`--check` exits `1` on drift without writing).
- `llm-wiki lint [--json]`: Check broken `[[wikilinks]]`, orphan `Wiki/` pages, frontmatter provenance (`confidence`, `sources`, `summary`, `updated`), duplicate titles/aliases, `Wiki/index.md` sync, uncataloged repos, and uncommitted edits to `Wiki/Raw/`.
- `llm-wiki log <op> <title> [--note TEXT]`: Append `## [YYYY-MM-DD] <op> | <title>` to `Wiki/log.md` (`op` in `ingest`, `sync`, `issue`, `design`, `pattern`, `retro`, `lint`, `query`).
- `llm-wiki commit [--message MSG] [--scope auto|all]`: Acquire vault lock and commit with `commit.gpgsign=false` (`auto` stages only LLM-managed wiki/project paths; `all` snapshots all non-ignored files).
- `llm-wiki hook {session-start,post-tool-use,stop}`: Antigravity lifecycle hook adapters.

## Obsidian Bases & Antigravity Plugin

- **Obsidian Bases (`Wiki.base`):** Uses native Obsidian core plugins only (`bases`, `graph`, `backlink`, `properties`, `templates`) with four preconfigured table views (`All Wiki`, `Issues`, `Design Refs`, `Patterns`).
- **Antigravity Plugin:** Linked at `~/.gemini/config/plugins/llm-wiki` without editing `~/.gemini/config/config.json`. Manage anytime with `agy plugin list` or `agy plugin disable/enable llm-wiki`.
- **Health Check:** Run `bash bin/llm-wiki-doctor` (or via `dots-doctor`) for a read-only check of CLI/plugin/skill symlinks, `config.json` enablement, vault schema, Git signing state, and `llm-wiki lint --json`.
