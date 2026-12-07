#!/usr/bin/env python3
"""`bin/role`: which model takes a role now, by models.toml (offline, zero subprocesses)."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROLE = ROOT / "bin" / "role"
TABLE = tomllib.loads((ROOT / "models.toml").read_text())
sys.path.insert(0, str(ROOT / "hooks"))

import model_roles  # noqa: E402


def model_id(name: str) -> str:
    return TABLE["models"][name]["id"]


class RoleCase(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-role-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "config").mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.tmp),
            "MASTACK_CONFIG": str(self.config_dir),
            "MASTACK_HOOK_STATE": str(self.tmp / "state"),
        }

    @property
    def config_dir(self) -> pathlib.Path:
        return self.tmp / "config"

    def role(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        environment = {**self.env, **env}
        return subprocess.run([sys.executable, str(ROLE), *args], capture_output=True, text=True, env=environment,
                              timeout=60)

    def answer(self, *args: str, **kwargs) -> dict:
        proc = self.role(*args, "--json", **kwargs)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def table(self, text: str) -> str:
        path = self.tmp / "models.toml"
        path.write_text(text)
        return str(path)


class ResolveTests(RoleCase):
    def test_real_table_routes_every_role_with_empty_quotas(self):
        expected = [
            ("implement", [], ("neon", "google", "medium", "thought_level")),
            ("implement", ["--exclude-family", "google"], ("opus", "anthropic", "medium", "effort")),
            ("visual", [], ("opus", "anthropic", "high", "effort")),
            ("visual", ["--exclude-family", "anthropic"], ("neon", "google", "high", "thought_level")),
            ("review", ["--implementer-family", "google"], ("fable", "anthropic", "high", "effort")),
            ("review", ["--implementer-family", "anthropic"], ("carbon", "google", "medium", "thought_level")),
            ("critique", [], ("carbon", "google", "medium", "thought_level")),
            ("critique", ["--exclude-family", "google"], ("fable", "anthropic", "high", "effort")),
            ("specify", [], ("carbon", "google", "medium", "thought_level")),
            ("specify", ["--exclude-family", "google"], ("fable", "anthropic", "high", "effort")),
            ("design", [], ("carbon", "google", "medium", "thought_level")),
            ("audit", [], ("carbon", "google", "medium", "thought_level")),
            ("scout", [], ("sonnet", "anthropic", "medium", "effort")),
            ("scout", ["--exclude-family", "anthropic"], ("flash", "google", "medium", "thought_level")),
            ("routine", [], ("sonnet", "anthropic", "medium", "effort")),
            ("routine", ["--exclude-family", "anthropic"], ("argon", "google", "medium", "thought_level")),
            ("research", [], ("argon", "google", "medium", "thought_level")),
            ("research", ["--exclude-family", "google"], ("sonnet", "anthropic", "medium", "effort")),
        ]
        for role_name, extra_args, want in expected:
            with self.subTest(role=role_name, extra=extra_args):
                ans = self.answer(role_name, *extra_args)
                self.assertEqual((ans["model"], ans["family"], ans["effort"], ans["option"]), want)
                self.assertEqual(ans["quotas"], {})

    def test_cross_family_review_and_same_family_fallback(self):
        ans_google = self.answer("review", "--implementer-family", "google")
        self.assertEqual((ans_google["model"], ans_google["id"], ans_google["family"], ans_google["effort"],
                          ans_google["note"]),
                         ("fable", model_id("fable"), "anthropic", "high", None))
        self.assertIn("carbon: same family as the implementer (google)", ans_google["skipped"][0]["reason"])
        self.assertEqual(ans_google["argv"]["review"],
                         ["claude", "-p", "--model", model_id("fable"), "--effort", "high"])

        ans_anth = self.answer("review", "--implementer-family", "anthropic")
        self.assertEqual((ans_anth["model"], ans_anth["id"], ans_anth["family"], ans_anth["effort"],
                          ans_anth["note"]),
                         ("carbon", model_id("carbon"), "google", "medium", None))

        proc = self.role("review", "--implementer-family", "anthropic", "--exclude-family", "google")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout
        self.assertIn(model_id("fable"), out)
        self.assertIn("same family as the implementer: fresh context only", out)
        self.assertIn(f"claude -p --model {model_id('fable')} --effort high", out)

        ans_same_google = self.answer("review", "--implementer-family", "google", "--exclude-family", "anthropic")
        self.assertEqual(ans_same_google["model"], "carbon")
        self.assertIn("same family as the implementer", ans_same_google["note"])

    def test_pair_resolves_two_distinct_active_families_and_exits_1_when_only_one_remains(self):
        pair = self.answer("critique", "--pair")
        self.assertEqual((pair["primary"]["model"], pair["primary"]["effort"], pair["primary"]["family"]),
                         ("carbon", "medium", "google"))
        self.assertEqual((pair["partner"]["model"], pair["partner"]["effort"], pair["partner"]["family"]),
                         ("fable", "high", "anthropic"))
        self.assertEqual(pair["skipped"], [])
        self.assertEqual(pair["quotas"], {})
        self.assertNotIn("error", pair)

        proc_text = self.role("critique", "--pair")
        self.assertEqual(proc_text.returncode, 0, proc_text.stderr)
        self.assertIn("critique (pair):", proc_text.stdout)
        self.assertIn("primary: carbon", proc_text.stdout)
        self.assertIn("partner: fable", proc_text.stdout)

        pair_t3 = self.answer("critique", "--pair", "--harness", "t3")
        self.assertEqual(pair_t3["primary"]["launch"]["target"]["driverKind"], "antigravity")
        self.assertEqual(pair_t3["partner"]["launch"]["target"]["driverKind"], "claudeAgent")

        pair_google = self.answer("critique", "--pair", "--family", "google")
        self.assertEqual((pair_google["primary"]["model"], pair_google["primary"]["family"]), ("carbon", "google"))
        self.assertEqual((pair_google["partner"]["model"], pair_google["partner"]["family"]), ("fable", "anthropic"))

        pair_anth = self.answer("critique", "--pair", "--family", "anthropic")
        self.assertEqual((pair_anth["primary"]["model"], pair_anth["primary"]["family"]), ("fable", "anthropic"))
        self.assertEqual((pair_anth["partner"]["model"], pair_anth["partner"]["family"]), ("carbon", "google"))

        proc_missing = self.role("critique", "--pair", "--exclude-family", "google", "--json")
        self.assertEqual(proc_missing.returncode, 1)
        missing = json.loads(proc_missing.stdout)
        self.assertEqual(missing["primary"]["model"], "fable")
        self.assertIsNone(missing["partner"])
        self.assertEqual(missing["quotas"], {})
        self.assertIn("no second family qualifies", missing["error"])
        self.assertIn("missing google", missing["error"])
        self.assertIn("anthropic", missing["error"])

        proc_missing_text = self.role("critique", "--pair", "--exclude-family", "google")
        self.assertEqual(proc_missing_text.returncode, 1)
        self.assertIn("missing google", proc_missing_text.stdout)

        rev_pair = self.answer("review", "--pair", "--implementer-family", "google")
        self.assertEqual((rev_pair["primary"]["model"], rev_pair["primary"]["family"], rev_pair["primary"]["note"]),
                         ("fable", "anthropic", None))
        self.assertEqual((rev_pair["partner"]["model"], rev_pair["partner"]["family"]), ("carbon", "google"))
        self.assertIn("same family as the implementer", rev_pair["partner"]["note"])

    def test_load_time_validation_enforces_active_families_and_forbid_models(self):
        bad_forbid = self.table(
            'schema = 1\n'
            'active_families = ["anthropic"]\n'
            '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[models.sonnet]\nid = "claude-sonnet-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[roles.implement]\nchoices = [{ model = "opus", effort = "medium" }]\n'
            '[roles.scout]\nforbid_models = ["opus"]\n'
            'choices = [{ model = "opus", effort = "medium" }, { model = "sonnet", effort = "medium" }]\n'
        )
        proc = self.role("implement", MASTACK_MODELS=bad_forbid)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("forbidden model `opus`", proc.stderr)

        bad_family = self.table(
            'schema = 1\n'
            'active_families = ["anthropic", "google"]\n'
            '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[models.neon]\nid = "gemini-neon-test"\nfamily = "google"\ncli = "antigravity"\n'
            '[models.sol]\nid = "gpt-test"\nfamily = "openai"\ncli = "codex"\n'
            '[roles.implement]\nchoices = [{ model = "sol", effort = "medium" }]\n'
        )
        proc = self.role("implement", MASTACK_MODELS=bad_family)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("inactive family `openai`", proc.stderr)

        for label, bad_line in (
            ("empty", "active_families = []"),
            ("duplicate", 'active_families = ["anthropic", "anthropic"]'),
            ("unknown", 'active_families = ["anthropic", "antropic"]'),
        ):
            with self.subTest(active_families=label):
                bad_active = self.table(
                    f'schema = 1\n{bad_line}\n'
                    '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
                    '[roles.implement]\nchoices = [{ model = "opus", effort = "medium" }]\n'
                )
                proc = self.role("implement", MASTACK_MODELS=bad_active)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("active_families", proc.stderr)

        bad_forbid_name = self.table(
            'schema = 1\nactive_families = ["anthropic"]\n'
            '[models.sonnet]\nid = "claude-sonnet-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[roles.scout]\nforbid_models = ["opsu"]\nchoices = [{ model = "sonnet", effort = "medium" }]\n'
        )
        proc = self.role("scout", MASTACK_MODELS=bad_forbid_name)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown model", proc.stderr)

        bad_only = self.table(
            'schema = 1\nactive_families = ["anthropic"]\n'
            '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[roles.visual]\nonly_families = ["google"]\nchoices = [{ model = "opus", effort = "high" }]\n'
        )
        proc = self.role("visual", MASTACK_MODELS=bad_only)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("only_families", proc.stderr)

    def test_retired_when_limit_condition_is_rejected(self):
        path = self.table(
            TABLE_HEAD + '[roles.routine]\nchoices = [\n'
            '  { model = "sol", effort = "medium", when = { limit = { codex_weekly = 15 } } },\n'
            '  { model = "opus", effort = "medium" },\n]\n'
        )
        proc = self.role("routine", MASTACK_MODELS=path)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown condition", proc.stderr)

    def test_schema_is_1_and_has_no_retired_codex_or_inert_prose_fields(self):
        self.assertEqual(TABLE["schema"], 1)
        self.assertEqual(TABLE["active_families"], ["anthropic", "google"])
        self.assertNotIn("sol", TABLE["models"])
        self.assertNotIn("codex", TABLE.get("cli", {}))
        self.assertNotIn("openai", TABLE.get("providers", {}))
        self.assertNotIn("limits", TABLE)
        self.assertNotIn("sol", TABLE.get("pricing", {}))
        self.assertNotIn("clusters", TABLE)
        for model in TABLE["models"].values():
            for forbidden_key in ("brief_guard", "competencies", "strengths", "caveats"):
                self.assertNotIn(forbidden_key, model)
        for role_name in ("scout", "routine", "research"):
            self.assertEqual(set(TABLE["roles"][role_name]["forbid_models"]),
                             {"opus", "neon", "fable", "carbon"})

    def test_an_unknown_implementer_family_does_not_meet_not_family(self):
        answer = self.answer("review")
        self.assertEqual(answer["model"], "carbon")
        self.assertIsNotNone(answer["note"])
        self.assertIn("--implementer-family", answer["skipped"][0]["reason"])
        proc = self.role("review")
        self.assertIn("implementer family not given", proc.stdout)
        self.assertIn("implementer family not given", answer["caution"])
        self.assertIsNone(self.answer("review", "--implementer-family", "google")["caution"])

    def test_harness_output_and_provider_cooldown(self):
        t3 = self.answer("implement", "--harness", "t3")
        self.assertEqual(t3["launch"]["tool"], "delegate_task")
        self.assertEqual(t3["launch"]["target"]["model"], model_id("neon"))
        self.assertEqual(t3["launch"]["target"]["driverKind"], "antigravity")
        self.assertIn("thought_level", t3["launch"]["target"]["options"])

        claude = self.answer("review", "--implementer-family", "anthropic", "--harness", "claude")
        self.assertEqual(claude["model"], "fable")
        self.assertEqual(claude["launch"]["model"], "fable")
        self.assertTrue(any("requires delegate_task" in s["reason"] for s in claude["skipped"]))

        bad = self.role("--cooldown", "openai", "2h")
        self.assertEqual(bad.returncode, 2)

        proc = self.role("--cooldown", "google", "2h")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = self.answer("implement")
        self.assertEqual(after["model"], "opus")
        self.assertTrue(any("in cooldown" in s["reason"] for s in after["skipped"]))

        pair_proc = self.role("critique", "--pair")
        self.assertEqual(pair_proc.returncode, 1)
        self.assertIn("no second family qualifies", pair_proc.stdout)

        proc = self.role("--cooldown", "google", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.answer("implement")["model"], "neon")

    def test_antigravity_models_resolve_with_thought_level_and_delegate_task(self):
        for role, expected_model, expected_effort in (
            ("implement", "neon", "medium"),
            ("visual", "neon", "high"),
            ("critique", "carbon", "medium"),
            ("specify", "carbon", "medium"),
            ("design", "carbon", "medium"),
            ("audit", "carbon", "medium"),
            ("scout", "flash", "medium"),
            ("routine", "argon", "medium"),
            ("research", "argon", "medium"),
        ):
            with self.subTest(role=role):
                answer = self.answer(role, "--family", "google")
                self.assertEqual((answer["model"], answer["id"], answer["family"], answer["cli"], answer["effort"],
                                  answer["option"]),
                                 (expected_model, model_id(expected_model), "google", "antigravity", expected_effort,
                                  "thought_level"))
                proc = self.role(role, "--family", "google")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(
                    f'delegate_task: target.model="{model_id(expected_model)}", '
                    f'target.options.thought_level="{expected_effort}"',
                    proc.stdout,
                )

    def test_visual_allows_anthropic_and_google_but_rejects_openai(self):
        self.assertEqual(self.answer("visual")["model"], "opus")
        self.assertEqual(self.answer("visual", "--family", "google")["model"], "neon")
        self.assertEqual(self.answer("visual", "--exclude-family", "anthropic")["model"], "neon")
        proc = self.role("visual", "--family", "openai")
        self.assertEqual(proc.returncode, 1)

    def test_provider_options_and_cache_metadata_are_defined_for_active_families(self):
        table = model_roles.load()
        expected = {
            "anthropic": ("effort", 5, 150000, 80),
            "google": ("thought_level", 60, 185000, 80),
        }
        for family, (opt, sub_ttl, reset_tok, max_turns) in expected.items():
            meta = model_roles.provider_metadata(table, family)
            self.assertEqual(meta.get("option"), opt)
            self.assertEqual(meta.get("subagent_cache_ttl_minutes"), sub_ttl)
            self.assertEqual(meta.get("reset_context_tokens"), reset_tok)
            self.assertEqual(meta.get("max_turns_before_handoff"), max_turns)
            for key in ("cache_ttl_minutes", "warm_idle_minutes", "compact_window_tokens", "warm_context_tokens"):
                self.assertIsInstance(meta.get(key), int, f"{family}.{key}")
                self.assertGreater(meta[key], 0)

    def test_only_families_skips_the_other_family(self):
        path = self.table(TABLE_HEAD + '[roles.visual]\nonly_families = ["anthropic"]\n'
                          'choices = [{ model = "sol", effort = "high" }, { model = "opus", effort = "high" }]\n')
        answer = self.answer("visual", MASTACK_MODELS=path)
        self.assertEqual(answer["model"], "opus")
        self.assertEqual(answer["skipped"], [{"model": "sol", "reason": "sol: the visual role takes only anthropic"}])

    def test_no_qualifying_choice_exits_non_zero_with_every_reason(self):
        path = self.table(TABLE_HEAD + '[roles.review]\n'
                          'choices = [{ model = "opus", effort = "medium", when = { not_family = true } }]\n')
        proc = self.role("review", "--implementer-family", "anthropic", MASTACK_MODELS=path)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no choice qualifies", proc.stdout + proc.stderr)
        self.assertIn("same family as the implementer", proc.stdout + proc.stderr)

    def test_an_unreadable_table_or_unknown_role_exits_non_zero(self):
        for name, path, role in (("missing", str(self.tmp / "none.toml"), "review"),
                                 ("not toml", self.table("roles = ["), "review"),
                                 ("unknown condition", self.table(
                                     TABLE_HEAD + '[roles.r]\nchoices = [{ model = "opus", effort = "high", '
                                     'when = { mood = 1 } }]\n'), "r"),
                                 ("unknown model", self.table(TABLE_HEAD + '[roles.r]\nchoices = [{ model = "x" }]\n'),
                                  "r"),
                                 ("unknown role", str(ROOT / "models.toml"), "nonesuch")):
            with self.subTest(name):
                proc = self.role(role, MASTACK_MODELS=path)
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertTrue(proc.stderr.strip())


class RolePinTests(RoleCase):
    def test_pin_persists_across_calls_honors_guardrails_and_falls_back_cleanly(self):
        # Pin implement -> opus high and review -> carbon medium in one call.
        proc = self.role("--pin", "implement", "opus", "high", "--pin", "review", "carbon", "medium")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pinned implement: opus (effort high", proc.stdout)
        self.assertIn("pinned review: carbon (effort medium", proc.stdout)
        self.assertTrue((self.config_dir / "role-pins.json").is_file())

        # Pin overrides models.toml default (neon/medium) and reports source="pin".
        ans = self.answer("implement")
        self.assertEqual((ans["model"], ans["effort"], ans["source"]), ("opus", "high", "pin"))
        self.assertTrue(ans["pin_set_at"])
        text = self.role("implement").stdout
        self.assertIn("source: pin (set ", text)

        # --no-pins ignores local pins and resolves raw models.toml default.
        raw = self.answer("implement", "--no-pins")
        self.assertEqual((raw["model"], raw["effort"], raw["source"]), ("neon", "medium", "table"))

        # Pinned review on same family as implementer honors the pin and emits the same-family note.
        rev = self.answer("review", "--implementer-family", "google")
        self.assertEqual((rev["model"], rev["effort"], rev["source"]), ("carbon", "medium", "pin"))
        self.assertIn("pinned same family as the implementer", rev["note"])

        # --pair uses pinned primary and pairs with a second distinct family cleanly.
        pair = self.answer("review", "--pair")
        self.assertEqual((pair["primary"]["model"], pair["primary"]["source"]), ("carbon", "pin"))
        self.assertEqual((pair["partner"]["model"], pair["partner"]["family"]), ("fable", "anthropic"))

        # Cooldown on pinned family gracefully falls back to table choice with skip reason.
        self.assertEqual(self.role("--cooldown", "anthropic", "2h").returncode, 0)
        fallback = self.answer("implement")
        self.assertEqual((fallback["model"], fallback["source"]), ("neon", "table"))
        self.assertTrue(any("in cooldown" in s["reason"] for s in fallback["skipped"]))
        self.assertEqual(self.role("--cooldown", "anthropic", "0").returncode, 0)

        # forbid_models blocks pinning a forbidden model unless --force is given.
        denied = self.role("--pin", "review", "neon", "medium")
        self.assertEqual(denied.returncode, 2)
        self.assertIn("forbidden", denied.stderr)
        forced = self.role("--pin", "review", "neon", "medium", "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertIn("[forced]", forced.stdout)
        self.assertEqual(self.answer("review")["model"], "neon")

        # --pins lists active pins in text and JSON, and flags stale/missing pins.
        pins_json = json.loads(self.role("--pins", "--json").stdout)
        self.assertEqual({row["role"] for row in pins_json["pins"]}, {"implement", "review"})
        pins_file = self.config_dir / "role-pins.json"
        data = json.loads(pins_file.read_text(encoding="utf-8"))
        data["pins"]["implement"]["set_at"] = "2020-01-01"
        data["pins"]["scout"] = {"model": "retired-model", "effort": "medium", "set_at": "2026-01-01"}
        pins_file.write_text(json.dumps(data), encoding="utf-8")

        stale_json = json.loads(self.role("--pins", "--json").stdout)
        by_role = {row["role"]: row for row in stale_json["pins"]}
        self.assertTrue(any("old" in w for w in by_role["implement"]["warnings"]))
        self.assertTrue(any("no longer in models.toml" in w for w in by_role["scout"]["warnings"]))
        # Missing pinned model falls back cleanly to models.toml default.
        scout = self.answer("scout")
        self.assertEqual((scout["model"], scout["source"]), ("sonnet", "table"))
        self.assertTrue(any("no longer in models.toml" in s["reason"] for s in scout["skipped"]))

        # --unpin removes one role; --unpin-all clears the rest.
        self.assertEqual(self.role("--unpin", "implement").returncode, 0)
        self.assertEqual(self.answer("implement")["model"], "neon")
        self.assertEqual(self.role("--unpin-all").returncode, 0)
        self.assertEqual(json.loads(self.role("--pins", "--json").stdout)["pins"], [])


class SkillTests(unittest.TestCase):
    def test_every_skill_that_picks_a_model_runs_role_through_its_own_link(self):
        """`<this skill's directory>/scripts/role` works whether the path is resolved physically or by text, as an
        agent normalising `..` would, since the link sits inside the installed skill directory."""
        named = [path.parent for path in (ROOT / "skills").glob("*/SKILL.md")
                 if path.parent.name != "orchestration-audit"
                 and any(text in path.read_text() for text in ("bin/role", "scripts/role", "models.toml"))]
        self.assertGreaterEqual({p.name for p in named}, {"cross-review", "orchestrate", "research", "rate"})
        for skill in named:
            with self.subTest(skill.name):
                text = (skill / "SKILL.md").read_text()
                self.assertIn("<this skill's directory>/scripts/role", text)
                self.assertNotIn("../../bin/role", text)
                self.assertEqual((skill / "scripts" / "role").resolve(), ROLE.resolve())

    def test_every_model_has_tokenfather_pricing_weights(self):
        """`tokenfather/pricing.py` reads `[pricing.default]` and `[pricing.<alias>]` for every model."""
        required_keys = ("input", "output", "cache_read", "cache_write_short", "cache_write_long",
                         "cache_write_default", "tier_multiplier")
        pricing = TABLE.get("pricing")
        self.assertIsInstance(pricing, dict)
        self.assertIn("default", pricing)
        for alias in ("default", *TABLE["models"].keys()):
            with self.subTest(alias=alias):
                entry = pricing.get(alias)
                self.assertIsInstance(entry, dict, f"missing [pricing.{alias}] in models.toml")
                for key in required_keys:
                    val = entry.get(key)
                    self.assertIsInstance(val, (int, float), f"[pricing.{alias}].{key}")
                    self.assertNotIsInstance(val, bool)
                    self.assertGreater(val, 0, f"[pricing.{alias}].{key}")


TABLE_HEAD = '''schema = 1
[models.opus]
id = "claude-opus-test"
family = "anthropic"
cli = "claude"
[models.sol]
id = "gpt-test"
family = "openai"
cli = "codex"
[cli.claude]
run = ["claude", "-p", "--model", "{id}", "--effort", "{effort}"]
[cli.codex]
run = ["codex", "exec", "-c", "model=\\"{id}\\""]
'''


if __name__ == "__main__":
    unittest.main()
