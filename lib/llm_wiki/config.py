"""Configuration resolution for llm-wiki."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BUDGET_CHARS = 4000


@dataclass(frozen=True)
class WikiConfig:
    """Resolved runtime configuration for llm-wiki."""

    vault: Path
    dev_dir: Path
    budget_chars: int = DEFAULT_BUDGET_CHARS


def _resolve_path(raw: str | Path) -> Path:
    return Path(raw).expanduser().resolve(strict=False)


def _read_config_file(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _non_empty(value: str | Path | None) -> str | Path | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _parse_positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip():
        try:
            parsed = int(value.strip())
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def load_config(
    vault: str | Path | None = None,
    dev_dir: str | Path | None = None,
    config_path: Path | None = None,
    budget_chars: int | None = None,
) -> WikiConfig:
    """Resolve vault, dev_dir, and budget_chars using documented precedence.

    Precedence:
      - vault: explicit arg -> LLM_WIKI_VAULT -> OBSIDIAN_VAULT -> config.json -> ~/Notes
      - dev_dir: explicit arg -> LLM_WIKI_DEV_DIR -> config.json -> ~/Developer
      - budget_chars: explicit arg -> LLM_WIKI_BUDGET_CHARS -> config.json -> 4000
    """
    cfg_file = (
        Path(config_path).expanduser()
        if config_path is not None
        else Path("~/.config/llm-wiki/config.json").expanduser()
    )
    file_data = _read_config_file(cfg_file)

    raw_vault = (
        _non_empty(vault)
        or _non_empty(os.environ.get("LLM_WIKI_VAULT"))
        or _non_empty(os.environ.get("OBSIDIAN_VAULT"))
        or _non_empty(file_data.get("vault") if isinstance(file_data.get("vault"), str) else None)
        or "~/Notes"
    )
    raw_dev_dir = (
        _non_empty(dev_dir)
        or _non_empty(os.environ.get("LLM_WIKI_DEV_DIR"))
        or _non_empty(file_data.get("dev_dir") if isinstance(file_data.get("dev_dir"), str) else None)
        or "~/Developer"
    )

    resolved_budget = (
        _parse_positive_int(budget_chars)
        or _parse_positive_int(os.environ.get("LLM_WIKI_BUDGET_CHARS"))
        or _parse_positive_int(file_data.get("budget_chars"))
        or DEFAULT_BUDGET_CHARS
    )

    return WikiConfig(
        vault=_resolve_path(raw_vault),
        dev_dir=_resolve_path(raw_dev_dir),
        budget_chars=resolved_budget,
    )
