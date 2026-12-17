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


if __name__ == "__main__":
    unittest.main()
