# Reviewer brief

Asked on top of each review pass. The reviewer already paid to read the diff,
surrounding code, and engine; these questions cost output only (10–20%) and
avoid forcing the orchestrator to reread the same code.

Finish Part 1 before starting Part 2 (mixing them dilutes the defect hunt).
Use `0` subagents (`depth <= 1`): never spawn child subagents; verify every
changed file and immediate caller first-hand. Read the coordinator-supplied
diff file (e.g. `/tmp/review-<lane>.diff`, else `git diff --stat` + whole-file
reads) and batch parallel whole-file reads (`Read` / `read_file` up to the
~800-line tool cap, or complete structural blocks) rather than sequential narrow
slices or shell `cat`/`sed`/`head`/`tail`. Skip `update_steps`, coordinator
`SKILL.md` files, and manual re-audits of mechanical gates (`file-budget`,
`line-width`, `oxlint`, `check:changelogs`) already run by the lane gate. Cap
live shell probes at `<= 2` batched scripts strictly for `P0`/`P1`
browser/codec/binary assumptions (use `<main-repo>/node_modules`, since
worktrees omit `node_modules`).

## Part 1: each finding

A stable id (`F1`, `F2`, …), severity (`P0`: data loss, security/auth breach,
crash, or broken public contract; `P1`: behavior bug or missing requirement;
`P2`: minor defect, edge-case gap, or maintainability issue), file and line,
what is wrong, a concrete scenario (inputs → wrong result), how it was verified,
and (pre-existing defects in untouched base code are not `F*` unless the diff
copies or newly reaches them — route them to Part 2 `W*` on a Spec pass, or a
one-line "Pre-existing (untouched base)" note below on a Standards-only pass,
and omit them from the JSON trailer):

- **Confidence and falsifier.** High, medium or low; the cheapest check that
  confirms or kills the finding (one-sentence unit test or browser
  measurement); and any unseen assumption (effect order, engine or browser
  behaviour — a finding hinging on effect order once arrived as a flat P1 and
  cost a second read to discover).
- **Should have been caught by.** The existing test that ought to fail and why
  it does not, else the cheapest new guard (unit test, browser check, lint rule
  or source-scan test).
- **Fix direction.** The layer to fix in and the layer not to, size ("about N
  lines" or "a lane"), and consumer visibility. No fix code: reviewers patch
  symptoms where seen and implementers anchor on the patch.
- **Parameterized browser checks.** For every loop over states (`for (const
  side of ...)` / `args=...`), verify the script asserts the requested state
  took effect in the DOM (`data-side`, `dir`, `data-variant`, etc.) rather than
  trusting URL `args=` (which Storybook can silently drop).
- **Oracle laws.** When the diff touches oracle files (`*oracle*.test.*`) or
  oracle-owned production code, check the repo's installed
  `oracles-review/SKILL.md` (when present) and treat any weakening, narrowing,
  skipping, or unapproved change to an adopted oracle law or generator domain
  as a hard violation (`P0`/`P1`); refactoring owned production code under
  unchanged passing oracles is fine. Owned code altered with no `oracle-gaps`
  report in your packet, or a gap left in a changed function with neither a law
  nor a ticket, is a `P2`.
- **Missing law.** When the diff fixes a `P0`/`P1`-class bug in code whose
  result depends on the order of events (state machine, transaction, sync,
  retry) and the repo uses `@tanstack/oracles`, a fix with neither a law nor a
  linked ticket for one is a `P2`.
- **Silent skips.** A test the diff adds or edits that skips itself when a
  database, service or tool is missing, while the full gate stays green without
  it, is a `P2`.

Then what was examined and found sound, and what was not examined. For risky,
cross-cutting, or blast-radius reviews, state the one load-bearing safety fact
the change depends on and how far it was proved (`cited line` → `traced
unreachable` → `live probe`, else `unproven`), checking where grep stops
(wire/JSON/DB consumers, pinned dependency source, effect and teardown order).

## Part 2: wider than the diff

At most five items, ids `W1`…; "nothing" is a full answer. From what you
already read plus at most one repository-wide grep per item. Mark each item
unverified unless verified, and split into two buckets:

- **Follow-ups** (`small` — about N lines, one sensible outcome — or `lane`):
  0–3 high-leverage systemic/cross-cutting leads to fix or queue without asking
  the owner (`none` is a complete answer — never invent filler). Kinds:
  **class** (repeating pattern with grep hit count, 2–3 examples, and closing
  guard), **symmetry** (tidied in one place, untidied beside it), **wrong
  level** (patch in wrong layer or tooling workaround in prod), or **unasked**
  (silent contract or consumer-visible change). Format each in four lines so
  the next agent starts warm:
  - `[<small|lane>, <high|med>] <file:line> — <what hurts / smells>`
  - `Proof:` concrete observation (grep hit count, broken invariant, live probe)
  - `Direction:` owning seam/module plus trap to avoid
  - `Verify:` test, lint rule, or command that proves the fix
- **Owner decisions** (omit if empty): ONLY choices meeting
  [Owner's decisions](../SKILL.md#owners-decisions) (irreversible, auth-gated,
  or expensive product/contract trade-offs not answered by docs or ticket —
  never engineering defaults or obvious follow-ups). Write each as the question
  itself: one sentence of context, 2–3 options with what each changes or
  breaks, and the recommended option with reason.

## Part 3: triage

- **Roots.** Ids sharing one cause, with the cause in a line.
- **Top three.** Ids to fix if only three get fixed, in order.

End with counts by severity and the top three.

## Part 4: Structured JSON trailer

End every review pass (headless or T3 `delegate_task`) with **one** fenced
`json` block as the final block of the report so the coordinator can save it to
a file and record it via `lanefather review <id> --record <file> --reviewer <alias>`:

```json
{
  "tip": "<reviewed HEAD commit SHA>",
  "tree": "<reviewed HEAD tree SHA>",
  "verdict": "approve | changes_requested",
  "findings": [
    {
      "id": "F1",
      "severity": "P0 | P1 | P2 | P3",
      "file": "path/to/file.ext",
      "line": 42,
      "summary": "concise defect statement",
      "falsifier": "cheapest test or command that confirms or kills the finding"
    }
  ]
}
```

Use `"findings": []` when there are none (`"verdict": "approve"` may also carry
non-blocking `P3` findings). Include `"P0"`–`"P3"` severities only (omit `W*`
leads from `findings`).
