"""Stdlib Markdown and YAML frontmatter parser for llm-wiki."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_KEY_LINE_RE = re.compile(r'^([A-Za-z0-9_.-]+|"[^"]+"|\'[^\']+\')\s*:(?:\s+(.*)|\s*)$')
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*$")
_CALLOUT_SUMMARY_RE = re.compile(
    r"^\s*>\s*\[!info\][+-]?\s*Summary(?:\s*:\s*(.*))?$", re.IGNORECASE
)
_WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]+)\]\]")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


@dataclass
class Note:
    """Parsed Obsidian Markdown note."""

    path: Path
    rel_path: str
    stem: str
    frontmatter: dict[str, Any]
    body: str
    frontmatter_error: str | None = None


def _normalize_newlines(text: str) -> str:
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_double:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                if i + 1 < n and line[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (i == 0 or line[i - 1].isspace()):
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_double:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
        elif in_single:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_single = False
        else:
            if ch == '"':
                in_double = True
                buf.append(ch)
            elif ch == "'":
                in_single = True
                buf.append(ch)
            elif ch in "[{":
                depth += 1
                buf.append(ch)
            elif ch in "]}":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == sep and depth == 0:
                items.append("".join(buf).strip())
                buf = []
                i += 1
                continue
            else:
                buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _unescape_double_quoted(raw: str) -> str:
    escapes = {
        '"': '"',
        "\\": "\\",
        "n": "\n",
        "t": "\t",
        "r": "\r",
        "/": "/",
    }
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            out.append(escapes.get(nxt, "\\" + nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return None
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return _unescape_double_quoted(val[1:-1])
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")

    if val in ("~", "null", "Null", "NULL"):
        return None
    if val in ("true", "True", "TRUE"):
        return True
    if val in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def _parse_yaml_value(raw: str) -> Any:
    val = raw.strip()
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_value(part) for part in _split_top_level(inner, ",")]
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        result: dict[str, Any] = {}
        for part in _split_top_level(inner, ","):
            if ":" in part:
                k, v = part.split(":", 1)
                key_str = str(_parse_scalar(k.strip()))
                result[key_str] = _parse_yaml_value(v.strip())
        return result
    return _parse_scalar(val)


def _unquote_key(raw_key: str) -> str:
    if len(raw_key) >= 2 and raw_key[0] == '"' and raw_key[-1] == '"':
        return _unescape_double_quoted(raw_key[1:-1])
    if len(raw_key) >= 2 and raw_key[0] == "'" and raw_key[-1] == "'":
        return raw_key[1:-1].replace("''", "'")
    return raw_key


def _next_meaningful_line(lines: list[str], start: int) -> int | None:
    for idx in range(start, len(lines)):
        cleaned = _strip_inline_comment(lines[idx])
        if cleaned.strip():
            return idx
    return None


def _parse_yaml_mapping(
    lines: list[str], start: int = 0, base_indent: int = 0
) -> tuple[dict[str, Any], int, str | None]:
    data: dict[str, Any] = {}
    i = start
    n = len(lines)

    while i < n:
        raw_line = lines[i]
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip())]:
            return {}, i, f"tab indentation in YAML frontmatter on line {i + 2}"

        cleaned = _strip_inline_comment(raw_line)
        if not cleaned.strip():
            i += 1
            continue

        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent < base_indent:
            break
        if indent > base_indent:
            return {}, i, f"unexpected indentation in YAML frontmatter on line {i + 2}"

        stripped = cleaned.strip()
        match = _KEY_LINE_RE.match(stripped)
        if not match:
            return {}, i, f"invalid YAML frontmatter entry on line {i + 2}"

        key = _unquote_key(match.group(1))
        rest = (match.group(2) or "").strip()
        i += 1

        if rest in ("|", "|-", "|+", ">", ">-", ">+"):
            block_lines: list[str] = []
            block_indent: int | None = None
            while i < n:
                b_raw = lines[i]
                if not b_raw.strip():
                    block_lines.append("")
                    i += 1
                    continue
                b_indent = len(b_raw) - len(b_raw.lstrip(" "))
                if b_indent <= base_indent:
                    break
                if block_indent is None:
                    block_indent = b_indent
                block_lines.append(b_raw[min(block_indent, len(b_raw)) :])
                i += 1
            while block_lines and block_lines[-1] == "":
                block_lines.pop()
            if rest.startswith(">"):
                data[key] = " ".join(part.strip() for part in block_lines if part.strip())
            else:
                data[key] = "\n".join(block_lines)
        elif rest:
            data[key] = _parse_yaml_value(rest)
        else:
            nxt = _next_meaningful_line(lines, i)
            if nxt is None:
                data[key] = None
                break
            nxt_cleaned = _strip_inline_comment(lines[nxt])
            nxt_indent = len(nxt_cleaned) - len(nxt_cleaned.lstrip(" "))
            nxt_stripped = nxt_cleaned.strip()

            if nxt_indent >= base_indent and (
                nxt_stripped == "-" or nxt_stripped.startswith("- ")
            ):
                items: list[Any] = []
                list_indent = nxt_indent
                i = nxt
                while i < n:
                    item_cleaned = _strip_inline_comment(lines[i])
                    if not item_cleaned.strip():
                        i += 1
                        continue
                    item_indent = len(item_cleaned) - len(item_cleaned.lstrip(" "))
                    item_stripped = item_cleaned.strip()
                    if item_indent != list_indent or not (
                        item_stripped == "-" or item_stripped.startswith("- ")
                    ):
                        break
                    item_val = item_stripped[1:].strip()
                    items.append(_parse_yaml_value(item_val) if item_val else None)
                    i += 1
                data[key] = items
            elif nxt_indent > base_indent:
                nested, next_i, err = _parse_yaml_mapping(lines, nxt, nxt_indent)
                if err is not None:
                    return {}, next_i, err
                data[key] = nested
                i = next_i
            else:
                data[key] = None

    return data, i, None


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, str | None]:
    """Parse YAML frontmatter from Markdown text without crashing on malformed YAML.

    Returns (frontmatter_dict, body_text, error_message).
    """
    normalized = _normalize_newlines(text)
    lines = normalized.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return {}, normalized, None

    close_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip() in ("---", "..."):
            close_idx = idx
            break

    if close_idx is None:
        return {}, normalized, "unterminated YAML frontmatter"

    fm_lines = lines[1:close_idx]
    body = "\n".join(lines[close_idx + 1 :])

    data, _, err = _parse_yaml_mapping(fm_lines, start=0, base_indent=0)
    if err is not None:
        return {}, normalized, err
    return data, body, None


def parse_note(path: Path, vault_root: Path) -> Note:
    """Read and parse a Markdown note relative to vault_root."""
    try:
        rel_path = path.relative_to(vault_root).as_posix()
    except ValueError:
        rel_path = path.resolve(strict=False).relative_to(
            vault_root.resolve(strict=False)
        ).as_posix()

    text = path.read_text(encoding="utf-8")
    frontmatter, body, err = parse_frontmatter(text)
    return Note(
        path=path,
        rel_path=rel_path,
        stem=path.stem,
        frontmatter=frontmatter,
        body=body,
        frontmatter_error=err,
    )


def _strip_fenced_code_blocks(text: str) -> str:
    kept: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    for line in text.split("\n"):
        m = _FENCE_RE.match(line)
        if fence_char is None:
            if m:
                marker = m.group(1)
                trailing = m.group(2)
                if marker[0] == "`" and "`" in trailing:
                    kept.append(line)
                    continue
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            kept.append(line)
        else:
            if m:
                marker = m.group(1)
                trailing = m.group(2)
                if (
                    marker[0] == fence_char
                    and len(marker) >= fence_len
                    and not trailing.strip()
                ):
                    fence_char = None
                    fence_len = 0
                    continue
    return "\n".join(kept)


def _strip_inline_code_spans(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            tick_len = j - i
            # Look for an exact matching closing backtick run
            search = j
            close_start = -1
            while search < n:
                if text[search] == "`":
                    end = search
                    while end < n and text[end] == "`":
                        end += 1
                    if end - search == tick_len:
                        close_start = search
                        close_end = end
                        break
                    search = end
                else:
                    search += 1
            if close_start != -1:
                i = close_end
                continue
            out.append(text[i:j])
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def extract_wikilinks(body: str) -> list[str]:
    """Extract normalized [[target]] wikilinks, ignoring fenced and inline code."""
    normalized = _normalize_newlines(body)
    no_fences = _strip_fenced_code_blocks(normalized)
    no_code = _strip_inline_code_spans(no_fences)

    targets: list[str] = []
    for raw in _WIKILINK_RE.findall(no_code):
        target = raw.split("|", 1)[0]
        target = target.split("#", 1)[0]
        target = target.strip()
        if target:
            targets.append(target)
    return targets


def extract_summary_callout(body: str) -> str:
    """Extract text from the first `> [!info] Summary` callout outside code fences."""
    normalized = _normalize_newlines(body)
    lines = _strip_fenced_code_blocks(normalized).split("\n")

    for i, line in enumerate(lines):
        match = _CALLOUT_SUMMARY_RE.match(line)
        if not match:
            continue
        parts: list[str] = []
        inline = (match.group(1) or "").strip()
        if inline:
            parts.append(inline)
        j = i + 1
        while j < len(lines) and re.match(r"^\s*>", lines[j]):
            content = re.sub(r"^\s*>\s?", "", lines[j]).strip()
            if content:
                parts.append(content)
            j += 1
        return " ".join(parts).strip()
    return ""


def extract_callout(body: str, title: str) -> str:
    """Extract contiguous lines from the first Obsidian callout matching title outside code fences."""
    target = title.strip()
    if not target:
        return ""
    pattern = re.compile(
        rf"^\s*>\s*\[![^\]]+\][+-]?\s*{re.escape(target)}\b\s*(?::\s*(.*))?$",
        re.IGNORECASE,
    )
    normalized = _normalize_newlines(body)
    lines = _strip_fenced_code_blocks(normalized).split("\n")

    for i, line in enumerate(lines):
        match = pattern.match(line)
        if not match:
            continue
        collected: list[str] = []
        inline = (match.group(1) or "").strip()
        if inline:
            collected.append(inline)
        j = i + 1
        while j < len(lines) and re.match(r"^\s*>", lines[j]):
            collected.append(re.sub(r"^\s*>\s?", "", lines[j]).rstrip())
            j += 1
        return "\n".join(collected).strip()
    return ""


def extract_section(body: str, heading: str) -> str:
    """Extract markdown content under a heading up to the next heading of same or higher level."""
    normalized = _normalize_newlines(body)
    target = heading.lstrip("#").strip().lower()
    if not target:
        return ""

    lines = normalized.split("\n")
    collected: list[str] = []
    collecting = False
    capturing_level = 0
    fence_char: str | None = None
    fence_len = 0

    for line in lines:
        fence_match = _FENCE_RE.match(line)
        if fence_char is None:
            if fence_match:
                marker = fence_match.group(1)
                trailing = fence_match.group(2)
                if not (marker[0] == "`" and "`" in trailing):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    if collecting:
                        collected.append(line)
                    continue
        else:
            if fence_match:
                marker = fence_match.group(1)
                trailing = fence_match.group(2)
                if (
                    marker[0] == fence_char
                    and len(marker) >= fence_len
                    and not trailing.strip()
                ):
                    fence_char = None
                    fence_len = 0
            if collecting:
                collected.append(line)
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            title = re.sub(r"\s+#+\s*$", "", heading_match.group(2)).strip()
            if not collecting:
                if title.lower() == target:
                    collecting = True
                    capturing_level = level
                continue
            if level <= capturing_level:
                break

        if collecting:
            collected.append(line)

    return "\n".join(collected).strip()
