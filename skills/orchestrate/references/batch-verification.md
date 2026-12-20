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

## Unreviewed landed lanes

When a landed lane without a pre-land review returns findings, take one fix
round via the fix-round path (`lanefather review <id> --fix-lane`, or
`start <fix-id> --fix-of A,B,C`) — never plain `start`, which loops reviews.
Reuse the warm implementer per `[providers.<family>]`, else start fresh with
findings and diff.

On any stray fix-round review, follow
[One round of fixes](../../blind-review/SKILL.md#one-round-of-fixes): reject
findings as `fix round, not reviewed again (one review per lane)`; only a
coordinator-verified P0 with a failing falsifier gets a fix via the fix-round
path, with no further review.

## Long or remote commands

Detach SSH or provisioning commands over ~5–10 min on the target host
(`nohup <cmd> > /tmp/<job>.log 2>&1 < /dev/null &!` in zsh, `&` in sh/bash) and
check via `tail` or `pgrep -f` (harness ~15 min limits and SSH drops kill
foreground commands).

## Finish routing

Route non-code report lines before the final report:

- `Least sure`: to the lane's reviewer, else check yourself.
- `Decisions` (`[owner-visible]`): surface every changed user-facing default in
  the final report.
- `Garden` and review `Follow-ups`: fold `small` same-root items into the fix
  round; deduplicate `lane` items against open issues and file
  (`Proof / Direction / Verify`); drop noise. Record `Garden yield` (kept vs
  dropped).
- `Friction`: fix owned brief, doc, or skill now and warn running lanes; file
  tool defects in the tool's tracker.
- `Upstream`: route owned-dependency defects to the owning repo and
  `lanefather park` blocked lanes (record tracker link); draft third-party
  reports or PRs for the owner.
- Review `missed_by` / `fix_layer`: apply
  [retro's escalation threshold](../../retro/SKILL.md#classify-each-finding)
  (immediate on P0, lint-gap, or owned-pkg; evaluate promotion at `>= 2`).

End the final report with routing counts, `orchestration-audit` (weekly) and
`test-audit` (monthly) dates from
`${XDG_STATE_HOME:-$HOME/.local/state}/mastack/audits.json` (run any overdue
audit or say why not), and prioritized **Proposals** (`what` → `problem` →
`impact`, ready vs owner-gated). After a release or default-branch promote,
comment the version or main SHA on each closed ticket (`Fixes #N`).
