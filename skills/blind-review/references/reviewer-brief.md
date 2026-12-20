# Reviewer brief

Asked on top of each review pass. The reviewer already paid to read the diff,
surrounding code, and engine; these questions cost little extra output and
avoid forcing the orchestrator to reread the same code.

Finish Part 1 before starting Part 2 (mixing them dilutes the defect hunt).
Use `0` subagents (`depth <= 1`): never spawn child subagents; verify every
changed file and immediate caller first-hand. Read the coordinator-supplied
diff file (or `git diff --stat` + whole-file reads) and batch parallel
whole-file reads rather than sequential narrow slices. Skip `update_steps`,
coordinator `SKILL.md` files, and manual re-audits of mechanical gates already
run by the project gate. Cap live shell probes at `<= 2` batched scripts
strictly for `P0`/`P1` browser/codec/binary assumptions (use
`<main-repo>/node_modules` when worktrees omit `node_modules`).

## Part 1: each finding

Give each finding a stable id (`F1`, `F2`, …), severity (`P0`: data loss,
security/auth breach, crash, or broken public contract; `P1`: behavior bug or
missing requirement; `P2`: minor defect, edge-case gap, or maintainability
issue; `P3`: non-blocking note), file and line, what is wrong, a concrete
scenario (inputs → wrong result), and how it was verified. Pre-existing defects
in untouched base code are not `F*` unless the diff copies or newly reaches
them — route them to Part 2 `W*` (or a one-line "Pre-existing" note).

For each finding, include:

- **Confidence and falsifier.** High, medium, or low; the cheapest check that
  confirms or kills the finding (one-sentence unit test or browser
  measurement); and any unseen assumption (effect order, engine or browser
  behaviour).
- **Root-cause layer (`missed_by` / `fix_layer`).** In one line, note whether a
  cheaper static or design layer (`lint`, `types`, `api-design`, `browser`,
  `docs-spec`, `process`, or `test`) should have caught the defect, and whether
  the root fix belongs in this repo (`app`), an owned dependency listed in
  `docs/agents/domain.md` (`owned-pkg`, naming the package), or `third-party`.
  State which layer *not* to patch and rough size ("about N lines" or "a
  branch"), with **no fix code**: reviewers patch symptoms where seen and
  implementers anchor on the patch.
- **Consumer workarounds and package internals.** In a consumer repository
  (never inside the owning package itself), any diff-introduced workaround for
  an **owned** dependency (even if marked `UPSTREAM(...)`), any diff-introduced
  workaround for a **third-party** dependency lacking `UPSTREAM(owner/repo#N)`,
  or any diff-introduced reach-in to undocumented/private package internals
  (internal DOM selectors, private CSS variables/classes, `!important`
  overrides) is an `F*` finding. Pre-existing reach-ins stay in Part 2 `W*`.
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
  report, or a gap left in a changed function with neither a law nor a ticket,
  is a `P2`.
- **Missing law.** When the diff fixes a `P0`/`P1`-class bug in code whose
  result depends on the order of events (state machine, transaction, sync,
  retry) and the repo uses `@tanstack/oracles`, a fix with neither a law nor a
  linked ticket for one is a `P2`.
- **Silent skips.** A test the diff adds or edits that skips itself when a
  database, service, or tool is missing, while the full gate stays green without
  it, is a `P2`.

Then state what was examined and found sound, and what was not examined. For
risky, cross-cutting, or blast-radius reviews, state the one load-bearing
safety fact the change depends on and how far it was proved (`cited line` →
`traced unreachable` → `live probe`, else `unproven`), checking where grep
stops (wire/JSON/DB consumers, pinned dependency source, effect and teardown
order).

## Part 2: wider than the diff

At most five items, ids `W1`…; "nothing" is a full answer. From what you
already read plus at most one repository-wide grep per item. Mark each item
unverified unless verified, and split into two buckets:

- **Follow-ups** (`small` or `branch`): 0–3 high-leverage systemic leads to fix
  or queue without asking the owner (`none` is a complete answer — never invent
  filler): repeating bug class, untidied sibling symmetry, wrong-layer patch,
  or silent contract change. State location, concrete proof, owning seam, and
  how to verify.
- **Owner decisions** (omit if empty): ONLY choices meeting
  [Owner's decisions](../SKILL.md#owners-decisions) (irreversible, auth-gated,
  or expensive product/contract trade-offs not answered by docs or ticket —
  never engineering defaults or obvious follow-ups). Write each as one sentence
  of context, 2–3 options with trade-offs, and a recommended option.

## Part 3: triage

- **Verdict:** `approve` (no blocking `P0`–`P2` findings) or `changes_requested`.
- **Roots:** ids sharing one cause, with the cause in a line.
- **Top three:** ids to fix if only three get fixed, in order.
- **Counts:** by severity (`P0`–`P3`).
