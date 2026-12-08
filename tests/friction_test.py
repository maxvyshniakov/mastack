#!/usr/bin/env python3
"""The friction journal, its TypeScript hook, the session scanner, report health and `/friction`.

Everything runs in a scratch HOME, config, journal and transcript tree; nothing reads the real ones.
"""
from __future__ import annotations

import json
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOKS = ROOT / "hooks"
FRICTION = ROOT / "bin" / "friction"
sys.path.insert(0, str(HOOKS))

import friction_journal  # noqa: E402

# repo-kit's friction schema, version 1: every writer emits exactly these fields.
SCHEMA_FIELDS = ["v", "ts", "project", "package", "kind", "component", "rule", "detail", "session", "source", "why",
                 "file", "fingerprint"]

DECLARATIONS = 'export { Button, type ButtonProps, buttonVariants } from "./button.js";\n' \
               'export { CollapsibleTrigger, Collapsible } from "./collapsible.js";\n' \
               'export { ItemDescription, ItemBody } from "./item.js";\nexport declare function useThing(): void;\n'


class FrictionCase(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-friction-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.config = self.tmp / "home", self.tmp / "config"
        for directory in (self.home, self.config):
            directory.mkdir()
        (self.tmp / "kit.d.ts").write_text(DECLARATIONS)
        self.journal = self.tmp / "journal" / "events.jsonl"
        self.app = self.home / "app"
        (self.app / ".git").mkdir(parents=True)
        (self.app / "src").mkdir()
        (self.app / "src" / "panel.tsx").write_text(
            'import { CollapsibleTrigger, type ButtonProps } from "@acme/ui-kit";\nimport { local } from "./local";\n')
        self.write_config({})
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("MASTACK_", "FRICTION_", "CLAUDE_CODE_SESSION", "CODEX_")) and k != "XDG_STATE_HOME"}
        self.env.update(HOME=str(self.home), MASTACK_CONFIG=str(self.config), FRICTION_JOURNAL=str(self.journal),
                        XDG_STATE_HOME=str(self.tmp / "state"), MASTACK_HOOK_STATE=str(self.tmp / "hook-state"))
        # In-process writers log refusals to the hooks' guard.log: keep it in the scratch tree too.
        patcher = mock.patch.dict(os.environ, {"MASTACK_HOOK_STATE": str(self.tmp / "hook-state")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_config(self, extra: dict):
        base = {"scopes": ["@acme/"],
                "packages": {"@acme/ui-kit": {"aliases": ["UI Kit"], "types": [str(self.tmp / "kit.d.ts")]}}}
        (self.config / "friction.json").write_text(json.dumps({**base, **extra}))

    def config_data(self) -> dict:
        return json.loads((self.config / "friction.json").read_text())

    def events(self) -> list[dict]:
        if not self.journal.exists():
            return []
        return [json.loads(line) for line in self.journal.read_text().splitlines() if line]

    def run_friction(self, *args, check=True) -> subprocess.CompletedProcess:
        proc = subprocess.run([sys.executable, str(FRICTION), *args], capture_output=True, text=True, env=self.env,
                              cwd=self.app, timeout=60)
        if check:
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc


class JournalTests(FrictionCase):
    def test_the_journal_path_follows_friction_journal_then_the_state_directory(self):
        self.assertEqual(friction_journal.journal_path({"FRICTION_JOURNAL": "/x/j.jsonl"}), pathlib.Path("/x/j.jsonl"))
        self.assertEqual(friction_journal.journal_path({"XDG_STATE_HOME": "/s"}), pathlib.Path("/s/friction/events.jsonl"))
        self.assertIsNone(friction_journal.journal_path({"FRICTION_JOURNAL": "off"}))

    def test_events_carry_exactly_the_schema_fields_and_invalid_ones_are_not_written(self):
        good = friction_journal.event(package="@acme/ui-kit", kind="note", project="app", source="test")
        self.assertEqual(list(good), SCHEMA_FIELDS)
        bad = {**good, "kind": "bogus"}
        self.assertEqual(friction_journal.append([good, bad], {"FRICTION_JOURNAL": str(self.journal)}), 1)
        self.assertEqual([e["kind"] for e in self.events()], ["note"])
        self.assertIn("friction journal refused a bogus event: kind must be one of",
                      (self.tmp / "hook-state" / "guard.log").read_text(), "a refused event is logged, not dropped silently")
        self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)
        self.assertEqual(friction_journal.append([good], {"FRICTION_JOURNAL": str(self.journal / "x")}), 0,
                         "an unwritable journal is silent")

    def test_a_worktree_is_named_after_its_repository(self):
        worktree = self.home / "app-lane"
        worktree.mkdir()
        (self.app / ".git" / "worktrees" / "lane").mkdir(parents=True)
        (worktree / ".git").write_text(f"gitdir: {self.app / '.git' / 'worktrees' / 'lane'}\n")
        self.assertEqual(friction_journal.project_name(worktree / "src"), "app")
        self.assertEqual(friction_journal.project_name(self.app / "src"), "app")


TSC_OUTPUT = """
src/panel.tsx(4,10): error TS2322: Type '{ asChild: true; }' is not assignable to type 'IntrinsicAttributes & CollapsibleTriggerProps'.
  Property 'asChild' does not exist on type 'IntrinsicAttributes & CollapsibleTriggerProps'.
src/icons.tsx:1:10 - error TS2724: '"@acme/ui-kit/icons"' has no exported member named 'Bell'. Did you mean 'Bell2'?
src/local.ts(3,1): error TS2322: Type 'string' is not assignable to type 'LocalThing'.
src/panel.tsx(9,3): error TS2339: Property 'tone' does not exist on type 'Settings'.
"""


class TypeErrorTests(FrictionCase):
    def test_only_errors_about_a_configured_package_count_and_each_says_why(self):
        found = friction_journal.type_errors(TSC_OUTPUT, self.app, self.config_data(), session="s1", source="test")
        self.assertEqual([(e["rule"], e["component"], e["file"]) for e in found],
                         [("TS2322", "CollapsibleTrigger", "src/panel.tsx"), ("TS2724", "Bell", "src/icons.tsx")])
        self.assertIn("imports CollapsibleTrigger from @acme/ui-kit", found[0]["why"])
        self.assertIn("names @acme/ui-kit/icons", found[1]["why"])
        self.assertEqual({e["package"] for e in found}, {"@acme/ui-kit"})
        self.assertEqual(found[0]["project"], "app")

    def test_without_settings_nothing_counts(self):
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, self.app, {}, source="test"), [])

    def test_multiline_output_and_overlong_paths_never_crash_type_errors(self):
        # 10+ lines (>300 bytes) before a `:line:col - error TS...` line must not glue lines into `file`
        # or raise OSError(ENAMETOOLONG) on Path.is_file().
        preamble = "\n".join(f"test runner line {i} " + ("x" * 40) for i in range(12))
        multiline = (
            f"{preamble}\n"
            "  src/panel.tsx:4:10 - error TS2322: Type '{ asChild: true; }' is not assignable "
            "to type 'IntrinsicAttributes & CollapsibleTriggerProps'.\n"
            f"{'a' * 300}.tsx(1,1): error TS2322: Type 'string' is not assignable to type 'CollapsibleTriggerProps'.\n"
        )
        found = friction_journal.type_errors(multiline, self.app, self.config_data(), session="s1", source="test")
        self.assertEqual([(e["rule"], e["component"], e["file"]) for e in found],
                         [("TS2322", "CollapsibleTrigger", "src/panel.tsx")])

    def test_type_errors_excludes_packages_own_repo_and_monorepo_subdirs(self):
        # Monorepo holding @acme/ui-kit
        kit_repo = self.home / "ui-kit-repo"
        (kit_repo / ".git").mkdir(parents=True)
        kit_pkg = kit_repo / "packages" / "ui-kit"
        (kit_pkg / "src").mkdir(parents=True)
        (kit_pkg / "dist").mkdir(parents=True)
        dts = kit_pkg / "dist" / "index.d.ts"
        dts.write_text(DECLARATIONS)
        (kit_pkg / "src" / "demo.tsx").write_text('import { CollapsibleTrigger } from "@acme/ui-kit";\n')

        # 1. Explicit `repo` in config excludes both repo root and monorepo subdir.
        cfg_explicit = {
            "scopes": ["@acme/"],
            "packages": {"@acme/ui-kit": {"repo": str(kit_repo), "types": [str(dts)]}},
        }
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, kit_repo, cfg_explicit, source="test"), [])
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, kit_pkg, cfg_explicit, source="test"), [])

        # Linked worktree of kit_repo is also excluded — both while live and after the worktree is removed.
        wt = self.home / "ui-kit-lane"
        wt.mkdir()
        (kit_repo / ".git" / "worktrees" / "lane").mkdir(parents=True)
        (kit_repo / ".git" / "worktrees" / "lane" / "gitdir").write_text(f"{wt / '.git'}\n")
        (wt / ".git").write_text(f"gitdir: {kit_repo / '.git' / 'worktrees' / 'lane'}\n")
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, wt, cfg_explicit, source="test"), [])
        shutil.rmtree(wt)
        friction_journal._RESOLVED_REPO_CACHE.clear()
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, wt, cfg_explicit, source="test"), [])
        # Also excluded for pruned T3 worktrees (`.../.t3/worktrees/<repo.name>/<id>`) once deleted.
        pruned_t3_wt = self.home / ".t3" / "worktrees" / "ui-kit-repo" / "t3-gone"
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, pruned_t3_wt, cfg_explicit, source="test"), [])

        # 2. Fallback via `types` path when `repo` is omitted still excludes own repo,
        #    but NEVER treats a consumer's `node_modules` or mismatched package.json as own repo.
        cfg_fallback = {
            "scopes": ["@acme/"],
            "packages": {"@acme/ui-kit": {"types": [str(dts)]}},
        }
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, kit_pkg, cfg_fallback, source="test"), [])
        consumer_nm_dts = self.app / "node_modules" / "@acme" / "ui-kit" / "dist" / "index.d.ts"
        consumer_nm_dts.parent.mkdir(parents=True)
        consumer_nm_dts.write_text(DECLARATIONS)
        cfg_nm_fallback = {
            "scopes": ["@acme/"],
            "packages": {"@acme/ui-kit": {"types": [str(consumer_nm_dts)]}},
        }
        self.assertEqual(len(friction_journal.type_errors(TSC_OUTPUT, self.app, cfg_nm_fallback, source="test")), 2)

        # Unknown `cwd=None` does not inherit the scanner process's own working directory.
        saved_cwd = os.getcwd()
        try:
            os.chdir(kit_repo)
            self.assertEqual(
                len(friction_journal.type_errors('src/icons.tsx:1:10 - error TS2724: \'"@acme/ui-kit/icons"\' '
                                                 "has no exported member named 'Bell'.\n", None, cfg_explicit,
                                                 source="test")),
                1,
            )
        finally:
            os.chdir(saved_cwd)

        # 3. Consumer repo (`self.app`) importing @acme/ui-kit is STILL logged.
        consumer_found = friction_journal.type_errors(TSC_OUTPUT, self.app, cfg_explicit, source="test")
        self.assertEqual([(e["rule"], e["component"]) for e in consumer_found],
                         [("TS2322", "CollapsibleTrigger"), ("TS2724", "Bell")])

    def test_hook_isolates_type_errors_failure_so_large_bash_output_is_preserved(self):
        import friction_hook
        big = ("x" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 200)) + "\nsrc/a.tsx:1:1 - error TS2322: bad\n"
        payload = json.dumps({
            "hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "sess-iso",
            "cwd": str(self.app), "tool_input": {"command": "bunx tsc --noEmit"},
            "tool_response": {"stdout": big, "stderr": ""},
        })
        env_patch = {
            "FRICTION_JOURNAL": str(self.journal),
            "MASTACK_CONFIG": str(self.config),
            "MASTACK_HOOK_STATE": str(self.tmp / "hook-state"),
        }
        with mock.patch.dict(os.environ, env_patch), \
                mock.patch.object(sys, "stdin", mock.Mock(read=lambda: payload)), \
                mock.patch.object(friction_journal, "type_errors", side_effect=RuntimeError("boom")):
            self.assertEqual(friction_hook.main(), 0)
        events = self.events()
        self.assertEqual([(e["kind"], e["rule"], e["component"]) for e in events],
                         [("note", "large-bash-output", "bunx")])
        self.assertIn("friction_hook type_errors failed: boom",
                      (self.tmp / "hook-state" / "guard.log").read_text())

    def run_hook(self, payload) -> subprocess.CompletedProcess:
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, str(HOOKS / "friction_hook.py")], input=stdin, capture_output=True,
                              text=True, env=self.env, timeout=30)

    def test_the_hook_logs_kit_type_errors_from_bash_output_and_never_speaks(self):
        done = self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "sess-1",
                              "cwd": str(self.app), "tool_input": {"command": "bunx tsc --noEmit"},
                              "tool_response": {"stdout": TSC_OUTPUT, "stderr": "", "interrupted": False}})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        events = self.events()
        self.assertEqual([(e["kind"], e["rule"], e["session"], e["source"]) for e in events],
                         [("type-error", "TS2322", "sess-1", "mastack-hook"), ("type-error", "TS2724", "sess-1", "mastack-hook")])
        self.assertEqual(list(events[0]), SCHEMA_FIELDS)

    def test_the_hook_passes_on_garbage_other_tools_and_a_disabled_journal(self):
        for payload in ("not json", {"tool_name": "Read", "tool_response": TSC_OUTPUT}):
            done = self.run_hook(payload)
            self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.env["FRICTION_JOURNAL"] = "off"
        self.run_hook({"tool_name": "Bash", "cwd": str(self.app), "tool_response": {"stdout": TSC_OUTPUT}})
        self.assertEqual(self.events(), [])


