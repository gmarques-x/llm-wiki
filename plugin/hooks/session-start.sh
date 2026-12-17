#!/bin/bash
set -u

resolve_script_dir() {
  local src="${BASH_SOURCE[0]}"
  local dir=""
  while [ -L "$src" ]; do
    dir="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)" || return 1
    src="$(readlink "$src")" || return 1
    case "$src" in
      /*) ;;
      *) src="$dir/$src" ;;
    esac
  done
  cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd
}

HOOK_DIR="$(resolve_script_dir 2>/dev/null || true)"
REPO_DIR=""
if [ -n "$HOOK_DIR" ]; then
  REPO_DIR="$(cd -P "$HOOK_DIR/../.." >/dev/null 2>&1 && pwd || true)"
fi

CLI_BIN=""
if [ -n "$REPO_DIR" ] && [ -x "$REPO_DIR/bin/llm-wiki" ]; then
  CLI_BIN="$REPO_DIR/bin/llm-wiki"
elif command -v llm-wiki >/dev/null 2>&1; then
  CLI_BIN="$(command -v llm-wiki)"
fi

if [ -z "$CLI_BIN" ]; then
  printf '{}\n'
  exit 0
fi

OUT=""
if OUT="$("$CLI_BIN" hook session-start 2>/dev/null)" && [ -n "$OUT" ]; then
  printf '%s\n' "$OUT"
else
  printf '{}\n'
fi
exit 0
