"""Vault initialization, advisory file locking, and scoped unsigned Git commits."""

from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from llm_wiki.config import WikiConfig
from llm_wiki.index import sync_index

AUTO_COMMIT_PATHS: tuple[str, ...] = (
    "Wiki/index.md",
    "Wiki/log.md",
    "Wiki/SCHEMA.md",
    "Wiki/Issues",
    "Wiki/Design",
    "Wiki/Patterns",
    "Projects",
    "Wiki.base",
    "Projects.base",
    "Templates/Wiki Issue.md",
    "Templates/Wiki Design.md",
    "Templates/Wiki Pattern.md",
)

_VAULT_DIRS: tuple[tuple[str, ...], ...] = (
    ("Wiki", "Issues"),
    ("Wiki", "Design"),
    ("Wiki", "Patterns"),
    ("Wiki", "Raw"),
    ("Projects",),
    ("Templates",),
)

_TEMPLATE_MAP: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("gitignore",), (".gitignore",)),
    (("Wiki.base",), ("Wiki.base",)),
    (("SCHEMA.md",), ("Wiki", "SCHEMA.md")),
    (("index.md",), ("Wiki", "index.md")),
    (("log.md",), ("Wiki", "log.md")),
    (("Templates", "Wiki Issue.md"), ("Templates", "Wiki Issue.md")),
    (("Templates", "Wiki Design.md"), ("Templates", "Wiki Design.md")),
    (("Templates", "Wiki Pattern.md"), ("Templates", "Wiki Pattern.md")),
)

_LOCK_GUARD = threading.Lock()
_INPROC_LOCKS: dict[Path, threading.RLock] = {}
_LOCK_STATE: dict[Path, tuple[int, Any]] = {}


