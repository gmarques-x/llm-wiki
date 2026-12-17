#!/usr/bin/env bash
# Standalone, non-destructive installer for llm-wiki.
# Links the CLI, Antigravity plugin, optional Claude/Codex skill, and dotfiles doctor check,
# then initializes the Obsidian vault (copy-if-missing + local unsigned Git repo).
#
# Usage:
#   ./install.sh [OPTIONS]
#
# Options:
#   --demo              Preview all planned actions without modifying the filesystem
#   --plain             Plain line-by-line output (default; kept for parity)
#   --non-interactive   Run without interactive prompts
#   --uninstall         Remove ONLY symlinks owned by llm-wiki (never deletes ~/Notes)
#   --vault DIR         Target Obsidian vault path (default: env / config / ~/Notes)
#   --dev-dir DIR       Target Developer workspace root (default: env / config / ~/Developer)
#   --no-git            Skip Git initialization during vault init
#   -h, --help          Show this help
set -uo pipefail

REPO_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLI_BIN="$REPO_DIR/bin/llm-wiki"
DOCTOR_BIN="$REPO_DIR/bin/llm-wiki-doctor"
PLUGIN_DIR="$REPO_DIR/plugin"
SKILL_DIR="$REPO_DIR/plugin/skills/llm-wiki"

XDG_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_STATE="${XDG_STATE_HOME:-$HOME/.local/state}"
BACKUP_ROOT="$XDG_STATE/llm-wiki/backup/$(date +%Y%m%d-%H%M%S)"

usage() {
  cat <<'EOF'
Usage: install.sh [OPTIONS]

Install or uninstall llm-wiki non-destructively.

Options:
  --demo              Preview planned symlinks and vault init with zero writes
  --plain             Classic line-by-line output
  --non-interactive   Run without interactive prompts
  --uninstall         Remove ONLY symlinks owned by llm-wiki (never deletes vault notes)
  --vault DIR         Override vault directory passed to `llm-wiki init`
  --dev-dir DIR       Override developer root passed to `llm-wiki init`
  --no-git            Pass --no-git to `llm-wiki init`
  -h, --help          Show this help
EOF
}

DEMO_FLAG=0
PLAIN_FLAG=0
NONINTERACTIVE_FLAG=0
UNINSTALL_FLAG=0
NO_GIT_FLAG=0
VAULT_ARG=""
DEV_DIR_ARG=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --demo)
      DEMO_FLAG=1
      ;;
    --plain)
      PLAIN_FLAG=1
      ;;
    --non-interactive)
      NONINTERACTIVE_FLAG=1
      PLAIN_FLAG=1
      ;;
    --uninstall)
      UNINSTALL_FLAG=1
      ;;
    --no-git)
      NO_GIT_FLAG=1
      ;;
    --vault)
      shift
      [ "$#" -gt 0 ] && [ -n "$1" ] || { printf 'install.sh: --vault requires a directory\n' >&2; exit 2; }
      VAULT_ARG="$1"
      ;;
    --vault=*)
      VAULT_ARG="${1#--vault=}"
      [ -n "$VAULT_ARG" ] || { printf 'install.sh: --vault requires a directory\n' >&2; exit 2; }
      ;;
    --dev-dir)
      shift
      [ "$#" -gt 0 ] && [ -n "$1" ] || { printf 'install.sh: --dev-dir requires a directory\n' >&2; exit 2; }
      DEV_DIR_ARG="$1"
      ;;
    --dev-dir=*)
      DEV_DIR_ARG="${1#--dev-dir=}"
      [ -n "$DEV_DIR_ARG" ] || { printf 'install.sh: --dev-dir requires a directory\n' >&2; exit 2; }
      ;;
    *)
      printf 'install.sh: unknown option: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

if [ "$DEMO_FLAG" = 1 ] && [ "$UNINSTALL_FLAG" = 1 ]; then
  printf 'install.sh: --demo and --uninstall are mutually exclusive\n' >&2
  exit 2
fi

if [ -t 1 ]; then
  B=$'\033[1m' DIM=$'\033[2m' G=$'\033[32m' Y=$'\033[33m' C=$'\033[36m' R=$'\033[31m' N=$'\033[0m'
else
  B="" DIM="" G="" Y="" C="" R="" N=""
fi

