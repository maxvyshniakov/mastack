#!/usr/bin/env python3
"""Mechanical pack invariants: skill metadata, frontmatter, links, line budget, doc sync, models.toml order."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
MAX_SKILL_LINES = 200
MAX_SKILL_CHARS = 10_000
MAX_SKILL_PROSE_LINE = 140
MAX_REFERENCE_LINES = 180
MAX_REFERENCE_CHARS = 9_500
MAX_STANDARDS_CHARS = 2_500
REPO_ISSUE_RE = re.compile(r"(?<!UPSTREAM\()(?<![\w/])(?!owner/|acme/)(?:[A-Za-z0-9._-]+/)?[A-Za-z0-9._-]+#\d+\b")
GITHUB_ISSUE_URL_RE = re.compile(r"https?://github\.com/(?!owner/|acme/)[^/\s]+/[^/\s]+/issues/\d+")
MD_LINK_RE = re.compile(r"\]\(([^)#]+)(?:#[^)]+)?\)")
MD_ANCHOR_RE = re.compile(r"\]\(([^)#\s]*)#([^)\s]+)\)")
SKILLS_LINE_RE = re.compile(
    r"(?m)(?:^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?|`)Skills:(?:\*\*)?[ \t]*"
    r"(?:<[^>]*?\be\.g\.(?P<examples>[^;>]*)|(?P<names>(?:`[\w-]+`|[^`<\n])*))"
)
GARDEN_RE = re.compile(r"\bGarden\b")
NUMERIC_CAP_RE = re.compile(
    r"\b\d+\s*[–-]\s*\d+\b(?! ticket)|(?:<=|≤)\s*`?\d"
    r"|\b(?:at most|up to|no more than|max(?:imum)?(?: of)?)\s+`?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b",
    re.IGNORECASE,
)


def garden_caps(text: str) -> list[str]:
    """Numeric caps in a paragraph or list item that names Garden, or in the paragraph that introduces its list."""
    caps, intro = [], ""
    item_re = re.compile(r"\s*(?:[-*]|\d+\.)\s")
    blocks: list[str] = []
    for block in re.split(r"\n[ \t]*\n|\n(?=\s*(?:[-*]|\d+\.)\s|#)", text):
        # An indented paragraph after a list item still belongs to it.
        if blocks and item_re.match(blocks[-1]) and re.match(r"[ \t]+\S", block) and not item_re.match(block):
            blocks[-1] += "\n" + block
        else:
            blocks.append(block)
    for block in blocks:
        if not item_re.match(block):
            intro = block
        if GARDEN_RE.search(block):
            caps += [m.group(0) for part in {block, intro} for m in NUMERIC_CAP_RE.finditer(part)]
    return caps


STANDARDS_RE = re.compile(r"^<!-- standards:begin -->\n.*?^<!-- standards:end -->$", re.DOTALL | re.MULTILINE)
STANDARDS_ANCHORS = (
    "tombstones", "try/catch", "zero times", "UPSTREAM(...)",
    "sibling", "host refusal", "writing back", "try/finally", "atomic rename", "[dir]",
    "every path", "monotonic", "Fixes #N",
)


def standards_problems(reviewer: str, implementer: str) -> list[str]:
    """Why the two briefs do not carry one and the same Standards block; empty when they do."""
    problems, blocks = [], []
    for name, text in (("reviewer-brief.md", reviewer), ("implementer.md", implementer)):
        found = STANDARDS_RE.findall(text)
        if len(found) != 1:
            problems.append(f"{name}: {len(found)} standards blocks, expected 1")
            continue
        blocks.append(found[0])
        problems += [f"{name}: standards block misses {word!r}" for word in STANDARDS_ANCHORS if word not in found[0]]
        if len(found[0]) > MAX_STANDARDS_CHARS:
            problems.append(
                f"{name}: standards block has {len(found[0])} chars (limit {MAX_STANDARDS_CHARS}); "
                "replace or merge a rule, or move it into a check, instead of adding one"
            )
    if len(blocks) == 2 and blocks[0] != blocks[1]:
        problems.append("standards blocks differ: copy the one in reviewer-brief.md into implementer.md")
    return problems


def reference_problems(text: str) -> list[str]:
    """Why a skill reference is over its size budget; empty when it fits."""
    problems = []
    if (lines := len(text.splitlines())) > MAX_REFERENCE_LINES:
        problems.append(f"{lines} lines (limit {MAX_REFERENCE_LINES}); cut it or split off a branch-only reference")
    if len(text) > MAX_REFERENCE_CHARS:
        problems.append(f"{len(text)} chars (limit {MAX_REFERENCE_CHARS}); cut it or split off a branch-only reference")
    return problems


def snippet_problems(text: str, roles: set[str]) -> list[str]:
    """What is wrong with the global AGENTS.md snippet: its sections, or the roles it lists against models.toml's."""
    problems = []
    if (headings := re.findall(r"(?m)^#+ (.*)$", text)) != ["Model Routing", "Execution Floor"]:
        problems.append(f"sections {headings}")
    listed = set(re.findall(r"`([\w-]+)` \(", text.partition("Roles:")[2].partition("\n")[0]))
    if listed != roles:
        problems.append(f"roles: extra={sorted(listed - roles)}, missing={sorted(roles - listed)}")
    return problems


