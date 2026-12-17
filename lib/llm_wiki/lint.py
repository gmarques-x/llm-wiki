"""Deterministic structural health checks for llm-wiki vaults."""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from llm_wiki.config import WikiConfig
from llm_wiki.index import sync_index
from llm_wiki.parser import Note, extract_wikilinks, parse_note

_VALID_TYPES = frozenset({"issue", "design", "pattern"})
_VALID_STATUSES = frozenset({"active", "superseded", "draft"})
_VALID_CONFIDENCE = frozenset({"verified", "synthesized", "hypothesis"})
_VALID_OUTCOMES = frozenset({"resolved", "worked", "failed", "mixed"})
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]+)\]\]")
_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


@dataclass
class LintFinding:
    """Single deterministic lint finding."""

    severity: str
    code: str
    path: str
    message: str


def _iter_files(root: Path, markdown_only: bool = False) -> list[Path]:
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


def _register_file_targets(
    target_map: dict[str, set[str]],
    path: Path,
    vault: Path,
) -> str:
    rel_path = path.relative_to(vault).as_posix()
    keys = {rel_path.lower(), path.name.lower()}
    if path.suffix.lower() == ".md":
        keys.add(rel_path[:-3].lower())
        keys.add(path.stem.lower())
    for key in keys:
        if key:
            target_map[key].add(rel_path)
    return rel_path


def _extract_frontmatter_wikilinks(value: Any) -> list[str]:
    targets: list[str] = []
    if isinstance(value, str):
        for raw in _WIKILINK_RE.findall(value):
            target = raw.split("|", 1)[0].split("#", 1)[0].strip()
            if target:
                targets.append(target)
    elif isinstance(value, list):
        for item in value:
            targets.extend(_extract_frontmatter_wikilinks(item))
    elif isinstance(value, dict):
        for val in value.values():
            targets.extend(_extract_frontmatter_wikilinks(val))
    return targets


def _note_wikilinks(note: Note) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in _extract_frontmatter_wikilinks(note.frontmatter) + extract_wikilinks(note.body):
        if raw not in seen:
            seen.add(raw)
            ordered.append(raw)
    return ordered


def _normalize_target_key(raw: str) -> str:
    cleaned = raw.replace("\\", "/").strip()
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lower()


def _normalize_aliases(raw_aliases: Any) -> list[str]:
    if isinstance(raw_aliases, list):
        return [str(a).strip() for a in raw_aliases if a is not None and str(a).strip()]
    if isinstance(raw_aliases, str) and raw_aliases.strip():
        return [raw_aliases.strip()]
    return []


def _is_valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    if not _DATE_RE.match(cleaned):
        return False
    try:
        date.fromisoformat(cleaned)
    except ValueError:
        return False
    return True


def _validate_wiki_frontmatter(note: Note) -> list[str]:
    if note.frontmatter_error is not None:
        return [f"Malformed YAML frontmatter: {note.frontmatter_error}"]

    fm = note.frontmatter
    problems: list[str] = []

    note_type = str(fm.get("type") or "").strip().lower()
    if note_type not in _VALID_TYPES:
        problems.append("type must be one of: issue, design, pattern")

    status = str(fm.get("status") or "").strip().lower()
    if status not in _VALID_STATUSES:
        problems.append("status must be one of: active, superseded, draft")

    confidence = str(fm.get("confidence") or "").strip().lower()
    if confidence not in _VALID_CONFIDENCE:
        problems.append("confidence must be one of: verified, synthesized, hypothesis")

    sources = fm.get("sources")
    if not isinstance(sources, list) or not [
        s for s in sources if isinstance(s, str) and s.strip()
    ]:
        problems.append("sources must be a non-empty list")

    summary = fm.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        problems.append("summary must be a non-empty string")

    if not _is_valid_iso_date(fm.get("updated")):
        problems.append("updated must match YYYY-MM-DD")

    if "outcome" in fm and fm["outcome"] is not None:
        outcome = str(fm["outcome"]).strip().lower()
        if outcome not in _VALID_OUTCOMES:
            problems.append("outcome must be one of: resolved, worked, failed, mixed")

    return problems


