#!/usr/bin/env python3
"""`bin/role`: which model takes a role now, by models.toml and the cooldowns known on this machine."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROLE = ROOT / "bin" / "role"
TABLE = tomllib.loads((ROOT / "models.toml").read_text())
sys.path.insert(0, str(ROOT / "hooks"))

import model_roles  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from hook_test_support import T3Cli, T3Store, hook_io_reset, usage_account, usage_window  # noqa: E402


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
            ("implement", [], ("opus", "anthropic", "medium", "effort")),
            ("implement", ["--exclude-family", "anthropic"], ("neon", "google", "medium", "thought_level")),
            ("review", [], ("fable", "anthropic", "high", "effort")),
            ("review", ["--exclude-family", "anthropic"], ("carbon", "google", "medium", "thought_level")),
            ("review-ui", [], ("opus", "anthropic", "high", "effort")),
            ("architect", [], ("fable", "anthropic", "high", "effort")),
            ("architect", ["--exclude-family", "anthropic"], ("carbon", "google", "medium", "thought_level")),
            ("research", [], ("opus", "anthropic", "high", "effort")),
            ("research", ["--exclude-family", "anthropic"], ("neon", "google", "high", "thought_level")),
            ("scout", [], ("hydrogen", "google", "medium", "thought_level")),
            ("scout", ["--exclude-family", "google"], ("sonnet", "anthropic", "medium", "effort")),
        ]
        for role_name, extra_args, want in expected:
            with self.subTest(role=role_name, extra=extra_args):
                ans = self.answer(role_name, *extra_args)
                self.assertEqual((ans["model"], ans["family"], ans["effort"], ans["option"]), want)
                self.assertFalse(ans["open"])
                self.assertEqual(ans["quotas"], {})

        ui_pair = self.answer("review-ui", "--pair")
        self.assertEqual((ui_pair["primary"]["model"], ui_pair["primary"]["effort"]), ("opus", "high"))
        self.assertEqual((ui_pair["partner"]["model"], ui_pair["partner"]["effort"]), ("fable", "high"))
        self.assertFalse(ui_pair["open"])

    def test_review_picks_primary_and_falls_back_on_exclude_family(self):
        ans_default = self.answer("review")
        self.assertEqual((ans_default["model"], ans_default["id"], ans_default["family"], ans_default["effort"],
                          ans_default["note"]),
                         ("fable", model_id("fable"), "anthropic", "high", None))
        self.assertEqual(ans_default["argv"]["review"],
                         ["claude", "-p", "--model", model_id("fable"), "--effort", "high"])

        ans_google = self.answer("review", "--exclude-family", "anthropic")
        self.assertEqual((ans_google["model"], ans_google["id"], ans_google["family"], ans_google["effort"],
                          ans_google["note"]),
                         ("carbon", model_id("carbon"), "google", "medium", None))
        self.assertIn("family anthropic excluded", ans_google["skipped"][0]["reason"])

        proc = self.role("review", "--exclude-family", "anthropic")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f'delegate_task: target.model="{model_id("carbon")}", target.options.thought_level="medium"',
                      proc.stdout)

    def test_pair_resolves_two_distinct_models_and_exits_1_when_only_one_remains(self):
        # Cross-family preference: primary fable (anthropic) pairs with carbon (google) over opus (anthropic).
        pair = self.answer("architect", "--pair")
        self.assertEqual((pair["primary"]["model"], pair["primary"]["effort"], pair["primary"]["family"]),
                         ("fable", "high", "anthropic"))
        self.assertEqual((pair["partner"]["model"], pair["partner"]["effort"], pair["partner"]["family"]),
                         ("carbon", "medium", "google"))
        self.assertEqual(pair["skipped"], [])
        self.assertEqual(pair["quotas"], {})
        self.assertNotIn("error", pair)

        proc_text = self.role("architect", "--pair")
        self.assertEqual(proc_text.returncode, 0, proc_text.stderr)
        self.assertIn("architect (pair):", proc_text.stdout)
        self.assertIn("primary: fable", proc_text.stdout)
        self.assertIn("partner: carbon", proc_text.stdout)

        pair_t3 = self.answer("architect", "--pair", "--harness", "t3")
        self.assertEqual(pair_t3["primary"]["launch"]["target"]["driverKind"], "claudeAgent")
        self.assertEqual(pair_t3["partner"]["launch"]["target"]["driverKind"], "antigravity")

        pair_google = self.answer("architect", "--pair", "--family", "google")
        self.assertEqual((pair_google["primary"]["model"], pair_google["primary"]["family"]), ("carbon", "google"))
        self.assertEqual((pair_google["partner"]["model"], pair_google["partner"]["family"]), ("fable", "anthropic"))

        pair_anth = self.answer("architect", "--pair", "--family", "anthropic")
        self.assertEqual((pair_anth["primary"]["model"], pair_anth["primary"]["family"]), ("fable", "anthropic"))
        self.assertEqual((pair_anth["partner"]["model"], pair_anth["partner"]["family"]), ("carbon", "google"))

        # When google is excluded, architect --pair gracefully falls back to same-family second distinct model (opus).
        pair_no_google = self.answer("architect", "--pair", "--exclude-family", "google")
        self.assertEqual((pair_no_google["primary"]["model"], pair_no_google["primary"]["family"]), ("fable", "anthropic"))
        self.assertEqual((pair_no_google["partner"]["model"], pair_no_google["partner"]["family"]), ("opus", "anthropic"))

        # Two distinct models of the same family pair when no other family exists in the role (review-ui: opus + fable).
        same_fam_pair = self.answer("review-ui", "--pair")
        self.assertEqual((same_fam_pair["primary"]["family"], same_fam_pair["partner"]["family"]),
                         ("anthropic", "anthropic"))

        proc_missing = self.role("implement", "--pair", "--exclude-family", "anthropic", "--json")
        self.assertEqual(proc_missing.returncode, 1)
        missing = json.loads(proc_missing.stdout)
        self.assertEqual(missing["primary"]["model"], "neon")
        self.assertIsNone(missing["partner"])
        self.assertEqual(missing["quotas"], {})
        self.assertIn("no second model qualifies", missing["error"])
        self.assertIn("only neon available", missing["error"])

        proc_missing_text = self.role("implement", "--pair", "--exclude-family", "anthropic")
        self.assertEqual(proc_missing_text.returncode, 1)
        self.assertIn("no second model qualifies", proc_missing_text.stdout)

        rev_pair = self.answer("review", "--pair")
        self.assertEqual((rev_pair["primary"]["model"], rev_pair["primary"]["family"]), ("fable", "anthropic"))
        self.assertEqual((rev_pair["partner"]["model"], rev_pair["partner"]["family"]), ("carbon", "google"))

    def test_against_and_exclude_model_exclude_named_models_only(self):
        # Single-pass blind review against opus excludes opus only and keeps the first choice fable (short name or id).
        for ref in ("opus", model_id("opus")):
            with self.subTest(against=ref):
                ans = self.answer("review", "--against", ref)
                self.assertEqual((ans["model"], ans["family"], ans["effort"]), ("fable", "anthropic", "high"))

        # Against fable picks the next table choice carbon; against any other model fable stays.
        for ref, want in (("fable", ("carbon", "google", "medium")), ("neon", ("fable", "anthropic", "high")),
                          ("sonnet", ("fable", "anthropic", "high"))):
            with self.subTest(against=ref):
                ans = self.answer("review", "--against", ref)
                self.assertEqual((ans["model"], ans["family"], ans["effort"]), want)

        # Against opus when google is excluded still picks fable.
        vs_opus_no_google = self.answer("review", "--against", "opus", "--exclude-family", "google")
        self.assertEqual((vs_opus_no_google["model"], vs_opus_no_google["family"]), ("fable", "anthropic"))

        # Against opus in review-ui picks fable.
        ui_vs_opus = self.answer("review-ui", "--against", "opus")
        self.assertEqual((ui_vs_opus["model"], ui_vs_opus["family"]), ("fable", "anthropic"))

        # Two-model review against opus excludes opus (primary fable) and pairs cross-family (partner carbon).
        pair_vs_opus = self.answer("review", "--against", "opus", "--pair")
        self.assertEqual((pair_vs_opus["primary"]["model"], pair_vs_opus["primary"]["family"]), ("fable", "anthropic"))
        self.assertEqual((pair_vs_opus["partner"]["model"], pair_vs_opus["partner"]["family"]), ("carbon", "google"))

        # When --family and --against eliminate all choices, exit 1.
        no_impl = self.role("implement", "--family", "anthropic", "--against", "opus")
        self.assertEqual(no_impl.returncode, 1)

        # Pins honor --against by model only: a pin on a different model wins regardless of family.
        self.assertEqual(self.role("--pin", "review", "fable", "high").returncode, 0)
        pin_vs_opus = self.answer("review", "--against", "opus")
        self.assertEqual((pin_vs_opus["model"], pin_vs_opus["source"]), ("fable", "pin"))

        pin_pair_vs_opus = self.answer("review", "--against", "opus", "--pair")
        self.assertEqual((pin_pair_vs_opus["primary"]["model"], pin_pair_vs_opus["primary"]["source"]),
                         ("fable", "pin"))
        self.assertEqual((pin_pair_vs_opus["partner"]["model"], pin_pair_vs_opus["partner"]["family"]),
                         ("carbon", "google"))

        pin_vs_self = self.answer("review", "--against", "fable")
        self.assertEqual((pin_vs_self["model"], pin_vs_self["source"]), ("carbon", "table"))
        self.assertTrue(any("fable (pin" in s["reason"] and "model fable excluded" in s["reason"]
                            for s in pin_vs_self["skipped"]))

        self.assertEqual(self.role("--pin", "review", "carbon", "high").returncode, 0)
        pin_carbon_vs_neon = self.answer("review", "--against", "neon")
        self.assertEqual((pin_carbon_vs_neon["model"], pin_carbon_vs_neon["source"]), ("carbon", "pin"))

        # --exclude-model skips named models directly (including local pins).
        self.assertEqual(self.role("--pin", "review", "opus", "high").returncode, 0)
        excl = self.answer("review", "--exclude-model", "opus")
        self.assertEqual(excl["model"], "fable")
        excl_both = self.answer("review", "--exclude-model", "opus", "--exclude-model", "fable")
        self.assertEqual(excl_both["model"], "carbon")

        self.assertEqual(self.answer("review", "--exclude-model", model_id("opus"))["model"], "fable")

    def test_unknown_names_in_a_filter_exit_2(self):
        for flag, says in (("--against", "unknown model"), ("--exclude-model", "unknown model"),
                           ("--family", "unknown family"), ("--exclude-family", "unknown family")):
            for shape in ((), ("--pair",), ("--panel",)):
                with self.subTest(flag=flag, shape=shape):
                    proc = self.role("architect", *shape, flag, "nonesuch")
                    self.assertEqual((proc.returncode, proc.stdout), (2, ""))
                    self.assertIn(f"{says} `nonesuch`", proc.stderr)

    def panel(self, *args: str, code: int = 0, **env: str) -> tuple[list[str], dict]:
        """(the seated models in order, the JSON answer) of `role <args> --json`."""
        proc = self.role(*args, "--json", **env)
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        answer = json.loads(proc.stdout)
        return [seat["model"] for seat in answer["seats"]], answer

    def test_panel_seats_three_models_across_families_by_default(self):
        seats, answer = self.panel("architect", "--panel")
        self.assertEqual(seats, ["fable", "carbon", "neon"])
        self.assertEqual([seat["effort"] for seat in answer["seats"]], ["high", "medium", "high"])
        self.assertEqual((answer["requested"], answer["degraded"], answer["open"], answer["skipped"]),
                         (3, False, False, []))
        self.assertNotIn("error", answer)
        self.assertEqual(self.panel("architect", "--panel", "2")[0], ["fable", "carbon"])
        self.assertEqual(self.panel("architect", "--panel", "4")[0], ["fable", "carbon", "neon", "opus"])

        text = self.role("architect", "--panel").stdout
        for line in ("architect (panel of 3):", "seat 1: fable", "seat 2: carbon", "seat 3: neon"):
            self.assertIn(line, text)
        _, t3 = self.panel("architect", "--panel", "--harness", "t3")
        self.assertEqual([seat["launch"]["target"]["model"] for seat in t3["seats"]],
                         [model_id(name) for name in ("fable", "carbon", "neon")])

    def test_panel_seat_1_follows_pins_and_filters(self):
        self.assertEqual(self.role("--pin", "architect", "opus", "high").returncode, 0)
        seats, answer = self.panel("architect", "--panel")
        self.assertEqual(seats, ["opus", "carbon", "neon"])
        self.assertEqual([seat["source"] for seat in answer["seats"]], ["pin", "table", "table"])
        self.assertEqual(self.panel("architect", "--panel", "--no-pins")[0], ["fable", "carbon", "neon"])
        self.assertEqual(self.panel("architect", "--panel", "--against", "opus")[0], ["fable", "carbon", "neon"])
        self.assertEqual(self.panel("architect", "--panel", "--exclude-model", "neon")[0], ["opus", "carbon", "fable"])
        self.assertEqual(self.role("--pin", "architect", "neon").returncode, 0)
        self.assertEqual(self.panel("architect", "--panel")[0], ["neon", "fable", "carbon"])
        seats, answer = self.panel("architect", "--panel", "--no-pins", "--family", "google")
        self.assertEqual((seats, answer["skipped"]), (["carbon", "fable", "neon"], []))

    def test_panel_pin_decides_seat_1_only(self):
        self.assertEqual(self.role("--pin", "architect", "opus", "high").returncode, 0)
        seats, answer = self.panel("architect", "--panel", "--family", "google")
        self.assertEqual((seats, answer["skipped"]), (["carbon", "fable", "neon"], []))
        self.assertEqual({seat["source"] for seat in answer["seats"]}, {"table"})

    def test_panel_says_why_a_pin_outside_the_choices_took_no_seat(self):
        self.assertEqual(self.role("--pin", "implement", "sonnet", "medium").returncode, 0)
        seats, answer = self.panel("implement", "--panel", "--family", "google")
        self.assertEqual((seats, answer["degraded"]), (["neon", "opus"], True))
        (entry,) = answer["skipped"]
        self.assertEqual(entry["model"], "sonnet")
        self.assertRegex(entry["reason"], r"^sonnet \(pin.*\): family is anthropic, requested google$")

    def test_panel_names_a_ruled_out_pin_once(self):
        self.assertEqual(self.role("--pin", "architect", "neon", "high").returncode, 0)
        seats, answer = self.panel("architect", "--panel", "--exclude-model", "neon")
        self.assertEqual(seats, ["fable", "carbon", "opus"])
        (entry,) = answer["skipped"]
        self.assertRegex(entry["reason"], r"^neon \(pin.*\): model neon excluded$")

    def test_a_full_panel_still_names_the_models_ruled_out(self):
        for flag in ("--exclude-model", "--against"):
            with self.subTest(flag):
                seats, answer = self.panel("architect", "--panel", flag, "neon")
                self.assertEqual(seats, ["fable", "carbon", "opus"])
                self.assertEqual([entry["reason"] for entry in answer["skipped"]], ["neon: model neon excluded"])
        self.assertEqual(self.role("--cooldown", "google", "2h").returncode, 0)
        seats, answer = self.panel("architect", "--panel", "2")
        self.assertEqual((seats, [entry["model"] for entry in answer["skipped"]]),
                         (["fable", "opus"], ["carbon", "neon"]))

    def test_panel_breaks_a_family_tie_by_price_then_by_table_order(self):
        def table(neon_price: float) -> str:
            text = (ROOT / "models.toml").read_text()
            head, tail = text.split("[pricing.neon]")
            self.assertIn("tier_multiplier = 0.8", tail)
            return self.table(head + "[pricing.neon]"
                              + tail.replace("tier_multiplier = 0.8", f"tier_multiplier = {neon_price}", 1))
        self.assertEqual(self.panel("architect", "--panel", MASTACK_MODELS=table(1.5))[0], ["fable", "carbon", "opus"])
        self.assertEqual(self.panel("architect", "--panel", MASTACK_MODELS=table(1.0))[0], ["fable", "carbon", "opus"])

    def test_panel_degrades_to_two_seats_and_fails_below_two(self):
        for args, want in ((("--exclude-family", "google"), ["fable", "opus"]),
                           (("--harness", "claude"), ["fable", "opus"]),
                           (("--exclude-family", "anthropic"), ["carbon", "neon"])):
            with self.subTest(args):
                seats, answer = self.panel("architect", "--panel", *args)
                self.assertEqual((seats, answer["degraded"]), (want, True))
                self.assertEqual(len(answer["skipped"]), 2, "each model left out is explained once")
                text = self.role("architect", "--panel", *args)
                self.assertEqual(text.returncode, 0)
                self.assertIn("2 of 3 seats (degraded)", text.stdout)

        seats, answer = self.panel("implement", "--panel", "--exclude-family", "anthropic", code=1)
        self.assertEqual((seats, answer["degraded"]), (["neon"], False))
        self.assertIn("only neon available", answer["error"])
        seats, answer = self.panel("architect", "--panel", "--exclude-family", "anthropic", "--exclude-family", "google",
                                   code=1)
        self.assertEqual((seats, answer["error"]), ([], "no choice qualifies"))
        self.assertIn("no second model qualifies",
                      self.role("implement", "--panel", "--exclude-family", "anthropic").stdout)

    def test_panel_takes_two_seats_or_more_and_not_a_pair(self):
        for args in (("--panel", "1"), ("--panel", "0"), ("--panel", "--pair")):
            with self.subTest(args):
                self.assertEqual(self.role("architect", *args).returncode, 2)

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
            '[roles.implement]\nonly_families = ["anthropic"]\nchoices = [{ model = "opus", effort = "high" }]\n'
        )
        proc = self.role("implement", MASTACK_MODELS=bad_only)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("retired", proc.stderr)

    def test_retired_when_conditions_are_rejected(self):
        for cond in ('{ limit = { codex_weekly = 15 } }', '{ not_family = true }'):
            with self.subTest(cond=cond):
                path = self.table(
                    TABLE_HEAD + '[roles.review]\nchoices = [\n'
                    f'  {{ model = "opus", effort = "medium", when = {cond} }},\n]\n'
                )
                proc = self.role("review", MASTACK_MODELS=path)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("retired", proc.stderr)

    def test_schema_is_1_and_has_expected_roles_without_retired_fields(self):
        self.assertEqual(TABLE["schema"], 1)
        self.assertEqual(TABLE["active_families"], ["anthropic", "google"])
        self.assertEqual(set(TABLE["roles"]), {"implement", "review", "review-ui", "architect", "research", "scout"})
        self.assertNotIn("sol", TABLE["models"])
        self.assertNotIn("codex", TABLE.get("cli", {}))
        self.assertNotIn("openai", TABLE.get("providers", {}))
        self.assertNotIn("limits", TABLE)
        self.assertNotIn("sol", TABLE.get("pricing", {}))
        self.assertNotIn("clusters", TABLE)
        for model in TABLE["models"].values():
            for forbidden_key in ("brief_guard", "competencies", "strengths", "caveats"):
                self.assertNotIn(forbidden_key, model)
        for role_entry in TABLE["roles"].values():
            self.assertNotIn("only_families", role_entry)
            for choice in role_entry["choices"]:
                self.assertNotIn("when", choice)

    def test_harness_output_and_provider_cooldown(self):
        t3 = self.answer("implement", "--harness", "t3")
        self.assertEqual(t3["launch"]["tool"], "delegate_task")
        self.assertEqual(t3["launch"]["target"]["model"], model_id("opus"))
        self.assertEqual(t3["launch"]["target"]["driverKind"], "claudeAgent")
        self.assertIn("effort", t3["launch"]["target"]["options"])

        claude_scout = self.answer("scout", "--harness", "claude")
        self.assertEqual(claude_scout["model"], "sonnet")
        self.assertEqual(claude_scout["launch"]["model"], "sonnet")
        self.assertTrue(any("requires delegate_task" in s["reason"] for s in claude_scout["skipped"]))

        claude_rev = self.answer("review", "--harness", "claude")
        self.assertEqual(claude_rev["model"], "fable")
        self.assertEqual(claude_rev["launch"]["model"], "fable")

        bad = self.role("--cooldown", "openai", "2h")
        self.assertEqual(bad.returncode, 2)

        proc = self.role("--cooldown", "anthropic", "2h")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = self.answer("implement")
        self.assertEqual(after["model"], "neon")
        self.assertTrue(any("in cooldown" in s["reason"] for s in after["skipped"]))

        pair_proc = self.role("implement", "--pair")
        self.assertEqual(pair_proc.returncode, 1)
        self.assertIn("no second model qualifies", pair_proc.stdout)

        proc = self.role("--cooldown", "anthropic", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.answer("implement")["model"], "opus")

    def test_antigravity_models_resolve_with_thought_level_and_delegate_task(self):
        for role, expected_model, expected_effort in (
            ("implement", "neon", "medium"),
            ("review", "carbon", "medium"),
            ("architect", "carbon", "medium"),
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

    def test_provider_options_and_cache_metadata_are_defined_for_active_families(self):
        table = model_roles.load()
        expected = {
            "anthropic": ("effort", 5),
            "google": ("thought_level", 60),
        }
        for family, (opt, sub_ttl) in expected.items():
            meta = model_roles.provider_metadata(table, family)
            self.assertEqual(meta.get("option"), opt)
            self.assertEqual(meta.get("subagent_cache_ttl_minutes"), sub_ttl)
            self.assertNotIn("reset_context_tokens", meta)
            self.assertNotIn("max_turns_before_handoff", meta)
            for key in ("cache_ttl_minutes", "warm_idle_minutes", "compact_window_tokens", "warm_context_tokens"):
                self.assertIsInstance(meta.get(key), int, f"{family}.{key}")
                self.assertGreater(meta[key], 0)

    def test_no_qualifying_choice_exits_non_zero_with_every_reason(self):
        path = self.table(TABLE_HEAD + '[roles.review]\n'
                          'choices = [{ model = "opus", effort = "medium" }]\n')
        proc = self.role("review", "--exclude-family", "anthropic", MASTACK_MODELS=path)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no choice qualifies", proc.stdout + proc.stderr)
        self.assertIn("family anthropic excluded", proc.stdout + proc.stderr)
        self.assertNotIn("open", proc.stdout)

        proc_json = self.role("review", "--exclude-family", "anthropic", "--json", MASTACK_MODELS=path)
        self.assertEqual(proc_json.returncode, 1)
        answer = json.loads(proc_json.stdout)
        self.assertEqual((answer["open"], answer["error"]), (False, "no choice qualifies"))

        proc_pair = self.role("review", "--pair", "--exclude-family", "anthropic", "--json", MASTACK_MODELS=path)
        self.assertEqual(proc_pair.returncode, 1)
        self.assertFalse(json.loads(proc_pair.stdout)["open"])

    def test_an_unreadable_table_or_unknown_role_exits_non_zero(self):
        for name, path, role in (("missing", str(self.tmp / "none.toml"), "review"),
                                 ("not toml", self.table("roles = ["), "review"),
                                 ("retired when", self.table(
                                     TABLE_HEAD + '[roles.r]\nchoices = [{ model = "opus", effort = "high", '
                                     'when = { mood = 1 } }]\n'), "r"),
                                 ("unknown model", self.table(TABLE_HEAD + '[roles.r]\nchoices = [{ model = "x" }]\n'),
                                  "r"),
                                 ("unknown role", str(ROOT / "models.toml"), "nonesuch")):
            with self.subTest(name):
                proc = self.role(role, MASTACK_MODELS=path)
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertTrue(proc.stderr.strip())


class OpenRoleTests(RoleCase):
    """A role with an empty `choices` list leaves the model to the caller."""

    def open_table(self) -> str:
        return self.table(
            'schema = 1\n'
            'active_families = ["anthropic", "google"]\n'
            '[models.sonnet]\nid = "claude-sonnet-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[models.hydrogen]\nid = "gemini-4-hydrogen"\nfamily = "google"\ncli = "antigravity"\n'
            '[cli.claude]\noption = "effort"\nrun = ["claude", "-p", "--model", "{id}", "--effort", "{effort}"]\n'
            '[cli.antigravity]\noption = "thought_level"\ndelegate_tool = "delegate_task"\n'
            '[roles.openrole]\nchoices = []\n'
        )

    def test_open_role_answers_that_the_caller_picks_in_text_and_json(self):
        path = self.open_table()
        proc = self.role("openrole", MASTACK_MODELS=path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "openrole: open, no model is set; the caller picks one for the task")
        self.assertNotIn("no choice qualifies", proc.stdout)

        ans = self.answer("openrole", MASTACK_MODELS=path)
        self.assertEqual(ans, {"role": "openrole", "open": True, "model": None,
                               "note": "no model is set; the caller picks one for the task",
                               "skipped": [], "quotas": {}})
        for harness in ("claude", "t3"):
            with self.subTest(harness=harness):
                self.assertEqual(self.answer("openrole", "--harness", harness, MASTACK_MODELS=path)["model"], None)
        self.assertTrue(self.answer("openrole", "--exclude-family", "anthropic", MASTACK_MODELS=path)["open"])

    def test_open_role_pair_gives_the_same_open_answer(self):
        path = self.open_table()
        proc = self.role("openrole", "--pair", MASTACK_MODELS=path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("openrole (pair): open", proc.stdout)
        self.assertIn("the caller picks", proc.stdout)

        pair = self.answer("openrole", "--pair", MASTACK_MODELS=path)
        self.assertEqual((pair["open"], pair["primary"], pair["partner"]), (True, None, None))
        self.assertIn("caller picks", pair["note"])
        self.assertNotIn("error", pair)

    def test_open_role_panel_leaves_the_seats_to_the_caller(self):
        path = self.open_table()
        answer = self.answer("openrole", "--panel", MASTACK_MODELS=path)
        self.assertEqual((answer["open"], answer["seats"], answer["degraded"]), (True, [], False))
        self.assertIn("caller picks", answer["note"])
        self.assertIn("openrole (panel of 3): open", self.role("openrole", "--panel", MASTACK_MODELS=path).stdout)

    def test_a_local_pin_on_an_open_role_still_wins(self):
        path = self.open_table()
        self.assertEqual(self.role("--pin", "openrole", "sonnet", MASTACK_MODELS=path).returncode, 0)
        ans = self.answer("openrole", MASTACK_MODELS=path)
        self.assertEqual((ans["open"], ans["model"], ans["effort"], ans["source"]), (False, "sonnet", "medium", "pin"))
        self.assertIn("openrole: sonnet", self.role("openrole", MASTACK_MODELS=path).stdout)

        pair = self.answer("openrole", "--pair", MASTACK_MODELS=path)
        self.assertEqual((pair["open"], pair["primary"]["model"], pair["partner"]), (True, "sonnet", None))
        self.assertIn("caller picks", pair["note"])
        self.assertIn("partner: open", self.role("openrole", "--pair", MASTACK_MODELS=path).stdout)

        self.assertTrue(self.answer("openrole", "--no-pins", MASTACK_MODELS=path)["open"])

        # A pin that cannot run leaves the role open, with the reason.
        self.assertEqual(self.role("--cooldown", "anthropic", "2h", MASTACK_MODELS=path).returncode, 0)
        cooled = self.answer("openrole", MASTACK_MODELS=path)
        self.assertEqual((cooled["open"], cooled["model"]), (True, None))
        self.assertTrue(any("in cooldown" in s["reason"] for s in cooled["skipped"]))


class RolePinTests(RoleCase):
    def test_a_renamed_role_answers_to_its_old_name_also_in_saved_pins(self):
        for old, new in (("specify", "architect"), ("ui-review", "review-ui")):
            with self.subTest(old):
                self.assertEqual(self.answer(old), self.answer(new))
                self.assertIn(f"{new}: ", self.role(old).stdout)
        pins_file = self.config_dir / "role-pins.json"
        pins_file.write_text(json.dumps({"v": 1, "pins": {"specify": {"model": "neon", "effort": "high"}}}))
        self.assertEqual((self.answer("architect")["model"], self.answer("architect")["source"]), ("neon", "pin"))
        self.assertEqual(self.role("--pin", "specify", "opus", "high").returncode, 0)
        self.assertEqual(set(json.loads(pins_file.read_text())["pins"]), {"architect"})
        self.assertEqual(self.answer("architect")["model"], "opus")
        self.assertIn("pin cleared: architect", self.role("--unpin", "specify").stdout)
        self.assertEqual(self.answer("architect")["source"], "table")

    def test_pin_persists_across_calls_honors_guardrails_and_falls_back_cleanly(self):
        # Pin implement -> opus high and review -> carbon medium in one call.
        proc = self.role("--pin", "implement", "opus", "high", "--pin", "review", "carbon", "medium")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pinned implement: opus (effort high", proc.stdout)
        self.assertIn("pinned review: carbon (effort medium", proc.stdout)
        self.assertTrue((self.config_dir / "role-pins.json").is_file())

        # Pin overrides models.toml default (opus/medium) and reports source="pin".
        ans = self.answer("implement")
        self.assertEqual((ans["model"], ans["effort"], ans["source"]), ("opus", "high", "pin"))
        self.assertTrue(ans["pin_set_at"])
        text = self.role("implement").stdout
        self.assertIn("source: pin (set ", text)

        # --no-pins ignores local pins and resolves raw models.toml default.
        raw = self.answer("implement", "--no-pins")
        self.assertEqual((raw["model"], raw["effort"], raw["source"]), ("opus", "medium", "table"))

        # Pinned review honors the pin without any same-family note.
        rev = self.answer("review")
        self.assertEqual((rev["model"], rev["effort"], rev["source"], rev["note"]),
                         ("carbon", "medium", "pin", None))

        # --pair uses pinned primary and pairs with a second distinct model cleanly.
        pair = self.answer("review", "--pair")
        self.assertEqual((pair["primary"]["model"], pair["primary"]["source"]), ("carbon", "pin"))
        self.assertEqual((pair["partner"]["model"], pair["partner"]["family"]), ("fable", "anthropic"))

        # Cooldown on pinned family gracefully falls back to table choice with skip reason.
        self.assertEqual(self.role("--cooldown", "anthropic", "2h").returncode, 0)
        fallback = self.answer("implement")
        self.assertEqual((fallback["model"], fallback["source"]), ("neon", "table"))
        self.assertTrue(any("in cooldown" in s["reason"] for s in fallback["skipped"]))
        self.assertEqual(self.role("--cooldown", "anthropic", "0").returncode, 0)

        # Re-pinning a role replaces its pin.
        self.assertEqual(self.role("--pin", "review", "fable", "medium").returncode, 0)
        self.assertEqual((self.answer("review")["model"], self.answer("review")["effort"]), ("fable", "medium"))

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
        # Missing pinned model falls back cleanly to models.toml default (scout: hydrogen medium).
        scout = self.answer("scout")
        self.assertEqual((scout["open"], scout["model"], scout["effort"]), (False, "hydrogen", "medium"))
        self.assertTrue(any("no longer in models.toml" in s["reason"] for s in scout["skipped"]))

        # --unpin removes one role; --unpin-all clears the rest.
        self.assertEqual(self.role("--unpin", "implement").returncode, 0)
        self.assertEqual(self.answer("implement")["model"], "opus")
        self.assertEqual(self.role("--unpin-all").returncode, 0)
        self.assertEqual(json.loads(self.role("--pins", "--json").stdout)["pins"], [])

    def both(self, *commands: tuple[str, ...]) -> None:
        """Run `bin/role` once per command, all at the same time."""
        running = [subprocess.Popen([sys.executable, str(ROLE), *args], env=self.env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE) for args in commands]
        for child in running:
            out, err = child.communicate(timeout=60)
            self.assertEqual(child.returncode, 0, out + err)

    def test_two_writers_at_once_lose_no_pin(self):
        for number in range(25):
            self.both(("--pin", "implement", "opus", "high"), ("--pin", "review", "fable", "medium"))
            pins = json.loads((self.config_dir / "role-pins.json").read_text())["pins"]
            self.assertEqual(set(pins), {"implement", "review"}, f"round {number}")
            self.both(("--unpin", "implement"), ("--unpin", "review"))
            self.assertEqual(json.loads((self.config_dir / "role-pins.json").read_text())["pins"], {}, f"round {number}")
        self.assertEqual({p.name for p in self.config_dir.iterdir()}, {"role-pins.json", "role-pins.json.lock"},
                         "no temporary file is left")

    def test_two_writers_at_once_lose_no_cooldown(self):
        health = self.tmp / "state" / "provider-health.json"
        for number in range(25):
            self.both(("--cooldown", "anthropic", "2h"), ("--cooldown", "google", "2h"))
            self.assertEqual(set(json.loads(health.read_text())["families"]), {"anthropic", "google"}, f"round {number}")
            health.unlink()

    def test_a_lock_left_by_a_dead_process_does_not_block(self):
        lock = self.config_dir / "role-pins.json.lock"
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time; f = open(sys.argv[1], 'w'); "
                                   "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(300)",
                                   str(lock)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (holder.kill(), holder.communicate()))
        self.assertEqual(holder.stdout.readline(), "held\n")
        holder.kill()
        holder.wait()
        self.assertTrue(lock.exists())
        self.assertEqual(self.role("--pin", "implement", "opus").returncode, 0)

    def test_forbid_models_blocks_a_pin_unless_forced(self):
        path = self.table(
            'schema = 1\n'
            '[models.opus]\nid = "claude-opus-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[models.sonnet]\nid = "claude-sonnet-test"\nfamily = "anthropic"\ncli = "claude"\n'
            '[roles.review]\nforbid_models = ["sonnet"]\nchoices = [{ model = "opus", effort = "high" }]\n'
        )
        denied = self.role("--pin", "review", "sonnet", "medium", MASTACK_MODELS=path)
        self.assertEqual(denied.returncode, 2)
        self.assertIn("forbidden", denied.stderr)
        forced = self.role("--pin", "review", "sonnet", "medium", "--force", MASTACK_MODELS=path)
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertIn("[forced]", forced.stdout)
        self.assertEqual(self.answer("review", MASTACK_MODELS=path)["model"], "sonnet")


class CooldownTests(RoleCase):
    @property
    def health(self) -> pathlib.Path:
        return self.tmp / "state" / "provider-health.json"

    def test_a_cooled_down_model_leaves_its_family_in_choices_pins_pairs_and_panels(self):
        before = time.time()
        for ref in ("fable", model_id("fable")):
            with self.subTest(ref=ref):
                self.assertEqual(self.role("--cooldown", ref, "2h").returncode, 0)
                review = self.answer("review", "--exclude-family", "google")
                self.assertEqual(review["model"], "opus")
                self.assertRegex(review["skipped"][0]["reason"], r"^fable: model fable in cooldown \(~1[12]\dm left, manual\)$")
                self.assertEqual(list(review["quotas"]), ["models"])
                quota = review["quotas"]["models"]["fable"]
                self.assertEqual((set(quota), quota["source"]), ({"until", "source", "reason"}, "manual"))
                self.assertTrue(before + 7200 <= quota["until"] <= time.time() + 7200)
                self.assertEqual(self.role("--cooldown", ref, "0").returncode, 0)
                self.assertEqual((self.answer("review")["model"], self.answer("review")["quotas"]), ("fable", {}))

        self.assertEqual(self.role("--cooldown", "fable", "2h").returncode, 0)
        pair = self.answer("review", "--pair")
        self.assertEqual((pair["primary"]["model"], pair["partner"]["model"]), ("carbon", "opus"))
        self.assertIn("fable", pair["quotas"]["models"])
        panel = self.answer("review", "--panel", "4")
        self.assertEqual({seat["model"] for seat in panel["seats"]}, {"carbon", "opus", "neon"})
        self.assertIn("fable", panel["quotas"]["models"])
        self.assertEqual(self.role("--pin", "implement", "fable").returncode, 0)
        pinned = self.answer("implement")
        self.assertEqual(pinned["model"], "opus")
        self.assertIn("model fable in cooldown", pinned["skipped"][0]["reason"])

    def test_an_unknown_cooldown_target_exits_2_and_names_the_known_ones(self):
        proc = self.role("--cooldown", "fabel", "2h")
        self.assertEqual(proc.returncode, 2)
        for name in ("fabel", "anthropic", "fable"):
            self.assertIn(name, proc.stderr)
        self.assertFalse(self.health.exists())

    def test_a_v1_file_still_counts_and_the_next_write_keeps_it(self):
        self.health.parent.mkdir()
        self.health.write_text(json.dumps({"cooldowns": {"anthropic": time.time() + 3600, "google": 1}}))
        answer = self.answer("implement")
        self.assertEqual((answer["model"], list(answer["quotas"]["families"])), ("neon", ["anthropic"]))
        self.assertEqual(self.role("--cooldown", "carbon", "1h").returncode, 0)
        quotas = self.answer("implement")["quotas"]
        self.assertEqual((list(quotas["families"]), list(quotas["models"])), (["anthropic"], ["carbon"]))

    def test_a_malformed_health_file_holds_no_cooldown(self):
        self.health.parent.mkdir()
        for text in ("[]", "{", json.dumps({"v": 2, "families": [], "models": {
                "opus": {"until": "soon"}, "neon": {"until": True}, "fable": {"until": float("nan")}}})):
            with self.subTest(text=text):
                self.health.write_text(text)
                self.assertEqual((self.answer("implement")["model"], self.answer("review")["model"]), ("opus", "fable"))


class T3HealthCase(unittest.TestCase):
    """A scratch T3 Code store, and the cooldowns model_roles.sync_t3_health makes of it."""

    NOW = 1_800_000_000.0
    FABLE, OPUS, CARBON = model_id("fable"), model_id("opus"), model_id("carbon")

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-t3-health-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = T3Store(self.tmp)
        self.addCleanup(self.store.db.close)
        env = {key: value for key, value in os.environ.items() if not key.startswith(("MASTACK_", "T3CODE_"))}
        env.update(HOME=str(self.tmp), MASTACK_HOOK_STATE=str(self.tmp / "state"), MASTACK_CONFIG=str(self.tmp),
                   MASTACK_T3_STORE=str(self.store.path))
        patched = mock.patch.dict(os.environ, env, clear=True)
        patched.start()
        self.addCleanup(patched.stop)
        hook_io_reset()
        self.addCleanup(hook_io_reset)

    def cooling(self, now: float = NOW) -> dict:
        """{name: (source, seconds left)} after a sync at `now`."""
        model_roles.sync_t3_health(TABLE, now=now)
        found = model_roles.load_cooldowns(now)
        return {name: (entry["source"], round(entry["until"] - now))
                for kind in ("families", "models") for name, entry in found.get(kind, {}).items()}


class T3HealthTests(T3HealthCase):
    """What model_roles.sync_t3_health learns from T3 Code's store, seen through load_cooldowns."""

    def test_a_usage_limit_cools_its_own_model_until_the_reset_or_a_later_completed_run(self):
        self.store.limit(self.OPUS, failed=self.NOW - 9000, reset=self.NOW - 10)
        self.store.limit(self.OPUS, failed=self.NOW - 50, reset=None)
        self.store.limit(self.OPUS, failed=self.NOW - 50, reset="zoon")
        self.store.limit(self.OPUS, failed=self.NOW - 50, reset=self.NOW + 500, kind="overloaded")
        self.store.limit(self.OPUS, failed=self.NOW - 50, reset=self.NOW + 500, provider="antigravity")
        self.store.limit("claude-retired-1", failed=self.NOW - 50, reset=self.NOW + 500)
        self.store.limit(self.FABLE, failed=self.NOW - 600, reset=self.NOW + 9000)
        self.store.run(self.FABLE, "completed", requested=self.NOW - 800, started=self.NOW - 800, completed=self.NOW - 700)
        self.store.run(self.FABLE, "running", requested=self.NOW - 90, started=self.NOW - 90)
        self.store.run(self.OPUS, "completed", requested=self.NOW - 90, started=self.NOW - 90, completed=self.NOW - 60)
        self.assertEqual(self.cooling(), {"fable": ("t3:usage_limit", 9000)})
        self.store.run(self.FABLE, "completed", requested=self.NOW - 90, started=self.NOW - 90, completed=self.NOW - 5)
        self.assertEqual(self.cooling(), {})

    def test_a_newer_shorter_limit_does_not_revive_one_a_completed_run_ended(self):
        self.store.limit(self.FABLE, failed=self.NOW - 3000, reset=self.NOW + 86400)
        self.store.run(self.FABLE, "completed", requested=self.NOW - 2000, started=self.NOW - 2000,
                       completed=self.NOW - 1900)
        self.store.limit(self.FABLE, failed=self.NOW - 60, reset=self.NOW + 300)
        self.assertEqual(self.cooling(), {"fable": ("t3:usage_limit", 300)})

    def test_models_that_share_a_reset_or_a_limit_without_a_model_cool_the_family(self):
        self.store.limit(self.FABLE, failed=self.NOW - 60, reset=self.NOW + 9000)
        self.store.limit(self.OPUS, failed=self.NOW - 60, reset=self.NOW + 9061)
        self.assertEqual(set(self.cooling()), {"fable", "opus"})
        self.store.limit(self.OPUS, failed=self.NOW - 50, reset=self.NOW + 9060)
        self.assertEqual(self.cooling()["anthropic"], ("t3:usage_limit", 9060))
        self.store.limit(None, failed=self.NOW - 50, reset=self.NOW + 300, provider="antigravity")
        self.assertEqual(self.cooling()["google"], ("t3:usage_limit", 300))
        for model, provider in ((self.FABLE, "claudeAgent"), (self.CARBON, "antigravity")):
            self.assertIn("google", self.cooling(), "a run through another provider proves nothing")
            self.store.run(model, "completed", requested=self.NOW - 20, started=self.NOW - 20, completed=self.NOW - 5,
                           provider=provider)
        self.assertNotIn("google", self.cooling())

    def test_a_launch_that_never_reaches_the_provider_cools_its_model_for_30_minutes(self):
        for status, extra in (("starting", {"settled": True}), ("queued", {}), ("running", {"started": self.NOW - 400})):
            self.store.run(self.OPUS, status, requested=self.NOW - 400, **extra)
        self.store.run(self.CARBON, "starting", requested=self.NOW - 500, provider="antigravity")
        self.store.run(self.CARBON, "running", requested=self.NOW - 600, started=self.NOW - 450, provider="antigravity")
        parked = self.store.run(self.FABLE, "preparing", requested=self.NOW - 119)
        self.assertEqual(self.cooling(), {})
        self.assertEqual(self.cooling(self.NOW + 1), {"fable": ("t3:stalled_launch", 1800)},
                         "a launch comes of age while the store stands still")
        self.store.cancel(parked)
        self.assertEqual(self.cooling(self.NOW + 601), {"fable": ("t3:stalled_launch", 1200)}, "a cancel proves nothing")
        self.store.run(self.FABLE, "running", requested=self.NOW + 610, started=self.NOW + 611)
        self.assertEqual(self.cooling(self.NOW + 620), {})

    def test_a_launch_still_parked_after_30_minutes_cools_its_model_again(self):
        self.store.run(self.FABLE, "starting", requested=self.NOW - 200)
        self.assertEqual(self.cooling(), {"fable": ("t3:stalled_launch", 1800)})
        self.assertEqual(self.cooling(self.NOW + 1801), {"fable": ("t3:stalled_launch", 1800)})

    def test_a_cleared_cooldown_returns_only_for_a_newer_hit(self):
        self.store.limit(self.FABLE, failed=self.NOW - 60, reset=self.NOW + 9000)
        self.store.limit(self.OPUS, failed=self.NOW - 60, reset=self.NOW + 9000)
        self.store.run(self.FABLE, "starting", requested=self.NOW - 200)
        self.assertEqual(set(self.cooling()), {"anthropic", "fable", "opus"})
        self.assertIsNone(model_roles.set_cooldown("fable", "0", table=TABLE, now=self.NOW))
        self.assertEqual(set(self.cooling(self.NOW + 1)), {"opus"})
        model_roles.set_cooldown("anthropic", "0", table=TABLE, now=self.NOW + 2)
        self.assertEqual(self.cooling(self.NOW + 3), {})
        self.store.limit(self.FABLE, failed=self.NOW + 4, reset=self.NOW + 9000)
        self.assertEqual(self.cooling(self.NOW + 5), {"fable": ("t3:usage_limit", 8995)})

    def test_a_manual_cooldown_outlives_a_shorter_limit_and_yields_to_a_longer_one(self):
        model_roles.set_cooldown("fable", "2h", table=TABLE, now=self.NOW)
        model_roles.set_cooldown("opus", "1m", table=TABLE, now=self.NOW)
        self.store.limit(self.FABLE, failed=self.NOW - 60, reset=self.NOW + 600)
        self.store.limit(self.OPUS, failed=self.NOW - 60, reset=self.NOW + 900)
        self.assertEqual(self.cooling(), {"fable": ("manual", 7200), "opus": ("t3:usage_limit", 900)})

    def test_an_unchanged_store_is_not_read_again_and_a_broken_one_keeps_the_last_answer(self):
        self.store.limit(self.FABLE, failed=self.NOW - 60, reset=self.NOW + 9000)
        want = self.cooling()
        with mock.patch("t3_store.quota_observations", side_effect=AssertionError("read again")):
            self.assertEqual(self.cooling(), want)
        log = self.tmp / "state" / "guard.log"
        self.assertFalse(log.exists())
        with self.store.db:
            self.store.db.execute("DROP TABLE orchestration_v2_projection_turn_items")
        self.assertEqual(self.cooling(), want)
        self.assertIn("t3 health unreadable", log.read_text())

    def test_tests_never_reach_the_real_store_unless_they_name_one(self):
        real = self.tmp / ".t3" / "userdata"
        real.mkdir(parents=True)
        store = T3Store(real)
        self.addCleanup(store.db.close)
        store.limit(self.FABLE, failed=time.time() - 60, reset=time.time() + 9000)
        now = time.time()
        for name, value in (("unset", None), ("empty", ""), ("missing", str(self.tmp / "none.sqlite"))):
            with self.subTest(name):
                os.environ.pop("MASTACK_T3_STORE", None)
                if value is not None:
                    os.environ["MASTACK_T3_STORE"] = value
                self.assertEqual(self.cooling(now), {})
        os.environ.pop("MASTACK_T3_STORE", None)
        del os.environ["MASTACK_HOOK_STATE"]
        self.assertEqual(set(self.cooling(now)), {"fable"}, "without an override the machine's own store counts")
        self.assertTrue((self.tmp / ".local" / "state" / "mastack" / "provider-health.json").is_file())

    def test_bin_role_syncs_before_it_answers(self):
        now = time.time()
        self.store.limit(self.FABLE, failed=now - 60, reset=now + 9000)
        proc = subprocess.run([sys.executable, str(ROLE), "review", "--json"], capture_output=True, text=True, timeout=60)
        answer = json.loads(proc.stdout)
        self.assertEqual((answer["model"], answer["quotas"]["models"]["fable"]["source"]), ("carbon", "t3:usage_limit"))


