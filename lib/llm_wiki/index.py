"""Deterministic Wiki/index.md synchronization and Wiki/log.md management."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from llm_wiki.parser import extract_summary_callout, parse_note

INDEX_START = "<!-- llm-wiki:index:start -->"
INDEX_END = "<!-- llm-wiki:index:end -->"
VALID_LOG_OPS: tuple[str, ...] = (
    "ingest",
    "sync",
    "issue",
    "design",
    "pattern",
    "retro",
    "lint",
    "query",
)

_CATEGORIES: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    ("Projects", "projects", ("Projects",), True),
    ("Issues", "issues", ("Wiki", "Issues"), True),
    ("Design References", "design", ("Wiki", "Design"), True),
    ("Patterns", "patterns", ("Wiki", "Patterns"), True),
    ("Raw Sources", "raw", ("Wiki", "Raw"), False),
)


def _collapse_ws(value: str) -> str:
    return " ".join(value.split())


def _list_entries(root: Path, vault: Path, markdown_only: bool) -> list[Path]:
    if not root.is_dir():
        return []
    entries: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if markdown_only and path.suffix.lower() != ".md":
            continue
        entries.append(path)
    entries.sort(key=lambda p: p.relative_to(vault).as_posix())
    return entries


def _format_entry(path: Path, vault: Path) -> str:
    rel_path = path.relative_to(vault).as_posix()
    mtime_date = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")

    if path.suffix.lower() == ".md":
        rel_no_ext = rel_path[:-3] if rel_path.lower().endswith(".md") else rel_path
        try:
            note = parse_note(path, vault)
        except (OSError, UnicodeDecodeError):
            return f"- [[{rel_no_ext}|{path.stem}]] — (unreadable note) *(updated {mtime_date})*"
        raw_title = note.frontmatter.get("title")
        title = _collapse_ws(str(raw_title)) if raw_title is not None and str(raw_title).strip() else note.stem

        raw_summary = note.frontmatter.get("summary")
        summary = _collapse_ws(str(raw_summary)) if raw_summary is not None and str(raw_summary).strip() else ""
        if not summary:
            summary = _collapse_ws(extract_summary_callout(note.body))

        raw_updated = note.frontmatter.get("updated") or note.frontmatter.get("created")
        updated = (
            _collapse_ws(str(raw_updated))
            if raw_updated is not None and str(raw_updated).strip()
            else mtime_date
        )
        summary_part = f" — {summary}" if summary else ""
        return f"- [[{rel_no_ext}|{title}]]{summary_part} *(updated {updated})*"

    return f"- [[{rel_path}|{path.name}]] *(updated {mtime_date})*"


def _collect_sections(vault: Path) -> tuple[list[tuple[str, list[str]]], dict[str, int]]:
    sections: list[tuple[str, list[str]]] = []
    counts: dict[str, int] = {}
    for heading, key, parts, markdown_only in _CATEGORIES:
        root = vault.joinpath(*parts)
        files = _list_entries(root, vault, markdown_only=markdown_only)
        counts[key] = len(files)
        lines = [_format_entry(path, vault) for path in files]
        sections.append((heading, lines))
    return sections, counts


def _render_block_from_sections(sections: list[tuple[str, list[str]]]) -> str:
    parts: list[str] = [INDEX_START, ""]
    for idx, (heading, lines) in enumerate(sections):
        if idx > 0:
            parts.append("")
        parts.append(f"## {heading}")
        if lines:
            parts.extend(lines)
        else:
            parts.append("_None yet._")
    parts.extend(["", INDEX_END])
    return "\n".join(parts)


def render_index_block(vault: Path) -> str:
    """Render the deterministic Wiki/index.md catalog block including markers."""
    sections, _ = _collect_sections(vault)
    return _render_block_from_sections(sections)


def sync_index(vault: Path, check: bool = False) -> dict[str, Any]:
    """Synchronize Wiki/index.md between markers, preserving surrounding prose."""
    sections, counts = _collect_sections(vault)
    block = _render_block_from_sections(sections)

    index_path = vault / "Wiki" / "index.md"
    existed = index_path.is_file()
    existing_text = index_path.read_text(encoding="utf-8") if existed else ""

    if existed:
        start_idx = existing_text.find(INDEX_START)
        end_idx = existing_text.find(INDEX_END)
        if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
            new_text = (
                existing_text[:start_idx]
                + block
                + existing_text[end_idx + len(INDEX_END) :]
            )
        elif existing_text.strip():
            sep = "\n\n" if not existing_text.endswith("\n\n") else ""
            if existing_text.endswith("\n") and not existing_text.endswith("\n\n"):
                sep = "\n"
            new_text = f"{existing_text}{sep}{block}\n"
        else:
            new_text = f"{block}\n"
    else:
        new_text = (
            "# Wiki Index\n\n"
            "Auto-managed catalog of `Projects/` and `Wiki/` notes.\n\n"
            f"{block}\n"
        )

    matches = existed and (existing_text == new_text)
    if check:
        return {"in_sync": matches, "changed": False, "counts": counts}

    if not matches:
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_path.write_text(new_text, encoding="utf-8")
        return {"in_sync": True, "changed": True, "counts": counts}

    return {"in_sync": True, "changed": False, "counts": counts}


def append_log(
    vault: Path,
    op: str,
    title: str,
    note: str | None = None,
    date_str: str | None = None,
) -> Path:
    """Append a structured chronological entry to Wiki/log.md."""
    if op not in VALID_LOG_OPS:
        valid = ", ".join(VALID_LOG_OPS)
        raise ValueError(f"Invalid log op {op!r}; expected one of: {valid}")

    clean_title = _collapse_ws(title)
    if not clean_title:
        raise ValueError("Log title must not be empty")

    resolved_date = (date_str or date.today().isoformat()).strip()
    if not resolved_date:
        resolved_date = date.today().isoformat()

    entry_lines = [f"## [{resolved_date}] {op} | {clean_title}"]
    if note is not None and note.strip():
        for raw_line in note.strip().splitlines():
            cleaned = raw_line.strip()
            if cleaned:
                if cleaned.startswith("- "):
                    entry_lines.append(cleaned)
                else:
                    entry_lines.append(f"- {cleaned}")
    entry_block = "\n".join(entry_lines) + "\n"

    log_path = vault / "Wiki" / "log.md"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    if log_path.is_file():
        existing = log_path.read_text(encoding="utf-8")
    else:
        existing = (
            "# Wiki Log\n\n"
            "Append-only chronological record of wiki updates.\n\n"
            "---\n"
        )

    if not existing:
        updated = entry_block
    elif existing.endswith("\n\n"):
        updated = existing + entry_block
    elif existing.endswith("\n"):
        updated = existing + "\n" + entry_block
    else:
        updated = existing + "\n\n" + entry_block

    log_path.write_text(updated, encoding="utf-8")
    return log_path