def _check_raw_git_modifications(vault: Path) -> list[LintFinding]:
    if not (vault / ".git").exists():
        return []
    res = subprocess.run(
        ["git", "-C", str(vault), "status", "--porcelain", "-z", "--", "Wiki/Raw"],
        capture_output=True,
        text=False,
        check=False,
    )
    if res.returncode != 0 or not res.stdout:
        return []

    raw = res.stdout.decode("utf-8", errors="replace")
    tokens = raw.split("\0")
    findings: list[LintFinding] = []
    seen_paths: set[str] = set()
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        if not entry:
            i += 1
            continue
        status_xy = entry[:2]
        path1 = entry[3:] if len(entry) > 3 else ""
        is_tracked_mod = any(ch in {"M", "D", "R"} for ch in status_xy)
        if ("R" in status_xy or "C" in status_xy) and i + 1 < len(tokens):
            path2 = tokens[i + 1]
            target_path = path1 if path1.startswith("Wiki/Raw/") else (path2 or path1)
            i += 2
        else:
            target_path = path1
            i += 1

        if is_tracked_mod and target_path and target_path not in seen_paths:
            seen_paths.add(target_path)
            findings.append(
                LintFinding(
                    severity="warning",
                    code="raw-modified",
                    path=target_path,
                    message=(
                        f"Tracked raw source '{target_path}' has uncommitted modification "
                        f"({status_xy.strip()})"
                    ),
                )
            )
    return findings


