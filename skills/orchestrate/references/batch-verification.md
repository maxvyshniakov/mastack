# Batch evidence

## Accepted scope

Keep the batch's accepted requirements in the existing work notes, including
follow-ups. The tracker remains authoritative for issue scope and decisions.
Each row records requirement/source, owner, status, implementation commit,
verification or blocker, and tracker readback (or not applicable).

Before reporting completion, reconcile every row with actual changes and checks.
A green gate proves checked inputs, not that all accepted scope was implemented.
Keep unfinished rows visible alongside completed work.

## Cross-cutting verification

For a migration or legacy removal, run the configured batch gate to collect all
independent results before assigning fixes. Ordinary focused TDD failures stay
in their test loop without a diagnostic full gate.

Freeze source, dependency, and generated-input identities while checks read
them; record candidate, command, run conditions, and provenance with the log.
Nested jobs stay within the execution lease's budget.

Record each check's outcome, exit status, duration, and log. A failed
prerequisite blocks dependent checks with its cause while independent checks
continue; distinguish setup/behavior failures, cleanup failures, interruptions
(incomplete), and unrun checks. Distribute related failures with evidence, then
confirm assembled fixes through the project's gate/stamp contract. Reuse a
complete green run whose checked inputs are unchanged rather than rerunning it
solely because it collected all results, keeping prerequisite blockage visible.

## Tracker readback

Record outcome, commits (identifying local-only candidates), verification,
remaining scope, and blockers per the project's tracker policy. Reconcile
acceptance lists, dependencies, and the parent map; close only completed scope
(an `audit`-labeled ticket closes as fixed only with a linked check or guard
seen to bite — see [retro](../../retro/SKILL.md#prove-it-bites)).
Read back changed bodies, comments, states, and dependencies before marking
synchronization complete — a successful write alone is insufficient, and local
notes do not replace the tracker.

## Unreviewed merged branches

When a merged branch without a pre-merge review returns findings, take one fix
round (reuse the implementer if fresh, else start a fresh worker with findings
and diff) and do not run a second review on the fix round.

On any stray fix-round review, follow
[One round of fixes](../../blind-review/SKILL.md#one-round-of-fixes): reject
findings as `fix round, not reviewed again (one review per change)`; only a
coordinator-verified P0 with a failing falsifier gets a fix, with no further
review.

## Long or remote commands

Detach SSH or provisioning commands over ~5–10 min on the target host
(`nohup <cmd> > /tmp/<job>.log 2>&1 < /dev/null &!` in zsh, `&` in sh/bash) and
check via `tail` or `pgrep -f` (harness ~15 min limits and SSH drops kill
foreground commands).

## Finish routing

Route non-code report items before the final report:

- `Least sure`: to the reviewer, else check yourself.
- `Decisions` (`[owner-visible]`): surface every changed user-facing default in
  the final report.
- `Follow-ups`: fold small same-root items into the fix round; deduplicate
  larger items against open issues and file; drop noise.
- `Upstream`: route owned-dependency defects to the owning repo and pause
  blocked branches until fixed; draft third-party reports or PRs for the owner.
- Review `missed_by` / `fix_layer`: apply
  [retro's escalation threshold](../../retro/SKILL.md#classify-each-finding)
  (immediate on P0, lint-gap, or owned-pkg; evaluate promotion at `>= 2`).

End the final report with routing counts and any prioritized **Proposals**
(`what` → `problem` → `impact`, ready vs owner-gated). After a release or
default-branch promote, comment the version or main SHA on each closed ticket
(`Fixes #N`).
