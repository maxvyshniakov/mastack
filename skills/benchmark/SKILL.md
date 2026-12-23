---
name: benchmark
description: Use when measuring runtime performance, investigating code or app slowness, vetting a speedup or performance regression claim, or running an iterative metric optimization (hillclimb). Proves numbers before acting.
---

# Benchmark

Answer performance claims with measurements that survive scrutiny, not single
runs or code inspection. Read "Heavy checks" in `docs/agents/checks.md` for
performance commands, workloads, and the project's heavy-check slot wrapper.
When profiling isolates a functional bug rather than a tuning problem, hand off
to [debug](../debug/SKILL.md) for the regression test and fix.

## Before running

- Write down the exact shippable claim first ("export is 30% faster at p50 on
  the 60k-row dataset") — every check below tests that sentence.
- Read the measurement script: note what it times, counts, and ignores.
- Check machine load (`uptime`, core count). When the repository has a heavy-check
  slot wrapper (`slotfather` / `run-leased.mjs`), run every timing measurement
  exclusively (`--slots all` / `run-leased.mjs all`) so other heavy jobs do not
  contaminate numbers; keep builds on normal slots. Only if external load cannot
  stop, interleave sides so both see the same noise and note it.

For a quick ballpark the user asked for, one run is allowed — still check
**Errors** and **Work happened**, and label it one run. A choice between
options is never a ballpark.

## Vet the number

1. **Limiter.** Name what bounds the number. Profile in a separate unreported
   run (profilers skew timing) and check whether the load generator saturated
   first. For multi-MB CPU profiles, traces, or heap snapshots, transform into
   SQLite or query with a script (via `<this skill's directory>/scripts/quiet-cap`
   or a read-only `scout` from `<this skill's directory>/scripts/role scout`)
   before reading; mark unpaired captures as hypotheses, not confirmed causes.
2. **Production tuning.** Run every side as production runs it: release builds,
   production flags, batching, pools, realistic cache warmth, identical data.
   An untuned setting (debug build, commit-per-row, missing index) compares
   configurations, not implementations; tune and re-measure before picking a
   winner, and do not narrow an adoption claim to today's untuned defaults.
3. **Physical limits.** Check arithmetic against Amdahl's law, core count, and
   disk or network bandwidth (removing a 10% stage caps speedup near 11%). A
   number past physical limits measured a cache, a no-op, or a bug.
4. **Errors.** Count failures and non-success responses and validate outputs
   (rejections are fast; timeouts and retries are slow). Add error counting if
   the script omits it.
5. **Repeatability.** Run each side at least 5 times, alternating (`A, B, A,
   B`), and report median and range. A gap inside run-to-run spread is no
   measurable difference.
6. **End-to-end share.** Pair any microbenchmark with the real user-waited path
   at realistic data size and concurrency, reporting the micro result's share
   of the whole.
7. **Work happened.** Confirm the work executed inside the timed region (rows
   written, bytes read, result consumed — not un-iterated generators,
   un-awaited promises, JIT dead-code elimination, or silent timeouts).

Mark the verdict **`inconclusive`** (never a winner) whenever you claim a
difference without naming the limiter, when a side ran untuned, or when
**Errors** or **Work happened** could not be checked.

## Optimization loop (hillclimb)

For sustained improvement of one metric against a target, run on a dedicated
task branch or worktree (never commit wins directly on a shared branch or
revert unfamiliar files):

1. **Ground and freeze.** Trace the realistic workload reproducing the
   complaint, fix one metric, direction, and a checkable stop predicate
   (target met across a confirmed repeatable run, with at least two distinct
   hypotheses when testing for a local optimum); never relax the predicate.
   Prove harness sensitivity on contrasting cases (easy vs target), vet it
   above, make it print error and work-done counts, record baseline plus a
   green regression gate, then freeze the harness.
2. **Log attempts.** Record each attempt in a gitignored append-only TSV
   outside tracked files (e.g., `.git/hillclimb.tsv` or `/tmp/hillclimb-<slug>.tsv`)
   with columns `id`, `hypothesis`, `change`, `before`, `after`, `delta`,
   `tests`, `verdict`, `note`. Strip tabs/newlines and prefix free-text columns
   (`hypothesis`, `change`, `note`) starting with `=`, `+`, `-`, or `@` with
   `'` against spreadsheet formula injection (leave numeric columns unquoted).
3. **One hypothesis per iteration.** Ground each hypothesis in a specific
   mechanism from the trace. Keep a change only when the metric moves past
   noise and the regression gate stays green (committing via
   [commit](../commit/SKILL.md) when authorized to commit); otherwise revert
   only the attempt's own touched paths. Keep a simplification that holds the
   metric.
4. **Push past plateaus.** After consecutive rejects, pivot hypothesis category
   or combine near-misses before stopping. Stop only when the predicate is met
   or remaining ideas are marginal, and surface blockers instead of spinning.

## Report

Lead with the verdict (`faster`, `slower`, `no measurable difference`,
`measured` for a single-baseline reading, or `inconclusive`), then: unit, run
count, median and range, limiter, micro-to-e2e share, any check gaps, and (for
hillclimb) baseline → final delta, kept vs reverted counts, one-line accepted
commits, and TSV path.