class LargeBashOutputTests(FrictionCase):
    def run_hook(self, payload) -> subprocess.CompletedProcess:
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, str(HOOKS / "friction_hook.py")], input=stdin, capture_output=True,
                              text=True, env=self.env, timeout=30)

    def test_command_label_names_the_command_through_wrappers_and_cd(self):
        cases = [
            ("git diff HEAD~1", "git/diff"),
            ("cd /tmp/worktree && sed -n '1,500p' src/app.ts", "sed"),
            ("FOO=1 env grep -rn needle src/", "grep"),
            ("timeout 30 bun run test", "bun/run"),
            ("lanefather list --all", "lanefather/list"),
            ("", "bash"),
            # Identifier validation, capping, and fallbacks
            ("git foo:bar", "git"),
            ("123bad arg", "bash"),
            ("git " + "a" * 90, ("git/" + "a" * 90)[:80]),
            # Value-taking flags skipped and path-like tokens rejected
            ("git -C /tmp/worktree diff", "git/diff"),
            ("git --git-dir /tmp/g --work-tree /tmp/w -c core.pager=cat status", "git/status"),
            ("gh -R owner/repo pr view 1", "gh/pr"),
            ("kubectl -n prod --context main get pods", "kubectl/get"),
            ("kubectl --namespace staging logs pod-1", "kubectl/logs"),
            ("bun ./scripts/build.ts extra", "bun"),
            ("git /tmp/some-path diff", "git"),
            ("git -- diff", "git"),
            # Leading flags and value args after wrapper tools
            ("env -u FOO -i BAR=1 git diff", "git/diff"),
            ("nice -n 10 sed -n '1,500p' src/app.ts", "sed"),
            ("command -p git status", "git/status"),
            ("timeout -k 5 30 bun run test", "bun/run"),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                label = friction_journal.command_label(command)
                self.assertEqual(label, expected)
                self.assertRegex(label, friction_journal._IDENTIFIER)

    def test_large_bash_output_redacts_inline_secrets_in_detail_and_fingerprint(self):
        big = "x" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 10)
        gh_tok = "ghp_" + "a" * 24
        pat_tok = "github_pat_" + "b" * 24
        sk_tok = "sk-" + "c" * 24
        aws_tok = "AKIA" + "0" * 16
        cmd1 = (f'API_KEY=secret123 TOKEN="my secret" curl -H "Authorization: Bearer tok999" '
                f'--format=json {gh_tok} {pat_tok} {sk_tok} {aws_tok}')
        cmd2 = (f'API_KEY=other456 TOKEN="other secret" curl -H "Authorization: Bearer tok888" '
                f'--format=json {"ghp_" + "z" * 24} {"github_pat_" + "y" * 24} {"sk-" + "x" * 24} {"AKIA" + "9" * 16}')
        ev1 = friction_journal.large_bash_output(big, cmd1, self.app, source="test")
        ev2 = friction_journal.large_bash_output(big, cmd2, self.app, source="test")
        self.assertIsNotNone(ev1)
        self.assertIsNotNone(ev2)
        for secret in ("secret123", "my secret", "tok999", gh_tok, pat_tok, sk_tok, aws_tok):
            self.assertNotIn(secret, ev1["detail"])
        self.assertIn("API_KEY=<redacted>", ev1["detail"])
        self.assertIn("TOKEN=<redacted>", ev1["detail"])
        self.assertIn("Authorization: <redacted>", ev1["detail"])
        self.assertIn("--format=json", ev1["detail"])
        self.assertEqual(ev1["fingerprint"], ev2["fingerprint"])

        ev_bearer = friction_journal.large_bash_output(big, "curl -H 'X-Auth: Bearer secret_jwt' -c color.ui=false",
                                                       self.app, source="test")
        self.assertIn("Bearer <redacted>", ev_bearer["detail"])
        self.assertIn("color.ui=false", ev_bearer["detail"])
        self.assertNotIn("secret_jwt", ev_bearer["detail"])

    def test_hook_journals_bash_output_over_8k_chars_and_ignores_smaller_output(self):
        small = "x" * friction_journal.LARGE_OUTPUT_THRESHOLD
        done_small = self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "sess-2",
                                    "cwd": str(self.app), "tool_input": {"command": "git diff HEAD~1"},
                                    "tool_response": {"stdout": small, "stderr": ""}})
        self.assertEqual((done_small.returncode, done_small.stdout, done_small.stderr), (0, "", ""))
        self.assertEqual(self.events(), [], "output at or under 8,000 chars is not journaled")

        big = "x" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 500)
        (self.config / "friction.json").unlink()  # works even without friction.json
        done_big = self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "sess-2",
                                  "cwd": str(self.app), "tool_input": {"command": "git diff HEAD~1"},
                                  "tool_response": {"stdout": big, "stderr": ""}})
        self.assertEqual((done_big.returncode, done_big.stdout, done_big.stderr), (0, "", ""))
        events = self.events()
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(list(ev), SCHEMA_FIELDS)
        self.assertEqual(friction_journal.problems(ev), [])
        self.assertEqual((ev["package"], ev["kind"], ev["component"], ev["rule"], ev["project"], ev["session"],
                          ev["source"]),
                         ("mastack", "note", "git/diff", "large-bash-output", "app", "sess-2", "mastack-hook"))
        self.assertIn("8500 chars: git diff HEAD~1", ev["detail"])

    def test_output_of_avoids_newline_inflation_and_double_counting(self):
        import friction_hook
        # stdout + stderr totaling exactly 8000 must not be inflated to 8001 by a synthetic newline.
        half = friction_journal.LARGE_OUTPUT_THRESHOLD // 2
        text, size = friction_hook.output_of({"tool_response": {"stdout": "a" * half, "stderr": "b" * half}})
        self.assertEqual(size, friction_journal.LARGE_OUTPUT_THRESHOLD)
        self.assertIn("\n", text)
        self.run_hook({"tool_name": "Bash", "cwd": str(self.app), "tool_input": {"command": "git diff"},
                       "tool_response": {"stdout": "a" * half, "stderr": "b" * half}})
        self.assertEqual(self.events(), [])

        # stdout + output must not double-count.
        self.run_hook({"tool_name": "Bash", "cwd": str(self.app), "tool_input": {"command": "git diff"},
                       "tool_response": {"stdout": "a" * 5000, "stderr": "", "output": "a" * 5000}})
        self.assertEqual(self.events(), [])

        # When stdout/stderr are empty, fall back to output.
        self.run_hook({"tool_name": "Bash", "cwd": str(self.app), "tool_input": {"command": "git diff"},
                       "tool_response": {"stdout": "", "stderr": "", "output": "c" * 8001}})
        self.assertEqual(len(self.events()), 1)
        self.assertIn("8001 chars: git diff", self.events()[0]["detail"])

    def test_large_output_respects_disabled_journal(self):
        self.env["FRICTION_JOURNAL"] = "off"
        big = "y" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 100)
        done = self.run_hook({"tool_name": "Bash", "cwd": str(self.app), "tool_input": {"command": "cat big.log"},
                              "tool_response": {"stdout": big}})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.events(), [])

    def test_hook_short_circuits_before_reading_stdin_when_journal_is_off(self):
        import friction_hook

        class GuardedStdin:
            def read(self):
                raise AssertionError("stdin must not be read when FRICTION_JOURNAL=off")

        with mock.patch.dict(os.environ, {"FRICTION_JOURNAL": "off"}), mock.patch.object(sys, "stdin", GuardedStdin()):
            self.assertEqual(friction_hook.main(), 0)


