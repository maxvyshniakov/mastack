---
name: orchestrate
description: Use when asked to orchestrate, run implement-spec, or build several tickets in parallel with implementer agents. One worktree lane per ticket chain, blind cross-model review, one writer for the main branches.
---

# Orchestrate

A **lane** is a registered unit of work with path **claims** in its own
worktree; Slotfather leases capacity only for executions.

Read `docs/agents/orchestration.md` and `docs/agents/domain.md` (`## Owned
dependencies`, when present). Report missing project files; never guess tool or
publishing policy. Drive steps via the lane tool when present, else worktrees,
branches, `gh`, and notes. Default worktree path (when
`docs/agents/publishing.md` names none): `<repo>/.claude/worktrees/<name>`.

## Plan

1. Read the spec and tickets with blockers. The **frontier** is open tickets
   with closed blockers. Keep an
   [accepted-requirement record](references/batch-verification.md#accepted-scope).
2. Create an integration branch in its own worktree. Only you write to it, and
   only you move the main branches (via the promote tool if one exists).
3. **Budget lanes.** Run the coordinator at `medium`, run fewer lanes when usage
   limits are low, and cap delegation bursts at **at most 5 per turn** to avoid
   quota spikes. Reuse a warm **subagent** only within `warm_idle_minutes`
   (`50m`), `<= reset_context_tokens` (`150K` Anthropic, `185K` Google in
   `models.toml`), `< max_turns_before_handoff` (`80`), and same-code scope;
   beyond either ceiling, commit WIP and start fresh. Turn/context ceilings
   apply to subagents only — never impose a handoff ceiling or forced compaction
   on the coordinator. Route code edits and failing build/lint/test debug loops
   to implementer lanes (coordinators still run lane checks, the batch
   gate/bisect, and trivial merge conflict resolution). Sequence overlapping
   claims; land a prefactor first; multi-repo migrations run
   `pilot repo → blind review → fold findings into brief → fan out`. **Batch
   small tickets** into one lane when gate cost outweighs edit size; keep
   separate parallel lanes for substantial independent work.

## Launch

Run `<this skill's directory>/scripts/role <role>` (with
`[--harness auto|claude|t3]`, `--family`, `--exclude-family`, or `--pair` for
two-model panels) and pass its model and reasoning option on **every** launch
(implement, fix rounds, scouting). When the owner chooses or changes role models
in a session (unless explicitly "only for this task"), persist them via
`scripts/role --pin <role> <model> [effort]` so future sessions and `mastack`
updates keep them, and report active pins (`scripts/role --pins`):

- **Claude Code (`Agent`)**: pass `model` and `effort`; include `Role: <role>`
  so `hooks/agent_role.py` fills them if omitted.
- **T3 Code / Antigravity (`delegate_task`)**: set `target.model` to `id`,
  `target.options.<option>` to `effort`, and include `Role: <role>` in `task`.
  Claude Code hooks only fire on Claude-backed sessions (not Antigravity), so
  enforce model/option selection, batched whole-file reads, and bounded output
  via the brief.
- **Scouting, Specifier, and Advisor:** read
  [specifier-and-scouting.md](references/specifier-and-scouting.md) before
  launching. Scouts run `scripts/role scout` (`1–3` pointer-only scouts on wide
  `specify`, `<= 15` calls, `<= 2,500` chars, `depth <= 1`; `0` subagents for
  `review`/Advisor/`critique`; `scripts/role research` for standalone analytical
  probes). Pre-lane Specifier and Mid-flight Advisor run read-only
  `scripts/role specify`; detach >5–10 min SSH/provisioning commands per
  [long or remote commands](references/batch-verification.md#long-or-remote-commands).

## Run

4. **Launch lanes.** Decide the **Specifier** for every non-fix lane first: run
   it per [specifier-and-scouting.md](references/specifier-and-scouting.md) and
   save its note (for under-specified current-wave tickets spanning multiple
   layers or public/browser/a11y contracts), or write the one-line reason it is
   not needed. Register each lane with `--ticket` and `--specifier <note-file>`
   or `--no-specifier "<reason>"` (a project with `[lane] specifier = "required"`
   refuses neither; fix lanes take none) so the brief names its worktree. Point
   at spec, Specifier note (if any), and tickets; do not paste them. Pre-fill
   every command with lane id and paths so implementers never spend turns on
   `--help` or polling `lanefather list`.

   ```text
   Role: implement
   Tickets: <links, in order>. Spec: <link>.
   Specifier: <path printed by start> | none (<reason>)
   Lane <id>, registered. Base: <integration branch>. Claims: <globs>.
   Nearby lanes: <id: claims>, ...
   Worktree: <absolute path>. Branch: <lane branch>.
   Focused checks: <scripts and filters for what this lane changes>
   Check: mine | yours, once before hand-back: <lane check command>
   Hand back: commit, green focused checks (and lane check if yours), return report and stop.
   After you: I run the lane check and review together and send both results once; then I land (<land command>).
   Read <this skill's directory>/references/implementer.md, then:
   <project brief additions>. Report labels: <labels>.
   ```

5. **Check and review before land.** On hand-back (committed tree, green focused
   checks), start [blind-review](../blind-review/SKILL.md#one-round-of-fixes)
   first when Slotfather is busy or the diff is non-trivial (overlap
   `lanefather check` only when idle or review-exempt — most substantial lanes
   take a fix round). Pre-write `git diff <base>...HEAD` to
   `/tmp/review-<lane>.diff` and give the reviewer only that diff path,
   `tip`/`tree` SHA, ticket text (no `gh`), file sizes, enforced gates,
   standards, [reviewer brief](../blind-review/references/reviewer-brief.md),
   and `Least sure` places — never the lane report. Lanes touching oracle law
   files (`*oracle*.test.*`) are never review-exempt; pass the installed
   `oracles-review/SKILL.md` path and the report's `Oracle gaps` line (missing on
   oracle-owned code: back to the implementer first). Save the output (canonical
   `json` trailer) and run `lanefather review <id> --record <file> --reviewer
   <alias>` **before** committing fixes so `--mark <n> fixed:<sha>` advances
   past the reviewed commit (`--show --json` inspects without running a model).
   Triage on arrival before later lands, sending check failures and findings
   once to the same implementer if within step 3's warm window (else fresh with
   findings and diff); it fixes, final check runs once, and you land. Wait for
   notices; never poll `lanefather list`.
6. **Land** when the check is green and every finding is marked fixed or
   rejected:
   - Merge the latest integration tip into the lane **before** running the final
     `lanefather check` so the exact merge tree matches the lane receipt and
     `lanefather land` skips redundant post-merge smoke, then merge into
     integration. Route red smoke to the breaking lane; resolve trivial
     conflicts yourself, real ones in the lane.
   - End the merge message with `Fixes #N` so the ticket closes when it reaches
     the default branch. After green smoke, label the ticket `integrated`
     (create if missing) and comment merge SHA, branch, push status (never link
     an unpushed SHA), checks passed, and preview (or read Lanefather
     `[tickets]` output). Routine project-tracker bookkeeping (evidence
     comments, follow-up tickets) needs no permission.
   - For findings on **unreviewed landed lanes**, follow
     [unreviewed landed lanes](references/batch-verification.md#unreviewed-landed-lanes).
   - Run `lanefather done` once the last finding is marked so worktrees don't
     fill disk.
7. **Recompute the frontier** after every land and launch ready tickets.

## Batch

**UI first.** If the batch diff changes anything a person sees (screens, styles,
UI packages), run [ui-review](../ui-review/SKILL.md) on the assembled tip before
the gate and again on screens changed after it. Promote only an `approved` tip
with every finding and Garden item dispositioned (`fixed:`/`ticket:`/`rejected:`).

8. **Gate once per batch** on the batch tip (not per lane); bisect red suites
   across merges. Move to the everyday branch only when green and all reviews
   are resolved; push small batches (3–5 lanes) per `docs/agents/publishing.md`
   ([push](../push/SKILL.md)), report in one line (no owner wait unless
   `publishing.md` says so), and **immediately recompute the frontier for the
   next wave** while ready tickets remain. Release branches, releases, guarded
   publishes, another project's tracker, and premature closes remain
   owner-authorized per `publishing.md` and [release](../release/SKILL.md).
   Cross-cutting migrations use
   [collect-all verification](references/batch-verification.md#cross-cutting-verification).
9. **Questions.** Filter every implementer `Questions` item and reviewer lead
   through [Owner's decisions](../blind-review/SKILL.md#owners-decisions) —
   never copy reviewer `W*` leads mechanically into a questions list; record
   owner answers on the spec issue.
10. **After a limit stop**, resume only agents one step from done; commit the
    rest as WIP on their branch and restart fresh.

## Finish

Enter `Finish` only when the ready frontier is empty, remaining tickets are
owner-blocked, or the user stops — not after one 3–5 lane batch. Reconcile
tickets and accepted requirements with commits and checks,
[read back tracker changes](references/batch-verification.md#tracker-readback),
route all non-code report lines (`Least sure`, `Decisions`, `Garden`,
`Friction`, `Upstream`, `missed_by`/`fix_layer`) and audit/proposal reporting
per [finish routing](references/batch-verification.md#finish-routing), and clean
up lanes and worktrees ([cleanup](../cleanup/SKILL.md)).
