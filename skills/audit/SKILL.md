---
name: audit
description: Use periodically, after a usage-limit spike, or when gate time or flaky failures rise. Audits token burn, top transcripts, verify/flake timing, and slow or flaky test suites, routing each finding to the layer that fixes it.
---

# Audit (Cost & Speed)

Read-only audit of **cost and speed**: token burn across providers, hidden
transcript waste, and slow or flaky test suites. Change no project code; route
findings to settings, workflow tweaks, or tracker tickets.

When an audit spans multiple repositories or many unknown files, you may
dispatch read-only `scout` subagents (`<this skill's directory>/scripts/role
scout`, `depth <= 1`) for pointer manifests, then batch-read load-bearing seams
first-hand before writing findings.

## Collect

1. **Token burn.** Run `tokenfather report` with `--json` for the target window
   and the prior period:

   ```bash
   tokenfather report --since <ISO-8601-start> [--until <ISO-8601-end>] [--project <name>] --json
   ```

   Check `health` first: if totals are zero because of a broken telemetry pipe,
   halt and repair the pipe before analyzing empty metrics. Flag any model in
   `health.default_priced_models` falling back to `[pricing.default]` in
   `models.toml`, and report partial-coverage shares (`unattributed_wu_pct`,
   `unknown_cache_miss_pct`, `unknown_cache_miss_wu_pct`) alongside conclusions.
2. **Top-transcript spot check (hidden waste).** Inspect the **3
   highest-`output_tokens` sessions** of the window directly to catch waste
   invisible to aggregates: full-file rewrites, oversized command output spills,
   repeated failing live probes, redundant re-reads, or mechanical-gate
   re-audits.
3. **Role pins & bottlenecks.** Run `<this skill's directory>/scripts/role
   --pins` to flag stale local pins (>30 days old or superseded by defaults).
   Separate machine bottlenecks (slot contention, CPU/RAM) from provider
   rate-limit bottlenecks.
4. **Verify, flake, and suite timing.** First check local build-cache health
   (warm vs cold hit rate and free disk vs cache retention floors) so 100%-evicted
   cold compiles are not misattributed to slow tests. From `docs/agents/checks.md`
   stats or CI history, collect per-suite runs, p50/p90 duration, failure/retry
   share, and fixed per-test cost (browser page, subprocess, fresh repo, compiled
   binary). Trace the **DAG critical path and single-check tail**.
   Rank by `runs × time` and wall-clock critical path; a speedup pays back in
   proportion to run frequency. Name each number's source.
5. **Gate settings**, only when the machine or its slots changed, a step was added
   or split, a gate's median rose by a quarter, or the tool warned. Compare slots,
   floors, `memory`, `worker_memory`, `timeout` and `not_with` with recorded runs
   on this machine (`slotfather stats`). A number from another machine or without a
   source is a finding. Prove a change with three gates. Never loosen `inputs`,
   `needs`, `canary`, review paths or retries for speed.

## Questions

Answer each with measured numbers (never generalize from one session):

1. **Cost & trend.** Weighted units and raw tokens by provider vs the prior
   window; model/effort mix (`high` vs `medium`).
2. **Cache & context.** Cache-read ratio, miss causes (idle past TTL, oversized
   outputs, cold restarts), and whether subagents are blowing past warm reuse.
3. **Waiting & tool waste.** Turns spent polling, reading `--help`, re-reading
   files, or running full gates as an edit loop.
4. **Slow & flaky tests.** Count each speed/flake class with `file:line` before
   reading the heaviest files (cost rules live in
   [tdd](../tdd/SKILL.md#cost-of-a-test)):
   - **Wrong layer:** browser tests asserting text or model state; DOM-emulator
     tests asserting class names or CSS source text.
   - **Wall time as input:** literal sleeps, settle waits, or `elapsed < N`
     outside perf suites.
   - **Setup per test:** fresh repo, process, or build per test where a shared
     fixture or in-process call suffices (`p50 / test count`).
   - **Order-dependent global leaks:** mutations to globals, env, files,
     singletons, or fake timers without symmetric cleanup.
   - **Test churn & dead weight:** tests outliving finished migrations,
     near-copy files, or brittle counts/snapshots that break on refactors.
   - **Oracle suites:** keep fast property checks in the
     model-layer gate and mutation/gap scans on-demand under a
     slot (never weaken an adopted law to cut gate time).
   - **Ratchet blindspots:** check what existing lint, sleep, or size ratchets
     fail to scan (missed patterns or path globs) rather than trusting their
     baselined counts alone.

Also list what is already fast and clean so a fix does not regress it.

## Route each finding

| Layer | Examples |
|---|---|
| Harness & model settings | Cache TTL, default delegation options, `models.toml` role/effort routing |
| Project checks | Splitting focused checks from the full gate in `docs/agents/checks.md`, moving slow tests down a layer |
| Tools & hooks | `tokenfather` attribution, noisy command wrappers (`quiet-cap`), slot contention |

## Report

1. **Window & totals:** dates, providers, weighted units/tokens and WoW delta,
   plus suite timing summary table.
2. **Findings:** ranked by impact (evidence with counts and `file:line`,
   measured or estimated gain, target layer).
3. **Proposals (always include without being asked):** prioritized concrete
   actions (`what we do` → `what finding/cost it addresses` → `expected gain` →
   target layer, flagging owner-gated decisions). Before recommending any
   speedup, verify it introduces no shared-directory write race, no
   `--testable`/debug-to-production provenance mix, no stale-artifact trap in
   single-file TDD, and stays within peak RAM bounds. Tag tracker issues created
   from audit findings with the `audit` label (create the label if missing),
   storing each finding as a markdown task-list item (`- [ ] ...`) in the ticket
   body rather than a bare count; `audit` tickets follow the close rule in
   [retro](../retro/SKILL.md#prove-it-bites).