def _resolve_lock_path(vault: Path) -> Path:
    resolved_vault = vault.resolve(strict=False)
    git_dir = resolved_vault / ".git"
    if git_dir.is_dir():
        return git_dir / "llm-wiki.lock"
    digest = hashlib.sha256(str(resolved_vault).encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"llm-wiki-{digest}.lock"


@contextmanager
def vault_lock(vault: Path) -> Iterator[None]:
    """Acquire a re-entrant in-process and cross-process advisory flock for vault."""
    lock_path = _resolve_lock_path(vault)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with _LOCK_GUARD:
        rlock = _INPROC_LOCKS.get(lock_path)
        if rlock is None:
            rlock = threading.RLock()
            _INPROC_LOCKS[lock_path] = rlock

    rlock.acquire()
    try:
        with _LOCK_GUARD:
            depth, fh = _LOCK_STATE.get(lock_path, (0, None))
            if depth == 0:
                fh = open(lock_path, "a+", encoding="utf-8")
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                except Exception:
                    fh.close()
                    raise
            _LOCK_STATE[lock_path] = (depth + 1, fh)

        try:
            yield
        finally:
            with _LOCK_GUARD:
                depth, fh = _LOCK_STATE[lock_path]
                if depth <= 1:
                    _LOCK_STATE.pop(lock_path, None)
                    if fh is not None:
                        try:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                        finally:
                            fh.close()
                else:
                    _LOCK_STATE[lock_path] = (depth - 1, fh)
    finally:
        rlock.release()


def _run_git(
    vault: Path,
    args: list[str],
    disable_gpgsign: bool = False,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    cmd = ["git", "-C", str(vault)]
    if disable_gpgsign:
        cmd.extend(["-c", "commit.gpgsign=false"])
    cmd.extend(args)
    return subprocess.run(cmd, capture_output=True, text=text, check=False)


def _is_git_repo(vault: Path) -> bool:
    if not (vault / ".git").exists():
        return False
    res = _run_git(vault, ["rev-parse", "--is-inside-work-tree"])
    return res.returncode == 0 and res.stdout.strip() == "true"


def _has_commits(vault: Path) -> bool:
    res = _run_git(vault, ["rev-parse", "--verify", "HEAD"])
    return res.returncode == 0


def _has_git_identity(vault: Path) -> bool:
    has_name = bool(os.environ.get("GIT_AUTHOR_NAME") and os.environ.get("GIT_COMMITTER_NAME"))
    has_email = bool(os.environ.get("GIT_AUTHOR_EMAIL") and os.environ.get("GIT_COMMITTER_EMAIL"))
    if not has_name:
        res = _run_git(vault, ["config", "--get", "user.name"])
        has_name = res.returncode == 0 and bool(res.stdout.strip())
    if not has_email:
        res = _run_git(vault, ["config", "--get", "user.email"])
        has_email = res.returncode == 0 and bool(res.stdout.strip())
    return has_name and has_email


def _head_sha(vault: Path) -> str | None:
    res = _run_git(vault, ["rev-parse", "HEAD"])
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return None


def _dirty_paths(vault: Path, pathspecs: tuple[str, ...] | None = None) -> list[str]:
    args = ["status", "--porcelain", "-z", "-uall"]
    if pathspecs is not None:
        args.append("--")
        args.extend(pathspecs)
    res = _run_git(vault, args, text=False)
    if res.returncode != 0:
        return []

    raw = res.stdout.decode("utf-8", errors="replace")
    if not raw:
        return []

    tokens = raw.split("\0")
    paths: list[str] = []
    seen: set[str] = set()
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        if not entry:
            i += 1
            continue
        status_xy = entry[:2]
        path1 = entry[3:] if len(entry) > 3 else ""
        if path1 and path1 not in seen:
            seen.add(path1)
            paths.append(path1)
        if ("R" in status_xy or "C" in status_xy) and i + 1 < len(tokens):
            path2 = tokens[i + 1]
            if path2 and path2 not in seen:
                seen.add(path2)
                paths.append(path2)
            i += 2
        else:
            i += 1
    return paths


def has_auto_changes(vault: Path) -> bool:
    """Return True if any LLM-managed AUTO_COMMIT_PATHS are dirty in the vault Git repo."""
    if not _is_git_repo(vault):
        return False
    return bool(_dirty_paths(vault, AUTO_COMMIT_PATHS))


def init_vault(config: WikiConfig, templates_dir: Path, init_git: bool = True) -> dict[str, Any]:
    """Initialize vault folders and copy-if-missing templates, sync index, and optionally init Git."""
    vault = config.vault
    vault.mkdir(parents=True, exist_ok=True)

    created_dirs: list[str] = []
    for parts in _VAULT_DIRS:
        target_dir = vault.joinpath(*parts)
        if not target_dir.exists():
            target_dir.mkdir(parents=True, exist_ok=True)
            created_dirs.append(target_dir.relative_to(vault).as_posix())

    created_files: list[str] = []
    skipped_files: list[str] = []
    for src_parts, dst_parts in _TEMPLATE_MAP:
        src = templates_dir.joinpath(*src_parts)
        dst = vault.joinpath(*dst_parts)
        if dst.exists() or dst.is_symlink():
            skipped_files.append(dst.relative_to(vault).as_posix())
            continue
        if not src.is_file():
            raise FileNotFoundError(f"Missing template file: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        created_files.append(dst.relative_to(vault).as_posix())

    index_result = sync_index(vault)

    git_initialized = False
    committed = False
    commit_sha: str | None = None
    note_msg: str | None = None

    if init_git:
        if not _is_git_repo(vault):
            init_res = _run_git(vault, ["init"])
            if init_res.returncode != 0:
                raise RuntimeError(f"git init failed: {init_res.stderr.strip()}")
            git_initialized = True

        cfg_res = _run_git(vault, ["config", "--local", "commit.gpgsign", "false"])
        if cfg_res.returncode != 0:
            raise RuntimeError(f"git config commit.gpgsign failed: {cfg_res.stderr.strip()}")

        if not _has_commits(vault):
            if _has_git_identity(vault):
                add_res = _run_git(vault, ["add", "-A"])
                if add_res.returncode != 0:
                    raise RuntimeError(f"git add failed: {add_res.stderr.strip()}")
                if _dirty_paths(vault):
                    commit_res = _run_git(
                        vault,
                        ["commit", "-m", "chore: initialize llm-wiki vault"],
                        disable_gpgsign=True,
                    )
                    if commit_res.returncode != 0:
                        raise RuntimeError(f"git commit failed: {commit_res.stderr.strip()}")
                    committed = True
                    commit_sha = _head_sha(vault)
            else:
                note_msg = (
                    "Skipped initial vault commit because git user.name and "
                    "user.email are not configured."
                )

    return {
        "vault": str(vault),
        "created_dirs": created_dirs,
        "created_files": created_files,
        "skipped_files": skipped_files,
        "index": index_result,
        "git_initialized": git_initialized,
        "committed": committed,
        "commit_sha": commit_sha,
        "note": note_msg,
    }


def commit_vault(
    vault: Path,
    message: str | None = None,
    scope: str = "auto",
) -> dict[str, Any]:
    """Commit vault changes under an advisory lock with commit.gpgsign=false."""
    if scope not in ("auto", "all"):
        raise ValueError(f"Invalid commit scope {scope!r}; expected 'auto' or 'all'")

    if not _is_git_repo(vault):
        return {
            "committed": False,
            "commit_sha": None,
            "files": [],
            "reason": "not a git repository",
        }

    with vault_lock(vault):
        pathspecs = AUTO_COMMIT_PATHS if scope == "auto" else None
        dirty = _dirty_paths(vault, pathspecs)
        if not dirty:
            return {
                "committed": False,
                "commit_sha": None,
                "files": [],
                "reason": "clean",
            }

        if not _has_git_identity(vault):
            return {
                "committed": False,
                "commit_sha": None,
                "files": [],
                "reason": "git user.name/user.email not configured",
            }

        if scope == "auto":
            add_res = _run_git(vault, ["add", "-A", "--", *dirty])
            if add_res.returncode != 0:
                raise RuntimeError(f"git add failed: {add_res.stderr.strip()}")
            commit_msg = (message or "").strip() or "wiki(auto): sync wiki updates"
            commit_res = _run_git(
                vault,
                ["commit", "-m", commit_msg, "--", *dirty],
                disable_gpgsign=True,
            )
        else:
            add_res = _run_git(vault, ["add", "-A"])
            if add_res.returncode != 0:
                raise RuntimeError(f"git add failed: {add_res.stderr.strip()}")
            commit_msg = (message or "").strip() or "wiki: snapshot vault"
            commit_res = _run_git(
                vault,
                ["commit", "-m", commit_msg],
                disable_gpgsign=True,
            )

        if commit_res.returncode != 0:
            raise RuntimeError(f"git commit failed: {commit_res.stderr.strip()}")

        return {
            "committed": True,
            "commit_sha": _head_sha(vault),
            "files": dirty,
            "reason": "committed",
        }
