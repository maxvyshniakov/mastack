#!/usr/bin/env python3
"""Mechanical pack invariants: skill metadata, frontmatter, links, line budget, doc sync, models.toml order."""
from __future__ import annotations

import pathlib
import re
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
MAX_SKILL_LINES = 200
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
                self.assertLessEqual(len(lines), MAX_SKILL_LINES,
                                     f"{skill.name}/SKILL.md has {len(lines)} lines (limit {MAX_SKILL_LINES})")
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

    def test_models_toml_review_cross_family_precedes_same_family_fallback(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        seen_unconditional = False
        for choice in table["roles"]["review"]["choices"]:
            when = choice.get("when") or {}
            if when.get("not_family"):
                self.assertFalse(seen_unconditional,
                                 f"not_family choice {choice['model']} appears below unconditional fallback")
            elif not when:
                seen_unconditional = True

    def test_models_md_names_every_model_used_in_roles(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        models_md = (ROOT / "models.md").read_text().lower()
        used = {choice["model"].lower() for role in table["roles"].values() for choice in role["choices"]}
        for alias in sorted(used):
            with self.subTest(alias=alias):
                self.assertIn(alias, models_md, f"model {alias!r} used in models.toml is missing from models.md")

    def test_scout_policy_is_canonical_in_models_md_and_bounds_stay_inline(self):
        models_md = (ROOT / "models.md").read_text()
        for marker in ("Tier 1", "Tier 2", "Tier 3", "Pointer-only"):
            self.assertIn(marker, models_md, f"models.md missing {marker!r}")

        tier_re = re.compile(r"\bTier [123]\b")
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            self.assertIsNone(
                tier_re.search(path.read_text()),
                f"{path.relative_to(ROOT)} duplicates Tier 1/2/3 taxonomy from models.md",
            )

        orch = (SKILLS_DIR / "orchestrate" / "SKILL.md").read_text()
        for marker in ("reset_context_tokens", "max_turns_before_handoff", "depth <= 1", "<= 15", "2,500", "--record"):
            self.assertIn(marker, orch, f"orchestrate/SKILL.md missing {marker!r}")

        impl = (SKILLS_DIR / "orchestrate" / "references" / "implementer.md").read_text()
        for marker in ("reset_context_tokens", "max_turns_before_handoff", "whole-file reads"):
            self.assertIn(marker, impl, f"implementer.md missing {marker!r}")
        self.assertNotIn("read only needed line ranges", impl.lower())

        xrev = (SKILLS_DIR / "cross-review" / "SKILL.md").read_text()
        for marker in ("depth <= 1", "--record", "--pair", "scripts/friction scan --quiet"):
            self.assertIn(marker, xrev, f"cross-review/SKILL.md missing {marker!r}")

        rbrief = (SKILLS_DIR / "cross-review" / "references" / "reviewer-brief.md").read_text()
        for marker in ("depth <= 1", "whole-file reads", "--record", '"findings"', '"verdict"', '"falsifier"'):
            self.assertIn(marker, rbrief, f"reviewer-brief.md missing {marker!r}")
        self.assertNotIn("Read (line ranges)", rbrief)
        self.assertNotIn("**Table.**", rbrief)

        critique = (SKILLS_DIR / "critique" / "SKILL.md").read_text()
        for marker in ("critique --pair", "depth <= 1"):
            self.assertIn(marker, critique, f"critique/SKILL.md missing {marker!r}")

        audit = (SKILLS_DIR / "orchestration-audit" / "SKILL.md").read_text()
        for marker in ("depth <= 1", "<= 15", "2,500", "reset_context_tokens"):
            self.assertIn(marker, audit, f"orchestration-audit/SKILL.md missing {marker!r}")


if __name__ == "__main__":
    unittest.main()