class RegisterTests(FrictionCase):
    def test_install_registers_friction_hook_unconditionally_and_uninstall_removes_it(self):
        import register
        report: list[str] = []
        ours = {register.command(), register.friction_command()}
        added = register.updated({}, False, ours, report)
        post = added["hooks"]["PostToolUse"]
        self.assertEqual(post, [{"matcher": "Bash", "hooks": [register.friction_handler()]}])
        kept = {"hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other"}]}]}}
        again = register.updated(register.updated(kept, False, ours, []), False, ours, [])
        self.assertEqual(len(again["hooks"]["PostToolUse"]), 2, "install is idempotent and keeps other hooks")
        removed = register.updated(again, True, ours, [])
        self.assertEqual(removed["hooks"]["PostToolUse"], kept["hooks"]["PostToolUse"])

        # main() registers PostToolUse[Bash] even without friction.json.
        (self.config / "friction.json").unlink()
        (self.config / "hooks.json").write_text("{}")
        settings = self.tmp / "settings.json"
        argv = ["register.py", "--settings", str(settings), "--config", str(self.config), "--from-worktree"]
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        installed = json.loads(settings.read_text())
        self.assertEqual(installed["hooks"]["PostToolUse"],
                         [{"matcher": "Bash", "hooks": [register.friction_handler()]}])
        with mock.patch.object(sys, "argv", argv + ["--uninstall"]), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertNotIn("hooks", json.loads(settings.read_text()))


def claude_line(kind: str, content, **extra) -> str:
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}, "timestamp": "2026-11-10T10:00:00.000Z",
                       "cwd": extra.pop("cwd", None), **extra})


