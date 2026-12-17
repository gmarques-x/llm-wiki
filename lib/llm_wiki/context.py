"""Workspace mode detection, stack inference, and budgeted context digest builder."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llm_wiki.config import WikiConfig
from llm_wiki.parser import Note, extract_callout, extract_section, extract_summary_callout, parse_note

_SKIP_DIRS = frozenset({".git", "node_modules", ".build"})

_EXACT_MARKERS: dict[str, tuple[str, ...]] = {
    "Package.swift": ("swift", "macos"),
    "package.json": ("web", "node"),
    "tsconfig.json": ("typescript",),
    "index.html": ("web",),
    "project.godot": ("game", "godot"),
    "Cargo.toml": ("rust",),
    "go.mod": ("go",),
    "pyproject.toml": ("python",),
    "requirements.txt": ("python",),
    "install.sh": ("shell",),
}

_GLOB_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("*.xcodeproj", ("swift", "macos")),
    ("vite.config.*", ("web",)),
    ("next.config.*", ("web",)),
    ("*.py", ("python",)),
    ("*.sh", ("shell",)),
)

_WIKI_CATEGORIES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("Projects", ("Projects",), True),
    ("Issues", ("Wiki", "Issues"), True),
    ("Design", ("Wiki", "Design"), True),
    ("Patterns", ("Wiki", "Patterns"), True),
    ("Raw", ("Wiki", "Raw"), False),
    ("Inbox", ("Inbox",), False),
)


@dataclass
class _RankedNote:
    note: Note
    score: int
    updated: str
    title: str
    summary: str
    kind: str
    status: str
    confidence: str


def _collapse_ws(value: str) -> str:
    return " ".join(value.split())


def _is_within(path: Path, parent: Path) -> bool:
    return path == parent or path.is_relative_to(parent)


def _match_marker(name: str, tags: list[str], seen: set[str]) -> None:
    matched: list[str] = []
    if name in _EXACT_MARKERS:
        matched.extend(_EXACT_MARKERS[name])
    for pattern, pattern_tags in _GLOB_MARKERS:
        if fnmatch.fnmatch(name, pattern):
            matched.extend(pattern_tags)
    for tag in matched:
        if tag not in seen:
            seen.add(tag)
            tags.append(tag)


def infer_repo_stack(repo_dir: Path) -> list[str]:
    """Infer technology stack tags from top-level entries and 1-level subdirectories."""
    if not repo_dir.is_dir():
        return []

    tags: list[str] = []
    seen: set[str] = set()

    try:
        top_entries = sorted(repo_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return []

    for entry in top_entries:
        _match_marker(entry.name, tags, seen)

    for entry in top_entries:
        if not entry.is_dir():
            continue
        if entry.name in _SKIP_DIRS or entry.name.endswith(".xcodeproj"):
            continue
        try:
            sub_entries = sorted(entry.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for sub in sub_entries:
            _match_marker(sub.name, tags, seen)

    return tags


def _list_files(root: Path, markdown_only: bool) -> list[Path]:
    if not root.is_dir():
        return []
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if markdown_only and path.suffix.lower() != ".md":
            continue
        files.append(path)
    files.sort()
    return files


def _vault_counts(vault: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for label, parts, md_only in _WIKI_CATEGORIES:
        counts[label] = len(_list_files(vault.joinpath(*parts), markdown_only=md_only))
    return counts


def _normalize_str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v is not None and str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalize_project_ref(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("[[") and cleaned.endswith("]]"):
        cleaned = cleaned[2:-2]
    cleaned = cleaned.split("|", 1)[0].split("#", 1)[0].strip()
    if "/" in cleaned:
        cleaned = cleaned.rsplit("/", 1)[-1]
    if cleaned.lower().endswith(".md"):
        cleaned = cleaned[:-3]
    return cleaned.strip().lower()


def _find_project_note(vault: Path, repo: str) -> Note | None:
    projects_dir = vault / "Projects"
    if not projects_dir.is_dir():
        return None
    exact = projects_dir / f"{repo}.md"
    target_path: Path | None = exact if exact.is_file() else None
    if target_path is None:
        repo_lower = repo.lower()
        for candidate in sorted(projects_dir.glob("*.md")):
            if candidate.stem.lower() == repo_lower:
                target_path = candidate
                break
    if target_path is None:
        return None
    try:
        return parse_note(target_path, vault)
    except (OSError, UnicodeDecodeError):
        return None


def _rank_wiki_notes(vault: Path, repo: str, stack_tags: set[str]) -> list[_RankedNote]:
    repo_lower = repo.lower()
    ranked: list[_RankedNote] = []

    for sub in ("Issues", "Design", "Patterns"):
        root = vault / "Wiki" / sub
        for path in _list_files(root, markdown_only=True):
            try:
                note = parse_note(path, vault)
            except (OSError, UnicodeDecodeError):
                continue

            fm = note.frontmatter
            proj_refs = {_normalize_project_ref(p) for p in _normalize_str_list(fm.get("projects"))}
            direct_project_match = 1 if repo_lower in proj_refs else 0

            note_stack = {s.lower() for s in _normalize_str_list(fm.get("stack"))}
            stack_overlap = len(stack_tags & note_stack)

            status = str(fm.get("status") or "").strip().lower()
            active_bonus = 1 if status == "active" else 0
            score = direct_project_match * 10 + stack_overlap * 3 + active_bonus

            raw_updated = fm.get("updated") or fm.get("created") or ""
            updated = _collapse_ws(str(raw_updated))
            raw_title = fm.get("title")
            title = _collapse_ws(str(raw_title)) if raw_title and str(raw_title).strip() else note.stem

            raw_summary = fm.get("summary")
            summary = _collapse_ws(str(raw_summary)) if raw_summary and str(raw_summary).strip() else ""
            if not summary:
                summary = _collapse_ws(extract_summary_callout(note.body))

            kind = str(fm.get("type") or sub.rstrip("s").lower()).strip().lower()
            confidence = str(fm.get("confidence") or "").strip().lower()

            ranked.append(
                _RankedNote(
                    note=note,
                    score=score,
                    updated=updated,
                    title=title,
                    summary=summary,
                    kind=kind,
                    status=status,
                    confidence=confidence,
                )
            )

    ranked.sort(key=lambda item: item.note.rel_path)
    ranked.sort(key=lambda item: (item.score, item.updated), reverse=True)
    return ranked


def _clip_text(text: str, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False
    if max_chars <= 3:
        return text[:max_chars], True
    cut = text[: max_chars - 3]
    nl = cut.rfind("\n")
    if nl > max_chars // 2:
        cut = cut[:nl]
    return cut.rstrip() + "...", True


def _format_wiki_item(item: _RankedNote) -> str:
    rel_no_ext = (
        item.note.rel_path[:-3]
        if item.note.rel_path.lower().endswith(".md")
        else item.note.rel_path
    )
    meta_parts = [p for p in (item.kind, item.status, item.confidence, item.updated) if p]
    meta = f" ({', '.join(meta_parts)})" if meta_parts else ""
    summary = item.summary
    if len(summary) > 180:
        summary = summary[:177].rstrip() + "..."
    summary_part = f": {summary}" if summary else ""
    return f"- [[{rel_no_ext}|{item.title}]]{meta}{summary_part}"


def _build_outside_digest(vault: Path, budget: int) -> tuple[str, bool]:
    counts = _vault_counts(vault)
    cap = min(budget, 300)
    text = (
        f"# LLM Wiki\n"
        f"Mode: outside | Vault: {vault}\n"
        f"Counts: {counts['Projects']} projects, {counts['Issues']} issues, "
        f"{counts['Design']} design, {counts['Patterns']} patterns\n"
        f"See `Wiki/index.md` and `Wiki/SCHEMA.md`."
    )
    if len(text) <= cap:
        return text, False
    compact = (
        f"# LLM Wiki (outside)\n"
        f"Projects: {counts['Projects']}, Issues: {counts['Issues']}, "
        f"Design: {counts['Design']}, Patterns: {counts['Patterns']}.\n"
        f"See `Wiki/index.md` & `Wiki/SCHEMA.md`."
    )
    if len(compact) <= cap:
        return compact, False
    clipped, _ = _clip_text(compact, cap)
    return clipped, len(compact) > budget


def _extract_recent_log_entries(vault: Path, limit: int = 8) -> list[str]:
    log_path = vault / "Wiki" / "log.md"
    if not log_path.is_file():
        return []
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []

    entries: list[list[str]] = []
    current: list[str] | None = None
    for line in lines:
        if line.startswith("## ["):
            if current is not None:
                entries.append(current)
            current = [line.strip()]
        elif current is not None:
            stripped = line.strip()
            if stripped and stripped != "---":
                current.append(stripped)
    if current is not None:
        entries.append(current)

    recent = entries[-limit:]
    recent.reverse()
    return ["\n".join(block) for block in recent]


def _build_vault_digest(vault: Path, budget: int) -> tuple[str, bool]:
    counts = _vault_counts(vault)
    header = f"# LLM Wiki Context (Vault Mode)\nVault: {vault}"
    counts_sec = (
        "## Vault Counts\n"
        f"- Projects: {counts['Projects']}\n"
        f"- Issues: {counts['Issues']}\n"
        f"- Design: {counts['Design']}\n"
        f"- Patterns: {counts['Patterns']}\n"
        f"- Raw: {counts['Raw']}\n"
        f"- Inbox: {counts['Inbox']}"
    )
    pointers_sec = "## References\n- `Wiki/index.md` | `Wiki/SCHEMA.md` | `Wiki/log.md`"

    entries = _extract_recent_log_entries(vault, limit=8)
    truncated = False

    base_parts = [header, counts_sec]
    prefix = "\n\n".join(base_parts)
    reserved_tail = "\n\n" + pointers_sec
    remaining = budget - len(prefix) - len(reserved_tail)

    log_lines: list[str] = []
    if entries and remaining > len("\n\n## Recent Log"):
        used = len("\n\n## Recent Log")
        for entry in entries:
            addition = "\n" + entry
            if used + len(addition) <= remaining:
                log_lines.append(entry)
                used += len(addition)
            else:
                truncated = True
                break

    parts = [header, counts_sec]
    if log_lines:
        parts.append("## Recent Log\n" + "\n".join(log_lines))
    elif entries:
        truncated = True
    if len("\n\n".join(parts)) + len(reserved_tail) <= budget:
        parts.append(pointers_sec)
    else:
        truncated = True

    result = "\n\n".join(parts)
    if len(result) > budget:
        result, did_clip = _clip_text(result, budget)
        truncated = truncated or did_clip
    return result, truncated


def _merge_stacks(inferred: list[str], proj_stack: list[str]) -> list[str]:
    merged: dict[str, str] = {}
    for tag in [*inferred, *proj_stack]:
        cleaned = tag.strip()
        if cleaned:
            merged.setdefault(cleaned.lower(), cleaned)
    return sorted(merged.values(), key=str.lower)


def _build_project_digest(
    vault: Path,
    repo: str,
    stack: list[str],
    budget: int,
) -> tuple[str, bool, list[str]]:
    proj_note = _find_project_note(vault, repo)
    proj_stack: list[str] = []
    summary = ""
    guardrails = ""
    retro = ""

    if proj_note is not None:
        fm = proj_note.frontmatter
        proj_stack = _normalize_str_list(fm.get("stack"))
        raw_summary = fm.get("summary")
        summary = _collapse_ws(str(raw_summary)) if raw_summary and str(raw_summary).strip() else ""
        if not summary:
            summary = _collapse_ws(extract_summary_callout(proj_note.body))
        guardrails = extract_section(proj_note.body, "Guardrails")
        if not guardrails:
            guardrails = extract_callout(proj_note.body, "Guardrails")
        retro = extract_section(proj_note.body, "What Went Well / What Didn't")

    merged_stack = _merge_stacks(stack, proj_stack)
    stack_display = ", ".join(merged_stack) if merged_stack else "unknown"
    header = f"# LLM Wiki Context: {repo}\nMode: project | Stack: {stack_display} | Vault: {vault}"

    project_blocks: list[str] = []
    if proj_note is None:
        project_blocks.append(f"## Project: {repo}\n_Uncataloged repository (no `Projects/{repo}.md` note yet)._")
    else:
        lines = [f"## Project: {repo}"]
        if summary:
            lines.append(f"Summary: {summary}")
        project_blocks.append("\n".join(lines))
        if guardrails:
            project_blocks.append(f"### Guardrails\n{guardrails}")
        if retro:
            project_blocks.append(f"### What Went Well / What Didn't\n{retro}")

    pointers_sec = "## References\n- `Wiki/index.md` | `Wiki/SCHEMA.md` | `Wiki/log.md`"

    truncated = False
    sections: list[str] = [header]
    for block in project_blocks:
        candidate = "\n\n".join(sections + [block])
        if len(candidate) <= budget:
            sections.append(block)
        else:
            avail = budget - len("\n\n".join(sections)) - 2
            if avail > 20:
                clipped, _ = _clip_text(block, avail)
                sections.append(clipped)
            truncated = True
            break

    ranking_stack = {s.lower() for s in stack} | {s.lower() for s in proj_stack}
    ranked_notes = _rank_wiki_notes(vault, repo, ranking_stack)

    current_len = len("\n\n".join(sections))
    include_pointers = (current_len + 2 + len(pointers_sec)) <= budget
    reserved_tail = (2 + len(pointers_sec)) if include_pointers else 0
    remaining = budget - current_len - reserved_tail

    wiki_heading = "## Relevant Wiki Notes"
    if ranked_notes and remaining > len(wiki_heading) + 4:
        wiki_lines: list[str] = [wiki_heading]
        used = len(wiki_heading)
        omitted = 0
        for idx, item in enumerate(ranked_notes):
            line = _format_wiki_item(item)
            if used + 1 + len(line) <= remaining:
                wiki_lines.append(line)
                used += 1 + len(line)
            else:
                omitted = len(ranked_notes) - idx
                truncated = True
                break
        if omitted > 0:
            note_line = f"_... ({omitted} more wiki notes omitted; see Wiki/index.md)_"
            if used + 1 + len(note_line) <= remaining:
                wiki_lines.append(note_line)
        if len(wiki_lines) > 1:
            sections.append("\n".join(wiki_lines))
        elif ranked_notes:
            truncated = True
    elif ranked_notes:
        truncated = True

    if include_pointers:
        candidate_with_ptr = "\n\n".join(sections + [pointers_sec])
        if len(candidate_with_ptr) <= budget:
            sections.append(pointers_sec)

    result = "\n\n".join(sections)
    if len(result) > budget:
        result, did_clip = _clip_text(result, budget)
        truncated = truncated or did_clip
    return result, truncated, merged_stack


def build_context(
    config: WikiConfig,
    cwd: Path,
    budget_chars: int | None = None,
) -> dict[str, Any]:
    """Build a workspace-matched context digest within budget_chars."""
    budget = (
        budget_chars
        if (budget_chars is not None and budget_chars > 0)
        else config.budget_chars
    )
    resolved_vault = config.vault.expanduser().resolve(strict=False)
    resolved_dev = config.dev_dir.expanduser().resolve(strict=False)
    resolved_cwd = cwd.expanduser().resolve(strict=False)

    if _is_within(resolved_cwd, resolved_vault):
        markdown, truncated = _build_vault_digest(resolved_vault, budget)
        return {
            "mode": "vault",
            "repo": None,
            "stack": [],
            "markdown": markdown,
            "truncated": truncated,
        }

    if resolved_cwd != resolved_dev and resolved_cwd.is_relative_to(resolved_dev):
        repo = resolved_cwd.relative_to(resolved_dev).parts[0]
        repo_dir = resolved_dev / repo
        inferred_stack = infer_repo_stack(repo_dir)
        markdown, truncated, merged_stack = _build_project_digest(
            resolved_vault, repo, inferred_stack, budget
        )
        return {
            "mode": "project",
            "repo": repo,
            "stack": merged_stack,
            "markdown": markdown,
            "truncated": truncated,
        }

    markdown, truncated = _build_outside_digest(resolved_vault, budget)
    return {
        "mode": "outside",
        "repo": None,
        "stack": [],
        "markdown": markdown,
        "truncated": truncated,
    }