class UsageLimitTests(T3HealthCase):
    """What model_roles.sync_t3_health learns from `t3 usage limits`, before any run fails on the limit."""

    def setUp(self):
        super().setUp()
        self.cli = T3Cli(self.tmp)
        os.environ["T3CODE_CLI_PATH"] = str(self.cli.path)
        self.touch()

    def touch(self, at: float = T3HealthCase.NOW) -> None:
        """T3 Code last wrote its store at `at`."""
        os.utime(f"{self.store.path}-wal", (at, at))

    def claude(self, *windows: dict, checked: float = T3HealthCase.NOW - 100, **extra) -> dict:
        return usage_account("claudeAgent", *windows, checked=checked, **extra)

    def test_a_full_window_cools_what_it_names(self):
        reset = self.NOW + 9000
        google = [usage_window("gemini-5h", 99.97, reset), usage_window("3p-weekly", 100, reset)]
        fable = usage_window("seven_day_fable", 100, reset)
        (self.tmp / ".t3" / "userdata").mkdir(parents=True)
        (self.tmp / ".t3" / "userdata" / "environment-id").write_text("env-1\n")
        cases = {
            "one model": ([self.claude(fable, usage_window("seven_day", 84, reset))], {"fable"}),
            "a family": ([self.claude(usage_window("seven_day", 100.0, reset))], {"anthropic"}),
            "Claude's session": ([self.claude(usage_window("five_hour", 100, reset))], {"anthropic"}),
            "99.97 rounds to none left but is not full": ([usage_account("antigravity", *google, checked=self.NOW)], set()),
            "Gemini session": ([usage_account("antigravity", usage_window("gemini-5h", 100, reset), checked=self.NOW)], {"google"}),
            "Gemini week": ([usage_account("antigravity", usage_window("gemini-weekly", 101, reset), checked=self.NOW)], {"google"}),
            "unknown windows": ([self.claude(usage_window("seven_day_overage_included", 100, reset),
                                             usage_window("monthly", 100, reset))], set()),
            "past or no reset": ([self.claude(usage_window("seven_day", 100, self.NOW - 1),
                                              usage_window("seven_day_fable", 100, None))], set()),
            "another account": ([self.claude(fable, instance="claude-2")], set()),
            "another provider's names": ([self.claude(usage_window("gemini-weekly", 100, reset)), usage_account(
                "antigravity", usage_window("seven_day", 100, reset), usage_window("five_hour", 100, reset),
                checked=self.NOW)], set()),
            "another machine": ([{**self.claude(fable), "id": "env-2:claudeAgent"}], set()),
            "beside accounts and windows of no use": ([
                "text", {"driver": "claudeAgent"}, {"id": 7, "driver": "antigravity"},
                {"id": "env-1:antigravity", "driver": "antigravity", "limits": None},
                {"id": "env-1:codex", "driver": "codex", "limits": {"error": "signed out"}},
                self.claude("text", {"id": "five_hour"}, {**fable, "usedPercent": None}, fable)], {"fable"}),
        }
        for number, (name, (accounts, want)) in enumerate(cases.items()):
            with self.subTest(name):
                now = self.NOW + number * 60
                self.cli.says(*accounts)
                found = self.cooling(now)
                self.assertEqual(set(found), want)
                self.assertLessEqual(set(found.values()), {("t3:usage_window", round(reset - now))})
        self.assertEqual(self.cli.called(), ["usage limits"] * len(cases))

    def test_a_window_survives_store_writes_and_goes_with_the_next_reading_that_frees_it(self):
        full = self.claude(usage_window("seven_day_fable", 100, self.NOW + 90000))
        self.cli.says(full)
        self.assertEqual(set(self.cooling()), {"fable"})
        self.store.run(self.OPUS, "running", requested=self.NOW, started=self.NOW)
        self.touch()
        self.assertEqual(set(self.cooling(self.NOW + 30)), {"fable"}, "the store changed, the usage was not read again")
        self.assertEqual(len(self.cli.called()), 1)
        self.cli.says(text="down", code=3)
        self.assertEqual(set(self.cooling(self.NOW + 60)), {"fable"}, "a failed reading proves nothing")
        self.cli.says(self.claude(usage_window("seven_day_fable", 2, self.NOW + 90000)))
        self.assertEqual(self.cooling(self.NOW + 120), {}, "an early reset ends it at once")

    def test_a_clear_holds_for_the_whole_window_and_a_completed_run_until_the_next_reading(self):
        def says(checked: float, reset: float = self.NOW + 90000) -> None:
            self.cli.says(self.claude(usage_window("seven_day_fable", 100, reset), checked=checked))

        says(self.NOW - 100)
        self.assertEqual(set(self.cooling()), {"fable"})
        self.store.run(self.FABLE, "completed", requested=self.NOW - 50, started=self.NOW - 50, completed=self.NOW - 10)
        self.touch()
        self.assertEqual(self.cooling(self.NOW + 1), {})
        says(self.NOW + 50)
        self.assertEqual(set(self.cooling(self.NOW + 61)), {"fable"}, "still full after that run")
        model_roles.set_cooldown("fable", "0", table=TABLE, now=self.NOW + 70)
        self.assertEqual(self.cooling(self.NOW + 71), {})
        says(self.NOW + 110)
        self.assertEqual(self.cooling(self.NOW + 130), {}, "the same full window, read again")
        says(self.NOW + 200, reset=self.NOW + 700000)
        self.assertEqual(set(self.cooling(self.NOW + 200)), {"fable"}, "the next week's window")

    def test_a_run_that_started_before_the_reading_proves_nothing(self):
        for name, window, model in (("model", "seven_day_fable", self.FABLE), ("family", "seven_day", self.OPUS)):
            with self.subTest(name):
                self.cli.says(self.claude(usage_window(window, 100, self.NOW + 90000), checked=self.NOW - 100))
                self.store.run(model, "completed", requested=self.NOW - 210, started=self.NOW - 200,
                               completed=self.NOW - 10)
                self.touch()
                now = self.NOW + (0 if name == "model" else 60)
                self.assertEqual(set(self.cooling(now)), {"fable"} if name == "model" else {"anthropic"})

    def test_a_known_reset_goes_before_the_rest_a_stall_gives(self):
        self.store.run(self.FABLE, "starting", requested=self.NOW - 300)
        self.store.run(self.OPUS, "starting", requested=self.NOW - 300)
        self.touch()
        self.assertEqual(self.cooling(), {"fable": ("t3:stalled_launch", 1800), "opus": ("t3:stalled_launch", 1800)})
        self.cli.says(self.claude(usage_window("seven_day_fable", 100, self.NOW + 660)))
        self.assertEqual(self.cooling(self.NOW + 60), {"fable": ("t3:usage_window", 600), "opus": ("t3:stalled_launch", 1740)})
        self.cli.says(self.claude(usage_window("five_hour", 100, self.NOW + 720)))
        self.assertEqual(self.cooling(self.NOW + 120), {"anthropic": ("t3:usage_window", 600)})
        self.cli.says()
        self.assertEqual(set(self.cooling(self.NOW + 721)), {"fable", "opus"}, "still parked after the reset")

    def test_a_limit_or_an_owners_cooldown_goes_before_a_stall_and_hands_back_to_it(self):
        self.store.run(self.FABLE, "starting", requested=self.NOW - 300)
        self.store.run(self.OPUS, "starting", requested=self.NOW - 300)
        self.store.limit(self.FABLE, failed=self.NOW - 400, reset=self.NOW + 50)
        model_roles.set_cooldown("opus", "40s", table=TABLE, now=self.NOW)
        self.assertEqual(self.cooling(), {"fable": ("t3:usage_limit", 50), "opus": ("manual", 40)})
        self.assertEqual(self.cooling(self.NOW + 45), {"fable": ("t3:usage_limit", 5), "opus": ("t3:stalled_launch", 1800)},
                         "with no write to the store")
        self.assertEqual(self.cooling(self.NOW + 51)["fable"], ("t3:stalled_launch", 1800))

    def test_a_reading_good_or_failed_is_kept_for_a_minute_and_a_failure_logs_no_answer(self):
        log = self.tmp / "state" / "guard.log"
        private = json.dumps({"accounts": "owner@example.com"})
        for number, (text, code) in enumerate((("owner@example.com", 0), (private, 0), (private, 3), ("[]", 0))):
            with self.subTest(text=text, code=code):
                self.cli.says(text=text, code=code)
                start = self.NOW + number * 60
                for now in (start, start + 1, start + 59):
                    self.assertEqual(self.cooling(now), {})
                self.assertEqual(len(self.cli.called()), number + 1)
                self.assertEqual(log.read_text().count("t3 usage limits"), number + 1)
        os.environ["T3CODE_CLI_PATH"] = str(self.tmp / "gone")
        self.cooling(self.NOW + 300)
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("t3", 2.5, output="owner@example.com")):
            self.cooling(self.NOW + 360)
        self.assertEqual(len(log.read_text().splitlines()), 6)
        self.assertNotIn("example.com", log.read_text())

    def test_an_answer_keeps_no_account_detail(self):
        self.cli.says(self.claude(usage_window("seven_day_fable", 100, self.NOW + 9000)))
        self.cooling()
        self.assertNotIn("example.com", (self.tmp / "state" / "provider-health.json").read_text())

    def test_a_broken_store_does_not_read_the_usage_again_and_again(self):
        with self.store.db:
            self.store.db.execute("DROP TABLE orchestration_v2_projection_turn_items")
        self.touch()
        for now in (self.NOW, self.NOW + 1):
            self.cooling(now)
        self.assertEqual(len(self.cli.called()), 1)

    def test_only_a_store_t3_code_is_writing_to_is_worth_a_reading(self):
        self.touch(self.NOW - 901)
        self.cooling()
        os.environ["MASTACK_T3_STORE"] = ""
        self.touch()
        self.cooling()
        self.assertEqual(self.cli.called(), [])
        os.environ["MASTACK_T3_STORE"] = str(self.store.path)
        default = self.tmp / ".t3" / "bin"
        default.mkdir(parents=True)
        os.environ.pop("T3CODE_CLI_PATH")
        self.cli.path.rename(default / "t3")
        self.cooling()
        self.assertEqual(self.cli.called(), ["usage limits"], "without the variable, T3 Code's own command")

    def test_no_lock_is_held_while_the_command_runs(self):
        import fcntl
        import t3_store
        lock = self.tmp / "state" / "provider-health.json.lock"
        lock.parent.mkdir()
        real = t3_store.full_windows

        def reading(now):
            with open(lock, "a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return real(now)

        with mock.patch("t3_store.full_windows", side_effect=reading) as read:
            self.cooling()
        self.assertEqual(read.call_count, 1)


class SkillTests(unittest.TestCase):
    def test_every_skill_that_picks_a_model_runs_role_through_its_own_link(self):
        """`<this skill's directory>/scripts/role` works whether the path is resolved physically or by text, as an
        agent normalising `..` would, since the link sits inside the installed skill directory."""
        named = [path.parent for path in (ROOT / "skills").glob("*/SKILL.md")
                 if any(text in path.read_text() for text in ("bin/role", "scripts/role", "models.toml"))]
        self.assertGreaterEqual({p.name for p in named}, {"blind-review", "orchestrate", "research", "rate"})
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
