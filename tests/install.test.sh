#!/usr/bin/env bash
# Sandboxed test suite for llm-wiki installer, doctor, zero-leak, and plugin checks.
# Never mutates real ~, ~/.gemini, ~/.claude, ~/.codex, ~/.agents, ~/.config, or ~/Notes.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL="$REPO_DIR/install.sh"
DOCTOR="$REPO_DIR/bin/llm-wiki-doctor"

PASS=0
FAIL=0
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/llm-wiki-install-test.XXXXXX")"
trap 'rm -rf "$TMP_ROOT"' EXIT

pass() { PASS=$((PASS + 1)); printf '  ✓ %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf '  ✗ %s\n' "$1" >&2; }

quiet() {
  "$@" >/dev/null 2>&1
}

assert_true() {
  local desc="$1"; shift
  if "$@"; then pass "$desc"; else fail "$desc"; fi
}

assert_false() {
  local desc="$1"; shift
  if "$@"; then fail "$desc"; else pass "$desc"; fi
}

assert_eq() {
  local desc="$1" got="$2" want="$3"
  if [ "$got" = "$want" ]; then
    pass "$desc"
  else
    fail "$desc (got='$got', want='$want')"
  fi
}

file_sha() {
  shasum -a 256 "$1" | awk '{print $1}'
}

# Isolated global git config so tests never depend on or leak into real ~/.gitconfig
ISOLATED_GITCONFIG="$TMP_ROOT/gitconfig"
cat >"$ISOLATED_GITCONFIG" <<'EOF'
[user]
	name = Sandbox Tester
	email = sandbox@example.com
[commit]
	gpgsign = true
[gpg]
	format = ssh
[gpg "ssh"]
	program = /nonexistent/ssh-keygen
EOF

run_sandboxed() {
  local home_dir="$1"
  shift
  env \
    -u LLM_WIKI_VAULT \
    -u OBSIDIAN_VAULT \
    -u LLM_WIKI_DEV_DIR \
    -u LLM_WIKI_BUDGET_CHARS \
    HOME="$home_dir" \
    XDG_CONFIG_HOME="$home_dir/.config" \
    XDG_STATE_HOME="$home_dir/.local/state" \
    GIT_CONFIG_GLOBAL="$ISOLATED_GITCONFIG" \
    GIT_CONFIG_SYSTEM=/dev/null \
    "$@"
}

# Build standard mock home directory matching real coexistence layout
setup_mock_home() {
  local h="$1"
  mkdir -p \
    "$h/.gemini/config/plugins/superpowers" \
    "$h/.claude/skills/sibling" \
    "$h/.agents/skills/sibling" \
    "$h/.config/dotfiles/doctor.d" \
    "$h/.config/obsidian" \
    "$h/Notes/Projects" \
    "$h/Developer/dotfiles/.git"

  printf '{"name":"superpowers","version":"1.0.0"}\n' >"$h/.gemini/config/plugins/superpowers/plugin.json"
  printf '{"plugins":{"superpowers":{"enabled":true}}}\n' >"$h/.gemini/config/config.json"
  printf -- '---\nname: sibling\ndescription: sibling claude skill\n---\n' >"$h/.claude/skills/sibling/SKILL.md"
  printf -- '---\nname: sibling\ndescription: sibling codex skill\n---\n' >"$h/.agents/skills/sibling/SKILL.md"
  ln -s "$h/.config/obsidian" "$h/Notes/.obsidian"
  cat >"$h/Notes/Projects/dotfiles.md" <<'EOF'
---
status: active
project_type: tooling
stack:
  - shell
---
# dotfiles

> [!info] Summary
> Personal macOS dotfiles repository.
EOF
}

if [ ! -f "$INSTALL" ] || [ ! -f "$DOCTOR" ]; then
  printf 'Missing required artifacts: install.sh=%s, bin/llm-wiki-doctor=%s\n' "$INSTALL" "$DOCTOR" >&2
  exit 1
fi

echo "=== 1. --demo makes zero filesystem writes ==="
H1="$TMP_ROOT/home1"
setup_mock_home "$H1"
BEFORE_H1="$(cd "$H1" && find . | sort)"
CONFIG_SHA_BEFORE="$(file_sha "$H1/.gemini/config/config.json")"
DOTFILES_SHA_BEFORE="$(file_sha "$H1/Notes/Projects/dotfiles.md")"

DEMO_OUT="$(run_sandboxed "$H1" bash "$INSTALL" --demo)"
AFTER_H1="$(cd "$H1" && find . | sort)"
assert_eq "--demo leaves temp HOME completely untouched" "$AFTER_H1" "$BEFORE_H1"
assert_true "--demo output previews CLI symlink" grep -q "llm-wiki" <<<"$DEMO_OUT"
assert_true "--demo output mentions dry-run / zero writes" grep -qiE "demo|preview|no changes|zero" <<<"$DEMO_OUT"

echo "=== 2. Fresh --non-interactive install & coexistence ==="
INSTALL_OUT="$(run_sandboxed "$H1" bash "$INSTALL" --non-interactive)"
assert_true "CLI symlink created at ~/.local/bin/llm-wiki" test -L "$H1/.local/bin/llm-wiki"
assert_true "CLI symlink points to repo bin/llm-wiki" test "$H1/.local/bin/llm-wiki" -ef "$REPO_DIR/bin/llm-wiki"
assert_false "plugins/ dir is real dir (not symlink)" test -L "$H1/.gemini/config/plugins"
assert_true "Gemini plugin symlink created" test -L "$H1/.gemini/config/plugins/llm-wiki"
assert_true "Gemini plugin symlink points to repo plugin/" test "$H1/.gemini/config/plugins/llm-wiki" -ef "$REPO_DIR/plugin"
assert_false "Claude skills/ dir is real dir (not symlink)" test -L "$H1/.claude/skills"
assert_true "Claude skill symlink created" test -L "$H1/.claude/skills/llm-wiki"
assert_true "Claude skill symlink points to plugin/skills/llm-wiki" test "$H1/.claude/skills/llm-wiki" -ef "$REPO_DIR/plugin/skills/llm-wiki"
assert_false "Codex skills/ dir is real dir (not symlink)" test -L "$H1/.agents/skills"
assert_true "Codex skill symlink created" test -L "$H1/.agents/skills/llm-wiki"
assert_true "Codex skill symlink points to plugin/skills/llm-wiki" test "$H1/.agents/skills/llm-wiki" -ef "$REPO_DIR/plugin/skills/llm-wiki"
assert_true "doctor.d/llm-wiki symlink created" test -L "$H1/.config/dotfiles/doctor.d/llm-wiki"
assert_true "doctor.d/llm-wiki points to bin/llm-wiki-doctor" test "$H1/.config/dotfiles/doctor.d/llm-wiki" -ef "$REPO_DIR/bin/llm-wiki-doctor"

assert_eq "~/.gemini/config/config.json untouched" "$(file_sha "$H1/.gemini/config/config.json")" "$CONFIG_SHA_BEFORE"
assert_true "Sibling Gemini plugin superpowers preserved" test -f "$H1/.gemini/config/plugins/superpowers/plugin.json"
assert_true "Sibling Claude skill preserved" test -f "$H1/.claude/skills/sibling/SKILL.md"
assert_true "Sibling Codex skill preserved" test -f "$H1/.agents/skills/sibling/SKILL.md"
assert_eq "Existing Notes/Projects/dotfiles.md not overwritten" "$(file_sha "$H1/Notes/Projects/dotfiles.md")" "$DOTFILES_SHA_BEFORE"
assert_true "Notes/.obsidian symlink preserved" test -L "$H1/Notes/.obsidian"

assert_true "Wiki/index.md created by init" test -f "$H1/Notes/Wiki/index.md"
assert_true "Wiki/log.md created by init" test -f "$H1/Notes/Wiki/log.md"
assert_true "Wiki/SCHEMA.md created by init" test -f "$H1/Notes/Wiki/SCHEMA.md"
assert_true "Wiki.base created by init" test -f "$H1/Notes/Wiki.base"
assert_true "Private Git initialized in ~/Notes" test -d "$H1/Notes/.git"
assert_eq "Vault local commit.gpgsign set to false" "$(git -C "$H1/Notes" config --local --get commit.gpgsign)" "false"
assert_true "Vault has initial commit" git -C "$H1/Notes" rev-parse --verify HEAD >/dev/null 2>&1
assert_eq "Vault git status clean (.obsidian ignored)" "$(git -C "$H1/Notes" status --porcelain)" ""

echo "=== 3. Idempotent re-run ==="
run_sandboxed "$H1" bash "$INSTALL" --non-interactive >/dev/null
BACKUP_COUNT=0
if [ -d "$H1/.local/state/llm-wiki/backup" ]; then
  BACKUP_COUNT="$(find "$H1/.local/state/llm-wiki/backup" -mindepth 1 | wc -l | tr -d ' ')"
fi
assert_eq "Re-running install creates zero backups" "$BACKUP_COUNT" "0"
assert_eq "Notes/Projects/dotfiles.md still untouched" "$(file_sha "$H1/Notes/Projects/dotfiles.md")" "$DOTFILES_SHA_BEFORE"

echo "=== 4. Colliding non-owned file backup ==="
H2="$TMP_ROOT/home2"
setup_mock_home "$H2"
mkdir -p "$H2/.local/bin"
printf '#!/bin/sh\necho old-cli\n' >"$H2/.local/bin/llm-wiki"
OLD_CLI_SHA="$(file_sha "$H2/.local/bin/llm-wiki")"

run_sandboxed "$H2" bash "$INSTALL" --non-interactive >/dev/null
assert_true "New ~/.local/bin/llm-wiki is symlink to repo CLI" test "$H2/.local/bin/llm-wiki" -ef "$REPO_DIR/bin/llm-wiki"
BACKUP_CLI="$(find "$H2/.local/state/llm-wiki/backup" -type f -name llm-wiki | head -n 1 || true)"
assert_true "Colliding ~/.local/bin/llm-wiki was backed up" test -n "$BACKUP_CLI"
if [ -n "$BACKUP_CLI" ]; then
  assert_eq "Backed-up file preserves original contents" "$(file_sha "$BACKUP_CLI")" "$OLD_CLI_SHA"
fi

echo "=== 5. bin/llm-wiki-doctor checks ==="
assert_true "Doctor exits 0 on healthy install" quiet run_sandboxed "$H1" bash "$DOCTOR"
assert_true "Doctor exits 0 when invoked through doctor.d symlink" quiet run_sandboxed "$H1" bash "$H1/.config/dotfiles/doctor.d/llm-wiki"

# Broken/missing plugin symlink -> exit 1
rm "$H1/.gemini/config/plugins/llm-wiki"
ln -s "$TMP_ROOT/nonexistent-plugin" "$H1/.gemini/config/plugins/llm-wiki"
assert_false "Doctor warns and exits 1 when plugin symlink is broken" quiet run_sandboxed "$H1" bash "$DOCTOR"

# Restore valid plugin symlink, disable in config.json -> exit 1 without mutating config.json
rm "$H1/.gemini/config/plugins/llm-wiki"
ln -s "$REPO_DIR/plugin" "$H1/.gemini/config/plugins/llm-wiki"
printf '{"plugins":{"superpowers":{"enabled":true},"llm-wiki":{"enabled":false}}}\n' >"$H1/.gemini/config/config.json"
DISABLED_CFG_SHA="$(file_sha "$H1/.gemini/config/config.json")"
assert_false "Doctor warns and exits 1 when llm-wiki is disabled in config.json" quiet run_sandboxed "$H1" bash "$DOCTOR"
assert_eq "Doctor never modifies config.json" "$(file_sha "$H1/.gemini/config/config.json")" "$DISABLED_CFG_SHA"

# Restore enabled state -> exit 0 again
printf '{"plugins":{"superpowers":{"enabled":true}}}\n' >"$H1/.gemini/config/config.json"
assert_true "Doctor exits 0 after restoring config.json" quiet run_sandboxed "$H1" bash "$DOCTOR"

echo "=== 6. --uninstall preserves siblings and ~/Notes ==="
run_sandboxed "$H1" bash "$INSTALL" --uninstall --non-interactive >/dev/null
assert_false "CLI symlink removed on uninstall" test -e "$H1/.local/bin/llm-wiki"
assert_false "CLI dangling symlink removed on uninstall" test -L "$H1/.local/bin/llm-wiki"
assert_false "Gemini plugin symlink removed on uninstall" test -L "$H1/.gemini/config/plugins/llm-wiki"
assert_false "Claude skill symlink removed on uninstall" test -L "$H1/.claude/skills/llm-wiki"
assert_false "Codex skill symlink removed on uninstall" test -L "$H1/.agents/skills/llm-wiki"
assert_false "doctor.d/llm-wiki symlink removed on uninstall" test -L "$H1/.config/dotfiles/doctor.d/llm-wiki"

assert_true "Sibling Gemini plugin survived uninstall" test -f "$H1/.gemini/config/plugins/superpowers/plugin.json"
assert_true "Sibling Claude skill survived uninstall" test -f "$H1/.claude/skills/sibling/SKILL.md"
assert_true "Sibling Codex skill survived uninstall" test -f "$H1/.agents/skills/sibling/SKILL.md"
assert_true "Notes/Wiki/index.md preserved on uninstall" test -f "$H1/Notes/Wiki/index.md"
assert_true "Notes/.git preserved on uninstall" test -d "$H1/Notes/.git"
assert_eq "Notes/Projects/dotfiles.md preserved byte-for-byte on uninstall" "$(file_sha "$H1/Notes/Projects/dotfiles.md")" "$DOTFILES_SHA_BEFORE"

echo "=== 7. Custom --vault / --no-git & absent optional agent dirs ==="
H3="$TMP_ROOT/home3"
mkdir -p "$H3"
run_sandboxed "$H3" bash "$INSTALL" --non-interactive --vault "$H3/CustomVault" --dev-dir "$H3/Code" --no-git >/dev/null
assert_true "CLI symlink created even without agent dirs" test -L "$H3/.local/bin/llm-wiki"
assert_false "~/.gemini not created when absent" test -e "$H3/.gemini"
assert_false "~/.claude not created when absent" test -e "$H3/.claude"
assert_false "~/.agents not created when absent" test -e "$H3/.agents"
assert_true "Custom --vault initialized" test -f "$H3/CustomVault/Wiki/index.md"
assert_false "--no-git skips git init in custom vault" test -d "$H3/CustomVault/.git"

echo "=== 7b. Argument validation & pretty() boundary ==="
RC_EMPTY_VAULT=0
run_sandboxed "$H3" bash "$INSTALL" --vault "" >/dev/null 2>&1 || RC_EMPTY_VAULT=$?
assert_eq "Empty separate --vault \"\" exits 2" "$RC_EMPTY_VAULT" "2"

RC_EMPTY_DEV=0
run_sandboxed "$H3" bash "$INSTALL" --dev-dir "" >/dev/null 2>&1 || RC_EMPTY_DEV=$?
assert_eq "Empty separate --dev-dir \"\" exits 2" "$RC_EMPTY_DEV" "2"

RC_MUTUAL=0
run_sandboxed "$H3" bash "$INSTALL" --demo --uninstall >/dev/null 2>&1 || RC_MUTUAL=$?
assert_eq "Mutually exclusive --demo --uninstall exits 2" "$RC_MUTUAL" "2"

DEMO_OTHER_HOME="$(run_sandboxed "$H3" bash "$INSTALL" --demo --vault "${H3}-other/Vault")"
assert_true "pretty() preserves \$HOME-other prefix without mangling to ~-other" grep -q "${H3}-other/Vault" <<<"$DEMO_OTHER_HOME"

echo "=== 8. Zero-leak check & plugin validation ==="
LEAKS="$(python3 -B -c '
import pathlib, re, subprocess, sys
root = pathlib.Path(sys.argv[1])
tracked = subprocess.check_output(
    ["git", "-C", str(root), "ls-files", "-z"],
    text=False,
).decode("utf-8", errors="replace").split("\0")
candidates = {p for p in tracked if p}
for extra in ("install.sh", "bin/llm-wiki-doctor", "AGENTS.md", "README.md", "tests/install.test.sh"):
    if (root / extra).is_file():
        candidates.add(extra)

patterns = [
    ("private-key", re.compile("BEGIN " + "[A-Z ]*PRIVATE KEY")),
    ("token", re.compile(r"\b(gh" + r"p_|gh" + r"o_|AI" + r"za[0-9A-Za-z_-]{10}|sk" + r"-[0-9A-Za-z]{20})")),
    ("user-home-path", re.compile("/Users" + r"/(?!\.\.\.)[A-Za-z0-9._-]+")),
]
hits = []
for rel in sorted(candidates):
    p = root / rel
    if not p.is_file():
        continue
    text = p.read_text(encoding="utf-8", errors="ignore")
    for idx, line in enumerate(text.splitlines(), 1):
        for label, pat in patterns:
            if pat.search(line):
                hits.append(f"{rel}:{idx} [{label}]: {line.strip()[:80]}")
print("\n".join(hits))
' "$REPO_DIR")"
assert_eq "Zero secrets or concrete /Users/<name> paths in tracked/Task-6 files" "$LEAKS" ""

if command -v agy >/dev/null 2>&1; then
  assert_true "agy plugin validate --strict plugin passes" quiet agy plugin validate --strict "$REPO_DIR/plugin"
else
  pass "agy not installed; skipped agy plugin validate"
fi

assert_true "Shell scripts pass bash -n" bash -n "$INSTALL" "$DOCTOR" "$REPO_DIR/plugin/hooks/"*.sh "$REPO_DIR/tests/install.test.sh"

echo ""
echo "Summary: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
