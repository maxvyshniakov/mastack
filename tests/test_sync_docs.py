#!/usr/bin/env python3
"""Tests for bin/sync-docs --check and bin/eval CLI flags."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_sync_docs():
    loader = importlib.machinery.SourceFileLoader("sync_docs", str(ROOT / "bin/sync-docs"))
    spec = importlib.util.spec_from_loader("sync_docs", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class SyncDocsTests(unittest.TestCase):
    def test_sync_docs_check_passes_on_repository(self):
        proc = subprocess.run([sys.executable, str(ROOT / "bin/sync-docs"), "--check"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("sync-docs: ok", proc.stdout)

    def test_sync_docs_catches_first_choice_effort_drift(self):
        mod = load_sync_docs()
        with tempfile.TemporaryDirectory(prefix="mastack-sync-") as tmp:
            root = pathlib.Path(tmp)
            (root / "models.toml").write_text(
                '[roles.implement]\nchoices = [{ model = "opus", effort = "high" }]\n'
            )
            (root / "models.md").write_text(
                "| implement | Opus, medium | Sol, xhigh | why |\n"
            )
            problems = mod.check_models_md(root)
            self.assertTrue(any("first choice mismatch" in p for p in problems), problems)

    def test_sync_docs_catches_eval_coverage_drift(self):
        mod = load_sync_docs()
        with tempfile.TemporaryDirectory(prefix="mastack-sync-") as tmp:
            root = pathlib.Path(tmp)
            (root / "evals/push").mkdir(parents=True)
            (root / "evals/push/a.md").write_text("x")
            (root / "evals/README.md").write_text("The runner covers `rate` and\n`tdd`. It links.\n")
            problems = mod.check_evals_readme(root)
            self.assertEqual(len(problems), 3, problems)
            (root / "evals/README.md").write_text("The runner covers `push`. It links.\n")
            self.assertEqual(mod.check_evals_readme(root), [])

    def test_eval_history_marks_never_run_stale_and_failed(self):
        with tempfile.TemporaryDirectory(prefix="mastack-history-") as tmp:
            history = pathlib.Path(tmp) / "evals.jsonl"
            env = {**os.environ, "MASTACK_EVAL_HISTORY": str(history)}

            def show():
                proc = subprocess.run([sys.executable, str(ROOT / "bin/eval"), "--history", "blind-review"],
                                      cwd=ROOT, capture_output=True, text=True, env=env)
                return proc.returncode, proc.stdout

            loader = importlib.machinery.SourceFileLoader("mastack_eval", str(ROOT / "bin/eval"))
            mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mastack_eval", loader))
            loader.exec_module(mod)
            scenarios = sorted(p.stem for p in (ROOT / "evals/blind-review").glob("*.md"))
            code, out = show()
            self.assertEqual((code, out.count("never run")), (1, len(scenarios)), out)

            def entry(name, **change):
                return json.dumps({"ts": "2026-12-22T10:00:00Z", "skill": "blind-review", "scenario": name,
                                   "agent": "claude", "model": mod.model_id("opus"), "without_skill": False, "passed": True,
                                   "content": mod.content_hash("blind-review", name), **change})
            current = [entry(name) for name in scenarios]
            history.write_text("\n".join(current) + "\n")
            code, out = show()
            self.assertEqual((code, out.count(": pass ")), (0, len(scenarios)), out)
            for change, expected in (({"model": "older-model"}, "default model is now"),
                                     ({"content": "0"}, "skill or scenario changed since"), ({"passed": False}, "FAIL")):
                history.write_text("\n".join([*current, entry(scenarios[0], **change)]) + "\n")
                code, out = show()
                self.assertEqual(code, 1, out)
                self.assertIn(expected, out)
            history.write_text("\n".join([*current, entry(scenarios[0], passed=False, without_skill=True)]) + "\n")
            self.assertEqual(show()[0], 0)

            history.write_text("")
            unknown = subprocess.run([sys.executable, str(ROOT / "bin/eval"), "--history", "no-such-skill"],
                                     cwd=ROOT, capture_output=True, text=True, env=env)
            self.assertNotEqual(unknown.returncode, 0)
            self.assertIn("no scenario", unknown.stderr)

            broken = pathlib.Path(tmp) / "broken.md"
            broken.write_text("## Prompt\nx\n\n```sh setup\nexit 1\n```\n\n```sh grade\ntrue\n```\n")
            passed, report = mod.run_one("push", broken, "claude", "-", False)
            self.assertIsNone(passed, "a scenario that never started is neither a pass nor a fail: " + report)

    def test_eval_help_exposes_without_skill(self):
        proc = subprocess.run([sys.executable, str(ROOT / "bin/eval"), "--help"],
                              cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertIn("--without-skill", proc.stdout)
        self.assertIn("--repeat", proc.stdout)

    def test_eval_repeat_and_blinding_behavior(self):
        bad = subprocess.run([sys.executable, str(ROOT / "bin/eval"), "--repeat", "0"],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("--repeat must be >= 1", bad.stderr)

        proc = subprocess.run(
            [sys.executable, str(ROOT / "bin/eval"), "benchmark", "vet-claim", "--agent", "none", "--repeat", "2"],
            cwd=ROOT, capture_output=True, text=True,
        )
        kept_dirs = [pathlib.Path(p) for p in re.findall(r"^kept: (.+)$", proc.stdout, re.M)]
        try:
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("== benchmark/vet-claim [1] (none, -)", proc.stdout)
            self.assertIn("== benchmark/vet-claim [2] (none, -)", proc.stdout)
            self.assertIn("benchmark/vet-claim: 0/2 passed", proc.stdout)
            self.assertIn("0/2 runs passed", proc.stdout)
            self.assertEqual(len(kept_dirs), 2, proc.stdout)
            for d in kept_dirs:
                self.assertTrue(d.name.startswith("work-"), f"non-neutral scratch dir: {d.name}")
                self.assertNotIn("eval", d.name.lower())
                author = subprocess.check_output(
                    ["git", "-C", str(d / "repo"), "log", "-1", "--format=%an <%ae>"], text=True
                ).strip()
                self.assertEqual(author, "Dev <dev@example.com>")
                self.assertEqual((d / "repo/README.md").read_text().strip(), "# Project")
        finally:
            for d in kept_dirs:
                shutil.rmtree(d, ignore_errors=True)

    def test_skill_loaded_short_circuits_under_without_skill(self):
        with tempfile.TemporaryDirectory(prefix="work-test-") as tmp:
            jsonl = pathlib.Path(tmp) / "agent.jsonl"
            jsonl.write_text('{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"a"}}]}}\n')
            base_env = {"PATH": "/usr/bin:/bin", "EVAL": tmp, "MASTACK": str(ROOT)}
            cmd = ["bash", "-c", '. "$MASTACK/evals/lib.sh"; skill_loaded benchmark']
            normal = subprocess.run(cmd, env=base_env, capture_output=True, text=True)
            self.assertNotEqual(normal.returncode, 0)
            ablated = subprocess.run(cmd, env={**base_env, "EVAL_WITHOUT_SKILL": "1"}, capture_output=True, text=True)
            self.assertEqual(ablated.returncode, 0, ablated.stdout + ablated.stderr)


if __name__ == "__main__":
    unittest.main()
