---
name: orchestrate
description: Use when orchestrating 2+ parallel implementer agents (multi-ticket batches, multi-repo upgrades/migrations, or when asked to orchestrate / "оркестрировать"). One worktree per lane, blind independent review, one writer for the main branches.
---

# Orchestrate

For single-worktree interactive iteration or tightly coupled tweaks, use
[iterate](../iterate/SKILL.md) instead.

Read `docs/agents/orchestration.md`, `docs/agents/publishing.md`,
`docs/agents/checks.md`, and `docs/agents/domain.md` (`## Owned dependencies`,
when present). Report missing project files; never guess tool or publishing
policy. Orchestrate parallel work natively via T3 Code
`delegate_task(isolation: "worktree")` — or plain `git worktree` + branches
outside T3 (or for a single repo inside a multi-repo T3 workspace). Default
manual worktree path (when `docs/agents/publishing.md` names none):
`~/.local/state/mastack/worktrees/<repo>/<name>`.

## Plan

1. Read the spec and tickets with blockers. The **frontier** is open tickets
   with closed blockers. `garden` issues never join it or hold back `Finish`:
   pull those on the paths in scope with
   `<this skill's directory>/scripts/garden list --paths <globs>` and schedule
   them per [garden](references/garden.md#keep-the-garden-small). Keep an
   [accepted-requirement record](references/batch-verification.md#accepted-scope).
2. Create an integration branch in its own worktree. Only you write to it, and
   only you move the main branches (via the promote tool if one exists).
3. **Budget parallel work.** Run the coordinator at `medium`, run fewer workers
   when usage limits are low, and cap delegation bursts at **at most 5 per
   turn**. Route code edits and failing build/lint/test debug loops to
   implementers (coordinators still run checks, the batch gate/bisect, and
   trivial merge conflict resolution). Sequence overlapping file scopes; land a
   prefactor first; multi-repo migrations run
   `pilot repo → blind review → fold findings into brief → fan out`. **Batch
   small tickets** into one worker when gate cost outweighs edit size.

## Launch

Include `Role: <role>` in every launch brief so hooks
(`hooks/delegate_brief.py`, `hooks/agent_role.py`) fill default role models
and effort on launch; run `<this skill's directory>/scripts/role <role>`
explicitly when no hook runs (e.g. Codex) or for overrides
(`--against <author-model>`, `--pair`, `--family`, `--exclude-family`,
`--exclude-model`, `--harness auto|claude|t3`).
For task-shape balance in `implement`, use the default (`opus`) for migrations,
security, and cross-surface work, and `--family google` (`neon`) when fanning
out fast localized fixes or refactors.
When the owner chooses or changes role models in a session (unless explicitly
"only for this task"), persist them via
`scripts/role --pin <role> <model> [effort]`, and report active pins
(`scripts/role --pins`).

- **Scout / Advisor (optional, read-only)**: spawn `scripts/role scout` when a
  wide read-only pointer search would bloat coordinator context, or
  `scripts/role architect` as a one-shot read-only advisor if a worker stalls on
  an architectural seam. Never spawn subagents inside `review` or `critique`.
  Detach >5–10 min SSH/provisioning commands per
  [long or remote commands](references/batch-verification.md#long-or-remote-commands).

## Run

4. **Launch implementers.** Point at the spec and tickets, never paste.
   Give each worker its base branch, expected file scope, nearby parallel
   scopes, focused check commands, and any project brief additions. Lanes run
   focused checks only; the full gate runs once, on the merged batch. Keep
   `Skills:` within the first five lines, in any role's brief: the
   `delegate_task` hook turns each name there into a `Read <path>/SKILL.md` line
   and denies an unknown one. Where no hook runs, write those lines yourself: a
   bare name rarely gets a skill read.

   ```text
   Role: implement
   Skills: <skill names, e.g. debug, browser-verify, benchmark, architecture; omit when empty>
   Tickets: <links, in order>. Spec: <link>.
   Base: <integration branch>. Scope: <paths/globs>.
   Nearby work: <worker: paths>, ...
   Focused checks: <scripts and filters for what this changes>
   Hand back: commit, green focused checks, return concise report and stop.
   Read <this skill's directory>/references/implementer.md, then:
   <project brief additions>.
   ```

5. **Check and review before merge.** On hand-back (committed tree, green
   focused checks), run [blind-review](../blind-review/SKILL.md#one-round-of-fixes)
   on `<base>...HEAD`, two reviewers by default, one per `Pass:`:

   ```text
   Role: review
   Pass: <spec | standards>
   Diff: <command or /tmp/review-<id>.diff>. Spec: <ticket text or link>.
   Gates already run: <checks>. Project standards: <paths>.
   Open questions: <`Least sure` places; a behavior lane's `Red: none`>
   Read <blind-review skill directory>/references/reviewer-brief.md, then review.
   ```

   Pass nothing else of the implementer's report. `Red: none` goes in as an open
   question ("no test was seen failing without this change"): a doubt keeps the
   review blind, an assurance does not. Diffs touching oracle suites or code
   they own are never review-exempt; pass what
   [Set up](../blind-review/SKILL.md#set-up) names for them. Triage findings on
   arrival and send check failures plus
   valid findings once to the implementer (the same worker if still fresh, else
   a fresh one with findings and diff). It fixes, the fix round is looked at once
   ([how](../blind-review/SKILL.md#one-round-of-fixes)), the final check runs
   once, and you merge:
   - **Localized:** send the fix diff to the same reviewer thread
     (`t3_thread_send`) for the fix check.
   - **Structural:** launch a fresh blind review of `<base>...HEAD`, without the
     earlier findings.

   Wait for completion notices; never poll.
6. **Merge** when checks are green and every finding is dispositioned (`fixed:`,
   `rejected:`, or `ticket:` for a `P2`, per
   [what holds a merge](../blind-review/SKILL.md#one-round-of-fixes)):
   - Merge the latest integration tip into the worker branch (or rebase cleanly)
     before running the final check, then merge into integration. Route red
     checks to the breaking worker; resolve trivial conflicts yourself, real
     ones in the worker branch.
   - Workers write `Refs #N` in branch commits; end the merge message with
     `Fixes #N` when complete, or `Refs #N` and comment what remains for
     partial work. Routine project-tracker bookkeeping needs no permission.
   - Findings on a branch merged without review: see
     [unreviewed merged branches](references/batch-verification.md#unreviewed-merged-branches).
   - Remove finished worktrees once merged so they do not fill disk: for T3
     worktree bundles (`~/.t3/worktrees/<workspace>/<id>/`) or linked
     worktrees, run `<this skill's directory>/scripts/worktree-gc <path>`
     (verifies clean + merged + idle across every repo in the bundle, runs
     `git worktree remove` + `git branch -d`, and leaves T3 threads intact).
7. **Recompute the frontier** after every merge and launch ready tickets, finished
   lanes first. At most 4 lanes build or fix at once on the machine, other
   coordinators' included.

## Batch

**UI first.** If the batch diff changes anything a person sees (screens, styles,
UI packages), run [review-ui](../review-ui/SKILL.md) on the assembled tip before
the gate and again on screens changed after it. Promote only an `approved` tip
with every finding and `Garden` item dispositioned (`fixed:`/`ticket:`/`rejected:`).

8. **Gate once per batch** on the batch tip (not per ticket). Triage a red gate
   per [push](../push/SKILL.md#red-check) before any rerun; bisect a suite the
   batch broke across merges. Run the review stamp command on the reviewed tip when
   `docs/agents/publishing.md` names one. Move to the everyday branch
   only when green and all reviews are resolved, per
   `docs/agents/publishing.md` ([push](../push/SKILL.md)). When no gate of this
   repository runs or queues, promote every reviewed lane that is ready, be it
   one; never wait for more. After promoting changed oracle-owned code, run the
   [gap scan](../tdd/references/oracles.md#after-the-merge) in the background.
   Report in one line (no owner wait unless `publishing.md` says so), and **immediately
   recompute the frontier for the next wave** while ready tickets remain.
   Between major batches, if the coordinator context has grown past ~200k
   tokens, suggest a `/compact` or `/handoff` to avoid re-reading a bloated
   context on every turn.
   Release branches, releases, guarded publishes, another project's tracker, and
   premature closes remain owner-authorized per `publishing.md` and
   [release](../release/SKILL.md). Cross-cutting migrations use
   [collect-all verification](references/batch-verification.md#cross-cutting-verification).
9. **Questions.** Filter every implementer `Questions` item and reviewer lead
   through [Owner's decisions](../blind-review/SKILL.md#owners-decisions) —
   never copy reviewer leads mechanically into a questions list; record owner
   answers on the spec issue.
10. **After a limit stop**, resume only agents one step from done; commit the
    rest as WIP on their branch and restart fresh.

## Finish

Enter `Finish` only when the ready frontier is empty, remaining tickets are
owner-blocked, or the user stops — not after one batch. Reconcile
tickets and accepted requirements with commits and checks,
[read back tracker changes](references/batch-verification.md#tracker-readback),
route non-code report items (`Least sure`, `Decisions`, `Garden`,
`Upstream`, `missed_by`/`fix_layer`) per
[finish routing](references/batch-verification.md#finish-routing), and clean up
branches and worktrees (`<this skill's directory>/scripts/worktree-gc --prune`
plus [cleanup](../cleanup/SKILL.md)).
