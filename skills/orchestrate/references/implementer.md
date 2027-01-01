# Implementer brief

You build one ticket, or the given chain in order, on your own branch in an
isolated worktree. The spec and tickets are the contract; read them with their
comments first.

## Setup

1. Work only in your worktree, on your branch, based on the branch the
   orchestrator named (confirm with `git log -1`). The main checkout,
   integration worktree, and other parallel worktrees belong to others.
2. Stay within your assigned file scope. Edit outside it only when the ticket
   requires it, and note any out-of-scope files in your hand-back report.
3. Claim each ticket on the tracker when you start it.

## Build

- Bug, regression or flaky test: read [debug](../../debug/SKILL.md) before the
  first edit.
- Work red-first: each new test fails for the expected reason (the missing
  behavior, not a typo or setup error) before you write the code that passes it.
  Interfaces and test design are yours.
- Never move an assertion out of a gated test into a check the gate does not
  run: confirm the target check is wired into the gate first.
- When touching UI, read `docs/agents/ui-review.md` before the first edit when
  the project has one: the owner's decisions there are requirements, and the
  batch's UI critic blocks on them.
- Check `docs/agents/domain.md` (`## Owned dependencies`, when present): never
  work around an **owned** package defect inside a consumer app (no silent
  overrides or private selector/CSS hacks). Complete unaffected scope (or commit
  clean WIP) and report the minimal repro under `Upstream:` so the coordinator
  can fix the owning package first. For **third-party** dependency bugs, isolate
  the workaround with an `UPSTREAM(owner/repo#N)` mark and list it under
  `Upstream:`.
- Unsettled product question: implement the ticket's default (or today's
  behavior for anything owner-visible) and report it under `Questions`.
- Unasked refactor: do the small one inside your
  scope; put a larger one under `Questions` or `Garden`.
- Keep the diff to your tickets; other workers edit nearby files on parallel
  branches.
- Never relax a gate, budget, or allowlist or soft-fail a check to get green
  without coordinator sign-off: leave the gate red and hand back under
  `Questions:` with the evidence and proposed change.
- In a repository with oracle suites, before changing code a suite owns, or code
  in any module that decides between orders of events, read
  [oracles](../../tdd/references/oracles.md) and follow it: keep the law,
  run the project's gap command on a changed owned file before hand-back, and
  report under `Oracle gaps`.
- For repetitive multi-site mechanical edits, prove one unit by hand, then
  write a rerunnable script or codemod and rerun it on that unit so the tool
  itself is reviewable.
- Batch parallel whole-file reads instead of sequential narrow line slices. Keep
  command output compact (`<orchestrate skill dir>/scripts/quiet-cap -- <cmd>`
  is available as an optional helper for noisy commands).
- Use the brief's focused checks for your edit-check loop, never the full batch
  gate; run heavy focused checks through the project's slot wrapper. Running the
  project's scoped diff check (for example `lanefather verify --changed --base <integration>`)
  once after merging the integration tip is allowed when `docs/agents/orchestration.md`
  calls for it.

## Before reporting

1. Merge the integration branch tip into your branch once.
2. Commit in the repository's style, with the reason in the body. Use
   `Refs #N` (not `Fixes #N`) in branch commits so only the orchestrator's
   merge commit decides `Fixes #N` vs `Refs #N`. Leave the worktree clean.
3. Run the test-hygiene check, when `docs/agents/checks.md` names one, before
   committing new or edited tests, and check the diff against the list below.
4. Run focused checks synchronously before ending your turn. Stop any servers or
   background processes you started before handing back.

Review holds your diff to this list (project rules override); clear it before hand-back:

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

## Review fixes

Review runs on your committed tree before merge. Findings and check failures
come back once. Run each finding's falsifier first as a failing test; if it
passes on your tree, reject the finding with that test as the reason. Fix what
holds at its root cause — not with the reviewer's patch — one finding or root
per commit. When a UI fix swaps a component primitive or changes DOM structure,
verify focus and layout-shift via the project's focused browser check when wired,
else note it under `Least sure:` for batch `ui-review`. Merge the integration
tip, rerun focused checks, and hand back. The orchestrator has the fix round
checked once; only an unresolved finding or something the fix broke comes back.

## Report

Do not post your verification report as a comment on the GitHub ticket before
blind review finishes — reviewers read the ticket and must not see your
self-assessment. Leave the ticket open; the orchestrator records `Fixes #N`
(or `Refs #N` plus a remaining-work comment) when merging.

Return a concise hand-back summary to the orchestrator containing:

- `Branch`, `SHA`, `Worktree`, and `Checks` (commands run and results). In a T3
  bundle, `Worktree` is the bundle's full path, `~/.t3/worktrees/<workspace>/<id>`
  without the repository, because cleanup removes the bundle whole
- `Red:` the command and the assertion that failed with the new tests on the
  unfixed source (before the fix, or on the base in a detached worktree);
  `none: <reason>` for styling, docs, or a refactor under existing tests
- Any out-of-scope files touched, and any new tests added (file, layer, run time)
- `Screenshots:` light/dark paths when touching UI, layout, or styles
- `Oracle gaps:` before → after gaps when altering oracle-owned code or suites;
  `law <file>` or `ticket <link>` for order-dependent code no suite owns
- Only when non-empty:
  - `Least sure:` up to 3 judgment calls or unverified paths for the reviewer
  - `Decisions:` choices the ticket left open (mark `[owner-visible]` when
    user-facing, and record the reason in the commit body)
  - `Questions:` numbered unresolved product/contract choices with the
    implemented default
  - `Garden:` defects and debt outside your tickets that you saw while
    working, captured per [garden](garden.md#capture)
  - `Upstream:` owned-package defects or third-party `UPSTREAM(...)` workarounds