def skill_doc_problems(skills_dir: pathlib.Path) -> list[str]:
    """Every Markdown file below `skills_dir` that is in the wrong place or over its budget."""
    problems = []
    for path in sorted(skills_dir.rglob("*.md")):
        doc = path.relative_to(skills_dir)
        if len(doc.parts) == 2 and doc.name == "SKILL.md":
            continue
        if len(doc.parts) != 3 or doc.parts[1] != "references" or doc.name == "SKILL.md":
            problems.append(f"{doc}: not at <skill>/references/<name>.md; no size budget covers it there")
        problems += [f"{doc}: {problem}" for problem in reference_problems(path.read_text())]
    return problems


def unknown_skill_names(text: str, known: set[str]) -> list[str]:
    """The names in `Skills:` lines and examples of `text` that are not in `known`. Of a <placeholder>, only what
    follows its "e.g." is a name."""
    names = [name.strip(" \t\n`*.") for match in SKILLS_LINE_RE.finditer(text)
             for name in (match["examples"] or match["names"] or "").split(",")]
    return [name for name in names if name and name not in known]


def heading_slugs(text: str) -> set[str]:
    """GitHub's anchors for the headings of a Markdown file, fenced blocks aside."""
    slugs: set[str] = set()
    for title in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*$", re.sub(r"(?ms)^\s*```.*?^\s*```", "", text)):
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        n, unique = 0, slug
        while unique in slugs:
            n += 1
            unique = f"{slug}-{n}"
        slugs.add(unique)
    return slugs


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

    def test_local_markdown_anchors_inside_skills_name_a_heading(self):
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            for target, anchor in MD_ANCHOR_RE.findall(path.read_text()):
                linked = (path.parent / target).resolve() if target else path
                if "://" in target or linked.suffix != ".md" or not linked.is_file():
                    continue
                with self.subTest(f"{path.relative_to(ROOT)} -> {target}#{anchor}"):
                    self.assertIn(anchor, heading_slugs(linked.read_text()), "anchor names no heading")

    def test_heading_slugs_follow_github(self):
        text = "# One round\n## Owner's decisions\n## A (b & c)\n## One round\n```sh\n# not one\n```\n"
        self.assertEqual(heading_slugs(text), {"one-round", "owners-decisions", "a-b--c", "one-round-1"})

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
        self.assertEqual(set(table["roles"]), {"implement", "review", "review-ui", "architect", "research", "scout"})
        for role_name, entry in table["roles"].items():
            self.assertNotIn("only_families", entry, f"{role_name} should not use retired only_families")
            for choice in entry["choices"]:
                self.assertNotIn("when", choice, f"{role_name} should not use retired when conditions")

    def test_global_agents_snippet_lists_the_roles_of_models_toml(self):
        roles = set(tomllib.loads((ROOT / "models.toml").read_text())["roles"])
        text = (ROOT / "docs" / "global-agents.md").read_text()
        self.assertEqual([], snippet_problems(text, roles))
        self.assertEqual(["roles: extra=['scout'], missing=['judge']"],
                         snippet_problems(text, roles - {"scout"} | {"judge"}))
        self.assertEqual(["sections ['Model Routing']"], snippet_problems(text.partition("## Execution")[0], roles))

    def test_models_md_names_every_model_used_in_roles(self):
        table = tomllib.loads((ROOT / "models.toml").read_text())
        models_md = (ROOT / "models.md").read_text().lower()
        used = {choice["model"].lower() for role in table["roles"].values() for choice in role["choices"]}
        for alias in sorted(used):
            with self.subTest(alias=alias):
                self.assertIn(alias, models_md, f"model {alias!r} used in models.toml is missing from models.md")

    def test_scout_policy_is_canonical_in_models_md_and_zero_subagent_roles_are_bounded(self):
        models_md = (ROOT / "models.md").read_text()
        self.assertGreaterEqual(len(set(re.findall(r"\bTier [123]\b", models_md))), 3, "models.md must define Tiers 1-3")

        tier_re = re.compile(r"\bTier [123]\b")
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            self.assertIsNone(
                tier_re.search(path.read_text()),
                f"{path.relative_to(ROOT)} duplicates Tier 1/2/3 taxonomy from models.md",
            )

        # Zero-subagent roles state explicit 0-subagent/scout bound and depth <= 1.
        zero_subagent_re = re.compile(r"`?0`?\s+(?:child\s+|sub-)?(?:subagents?|scouts?)")
        for rel in ("blind-review/SKILL.md", "blind-review/references/reviewer-brief.md", "critique/SKILL.md"):
            text = (SKILLS_DIR / rel).read_text()
            self.assertIsNotNone(zero_subagent_re.search(text), f"{rel} missing 0-subagent bound")
            self.assertRegex(text, r"depth\s*<=\s*1", f"{rel} missing depth <= 1")

    def test_audit_skills_and_security_docs_match_producers_and_eval_flags(self):
        # audit and retro tag filed issues with `audit`.
        for rel in ("audit/SKILL.md", "retro/SKILL.md"):
            self.assertRegex((SKILLS_DIR / rel).read_text(), r"`audit`\s+label", f"{rel} missing `audit` label rule")

        # Backticked *_pct / *_share health fields cited in audit must match real producer keys.
        known_health_fields = {
            "unattributed_wu_pct",
            "unknown_cache_miss_pct",
            "unknown_cache_miss_wu_pct",
            "promoted_without_finished_review_share",
        }
        audit_text = (SKILLS_DIR / "audit" / "SKILL.md").read_text()
        cited = set(re.findall(r"`([a-z0-9_]+_(?:pct|share))`", audit_text))
        self.assertTrue(cited, "audit/SKILL.md must cite producer partial-coverage fields")
        self.assertEqual(cited - known_health_fields, set(), f"unknown producer health fields cited: {cited - known_health_fields}")

        # If bin/eval uses --dangerously-skip-permissions, SECURITY.md and evals/README.md must disclose it.
        if "--dangerously-skip-permissions" in (ROOT / "bin" / "eval").read_text():
            for doc in (ROOT / "SECURITY.md", ROOT / "evals" / "README.md"):
                self.assertIn("--dangerously-skip-permissions", doc.read_text(), f"{doc.name} must disclose skip-permissions flag")

    def test_orchestration_coordinator_scope_burst_cap_and_pilot_rule(self):
        orch_text = (SKILLS_DIR / "orchestrate" / "SKILL.md").read_text()
        models_md = (ROOT / "models.md").read_text()

        self.assertRegex(orch_text, r"Run\s+the\s+coordinator\s+at\s+`medium`")
        self.assertRegex(orch_text, r"Route\s+code\s+edits\s+and\s+failing\s+build/lint/test\s+debug\s+loops\s+to\s+implementers")
        self.assertRegex(orch_text, r"at\s+most\s+5\s+per\s+turn")
        self.assertRegex(orch_text, r"pilot\s+repo\s+→\s+blind\s+review\s+→\s+fold\s+findings\s+into\s+brief\s+→\s+fan\s+out")
        self.assertRegex(
            models_md,
            r"prefer\s+a\s+manual\s+`/compact`\s+or\s+`/handoff`\s+at\s+batch\s+boundaries\s+rather\s+than\s+forced\s+mid-flight\s+resets",
        )

    def test_release_skill_checks_ci_and_worktree_allowed_by_git_guard(self):
        release_text = (SKILLS_DIR / "release" / "SKILL.md").read_text()
        self.assertRegex(
            release_text,
            r"every\s+check\s+`docs/agents/checks\.md`\s+maps\s+to\s+the\s+paths\s+in\s+the\s+release\s+diff\s+has\s+run\s+green",
        )
        self.assertRegex(release_text, r"green\s+post-release\s+`main`\s+CI")
        self.assertRegex(release_text, r"mastack/worktrees/<repo>/release-<version>")
        self.assertRegex(release_text, r"never\s+`/tmp`")

        hooks_dir = str(ROOT / "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import git_guard  # noqa: E402

        home = pathlib.Path.home().resolve()
        repo = str(home / "example-repo")
        self.assertTrue(git_guard.allowed_worktree_target(f"{repo}/.claude/worktrees/release-1.0.0", repo))
        self.assertTrue(
            git_guard.allowed_worktree_target(str(home / ".local/state/mastack/worktrees/example-repo/release-1.0.0"), repo)
        )
        self.assertTrue(
            git_guard.allowed_worktree_target(
                str(home / ".local/state/lanefather/example-repo/worktrees/release-1.0.0"), repo
            )
        )

    def test_audit_close_rule_and_retro_lint_baseline_schema(self):
        retro_text = (SKILLS_DIR / "retro" / "SKILL.md").read_text()
        batch_text = (SKILLS_DIR / "orchestrate" / "references" / "batch-verification.md").read_text()
        audit_text = (SKILLS_DIR / "audit" / "SKILL.md").read_text()

        self.assertRegex(
            retro_text,
            r"`audit`-labeled\s+ticket\s+closes\s+as\s+fixed\s+only\s+with\s+a\s+linked\s+check\s+or\s+guard\s+seen\s+to\s+bite;\s+otherwise\s+close\s+as\s+not\s+reproduced\s+or\s+declined\s+with\s+the\s+reason",
        )
        self.assertRegex(
            batch_text,
            r"`audit`-labeled\s+ticket\s+closes\s+as\s+fixed\s+only\s+with\s+a\s+linked\s+check\s+or\s+guard\s+seen\s+to\s+bite",
        )
        self.assertRegex(audit_text, r"\.\./retro/SKILL\.md#prove-it-bites")
        self.assertRegex(
            retro_text,
            r"\{description,\s*findings:\s*\{file:\s*\{rule:\s*\{count,\s*reason\}\}\}\}",
        )
        self.assertNotIn("`category`, `component`, `remove`", retro_text)

    def test_garden_share_one_contract_without_a_numeric_cap(self):
        contract = (SKILLS_DIR / "orchestrate" / "references" / "garden.md").resolve()
        for path in sorted(SKILLS_DIR.rglob("*.md")):
            text = path.read_text()
            self.assertNotRegex(
                text,
                re.compile(r"\bfollow-ups?\b", re.IGNORECASE),
                f"{path.relative_to(ROOT)}: the field is called Garden",
            )
            if not GARDEN_RE.search(text):
                continue
            with self.subTest(str(path.relative_to(ROOT))):
                if path.resolve() != contract:
                    targets = {(path.parent / target).resolve() for target in MD_LINK_RE.findall(text)}
                    self.assertIn(contract, targets, "names Garden without a link to garden.md")
                self.assertEqual(garden_caps(text), [], "numeric cap beside Garden")

    def test_garden_cap_check_bites(self):
        for capped in (
            "- **Garden**: 0–3 leads",
            "- `Garden:` up to 3 leads",
            "- `Garden:` what you saw\n\n  Name at most three.",
            "At most five items, ids `W1`.\n\n- **Garden**: leads",
        ):
            self.assertTrue(garden_caps(capped), capped)
        self.assertEqual(garden_caps("- `Least sure:` up to 3 calls\n- `Garden:` what you saw"), [])
        self.assertEqual(garden_caps("- `Garden:` what you saw\n\nRun up to 3 checks."), [])

    def test_reviewer_and_implementer_share_one_standards_block(self):
        reviewer = (SKILLS_DIR / "blind-review" / "references" / "reviewer-brief.md").read_text()
        implementer = (SKILLS_DIR / "orchestrate" / "references" / "implementer.md").read_text()
        self.assertEqual(standards_problems(reviewer, implementer), [])

    def test_standards_block_check_bites(self):
        block = f"<!-- standards:begin -->\n- {', '.join(STANDARDS_ANCHORS)}.\n<!-- standards:end -->\n"
        self.assertEqual(standards_problems(f"Reviewer.\n\n{block}", f"Implementer.\n\n{block}\nMore.\n"), [])
        for what, drifted in (
            ("one character", block.replace("zero times, ", "zero times; ")),
            ("missing block", "No block.\n"),
            ("empty block", "<!-- standards:begin -->\n<!-- standards:end -->\n"),
            ("second block", block + block),
        ):
            with self.subTest(what):
                self.assertNotEqual(standards_problems(block, drifted), [])
        for word in STANDARDS_ANCHORS:
            with self.subTest(word):
                without = block.replace(word, "")
                self.assertNotEqual(standards_problems(without, without), [])

    def test_standards_block_over_its_cap_fails(self):
        block = f"<!-- standards:begin -->\n- {', '.join(STANDARDS_ANCHORS)}.\n<!-- standards:end -->"
        at_cap = block.replace(".\n<!--", "." + "x" * (2_500 - len(block)) + "\n<!--")
        self.assertEqual(standards_problems(at_cap, at_cap), [])
        over = at_cap.replace("x\n<!--", "xx\n<!--")
        self.assertEqual(
            [p.split(";")[0] for p in standards_problems(over, over)],
            [f"{name}: standards block has 2501 chars (limit 2500)" for name in ("reviewer-brief.md", "implementer.md")],
        )

    def test_every_skill_doc_is_a_reference_within_its_budget(self):
        self.assertEqual(skill_doc_problems(SKILLS_DIR), [])

    def test_a_skill_doc_outside_references_or_over_budget_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            skills = pathlib.Path(directory)
            for name, text in (
                ("a/SKILL.md", "x"),
                ("a/references/fits.md", "x"),
                ("a/references/long.md", "x\n" * 181),
                ("a/references/sub/extra.md", "x"),
                ("a/references/SKILL.md", "x"),
                ("a/extra.md", "x"),
                ("extra.md", "x"),
            ):
                path = skills / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            self.assertEqual(
                [problem.split(";")[0] for problem in skill_doc_problems(skills)],
                [
                    "a/extra.md: not at <skill>/references/<name>.md",
                    "a/references/SKILL.md: not at <skill>/references/<name>.md",
                    "a/references/long.md: 181 lines (limit 180)",
                    "a/references/sub/extra.md: not at <skill>/references/<name>.md",
                    "extra.md: not at <skill>/references/<name>.md",
                ],
            )

    def test_skills_lines_name_only_skills_of_this_pack(self):
        known = {skill.name for skill in self.skills()}
        for path in [*sorted(SKILLS_DIR.rglob("*.md")), ROOT / "README.md"]:
            with self.subTest(str(path.relative_to(ROOT))):
                self.assertEqual(unknown_skill_names(path.read_text(), known), [])

    def test_a_skills_line_with_an_unknown_name_fails(self):
        for text, unknown in (
            ("Skills: debug, debugg", ["debugg"]),
            ("- **Skills:** `tdd`, nope.", ["nope"]),
            ("a header line `Skills: debug, nope` puts", ["nope"]),
            ("   Skills: <skill names, e.g. debug, nope, tdd; omit when empty>", ["nope"]),
            ("Skills: debug, <more names>", []),
            ("Skills: <skill names>", []),
            ("Keep `Skills:` within the first five lines", []),
        ):
            with self.subTest(text):
                self.assertEqual(unknown_skill_names(text, {"debug", "tdd"}), unknown)

    def test_reference_over_its_budget_fails(self):
        for what, text, expected in (
            ("at the line cap", "x\n" * 180, []),
            ("at the char cap", "x" * 9_500, []),
            ("one line over", "x\n" * 181, ["181 lines (limit 180)"]),
            ("one char over", "x" * 9_501, ["9501 chars (limit 9500)"]),
        ):
            with self.subTest(what):
                self.assertEqual([p.split(";")[0] for p in reference_problems(text)], expected)

    def test_contract_names_every_skill_that_triages_garden_and_the_label(self):
        row = next(
            line for line in (ROOT / "CONTRACT.md").read_text().splitlines()
            if line.startswith("| `docs/agents/issue-tracker.md` |")
        )
        readers = set(re.findall(r"`([a-z-]+)`", row.split("|")[2]))
        triagers = {
            s.name
            for s in self.skills()
            if any("garden.md#triage" in p.read_text() for p in s.rglob("*.md"))
        }
        self.assertIn("review-ui", triagers)
        self.assertIn("orchestrate", triagers)
        self.assertEqual(triagers - readers, set(), "CONTRACT.md issue-tracker.md row misses skills that file garden issues")
        labels = re.search(r"(?m)^- Labels:.*$", (ROOT / "docs/agents/issue-tracker.md").read_text())
        self.assertIn("`garden`", labels.group(0), "docs/agents/issue-tracker.md misses the garden label")


if __name__ == "__main__":
    unittest.main()
