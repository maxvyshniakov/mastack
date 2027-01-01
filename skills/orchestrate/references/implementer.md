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

Review fails your diff on these (project rules override); clear them before hand-back:

<!-- standards:begin -->
- **Code the diff adds:** a second copy of logic, a helper or a test fixture
  the repo, platform or an installed package already has (cite it); a guard,
  fallback or `try/catch` for a state the types, callee or caller already
  exclude (except at a trust boundary: input, network, disk, another process);
  a failure turned into a normal-looking value or only logged; a pass-through
  function, one-use helper or re-export hop; an option, prop, flag or export
  nobody varies or calls.
- **Code the diff leaves behind:** the old path, alias or branch kept beside
  the new one with no caller; code only its own tests use; a listener, timer,
  observer, child process or lock not released on close, re-entry and
  interruption.
- **Comments and suppressions:** comments that narrate the edit or contradict
  the code; bare `IMPORTANT` / `do not remove` with no external reason or
  guard (`UPSTREAM(...)` marks and public API doc contracts excepted); a new
  lint or type suppression or `!important` (look up what the rule catches).
- **Tests and checks that cannot fail:** name the product change that turns
  each new or edited one red. Fails: asserts in a loop or `if` that can run
  zero times; a loop over states (theme, direction, engine) that never asserts
  each took effect; a parser or lookup whose miss reads as a pass; a self-skip
  when a tool or service is missing; constant asserts or expected values
  recomputed from the code; a check the gate never runs.
- **Tests that check the wrong thing:** the library or type checker instead of
  our code; a mock or fixture in a state production cannot produce;
  class-name, CSS-text or one component's source-text asserts; tombstones of
  removed features; one rule tested twice; fixed sleeps or wall-clock asserts
  outside perf suites.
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