class ScanTests(FrictionCase):
    def setUp(self):
        super().setUp()
        self.claude = self.tmp / "claude-projects"
        self.codex = self.tmp / "codex-sessions"
        project = self.claude / "-home-app"
        (project / "s1" / "subagents").mkdir(parents=True)
        (self.codex / "2026" / "11" / "10").mkdir(parents=True)
        self.write_config({"sources": {"claude": str(self.claude), "codex": str(self.codex)}})
        app = str(self.app)
        lines = [
            claude_line("user", "Add a collapsible settings panel", cwd=app),
            claude_line("assistant", [{"type": "text", "text": "I'll add `CollapsibleTrigger` with asChild from UI Kit."},
                                      {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "bunx tsc"}}], cwd=app),
            claude_line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": TSC_OUTPUT}], cwd=app),
            claude_line("assistant", [{"type": "tool_use", "id": "t2", "name": "Edit", "input": {
                "file_path": f"{app}/src/panel.tsx", "old_string": "<CollapsibleTrigger asChild>", "new_string": "<button>"}}], cwd=app),
            claude_line("assistant", [{"type": "text", "text": "The installed `ItemDescription` has no clamp prop, so I override it."}], cwd=app),
            claude_line("user", "No, don't hand-roll the trigger: `CollapsibleTrigger` takes render instead of asChild.", cwd=app),
            claude_line("user", "<command-name>/clear</command-name> don't use CollapsibleTrigger", cwd=app),
            claude_line("user", "Looks good, thanks", cwd=app),
            claude_line("user", "don't touch the README", cwd=app),
            claude_line("assistant", [{"type": "text", "text": "| `CollapsibleTrigger` | has no tests |\n`Button` and the dialog have no measurable case here."}], cwd=app),
            claude_line("user", "Push it now, we can't wait. The `Button` looks fine.", cwd=app),
        ]
        (project / "s1.jsonl").write_text("\n".join(lines) + "\n")
        (project / "s1" / "subagents" / "agent-a.jsonl").write_text(
            claude_line("user", "Don't use `CollapsibleTrigger` asChild, use render instead", cwd=app, isSidechain=True) + "\n")
        codex = [
            {"timestamp": "2026-11-10T11:00:00Z", "type": "session_meta", "payload": {"id": "cx-1", "cwd": app}},
            {"timestamp": "2026-11-10T11:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": "# AGENTS.md instructions\nDon't use CollapsibleTrigger wrong"}]}},
            {"timestamp": "2026-11-10T11:00:02Z", "type": "response_item", "payload": {"type": "message", "role": "assistant",
             "content": [{"type": "output_text", "text": "Using `ItemDescription` from the UI Kit for the subtitle."}]}},
            {"timestamp": "2026-11-10T11:00:03Z", "type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": "Not like that: there is already `ItemBody` for full text."}]}},
        ]
        (self.codex / "2026" / "11" / "10" / "rollout-cx-1.jsonl").write_text("\n".join(json.dumps(c) for c in codex) + "\n")

    def test_scan_flags_type_errors_and_indexes_owner_turns_without_prose_or_edit_detectors(self):
        dry = self.run_friction("scan", "--dry-run")
        self.assertEqual(self.events(), [], "a dry run writes nothing")
        self.assertIn("type-error", dry.stdout)
        self.assertNotIn("owner-correction", dry.stdout)
        self.assertNotIn("misuse", dry.stdout)
        self.run_friction("scan")
        events = self.events()
        summary = sorted((e["kind"], e["component"], e["session"]) for e in events)
        self.assertEqual(summary, sorted([
            ("type-error", "CollapsibleTrigger", "s1"), ("type-error", "Bell", "s1"),
        ]), json.dumps(events, indent=1))
        for item in events:
            self.assertEqual(list(item), SCHEMA_FIELDS)
            self.assertTrue(item["why"], item)
            self.assertEqual(item["source"], "mastack-scan")
            self.assertEqual(item["project"], "app")
        # owner-turns.jsonl is still indexed from human turns.
        turns = [json.loads(l) for l in (self.tmp / "hook-state" / "owner-turns.jsonl").read_text().splitlines() if l]
        self.assertTrue(any("Add a collapsible settings panel" in t["text"] for t in turns))
        self.assertTrue(any("Not like that: there is already" in t["text"] for t in turns))
        # Dead carry-over context ("agent", "errors") is not persisted in friction-scan.json.
        scan_state = json.loads((self.tmp / "state" / "mastack" / "friction-scan.json").read_text())
        for entry in scan_state.get("files", {}).values():
            ctx = entry.get("context") or {}
            self.assertNotIn("agent", ctx)
            self.assertNotIn("errors", ctx)
        self.run_friction("scan")
        self.assertEqual(len(self.events()), len(events), "a second run reads only new lines")

    def test_a_type_error_the_hook_already_logged_is_not_logged_again(self):
        friction_journal.append(friction_journal.type_errors(TSC_OUTPUT, self.app, self.config_data(), session="s1",
                                                             source="mastack-hook"), {"FRICTION_JOURNAL": str(self.journal)})
        self.run_friction("scan")
        self.assertEqual(sum(1 for e in self.events() if e["kind"] == "type-error"), 2)

    def test_scan_journals_large_bash_output_from_claude_and_codex_and_dedups_against_hook(self):
        big = "z" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 250)
        app = str(self.app)
        # Claude session with one Read (>8K, ignored) and two Bash (>8K, one pre-logged by hook).
        claude_proj = self.claude / "-home-app"
        (claude_proj / "s-big.jsonl").write_text("\n".join([
            claude_line("assistant", [
                {"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": f"{app}/src/panel.tsx"}},
                {"type": "tool_use", "id": "bash-1", "name": "Bash", "input": {"command": "git diff HEAD~1"}},
                {"type": "tool_use", "id": "bash-2", "name": "Bash", "input": {"command": "bun run test"}},
            ], cwd=app),
            claude_line("user", [
                {"type": "tool_result", "tool_use_id": "r1", "content": big},
                {"type": "tool_result", "tool_use_id": "bash-1", "content": big},
                {"type": "tool_result", "tool_use_id": "bash-2", "content": big},
            ], cwd=app),
        ]) + "\n")
        # Codex session with a large shell output.
        codex_lines = [
            {"timestamp": "2026-11-10T12:00:00Z", "type": "session_meta", "payload": {"id": "cx-big", "cwd": app}},
            {"timestamp": "2026-11-10T12:00:01Z", "type": "response_item", "payload": {
                "type": "function_call", "call_id": "c1", "name": "exec_command",
                "arguments": json.dumps({"cmd": "git log -p -n 5"}),
            }},
            {"timestamp": "2026-11-10T12:00:02Z", "type": "response_item", "payload": {
                "type": "function_call_output", "call_id": "c1", "output": big,
            }},
        ]
        (self.codex / "2026" / "11" / "10" / "rollout-cx-big.jsonl").write_text(
            "\n".join(json.dumps(c) for c in codex_lines) + "\n"
        )
        # Pre-seed hook event for s-big git diff HEAD~1 to verify deduplication.
        hook_ev = friction_journal.large_bash_output(big, "git diff HEAD~1", self.app, session="s-big",
                                                     source="mastack-hook")
        friction_journal.append([hook_ev], {"FRICTION_JOURNAL": str(self.journal)})

        self.run_friction("scan")
        large = [e for e in self.events() if e["rule"] == "large-bash-output"]
        self.assertEqual(sorted((e["component"], e["session"], e["source"]) for e in large), sorted([
            ("git/diff", "s-big", "mastack-hook"),
            ("bun/run", "s-big", "mastack-scan"),
            ("git/log", "cx-big", "mastack-scan"),
        ]), json.dumps(large, indent=1))
        for ev in large:
            self.assertEqual(friction_journal.problems(ev), [])

    def test_scan_without_friction_json_warns_and_still_records_large_output_and_owner_turns(self):
        big = "w" * (friction_journal.LARGE_OUTPUT_THRESHOLD + 100)
        app = str(self.app)
        default_claude = self.home / ".claude" / "projects" / "-home-app"
        default_claude.mkdir(parents=True)
        (default_claude / "s-nocfg.jsonl").write_text("\n".join([
            claude_line("user", "Please run the diff", cwd=app),
            claude_line("assistant", [{"type": "tool_use", "id": "bash-1", "name": "Bash",
                                       "input": {"command": "git diff"}}], cwd=app),
            claude_line("user", [{"type": "tool_result", "tool_use_id": "bash-1", "content": big}], cwd=app),
        ]) + "\n")
        (self.config / "friction.json").unlink()

        proc = self.run_friction("scan")
        self.assertIn("warning: no packages", proc.stderr)
        large = [e for e in self.events() if e["rule"] == "large-bash-output"]
        self.assertEqual(len(large), 1)
        self.assertEqual((large[0]["component"], large[0]["package"], large[0]["source"]),
                         ("git/diff", "mastack", "mastack-scan"))
        turns = [json.loads(l) for l in (self.tmp / "hook-state" / "owner-turns.jsonl").read_text().splitlines() if l]
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["text"], "Please run the diff")

    def test_scan_recovers_claude_persisted_output_size(self):
        app = str(self.app)
        claude_proj = self.claude / "-home-app"
        persisted_placeholder = "<persisted-output>\nOutput too large (33 KB). Full output saved to: /tmp/out.txt\n</persisted-output>"
        (claude_proj / "s-persisted.jsonl").write_text("\n".join([
            claude_line("assistant", [
                {"type": "tool_use", "id": "p1", "name": "Bash", "input": {"command": "git diff HEAD~1"}},
            ], cwd=app),
            claude_line("user", [
                {"type": "tool_result", "tool_use_id": "p1", "content": persisted_placeholder},
            ], cwd=app, toolUseResult={"persistedOutputSize": 33800}),
        ]) + "\n")

        self.run_friction("scan")
        large = [e for e in self.events() if e["rule"] == "large-bash-output" and e["session"] == "s-persisted"]
        self.assertEqual(len(large), 1, json.dumps(self.events(), indent=1))
        self.assertEqual(large[0]["component"], "git/diff")
        self.assertIn("33800 chars: git diff HEAD~1", large[0]["detail"])
        self.assertEqual(friction_journal.problems(large[0]), [])


