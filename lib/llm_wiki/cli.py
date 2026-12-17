"""Command-line interface and Antigravity lifecycle hook adapters for llm-wiki."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Iterator

from llm_wiki.config import WikiConfig, load_config
from llm_wiki.context import build_context
from llm_wiki.index import VALID_LOG_OPS, append_log, sync_index
from llm_wiki.lint import lint_vault
from llm_wiki.vault import commit_vault, has_auto_changes, init_vault, vault_lock

_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
_WRITE_CMD_RE = re.compile(
    r"\bllm-wiki\b[^\n;|&]*\b(init|log|commit|sync-index(?![^\n;|&]*\s--check(?:\s|$|[;|&])))\b"
)


def _emit_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload))


def _read_hook_payload() -> dict[str, Any] | None:
    try:
        raw = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return None
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _resolve_hook_cwd(payload: dict[str, Any]) -> Path | None:
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        return Path(raw_cwd.strip()).expanduser().resolve(strict=False)
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        for item in workspace_paths:
            if isinstance(item, str) and item.strip():
                return Path(item.strip()).expanduser().resolve(strict=False)
    return None


def _resolve_touch_marker(payload: dict[str, Any]) -> Path:
    art_dir = payload.get("artifactDirectoryPath")
    if isinstance(art_dir, str) and art_dir.strip():
        return Path(art_dir.strip()).expanduser() / "scratch" / ".llm-wiki-touched"
    tmp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    conv_id = payload.get("conversationId")
    raw_conv = conv_id.strip() if isinstance(conv_id, str) and conv_id.strip() else "default"
    safe_conv = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_conv)
    return tmp_root / f"llm-wiki-touched-{safe_conv}"


def _iter_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)


def _vault_prefixes(config: WikiConfig, raw_vault_arg: str | None) -> tuple[Path, list[str]]:
    resolved_vault = config.vault.expanduser().resolve(strict=False)
    prefixes: list[str] = [str(resolved_vault)]
    seen: set[str] = {str(resolved_vault)}

    for raw in (
        raw_vault_arg,
        os.environ.get("LLM_WIKI_VAULT"),
        os.environ.get("OBSIDIAN_VAULT"),
    ):
        if isinstance(raw, str) and raw.strip():
            expanded = os.path.abspath(os.path.expanduser(raw.strip()))
            if expanded not in seen:
                seen.add(expanded)
                prefixes.append(expanded)

    default_notes = Path("~/Notes").expanduser().resolve(strict=False)
    if resolved_vault == default_notes:
        for alias in ("~/Notes", "$HOME/Notes"):
            if alias not in seen:
                seen.add(alias)
                prefixes.append(alias)

    return resolved_vault, prefixes


def _string_touches_vault(text: str, resolved_vault: Path, prefixes: list[str]) -> bool:
    if _WRITE_CMD_RE.search(text):
        return True

    for prefix in prefixes:
        pattern = r"(?:^|[\s\"'=:(])" + re.escape(prefix) + r"(?:$|[/\s\"':;,)])"
        if re.search(pattern, text):
            return True

    stripped = text.strip()
    if "\n" not in stripped and (stripped.startswith("/") or stripped.startswith("~")):
        try:
            cand = Path(stripped).expanduser().resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            return False
        if cand == resolved_vault or cand.is_relative_to(resolved_vault):
            return True

    return False


def _args_touch_vault(tool_args: Any, config: WikiConfig, raw_vault_arg: str | None) -> bool:
    resolved_vault, prefixes = _vault_prefixes(config, raw_vault_arg)
    for text in _iter_strings(tool_args):
        if _string_touches_vault(text, resolved_vault, prefixes):
            return True
    return False


def _write_marker_atomic(marker: Path) -> None:
    marker.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".llm-wiki-touched.", dir=str(marker.parent))
    try:
        os.close(fd)
        os.replace(tmp_name, marker)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _workspace_label(cwd: Path | None, resolved_vault: Path, dev_dir: Path) -> str:
    if cwd is None:
        return "vault"
    resolved_dev = dev_dir.expanduser().resolve(strict=False)
    if cwd == resolved_vault or cwd.is_relative_to(resolved_vault):
        return "vault"
    if cwd != resolved_dev and cwd.is_relative_to(resolved_dev):
        return cwd.relative_to(resolved_dev).parts[0]
    return cwd.name or "session"


def _cmd_init(args: argparse.Namespace) -> int:
    config = load_config(vault=args.vault, dev_dir=args.dev_dir)
    result = init_vault(config, templates_dir=_TEMPLATES_DIR, init_git=not args.no_git)
    print(f"Initialized vault at {result['vault']}")
    if result["created_dirs"]:
        print(f"Created directories: {', '.join(result['created_dirs'])}")
    if result["created_files"]:
        print(f"Created files: {', '.join(result['created_files'])}")
    if result["committed"]:
        print(f"Initial commit: {result['commit_sha']}")
    if result["note"]:
        print(result["note"])
    return 0


def _cmd_context(args: argparse.Namespace) -> int:
    config = load_config(
        vault=args.vault,
        dev_dir=args.dev_dir,
        budget_chars=args.budget_chars,
    )
    cwd = Path(args.cwd) if args.cwd else Path.cwd()
    result = build_context(config, cwd=cwd, budget_chars=args.budget_chars)
    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        print(result["markdown"])
    return 0


def _cmd_sync_index(args: argparse.Namespace) -> int:
    config = load_config(vault=args.vault, dev_dir=args.dev_dir)
    with vault_lock(config.vault):
        result = sync_index(config.vault, check=args.check)
    if args.check:
        if result["in_sync"]:
            print("Wiki/index.md is in sync.")
            return 0
        print("Wiki/index.md is out of sync; run 'llm-wiki sync-index'.")
        return 1
    state = "Updated" if result["changed"] else "Already in sync"
    print(f"{state}: {config.vault / 'Wiki' / 'index.md'}")
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    config = load_config(vault=args.vault, dev_dir=args.dev_dir)
    result = lint_vault(config)
    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        for finding in result["findings"]:
            sev = finding["severity"].upper()
            print(f"[{sev}] {finding['code']} {finding['path']}: {finding['message']}")
        print(
            f"Lint summary: {result['errors']} error(s), "
            f"{result['warnings']} warning(s), {result['infos']} info(s)"
        )
    return 0 if (result["errors"] == 0 and result["warnings"] == 0) else 1


def _cmd_log(args: argparse.Namespace) -> int:
    config = load_config(vault=args.vault, dev_dir=args.dev_dir)
    try:
        with vault_lock(config.vault):
            log_path = append_log(
                config.vault,
                op=args.op,
                title=args.title,
                note=args.note,
            )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Appended [{args.op}] {args.title} to {log_path}")
    return 0


def _cmd_commit(args: argparse.Namespace) -> int:
    config = load_config(vault=args.vault, dev_dir=args.dev_dir)
    with vault_lock(config.vault):
        result = commit_vault(config.vault, message=args.message, scope=args.scope)
    if result["committed"]:
        print(f"Committed {len(result['files'])} file(s): {result['commit_sha']}")
    else:
        print(f"No commit created ({result['reason']}).")
    return 0


def _cmd_hook_session_start(args: argparse.Namespace) -> int:
    try:
        payload = _read_hook_payload()
        if payload is None:
            _emit_json({})
            return 0

        config = load_config(vault=args.vault, dev_dir=args.dev_dir)
        cwd = _resolve_hook_cwd(payload) or Path.cwd()
        ctx = build_context(config, cwd=cwd)
        markdown = str(ctx.get("markdown") or "").strip()
        if not markdown:
            _emit_json({})
            return 0

        _emit_json(
            {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": markdown,
                        }
                    }
                ]
            }
        )
        return 0
    except Exception:
        _emit_json({})
        return 0


def _cmd_hook_post_tool_use(args: argparse.Namespace) -> int:
    try:
        payload = _read_hook_payload()
        if payload is None:
            _emit_json({})
            return 0

        tool_call = payload.get("toolCall")
        tool_args = tool_call.get("args") if isinstance(tool_call, dict) else None
        if tool_args is not None:
            config = load_config(vault=args.vault, dev_dir=args.dev_dir)
            if _args_touch_vault(tool_args, config, raw_vault_arg=args.vault):
                marker = _resolve_touch_marker(payload)
                _write_marker_atomic(marker)

        _emit_json({})
        return 0
    except Exception:
        _emit_json({})
        return 0


def _cmd_hook_stop(args: argparse.Namespace) -> int:
    try:
        payload = _read_hook_payload()
        if payload is None:
            _emit_json({})
            return 0

        if payload.get("terminationReason") != "NO_TOOL_CALL" or bool(payload.get("continuationActive")):
            _emit_json({})
            return 0

        config = load_config(vault=args.vault, dev_dir=args.dev_dir)
        resolved_vault = config.vault.expanduser().resolve(strict=False)
        marker = _resolve_touch_marker(payload)
        cwd = _resolve_hook_cwd(payload)
        cwd_in_vault = cwd is not None and (cwd == resolved_vault or cwd.is_relative_to(resolved_vault))

        if not marker.exists() and not cwd_in_vault:
            _emit_json({})
            return 0

        label = _workspace_label(cwd, resolved_vault, config.dev_dir)
        today = date.today().isoformat()

        with vault_lock(resolved_vault):
            if has_auto_changes(resolved_vault):
                sync_index(resolved_vault)
                commit_vault(
                    resolved_vault,
                    message=f"wiki(auto): {label} ({today})",
                    scope="auto",
                )
            marker.unlink(missing_ok=True)

        _emit_json({})
        return 0
    except Exception:
        _emit_json({})
        return 0


def _build_parser() -> argparse.ArgumentParser:
    shared_sub = argparse.ArgumentParser(add_help=False)
    shared_sub.add_argument("--vault", default=argparse.SUPPRESS, help="Path to Obsidian vault")
    shared_sub.add_argument("--dev-dir", default=argparse.SUPPRESS, help="Path to Developer root")

    parser = argparse.ArgumentParser(
        prog="llm-wiki",
        description="Deterministic toolkit and Antigravity hooks for personal LLM wikis.",
    )
    parser.add_argument("--vault", default=None, help="Path to Obsidian vault")
    parser.add_argument("--dev-dir", default=None, help="Path to Developer root")

    subparsers = parser.add_subparsers(dest="command")

    p_init = subparsers.add_parser("init", parents=[shared_sub], help="Initialize vault structure and Git")
    p_init.add_argument("--no-git", action="store_true", help="Skip Git initialization")
    p_init.set_defaults(func=_cmd_init)

    p_context = subparsers.add_parser("context", parents=[shared_sub], help="Build budgeted context digest")
    p_context.add_argument("--cwd", default=None, help="Workspace directory (defaults to current working dir)")
    p_context.add_argument("--budget-chars", type=int, default=None, help="Maximum digest character budget")
    p_context.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_context.set_defaults(func=_cmd_context)

    p_sync = subparsers.add_parser("sync-index", parents=[shared_sub], help="Synchronize Wiki/index.md")
    p_sync.add_argument("--check", action="store_true", help="Check if Wiki/index.md is in sync without writing")
    p_sync.set_defaults(func=_cmd_sync_index)

    p_lint = subparsers.add_parser("lint", parents=[shared_sub], help="Run structural vault health checks")
    p_lint.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_lint.set_defaults(func=_cmd_lint)

    p_log = subparsers.add_parser("log", parents=[shared_sub], help="Append a structured entry to Wiki/log.md")
    p_log.add_argument("op", choices=VALID_LOG_OPS, help="Log operation type")
    p_log.add_argument("title", help="Log entry title")
    p_log.add_argument("--note", default=None, help="Optional bullet note")
    p_log.set_defaults(func=_cmd_log)

    p_commit = subparsers.add_parser("commit", parents=[shared_sub], help="Commit vault changes safely")
    p_commit.add_argument("--message", "-m", default=None, help="Commit message")
    p_commit.add_argument("--scope", choices=("auto", "all"), default="auto", help="Commit scope")
    p_commit.set_defaults(func=_cmd_commit)

    p_hook = subparsers.add_parser("hook", parents=[shared_sub], help="Antigravity lifecycle hook adapters")
    hook_sub = p_hook.add_subparsers(dest="hook_name")

    p_hook_start = hook_sub.add_parser("session-start", parents=[shared_sub], help="SessionStart hook")
    p_hook_start.set_defaults(func=_cmd_hook_session_start)

    p_hook_post = hook_sub.add_parser("post-tool-use", parents=[shared_sub], help="PostToolUse hook")
    p_hook_post.set_defaults(func=_cmd_hook_post_tool_use)

    p_hook_stop = hook_sub.add_parser("stop", parents=[shared_sub], help="Stop hook")
    p_hook_stop.set_defaults(func=_cmd_hook_stop)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help(sys.stderr)
        return 2
    try:
        return int(func(args))
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
