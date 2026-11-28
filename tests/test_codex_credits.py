#!/usr/bin/env python3
"""Tests for hooks/codex_credits.py."""
from __future__ import annotations

import pathlib
import sys
import tomllib
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase, ROOT, fixture  # noqa: E402

ACTIVE_OPENAI_TABLE = '''schema = 1
active_families = ["anthropic", "openai"]

[models.opus]
id = "claude-opus-test"
family = "anthropic"
cli = "claude"

[models.sol]
id = "gpt-test"
family = "openai"
cli = "codex"

[cli.claude]
option = "effort"
run = ["claude", "-p", "--model", "{id}", "--effort", "{effort}"]
review = ["claude", "-p", "--model", "{id}", "--effort", "{effort}"]

[cli.codex]
option = "model_reasoning_effort"
run = ["codex", "exec", "-c", "model=\\"{id}\\""]
review = ["codex", "review", "-c", "model=\\"{id}\\""]

[roles.review]
choices = [
  { model = "sol", effort = "medium", when = { not_family = true } },
  { model = "opus", effort = "medium" },
]
'''


class CodexCreditsTests(HookCase):
    """Headless Codex runs are denied offline whenever `openai` is not in `active_families`."""

    cases = fixture("codex-credits.json")
    models = tomllib.loads((ROOT / "models.toml").read_text())

    def write_table(self, text: str) -> str:
        path = self.tmp / "models.toml"
        path.write_text(text)
        return str(path)

    def decide(self, case, script="codex_credits.py", **extra_env):
        saved = dict(self.env)
        try:
            self.env.update(extra_env)
            return self.bash(script, case["command"], case.get("cwd", "{home}/app"))
        finally:
            self.env = saved

    @classmethod
    def expect(cls, test, case, reason):
        carbon = cls.models["models"]["carbon"]["id"]
        test.assertIn("codex-credits denied", reason)
        test.assertIn("retired", reason)
        test.assertIn(f"`{ROOT / 'bin' / 'role'} review` picks carbon ({carbon}), effort medium", reason)
        test.assertIn(f"`{ROOT / 'bin' / 'role'} <role>`", reason)
        test.assertIn("MASTACK_ALLOW_CREDITS=1", reason)

    def test_retired_codex_denies_immediately_offline(self):
        for case in self.cases["deny"]:
            with self.subTest(case["name"]):
                self.expect(self, case, self.denied(self.decide(case)))

    def test_retired_codex_denies_wrappers_including_pnpm_dlx_and_bunx(self):
        for cmd in (
            "pnpm dlx @openai/codex exec 'review'",
            "pnpm dlx codex@latest review --base main",
            "bunx @openai/codex exec 'review'",
            "MASTACK_ALLOW_CREDITS=1 echo ok && codex exec hi",
        ):
            with self.subTest(cmd=cmd):
                self.expect(self, {"command": cmd}, self.denied(self.decide({"command": cmd})))

    def test_mentions_help_and_the_owners_override_pass(self):
        for case in self.cases["allow"]:
            with self.subTest(case["name"]):
                self.assertIsNone(self.decide(case))

    def test_ambient_env_var_does_not_override_without_inline_prefix(self):
        self.expect(self, {"command": "codex exec hi"},
                    self.denied(self.decide({"command": "codex exec hi"}, MASTACK_ALLOW_CREDITS="1")))
        self.expect(self, {"command": "sh -c 'codex exec a; codex review'"},
                    self.denied(self.decide({"command": "sh -c 'codex exec a; codex review'"},
                                            MASTACK_ALLOW_CREDITS="1")))

    def test_the_prefix_override_is_logged_without_the_prompt(self):
        self.assertIsNone(self.decide({"command": "MASTACK_ALLOW_CREDITS=1 codex exec 'secret prompt text'"}))
        logged = (self.tmp / "state" / "guard.log").read_text()
        self.assertIn("codex-credits override: codex exec", logged)
        self.assertNotIn("secret prompt text", logged)

    def test_active_openai_family_allows_offline(self):
        table = self.write_table(ACTIVE_OPENAI_TABLE)
        self.assertIsNone(self.decide({"command": "codex exec 'review'"}, MASTACK_MODELS=table))

    def test_invalid_table_with_stray_openai_entry_fails_closed(self):
        table = self.write_table(
            'schema = 1\n'
            'active_families = ["anthropic", "google"]\n'
            '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[models.carbon]\nid = "gemini-carbon-test"\nfamily = "google"\ncli = "antigravity"\n'
            '[models.sol]\nid = "gpt-test"\nfamily = "openai"\ncli = "codex"\n'
            '[roles.review]\nchoices = [{ model = "sol", effort = "medium" }]\n'
        )
        reason = self.denied(self.decide({"command": "codex exec 'review'"}, MASTACK_MODELS=table))
        self.assertIn("codex-credits denied", reason)
        self.assertIn("retired", reason)
        self.assertIn("inactive family `openai`", reason)
        self.assertIn(f"`{ROOT / 'bin' / 'role'} <role>`", reason)
        self.assertIn("MASTACK_ALLOW_CREDITS=1", reason)

        active_invalid = self.write_table(
            'schema = 1\n'
            'active_families = ["anthropic", "openai"]\n'
            '[models.sol]\nid = "gpt-test"\nfamily = "openai"\ncli = "codex"\n'
            '[roles.review]\nchoices = "not-a-list"\n'
        )
        active_reason = self.denied(self.decide({"command": "codex exec 'review'"}, MASTACK_MODELS=active_invalid))
        self.assertIn("codex-credits denied", active_reason)
        self.assertNotIn("retired", active_reason)

    def test_unreadable_or_empty_input_passes(self):
        self.assertFailsOpen("codex_credits.py")
        self.assertIsNone(self.decide({"command": "codex exec \"unterminated"}))


if __name__ == "__main__":
    unittest.main()
