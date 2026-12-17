from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))


class TestConfig(unittest.TestCase):
    def test_load_config_precedence(self) -> None:
        from llm_wiki.config import WikiConfig, load_config

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()

            cfg_file = fake_home / ".config" / "llm-wiki" / "config.json"
            cfg_file.parent.mkdir(parents=True)
            cfg_vault = tmp_path / "cfg-vault"
            cfg_dev = tmp_path / "cfg-dev"
            cfg_file.write_text(
                json.dumps(
                    {
                        "vault": str(cfg_vault),
                        "dev_dir": str(cfg_dev),
                        "budget_chars": 2500,
                    }
                ),
                encoding="utf-8",
            )

            env_obsidian = tmp_path / "env-obsidian"
            env_llm_vault = tmp_path / "env-llm-vault"
            env_dev = tmp_path / "env-dev"
            explicit_vault = tmp_path / "explicit-vault"
            explicit_dev = tmp_path / "explicit-dev"

            # 1. Defaults when env and config file are absent
            missing_cfg = tmp_path / "nonexistent" / "config.json"
            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}, clear=True):
                cfg = load_config(config_path=missing_cfg)
            self.assertIsInstance(cfg, WikiConfig)
            self.assertEqual(cfg.vault, (fake_home / "Notes").resolve())
            self.assertEqual(cfg.dev_dir, (fake_home / "Developer").resolve())
            self.assertEqual(cfg.budget_chars, 4000)

            # 2. Config file beats defaults; malformed JSON is silently ignored
            malformed_cfg = tmp_path / "bad.json"
            malformed_cfg.write_text("{not valid json", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}, clear=True):
                cfg_bad = load_config(config_path=malformed_cfg)
                self.assertEqual(cfg_bad.vault, (fake_home / "Notes").resolve())
                self.assertEqual(cfg_bad.budget_chars, 4000)

                cfg_from_file = load_config(config_path=cfg_file)
                self.assertEqual(cfg_from_file.vault, cfg_vault.resolve())
                self.assertEqual(cfg_from_file.dev_dir, cfg_dev.resolve())
                self.assertEqual(cfg_from_file.budget_chars, 2500)

            # 3. OBSIDIAN_VAULT beats config.json
            with mock.patch.dict(
                os.environ,
                {"HOME": str(fake_home), "OBSIDIAN_VAULT": str(env_obsidian)},
                clear=True,
            ):
                cfg_obs = load_config(config_path=cfg_file)
                self.assertEqual(cfg_obs.vault, env_obsidian.resolve())
                self.assertEqual(cfg_obs.dev_dir, cfg_dev.resolve())

            # 4. LLM_WIKI_VAULT beats OBSIDIAN_VAULT; LLM_WIKI_DEV_DIR beats config.json
            with mock.patch.dict(
                os.environ,
                {
                    "HOME": str(fake_home),
                    "OBSIDIAN_VAULT": str(env_obsidian),
                    "LLM_WIKI_VAULT": str(env_llm_vault),
                    "LLM_WIKI_DEV_DIR": str(env_dev),
                },
                clear=True,
            ):
                cfg_env = load_config(config_path=cfg_file)
                self.assertEqual(cfg_env.vault, env_llm_vault.resolve())
                self.assertEqual(cfg_env.dev_dir, env_dev.resolve())

                # 5. Explicit args beat everything
                cfg_explicit = load_config(
                    vault=explicit_vault,
                    dev_dir=explicit_dev,
                    config_path=cfg_file,
                    budget_chars=6000,
                )
                self.assertEqual(cfg_explicit.vault, explicit_vault.resolve())
                self.assertEqual(cfg_explicit.dev_dir, explicit_dev.resolve())
                self.assertEqual(cfg_explicit.budget_chars, 6000)


class TestParser(unittest.TestCase):
    def test_parse_frontmatter_scalars_lists_and_quoted_wikilinks(self) -> None:
        from llm_wiki.parser import parse_frontmatter, parse_note

        text = (
            '---\r\n'
            'type: issue\r\n'
            'title: "Foo: Bar"\r\n'
            'status: active\r\n'
            'stack: [swift, macos]\r\n'
            'projects:\r\n'
            '  - "[[dotfiles]]"\r\n'
            '  - "[[agent-skills]]"\r\n'
            'sources:\r\n'
            '  - "repo:dotfiles/apps/build-app.sh"\r\n'
            'created: 2026-12-17\r\n'
            'updated: 2026-12-17\r\n'
            '---\r\n'
            '\r\n'
            '# Foo: Bar\r\n'
            '\r\n'
            'Body text.\r\n'
        )
        fm, body, err = parse_frontmatter(text)
        self.assertIsNone(err)
        self.assertEqual(fm["type"], "issue")
        self.assertEqual(fm["title"], "Foo: Bar")
        self.assertEqual(fm["status"], "active")
        self.assertEqual(fm["stack"], ["swift", "macos"])
        self.assertEqual(fm["projects"], ["[[dotfiles]]", "[[agent-skills]]"])
        self.assertEqual(fm["sources"], ["repo:dotfiles/apps/build-app.sh"])
        self.assertEqual(fm["created"], "2026-12-17")
        self.assertEqual(fm["updated"], "2026-12-17")
        self.assertNotIn("\r", body)
        self.assertIn("# Foo: Bar", body)

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            note_path = vault / "Wiki" / "Issues" / "foo-bar.md"
            note_path.parent.mkdir(parents=True)
            note_path.write_text(text, encoding="utf-8")
            note = parse_note(note_path, vault)
            self.assertEqual(note.rel_path, "Wiki/Issues/foo-bar.md")
            self.assertEqual(note.stem, "foo-bar")
            self.assertEqual(note.frontmatter["title"], "Foo: Bar")
            self.assertIsNone(note.frontmatter_error)

    def test_parse_frontmatter_malformed_does_not_crash(self) -> None:
        from llm_wiki.parser import parse_frontmatter

        unterminated = "---\ntitle: Broken Note\nstatus: active\n# Forgot closing fence\nBody here.\n"
        fm, body, err = parse_frontmatter(unterminated)
        self.assertEqual(fm, {})
        self.assertEqual(body, unterminated)
        self.assertIsNotNone(err)

    def test_extract_wikilinks_skips_code_and_normalizes_targets(self) -> None:
        from llm_wiki.parser import extract_wikilinks

        body = (
            "See [[dotfiles#Guardrails|guardrails]] and [[Wiki/Issues/foo]].\n"
            "Ignore `[[inline-fake]]` and ``[[double-tick-fake]]``.\n"
            "```markdown\n"
            "[[fenced-fake]]\n"
            "[[another-fenced#Section|Alias]]\n"
            "```\n"
            "~~~\n"
            "[[tilde-fenced-fake]]\n"
            "~~~\n"
            "Also ignore [[#local-heading]] only target, keep [[agent-skills|Skills]].\n"
        )
        links = extract_wikilinks(body)
        self.assertEqual(links, ["dotfiles", "Wiki/Issues/foo", "agent-skills"])

    def test_extract_summary_callout_and_section(self) -> None:
        from llm_wiki.parser import extract_section, extract_summary_callout

        body = (
            "> [!info] Summary\n"
            "> Standalone macOS toolkit for compounding developer memory.\n"
            "> Uses stdlib Python and native Obsidian Bases.\n"
            "\n"
            "## Guardrails\n"
            "- Never mutate ~/Notes during tests.\n"
            "\n"
            "## What Went Well / What Didn't\n"
            "- **Went well:** Clean stdlib parser.\n"
            "### Sub-detail\n"
            "```bash\n"
            "## not a real heading\n"
            "echo ok\n"
            "```\n"
            "- **Didn't:** Initial regex missed tilde fences.\n"
            "\n"
            "## References\n"
            "- [[SCHEMA]]\n"
        )
        summary = extract_summary_callout(body)
        self.assertEqual(
            summary,
            "Standalone macOS toolkit for compounding developer memory. Uses stdlib Python and native Obsidian Bases.",
        )

        retro = extract_section(body, "What Went Well / What Didn't")
        self.assertIn("**Went well:** Clean stdlib parser.", retro)
        self.assertIn("### Sub-detail", retro)
        self.assertIn("## not a real heading", retro)
        self.assertIn("**Didn't:** Initial regex missed tilde fences.", retro)
        self.assertNotIn("[[SCHEMA]]", retro)
        self.assertEqual(extract_section(body, "Nonexistent Section"), "")

    def test_extract_callout_matches_title_outside_code_fences(self) -> None:
        from llm_wiki.parser import extract_callout

        body = (
            "```markdown\n"
            "> [!warning] Guardrails\n"
            "> - Fake fenced guardrail.\n"
            "```\n\n"
            "> [!warning] Guardrails\n"
            "> - Keep `install.sh` Bash 3.2 compatible.\n"
            "> - Never commit secrets.\n\n"
            "Trailing prose.\n"
        )
        extracted = extract_callout(body, "Guardrails")
        self.assertEqual(
            extracted,
            "- Keep `install.sh` Bash 3.2 compatible.\n- Never commit secrets.",
        )
        self.assertEqual(extract_callout(body, "Missing"), "")


