# Specifier, Advisor, and Scouting

Read this reference before launching a Pre-lane Specifier, Mid-flight Advisor,
or parallel read-only scouts.

## Scouting

Use `scripts/role scout` (`hydrogen`/`sonnet` `medium`) for mechanical
pointer-only search (`<= 15` tool calls and `<= 2,500` chars output each,
`depth <= 1` — scouts never spawn children). Use `scripts/role research` only
for standalone analytical probes.

- **`review`, mid-flight Advisor, and delegated Council `critique`:** `0`
  subagents (`depth <= 1`); verify changed files and immediate callers
  first-hand in batched whole-file reads. The coordinator runs any doc or
  changelog `scout` sibling flat beside the reviewer.
- **Wide `specify` (`>= 2` repos or `> 25` unknown files, or brief grants
  `Scout budget: 1..3`):** `1–3` parallel pointer-only scouts returning
  `file:line` and symbol manifests only (no verdicts or proposals). The
  judgment lead must batch-read load-bearing seams first-hand before writing
  decisions or findings.

## Pre-lane Specifier (read-only)

Run `scripts/role specify` with no file edits, for the **current wave only** on
the live tree:

- **Skip** for simple, single-module, or well-specified tickets (record a
  one-line `--no-specifier "<reason>"` on `start`).
- **Write one focused note per lane or subsystem** only for under-specified
  current-wave tickets (never 2+ waves ahead, never several lanes in one note)
  spanning multiple layers or public, browser, or accessibility contracts.
- **Pre-gather** relevant paths, byte sizes, claims, and `/tmp` issue text
  before launching the Specifier.
- **Budgets:** cap at `<= 20` tool calls and outline-budget the first
  `write_file` to `<= 9 KB` (`target 6–9 KB, max 12 KB`; trim once via
  `edit_file` if needed, never `Overwrite: true` loops; no `update_steps`).
- **Content:** cover seams, invariants, boundary and failure-mode falsifiers
  (error paths, teardown races, lifecycle and cache transitions, boundary
  inputs — not line-by-line happy-path code), verification, and done criteria.

## Mid-flight Advisor (read-only)

Run `scripts/role specify` with no file edits when a lane hits a stubborn
failure after one failed hypothesis or faces a non-obvious architectural
trade-off, instead of brute-forcing trial edits.

- **Output (`<= 1 page`):** root-cause or trade-off call, recommended
  direction, and the single check that settles it.