class InitTests(FrictionCase):
    def test_init_discovers_scoped_packages_idempotently_and_preserves_customizations(self):
        (self.config / "friction.json").unlink()
        ws = self.home / "ws"
        # Repo A: monorepo with private root + scoped package using exports["."].types
        repo_a = ws / "kit-a"
        (repo_a / ".git").mkdir(parents=True)
        (repo_a / "package.json").write_text(json.dumps({"name": "kit-a-workspace", "private": True}))
        pkg_a = repo_a / "packages" / "kit-a"
        (pkg_a / "dist").mkdir(parents=True)
        (pkg_a / "package.json").write_text(json.dumps({
            "name": "@acme/kit-a",
            "exports": {".": {"types": "./dist/index.d.ts", "import": "./dist/index.js"}},
        }))
        # Repo B: scoped package using top-level types
        pkg_b = ws / "grid-b" / "packages" / "grid-b"
        (pkg_b / "dist").mkdir(parents=True)
        (pkg_b / "package.json").write_text(json.dumps({
            "name": "@acme/grid-b",
            "types": "./dist/index.d.ts",
        }))
        # Private or unscoped packages must be skipped.
        ignored = ws / "app-c"
        ignored.mkdir(parents=True)
        (ignored / "package.json").write_text(json.dumps({"name": "plain-app", "types": "./dist/index.d.ts"}))
        priv = ws / "priv-d"
        priv.mkdir(parents=True)
        (priv / "package.json").write_text(json.dumps({"name": "@acme/private-app", "private": True,
                                                        "types": "./dist/index.d.ts"}))

        dry = self.run_friction("init", "--workspace", str(ws), "--dry-run")
        self.assertFalse((self.config / "friction.json").exists(), "--dry-run writes nothing")
        dry_cfg = json.loads(dry.stdout)
        self.assertEqual(dry_cfg["scopes"], ["@acme/"])
        self.assertEqual(sorted(dry_cfg["packages"]), ["@acme/grid-b", "@acme/kit-a"])

        self.run_friction("init", "--workspace", str(ws))
        cfg = self.config_data()
        self.assertEqual(cfg["scopes"], ["@acme/"])
        self.assertEqual(cfg["packages"]["@acme/kit-a"]["aliases"], ["Kit A"])
        self.assertEqual(cfg["packages"]["@acme/kit-a"]["types"], ["~/ws/kit-a/packages/kit-a/dist/index.d.ts"])
        self.assertEqual(cfg["packages"]["@acme/kit-a"]["repo"], "~/ws/kit-a")
        self.assertEqual(cfg["packages"]["@acme/grid-b"]["types"], ["~/ws/grid-b/packages/grid-b/dist/index.d.ts"])
        self.assertNotIn("repo", cfg["packages"]["@acme/grid-b"])

        # User customizations & sources survive a repeat init.
        cfg["packages"]["@acme/kit-a"]["aliases"] = ["Custom Kit"]
        cfg["sources"] = {"t3": "/custom/t3"}
        cfg["vendored"] = [{"path": "~/old"}]
        (self.config / "friction.json").write_text(json.dumps(cfg))
        self.run_friction("init", "--workspace", str(ws))
        after = self.config_data()
        self.assertEqual(after["packages"]["@acme/kit-a"]["aliases"], ["Custom Kit"])
        self.assertEqual(after["sources"], {"t3": "/custom/t3"})

        # --force resets discovered package entries while keeping sources (and dropping dead vendored).
        self.run_friction("init", "--workspace", str(ws), "--force")
        forced = self.config_data()
        self.assertEqual(forced["packages"]["@acme/kit-a"]["aliases"], ["Kit A"])
        self.assertEqual(forced["sources"], {"t3": "/custom/t3"})
        self.assertNotIn("vendored", forced)

    def test_init_refuses_malformed_existing_friction_json_without_force(self):
        cfg_file = self.config / "friction.json"
        malformed = '{"packages": {},}'
        cfg_file.write_text(malformed)

        proc = self.run_friction("init", "--workspace", str(self.home), check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("cannot parse existing JSON", proc.stderr)
        self.assertEqual(cfg_file.read_text(), malformed, "malformed config must not be overwritten without --force")

        self.run_friction("init", "--workspace", str(self.home), "--force")
        parsed = json.loads(cfg_file.read_text())
        self.assertIn("packages", parsed)


class CommandTests(FrictionCase):
    def test_vendor_subcommand_is_removed(self):
        proc = self.run_friction("vendor", check=False)
        self.assertEqual(proc.returncode, 2)

    def test_log_records_a_correction_with_project_and_session(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = "sess-9"
        self.run_friction("log", "--package", "@acme/ui-kit", "--component", "Item", "Item clamps its description;",
                          "full text goes in ItemBody")
        [item] = self.events()
        self.assertEqual((item["kind"], item["project"], item["session"], item["source"], item["component"]),
                         ("owner-correction", "app", "sess-9", "friction-command", "Item"))
        self.assertEqual(item["detail"], "Item clamps its description; full text goes in ItemBody")
        self.assertEqual(self.run_friction("log", check=False).returncode, 2, "a correction needs its text")

    def test_log_guesses_the_package_from_an_alias_or_component(self):
        self.run_friction("log", "use", "`ItemBody`", "for", "full", "text")
        self.assertEqual(self.events()[0]["package"], "@acme/ui-kit")
        self.run_friction("log", "the", "spacing", "is", "wrong")
        self.assertEqual(self.events()[1]["package"], "unknown")

    def test_the_skill_script_logs_through_the_same_command(self):
        script = ROOT / "skills" / "friction" / "scripts" / "log.py"
        proc = subprocess.run([sys.executable, str(script), "--session", "sess-2", "UI Kit Sheet has a body slot"],
                              capture_output=True, text=True, env=self.env, cwd=self.app, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.events()[0]["session"], self.events()[0]["package"]), ("sess-2", "@acme/ui-kit"))

    def test_plist_runs_the_daily_scan_in_the_background(self):
        plist = plistlib.loads(self.run_friction("plist").stdout.encode())
        self.assertEqual(plist["Label"], "com.mastack.friction-scan")
        self.assertEqual(plist["ProgramArguments"][-2:], ["scan", "--quiet"])
        self.assertEqual(plist["StartInterval"], 86400)
        self.assertEqual(plist["ProcessType"], "Background")
        self.assertTrue(plist["RunAtLoad"])


class ReportTests(FrictionCase):
    def _seed_journal(self):
        events = [
            friction_journal.event(package="@acme/ui-kit", kind="type-error", project="app", source="mastack-hook",
                                   ts="2026-11-24T10:00:00.000Z", component="CollapsibleTrigger", rule="TS2322",
                                   detail="TS2322: bad prop"),
            friction_journal.event(package="@acme/ui-kit", kind="type-error", project="app", source="mastack-hook",
                                   ts="2026-11-24T10:01:00.000Z", component="CollapsibleTrigger", rule="TS2322",
                                   detail="TS2322: bad prop 2"),
            friction_journal.event(package="@acme/ui-kit", kind="owner-correction", project="app", source="mastack-scan",
                                   ts="2026-11-20T09:00:00.000Z", component="ItemBody", detail="use ItemBody"),
        ]
        for i in range(5):
            events.append(friction_journal.event(package="mastack", kind="note", project="app", source="mastack-hook",
                                                 ts=f"2026-11-24T11:0{i}:00.000Z", component="sed",
                                                 rule="large-bash-output", detail="9000 chars: sed"))
        for i in range(3):
            events.append(friction_journal.event(package="mastack", kind="note", project="app", source="mastack-hook",
                                                 ts=f"2026-11-24T12:0{i}:00.000Z", component="git/diff",
                                                 rule="large-bash-output", detail="9500 chars: git diff"))
        friction_journal.append(events, {"FRICTION_JOURNAL": str(self.journal)})

    def test_report_separates_large_bash_output_noise_by_default(self):
        self._seed_journal()
        out = self.run_friction("report").stdout
        self.assertIn("friction report: 3 events (11 total, 8 tool noise excluded)", out)
        # Main ranking contains package friction and not large-bash-output rows.
        ranking_part, _, noise_part = out.partition("Tool noise")
        self.assertIn("CollapsibleTrigger", ranking_part)
        self.assertIn("ItemBody", ranking_part)
        self.assertNotIn("large-bash-output", ranking_part)
        self.assertIn("large-bash-output: 8 events (sed 5, git/diff 3)", noise_part)
        self.assertIn("--include-tool-noise", noise_part)

    def test_report_include_tool_noise_ranks_large_bash_output_inline(self):
        self._seed_journal()
        out = self.run_friction("report", "--include-tool-noise").stdout
        self.assertIn("friction report: 11 events", out)
        self.assertNotIn("Tool noise", out)
        self.assertIn("large-bash-output", out)
        # sed (5) outranks CollapsibleTrigger (2) when included inline.
        self.assertLess(out.index("sed"), out.index("CollapsibleTrigger"))

    def test_report_filters_by_package_since_limit_and_json(self):
        self._seed_journal()
        data = json.loads(self.run_friction("report", "--since", "2026-11-24", "--package", "@acme/ui-kit", "--json").stdout)
        self.assertEqual((data["total"], data["included"], data["excluded_tool_noise"]), (2, 2, 0))
        self.assertEqual(len(data["ranking"]), 1)
        self.assertEqual((data["ranking"][0]["component"], data["ranking"][0]["count"]), ("CollapsibleTrigger", 2))

        limited = json.loads(self.run_friction("report", "--limit", "1", "--json").stdout)
        self.assertEqual(len(limited["ranking"]), 1)
        self.assertEqual((limited["total_groups"], limited["truncated_groups"]), (2, 1))
        self.assertEqual(limited["excluded_tool_noise"], 8)
        self.assertEqual(limited["tool_noise"][0]["rule"], "large-bash-output")
        self.assertIn("... 1 more", self.run_friction("report", "--limit", "1").stdout)

    def test_report_validates_since_and_limit_and_tolerates_non_string_fields(self):
        self._seed_journal()
        bad_since = self.run_friction("report", "--since", "not-a-date", check=False)
        self.assertEqual(bad_since.returncode, 2)
        self.assertIn("invalid --since", bad_since.stderr)

        bad_limit = self.run_friction("report", "--limit", "0", check=False)
        self.assertEqual(bad_limit.returncode, 2)
        self.assertIn("--limit must be a positive integer", bad_limit.stderr)

        # Relative <N>d is accepted.
        rel = self.run_friction("report", "--since", "3650d", "--json")
        self.assertEqual(json.loads(rel.stdout)["total"], 11)

        # Malformed non-string fields in the journal must not crash report.
        with open(self.journal, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"v": 1, "ts": 12345, "package": ["bad"], "kind": "note",
                                     "component": 99, "rule": {"nested": True}}) + "\n")
        out = self.run_friction("report", "--json")
        data = json.loads(out.stdout)
        self.assertGreaterEqual(data["included"], 4)

    def test_report_handles_noise_only_journal(self):
        friction_journal.append([
            friction_journal.event(package="mastack", kind="note", project="app", source="mastack-hook",
                                   ts="2026-11-24T11:00:00.000Z", component="cat", rule="large-bash-output",
                                   detail="10000 chars: cat"),
        ], {"FRICTION_JOURNAL": str(self.journal)})
        out = self.run_friction("report").stdout
        self.assertIn("(no package friction events)", out)
        self.assertIn("large-bash-output: 1 events (cat 1)", out)

    def test_report_health_reports_ok_and_flags_missing_config_missing_types_and_stale_scan(self):
        from datetime import datetime, timedelta, timezone
        state_file = self.tmp / "state" / "mastack" / "friction-scan.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        fresh_ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        state_file.write_text(json.dumps({"last_scan": fresh_ts}))
        kit_repo = self.home / "ui-kit"
        (kit_repo / ".git").mkdir(parents=True)
        (self.config / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "packages": {"@acme/ui-kit": {"repo": str(kit_repo), "aliases": ["UI Kit"],
                                          "types": [str(self.tmp / "kit.d.ts")]}},
        }))

        # Healthy state
        ok_data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertEqual(ok_data["health"], {
            "ok": True,
            "warnings": [],
            "configured_packages": 1,
            "missing_types": [],
            "missing_repos": [],
            "unset_repos": [],
            "self_referential_packages": [],
            "unattributable_events": {},
            "last_scan": fresh_ts,
        })
        self.assertNotIn("Health warnings:", self.run_friction("report").stdout)

        # Malformed friction.json names `--force` rather than claiming empty config.
        (self.config / "friction.json").write_text("{bad json")
        malformed_data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertFalse(malformed_data["health"]["ok"])
        self.assertTrue(any("malformed" in w and "--force" in w for w in malformed_data["health"]["warnings"]))

        # Missing `repo`, missing .d.ts, and stale (>7d) last_scan
        missing_dts = str(self.tmp / "gone.d.ts")
        stale_ts = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        state_file.write_text(json.dumps({"last_scan": stale_ts}))
        (self.config / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "packages": {"@acme/ui-kit": {"types": [missing_dts]}},
        }))
        bad_data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertFalse(bad_data["health"]["ok"])
        self.assertEqual(bad_data["health"]["missing_types"], [missing_dts])
        self.assertEqual(bad_data["health"]["unset_repos"], ["@acme/ui-kit"])
        self.assertEqual(bad_data["health"]["last_scan"], stale_ts)
        self.assertEqual(len(bad_data["health"]["warnings"]), 3)
        text_out = self.run_friction("report").stdout
        self.assertIn("Health warnings:", text_out)
        self.assertIn("missing", text_out.lower())
        self.assertIn("stale", text_out.lower())
        self.assertIn("no `repo` key", text_out)

        # Missing friction.json and missing last_scan
        (self.config / "friction.json").unlink()
        state_file.unlink()
        empty_data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertFalse(empty_data["health"]["ok"])
        self.assertEqual(empty_data["health"]["configured_packages"], 0)
        self.assertIsNone(empty_data["health"]["last_scan"])
        self.assertGreaterEqual(len(empty_data["health"]["warnings"]), 2)

    def test_scan_quiet_suppresses_empty_summary_and_accepts_short_flag(self):
        claude = self.tmp / "claude"
        (claude / "app").mkdir(parents=True)
        self.write_config({"sources": {
            "claude": str(claude),
            "codex": str(self.tmp / "codex"),
            "t3": str(self.tmp / "t3"),
        }})
        session = claude / "app" / "s-quiet.jsonl"
        session.write_text(json.dumps({
            "type": "user",
            "timestamp": "2026-04-16T09:00:00Z",
            "cwd": str(self.app),
            "message": {"role": "user", "content": "Keep the default sort order stable."},
        }) + "\n")
        res = self.run_friction("scan", "--quiet")
        self.assertEqual(res.stdout, "")
        turns_path = self.tmp / "hook-state" / "owner-turns.jsonl"
        self.assertTrue(turns_path.is_file())
        self.assertIn("Keep the default sort order stable.", turns_path.read_text())

        res_short = self.run_friction("scan", "-q")
        self.assertEqual(res_short.stdout, "")