def lint_vault(config: WikiConfig) -> dict[str, Any]:
    """Run deterministic structural health checks over the vault and dev_dir."""
    vault = config.vault.expanduser().resolve(strict=False)
    dev_dir = config.dev_dir.expanduser().resolve(strict=False)
    findings: list[LintFinding] = []

    target_map: dict[str, set[str]] = defaultdict(set)
    project_notes: list[Note] = []
    wiki_notes: list[Note] = []

    # 1. Collect Projects/ and Wiki/{Issues,Design,Patterns}/ notes
    for path in _iter_files(vault / "Projects", markdown_only=True):
        _register_file_targets(target_map, path, vault)
        try:
            project_notes.append(parse_note(path, vault))
        except (OSError, UnicodeDecodeError) as exc:
            rel = path.relative_to(vault).as_posix()
            findings.append(
                LintFinding("error", "invalid-frontmatter", rel, f"Unable to read note: {exc}")
            )

    for sub in ("Issues", "Design", "Patterns"):
        for path in _iter_files(vault / "Wiki" / sub, markdown_only=True):
            _register_file_targets(target_map, path, vault)
            try:
                wiki_notes.append(parse_note(path, vault))
            except (OSError, UnicodeDecodeError) as exc:
                rel = path.relative_to(vault).as_posix()
                findings.append(
                    LintFinding("error", "invalid-frontmatter", rel, f"Unable to read note: {exc}")
                )

    # 2. Register structural Wiki files, Daily/, Attachments/, Wiki/Raw/, and root *.base targets
    for name in ("index.md", "log.md", "SCHEMA.md"):
        p = vault / "Wiki" / name
        if p.is_file():
            _register_file_targets(target_map, p, vault)

    daily_notes: list[Note] = []
    for path in _iter_files(vault / "Daily"):
        _register_file_targets(target_map, path, vault)
        if path.suffix.lower() == ".md":
            try:
                daily_notes.append(parse_note(path, vault))
            except (OSError, UnicodeDecodeError):
                pass

    for folder in ("Attachments", "Wiki/Raw"):
        for path in _iter_files(vault.joinpath(*folder.split("/"))):
            _register_file_targets(target_map, path, vault)

    if vault.is_dir():
        for path in sorted(vault.glob("*.base")):
            if path.is_file():
                _register_file_targets(target_map, path, vault)

    # 3. Register aliases and detect duplicate titles/aliases across Projects/ and Wiki/
    all_curated_notes = project_notes + wiki_notes
    name_owners: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for note in all_curated_notes:
        seen_in_note: set[str] = set()
        raw_title = note.frontmatter.get("title")
        if isinstance(raw_title, str) and raw_title.strip():
            norm_title = raw_title.strip().lower()
            seen_in_note.add(norm_title)
            name_owners[norm_title].append((note.rel_path, raw_title.strip()))

        for alias in _normalize_aliases(note.frontmatter.get("aliases")):
            norm_alias = alias.lower()
            target_map[norm_alias].add(note.rel_path)
            if norm_alias not in seen_in_note:
                seen_in_note.add(norm_alias)
                name_owners[norm_alias].append((note.rel_path, alias))

    for _, owners in sorted(name_owners.items()):
        if len(owners) > 1:
            paths = [p for p, _ in owners]
            for rel_path, label in owners:
                others = ", ".join(p for p in paths if p != rel_path)
                findings.append(
                    LintFinding(
                        severity="warning",
                        code="duplicate-alias",
                        path=rel_path,
                        message=f"Duplicate title/alias '{label}' also claimed by: {others}",
                    )
                )

    # 4. Validate frontmatter schemas
    for note in project_notes:
        if note.frontmatter_error is not None:
            findings.append(
                LintFinding(
                    severity="error",
                    code="invalid-frontmatter",
                    path=note.rel_path,
                    message=f"Malformed YAML frontmatter: {note.frontmatter_error}",
                )
            )

    for note in wiki_notes:
        problems = _validate_wiki_frontmatter(note)
        if problems:
            findings.append(
                LintFinding(
                    severity="error",
                    code="invalid-frontmatter",
                    path=note.rel_path,
                    message="; ".join(problems),
                )
            )

    # 5. Check wikilinks and build inbound link graph (ignoring index.md and log.md)
    inbound_sources: dict[str, set[str]] = defaultdict(set)
    for note in all_curated_notes:
        for raw_target in _note_wikilinks(note):
            key = _normalize_target_key(raw_target)
            resolved = target_map.get(key)
            if not resolved:
                findings.append(
                    LintFinding(
                        severity="error",
                        code="broken-link",
                        path=note.rel_path,
                        message=f"Broken wikilink [[{raw_target}]]",
                    )
                )
            else:
                for target_rel in resolved:
                    if target_rel != note.rel_path:
                        inbound_sources[target_rel].add(note.rel_path)

    for d_note in daily_notes:
        for raw_target in _note_wikilinks(d_note):
            resolved = target_map.get(_normalize_target_key(raw_target))
            if resolved:
                for target_rel in resolved:
                    inbound_sources[target_rel].add(d_note.rel_path)

    # 6. Orphan detection for Wiki/{Issues,Design,Patterns}/ notes
    for note in wiki_notes:
        if not inbound_sources.get(note.rel_path):
            findings.append(
                LintFinding(
                    severity="warning",
                    code="orphan-note",
                    path=note.rel_path,
                    message="Wiki note has no inbound links from Projects/ or other Wiki/ notes",
                )
            )

    # 7. Check Wiki/index.md sync status
    idx_status = sync_index(vault, check=True)
    if not idx_status["in_sync"]:
        findings.append(
            LintFinding(
                severity="warning",
                code="index-out-of-sync",
                path="Wiki/index.md",
                message="Wiki/index.md is out of sync; run `llm-wiki sync-index`",
            )
        )

    # 8. Check uncataloged git repos under dev_dir
    if dev_dir.is_dir():
        project_stems = {note.stem.lower() for note in project_notes}
        try:
            dev_entries = sorted(dev_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            dev_entries = []
        for entry in dev_entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if (entry / ".git").exists() and entry.name.lower() not in project_stems:
                findings.append(
                    LintFinding(
                        severity="info",
                        code="uncataloged-project",
                        path=f"Projects/{entry.name}.md",
                        message=f"Git repository '{entry.name}' has no Projects/{entry.name}.md note",
                    )
                )

    # 9. Check uncommitted modifications to tracked Wiki/Raw files
    findings.extend(_check_raw_git_modifications(vault))

    findings.sort(
        key=lambda f: (
            _SEVERITY_ORDER.get(f.severity, 99),
            f.path,
            f.code,
            f.message,
        )
    )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    infos = sum(1 for f in findings if f.severity == "info")

    return {
        "ok": errors == 0 and warnings == 0,
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
        "findings": [asdict(f) for f in findings],
    }
