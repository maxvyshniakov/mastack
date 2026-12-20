#!/usr/bin/env python3
"""Mechanical pack invariants: skill metadata, frontmatter, links, line budget, doc sync, models.toml order."""
from __future__ import annotations

import pathlib
import re
import sys
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
MAX_SKILL_LINES = 200
MAX_SKILL_CHARS = 10_000
MAX_SKILL_PROSE_LINE = 140
REPO_ISSUE_RE = re.compile(r"(?<!UPSTREAM\()(?<![\w/])(?!owner/|acme/)(?:[A-Za-z0-9._-]+/)?[A-Za-z0-9._-]+#\d+\b")
GITHUB_ISSUE_URL_RE = re.compile(r"https?://github\.com/(?!owner/|acme/)[^/\s]+/[^/\s]+/issues/\d+")
MD_LINK_RE = re.compile(r"\]\(([^)#]+)(?:#[^)]+)?\)")


class SkillLintTests(unittest.TestCase):
    def skills(self) -> list[pathlib.Path]:
        return sorted(p.parent for p in SKILLS_DIR.glob("*/SKILL.md"))

    def test_every_skill_has_valid_frontmatter_openai_yaml_and_line_budget(self):
        for skill in self.skills():
            with self.subTest(skill.name):
                yaml_path = skill / "agents" / "openai.yaml"
                self.assertTrue(yaml_path.is_file(), f"missing {yaml_path.relative_to(ROOT)}")
                yaml_text = yaml_path.read_text()
                self.assertIn("display_name:", yaml_text)
                self.assertIn("short_description:", yaml_text)
                text = (skill / "SKILL.md").read_text()
                lines = text.splitlines()
                self.assertLessEqual(
                    len(lines),
                    MAX_SKILL_LINES,
                    f"{skill.name}/SKILL.md has {len(lines)} lines (limit {MAX_SKILL_LINES}); "
                    "extract branch-only detail into references/ instead of compressing qualifiers",
                )
                self.assertLessEqual(
                    len(text),
                    MAX_SKILL_CHARS,
                    f"{skill.name}/SKILL.md has {len(text)} chars (limit {MAX_SKILL_CHARS}); "
                    "extract branch-only detail into references/ instead of unwrapping paragraphs",
                )
                in_fence = False
                for lineno, line in enumerate(lines, 1):
                    if line.lstrip().startswith("```"):
                        in_fence = not in_fence
                        continue
                    if (
                        in_fence
                        or line.startswith("description:")
                        or line.lstrip().startswith("|")
                        or "http://" in line
                        or "https://" in line
                    ):
                        continue
                    self.assertLessEqual(
                        len(line),
                        MAX_SKILL_PROSE_LINE,
                        f"{skill.name}/SKILL.md:{lineno} has {len(line)} chars (limit {MAX_SKILL_PROSE_LINE}); "
                        "wrap prose cleanly and extract branch detail into references/ instead of dodging line limits",
                    )
                self.assertTrue(text.startswith("---\n"), f"{skill.name}/SKILL.md missing YAML frontmatter")
                front = text.split("---\n", 2)[1]
                self.assertRegex(front, rf"(?m)^name:\s*{re.escape(skill.name)}\s*$")
                self.assertRegex(front, r"(?m)^description:\s*\S+")

    def test_local_markdown_links_inside_skills_resolve(self):
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            text = path.read_text()
            for target in MD_LINK_RE.findall(text):
                if target.startswith(("http://", "https://", "mailto:", "<")):
                    continue
                resolved = (path.parent / target).resolve()
                self.assertTrue(resolved.exists(), f"{path.relative_to(ROOT)} broken link -> {target}")

    def test_skills_use_skill_relative_scripts_not_repo_bin(self):
        repo_bin_re = re.compile(r"(?<![A-Za-z0-9_./-])bin/[a-z][a-z0-9-]*\b")
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                m = repo_bin_re.search(line)
                if m:
                    self.fail(
                        f"{path.relative_to(ROOT)}:{lineno}: repo-relative {m.group(0)!r} breaks in installed skills; use scripts/ symlink"
                    )
        for script in sorted(SKILLS_DIR.glob("*/scripts/*")):
            if script.name == "__pycache__":
                continue
            resolved = script.resolve()
            self.assertTrue(resolved.is_file(), f"broken skill script link: {script.relative_to(ROOT)}")

    def test_readme_skills_table_matches_skills_directory(self):
        readme = (ROOT / "README.md").read_text()
        linked = set(re.findall(r"\]\(skills/([^/]+)/SKILL\.md\)", readme))
        actual = {s.name for s in self.skills()}
        self.assertEqual(linked, actual, f"README drift: extra={linked - actual}, missing={actual - linked}")

    def test_skills_do_not_leak_raw_issue_refs_or_urls(self):
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                if "check:allow" in line or "UPSTREAM(" in line:
                    continue
                self.assertIsNone(REPO_ISSUE_RE.search(line), f"{path.relative_to(ROOT)}:{lineno}: raw issue ref")
                self.assertIsNone(GITHUB_ISSUE_URL_RE.search(line), f"{path.relative_to(ROOT)}:{lineno}: raw issue URL")

    def test_models_toml_has_expected_roles_without_retired_family_conditions(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        self.assertEqual(set(table["roles"]), {"implement", "review", "ui-review", "specify", "research", "scout"})
        for role_name, entry in table["roles"].items():
            self.assertNotIn("only_families", entry, f"{role_name} should not use retired only_families")
            for choice in entry["choices"]:
                self.assertNotIn("when", choice, f"{role_name} should not use retired when conditions")

    def test_models_md_names_every_model_used_in_roles(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        models_md = (ROOT / "models.md").read_text().lower()
        used = {choice["model"].lower() for role in table["roles"].values() for choice in role["choices"]}
        for alias in sorted(used):
            with self.subTest(alias=alias):
                self.assertIn(alias, models_md, f"model {alias!r} used in models.toml is missing from models.md")

    def test_scout_policy_is_canonical_in_models_md_and_bounds_match_models_toml(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        ctx_labels = sorted({f"{p['reset_context_tokens'] // 1000}K" for p in table["providers"].values()})
        turn_caps = sorted({str(p["max_turns_before_handoff"]) for p in table["providers"].values()})

        models_md = (ROOT / "models.md").read_text()
        self.assertEqual(len(re.findall(r"\bTier [123]\b", models_md)), len(re.findall(r"\bTier [123]\b", models_md)))
        self.assertGreaterEqual(len(set(re.findall(r"\bTier [123]\b", models_md))), 3, "models.md must define Tiers 1-3")

        tier_re = re.compile(r"\bTier [123]\b")
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            self.assertIsNone(
                tier_re.search(path.read_text()),
                f"{path.relative_to(ROOT)} duplicates Tier 1/2/3 taxonomy from models.md",
            )

        # Provider warm-context and turn ceilings in briefs must stay synced with models.toml.
        for rel in (
            "orchestrate/SKILL.md",
            "orchestrate/references/implementer.md",
            "orchestration-audit/SKILL.md",
        ):
            text = (SKILLS_DIR / rel).read_text()
            for label in (*ctx_labels, *turn_caps):
                self.assertRegex(text, rf"\b{re.escape(label)}\b", f"{rel} drifted from models.toml ceiling {label}")

        # Zero-subagent roles state explicit 0-subagent/scout bound and depth <= 1.
        zero_subagent_re = re.compile(r"`?0`?\s+(?:child\s+|sub-)?(?:subagents?|scouts?)")
        for rel in ("blind-review/SKILL.md", "blind-review/references/reviewer-brief.md", "critique/SKILL.md"):
            text = (SKILLS_DIR / rel).read_text()
            self.assertIsNotNone(zero_subagent_re.search(text), f"{rel} missing 0-subagent bound")
            self.assertRegex(text, r"depth\s*<=\s*1", f"{rel} missing depth <= 1")

        # Wide-scout roles state exact 1-3 scouts, <= 15 calls, <= 2,500 chars, depth <= 1.
        for rel in ("orchestrate/SKILL.md", "orchestration-audit/SKILL.md"):
            text = (SKILLS_DIR / rel).read_text()
            for pat in (r"1[–-]3", r"<=\s*15", r"2,500", r"depth\s*<=\s*1"):
                self.assertRegex(text, pat, f"{rel} missing numeric scout bound {pat}")

        # Reviewer brief keeps canonical JSON trailer schema without the removed Part 3 Markdown table.
        rbrief = (SKILLS_DIR / "blind-review" / "references" / "reviewer-brief.md").read_text()
        part3 = rbrief.split("## Part 3:", 1)[1].split("## Part 4:", 1)[0]
        self.assertNotRegex(part3, r"(?m)^\|.*\|$", "Part 3 triage table should stay removed")
        json_blocks = re.findall(r"```json\s*\n(\{.*?\})\s*\n```", rbrief, re.S)
        self.assertEqual(len(json_blocks), 1, "reviewer-brief.md must carry exactly one fenced json trailer template")
        for field in ("tip", "tree", "verdict", "findings", "falsifier"):
            self.assertRegex(json_blocks[0], rf'"{field}"', f"JSON trailer template missing {field!r}")

    def test_audit_skills_and_security_docs_match_producers_and_eval_flags(self):
        # Every *-audit skill tags filed issues with `audit`.
        for skill in sorted(SKILLS_DIR.glob("*-audit/SKILL.md")):
            self.assertRegex(skill.read_text(), r"`audit`\s+label", f"{skill.relative_to(ROOT)} missing `audit` label rule")

        # Backticked *_pct / *_share health fields cited in orchestration-audit must match real producer keys.
        known_health_fields = {
            "unattributed_wu_pct",
            "unknown_cache_miss_pct",
            "unknown_cache_miss_wu_pct",
            "promoted_without_finished_review_share",
        }
        orch_audit = (SKILLS_DIR / "orchestration-audit" / "SKILL.md").read_text()
        cited = set(re.findall(r"`([a-z0-9_]+_(?:pct|share))`", orch_audit))
        self.assertTrue(cited, "orchestration-audit must cite producer partial-coverage fields")
        self.assertEqual(cited - known_health_fields, set(), f"unknown producer health fields cited: {cited - known_health_fields}")

        # If bin/eval uses --dangerously-skip-permissions, SECURITY.md and evals/README.md must disclose it.
        if "--dangerously-skip-permissions" in (ROOT / "bin" / "eval").read_text():
            for doc in (ROOT / "SECURITY.md", ROOT / "evals" / "README.md"):
                self.assertIn("--dangerously-skip-permissions", doc.read_text(), f"{doc.name} must disclose skip-permissions flag")

    def test_orchestration_coordinator_scope_burst_cap_and_pilot_rule(self):
        orch_text = (SKILLS_DIR / "orchestrate" / "SKILL.md").read_text()
        orch_audit_text = (SKILLS_DIR / "orchestration-audit" / "SKILL.md").read_text()
        models_md = (ROOT / "models.md").read_text()

        # Coordinator effort, subagent-only ceilings, routing rule, burst cap, and multi-repo pilot rule.
        self.assertRegex(orch_text, r"Run\s+the\s+coordinator\s+at\s+`medium`")
        self.assertNotRegex(orch_text, r"hand\s+off\s+between\s+waves\s+at")
        self.assertNotRegex(orch_text, r"step\s+3's\s+handoff\s+ceiling")
        self.assertRegex(orch_text, r"subagents?\s+only")
        self.assertRegex(orch_text, r"never\s+impose\s+a\s+handoff\s+ceiling")
        self.assertRegex(orch_text, r"Route\s+code\s+edits\s+and\s+failing\s+build/lint/test\s+debug\s+loops\s+to\s+implementer\s+lanes")
        self.assertRegex(orch_text, r"at\s+most\s+5\s+per\s+turn")
        self.assertRegex(orch_text, r"pilot\s+repo\s+→\s+blind\s+review\s+→\s+fold\s+findings\s+into\s+brief\s+→\s+fan\s+out")

        self.assertRegex(orch_audit_text, r"subagents?\s+only")
        self.assertRegex(orch_audit_text, r"compaction\s+threshold\s+\(subagents\)")
        self.assertRegex(models_md, r"subagent\s+warm\s+reuse\s+only")

    def test_release_skill_checks_ci_and_worktree_allowed_by_git_guard(self):
        release_text = (SKILLS_DIR / "release" / "SKILL.md").read_text()
        self.assertRegex(
            release_text,
            r"every\s+check\s+`docs/agents/checks\.md`\s+maps\s+to\s+the\s+paths\s+in\s+the\s+release\s+diff\s+has\s+run\s+green",
        )
        self.assertRegex(release_text, r"green\s+post-release\s+`main`\s+CI")
        self.assertRegex(release_text, r"<repo>/\.claude/worktrees/release-<version>")
        self.assertRegex(release_text, r"lanefather/<project>/worktrees/")
        self.assertRegex(release_text, r"mastack/worktrees/")
        self.assertRegex(release_text, r"never\s+`/tmp`")

        hooks_dir = str(ROOT / "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import git_guard  # noqa: E402

        home = pathlib.Path.home().resolve()
        repo = str(home / "example-repo")
        self.assertTrue(git_guard.allowed_worktree_target(f"{repo}/.claude/worktrees/release-1.0.0", repo))
        self.assertTrue(
            git_guard.allowed_worktree_target(str(home / ".local/state/mastack/worktrees/release-1.0.0"), repo)
        )
        self.assertTrue(
            git_guard.allowed_worktree_target(
                str(home / ".local/state/lanefather/example-repo/worktrees/release-1.0.0"), repo
            )
        )

    def test_audit_close_rule_and_friction_lint_baseline_schema(self):
        retro_text = (SKILLS_DIR / "retro" / "SKILL.md").read_text()
        batch_text = (SKILLS_DIR / "orchestrate" / "references" / "batch-verification.md").read_text()
        test_audit_text = (SKILLS_DIR / "test-audit" / "SKILL.md").read_text()
        friction_audit_text = (SKILLS_DIR / "friction-audit" / "SKILL.md").read_text()

        self.assertRegex(
            retro_text,
            r"`audit`-labeled\s+ticket\s+closes\s+as\s+fixed\s+only\s+with\s+a\s+linked\s+check\s+or\s+guard\s+seen\s+to\s+bite;\s+otherwise\s+close\s+as\s+not\s+reproduced\s+or\s+declined\s+with\s+the\s+reason",
        )
        self.assertRegex(
            batch_text,
            r"`audit`-labeled\s+ticket\s+closes\s+as\s+fixed\s+only\s+with\s+a\s+linked\s+check\s+or\s+guard\s+seen\s+to\s+bite",
        )
        self.assertRegex(test_audit_text, r"\.\./retro/SKILL\.md#prove-it-bites")
        self.assertRegex(
            friction_audit_text,
            r"\{description,\s*findings:\s*\{file:\s*\{rule:\s*\{count,\s*reason\}\}\}\}",
        )
        self.assertNotIn("`category`, `component`, `remove`", friction_audit_text)


if __name__ == "__main__":
    unittest.main()