ERROR_COUNT=0
step_hdr() { printf '\n%s[%s]%s %s\n' "$B$C" "$1" "$N" "$2"; }
ok()       { printf '  %s✓%s %s\n' "$G" "$N" "$1"; }
warn()     { printf '  %s!%s %s\n' "$Y" "$N" "$1"; }
err()      { ERROR_COUNT=$((ERROR_COUNT + 1)); printf '  %s✗%s %s\n' "$R" "$N" "$1" >&2; }
info()     { printf '  %s·%s %s\n' "$DIM" "$N" "$1"; }
pretty() {
  case "$1" in
    "$HOME") printf '~' ;;
    "$HOME"/*) printf '~/%s' "${1#"$HOME"/}" ;;
    *) printf '%s' "$1" ;;
  esac
}

is_owned_link() {
  local dest="$1" prefix="$2"
  [ -L "$dest" ] || return 1
  local target
  target="$(readlink "$dest")"
  case "$target" in
    "$prefix"/*|"$prefix") return 0 ;;
  esac
  return 1
}

backup_existing() {
  local path="$1"
  mkdir -p "$BACKUP_ROOT" || return 1
  local rel
  case "$path" in
    "$HOME"/*) rel="${path#"$HOME"/}" ;;
    *) rel="$(basename "$path")" ;;
  esac
  local dst="$BACKUP_ROOT/$rel"
  mkdir -p "$(dirname "$dst")" || return 1
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    dst="${dst}.$$"
  fi
  mv "$path" "$dst" || return 1
  warn "Backed up existing $(pretty "$path") -> $(pretty "$dst")"
}

safe_link() {
  local src="$1" dest="$2" label="$3"
  local parent
  parent="$(dirname "$dest")"
  if [ -L "$parent" ]; then
    err "$label: parent $(pretty "$parent") is a symlink; refusing to replace"
    return 1
  fi
  mkdir -p "$parent" || { err "$label: failed to create $(pretty "$parent")"; return 1; }

  if [ -L "$dest" ]; then
    if [ "$(readlink "$dest")" = "$src" ]; then
      ok "$label (already linked)"
      return 0
    fi
    if is_owned_link "$dest" "$REPO_DIR"; then
      rm "$dest" || { err "$label: failed to update existing symlink"; return 1; }
    else
      backup_existing "$dest" || { err "$label: failed to back up existing symlink"; return 1; }
    fi
  elif [ -e "$dest" ]; then
    backup_existing "$dest" || { err "$label: failed to back up existing target"; return 1; }
  fi

  if ln -s "$src" "$dest"; then
    ok "$label -> $(pretty "$src")"
    return 0
  fi
  err "$label: failed to create symlink"
  return 1
}

unlink_owned() {
  local dest="$1" label="$2"
  if is_owned_link "$dest" "$REPO_DIR"; then
    if rm "$dest"; then
      ok "Removed $label ($(pretty "$dest"))"
    else
      err "Failed to remove $label ($(pretty "$dest"))"
    fi
  elif [ -e "$dest" ] || [ -L "$dest" ]; then
    info "Preserved non-owned $label ($(pretty "$dest"))"
  else
    info "Not installed: $label"
  fi
}

resolve_preview_vault() {
  if [ -n "$VAULT_ARG" ]; then
    printf '%s' "$VAULT_ARG"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    PYTHONPATH="$REPO_DIR/lib${PYTHONPATH:+:$PYTHONPATH}" python3 -B -c 'from llm_wiki.config import load_config; print(load_config().vault)' 2>/dev/null && return 0
  fi
  printf '%s' "$HOME/Notes"
}

run_demo() {
  local preview_vault
  preview_vault="$(resolve_preview_vault)"

  printf '%sllm-wiki installer demo (zero writes — no changes will be made)%s\n' "$B$C" "$N"
  step_hdr "1" "Planned symlinks"
  info "~/.local/bin/llm-wiki -> $(pretty "$CLI_BIN")"
  if [ -d "$HOME/.gemini" ]; then
    info "~/.gemini/config/plugins/llm-wiki -> $(pretty "$PLUGIN_DIR")"
  else
    info "Skip ~/.gemini/config/plugins/llm-wiki (~/.gemini not present)"
  fi
  if [ -d "$HOME/.claude" ]; then
    info "~/.claude/skills/llm-wiki -> $(pretty "$SKILL_DIR")"
  else
    info "Skip ~/.claude/skills/llm-wiki (~/.claude not present)"
  fi
  if [ -d "$HOME/.codex" ] || [ -d "$HOME/.agents/skills" ]; then
    info "~/.agents/skills/llm-wiki -> $(pretty "$SKILL_DIR")"
  else
    info "Skip ~/.agents/skills/llm-wiki (~/.codex and ~/.agents/skills not present)"
  fi
  info "$(pretty "$XDG_CONFIG/dotfiles/doctor.d/llm-wiki") -> $(pretty "$DOCTOR_BIN")"

  step_hdr "2" "Planned vault initialization (copy-if-missing)"
  info "Target vault: $(pretty "$preview_vault")"
  if [ -n "$DEV_DIR_ARG" ]; then
    info "Dev root: $(pretty "$DEV_DIR_ARG")"
  fi
  if [ "$NO_GIT_FLAG" = 1 ]; then
    info "Git initialization: skipped (--no-git)"
  else
    info "Git initialization: local unsigned repo (commit.gpgsign=false)"
  fi

  printf '\n%sDry-run preview complete; no files or symlinks were modified.%s\n' "$G" "$N"
}

run_uninstall() {
  printf '%sllm-wiki uninstaller%s (%s)\n' "$B$C" "$N" "$(pretty "$REPO_DIR")"
  step_hdr "1" "Removing llm-wiki-owned symlinks"

  unlink_owned "$HOME/.local/bin/llm-wiki" "CLI"
  unlink_owned "$HOME/.gemini/config/plugins/llm-wiki" "Gemini plugin"
  unlink_owned "$HOME/.claude/skills/llm-wiki" "Claude skill"
  unlink_owned "$HOME/.agents/skills/llm-wiki" "Codex skill"
  unlink_owned "$XDG_CONFIG/dotfiles/doctor.d/llm-wiki" "dotfiles doctor check"

  step_hdr "2" "Vault preservation"
  ok "Preserved all vault notes, Wiki/, Projects/, and Git history untouched"

  if [ "$ERROR_COUNT" -gt 0 ]; then
    printf '\n%s! Uninstall finished with %d error(s)%s\n' "$B$R" "$ERROR_COUNT" "$N" >&2
    exit 1
  fi
  printf '\n%s✓ llm-wiki uninstalled cleanly%s\n' "$B$G" "$N"
}

run_install() {
  printf '%sllm-wiki installer%s (%s)\n' "$B$C" "$N" "$(pretty "$REPO_DIR")"

  if ! command -v python3 >/dev/null 2>&1; then
    err "python3 is required (Python 3.9+)"
    exit 1
  fi

  step_hdr "1" "Linking CLI and AI agent integrations"
  safe_link "$CLI_BIN" "$HOME/.local/bin/llm-wiki" "CLI (~/.local/bin/llm-wiki)"

  if [ -d "$HOME/.gemini" ]; then
    safe_link "$PLUGIN_DIR" "$HOME/.gemini/config/plugins/llm-wiki" "Antigravity plugin (~/.gemini/config/plugins/llm-wiki)"
  else
    info "Skipped Antigravity plugin (~/.gemini not found)"
  fi

  if [ -d "$HOME/.claude" ]; then
    safe_link "$SKILL_DIR" "$HOME/.claude/skills/llm-wiki" "Claude skill (~/.claude/skills/llm-wiki)"
  else
    info "Skipped Claude skill (~/.claude not found)"
  fi

  if [ -d "$HOME/.codex" ] || [ -d "$HOME/.agents/skills" ]; then
    safe_link "$SKILL_DIR" "$HOME/.agents/skills/llm-wiki" "Codex skill (~/.agents/skills/llm-wiki)"
  else
    info "Skipped Codex skill (~/.codex and ~/.agents/skills not found)"
  fi

  safe_link "$DOCTOR_BIN" "$XDG_CONFIG/dotfiles/doctor.d/llm-wiki" "Doctor check (~/.config/dotfiles/doctor.d/llm-wiki)"

  step_hdr "2" "Initializing Obsidian vault"
  local init_args=("init")
  if [ -n "$VAULT_ARG" ]; then
    init_args+=("--vault" "$VAULT_ARG")
  fi
  if [ -n "$DEV_DIR_ARG" ]; then
    init_args+=("--dev-dir" "$DEV_DIR_ARG")
  fi
  if [ "$NO_GIT_FLAG" = 1 ]; then
    init_args+=("--no-git")
  fi

  local init_out=""
  if init_out="$("$CLI_BIN" "${init_args[@]}" 2>&1)"; then
    local line
    while IFS= read -r line; do
      [ -n "$line" ] && ok "$line"
    done <<<"$init_out"
  else
    err "llm-wiki init failed: $init_out"
  fi

  case ":${PATH:-}:" in
    *":$HOME/.local/bin:"*) ;;
    *) info "Ensure ~/.local/bin is on your PATH to run 'llm-wiki' directly" ;;
  esac

  if [ "$ERROR_COUNT" -gt 0 ]; then
    printf '\n%s! llm-wiki install finished with %d error(s)%s\n' "$B$R" "$ERROR_COUNT" "$N" >&2
    exit 1
  fi
  printf '\n%s✓ llm-wiki installed cleanly%s\n' "$B$G" "$N"
}

if [ "$DEMO_FLAG" = 1 ]; then
  run_demo
elif [ "$UNINSTALL_FLAG" = 1 ]; then
  run_uninstall
else
  run_install
fi
