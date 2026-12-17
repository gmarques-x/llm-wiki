from __future__ import annotations

import json
import os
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


if __name__ == "__main__":
    unittest.main()
