---
name: blind-review
description: Use whenever asked to review a branch, diff or change or to check it before a merge or release ("is this safe to ship"), what it could break (blast radius), and before shipping a large change. Load it before reading the diff; it decides who reviews and how deeply. Finding why something broke or listing what a branch holds is not a review.
---

# Blind review

## Set up

1. **Fixed point.** Resolve base SHA/branch/tag; confirm `git diff <base>...HEAD`
   is non-empty.
2. **Spec.** The issue, spec, or brief answered. None: skip the spec pass,
   say so, write `Spec: None`, and ask the single `Pass: standards` brief for
   Part 2 and Part 3 too, which the spec reviewer otherwise answers.
3. **Standards.** The baselines are in the brief every reviewer reads
   ([Standards](references/reviewer-brief.md#standards)); pass only what it
   cannot know: where this project keeps its own rules.
   **Oracles:** in a repository with oracle suites, pass
   [oracles](../tdd/references/oracles.md) with every non-exempt review, and
   the project's oracle review guide when `docs/agents/checks.md` names one.
   Only the reviewer reads the diff closely enough to tell whether it decides
   between orders of events.
4. **Reviewer.** Use the Review model in `docs/agents/checks.md`, else run
   `<this skill's directory>/scripts/role review --against <implementer>` for
   each pass (excludes only the implementer model; a pin or the next table choice
   takes it), or `scripts/role review --pair --against <implementer>` for
   two-model panels (which automatically prefers a cross-family pair; never
   read `models.toml` by eye — only `role` evaluates local pins,
   `active_families`, and cooldowns).
   Launch per [orchestrate Launch](../orchestrate/SKILL.md#launch) and include
   its note in the report.
5. **Depth.** Choose before review and state depth + why in the report
   (`docs/agents/checks.md` overrides):
   - **None (exempt):** mechanical docs, generated files, or renames with zero
     remaining hits of the old name across code, strings, config, and docs
     (changelogs and release history excepted); owner-decided look with a guard
     (cite owner quote/date or guard); non-shipped tooling; tiny CI/config
     tweaks (never exempt diffs touching oracle law files).
   - **Both passes (default):** every other diff, one reviewer for `Pass: spec`
     and a separate one for `Pass: standards`, in parallel.
   - **Both passes, two models each:** risky surfaces (migrations, auth, money,
     deletion, process signals, releasing shared holds, HTML/SVG sinks,
     server-side URL fetches (SSRF)).
6. **Unit.** One contract per review: one subsystem, <= ~20 files or 1,500
   changed lines. Split larger diffs by subsystem into parallel reviews (each
   gets full file list and shared seams). Batch small unreviewed changes of one
   subsystem into one diff. When doc/changelog claims need mechanical
   verification, the **coordinator** spawns a flat sibling `scout` pass beside
   the reviewer. A second reviewer of the same pass must be a different model, not
   a repeat run.

## Review blind

Pass only the diff command (or diff file), spec, standards, and any `Least sure`
places as open questions — never the rest of the implementer's report or its
assurances. Reviewers are read-only, run no gates,
and use `0` subagents (`depth <= 1`): never spawn child subagents; batch
parallel whole-file reads of changed files and immediate callers first-hand.
Each reviewer context runs one pass, never merged or reranked with another, and
its brief names that pass (a reviewer told no pass runs spec only):

- `Pass: spec`: missing, partial, unasked, or wrong behavior, quoting the spec
  line.
- `Pass: standards`: violations of the Standards baselines and the project's own
  rules.

Include [references/reviewer-brief.md](references/reviewer-brief.md) in every
brief.
Return concise markdown findings (or use T3 `delegate_task` `outputSchema` when
structured output is useful). When `docs/agents/publishing.md` names a review
stamp command, run it on the reviewed tip after dispositioning findings.

## One round of fixes

Triage findings as soon as review finishes while the diff is fresh. Disposition
every finding before promotion or release: `fixed: <commit>`, `ticket: <link>`,
or `rejected: <reason>` (wrong premise, out of scope, or falsifier passes).

**What holds a merge:** an open `P0` or `P1`, nothing else. Their fix round also
fixes the `P2`s. With only `P2`s left there is no round: file each
(`<orchestrate skill's directory>/scripts/garden add`) and merge. At 10 open
`garden` issues in a repository, the next lane there clears some first.

Take one fix round only. A new reviewer always finds something new, so the fix
round gets no second full review, the structural rewrite below aside: on a
stray one, mark findings `rejected: fix round,
not reviewed again (one review per change)`, except a `P0` the coordinator
verified by running its falsifier and seeing it fail.

The fix round is looked at once more when it touches a risky surface (as listed
under Depth in [Set up](#set-up)), and always in
[orchestrated lanes](../orchestrate/SKILL.md#run). What it changed decides how:

- **Localized fixes: a fix check.** Send the fix diff alone back to the same
  reviewer, each pass its own findings (a fresh run of the same model with its
  findings, when the session is gone). It answers two questions: is each finding
  resolved, and did a fix break something? Nothing else is a finding.
- **Structural rewrite** (new module, new oracle law, changed lifecycle or state
  machine): **a fresh blind review** of `<base>...HEAD`, without the earlier
  findings. Nobody has reviewed that code, and a reviewer anchored on old
  findings glosses over new defects. Its findings are normal ones: triage them.

Either way, fix what it confirms once, run the falsifiers, and stop: there is no
third look.

Start each fix by running the finding's falsifier as a failing test; if it
passes, reject with that test. A confirmed finding with `missed_by: oracle`
owes its law per [oracles](../tdd/references/oracles.md). At triage, not
Finish, apply [retro's escalation threshold](../retro/SKILL.md#classify-each-finding)
to each confirmed `fix_layer: owned-pkg` finding: file or link one issue in the
owning repo (`ticket: <link>`). Leads are not findings: triage `Garden` items per
[garden](../orchestrate/references/garden.md#triage) and filter
unresolved choices through [Owner's decisions](#owners-decisions).

## Owner's decisions

Before escalating a finding, lead, or question, search in authority order (use a
`scout` if wider than a few greps):

1. Project docs, `AGENTS.md`, glossary, and ADRs (`docs/agents/domain.md`).
2. Tracker, PR threads, `git log`, and `git blame` (owner commit = decision;
   agent commit = not).
3. Run `<this skill's directory>/scripts/friction scan --quiet`, then
   `scripts/friction turns --grep '<words the owner would use>' [--project <repo>]`
   (the owner's own messages; try the owner's language too). An error means the
   index was not searched: say so. Check repo/feature context and freshness: a
   chat quote is fresh only if newer than the latest commit touching that path
   or contract (`git log -1 -- <path>`) and not superseded by docs or ADRs.

Then:
- **Authoritative or fresh owner decision** (doc/ADR, owner commit, or fresh
  in-context quote): apply and report in one line with citation/quote and date;
  ask only if it breaks something unseen.
- **Older or tangential chat-only remark:** propose as a default with quote and
  date, never silent binding law.
- **Agent decided or nothing found:** settle cheap, reversible in-scope defaults
  yourself (`Decisions`, one-line report). Escalate ONLY irreversible,
  auth-gated, or expensive product/contract trade-offs with options, impact,
  recommendation, and search result.

History never authorizes a push, release, publish, deletion, or spending.

## Report

Depth and why, each pass verbatim, disposition list, one summary line per pass
(count and worst severity), leads with outcomes, and owner decisions found in
history with quotes.
