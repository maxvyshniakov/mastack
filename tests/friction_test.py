#!/usr/bin/env python3
"""The friction journal, the transcript scanner, the report and the owner-turns search.

Everything runs in a scratch HOME, config, journal and transcript tree; nothing reads the real ones.
"""
from __future__ import annotations

import json
import os
import pathlib
import plistlib
import runpy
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

# Every event has exactly these fields, in this order.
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

    def turns(self) -> list[dict]:
        return [json.loads(line) for line in (self.tmp / "hook-state" / "owner-turns.jsonl").read_text().splitlines()]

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

    def test_events_carry_exactly_the_schema_fields_in_a_private_file(self):
        good = friction_journal.event(package="@acme/ui-kit", kind="type-error", project="app", source="test")
        self.assertEqual(list(good), SCHEMA_FIELDS)
        half = {**good, "detail": "half a pair \ud83d"}
        self.assertEqual(friction_journal.append([good, half], {"FRICTION_JOURNAL": str(self.journal)}), 2)
        self.assertEqual(self.events(), [good, half], "a lone surrogate from a transcript survives as an escape")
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

    def test_a_deleted_worktree_is_still_named_after_its_repository(self):
        for gone, name in ((".local/state/mastack/worktrees/app/fix-button", "app"),
                           (".local/state/mastack/worktrees/app/fix-button/src/ui", "app"),
                           (".t3/worktrees/app/t3-1a2b-3c4d", "app"),
                           (".t3/worktrees/workspace/t3-1a2b-3c4d/app", "app")):  # a bundle of several repositories
            self.assertEqual(friction_journal.project_name(self.home / gone), name, gone)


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

    def test_detectors_read_a_terminals_line_ends_and_colours(self):
        def rows(found: list[dict]) -> list[tuple]:
            return [(e["file"], e["rule"], e["detail"], e["fingerprint"]) for e in found]

        lint = "  src/a.tsx:3:7  ui-kit/no-restyle\n    Use its size prop.\n"
        for detect, text in ((friction_journal.type_errors, TSC_OUTPUT), (friction_journal.lint_findings, lint)):
            expected = rows(detect(text, self.app, self.config_data(), source="test"))
            self.assertTrue(expected)
            for ending in ("\r\n", "\x1b[0m\r\n", "\r\x1b[0m\n"):
                with self.subTest(detect=detect.__name__, ending=ending):
                    self.assertEqual(rows(detect(text.replace("\n", ending), self.app, self.config_data(), source="test")), expected)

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
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, wt, cfg_explicit, source="test"), [])
        # Also excluded for pruned T3 worktrees (`.../.t3/worktrees/<repo.name>/<id>`) once deleted.
        pruned_t3_wt = self.home / ".t3" / "worktrees" / "ui-kit-repo" / "t3-gone"
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, pruned_t3_wt, cfg_explicit, source="test"), [])
        # And for mastack's own worktree path (`.../mastack/worktrees/<repo.name>/<name>`), under any branch name.
        pruned_state_wt = self.home / ".local/state/mastack/worktrees/ui-kit-repo/fix-button"
        self.assertEqual(friction_journal.type_errors(TSC_OUTPUT, pruned_state_wt, cfg_explicit, source="test"), [])
        other_state_wt = self.home / ".local/state/mastack/worktrees/shop/fix-button"
        self.assertTrue(friction_journal.type_errors(TSC_OUTPUT, other_state_wt, cfg_explicit, source="test"))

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
        turns = self.turns()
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

    def test_scan_without_friction_json_warns_and_still_indexes_owner_turns(self):
        default_claude = self.home / ".claude" / "projects" / "-home-app"
        default_claude.mkdir(parents=True)
        (default_claude / "s-nocfg.jsonl").write_text("\n".join([
            claude_line("user", "Please run the diff", cwd=str(self.app)),
            claude_line("user", [{"type": "tool_result", "tool_use_id": "bash-1", "content": TSC_OUTPUT}], cwd=str(self.app)),
        ]) + "\n")
        (self.config / "friction.json").unlink()

        proc = self.run_friction("scan")
        self.assertIn("warning: no packages", proc.stderr)
        self.assertEqual(self.events(), [])
        self.assertEqual([t["text"] for t in self.turns()], ["Please run the diff"])

    def test_scan_since_is_checked_before_anything_is_read(self):
        before = sorted(p.name for p in (self.tmp / "hook-state").glob("*"))
        proc = self.run_friction("scan", "--since", "yesterday", check=False)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual(sorted(p.name for p in (self.tmp / "hook-state").glob("*")), before, "no offsets are saved")
        self.run_friction("scan", "--since", "36500d")
        self.assertTrue((self.tmp / "hook-state" / "owner-turns.jsonl").is_file())
        self.assertEqual((self.tmp / "hook-state" / "owner-turns.jsonl").stat().st_mode & 0o777, 0o600)

    def test_scan_resumes_from_a_state_file_of_the_previous_version(self):
        transcript = self.claude / "-home-app" / "s1.jsonl"
        state = self.tmp / "state" / "mastack" / "friction-scan.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"vendored": {}, "last_scan": "2026-12-01T00:00:00.000Z", "files": {
            str(transcript): {"offset": transcript.stat().st_size,
                              "context": {"session": "s1", "pending_bash": {"t9": "bunx tsc"}}}}}))
        with open(transcript, "a") as handle:
            handle.write(claude_line("user", "Only this line is new", cwd=str(self.app)) + "\n")
        self.run_friction("scan", "--quiet")
        self.assertEqual([t["text"] for t in self.turns() if t["session"] == "s1"], ["Only this line is new"])
        self.assertEqual(self.events(), [], "type errors before the offset are not read again")
        self.assertGreater(json.loads(state.read_text())["last_scan"], "2026-12-02")

    def test_only_a_bash_result_counts_in_a_claude_transcript(self):
        def error(name: str) -> str:
            return f"src/a.ts(1,1): error TS2305: Module '\"@acme/ui-kit\"' has no exported member '{name}'."

        path, app = self.claude / "-home-app" / "s3.jsonl", str(self.app)
        calls = [{"type": "tool_use", "id": "read-1", "name": "Read", "input": {"file_path": f"{app}/notes.md"}},
                 {"type": "tool_use", "id": "bash-1", "name": "Bash", "input": {"command": "bunx tsc"}}]
        path.write_text(claude_line("assistant", calls, cwd=app) + "\n")
        self.run_friction("scan")
        with open(path, "a") as handle:  # the results come in a later scan
            handle.write(claude_line("user", [
                {"type": "tool_result", "tool_use_id": "read-1", "content": error("Quoted")},
                {"type": "tool_result", "tool_use_id": "bash-1", "content": error("Real")},
                {"type": "tool_result", "content": error("Nobody")}], cwd=app) + "\n")
        self.run_friction("scan")
        self.assertEqual([e["component"] for e in self.events() if e["session"] == "s3"], ["Real"])

    def test_agent_messages_are_not_owner_turns_in_any_transcript_format(self):
        marked = "[T3 Code: the agent in T3 thread \"ab-1\" sent this message, not the user.]\n\nReview the diff"
        (self.claude / "-home-app" / "s2.jsonl").write_text(claude_line("user", marked, cwd=str(self.app)) + "\n")
        with open(self.codex / "2026" / "11" / "10" / "rollout-cx-1.jsonl", "a") as handle:
            handle.write(json.dumps({"timestamp": "2026-11-10T11:01:00Z", "type": "response_item", "payload": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": marked}]}}) + "\n")
        self.run_friction("scan")
        texts = [t["text"] for t in self.turns()]
        self.assertTrue(texts)
        self.assertEqual([t for t in texts if "Review the diff" in t], [])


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
    def test_removed_commands_are_refused(self):
        for command in ("vendor", "log", "purge", "health"):
            with self.subTest(command=command):
                self.assertEqual(self.run_friction(command, check=False).returncode, 2)

    def test_plist_runs_the_daily_scan_in_the_background(self):
        plist = plistlib.loads(self.run_friction("plist").stdout.encode())
        self.assertEqual(plist["Label"], "com.mastack.friction-scan")
        self.assertEqual(plist["ProgramArguments"][-2:], ["scan", "--quiet"])
        self.assertEqual(plist["StartInterval"], 86400)
        self.assertEqual(plist["ProcessType"], "Background")
        self.assertTrue(plist["RunAtLoad"])


class ReportTests(FrictionCase):
    def _seed_journal(self):
        """Three events that count among kinds only older versions and other tools wrote."""
        def line(kind, ts, package="@acme/ui-kit", **fields):
            return friction_journal.event(package=package, kind=kind, project="app", source="test", ts=ts, **fields)
        friction_journal.append([
            line("type-error", "2026-11-24T10:00:00.000Z", component="CollapsibleTrigger", rule="TS2322"),
            line("type-error", "2026-11-24T10:01:00.000Z", component="CollapsibleTrigger", rule="TS2322"),
            line("lint-finding", "2026-11-20T09:00:00.000Z", rule="ui-kit/no-raw-button"),
            line("note", "2026-11-24T11:00:00.000Z", package="mastack", component="sed", rule="large-bash-output"),
            line("owner-correction", "2026-11-24T11:00:00.000Z", component="ItemBody"),
            line("misuse", "2026-11-24T11:00:00.000Z"),
            line("vendored-patch", "2026-11-24T11:00:00.000Z"),
            line("review-finding", "2026-11-24T11:00:00.000Z"),
        ], {"FRICTION_JOURNAL": str(self.journal)})
        with open(self.journal, "ab") as handle:
            handle.write(b'corrupt-\xff\xfe-line\n[1, 2]\n{"v": 2, "kind": "type-error"}\n{"v": 1, "kind": ["odd"]}\n')

    def test_report_ranks_both_kinds_and_ignores_the_rest_of_an_old_journal(self):
        self._seed_journal()
        data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertEqual((data["total"], data["total_groups"], data["truncated_groups"]), (3, 2, 0))
        self.assertEqual(data["ranking"], [
            {"count": 2, "package": "@acme/ui-kit", "kind": "type-error", "component": "CollapsibleTrigger", "rule": "TS2322"},
            {"count": 1, "package": "@acme/ui-kit", "kind": "lint-finding", "component": "-", "rule": "ui-kit/no-raw-button"},
        ])
        out = self.run_friction("report").stdout
        self.assertIn("friction report: 3 events", out)
        self.assertIn("ui-kit/no-raw-button", out)
        self.assertNotIn("large-bash-output", out)

    def test_report_filters_by_package_since_limit_and_json(self):
        self._seed_journal()
        data = json.loads(self.run_friction("report", "--since", "2026-11-24", "--package", "@acme/ui-kit", "--json").stdout)
        self.assertEqual(data["total"], 2)
        self.assertEqual([(r["component"], r["count"]) for r in data["ranking"]], [("CollapsibleTrigger", 2)])
        self.assertEqual(json.loads(self.run_friction("report", "--package", "@acme/other", "--json").stdout)["total"], 0)

        limited = json.loads(self.run_friction("report", "--limit", "1", "--json").stdout)
        self.assertEqual(len(limited["ranking"]), 1)
        self.assertEqual((limited["total_groups"], limited["truncated_groups"]), (2, 1))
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
        self.assertEqual(json.loads(rel.stdout)["total"], 3)

        # Malformed non-string fields in the journal must not crash report.
        with open(self.journal, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"v": 1, "ts": 12345, "package": ["bad"], "kind": "type-error",
                                     "component": 99, "rule": {"nested": True}}) + "\n")
        self.assertEqual(json.loads(self.run_friction("report", "--json").stdout)["total"], 4)

    def test_report_health_reports_ok_and_flags_missing_config_missing_types_and_stale_scan(self):
        from datetime import datetime, timedelta, timezone
        state_file = self.tmp / "state" / "mastack" / "friction-scan.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        fresh_ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        state_file.write_text(json.dumps({"last_scan": fresh_ts}))
        kit_repo = self.home / "ui-kit"
        (kit_repo / ".git").mkdir(parents=True)
        self._seed_journal()
        turns_file = self.tmp / "hook-state" / "owner-turns.jsonl"
        turns_file.parent.mkdir(exist_ok=True)
        turns_file.write_text(json.dumps({"ts": fresh_ts, "project": "app", "session": "s", "text": "ok"}) + "\n")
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
            "missing_sources": [],
            "last_scan": fresh_ts,
            "events": 3,
            "owner_turns": 1,
        })
        healthy = self.run_friction("report").stdout
        self.assertNotIn("Health warnings:", healthy)
        self.assertIn("Health: ok", healthy)

        # Zero data is a warning, not a clean result.
        self.journal.rename(self.journal.with_suffix(".aside"))
        turns_file.unlink()
        zero = json.loads(self.run_friction("report", "--json").stdout)["health"]
        self.assertEqual((zero["ok"], zero["events"], zero["owner_turns"], len(zero["warnings"])), (False, 0, 0, 2))
        self.journal.with_suffix(".aside").rename(self.journal)
        turns_file.write_text(json.dumps({"ts": fresh_ts, "text": "ok"}) + "\n")

        # Malformed friction.json names `--force` rather than claiming empty config.
        (self.config / "friction.json").write_text("{bad json")
        malformed_data = json.loads(self.run_friction("report", "--json").stdout)
        self.assertFalse(malformed_data["health"]["ok"])
        self.assertTrue(any("malformed" in w and "--force" in w for w in malformed_data["health"]["warnings"]))

        # Configured directories that are gone
        gone = {"repo": str(self.home / "gone"), "types": []}
        (self.config / "friction.json").write_text(json.dumps({"packages": {"@acme/ui-kit": gone},
                                                               "sources": {"t3": str(self.tmp / "no-t3")}}))
        paths = json.loads(self.run_friction("report", "--json").stdout)["health"]
        self.assertEqual((paths["missing_repos"], paths["missing_sources"], len(paths["warnings"])),
                         ([str(self.home / "gone")], [str(self.tmp / "no-t3")], 2))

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