class DeletedWorktreeOwnRepoTests(FrictionCase):
    def setUp(self):
        super().setUp()
        self.gk_repo = self.home / "grid-kit"
        (self.gk_repo / ".git").mkdir(parents=True)
        self.uk_repo = self.home / "ui-kit"
        (self.uk_repo / ".git").mkdir(parents=True)
        self.cfg = {
            "scopes": ["@acme/"],
            "packages": {
                "@acme/grid-kit": {"repo": str(self.gk_repo), "aliases": ["Grid Kit"]},
                "@acme/ui-kit": {"repo": str(self.uk_repo), "aliases": ["UI Kit"]},
            },
        }
        self.gk_ts = "src/cells.tsx:10:5 - error TS2305: Module '\"@acme/grid-kit/cells\"' has no exported member 'CellA'.\n"
        self.uk_ts = "src/btn.tsx:4:2 - error TS2305: Module '\"@acme/ui-kit\"' has no exported member 'OldBtn'.\n"

    def test_deleted_lane_worktrees_are_classified_as_own_repo(self):
        deleted_gk_paths = [
            self.home / "gk-42-bar.scratch",
            self.home / "gk1b-layout-checkout-12345",
            self.home / "gk209-overflow-checkout-3052",
            self.gk_repo / ".claude" / "worktrees" / "lane-42",
            self.home / "shared" / ".claude" / "worktrees" / "gk-45-fix",
            self.home / "grid-kit-hotfix.scratch",
            self.home / ".t3" / "worktrees" / "grid-kit" / "lane-9",
        ]
        for path in deleted_gk_paths:
            with self.subTest(path=str(path)):
                self.assertEqual(
                    friction_journal.type_errors(self.gk_ts, path, self.cfg, source="test"),
                    [],
                    f"expected own-repo exclusion for deleted worktree {path}",
                )
        deleted_uk_paths = [
            self.home / "uk-12-foo.scratch",
            self.home / "shared" / ".claude" / "worktrees" / "uk-99-lint",
        ]
        for path in deleted_uk_paths:
            with self.subTest(path=str(path)):
                self.assertEqual(
                    friction_journal.type_errors(self.uk_ts, path, self.cfg, source="test"),
                    [],
                )

    def test_deleted_worktree_of_one_package_still_logs_consumer_friction_for_another_package(self):
        # A deleted grid-kit lane worktree consuming @acme/ui-kit IS consumer friction for ui-kit.
        gk_wt = self.home / "gk-42-bar.scratch"
        found = friction_journal.type_errors(self.uk_ts, gk_wt, self.cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["package"], "@acme/ui-kit")
        self.assertEqual(found[0]["project"], "grid-kit")

    def test_live_unrelated_consumer_repo_with_similar_prefix_is_not_excluded(self):
        consumer = self.home / "grid-kit-docs"
        (consumer / ".git").mkdir(parents=True)
        found = friction_journal.type_errors(self.gk_ts, consumer, self.cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["project"], "grid-kit-docs")

    def test_deleted_worktree_excluded_even_when_repo_key_is_unset(self):
        cfg_no_repo = {"scopes": ["@acme/"], "packages": {"@acme/grid-kit": {"aliases": ["Grid Kit"]}}}
        gk_wt = self.home / "gk-42-bar.scratch"
        self.assertEqual(friction_journal.type_errors(self.gk_ts, gk_wt, cfg_no_repo, source="test"), [])

    def test_resolved_separate_repo_in_t3_worktree_is_never_overridden(self):
        other_repo = self.home / "other-app"
        (other_repo / ".git" / "worktrees" / "gk-42-migration").mkdir(parents=True)
        t3_live = self.home / ".t3" / "worktrees" / "other-app" / "gk-42-migration"
        t3_live.mkdir(parents=True)
        (t3_live / ".git").write_text(f"gitdir: {other_repo / '.git' / 'worktrees' / 'gk-42-migration'}\n")
        found_live = friction_journal.type_errors(self.gk_ts, t3_live, self.cfg, source="test")
        self.assertEqual(len(found_live), 1)
        self.assertEqual(found_live[0]["project"], "other-app")

        # Even if deleted, .t3/worktrees/other-app/<leaf> names `other-app`, not `grid-kit`.
        t3_deleted = self.home / ".t3" / "worktrees" / "other-app" / "gk-99-upgrade"
        found_del = friction_journal.type_errors(self.gk_ts, t3_deleted, self.cfg, source="test")
        self.assertEqual(len(found_del), 1)
        self.assertEqual(found_del[0]["project"], "gk-99-upgrade")

    def test_consumer_migration_worktree_is_not_excluded(self):
        consumer = self.home / "consumer-app"
        (consumer / ".git").mkdir(parents=True)
        deleted_migration = consumer / ".claude" / "worktrees" / "uk-12-migration"
        found = friction_journal.type_errors(self.uk_ts, deleted_migration, self.cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["project"], "consumer-app")

    def test_ancestor_directory_name_collision_is_not_excluded(self):
        nested = self.home / "gk-42-workspace" / "other-app"
        found = friction_journal.type_errors(self.gk_ts, nested, self.cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["project"], "other-app")

    def test_existing_non_git_directory_is_not_treated_as_deleted_worktree(self):
        existing_dir = self.home / "gk-42-notes"
        existing_dir.mkdir(parents=True)
        found = friction_journal.type_errors(self.gk_ts, existing_dir, self.cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["project"], "gk-42-notes")

    def test_ambiguous_prefix_shared_by_two_repos_does_not_match(self):
        graph_repo = self.home / "graph-kit"
        (graph_repo / ".git").mkdir(parents=True)
        ambig_cfg = {
            "scopes": ["@acme/"],
            "packages": {
                "@acme/grid-kit": {"repo": str(self.gk_repo), "aliases": ["Grid Kit"]},
                "@acme/graph-kit": {"repo": str(graph_repo), "aliases": ["Graph Kit"]},
            },
        }
        ambig_wt = self.home / "gk-42-bar.scratch"
        found = friction_journal.type_errors(self.gk_ts, ambig_wt, ambig_cfg, source="test")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["project"], "gk-42-bar.scratch")


