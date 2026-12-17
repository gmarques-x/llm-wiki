# llm-wiki

## Project
Public-safe companion toolkit for maintaining a compounding developer wiki inside an Obsidian vault (`~/Notes` by default): stdlib Python 3.9+ CLI, native Antigravity plugin (`SessionStart`, `PostToolUse`, `Stop` hooks + always-on memory rule + `SKILL.md` playbook), standalone Bash 3.2 installer, and read-only doctor check.

- Entrypoints: `install.sh`, `bin/llm-wiki`, `bin/llm-wiki-doctor`
- Core library: `lib/llm_wiki/` (`config.py`, `parser.py`, `index.py`, `context.py`, `lint.py`, `vault.py`, `cli.py`)
- Antigravity plugin: `plugin/` (`plugin.json`, `hooks.json`, `hooks/*.sh`, `rules/AGENTS.md`, `skills/llm-wiki/SKILL.md`)
- Vault seeds: `templates/` (copied only if missing into target vault)
- Bonding seam: registers `~/.config/dotfiles/doctor.d/llm-wiki` for `dotfiles` (`dots-doctor`)

## Commands
Safe read-only and sandboxed verification commands:
- Syntax-check shell and Python files:
  `bash -n install.sh bin/llm-wiki-doctor plugin/hooks/*.sh tests/install.test.sh && python3 -m py_compile bin/llm-wiki lib/llm_wiki/*.py tests/test_llm_wiki.py`
- Run Python unit & integration tests (sandboxed temp directories):
  `python3 -m unittest discover -s tests -v`
- Run sandboxed installer, doctor, uninstall, and zero-leak tests (temp `$HOME`):
  `bash tests/install.test.sh`
- Run read-only health check against current `$HOME`:
  `bash bin/llm-wiki-doctor`
- Preview installer actions with zero filesystem writes:
  `./install.sh --demo`
- Validate Antigravity plugin manifest & hooks:
  `agy plugin validate --strict plugin`

## Ownership
- `lib/llm_wiki/` and `bin/llm-wiki`: Python 3.9+ stdlib-only CLI, parser, index sync, context digest, linter, and hook adapters
- `plugin/`: Antigravity plugin (`rules/AGENTS.md` kept `< 4 KB`, root `hooks.json`, fail-open Bash 3.2 hook wrappers, portable `skills/llm-wiki/SKILL.md`)
- `templates/`: public-safe copy-if-missing vault templates (`Wiki.base`, `SCHEMA.md`, `index.md`, `log.md`, `gitignore`, `Templates/Wiki *.md`)
- `install.sh`, `bin/llm-wiki-doctor`, `tests/install.test.sh`: standalone Bash 3.2 installer, read-only health check, and sandboxed installer suite

## Done means
- `python3 -m unittest discover -s tests -v` passes with 0 failures (including `/usr/bin/python3` compatibility).
- `bash tests/install.test.sh` passes with 0 failures (install, idempotency, backup on collision, doctor health/warning checks, uninstall preserving siblings and vault, zero-leak scan, and `agy plugin validate --strict plugin`).
- `bash -n` and `python3 -m py_compile` succeed on all shell and Python files.
- Zero secrets, personal notes, or hardcoded `/Users/...` home paths exist in tracked files.

## Never
- Never symlink parent `plugins/` or `skills/` directories — always link per-plugin (`~/.gemini/config/plugins/llm-wiki`) or per-skill (`~/.claude/skills/llm-wiki`, `~/.agents/skills/llm-wiki`) so sibling toolkits coexist.
- Never edit `~/.gemini/config/config.json` from `install.sh` or `bin/llm-wiki-doctor`.
- Never delete `~/Notes` or overwrite existing user vault files during `install.sh`, `--uninstall`, or `llm-wiki init`.
- Never let automated `Stop` commits sign via SSH (`commit.gpgsign=false`) or auto-stage `Wiki/Raw/`, `Daily/`, `Inbox/`, or `.obsidian`.
- Never commit `.env*`, API keys, tokens, personal notes, or machine-specific `/Users/...` paths, and never `git push` unless explicitly requested.