class TurnsTests(FrictionCase):
    def setUp(self):
        super().setUp()
        self.index = self.tmp / "configured-state" / "owner-turns.jsonl"
        self.index.parent.mkdir()
        del self.env["MASTACK_HOOK_STATE"]  # the machine setting decides, as in real use
        (self.config / "hooks.json").write_text(json.dumps({"state_dir": str(self.index.parent)}))

    def write(self, *rows):
        self.index.write_text("".join(json.dumps(dict(zip(("ts", "project", "session", "text"), row)), ensure_ascii=False)
                                      + "\n" for row in rows))

    def found(self, *args) -> dict:
        return json.loads(self.run_friction("turns", "--json", *args).stdout)

    def test_turns_reads_the_configured_index_newest_first_with_all_filters(self):
        self.write(("2026-11-10T10:00:00Z", "app", "11111111-aaaa", "Шрифт сделай крупнее"),
                   ("2026-12-01T10:00:00Z", "kit", "22222222-bbbb", "оставь\nшрифт как есть"),
                   ("2026-11-20T10:00:00.000Z", "app", "33333333-cccc", "Use the Button"))
        lines = self.run_friction("turns").stdout.splitlines()
        self.assertEqual(lines, ["2026-12-01  kit  22222222  оставь шрифт как есть",
                                 "2026-11-20  app  33333333  Use the Button",
                                 "2026-11-10  app  11111111  Шрифт сделай крупнее"])
        self.assertEqual([t["project"] for t in self.found("--grep", "ШРИФТ")["turns"]], ["kit", "app"])
        self.assertEqual([t["text"] for t in self.found("--project", "app", "--grep", "button|шрифт")["turns"]],
                         ["Use the Button", "Шрифт сделай крупнее"])
        self.assertEqual([t["project"] for t in self.found("--since", "2026-11-21")["turns"]], ["kit"])
        limited = self.found("--limit", "1")
        self.assertEqual((limited["matched"], [t["project"] for t in limited["turns"]]), (3, ["kit"]))
        self.assertIn("2 more", self.run_friction("turns", "--limit", "1").stdout)
        self.write(*[(f"2026-11-10T10:00:{n}Z", "app", "s", str(n)) for n in range(10, 35)])
        self.assertEqual(len(self.found()["turns"]), 20)

    def test_a_missing_index_no_match_and_a_bad_argument_are_three_different_answers(self):
        missing = self.run_friction("turns", "--grep", "x", check=False)
        self.assertEqual((missing.returncode, missing.stdout), (1, ""))
        self.assertIn(str(self.index), missing.stderr)

        self.write(("2026-11-10T10:00:00Z", "app", "s1", "one"), ("2026-11-11T10:00:00Z", "kit", "s2", "two"))
        none = self.run_friction("turns", "--project", "app", "--grep", "zzz")
        self.assertIn("no matches: searched 1 of 2 owner turns", none.stdout)

        for args in (("--grep", "("), ("--since", "yesterday"), ("--limit", "0")):
            with self.subTest(args=args):
                bad = self.run_friction("turns", *args, check=False)
                self.assertEqual((bad.returncode, bad.stdout), (2, ""))
                self.assertIn(args[0], bad.stderr)
                self.assertNotIn("Traceback", bad.stderr)

    def test_messages_from_agents_already_in_the_index_are_left_out(self):
        self.write(("2026-11-10T10:00:00Z", "app", "s1", "[T3 Code: the agent in T3 thread \"a\" sent this message, not the user.]\n\nGo"),
                   ("2026-11-10T10:00:01Z", "app", "s1", "[T3 Code: scheduled task \"b\" sent this prompt, not the user typing in this chat.]\nGo"),
                   ("2026-11-10T10:00:02Z", "app", "s1", "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]\nGo"),
                   ("2026-11-10T10:00:03Z", "app", "s1", "Delegated task node:delegated-task:x [completed]: Go"),
                   ("2026-11-10T10:00:03Z", "app", "s1", "Delegated task \"Fix it\" [completed] in child thread ab-1. Go"),
                   ("2026-11-10T10:00:03Z", "app", "s1", "Continue where you left off. Your last turn was cut short, Go"),
                   ("2026-11-10T10:00:03Z", "app", "s1", "Note: the T3 server restarted, and this background work was cancelled. Go"),
                   ("2026-11-10T10:00:04Z", "app", "s1", "Go: agents wrote \"not the user\" above"))
        result = self.found("--grep", "go")
        self.assertEqual(result["indexed"], 1)
        self.assertEqual([t["ts"] for t in result["turns"]], ["2026-11-10T10:00:04Z"])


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
        self.assertEqual(found_del[0]["project"], "other-app")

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

    def test_scanner_captures_and_deduplicates_lint_findings(self):
        self.lint_session("sess-lint", ("2026-12-08T10:00:00Z", self.app, "bun run lint", LINT_RATCHET_OUTPUT))
        self.run_friction("scan", "--quiet")
        first_events = self.events()
        self.assertEqual(len(first_events), 4)
        self.assertEqual({e["kind"] for e in first_events}, {"lint-finding"})

        # Re-scanning the same transcript deduplicates.
        self.run_friction("scan", "--quiet")
        self.assertEqual(len(self.events()), 4, "rescanning deduplicates lint findings")

        # A fresh session's transcript records the lint findings via `mastack-scan`.
        self.lint_session("sess-lint-2", ("2026-12-08T10:05:00Z", self.app, "bun run lint", LINT_BASELINE_DIFF_RAISE))
        self.run_friction("scan", "--quiet")
        scan_events = [e for e in self.events() if e["session"] == "sess-lint-2"]
        self.assertEqual(len(scan_events), 2)
        self.assertEqual({e["source"] for e in scan_events}, {"mastack-scan"})
        self.assertEqual({e["kind"] for e in scan_events}, {"lint-finding"})

    def lint_session(self, name: str, *steps) -> None:
        """A Claude transcript of (timestamp, cwd, command, output) steps."""
        folder = self.tmp / "claude" / "app"
        folder.mkdir(parents=True, exist_ok=True)
        cfg = {**self.config_data(), "sources": {
            "claude": str(folder.parent), "codex": str(self.tmp / "codex"), "t3": str(self.tmp / "t3")}}
        (self.config / "friction.json").write_text(json.dumps(cfg))
        with open(folder / f"{name}.jsonl", "a") as handle:
            for number, (ts, cwd, command, output) in enumerate(steps):
                call = f"{ts}-{number}"
                for kind, block in (("assistant", {"type": "tool_use", "id": call, "name": "Bash", "input": {"command": command}}),
                                    ("user", {"type": "tool_result", "tool_use_id": call, "content": output})):
                    handle.write(json.dumps({"type": kind, "timestamp": ts, "cwd": cwd and str(cwd), "message": {"content": [block]}}) + "\n")

    def test_scan_attributes_a_command_to_the_repository_it_ran_in(self):
        other = self.home / "other"
        (other / ".git").mkdir(parents=True)
        lint = "  src/{}.stories.tsx:3:7  ui-kit/no-restyle\n    Use its size prop.\n"
        self.lint_session("s-cd",
                          ("2026-12-15T10:00:00Z", self.app, f"cd {self.kit_repo}; bun run lint", lint.format("own")),
                          ("2026-12-15T10:00:01Z", self.app, "cd ~/ui-kit && bun run lint", lint.format("tilde")),
                          ("2026-12-15T10:00:02Z", self.app, f'S=/tmp/x\ncd "{self.kit_repo}"\nbun run lint', lint.format("quoted")),
                          ("2026-12-15T10:00:03Z", self.app, "cd src && bun run lint", lint.format("inner")),
                          ("2026-12-15T10:00:04Z", self.app, "cd $SOMEWHERE && bun run lint", lint.format("unknown")),
                          ("2026-12-15T10:00:05Z", self.app, "bun run lint; cd ../ui-kit", lint.format("later")),
                          ("2026-12-15T10:00:05Z", self.app, f"cd {self.tmp} && cat lint.log", lint.format("log")),
                          # The session moves on: the first repository must not stick.
                          ("2026-12-15T10:00:06Z", self.kit_repo, "bun run lint", lint.format("moved")),
                          ("2026-12-15T10:00:07Z", other, "bun run lint", lint.format("other")))
        self.run_friction("scan", "--quiet")
        self.assertEqual([(e["project"], e["file"]) for e in self.events()], [
            ("app", "src/inner.stories.tsx"), ("app", "src/unknown.stories.tsx"), ("app", "src/later.stories.tsx"),
            ("app", "src/log.stories.tsx"),
            ("other", "src/other.stories.tsx")])

    def test_command_dir_enters_only_a_repository_it_can_be_sure_of(self):
        command_dir = runpy.run_path(str(FRICTION))["command_dir"]
        (self.home / "logs").mkdir()
        app, kit = str(self.app), str(self.kit_repo)
        lane = str(self.home / ".t3" / "worktrees" / "repos" / "t3-1")  # a bundle that is gone
        scratch = str(self.home / "uk-12-lint.scratch")  # a worktree that is gone, known by its own name only
        for command, cwd, expected in (
                ("cd ../ui-kit && bun run lint", app, kit),
                ("cd ../ui-kit && bun run lint", f"{lane}/app", f"{lane}/ui-kit"),
                ("cd ui-kit && bun run lint", lane, f"{lane}/ui-kit"),
                ("cd src && bun run lint", scratch, scratch),
                ("cd ../gone && bun run lint", app, app),
                ("cd ../logs && cat lint.log", app, app),
                (f"cd {self.home / 'logs'} && cat lint.log", app, app),
                ("cd - && bun run lint", app, app),
                ("cd - && bun run lint", f"{lane}/app", f"{lane}/app"),
                ("cd src && bun run lint", None, None),
                (f"cd {kit} && bun run build && cd {app} && bun run lint", app, app),
                (f"cd {kit} && bun run build; (cd {app}; bun run lint)", app, app),
                (f"cd {kit}\nbun run build\ncd {app}\nbun run lint", app, app),
                (f"cd {kit} && bun run lint --cd x", app, kit)):
            with self.subTest(command=command, cwd=cwd):
                self.assertEqual(command_dir(command, cwd), expected)

    def test_scan_attributes_a_codex_command_to_the_repository_it_ran_in(self):
        codex = self.tmp / "codex"
        codex.mkdir()
        cfg = {**self.config_data(), "sources": {
            "claude": str(self.tmp / "claude"), "codex": str(codex), "t3": str(self.tmp / "t3")}}
        (self.config / "friction.json").write_text(json.dumps(cfg))
        kit, rollout = str(self.kit_repo), codex / "rollout-cx-cd.jsonl"

        def function(name: str, **arguments) -> dict:
            return {"type": "function_call", "name": name, "arguments": json.dumps(arguments)}

        def local(**action) -> dict:
            return {"type": "local_shell_call", "action": {"type": "exec", **action}}

        calls = {
            "own-cd": function("exec_command", cmd="cd ~/ui-kit && bun run lint"),
            "own-workdir": function("exec_command", cmd="bun run lint", workdir=kit),
            "own-relative": function("shell_command", command="bun run lint", workdir="../ui-kit"),
            "own-list": function("shell", command=["bash", "-lc", f"cd {kit} && bun run lint"]),
            "own-local": local(command=["bash", "-lc", "bun run lint"], working_directory=kit),
            "app-plain": function("exec_command", cmd="bun run lint"),
            "app-back": function("exec_command", cmd="cd ../app && bun run lint", workdir=kit),
            "app-odd": {"type": "function_call", "name": "exec_command", "arguments": "[not json"},
        }

        def write(*items: dict) -> None:
            with open(rollout, "a") as handle:
                for second, item in enumerate(items):
                    handle.write(json.dumps({"timestamp": f"2026-12-20T10:00:{second:02}Z", "type": "response_item", **item}) + "\n")

        write({"type": "session_meta", "payload": {"id": "cx-cd", "cwd": str(self.app)}},
              *({"payload": {**call, "call_id": name}} for name, call in calls.items()))
        self.run_friction("scan", "--quiet")  # the outputs come in a later scan, and not in the order of the calls
        write(*({"payload": {"type": "local_shell_call_output" if name == "own-local" else "function_call_output", "call_id": name,
                             "output": f"  src/{name}.tsx:3:7  ui-kit/no-restyle\n"}} for name in reversed(calls)))
        self.run_friction("scan", "--quiet")
        self.assertEqual([(e["project"], e["file"]) for e in self.events()],
                         [("app", f"src/{name}.tsx") for name in ("app-odd", "app-back", "app-plain")])

    def test_scan_reads_the_commands_a_codex_script_runs(self):
        codex = self.tmp / "codex"
        codex.mkdir()
        cfg = {**self.config_data(), "sources": {
            "claude": str(self.tmp / "claude"), "codex": str(codex), "t3": str(self.tmp / "t3")}}
        (self.config / "friction.json").write_text(json.dumps(cfg))
        kit, rollout, header = str(self.kit_repo), codex / "rollout-cx-js.jsonl", "Script completed\nWall time 0.1 seconds\nOutput:\n"

        def lint(name: str) -> str:
            return f"$ lint\n  src/{name}.tsx:3:7  ui-kit/no-restyle\n"

        def ran(name: str, **more) -> str:
            return json.dumps({"chunk_id": "c", "wall_time_seconds": 0.1, "exit_code": 0, "output": lint(name), **more})

        def script(call: str, code: str) -> dict:
            return {"type": "custom_tool_call", "name": "exec", "call_id": call, "input": code}

        def output(call: str, *blocks: str, kind="custom_tool_call_output") -> dict:
            return {"type": kind, "call_id": call, "output": [{"type": "input_text", "text": b} for b in (header, *blocks)]}

        def write(*payloads: dict) -> None:
            with open(rollout, "a") as handle:
                for payload in payloads:
                    kind = "response_item" if "type" in payload else "session_meta"
                    handle.write(json.dumps({"timestamp": "2026-12-21T10:00:00Z", "type": kind, "payload": payload}) + "\n")

        run = "text(await tools.exec_command({cmd:%s}));\n"
        write({"id": "cx-js", "cwd": str(self.app)},
              # Two commands in two repositories; the quoted call in the first is not one.
              script("two", run % json.dumps(f"cd {kit} && echo 'tools.exec_command({{cmd:1}})' && lint") + run % "'lint'"),
              script("settled", 'const r=await Promise.allSettled([tools.exec_command({cmd:"lint","workdir":"../ui-kit"}),\n'
                                "tools.exec_command({cmd:`lint`})]); text(r)"),
              script("mixed", "text(await tools.web__run({open:[]}));" + run % '"lint"'),
              script("web", "text(await tools.web__run({open:[]}));"),
              script("plain", 'const r = await tools.exec_command({cmd:"lint"}); text(r.output)'),
              script("slow", 'text(await tools.exec_command({cmd:"lint",workdir:"%s"}));' % kit),
              script("cell", run % json.dumps(f"cd {kit} && lint")))
        self.run_friction("scan", "--quiet")  # the outputs come in a later scan
        write(output("two", ran("own-cd"), ran("app-single")),
              output("settled", json.dumps([{"status": "fulfilled", "value": json.loads(ran(name))}
                                            for name in ("own-workdir", "app-settled")])),
              output("mixed", lint("quoted-page"), "Warning: truncated output (original token count: 9)\nTotal output lines: 2\n\n"
                     + ran("app-mixed")),
              output("web", lint("quoted-web")),
              output("plain", lint("app-plain")),
              output("slow", json.dumps({"wall_time_seconds": 1, "session_id": 77, "output": ""})),
              {"type": "custom_tool_call_output", "call_id": "cell",
               "output": "Script running with cell ID 83\nWall time 0.1 seconds\nOutput:\n"},
              script("poll", 'text(await tools.write_stdin({session_id:77,chars:""}));' + run % '"lint"'),
              output("poll", ran("own-session"), ran("app-after")),
              {"type": "function_call", "name": "wait", "call_id": "w", "arguments": json.dumps({"cell_id": "83"})},
              output("w", ran("own-cell"), kind="function_call_output"),
              # One output for the whole script, as a string.
              script("string", run % '"lint"'),
              {"type": "custom_tool_call_output", "call_id": "string", "output": header + ran("app-string")})
        self.run_friction("scan", "--quiet")
        self.assertEqual([(e["project"], e["file"]) for e in self.events()], [("app", f"src/app-{name}.tsx") for name in (
            "single", "settled", "mixed", "plain", "after", "string")])

    def test_since_counts_the_output_of_a_command_called_before_it(self):
        kit, before, after = str(self.kit_repo), "2026-12-09T23:59:58Z", "2026-12-10T00:00:03Z"

        def lint(name: str) -> str:
            return f"  src/{name}.tsx:3:7  ui-kit/no-restyle\n"

        def claude(kind: str, ts: str, **block) -> dict:
            return {"type": kind, "timestamp": ts, "cwd": str(self.app), "message": {"content": [block]}}

        def codex(ts: str, **payload) -> dict:
            return {"type": "response_item", "timestamp": ts, "payload": payload}

        def ran(name: str) -> str:
            return json.dumps({"wall_time_seconds": 1, "exit_code": 1, "output": lint(name)})

        for source, name, items in (
                ("claude", "app/s-since.jsonl", [
                    claude("user", before, type="text", text="An old request"),
                    *(claude("assistant", before, type="tool_use", id=call, name="Bash", input={"command": command})
                      for call, command in (("bash-0", "lint"), ("bash-1", "lint"), ("bash-2", f"cd {kit} && lint"))),
                    *(claude("user", ts, type="tool_result", tool_use_id=call, content=lint(file))
                      for ts, call, file in ((before, "bash-0", "old"), (after, "bash-1", "claude"), (after, "bash-2", "own")))]),
                ("codex", "rollout-since.jsonl", [
                    {"type": "session_meta", "timestamp": before, "payload": {"id": "cx-since", "cwd": str(self.app)}},
                    codex(before, type="custom_tool_call", name="exec", call_id="c0", input='tools.exec_command({cmd:"lint"})'),
                    codex(before, type="custom_tool_call_output", call_id="c0", output=ran("old-codex")),
                    codex(before, type="custom_tool_call", name="exec", call_id="c1", input='tools.exec_command({cmd:"lint"})'),
                    codex(before, type="function_call", name="exec_command", call_id="c2",
                          arguments=json.dumps({"cmd": "lint", "workdir": kit})),
                    codex(after, type="custom_tool_call_output", call_id="c1", output=ran("codex")),
                    codex(after, type="function_call_output", call_id="c2", output=lint("own-codex"))])):
            path = self.tmp / source / name
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps(item) + "\n" for item in items))
        (self.config / "friction.json").write_text(json.dumps({**self.config_data(), "sources": {
            "claude": str(self.tmp / "claude"), "codex": str(self.tmp / "codex"), "t3": str(self.tmp / "t3")}}))
        self.run_friction("scan", "--quiet", "--since", "2026-12-10")
        self.assertEqual([e["file"] for e in self.events()], ["src/claude.tsx", "src/codex.tsx"])
        self.assertFalse((self.tmp / "hook-state" / "owner-turns.jsonl").exists(), "the old request is not indexed")

    def test_a_claude_result_without_a_directory_or_an_id_is_not_misplaced(self):
        def line(kind: str, cwd, **block) -> str:
            return json.dumps({"type": kind, "timestamp": "2026-12-15T12:00:00Z", "cwd": cwd and str(cwd),
                               "message": {"content": [block]}}) + "\n"

        def lint(name: str) -> str:
            return f"  src/{name}.tsx:3:7  ui-kit/no-restyle\n"

        self.lint_session("s-moved")  # writes the settings
        bash = {"type": "tool_use", "name": "Bash", "input": {"command": "bun run lint"}}
        (self.tmp / "claude" / "app" / "s-moved.jsonl").write_text(
            line("user", self.app, type="text", text="Lint both")
            + line("assistant", self.kit_repo, **bash, id="bash-1")
            + line("user", None, type="tool_result", tool_use_id="bash-1", content=lint("own"))
            + line("assistant", self.app, **bash)
            + line("user", self.app, type="tool_result", content=lint("nobody"))
            + line("assistant", self.app, **bash, id="bash-2")
            + line("user", self.app, type="tool_result", tool_use_id="bash-2", content=lint("app")))
        self.run_friction("scan", "--quiet")
        self.assertEqual([e["file"] for e in self.events()], ["src/app.tsx"])

    def test_a_codex_command_takes_only_its_own_arguments(self):
        codex_script = runpy.run_path(str(FRICTION))["codex_script"]
        app, kit = str(self.app), str(self.kit_repo)
        for code, dirs in (
                ('const a = await tools.exec_command({cmd: "lint"}); const opts = {workdir: "%s", cmd: "lint"};\n'
                 "const b = await tools.exec_command(opts);" % kit, [app, app]),
                ('tools.exec_command({cmd: "lint"}); text({session_id: 7}); tools.write_stdin({chars: ""})', [app, app]),
                ('tools.exec_command({env: {A: [1]}, cmd: f("(", "x"), workdir: "%s"}); g({workdir: "/x"})' % kit, [kit]),
                ('r.replace(/[)}(]/g, ""); tools.exec_command ({\n  cmd: "lint", workdir: `%s`})' % kit, [kit]),
                ('tools.write_stdin({session_id: 7, chars: ""})', [kit]),
                ('tools.exec_command({cmd: "lint", workdir: `${dir}`})', [app]),
                ('tools.exec_command({cmd: "lint", workdir: `%s/${name}`})' % kit, [app])):
            with self.subTest(code=code):
                self.assertEqual(codex_script(code, app, {"7": kit})["dirs"], dirs)

    def test_codex_results_are_found_among_other_text(self):
        outputs = runpy.run_path(str(FRICTION))["codex_script_outputs"]
        header, lint = "Script completed\nWall time 0.1 seconds\nOutput:\n", "  src/a.tsx:3:7  ui-kit/no-restyle\n"
        result = json.dumps({"wall_time_seconds": 0.1, "exit_code": 0, "output": lint})
        for name, text, others in (("label", "=== app ===\n" + result, ["=== app ===\n"]),
                                   ("space", " \t" + result, []),
                                   ("object", '{"step": 1}\n' + result, ['{"step": 1}\n']),
                                   ("same line", '{"step": 1} ' + result, ['{"step": 1}']),
                                   ("not JSON", "[1/2] lint\n{\n" + result + "\n\ndone\n", ["[1/2] lint\n{\n", "\n\ndone\n"]),
                                   ("plain", lint + "[x]\n" + lint, [lint + "[x]\n" + lint])):
            for output in (header + text, [{"type": "input_text", "text": header}, {"type": "input_text", "text": text}]):
                with self.subTest(name=name, output=type(output).__name__):
                    found = [] if name == "plain" else [(lint, "/x")]
                    self.assertEqual(outputs({"dirs": ["/x"], "only": True}, output, {}), found + [(o, "/x") for o in others])
                    self.assertEqual(outputs({"dirs": ["/x"], "only": False}, output, {}), found)

    def test_codex_output_of_an_unknown_repository_counts_nowhere(self):
        codex = self.tmp / "codex"
        codex.mkdir()
        (self.config / "friction.json").write_text(json.dumps({**self.config_data(), "sources": {
            "claude": str(self.tmp / "claude"), "codex": str(codex), "t3": str(self.tmp / "t3")}}))
        payloads: list[dict] = []

        def lint(name: str) -> str:
            return f"  src/{name}.tsx:3:7  ui-kit/no-restyle\n"

        def ran(name: str) -> str:
            return json.dumps({"wall_time_seconds": 0.1, "exit_code": 0, "output": lint(name)})

        def started(session: int) -> str:
            return json.dumps({"wall_time_seconds": 1, "session_id": session, "output": ""})

        def output(call: str, *blocks: str, cell: str = "") -> None:
            header = f"Script {f'running with cell ID {cell}' if cell else 'completed'}\nWall time 0.1 seconds\nOutput:\n"
            payloads.append({"type": "custom_tool_call_output", "call_id": call,
                             "output": [{"type": "input_text", "text": text} for text in (header, *blocks)]})

        def script(call: str, code: str, *blocks: str, cell: str = "") -> None:
            payloads.append({"type": "custom_tool_call", "name": "exec", "call_id": call, "input": code})
            output(call, *blocks, cell=cell)

        def wait(cell: str, *blocks: str, still: str = "") -> None:
            payloads.append({"type": "function_call", "name": "wait", "call_id": f"w{len(payloads)}",
                             "arguments": json.dumps({"cell_id": cell})})
            output(payloads[-1]["call_id"], *blocks, cell=still)

        kit = 'text(await tools.exec_command({cmd:"lint",workdir:"%s"}));' % self.kit_repo
        app, inner = 'text(await tools.exec_command({cmd:"lint"}));', 'text(await tools.exec_command({cmd:"lint",workdir:"src"}));'
        # Which of the two commands printed it is not known.
        script("one-result", kit + app, ran("unknown-result"))
        script("one-text", kit + app, lint("unknown-text"))
        script("loop", kit + app, ran("unknown-1"), ran("unknown-2"), ran("unknown-3"))
        # Nor which one still runs, so neither where its later output comes from.
        script("one-session", kit + app, started(5))
        script("poll", 'text(await tools.write_stdin({session_id:5,chars:""}));', ran("unknown-session"))
        # A script that goes on has printed the results of its first commands.
        script("cell", kit + app + kit, ran("own-first"), cell="1")
        wait("1", ran("app-second"), still="1")
        wait("1", ran("own-third"))
        script("text-cell", kit + app, lint("unknown-cell"), cell="2")
        wait("2", ran("unknown-wait"))
        script("loop-cell", app, ran("app-loop-1"), cell="3")
        wait("3", ran("app-loop-2"))
        # Two directories of one repository.
        script("inner", app + inner, ran("app-inner"))
        items = [{"type": "session_meta", "payload": {"id": "cx-two", "cwd": str(self.app)}},
                 *({"type": "response_item", "payload": payload} for payload in payloads)]
        (codex / "rollout-cx-two.jsonl").write_text(
            "".join(json.dumps({"timestamp": "2026-12-22T10:00:00Z", **item}) + "\n" for item in items))
        self.run_friction("scan", "--quiet")
        self.assertEqual([(e["project"], e["file"]) for e in self.events()],
                         [("app", f"src/app-{name}.tsx") for name in ("second", "loop-1", "loop-2", "inner")])
        [entry] = json.loads((self.tmp / "state" / "mastack" / "friction-scan.json").read_text())["files"].values()
        self.assertNotIn(None, entry["context"]["shells"].values())

    def test_a_relative_cd_starts_from_the_session_directory_when_the_call_names_none(self):
        self.lint_session("s-no-cwd", ("2026-12-15T11:00:00Z", self.app, "true", "ok"),
                          ("2026-12-15T11:00:01Z", None, "cd ../ui-kit && bun run lint", "  src/a.tsx:3:7  ui-kit/no-restyle\n"))
        self.run_friction("scan", "--quiet")
        self.assertEqual(self.events(), [])

    def test_a_finding_read_again_or_copied_with_its_session_counts_once(self):
        told = "  src/a.tsx:3:7  ui-kit/no-restyle\n    Use its size prop.\n"
        bare = "  src/a.tsx:3:7  ui-kit/no-restyle\n"
        steps = [("2026-12-16T21:36:00Z", self.app, "bun run lint | grep a.tsx", bare),
                 ("2026-12-16T21:36:01Z", self.app, "bun run lint", told),
                 ("2026-12-16T21:36:02Z", self.app, "bun run lint | grep a.tsx", bare)]
        self.lint_session("s-first", *steps)
        self.lint_session("s-fork", *steps)
        self.run_friction("scan", "--quiet")
        self.assertEqual([(e["session"], e["detail"]) for e in self.events()],
                         [("s-first", "ui-kit/no-restyle: Use its size prop.")])

        self.lint_session("s-late-fork", *steps)  # copied after the first scan
        self.lint_session("s-other", ("2026-12-17T09:00:00Z", self.app, "bun run lint", told))
        self.run_friction("scan", "--quiet")
        self.assertEqual([e["session"] for e in self.events()], ["s-first", "s-other"])

        # An older version journaled the copies: the report leaves them out.
        friction_journal.append([{**self.events()[0], "session": "s-old-fork"}], {"FRICTION_JOURNAL": str(self.journal)})
        self.assertEqual(json.loads(self.run_friction("report", "--json").stdout)["total"], 2)

    def test_a_bare_finding_journaled_before_its_explained_copy_counts_once(self):
        told = "  src/a.tsx:3:7  ui-kit/no-restyle\n    Use its size prop.\n"
        bare = "  src/a.tsx:3:7  ui-kit/no-restyle\n"
        self.lint_session("s-grown", ("2026-12-18T21:36:00Z", self.app, "bun run lint | grep a.tsx", bare))
        self.run_friction("scan", "--quiet")
        self.lint_session("s-grown", ("2026-12-18T21:36:01Z", self.app, "bun run lint", told))
        self.run_friction("scan", "--quiet")
        self.assertEqual([e["detail"] for e in self.events()],
                         ["ui-kit/no-restyle", "ui-kit/no-restyle: Use its size prop."], "the journal is append-only")
        self.assertEqual(json.loads(self.run_friction("report", "--json").stdout)["total"], 1)

        # A bare finding nobody explained in its session still counts.
        self.lint_session("s-bare", ("2026-12-19T09:00:00Z", self.app, "bun run lint | grep a.tsx", bare))
        self.run_friction("scan", "--quiet")
        self.assertEqual(json.loads(self.run_friction("report", "--json").stdout)["total"], 2)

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