class HealthAndPurgeTests(FrictionCase):
    def setUp(self):
        super().setUp()
        from datetime import datetime, timezone
        self.gk_repo = self.home / "grid-kit"
        (self.gk_repo / ".git").mkdir(parents=True)
        self.uk_repo = self.home / "ui-kit"
        (self.uk_repo / ".git").mkdir(parents=True)
        state_file = self.tmp / "state" / "mastack" / "friction-scan.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        self.fresh_ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        state_file.write_text(json.dumps({"last_scan": self.fresh_ts}))

    def test_health_warns_on_unset_repo_and_100_percent_self_referential_events(self):
        # 1. Missing `repo` key triggers actionable warning in `friction health`.
        (self.config / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "packages": {"@acme/grid-kit": {"aliases": ["Grid Kit"]}},
        }))
        res = self.run_friction("health", "--json")
        health = json.loads(res.stdout)
        self.assertFalse(health["ok"])
        self.assertEqual(health["unset_repos"], ["@acme/grid-kit"])
        self.assertTrue(any("no `repo` key" in w and "@acme/grid-kit" in w for w in health["warnings"]))
        text_out = self.run_friction("health").stdout
        self.assertIn("friction health:", text_out)
        self.assertIn("no `repo` key", text_out)

        # 2. Setting `repo` clears `unset_repos`; 100% attributable self-referential events triggers warning
        #    even when `project="unknown"` events are also present.
        (self.config / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "packages": {"@acme/grid-kit": {"repo": str(self.gk_repo), "aliases": ["Grid Kit"]}},
        }))
        friction_journal.append([
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="gk-42-bar.scratch", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="stale 1"),
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="grid-kit", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="stale 2"),
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="unknown", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="unknown proj"),
        ], {"FRICTION_JOURNAL": str(self.journal)})
        health2 = json.loads(self.run_friction("health", "--json").stdout)
        self.assertFalse(health2["ok"])
        self.assertEqual(health2["unset_repos"], [])
        self.assertEqual(health2["self_referential_packages"], ["@acme/grid-kit"])
        self.assertEqual(health2["unattributable_events"], {"@acme/grid-kit": 1})
        self.assertTrue(any("100% of attributable events for @acme/grid-kit" in w for w in health2["warnings"]))

        # 3. Adding a real consumer event clears the 100% self-referential warning.
        friction_journal.append([
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="consumer-app", source="mastack-hook",
                                   ts=self.fresh_ts, rule="TS2305", detail="real consumer"),
        ], {"FRICTION_JOURNAL": str(self.journal)})
        health3 = json.loads(self.run_friction("health", "--json").stdout)
        self.assertTrue(health3["ok"])
        self.assertEqual(health3["self_referential_packages"], [])

    def test_purge_removes_self_referential_events_preserves_similar_prefix_and_backs_up(self):
        (self.config / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "packages": {
                "@acme/grid-kit": {"repo": str(self.gk_repo), "aliases": ["Grid Kit"]},
                "@acme/ui-kit": {"repo": str(self.uk_repo), "aliases": ["UI Kit"]},
            },
        }))
        friction_journal.append([
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="gk-42-bar.scratch", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="stale scratch"),
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="gk1b-layout-checkout-12345", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="stale checkout"),
            friction_journal.event(package="@acme/grid-kit", kind="type-error",
                                   project="unknown", source="mastack-scan",
                                   ts=self.fresh_ts, rule="TS2305", detail="unknown proj"),
            friction_journal.event(package="@acme/ui-kit", kind="type-error",
                                   project="ui-kit-docs", source="mastack-hook",
                                   ts=self.fresh_ts, rule="TS2305", detail="live docs consumer"),
            friction_journal.event(package="@acme/ui-kit", kind="type-error",
                                   project="uk-dashboard", source="mastack-hook",
                                   ts=self.fresh_ts, rule="TS2305", detail="live dashboard consumer"),
            friction_journal.event(package="mastack", kind="note",
                                   project="unknown", source="mastack-hook",
                                   ts=self.fresh_ts, component="git/diff", rule="large-bash-output",
                                   detail="10000 chars: git diff"),
        ], {"FRICTION_JOURNAL": str(self.journal)})
        # Append a non-UTF-8 raw line to prove purge preserves kept bytes verbatim.
        raw_non_utf8 = b"corrupt-\xff\xfe-line\n"
        with open(self.journal, "ab") as handle:
            handle.write(raw_non_utf8)
        original_bytes = self.journal.read_bytes()

        # Dry run reports removal without touching the journal or creating a backup.
        dry = self.run_friction("purge", "--dry-run").stdout
        self.assertIn("would remove 2 event(s)", dry)
        self.assertEqual(self.journal.read_bytes(), original_bytes)
        self.assertEqual(list(self.journal.parent.glob(f"{self.journal.name}.bak-*")), [])

        # Default purge removes only provably self-referential events, keeps similar-prefix consumers
        # and raw non-UTF-8 bytes, and writes a 0o600 backup first.
        out = self.run_friction("purge").stdout
        self.assertIn("removed 2 event(s), kept 5", out)
        self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)
        backups = list(self.journal.parent.glob(f"{self.journal.name}.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(backups[0].read_bytes(), original_bytes)
        self.assertIn(raw_non_utf8, self.journal.read_bytes())

        def valid_events() -> list[dict]:
            out_events = []
            for raw_line in self.journal.read_bytes().split(b"\n"):
                if not raw_line:
                    continue
                try:
                    out_events.append(json.loads(raw_line.decode("utf-8")))
                except (UnicodeDecodeError, ValueError):
                    continue
            return out_events

        kept = valid_events()
        self.assertEqual([(e["package"], e["project"]) for e in kept], [
            ("@acme/grid-kit", "unknown"),
            ("@acme/ui-kit", "ui-kit-docs"),
            ("@acme/ui-kit", "uk-dashboard"),
            ("mastack", "unknown"),
        ])

        # --include-unknown also purges `project="unknown"` events for configured packages, keeping tool noise.
        out2 = self.run_friction("purge", "--include-unknown").stdout
        self.assertIn("removed 1 event(s), kept 4", out2)
        self.assertEqual([(e["package"], e["project"]) for e in valid_events()], [
            ("@acme/ui-kit", "ui-kit-docs"),
            ("@acme/ui-kit", "uk-dashboard"),
            ("mastack", "unknown"),
        ])


LINT_RATCHET_OUTPUT = """
UI Kit lint findings beyond lint-baseline.json:

src/panel.tsx  ui-kit/no-non-passive-scroll-touch
  src/panel.tsx:12:5  ui-kit/no-non-passive-scroll-touch
    Avoid non-passive scroll/touch listeners.
    Use { passive: true }.

src/button.tsx  shadcn/no-raw-button (1 accepted in the baseline, 2 found; the new one is among these)
  src/button.tsx:8:3  shadcn/no-raw-button
    Use Button from @acme/ui-kit instead of raw <button>.

src/suppress.tsx  *
  src/suppress.tsx:1:1  *
    Inline suppression of every rule. Fix the finding, or record the exception with its reason in the lint baseline.

Fix them using the props or components each message names. An exception the owner agrees to goes into the baseline with its reason; inline suppressions count as findings too.
lint-baseline.json: src/legacy.tsx ui-kit/no-descendant-has has no reason.
ui-kit-lint: 3 new, 10 accepted by the baseline.
"""

LINT_BASELINE_DIFF_RAISE = """diff --git a/lint-baseline.json b/lint-baseline.json
index 1111111..2222222 100644
--- a/lint-baseline.json
+++ b/lint-baseline.json
@@ -2,8 +2,14 @@
   "findings": {
     "src/panel.tsx": {
       "ui-kit/no-non-passive-scroll-touch": {
-        "count": 1,
+        "count": 2,
         "reason": "still needed"
       }
+    },
+    "src/new.css": {
+      "ui-kit/no-descendant-has": {
+        "count": 1,
+        "reason": "temporary migration"
+      }
     }
   }
"""

LINT_BASELINE_DIFF_PRUNE = """diff --git a/lint-baseline.json b/lint-baseline.json
--- a/lint-baseline.json
+++ b/lint-baseline.json
@@ -2,7 +2,7 @@
   "findings": {
     "src/panel.tsx": {
       "ui-kit/no-non-passive-scroll-touch": {
-        "count": 2,
+        "count": 1,
         "reason": "pruned"
       }
     }
"""


class LintFindingTests(FrictionCase):
    def setUp(self):
        super().setUp()
        self.kit_repo = self.home / "ui-kit"
        (self.kit_repo / ".git").mkdir(parents=True)
        self.write_config({
            "scopes": ["@acme/"],
            "packages": {
                "@acme/ui-kit": {
                    "repo": str(self.kit_repo),
                    "aliases": ["UI Kit"],
                    "types": [str(self.tmp / "kit.d.ts")],
                }
            },
        })

    def test_parses_ratchet_findings_and_unexplained_baseline_entries(self):
        found = friction_journal.lint_findings(LINT_RATCHET_OUTPUT, self.app, self.config_data(),
                                               session="s-lint", source="test")
        self.assertEqual([(e["kind"], e["package"], e["rule"], e["file"]) for e in found], [
            ("lint-finding", "@acme/ui-kit", "ui-kit/no-non-passive-scroll-touch", "src/panel.tsx"),
            ("lint-finding", "@acme/ui-kit", "shadcn/no-raw-button", "src/button.tsx"),
            ("lint-finding", "@acme/ui-kit", "*", "src/suppress.tsx"),
            ("lint-finding", "@acme/ui-kit", "ui-kit/no-descendant-has", "src/legacy.tsx"),
        ])
        self.assertIn("Avoid non-passive scroll/touch listeners.", found[0]["detail"])
        self.assertEqual(found[0]["project"], "app")
        self.assertEqual(list(found[0]), SCHEMA_FIELDS)

    def test_parses_lint_baseline_count_increases_and_ignores_prunes(self):
        raised = friction_journal.lint_findings(LINT_BASELINE_DIFF_RAISE, self.app, self.config_data(),
                                                session="s-diff", source="test")
        self.assertEqual([(e["rule"], e["file"]) for e in raised], [
            ("ui-kit/no-non-passive-scroll-touch", "src/panel.tsx"),
            ("ui-kit/no-descendant-has", "src/new.css"),
        ])
        self.assertIn("1 -> 2", raised[0]["detail"])
        self.assertIn("added ui-kit/no-descendant-has (count 1)", raised[1]["detail"])

        pruned = friction_journal.lint_findings(LINT_BASELINE_DIFF_PRUNE, self.app, self.config_data(),
                                                session="s-prune", source="test")
        self.assertEqual(pruned, [])

    def test_negative_fixtures_zero_new_unrelated_linter_and_own_repo_worktree(self):
        # 0 new findings
        self.assertEqual(
            friction_journal.lint_findings("ui-kit-lint: 0 new, 10 accepted by the baseline.\n",
                                           self.app, self.config_data(), source="test"),
            [],
        )
        # Unrelated linter rule outside any configured package banner
        unrelated = "  src/app.ts:4:1  eslint/no-unused-vars\n    'x' is defined but never used.\n"
        self.assertEqual(
            friction_journal.lint_findings(unrelated, self.app, self.config_data(), source="test"),
            [],
        )
        # Own repo and deleted own-repo worktree are excluded
        self.assertEqual(
            friction_journal.lint_findings(LINT_RATCHET_OUTPUT, self.kit_repo, self.config_data(), source="test"),
            [],
        )
        deleted_wt = self.home / "uk-42-lint-audit.scratch"
        self.assertEqual(
            friction_journal.lint_findings(LINT_RATCHET_OUTPUT, deleted_wt, self.config_data(), source="test"),
            [],
        )

    def test_hook_and_scanner_capture_and_deduplicate_lint_findings(self):
        payload = {
            "hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "sess-lint",
            "cwd": str(self.app), "tool_input": {"command": "bun run lint"},
            "tool_response": {"stdout": LINT_RATCHET_OUTPUT, "stderr": ""},
        }
        done = subprocess.run([sys.executable, str(HOOKS / "friction_hook.py")],
                              input=json.dumps(payload), capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        hook_events = self.events()
        self.assertEqual(len(hook_events), 4)
        self.assertEqual({e["kind"] for e in hook_events}, {"lint-finding"})

        # Scanning a Claude transcript for the same session deduplicates against the hook events.
        claude = self.tmp / "claude"
        (claude / "app").mkdir(parents=True)
        cfg = self.config_data()
        cfg["sources"] = {"claude": str(claude), "codex": str(self.tmp / "codex"), "t3": str(self.tmp / "t3")}
        (self.config / "friction.json").write_text(json.dumps(cfg))
        (claude / "app" / "sess-lint.jsonl").write_text(json.dumps({
            "type": "user", "timestamp": "2026-12-08T10:00:00Z", "cwd": str(self.app),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": LINT_RATCHET_OUTPUT}]},
        }) + "\n")
        self.run_friction("scan", "--quiet")
        self.assertEqual(len(self.events()), 4, "scanner deduplicates lint findings already logged by hook")

        # A fresh session's transcript records the lint findings via `mastack-scan`.
        (claude / "app" / "sess-lint-2.jsonl").write_text(json.dumps({
            "type": "user", "timestamp": "2026-12-08T10:05:00Z", "cwd": str(self.app),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": LINT_BASELINE_DIFF_RAISE}]},
        }) + "\n")
        self.run_friction("scan", "--quiet")
        scan_events = [e for e in self.events() if e["session"] == "sess-lint-2"]
        self.assertEqual(len(scan_events), 2)
        self.assertEqual({e["source"] for e in scan_events}, {"mastack-scan"})
        self.assertEqual({e["kind"] for e in scan_events}, {"lint-finding"})

    def test_multi_hunk_baseline_diff_resets_file_and_supports_star_and_custom_lint_prefixes(self):
        multi_hunk = """diff --git a/lint-baseline.json b/lint-baseline.json
--- a/lint-baseline.json
+++ b/lint-baseline.json
@@ -2,6 +2,6 @@
   "findings": {
     "src/first.tsx": {
       "*": {
-        "count": 1,
+        "count": 2,
         "reason": "still needed"
       }
@@ -40,6 +40,6 @@
       "ui-kit/no-descendant-has": {
-        "count": 1,
+        "count": 3,
         "reason": "orphaned hunk without file key"
       }
@@ -80,6 +80,10 @@
     "src/third.tsx": {
+      "alt-prefix/no-raw-input": {
+        "count": 1,
+        "reason": "migration"
+      }
     }
"""
        cfg = self.config_data()
        cfg["packages"]["@acme/ui-kit"]["lint_prefixes"] = ["alt-prefix"]
        found = friction_journal.lint_findings(multi_hunk, self.app, cfg, session="s-multi", source="test")
        self.assertEqual([(e["package"], e["rule"], e["file"]) for e in found], [
            ("@acme/ui-kit", "*", "src/first.tsx"),
            ("@acme/ui-kit", "alt-prefix/no-raw-input", "src/third.tsx"),
        ])

        # Unexplained `*` baseline entry also parses.
        unexplained_star = "lint-baseline.json: src/legacy.tsx * has no reason.\n"
        found_star = friction_journal.lint_findings(unexplained_star, self.app, cfg, source="test")
        self.assertEqual([(e["package"], e["rule"], e["file"]) for e in found_star], [
            ("@acme/ui-kit", "*", "src/legacy.tsx"),
        ])

    def test_lint_parentheses_in_paths_and_sequential_multi_package_banners(self):
        grid_repo = self.home / "grid-kit"
        (grid_repo / ".git").mkdir(parents=True)
        cfg = {
            "scopes": ["@acme/"],
            "packages": {
                "@acme/ui-kit": {"repo": str(self.kit_repo), "aliases": ["UI Kit"]},
                "@acme/grid-kit": {"repo": str(grid_repo), "aliases": ["Grid Kit"]},
            },
        }
        multi_banner = """
UI Kit lint findings beyond lint-baseline.json:

src/app/(auth)/page.tsx  shadcn/no-raw-button
  src/app/(auth)/page.tsx:8:3  shadcn/no-raw-button
    Use Button from @acme/ui-kit.

Fix them using the props or components each message names.
lint-baseline.json: src/app/(auth)/page.tsx * has no reason.
ui-kit-lint: 1 new, 2 accepted by the baseline.

Grid Kit lint findings beyond lint-baseline.json:

src/app/(dashboard)/table.tsx  shadcn/no-raw-table
  src/app/(dashboard)/table.tsx:14:5  shadcn/no-raw-table
    Use Grid from @acme/grid-kit.

Fix them using the props or components each message names.
lint-baseline.json: src/app/(dashboard)/table.tsx * has no reason.
grid-kit-lint: 1 new, 0 accepted by the baseline.
"""
        found = friction_journal.lint_findings(multi_banner, self.app, cfg, session="s-banners", source="test")
        self.assertEqual([(e["package"], e["rule"], e["file"]) for e in found], [
            ("@acme/ui-kit", "shadcn/no-raw-button", "src/app/(auth)/page.tsx"),
            ("@acme/grid-kit", "shadcn/no-raw-table", "src/app/(dashboard)/table.tsx"),
            ("@acme/ui-kit", "*", "src/app/(auth)/page.tsx"),
            ("@acme/grid-kit", "*", "src/app/(dashboard)/table.tsx"),
        ])


if __name__ == "__main__":
    unittest.main()