class TestIndex(unittest.TestCase):
    def test_sync_index_preserves_prose_and_check_mode(self) -> None:
        from llm_wiki.index import INDEX_END, INDEX_START, render_index_block, sync_index

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            (vault / "Wiki" / "Design").mkdir(parents=True)
            (vault / "Wiki" / "Patterns").mkdir(parents=True)
            (vault / "Wiki" / "Raw").mkdir(parents=True)

            index_path = vault / "Wiki" / "index.md"
            custom_header = "# My Custom Index\n\nKeep this intro prose intact.\n\n"
            custom_footer = "\n## Manual Notes\n\nKeep this footer intact too.\n"
            index_path.write_text(
                f"{custom_header}{INDEX_START}\n{INDEX_END}{custom_footer}",
                encoding="utf-8",
            )

            # Project note using > [!info] Summary fallback
            (vault / "Projects" / "dotfiles.md").write_text(
                "---\n"
                "status: active\n"
                "updated: 2026-12-16\n"
                "---\n\n"
                "# dotfiles\n\n"
                "> [!info] Summary\n"
                "> Personal macOS dotfiles and bootstrap scripts.\n",
                encoding="utf-8",
            )

            # Issue note using summary: frontmatter
            (vault / "Wiki" / "Issues" / "signing-trap.md").write_text(
                "---\n"
                "type: issue\n"
                'title: "Signing Trap"\n'
                "status: active\n"
                "confidence: verified\n"
                "sources:\n"
                '  - "session:2026-12-17"\n'
                "updated: 2026-12-17\n"
                'summary: "Disable commit.gpgsign in automated local vault commits."\n'
                "---\n\n"
                "# Signing Trap\n",
                encoding="utf-8",
            )

            # Check mode detects drift without modifying file
            before = index_path.read_text(encoding="utf-8")
            check_drift = sync_index(vault, check=True)
            self.assertFalse(check_drift["in_sync"])
            self.assertFalse(check_drift["changed"])
            self.assertEqual(check_drift["counts"]["projects"], 1)
            self.assertEqual(check_drift["counts"]["issues"], 1)
            self.assertEqual(index_path.read_text(encoding="utf-8"), before)

            # Sync writes deterministic categorized entries preserving custom prose
            res = sync_index(vault)
            self.assertTrue(res["in_sync"])
            self.assertTrue(res["changed"])
            updated_text = index_path.read_text(encoding="utf-8")
            self.assertTrue(updated_text.startswith(custom_header))
            self.assertTrue(updated_text.endswith(custom_footer))
            self.assertIn(
                "- [[Projects/dotfiles|dotfiles]] — Personal macOS dotfiles and bootstrap scripts. *(updated 2026-12-16)*",
                updated_text,
            )
            self.assertIn(
                "- [[Wiki/Issues/signing-trap|Signing Trap]] — Disable commit.gpgsign in automated local vault commits. *(updated 2026-12-17)*",
                updated_text,
            )
            block = render_index_block(vault)
            self.assertIn(INDEX_START, block)
            self.assertIn(INDEX_END, block)

            # Check mode now reports in_sync == True
            check_ok = sync_index(vault, check=True)
            self.assertTrue(check_ok["in_sync"])
            self.assertFalse(check_ok["changed"])

            # Re-running sync_index is idempotent
            res_again = sync_index(vault)
            self.assertTrue(res_again["in_sync"])
            self.assertFalse(res_again["changed"])

    def test_append_log_format_and_invalid_op(self) -> None:
        from llm_wiki.index import VALID_LOG_OPS, append_log

        self.assertIn("issue", VALID_LOG_OPS)
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            (vault / "Wiki").mkdir(parents=True)

            log_path = append_log(
                vault,
                op="issue",
                title="Signing trap",
                note="Documented ssh-agent hang under launchd.",
                date_str="2026-12-17",
            )
            self.assertEqual(log_path, vault / "Wiki" / "log.md")
            content = log_path.read_text(encoding="utf-8")
            self.assertIn("## [2026-12-17] issue | Signing trap", content)
            self.assertIn("- Documented ssh-agent hang under launchd.", content)

            with self.assertRaises(ValueError):
                append_log(vault, op="bogus", title="Bad op")

    def test_sync_index_and_lint_survive_non_utf8_markdown(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.index import sync_index
        from llm_wiki.lint import lint_vault

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "vault"
            dev_dir = tmp_path / "Developer"
            dev_dir.mkdir()
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            (vault / "Wiki" / "Design").mkdir(parents=True)
            (vault / "Wiki" / "Patterns").mkdir(parents=True)
            (vault / "Wiki" / "Raw").mkdir(parents=True)
            (vault / "Wiki" / "index.md").write_text("", encoding="utf-8")

            bad_note = vault / "Wiki" / "Issues" / "bad-bytes.md"
            bad_note.write_bytes(b"\xff\xfe\x00\x80invalid utf8")

            res = sync_index(vault)
            self.assertTrue(res["in_sync"])
            index_text = (vault / "Wiki" / "index.md").read_text(encoding="utf-8")
            self.assertIn("[[Wiki/Issues/bad-bytes|bad-bytes]]", index_text)
            self.assertIn("unreadable note", index_text)

            lint_res = lint_vault(WikiConfig(vault=vault, dev_dir=dev_dir))
            self.assertGreaterEqual(lint_res["errors"], 1)


class TestVault(unittest.TestCase):
    def _git_env(self, tmp_path: Path, extra_gitconfig: str = "") -> dict[str, str]:
        gitconfig = tmp_path / "gitconfig"
        gitconfig.write_text(
            "[user]\n\tname = Test User\n\temail = test@example.com\n" + extra_gitconfig,
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["HOME"] = str(tmp_path / "home")
        env["GIT_CONFIG_GLOBAL"] = str(gitconfig)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        return env

    def test_init_vault_copy_if_missing_and_git_init(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.vault import init_vault

        templates_dir = REPO_ROOT / "templates"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "home").mkdir()
            vault = tmp_path / "Notes"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Daily").mkdir(parents=True)

            existing_project = vault / "Projects" / "dotfiles.md"
            existing_project_bytes = b"---\nstatus: active\nupdated: 2026-12-15\n---\n\n# dotfiles\n\nExisting notes.\n"
            existing_project.write_bytes(existing_project_bytes)

            existing_daily = vault / "Daily" / "2026-12-17.md"
            existing_daily_bytes = b"# 2026-12-17\n\nMy private draft.\n"
            existing_daily.write_bytes(existing_daily_bytes)

            obsidian_target = tmp_path / "dotfiles-obsidian"
            obsidian_target.mkdir()
            (obsidian_target / "app.json").write_text("{}", encoding="utf-8")
            (vault / ".obsidian").symlink_to(obsidian_target)

            cfg = WikiConfig(vault=vault, dev_dir=tmp_path / "Developer")
            with mock.patch.dict(os.environ, self._git_env(tmp_path), clear=True):
                res = init_vault(cfg, templates_dir=templates_dir, init_git=True)

            self.assertTrue(res["committed"])
            self.assertEqual(existing_project.read_bytes(), existing_project_bytes)
            self.assertEqual(existing_daily.read_bytes(), existing_daily_bytes)
            self.assertTrue((vault / ".obsidian").is_symlink())

            for rel in (
                "Wiki/Issues",
                "Wiki/Design",
                "Wiki/Patterns",
                "Wiki/Raw",
                "Wiki.base",
                "Wiki/SCHEMA.md",
                "Wiki/index.md",
                "Wiki/log.md",
                ".gitignore",
                "Templates/Wiki Issue.md",
                "Templates/Wiki Design.md",
                "Templates/Wiki Pattern.md",
            ):
                self.assertTrue((vault / rel).exists(), f"Missing {rel}")

            self.assertTrue((vault / ".git").is_dir())
            gpgsign = subprocess.run(
                ["git", "-C", str(vault), "config", "--local", "--get", "commit.gpgsign"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(gpgsign.stdout.strip(), "false")

            status = subprocess.run(
                ["git", "-C", str(vault), "status", "--porcelain"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(status.stdout.strip(), "")

    def test_commit_vault_auto_scope_excludes_daily_inbox_raw_and_obsidian(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.vault import commit_vault, has_auto_changes, init_vault

        templates_dir = REPO_ROOT / "templates"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "home").mkdir()
            vault = tmp_path / "Notes"
            (vault / "Daily").mkdir(parents=True)
            (vault / "Inbox").mkdir(parents=True)
            (vault / "Wiki" / "Raw").mkdir(parents=True)
            (vault / "Daily" / "2026-12-17.md").write_text("initial daily\n", encoding="utf-8")
            (vault / "Inbox" / "draft.md").write_text("initial inbox\n", encoding="utf-8")
            (vault / "Wiki" / "Raw" / "spec.md").write_text("initial raw spec\n", encoding="utf-8")

            obsidian_target = tmp_path / "obsidian"
            obsidian_target.mkdir()
            (obsidian_target / "workspace.json").write_text("{}", encoding="utf-8")
            (vault / ".obsidian").symlink_to(obsidian_target)

            cfg = WikiConfig(vault=vault, dev_dir=tmp_path / "Developer")
            with mock.patch.dict(os.environ, self._git_env(tmp_path), clear=True):
                init_vault(cfg, templates_dir=templates_dir, init_git=True)

                # Mutate auto-scoped and excluded paths
                (vault / "Wiki" / "Issues" / "a.md").write_text("# Issue A\n", encoding="utf-8")
                (vault / "Daily" / "2026-12-17.md").write_text("edited daily\n", encoding="utf-8")
                (vault / "Inbox" / "draft.md").write_text("edited inbox\n", encoding="utf-8")
                (vault / "Wiki" / "Raw" / "spec.md").write_text("tampered raw spec\n", encoding="utf-8")

                self.assertTrue(has_auto_changes(vault))
                res = commit_vault(vault, message="wiki(auto): test", scope="auto")

            self.assertTrue(res["committed"])
            self.assertIsNotNone(res["commit_sha"])
            self.assertEqual(res["files"], ["Wiki/Issues/a.md"])

            # Committed tree changed only Wiki/Issues/a.md
            show = subprocess.run(
                ["git", "-C", str(vault), "show", "--name-only", "--format=", res["commit_sha"]],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(show.stdout.strip().splitlines(), ["Wiki/Issues/a.md"])

            # Daily, Inbox, and Wiki/Raw/spec.md remain dirty
            status = subprocess.run(
                ["git", "-C", str(vault), "status", "--porcelain"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("Daily/2026-12-17.md", status)
            self.assertIn("Inbox/draft.md", status)
            self.assertIn("Wiki/Raw/spec.md", status)
            self.assertNotIn(".obsidian", status)
            self.assertFalse(has_auto_changes(vault))

    def test_commit_vault_bypasses_global_gpgsign_true(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.vault import commit_vault, init_vault, vault_lock

        templates_dir = REPO_ROOT / "templates"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "home").mkdir()
            vault = tmp_path / "Notes"
            cfg = WikiConfig(vault=vault, dev_dir=tmp_path / "Developer")
            env = self._git_env(
                tmp_path,
                extra_gitconfig=(
                    "[commit]\n\tgpgsign = true\n"
                    "[gpg]\n\tformat = ssh\n"
                    "[gpg \"ssh\"]\n\tprogram = /nonexistent/signer\n"
                ),
            )

            with mock.patch.dict(os.environ, env, clear=True):
                init_res = init_vault(cfg, templates_dir=templates_dir, init_git=True)
                self.assertTrue(init_res["committed"])

                (vault / "Wiki" / "Patterns" / "p.md").write_text("# Pattern P\n", encoding="utf-8")
                with vault_lock(vault):
                    commit_res = commit_vault(vault, message="wiki(auto): pattern p", scope="auto")
                self.assertTrue(commit_res["committed"])
                self.assertIsNotNone(commit_res["commit_sha"])
                self.assertEqual(commit_res["files"], ["Wiki/Patterns/p.md"])

    def test_commit_vault_auto_handles_deletion_and_ignores_prestaged_daily(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.vault import commit_vault, init_vault

        templates_dir = REPO_ROOT / "templates"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "home").mkdir()
            vault = tmp_path / "Notes"
            (vault / "Daily").mkdir(parents=True)
            (vault / "Daily" / "2026-12-17.md").write_text("day 1\n", encoding="utf-8")
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            issue_file = vault / "Wiki" / "Issues" / "obsolete.md"
            issue_file.write_text("# Obsolete\n", encoding="utf-8")

            cfg = WikiConfig(vault=vault, dev_dir=tmp_path / "Developer")
            with mock.patch.dict(os.environ, self._git_env(tmp_path), clear=True):
                init_vault(cfg, templates_dir=templates_dir, init_git=True)

                # Pre-stage a human edit in Daily/ and delete a tracked Wiki/Issues file
                (vault / "Daily" / "2026-12-17.md").write_text("day 2\n", encoding="utf-8")
                subprocess.run(
                    ["git", "-C", str(vault), "add", "Daily/2026-12-17.md"],
                    check=True,
                )
                issue_file.unlink()

                res = commit_vault(vault, message="wiki(auto): remove obsolete", scope="auto")
                self.assertTrue(res["committed"])
                self.assertEqual(res["files"], ["Wiki/Issues/obsolete.md"])

                # Daily/2026-12-17.md was NOT committed by scope="auto"
                show = subprocess.run(
                    ["git", "-C", str(vault), "show", "--name-only", "--format=", res["commit_sha"]],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(show.stdout.strip().splitlines(), ["Wiki/Issues/obsolete.md"])

                # scope="all" commits the remaining human edit
                res_all = commit_vault(vault, message="snapshot", scope="all")
                self.assertTrue(res_all["committed"])
                self.assertEqual(res_all["files"], ["Daily/2026-12-17.md"])

    def test_init_vault_without_git_identity_succeeds_without_commit(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.index import render_index_block
        from llm_wiki.vault import init_vault, vault_lock

        templates_dir = REPO_ROOT / "templates"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "home").mkdir()
            vault = tmp_path / "Notes"
            (vault / "Wiki" / "Raw").mkdir(parents=True)
            (vault / "Wiki" / "Raw" / "spec.pdf").write_bytes(b"%PDF-1.4")

            cfg = WikiConfig(vault=vault, dev_dir=tmp_path / "Developer")
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(tmp_path / "home"),
                "GIT_CONFIG_GLOBAL": str(tmp_path / "empty-gitconfig"),
                "GIT_CONFIG_NOSYSTEM": "1",
            }
            (tmp_path / "empty-gitconfig").write_text("", encoding="utf-8")

            with mock.patch.dict(os.environ, env, clear=True):
                res = init_vault(cfg, templates_dir=templates_dir, init_git=True)
                self.assertFalse(res["committed"])
                self.assertIsNotNone(res["note"])

            block = render_index_block(vault)
            self.assertIn("[[Wiki/Raw/spec.pdf|spec.pdf]]", block)

            with vault_lock(tmp_path / "non-git-vault"):
                pass


class TestContext(unittest.TestCase):
    def test_infer_repo_stack_detects_common_ecosystems(self) -> None:
        from llm_wiki.context import infer_repo_stack

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            swift_repo = tmp_path / "swift-app"
            swift_repo.mkdir()
            (swift_repo / "Package.swift").write_text("// swift-tools-version:5.9\n", encoding="utf-8")
            (swift_repo / ".build").mkdir()
            (swift_repo / ".build" / "ignored.py").write_text("print(1)\n", encoding="utf-8")
            (swift_repo / "node_modules").mkdir()
            (swift_repo / "node_modules" / "package.json").write_text("{}", encoding="utf-8")
            swift_stack = infer_repo_stack(swift_repo)
            self.assertIn("swift", swift_stack)
            self.assertIn("macos", swift_stack)
            self.assertNotIn("python", swift_stack)
            self.assertNotIn("node", swift_stack)

            web_repo = tmp_path / "web-app"
            web_repo.mkdir()
            (web_repo / "package.json").write_text('{"name":"web-app"}', encoding="utf-8")
            (web_repo / "tsconfig.json").write_text("{}", encoding="utf-8")
            web_stack = infer_repo_stack(web_repo)
            self.assertIn("web", web_stack)
            self.assertIn("node", web_stack)
            self.assertIn("typescript", web_stack)

            godot_repo = tmp_path / "godot-game"
            godot_repo.mkdir()
            (godot_repo / "project.godot").write_text("[application]\n", encoding="utf-8")
            godot_stack = infer_repo_stack(godot_repo)
            self.assertIn("game", godot_stack)
            self.assertIn("godot", godot_stack)

            py_shell_repo = tmp_path / "tooling"
            py_shell_repo.mkdir()
            (py_shell_repo / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            (py_shell_repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
            py_shell_stack = infer_repo_stack(py_shell_repo)
            self.assertIn("shell", py_shell_stack)
            self.assertIn("python", py_shell_stack)

    def test_build_context_project_vault_and_outside_modes(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.context import build_context
        from llm_wiki.index import append_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            (vault / "Wiki" / "Design").mkdir(parents=True)
            (vault / "Wiki" / "Patterns").mkdir(parents=True)
            (vault / "Inbox").mkdir(parents=True)
            (vault / "Inbox" / "clip-1.md").write_text("idea 1\n", encoding="utf-8")
            (vault / "Inbox" / "clip-2.txt").write_text("idea 2\n", encoding="utf-8")

            repo_dir = dev_dir / "my-app"
            repo_dir.mkdir(parents=True)
            (repo_dir / "Package.swift").write_text("// swift\n", encoding="utf-8")

            (vault / "Projects" / "my-app.md").write_text(
                (
                    "---\n"
                    "stack: [swift, macos]\n"
                    "summary: Native macOS menu bar utility.\n"
                    "---\n\n"
                    "# my-app\n\n"
                    "## Guardrails\n"
                    "- Always sign helper binaries with the local cert.\n\n"
                    "## What Went Well / What Didn't\n"
                    "- Direct SwiftPM build worked cleanly; ad-hoc signing broke TCC.\n"
                ),
                encoding="utf-8",
            )

            (vault / "Wiki" / "Issues" / "direct-tcc-fix.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Direct TCC Fix\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "projects:\n"
                    '  - "[[my-app]]"\n'
                    "stack: [swift, macos]\n"
                    "sources:\n"
                    '  - "repo:my-app/Package.swift"\n'
                    "updated: 2026-12-17\n"
                    "summary: Sign with stable local cert to preserve TCC grants.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )
            (vault / "Wiki" / "Issues" / "swift-stack-only.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Swift Stack Only\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "projects: []\n"
                    "stack: [swift]\n"
                    "sources:\n"
                    '  - "repo:other/Package.swift"\n'
                    "updated: 2026-12-17\n"
                    "summary: SwiftPM cache tip.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )
            (vault / "Wiki" / "Issues" / "godot-unrelated.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Godot Unrelated\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "projects: []\n"
                    "stack: [godot]\n"
                    "sources:\n"
                    '  - "repo:game/project.godot"\n'
                    "updated: 2026-12-17\n"
                    "summary: Godot tilemap quirk.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            append_log(vault, "issue", "Direct TCC Fix", note="Captured signing fix", date_str="2026-12-17")

            cfg = WikiConfig(vault=vault, dev_dir=dev_dir)

            # 1. Project mode
            proj_res = build_context(cfg, repo_dir)
            self.assertEqual(proj_res["mode"], "project")
            self.assertEqual(proj_res["repo"], "my-app")
            self.assertIn("swift", proj_res["stack"])
            self.assertIn("macos", proj_res["stack"])
            self.assertFalse(proj_res["truncated"])
            md = proj_res["markdown"]
            self.assertIn("Native macOS menu bar utility.", md)
            self.assertIn("Always sign helper binaries with the local cert.", md)
            self.assertIn("Direct SwiftPM build worked cleanly", md)
            self.assertLess(md.index("Direct TCC Fix"), md.index("Swift Stack Only"))
            if "Godot Unrelated" in md:
                self.assertLess(md.index("Swift Stack Only"), md.index("Godot Unrelated"))

            # 2. Vault mode
            vault_res = build_context(cfg, vault)
            self.assertEqual(vault_res["mode"], "vault")
            self.assertIsNone(vault_res["repo"])
            vmd = vault_res["markdown"]
            self.assertIn("Projects", vmd)
            self.assertIn("Issues", vmd)
            self.assertIn("Direct TCC Fix", vmd)
            self.assertIn("Inbox", vmd)
            self.assertIn("2", vmd)

            # 3. Outside mode
            outside_res = build_context(cfg, Path("/tmp"))
            self.assertEqual(outside_res["mode"], "outside")
            self.assertIsNone(outside_res["repo"])
            self.assertLessEqual(len(outside_res["markdown"]), 300)

    def test_build_context_respects_budget_on_large_vault(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.context import build_context

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            repo_dir = dev_dir / "my-app"
            repo_dir.mkdir(parents=True)
            (repo_dir / "Package.swift").write_text("// swift\n", encoding="utf-8")

            (vault / "Projects" / "my-app.md").write_text(
                (
                    "---\n"
                    "stack: [swift, macos]\n"
                    "summary: Core project summary stays intact.\n"
                    "---\n\n"
                    "## Guardrails\n"
                    "- NEVER skip local codesign on release builds.\n"
                ),
                encoding="utf-8",
            )

            filler = "Verbose diagnostic details about Swift concurrency and macOS entitlements. " * 7
            for idx in range(160):
                note_path = vault / "Wiki" / "Issues" / f"issue-{idx:03d}.md"
                note_path.write_text(
                    (
                        "---\n"
                        "type: issue\n"
                        f"title: Verbose Swift Issue {idx:03d}\n"
                        "status: active\n"
                        "confidence: verified\n"
                        "stack: [swift, macos]\n"
                        "sources:\n"
                        '  - "repo:my-app/Package.swift"\n'
                        "updated: 2026-12-17\n"
                        f"summary: Issue {idx:03d} — {filler[:450]}\n"
                        "---\n"
                    ),
                    encoding="utf-8",
                )

            cfg = WikiConfig(vault=vault, dev_dir=dev_dir, budget_chars=4000)
            res = build_context(cfg, repo_dir, budget_chars=4000)
            self.assertLessEqual(len(res["markdown"]), 4000)
            self.assertTrue(res["truncated"])
            self.assertIn("my-app", res["markdown"])
            self.assertIn("NEVER skip local codesign on release builds.", res["markdown"])

    def test_build_context_guardrails_callout_fallback_and_merged_stack(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.context import build_context

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)

            repo_dir = dev_dir / "dotfiles"
            (repo_dir / "apps" / "Core").mkdir(parents=True)
            (repo_dir / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            # Nested 2 levels deep (beyond infer_repo_stack 1-level scan)
            (repo_dir / "apps" / "Core" / "Package.swift").write_text("// swift\n", encoding="utf-8")

            (vault / "Projects" / "dotfiles.md").write_text(
                (
                    "---\n"
                    "status: active\n"
                    "stack:\n"
                    "  - macos\n"
                    "  - shell\n"
                    "  - python\n"
                    "  - swift\n"
                    "---\n\n"
                    "# dotfiles\n\n"
                    "> [!info] Summary\n"
                    "> Personal macOS bootstrapper.\n\n"
                    "> [!warning] Guardrails\n"
                    "> - Keep `install.sh` Bash 3.2 compatible.\n"
                    "> - Never commit secrets.\n"
                ),
                encoding="utf-8",
            )

            cfg = WikiConfig(vault=vault, dev_dir=dev_dir)
            res = build_context(cfg, repo_dir)
            self.assertEqual(res["mode"], "project")
            self.assertEqual(res["stack"], ["macos", "python", "shell", "swift"])
            md = res["markdown"]
            self.assertIn("Stack: macos, python, shell, swift", md)
            self.assertIn("### Guardrails", md)
            self.assertIn("Keep `install.sh` Bash 3.2 compatible.", md)
            self.assertIn("Never commit secrets.", md)


class TestLint(unittest.TestCase):
    def _init_git_vault(self, vault: Path) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        subprocess.run(["git", "-C", str(vault), "init"], check=True, capture_output=True, env=env)
        subprocess.run(["git", "-C", str(vault), "add", "-A"], check=True, capture_output=True, env=env)
        subprocess.run(
            ["git", "-C", str(vault), "-c", "commit.gpgsign=false", "commit", "-m", "init"],
            check=True,
            capture_output=True,
            env=env,
        )

    def test_lint_vault_detects_broken_links_orphans_schema_duplicates_index_and_raw(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.index import append_log, sync_index
        from llm_wiki.lint import LintFinding, lint_vault

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            (vault / "Wiki" / "Design").mkdir(parents=True)
            (vault / "Wiki" / "Patterns").mkdir(parents=True)
            (vault / "Wiki" / "Raw").mkdir(parents=True)
            (dev_dir / "dotfiles" / ".git").mkdir(parents=True)
            (dev_dir / "uncataloged-repo" / ".git").mkdir(parents=True)

            (vault / "Projects" / "dotfiles.md").write_text(
                (
                    "---\n"
                    "summary: Dotfiles project.\n"
                    "---\n\n"
                    "## Guardrails\n"
                    "- Keep [[dotfiles#Guardrails|guardrails]] concise.\n"
                    "- See [[TCC Cert]] and [[dup-a]] and [[dup-b]] and [[broken-and-bad]].\n\n"
                    "```markdown\n"
                    "[[code-fake]]\n"
                    "```\n\n"
                    "Inline `[[inline-fake]]` should also be ignored.\n"
                ),
                encoding="utf-8",
            )

            (vault / "Wiki" / "Issues" / "tcc-cert-issue.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Local TCC Cert\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "outcome: resolved\n"
                    "projects:\n"
                    '  - "[[dotfiles]]"\n'
                    "sources:\n"
                    '  - "repo:dotfiles/apps/build.sh"\n'
                    "aliases:\n"
                    '  - "TCC Cert"\n'
                    "updated: 2026-12-17\n"
                    "summary: Use persistent local signing cert.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            (vault / "Wiki" / "Patterns" / "orphan-pat.md").write_text(
                (
                    "---\n"
                    "type: pattern\n"
                    "title: Orphan Pattern\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "outcome: worked\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "updated: 2026-12-17\n"
                    "summary: Nobody links here except index and log.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            (vault / "Wiki" / "Issues" / "broken-and-bad.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Broken And Bad\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources: []\n"
                    "updated: 2026-12-17\n"
                    'summary: ""\n'
                    "---\n\n"
                    "Links to [[does-not-exist]].\n"
                ),
                encoding="utf-8",
            )

            (vault / "Wiki" / "Design" / "dup-a.md").write_text(
                (
                    "---\n"
                    "type: design\n"
                    "title: Shared Title\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "aliases:\n"
                    '  - "Shared Alias"\n'
                    "updated: 2026-12-17\n"
                    "summary: First note.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )
            (vault / "Wiki" / "Design" / "dup-b.md").write_text(
                (
                    "---\n"
                    "type: design\n"
                    "title: Shared Title\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "aliases:\n"
                    '  - "Shared Alias"\n'
                    "updated: 2026-12-17\n"
                    "summary: Second note.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            raw_spec = vault / "Wiki" / "Raw" / "spec.md"
            raw_spec.write_text("# Original Spec\n", encoding="utf-8")

            # Sync index & log before adding one extra note so index becomes stale,
            # while orphan-pat is present in index.md and log.md.
            sync_index(vault)
            append_log(vault, "pattern", "Orphan Pattern", note="Added [[orphan-pat]]", date_str="2026-12-17")
            self._init_git_vault(vault)

            # Modify tracked raw file and make index stale
            raw_spec.write_text("# Tampered Spec\n", encoding="utf-8")
            (vault / "Wiki" / "Patterns" / "extra-new.md").write_text(
                (
                    "---\n"
                    "type: pattern\n"
                    "title: Extra New\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "updated: 2026-12-17\n"
                    "summary: Added after last index sync.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            cfg = WikiConfig(vault=vault, dev_dir=dev_dir)
            res = lint_vault(cfg)
            self.assertFalse(res["ok"])
            self.assertGreater(res["errors"], 0)
            self.assertGreater(res["warnings"], 0)
            self.assertGreater(res["infos"], 0)

            sample = LintFinding(severity="info", code="x", path="y", message="z")
            self.assertEqual(sample.code, "x")

            findings = res["findings"]
            codes_by_path = {(f["severity"], f["code"], f["path"]) for f in findings}
            codes_only = {(f["severity"], f["code"]) for f in findings}

            self.assertIn(("error", "broken-link", "Wiki/Issues/broken-and-bad.md"), codes_by_path)
            self.assertIn(("warning", "orphan-note", "Wiki/Patterns/orphan-pat.md"), codes_by_path)
            self.assertIn(("error", "invalid-frontmatter", "Wiki/Issues/broken-and-bad.md"), codes_by_path)
            self.assertIn(("warning", "duplicate-alias"), codes_only)
            self.assertIn(("warning", "index-out-of-sync", "Wiki/index.md"), codes_by_path)
            self.assertIn(("info", "uncataloged-project"), codes_only)
            self.assertIn(("warning", "raw-modified", "Wiki/Raw/spec.md"), codes_by_path)

            # Ensure valid links & fenced/inline code links produced zero broken-link findings
            broken_msgs = [f["message"] for f in findings if f["code"] == "broken-link"]
            self.assertTrue(all("code-fake" not in m for m in broken_msgs))
            self.assertTrue(all("inline-fake" not in m for m in broken_msgs))
            self.assertTrue(all("TCC Cert" not in m for m in broken_msgs))
            self.assertTrue(all("dotfiles" not in m for m in broken_msgs))

    def test_lint_vault_clean_returns_ok_true(self) -> None:
        from llm_wiki.config import WikiConfig
        from llm_wiki.index import sync_index
        from llm_wiki.lint import lint_vault

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            (vault / "Projects").mkdir(parents=True)
            (vault / "Wiki" / "Issues").mkdir(parents=True)
            (vault / "Attachments").mkdir(parents=True)
            (dev_dir / "my-app" / ".git").mkdir(parents=True)

            (vault / "Attachments" / "diagram.png").write_bytes(b"\x89PNG\r\n")
            (vault / "Projects" / "my-app.md").write_text(
                "---\nsummary: Clean app.\n---\n\nSee [[clean-issue]].\n",
                encoding="utf-8",
            )
            (vault / "Wiki" / "Issues" / "clean-issue.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Clean Issue\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "outcome: resolved\n"
                    "projects:\n"
                    '  - "[[my-app]]"\n'
                    "sources:\n"
                    '  - "repo:my-app/README.md"\n'
                    "updated: 2026-12-17\n"
                    "summary: Cleanly documented issue.\n"
                    "---\n\n"
                    "![[diagram.png]]\n"
                ),
                encoding="utf-8",
            )
            sync_index(vault)

            res = lint_vault(WikiConfig(vault=vault, dev_dir=dev_dir))
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["errors"], 0)
            self.assertEqual(res["warnings"], 0)
            self.assertEqual(res["infos"], 0)
            self.assertEqual(res["findings"], [])


class TestCLIAndHooks(unittest.TestCase):
    BIN_PATH = REPO_ROOT / "bin" / "llm-wiki"

    def _sandbox_env(self, home: Path, vault: Path, dev_dir: Path, tmp_dir: Path | None = None) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
            "HOME": str(home),
            "LLM_WIKI_VAULT": str(vault),
            "LLM_WIKI_DEV_DIR": str(dev_dir),
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        if tmp_dir is not None:
            env["TMPDIR"] = str(tmp_dir)
        elif "TMPDIR" in os.environ:
            env["TMPDIR"] = os.environ["TMPDIR"]
        return env

    def _run_cli(
        self,
        args: list[str],
        env: dict[str, str],
        stdin_text: str | None = None,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.BIN_PATH), *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            env=env,
            cwd=str(cwd) if cwd is not None else None,
            check=False,
        )

    def _git_head(self, vault: Path) -> str:
        res = subprocess.run(
            ["git", "-C", str(vault), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    def _git_log_count(self, vault: Path) -> int:
        res = subprocess.run(
            ["git", "-C", str(vault), "rev-list", "--count", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return int(res.stdout.strip())

    def test_cli_end_to_end_init_sync_log_lint_context_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            app_dir = dev_dir / "my-app"
            (app_dir / ".git").mkdir(parents=True)
            (app_dir / "pyproject.toml").write_text("[project]\nname = 'my-app'\n", encoding="utf-8")

            env = self._sandbox_env(home, vault, dev_dir, tmp_path)

            init_res = self._run_cli(["init"], env)
            self.assertEqual(init_res.returncode, 0, init_res.stderr)
            self.assertTrue((vault / "Wiki" / "index.md").is_file())
            self.assertTrue((vault / ".git").is_dir())
            initial_commits = self._git_log_count(vault)
            self.assertEqual(initial_commits, 1)

            # Write valid issue note + inbound link from Projects/my-app.md
            (vault / "Projects" / "my-app.md").write_text(
                (
                    "---\n"
                    "title: my-app\n"
                    "stack:\n"
                    "  - python\n"
                    "summary: Sample Python app.\n"
                    "---\n\n"
                    "## Guardrails\n"
                    "- Keep CLI stdlib-only.\n\n"
                    "See [[sample-bug]].\n"
                ),
                encoding="utf-8",
            )
            (vault / "Wiki" / "Issues" / "sample-bug.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Sample Bug\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "outcome: resolved\n"
                    "projects:\n"
                    '  - "[[my-app]]"\n'
                    "stack:\n"
                    "  - python\n"
                    "sources:\n"
                    '  - "repo:my-app/pyproject.toml"\n'
                    "updated: 2026-12-17\n"
                    "summary: Fixed sample CLI path bug.\n"
                    "---\n\n"
                    "Root cause and fix details.\n"
                ),
                encoding="utf-8",
            )

            check_stale = self._run_cli(["sync-index", "--check"], env)
            self.assertEqual(check_stale.returncode, 1, check_stale.stdout)

            sync_res = self._run_cli(["sync-index"], env)
            self.assertEqual(sync_res.returncode, 0, sync_res.stderr)

            check_clean = self._run_cli(["sync-index", "--check"], env)
            self.assertEqual(check_clean.returncode, 0, check_clean.stdout)

            log_res = self._run_cli(["log", "issue", "Test", "--note", "Added sample bug"], env)
            self.assertEqual(log_res.returncode, 0, log_res.stderr)
            self.assertIn("issue | Test", (vault / "Wiki" / "log.md").read_text(encoding="utf-8"))

            lint_res = self._run_cli(["lint", "--json"], env)
            self.assertEqual(lint_res.returncode, 0, lint_res.stdout + lint_res.stderr)
            lint_data = json.loads(lint_res.stdout)
            self.assertTrue(lint_data["ok"], lint_data)

            ctx_res = self._run_cli(["context", "--cwd", str(app_dir), "--json"], env)
            self.assertEqual(ctx_res.returncode, 0, ctx_res.stderr)
            ctx_data = json.loads(ctx_res.stdout)
            self.assertEqual(ctx_data["mode"], "project")
            self.assertEqual(ctx_data["repo"], "my-app")
            self.assertIn("Sample Bug", ctx_data["markdown"])

            commit_res = self._run_cli(["commit", "--scope", "auto", "--message", "wiki: test commit"], env)
            self.assertEqual(commit_res.returncode, 0, commit_res.stderr)
            self.assertEqual(self._git_log_count(vault), 2)

    def test_hook_session_start_emits_strict_protojson(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            app_dir = dev_dir / "my-app"
            (app_dir / ".git").mkdir(parents=True)

            env = self._sandbox_env(home, vault, dev_dir, tmp_path)
            self.assertEqual(self._run_cli(["init"], env).returncode, 0)
            (vault / "Projects" / "my-app.md").write_text(
                "---\nsummary: My app summary.\n---\n",
                encoding="utf-8",
            )

            payload = {
                "cwd": str(app_dir),
                "workspacePaths": [str(app_dir)],
                "conversationId": "c1",
            }
            res = self._run_cli(["hook", "session-start"], env, stdin_text=json.dumps(payload))
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(set(data.keys()), {"injectSteps"})
            self.assertIsInstance(data["injectSteps"], list)
            self.assertEqual(len(data["injectSteps"]), 1)
            step = data["injectSteps"][0]
            self.assertEqual(set(step.keys()), {"systemMessage"})
            self.assertEqual(set(step["systemMessage"].keys()), {"systemMessage"})
            msg = step["systemMessage"]["systemMessage"]
            self.assertIsInstance(msg, str)
            self.assertIn("my-app", msg)

    def test_hook_post_tool_use_and_stop_write_gated_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            app_dir = dev_dir / "my-app"
            (app_dir / ".git").mkdir(parents=True)
            art_dir = tmp_path / "artifact"
            art_dir.mkdir()

            env = self._sandbox_env(home, vault, dev_dir, tmp_path)
            self.assertEqual(self._run_cli(["init"], env).returncode, 0)
            head_before = self._git_head(vault)

            post_payload = {
                "toolCall": {
                    "name": "write_file",
                    "args": {
                        "Path": str(vault / "Wiki" / "Issues" / "bug.md"),
                    },
                },
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c1",
            }
            post_res = self._run_cli(
                ["hook", "post-tool-use"],
                env,
                stdin_text=json.dumps(post_payload),
            )
            self.assertEqual(post_res.returncode, 0, post_res.stderr)
            self.assertEqual(json.loads(post_res.stdout), {})
            marker = art_dir / "scratch" / ".llm-wiki-touched"
            self.assertTrue(marker.is_file())

            # Create dirty Wiki/Issues/bug.md before Stop
            (vault / "Wiki" / "Issues" / "bug.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Bug Note\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "updated: 2026-12-17\n"
                    "summary: Bug tracked in stop hook test.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            stop_payload = {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "cwd": str(app_dir),
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c1",
            }
            stop_res = self._run_cli(["hook", "stop"], env, stdin_text=json.dumps(stop_payload))
            self.assertEqual(stop_res.returncode, 0, stop_res.stderr)
            stop_out = json.loads(stop_res.stdout)
            self.assertEqual(stop_out, {})
            self.assertNotIn("decision", stop_out)
            self.assertFalse(marker.exists())

            index_text = (vault / "Wiki" / "index.md").read_text(encoding="utf-8")
            self.assertIn("Wiki/Issues/bug|Bug Note", index_text)
            head_after = self._git_head(vault)
            self.assertNotEqual(head_after, head_before)

            subject = subprocess.run(
                ["git", "-C", str(vault), "log", "-1", "--pretty=%s"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertTrue(subject.startswith("wiki(auto): my-app ("), subject)

            # Read-only sync-index --check must NOT create touch marker
            check_cmd_payload = {
                "toolCall": {
                    "name": "run_command",
                    "args": {
                        "CommandLine": "llm-wiki sync-index --check",
                    },
                },
                "conversationId": "conv-check-only",
            }
            check_cmd_res = self._run_cli(
                ["hook", "post-tool-use"], env, stdin_text=json.dumps(check_cmd_payload)
            )
            self.assertEqual(check_cmd_res.returncode, 0)
            self.assertEqual(json.loads(check_cmd_res.stdout), {})
            self.assertFalse((tmp_path / "llm-wiki-touched-conv-check-only").exists())

            # write_to_file with TargetFile inside vault MUST create touch marker
            write_to_file_payload = {
                "toolCall": {
                    "name": "write_to_file",
                    "args": {
                        "TargetFile": str(vault / "Wiki" / "Patterns" / "target-file-touch.md"),
                    },
                },
                "conversationId": "conv-write-to-file",
            }
            wtf_res = self._run_cli(
                ["hook", "post-tool-use"], env, stdin_text=json.dumps(write_to_file_payload)
            )
            self.assertEqual(wtf_res.returncode, 0)
            self.assertEqual(json.loads(wtf_res.stdout), {})
            self.assertTrue((tmp_path / "llm-wiki-touched-conv-write-to-file").is_file())

            # Fallback TMPDIR marker when artifactDirectoryPath is absent + llm-wiki command detection
            cmd_payload = {
                "toolCall": {
                    "name": "run_command",
                    "args": {
                        "CommandLine": 'llm-wiki log issue "CLI Touch"',
                    },
                },
                "conversationId": "conv-fallback",
            }
            cmd_res = self._run_cli(["hook", "post-tool-use"], env, stdin_text=json.dumps(cmd_payload))
            self.assertEqual(cmd_res.returncode, 0)
            self.assertEqual(json.loads(cmd_res.stdout), {})
            fallback_marker = tmp_path / "llm-wiki-touched-conv-fallback"
            self.assertTrue(fallback_marker.is_file())

    def test_hook_stop_noop_when_untouched_continuation_or_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            outside_dir = tmp_path / "outside"
            outside_dir.mkdir()
            art_dir = tmp_path / "artifact"
            art_dir.mkdir()

            env = self._sandbox_env(home, vault, dev_dir, tmp_path)
            self.assertEqual(self._run_cli(["init"], env).returncode, 0)

            head_before = self._git_head(vault)
            index_before = (vault / "Wiki" / "index.md").read_text(encoding="utf-8")

            # Dirty file in Projects/, NO touch marker, cwd outside vault
            (vault / "Projects" / "human-edit.md").write_text(
                "---\nsummary: Human edit in progress.\n---\n",
                encoding="utf-8",
            )
            untouched_payload = {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "cwd": str(outside_dir),
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c2",
            }
            res1 = self._run_cli(["hook", "stop"], env, stdin_text=json.dumps(untouched_payload))
            self.assertEqual(res1.returncode, 0)
            self.assertEqual(json.loads(res1.stdout), {})
            self.assertEqual(self._git_head(vault), head_before)
            self.assertEqual((vault / "Wiki" / "index.md").read_text(encoding="utf-8"), index_before)

            # Create touch marker, then test continuationActive=true and USER_CANCELED
            marker = art_dir / "scratch" / ".llm-wiki-touched"
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("", encoding="utf-8")

            cont_payload = {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": True,
                "cwd": str(outside_dir),
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c2",
            }
            res2 = self._run_cli(["hook", "stop"], env, stdin_text=json.dumps(cont_payload))
            self.assertEqual(res2.returncode, 0)
            self.assertEqual(json.loads(res2.stdout), {})
            self.assertEqual(self._git_head(vault), head_before)
            self.assertEqual((vault / "Wiki" / "index.md").read_text(encoding="utf-8"), index_before)
            self.assertTrue(marker.exists())

            canceled_payload = {
                "terminationReason": "USER_CANCELED",
                "continuationActive": False,
                "cwd": str(outside_dir),
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c2",
            }
            res3 = self._run_cli(["hook", "stop"], env, stdin_text=json.dumps(canceled_payload))
            self.assertEqual(res3.returncode, 0)
            self.assertEqual(json.loads(res3.stdout), {})
            self.assertEqual(self._git_head(vault), head_before)
            self.assertEqual((vault / "Wiki" / "index.md").read_text(encoding="utf-8"), index_before)

            # Malformed stdin to all three hooks must fail open with {} and exit 0
            for hook_name in ("session-start", "post-tool-use", "stop"):
                bad_res = self._run_cli(["hook", hook_name], env, stdin_text="not-json{")
                self.assertEqual(bad_res.returncode, 0, f"{hook_name}: {bad_res.stderr}")
                self.assertEqual(json.loads(bad_res.stdout), {}, f"{hook_name}: {bad_res.stdout}")

    def test_cli_flags_lint_exit_code_and_hook_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = home / "Notes"
            dev_dir = tmp_path / "Developer"
            dev_dir.mkdir()
            art_dir = tmp_path / "art"
            art_dir.mkdir()

            # Omit LLM_WIKI_VAULT so vault defaults to ~/Notes under sandboxed HOME
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
                "HOME": str(home),
                "LLM_WIKI_DEV_DIR": str(dev_dir),
                "TMPDIR": str(tmp_path),
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }

            # Test --vault before and after subcommand, plus --no-git
            alt_vault = tmp_path / "alt-vault"
            res_no_git = self._run_cli(["--vault", str(alt_vault), "init", "--no-git"], env)
            self.assertEqual(res_no_git.returncode, 0, res_no_git.stderr)
            self.assertTrue((alt_vault / "Wiki" / "index.md").is_file())
            self.assertFalse((alt_vault / ".git").exists())

            # Initialize default ~/Notes vault with --dev-dir after subcommand
            self.assertEqual(self._run_cli(["init", "--dev-dir", str(dev_dir)], env).returncode, 0)

            # Unrelated toolCall must NOT create marker; ~/Notes reference MUST create marker
            unrelated_post = {
                "toolCall": {"name": "write_file", "args": {"Path": str(dev_dir / "app" / "main.py")}},
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c3",
            }
            self.assertEqual(
                self._run_cli(["hook", "post-tool-use"], env, stdin_text=json.dumps(unrelated_post)).returncode,
                0,
            )
            marker = art_dir / "scratch" / ".llm-wiki-touched"
            self.assertFalse(marker.exists())

            tilde_post = {
                "toolCall": {"name": "write_file", "args": {"Path": "~/Notes/Wiki/Issues/tilde-bug.md"}},
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "c3",
            }
            self.assertEqual(
                self._run_cli(["hook", "post-tool-use"], env, stdin_text=json.dumps(tilde_post)).returncode,
                0,
            )
            self.assertTrue(marker.is_file())

            # Create orphan note -> lint must exit 1
            (vault / "Wiki" / "Issues" / "tilde-bug.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Tilde Bug\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "updated: 2026-12-17\n"
                    "summary: Orphan note to test lint exit 1.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )
            lint_fail = self._run_cli(["lint"], env)
            self.assertEqual(lint_fail.returncode, 1)
            self.assertIn("orphan-note", lint_fail.stdout)

            # Stop with cwd inside vault (even without marker) commits auto changes
            marker.unlink()
            head_before = self._git_head(vault)
            stop_in_vault = {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "cwd": str(vault / "Wiki"),
                "conversationId": "c3",
            }
            stop_res = self._run_cli(["hook", "stop"], env, stdin_text=json.dumps(stop_in_vault))
            self.assertEqual(stop_res.returncode, 0)
            self.assertEqual(json.loads(stop_res.stdout), {})
            self.assertNotEqual(self._git_head(vault), head_before)


class TestPlugin(unittest.TestCase):
    PLUGIN_DIR = REPO_ROOT / "plugin"
    BIN_PATH = REPO_ROOT / "bin" / "llm-wiki"

    def _sandbox_env(self, home: Path, vault: Path, dev_dir: Path, tmp_dir: Path) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
            "HOME": str(home),
            "TMPDIR": str(tmp_dir),
            "LLM_WIKI_VAULT": str(vault),
            "LLM_WIKI_DEV_DIR": str(dev_dir),
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }

    def test_plugin_structure_and_size_budgets(self) -> None:
        from llm_wiki.parser import parse_frontmatter

        manifest_path = self.PLUGIN_DIR / "plugin.json"
        hooks_path = self.PLUGIN_DIR / "hooks.json"
        rules_path = self.PLUGIN_DIR / "rules" / "AGENTS.md"
        skill_path = self.PLUGIN_DIR / "skills" / "llm-wiki" / "SKILL.md"

        self.assertTrue(manifest_path.is_file(), "Missing plugin/plugin.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("name"), "llm-wiki")
        self.assertTrue(manifest.get("displayName"))
        self.assertTrue(manifest.get("version"))
        self.assertTrue(manifest.get("description"))

        self.assertTrue(hooks_path.is_file(), "Missing plugin/hooks.json")
        hooks_doc = json.loads(hooks_path.read_text(encoding="utf-8"))
        self.assertIn("llm-wiki-hooks", hooks_doc)
        hooks = hooks_doc["llm-wiki-hooks"]

        self.assertIn("SessionStart", hooks)
        self.assertEqual(hooks["SessionStart"][0]["command"], "bash ./hooks/session-start.sh")

        self.assertIn("PostToolUse", hooks)
        self.assertEqual(
            hooks["PostToolUse"][0]["matcher"],
            "write_file|edit_file|write_to_file|replace_file_content|multi_replace_file_content|run_command",
        )
        self.assertEqual(
            hooks["PostToolUse"][0]["hooks"][0]["command"],
            "bash ./hooks/post-tool-use.sh",
        )

        self.assertIn("Stop", hooks)
        self.assertEqual(hooks["Stop"][0]["command"], "bash ./hooks/session-stop.sh")

        for script_name in ("session-start.sh", "post-tool-use.sh", "session-stop.sh"):
            script_path = self.PLUGIN_DIR / "hooks" / script_name
            self.assertTrue(script_path.is_file(), f"Missing {script_path}")
            self.assertTrue(os.access(script_path, os.X_OK), f"Not executable: {script_path}")

        self.assertTrue(rules_path.is_file(), "Missing plugin/rules/AGENTS.md")
        rules_bytes = rules_path.read_bytes()
        self.assertLess(len(rules_bytes), 4096, f"AGENTS.md is {len(rules_bytes)} bytes (>= 4096)")

        self.assertTrue(skill_path.is_file(), "Missing plugin/skills/llm-wiki/SKILL.md")
        skill_text = skill_path.read_text(encoding="utf-8")
        fm, _body, err = parse_frontmatter(skill_text)
        self.assertIsNone(err, f"Invalid SKILL.md frontmatter: {err}")
        self.assertEqual(fm.get("name"), "llm-wiki")
        self.assertTrue(isinstance(fm.get("description"), str) and fm["description"].strip())

        for file_path in self.PLUGIN_DIR.rglob("*"):
            if file_path.is_file():
                content = file_path.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn("/Users/", content, f"Hardcoded /Users/ path found in {file_path}")

    def test_plugin_shell_hook_wrappers_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            vault = tmp_path / "Notes"
            dev_dir = tmp_path / "Developer"
            app_dir = dev_dir / "my-app"
            (app_dir / ".git").mkdir(parents=True)
            art_dir = tmp_path / "artifact"
            art_dir.mkdir()

            env = self._sandbox_env(home, vault, dev_dir, tmp_path)
            init_res = subprocess.run(
                [str(self.BIN_PATH), "init"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(init_res.returncode, 0, init_res.stderr)

            (vault / "Projects" / "my-app.md").write_text(
                "---\nsummary: My app summary for shell hook test.\n---\n",
                encoding="utf-8",
            )

            # Simulate symlinked plugin install dir (~/.gemini/config/plugins/llm-wiki -> repo/plugin)
            plugin_link = tmp_path / "llm-wiki-plugin-link"
            plugin_link.symlink_to(self.PLUGIN_DIR)

            # 1. SessionStart
            start_payload = {
                "cwd": str(app_dir),
                "workspacePaths": [str(app_dir)],
                "conversationId": "shell-c1",
            }
            start_res = subprocess.run(
                ["bash", "./hooks/session-start.sh"],
                cwd=str(plugin_link),
                input=json.dumps(start_payload),
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(start_res.returncode, 0, start_res.stderr)
            start_data = json.loads(start_res.stdout)
            self.assertIn("injectSteps", start_data)
            msg = start_data["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("my-app", msg)

            # 2. PostToolUse
            post_payload = {
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": str(vault / "Wiki" / "Issues" / "shell-bug.md")},
                },
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "shell-c1",
            }
            post_res = subprocess.run(
                ["bash", "./hooks/post-tool-use.sh"],
                cwd=str(self.PLUGIN_DIR),
                input=json.dumps(post_payload),
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(post_res.returncode, 0, post_res.stderr)
            self.assertEqual(json.loads(post_res.stdout), {})
            marker = art_dir / "scratch" / ".llm-wiki-touched"
            self.assertTrue(marker.is_file())

            # Write valid issue note so Stop commits it
            (vault / "Wiki" / "Issues" / "shell-bug.md").write_text(
                (
                    "---\n"
                    "type: issue\n"
                    "title: Shell Bug\n"
                    "status: active\n"
                    "confidence: verified\n"
                    "sources:\n"
                    '  - "session:2026-12-17"\n'
                    "updated: 2026-12-17\n"
                    "summary: Shell hook integration test note.\n"
                    "---\n"
                ),
                encoding="utf-8",
            )

            # 3. Stop
            stop_payload = {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "cwd": str(app_dir),
                "artifactDirectoryPath": str(art_dir),
                "conversationId": "shell-c1",
            }
            stop_res = subprocess.run(
                ["bash", "./hooks/session-stop.sh"],
                cwd=str(self.PLUGIN_DIR),
                input=json.dumps(stop_payload),
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(stop_res.returncode, 0, stop_res.stderr)
            self.assertEqual(json.loads(stop_res.stdout), {})
            self.assertFalse(marker.exists())
            self.assertIn(
                "Wiki/Issues/shell-bug|Shell Bug",
                (vault / "Wiki" / "index.md").read_text(encoding="utf-8"),
            )

            # 4. Fail-open when CLI fails or is unreachable
            broken_env = {**env, "PATH": "/nonexistent"}
            fail_open_res = subprocess.run(
                ["/bin/bash", "./hooks/session-start.sh"],
                cwd=str(self.PLUGIN_DIR),
                input="not-json{",
                capture_output=True,
                text=True,
                env=broken_env,
                check=False,
            )
            self.assertEqual(fail_open_res.returncode, 0, fail_open_res.stderr)
            self.assertEqual(json.loads(fail_open_res.stdout), {})


if __name__ == "__main__":
    unittest.main()
