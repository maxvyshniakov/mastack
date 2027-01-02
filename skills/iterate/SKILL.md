---
name: iterate
description: Default day-to-day workflow for interactive coding, UI polish, backend/CI/test fixes, dependency updates, and owned-dependency tweaks inside one live worktree with bounded review checkpoints.
---

# Iterate

Default day-to-day workflow: work in one clean worktree with fast, coherent
commits, cut bounded blind-review checkpoints so a session never snowballs into
an unreviewable diff, then run one gate and promote. Switch to
[orchestrate](../orchestrate/SKILL.md) as soon as a session expands to 2+
parallel implementer agents or a multi-repo sweep.

## Setup

1. Read `docs/agents/checks.md`, `docs/agents/publishing.md`,
   `docs/agents/domain.md` (`## Owned dependencies`, when present), and
   `docs/agents/review-ui.md` (when touching UI). Never guess the project's slot
   wrapper, gate, or promote command. Also read the
   [Standards](../blind-review/references/reviewer-brief.md#standards) before
   the first edit: write to them, since review holds the diff to them.
2. Work on one dedicated session branch in a clean worktree (never dirty the
   primary checkout on `main`/`dev`).
3. Run every heavy check, build, and browser run through the project's slot
   wrapper (`docs/agents/checks.md`), never bare heavy commands.
4. Look up open `garden` issues on the paths you will touch; small ones join the
   slice ([garden](../orchestrate/references/garden.md#keep-the-garden-small)).

## Rapid loop

- Make small, coherent commits as each tweak lands so rollbacks and bisects stay
  cheap. Keep focused tests green as you go ([tdd](../tdd/SKILL.md)).
- Before telling the owner a visible change is ready, capture the changed
  screens or stories with the project's screenshot command (`docs/agents/checks.md`,
  Browser and visual), open the pictures, and put their paths in the message:
  type checks, lint and DOM tests pass on a plainly broken layout. A swapped
  primitive or changed DOM structure also gets the focus and layout-shift check
  when wired; otherwise note it for the checkpoint's `review-ui`.
- **Owned dependencies** (`docs/agents/domain.md` `## Owned dependencies`): fix
  package defects and missing primitives in the owning repository, never via
  consumer workarounds or private selector/CSS overrides.
  - Open or reuse a branch in the owning package repo (local checkout path in
    `~/.config/mastack/friction.json` when present).
  - If `docs/agents/checks.md` documents a local source override
    (workspace/env-var link), use it while iterating and keep local paths out of
    commits; otherwise batch related tweaks on the package branch.
  - Before promoting the consumer checkpoint, finish the owning package's
    checkpoint first (gate + [blind-review](../blind-review/SKILL.md) +
    publish/bump per `docs/agents/publishing.md`). Never ship an unreviewed
    prerelease that the consumer pins.
- **Third-party dependencies**: isolate a minimal consumer workaround marked
  `UPSTREAM(owner/repo#N)` so iteration stays unblocked, and draft an upstream
  bug report or PR (ask the owner before posting externally).

## Checkpoints

Cut a checkpoint whenever a logical screen or flow is complete, before switching
to an unrelated subsystem, before any `promote` or `release` on a non-exempt
diff (regardless of size — always when touching oracle suites,
migrations/compose, or runtime deps), or as soon as the unreviewed branch diff
approaches the [blind-review unit](../blind-review/SKILL.md#set-up) (~20 files
or ~1,500 changed lines — do not let a session accumulate thousands of
unreviewed lines):

1. **Self-check.** Reread `<base>...HEAD` against the
   [Standards](../blind-review/references/reviewer-brief.md#standards) and fix
   each violation before spending a review or a push on it.
2. **Review.** Run [blind-review](../blind-review/SKILL.md) on `<base>...HEAD`
   via T3 `delegate_task` (with `outputSchema` when structured output is useful)
   or
   `<this skill's directory>/scripts/role review --against <implementer>`. Fix valid findings (one
   round, root cause) and disposition each finding (`fixed:` or `rejected:`).
   Triage the reviewer's `Garden` items and your own notes from the slice per
   [garden](../orchestrate/references/garden.md#triage).
   Then run the review stamp command, when `docs/agents/publishing.md` names one.
3. **UI check.** If the checkpoint changed anything a person sees, run
   [review-ui](../review-ui/SKILL.md) on the assembled tip before the gate and
   disposition every finding and `Garden` item (`fixed:`/`ticket:`/`rejected:`).
4. **Verify.** Gate once on the final post-fix tip through the project's
   configured slot wrapper (`docs/agents/checks.md`) — or let the promote
   pre-push hook run it when `docs/agents/publishing.md` says not to run the
   gate by hand first. A red gate follows [push](../push/SKILL.md#red-check).
5. **Promote.** Publish via the project's configured promote/push command in
   `docs/agents/publishing.md` ([push](../push/SKILL.md)), then rebase or branch
   the next slice from the updated everyday branch and keep iterating.

## Finish

At session end, cut a final checkpoint for any remaining non-exempt changes (or
commit clean WIP if the user wants to pause with [handoff](../handoff/SKILL.md)),
triage `Garden` items not yet given an outcome
([garden](../orchestrate/references/garden.md#triage)), confirm no local
source-link overrides remain dirty, and summarize promoted SHAs, owned-package
tickets/bumps, and the `Garden: N fixed / N ticket / N rejected` line with
ticket links.
