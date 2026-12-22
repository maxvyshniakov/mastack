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

- Use `tdd`. Interfaces and test design are yours.
- In test-hygiene burn-down tickets, never delete a gated unit test on a comment
  alone or move its assertion into an opt-in browser script: verify the target
  browser script is wired into the repo's `verify:browser` gate steps first, and
  keep ungated structural contracts on a single hoisted file read (`css-file-read`
  counts read call sites, not `it()` blocks).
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
- Unasked refactor (`tdd`, "Where the code goes"): do the small one inside your
  scope; put a larger one under `Questions` or `Follow-ups`.
- Keep the diff to your tickets; other workers edit nearby files on parallel
  branches.
- Never relax a gate, budget, or allowlist or soft-fail a check to get green
  without coordinator sign-off: leave the gate red and hand back under
  `Questions:` with the evidence and proposed change.
- When changing a module owned by a `@tanstack/oracles` suite, keep adopted
  oracle laws intact (never weaken, narrow, or skip a law without explicit
  owner approval). When you alter a function in a suite's `owns` list, or the
  suite itself, run `oracle-gaps` on that source file through the project's slot
  wrapper before hand-back and report it under `Oracle gaps`; a surviving gap in
  a function you changed gets a stronger law or a ticket.
- For repetitive multi-site mechanical edits, prove one unit by hand, then
  write a rerunnable script or codemod and rerun it on that unit so the tool
  itself is reviewable.
- Batch parallel whole-file reads instead of sequential narrow line slices. Keep
  command output compact (`<orchestrate skill dir>/scripts/quiet-cap -- <cmd>`
  is available as an optional helper for noisy commands).
- Use the brief's focused checks for your edit-check loop, never the full batch
  gate; run heavy focused checks through the project's slot wrapper.

## Before reporting

1. Merge the integration branch tip into your branch once.
2. Commit in the repository's style, with the reason in the body. Leave the
   worktree clean.
3. Run the repo's fast test-hygiene check (`bun run check:hygiene` or
   `package-kit test-hygiene`, when present) before committing new or edited
   tests; follow `tdd` (`## Tests worth keeping`).
4. Run focused checks synchronously before ending your turn. Stop any servers or
   background processes you started before handing back.

## Review fixes

Review runs on your committed tree before merge. Findings and check failures
come back once. Run each finding's falsifier first as a failing test; if it
passes on your tree, reject the finding with that test as the reason. Fix what
holds at its root cause — not with the reviewer's patch — one finding or root
per commit. When a UI fix swaps a component primitive or changes DOM structure,
verify focus and layout-shift via the project's focused browser check when wired,
else note it under `Least sure:` for batch `ui-review`. Merge the integration
tip, rerun focused checks, and hand back. There is no second review.

## Report

Comment on each ticket with what changed, RED and GREEN evidence, check totals,
and any deviations. Leave the ticket open (the orchestrator handles integration
and default-branch closing).

Return a concise hand-back summary to the orchestrator containing:

- `Branch`, `SHA`, `Worktree`, and `Checks` (commands run and results). In a T3
  bundle, `Worktree` is the bundle's full path, `~/.t3/worktrees/<workspace>/<id>`
  without the repository, because cleanup removes the bundle whole
- Any out-of-scope files touched, and any new tests added (file, layer, run time)
- `Screenshots:` light/dark paths when touching UI, layout, or styles
- `Oracle gaps:` before → after gaps when altering oracle-owned code or suites
- Only when non-empty:
  - `Least sure:` up to 3 judgment calls or unverified paths for the reviewer
  - `Decisions:` choices the ticket left open (mark `[owner-visible]` when
    user-facing, and record the reason in the commit body)
  - `Questions:` numbered unresolved product/contract choices with the
    implemented default
  - `Follow-ups:` brief out-of-scope leads spotted while working (never fix in
    this branch)
  - `Upstream:` owned-package defects or third-party `UPSTREAM(...)` workarounds
