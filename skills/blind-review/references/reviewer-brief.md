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
when present) override these baselines. A silent skip (a test that skips itself
when a tool or service is missing while the full gate stays green) is a `P2`:

<!-- standards:begin -->
- **No slop:** copied logic, helper or test fixture (cite the original); guard,
  fallback or `try/catch` for an impossible state (trust boundaries excepted:
  input, network, disk, processes); failure made a normal value or only logged;
  pass-through function, one-use helper, re-export hop; unused option, prop,
  flag, export; old path/alias/branch beside the new; code only its tests use;
  narrating comments; bare `IMPORTANT` / `do not remove` (not `UPSTREAM(...)` or
  public API contracts); new lint/type suppression or `!important`.
- **One rule, every path:** pointer, touch, keyboard, typing, drop, menu, code
  and SSR share one predicate for disabled, limits, order, focus; public props
  work in every variant or leave the type; a fix covers all siblings sharing a
  prop, command or visual rule.
- **State:** controlled props and dismissals survive host refusal, thrown
  callbacks, same-tick updates, late replies; apply storage/watch events without
  writing back.
- **Boundaries:** parse and clamp external input (`""`, `NaN`, `Infinity`);
  `Map`/`Object.hasOwn` for dynamic keys; monotonic clocks for durations,
  deadlines; keep or migrate persisted/wire formats.
- **Resources:** release listeners, observers, timers, frames, aborts, child
  processes, locks, ref cleanups (`try/finally`) on close, unmount, re-entry,
  owner swap; fail closed on unknown liveness or corrupt state; write shared
  files by lock + atomic rename; no import side effects or top-level `await`.
- **UI:** scope DOM queries, portals (`container`), shortcuts and CSS vars
  (`inherits: false`) to the owning root; logical axes from the nearest `[dir]`
  for layout, scroll, edges; keep IME, non-Latin shortcuts, Unicode boundaries,
  local dates.
- **Claims:** docs, comments, changelog and `Fixes #N` match the diff.
- **Tests can fail:** name the product change that turns each new or edited one
  red. Not: loop or `if` asserts that run zero times; state loops without a
  state assert; parser/lookup misses that pass; self-skip on a missing
  tool/service; constant or recomputed expectations; ungated checks.
- **Tests hit our code:** not the library/type checker, impossible
  fixtures/mocks, class-name/CSS-text/source-text asserts, tombstones, one rule
  tested twice, sleeps or wall-clock asserts outside perf suites.
<!-- standards:end -->

## Part 1: each finding

Give each finding a stable id (`F1`, `F2`, …), severity (`P0`: loss of data,
money or access, security/auth breach, crash, or broken public contract; `P1`:
behavior bug or missing requirement; `P2`: minor defect, edge-case gap, or maintainability
issue; `P3`: non-blocking note), file and line, what is wrong, a concrete
scenario (inputs → wrong result), and how it was verified. Only `P0` and `P1`
hold the merge: label by the harm, never to get a fix in. Pre-existing defects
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
- **Oracle suites.** When the coordinator passed the oracles page, apply its
  "Reviewing" section and state `order decision: none | <file:line>` with what
  you examined. When a finding names `missed_by: oracle`, state its
  falsifier as the missing oracle law or generator input so the fix starts red
  on the suite.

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

- **Verdict:** `approve` (no open `P0` or `P1`) or `changes_requested`.
- **Roots:** ids sharing one cause, with the cause in a line.
- **Top three:** ids to fix if only three get fixed, in order.
- **Counts:** by severity (`P0`–`P3`).
