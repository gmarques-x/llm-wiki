# LLM Wiki Schema & Vault Conventions

This vault stores compounding technical memory across `Projects/` and `Wiki/`.

## Folder Roles

- `Projects/<repo-dir-name>.md`: Hub note for each active repository (exact directory name match).
- `Wiki/Issues/<kebab-case-slug>.md`: Past bugs, platform traps, root causes, and verified fixes.
- `Wiki/Design/<kebab-case-slug>.md`: Visual styles, palettes, typography, UI/game references, and what worked or didn't.
- `Wiki/Patterns/<kebab-case-slug>.md`: Reusable architectures, conventions, and "use when / avoid when" guidance.
- `Wiki/Raw/`: Immutable clipped specs, benchmarks, and source material. **Agents must never edit `Wiki/Raw/` files.**
- `Wiki/index.md`: Auto-synced categorized catalog of `Projects/` and `Wiki/`.
- `Wiki/log.md`: Append-only chronological activity log.
- `Daily/` and `Inbox/`: Human notes and quick captures (untouched by automated commits).

## Naming Rules

- `Projects/<repo-dir-name>.md` must match the repository directory name under your dev root.
- `Wiki/{Issues,Design,Patterns}/<kebab-case-slug>.md` uses lowercase descriptive kebab-case filenames.

## Wiki Note Frontmatter

Every note under `Wiki/{Issues,Design,Patterns}/` uses this schema:

```yaml
---
type: issue | design | pattern
title: "<Human-readable title>"
status: active | superseded | draft
confidence: verified | synthesized | hypothesis
outcome: resolved | worked | failed | mixed
stack:
  - swift
projects:
  - "[[example-project]]"
sources:
  - "repo:example-project/path/to/file"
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

## Provenance & Confidence

- **Every `Wiki/` note must declare `confidence` and a non-empty `sources` list.**
  - `verified`: Directly observed in code, tests, logs, or reproduction.
  - `synthesized`: Distilled from multiple notes or `Wiki/Raw/` sources.
  - `hypothesis`: Unverified working theory; flag clearly until confirmed.
- Valid `sources` prefixes: `repo:<repo>/<path>`, `raw:Wiki/Raw/<file>`, `url:<url>`, or `session:<YYYY-MM-DD>`.
- `summary` is the single source of truth for `Wiki/index.md`.

## Projects Frontmatter Extensions

`Projects/*.md` notes keep existing keys and support optional `project_type`, `stack`, `summary` (falling back to a `> [!info] Summary` callout), and a `## What Went Well / What Didn't` section for retros.
