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
run by the project gate. In Part 1, cap live shell probes at `<= 2` batched
scripts strictly for `P0`/`P1` browser/codec/binary assumptions (use
`<main-repo>/node_modules` when worktrees omit `node_modules`).

When the brief asks for the Standards pass or both passes, apply the
[Standards](#standards) section below; no pass named: spec only, and say so.
`Pass: standards` alone leaves the spec, Part 2 and Part 3 to the spec
reviewer, unless the brief asks for them (no spec, so no spec reviewer).

## Standards

Report each violation as a Part 1 finding with its rule, separating hard
violations from judgment calls; skip what tooling already enforces. The
repository's own rules (coding standards, the Review section of
`docs/agents/checks.md`, `## Owned dependencies` in `docs/agents/domain.md`,
when present) override these baselines:

- **Smells:** unclear names, duplication, feature envy, data clumps,
  primitive obsession, repeated switches, shotgun surgery, speculative
  generality, middle men, bare our-code warning/alibi comments (`IMPORTANT`,
  `do not remove` lacking a concrete external reason or guard; `UPSTREAM(...)`
  marks and public API doc contracts excepted), and correctness lint/type
  suppressions (`@ts-expect-error`, `eslint-disable` — look up what the rule
  catches).
- **Design:** fits existing structure vs bolting on beside it; duplicates
  existing repo behavior (cite existing code).
- **Tests:** tautologies (constant asserts, recomputing code), framework
  passthrough tests, tombstones of removed features, type-checker
  duplicates, DOM-emulator class-name/CSS-text asserts, component
  source-grep, testing mocks/fakes over real behavior, wrong layer, fixed
  sleeps or wall-clock asserts outside perf suites, duplicate rule tests.

## Part 1: each finding

Give each finding a stable id (`F1`, `F2`, …), severity (`P0`: data loss,
security/auth breach, crash, or broken public contract; `P1`: behavior bug or
missing requirement; `P2`: minor defect, edge-case gap, or maintainability
issue; `P3`: non-blocking note), file and line, what is wrong, a concrete
scenario (inputs → wrong result), and how it was verified. Pre-existing defects
in untouched base code are not `F*` unless the diff copies or newly reaches
them — route them to Part 2 `W*`.

For each finding, include:

- **Confidence and falsifier.** High, medium, or low; the cheapest check that
  confirms or kills the finding (one-sentence unit test or browser
  measurement); and any unseen assumption (effect order, engine or browser
  behaviour).
- **Root-cause layer (`missed_by` / `fix_layer`).** In one line, note the
  earliest structural or design layer (`lint`, `types`, `api-design`, `oracle`
  for code a suite owns or order-dependent code that owes one, `browser`,
  `docs-spec`, `process`, or `test`) that
  should have made the defect impossible or caught it, and whether the root fix
  belongs in this repo (`app`), an owned dependency listed in
  `docs/agents/domain.md` (`owned-pkg`, naming the package), or `third-party`.
  Prefer structural seams (shared predicate, closed type/schema, or lint rule)
  over one-off caller patches. State which layer *not* to patch and rough size
  ("about N lines" or "a branch"), with **no fix code**: reviewers patch
  symptoms where seen and implementers anchor on the patch.
- **Consumer workarounds and package internals.** In a consumer repository
  (never inside the owning package itself), any diff-introduced workaround for
  an **owned** dependency (even if marked `UPSTREAM(...)`), any diff-introduced
  workaround for a **third-party** dependency lacking `UPSTREAM(owner/repo#N)`,
  or any diff-introduced reach-in to undocumented/private package internals
  (internal DOM selectors, private CSS variables/classes, `!important`
  overrides) is an `F*` finding. Pre-existing reach-ins stay in Part 2 `W*`.
- **Parameterized browser checks.** A loop over states must assert that each
  requested state took effect in the DOM, not trust the URL or arguments.
- **Oracle suites.** When the coordinator passed the oracles page, apply its
  "Reviewing" section and state `order decision: none | <file:line>` with what
  you examined. When a finding names `missed_by: oracle`, state its
  falsifier as the missing oracle law or generator input so the fix starts red
  on the suite.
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

From what you already read, in two buckets:

- **Garden** (`W1`…): capture per
  [garden](../../orchestrate/references/garden.md#capture). Beyond plain
  pre-existing defects, a repeating bug class, untidied sibling symmetry, a
  wrong-layer patch, or a silent contract change counts.
- **Owner decisions** (omit if empty): ONLY choices meeting
  [Owner's decisions](../SKILL.md#owners-decisions) (irreversible, auth-gated,
  or expensive product/contract trade-offs not answered by docs or ticket —
  never engineering defaults or defects to fix). Write each as one sentence of
  context, 2–3 options with trade-offs, and a recommended option.

## Part 3: triage

- **Verdict:** `approve` (no blocking `P0`–`P2` findings) or `changes_requested`.
- **Roots:** ids sharing one cause, with the cause in a line.
- **Top three:** ids to fix if only three get fixed, in order.
- **Counts:** by severity (`P0`–`P3`).
