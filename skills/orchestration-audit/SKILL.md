---
name: orchestration-audit
description: Use weekly, after a usage-limit spike, or before changing workflow settings (models per role, parallelism, checks, review depth). Audits token burn, orchestration mechanics, and blind-review yield across active providers, routing each finding to the layer that fixes it.
---

# Orchestration audit

Weekly retrospective on lane cost, orchestration mechanics, and review yield
across active providers (`claude-code`, `antigravity` / T3 Code; historical
`codex` when present). Read-only: change no project code; route findings to
tickets or settings.

**Scouting.** When an audit spans `>= 2` repositories or `> 25`
unknown candidate files, the audit lead may dispatch `1–3` parallel
pointer-only `scout` subagents (`<this skill's directory>/scripts/role scout`
→ `hydrogen`/`sonnet` `medium`, `<= 15` tool calls and `<= 2,500` chars output each,
`depth <= 1` — scouts never spawn children) returning `file:line` & count
manifests only, then **must** batch-read every load-bearing seam first-hand
before writing audit findings.

## Collect

1. Run `tokenfather report` with `--json` for the target window and the prior week:

   ```bash
   tokenfather report --since <ISO-8601-start> [--until <ISO-8601-end>] [--project <name>] --json
   ```

   Flag any model in `health.default_priced_models` falling back to `[pricing.default]` in `models.toml`.
2. Pull lane, check, and review aggregates:

   ```bash
   lanefather stats --json [--days <N> | --since <WHEN>] [--lane <id>]
   ```

3. **Check producer `health` blocks before analyzing metrics** (`tokenfather report --json`
   `health`, `lanefather stats --json` `health`). If totals are zero because of a
   broken telemetry pipe or missing logs/config, halt and repair the pipe before
   analyzing empty metrics; if an older installed `fathers` build omits `health`
   on non-empty totals, note `health unavailable (update fathers)`. Always report
   partial-coverage shares alongside conclusions (`unattributed_wu_pct`,
   `unknown_cache_miss_pct`, `unknown_cache_miss_wu_pct`,
   `promoted_without_finished_review_share`, `unreadable_review_answers`,
   `specifier.undeclared`).
4. **Top-transcript spot check (hidden waste).** Inspect the **3 highest-`output_tokens`
   sessions** of the window directly (and, on a spike or brief change, run a
   read-only self-audit of those transcripts with the same model at `medium`) to
   catch waste invisible to aggregates: full-file `write_file` rewrites,
   `output.txt` truncation spill-reads, consecutive failing live-probe commands,
   `update_steps` churn in headless children, and `SKILL.md` / mechanical-gate
   re-audits.
5. Note machine vs quota limits (Slotfather slot contention and load vs provider
   rate-limit hits), and run `~/mastack/bin/role --pins` to flag any stale local
   role pins (>30 days old, removed from `models.toml`, or superseded by newer
   defaults).

## Questions

Answer each with tool numbers (never generalize from one session):

1. **Cost per landed lane and trend.** Weighted units and raw tokens per landed
   lane by provider vs the prior week.
2. **Context and turns by role.** Median/p90 context size and turns (coordinator
   vs subagents); grade **subagents only** against `[providers.<family>]`
   warm-reuse ceilings in `models.toml` (`reset_context_tokens` `150K`/`185K`,
   `max_turns_before_handoff` `80`) — never grade coordinators against turn/context
   handoff or compaction ceilings.
3. **Cache behavior and warm hit rate.** Cache-read ratio and miss causes (idle
   past `[providers.<family>]` TTL, oversized outputs, cold restarts); warm
   resume vs fresh fix-round cost.
4. **Waiting and waste.** Turns spent polling (`lanefather list`, sleeps),
   `--help`, or repeated reads, grouped by command.
5. **Check runs and failure yield.** Runs/lane, duration, and failure yield from
   `lanefather stats`; flag full checks used as an edit loop.
6. **Orchestration mechanics.** Claim-conflict serialization, batch sizes
   (target 3–5 lanes), stale worktrees, `Garden` yield (kept vs dropped
   follow-ups), and owner questions history already answered.
7. **Review & effort calibration (`blind-review`).** Findings/lane, findings per
   100k output tokens, `by_model_effort` WU share (`high` vs `medium`), and
   rejected share by reviewer family and implementer model/effort; `lanefather
   stats --json` `missed_by`, `fix_layer`, and `category` distributions
   evaluated against [retro's escalation threshold](../retro/SKILL.md#classify-each-finding);
   1-in-5 post-hoc audit of exempt lanes. For `ui-review`: batches with UI that
   skipped it, un-dispositioned findings/Garden items, and owner corrections to
   screens it had approved.
8. **Parallelism bottleneck.** Machine-bound (slots, CPU/RAM) vs provider
   limit-bound.
9. **Specifier cost & coverage vs review churn.** Read `lanefather stats --json`
   `specifier` alongside `specify` WU/token share and tickets-per-specifier run.
   Flag: any `undeclared` lane → turn `[lane] specifier = "required"` on in that
   project; `waived` P1+P2 per reviewed lane at least 2× `note` (with at least 5
   reviewed lanes each) → tighten the threshold and sample 3 waived lanes that
   had fix rounds; `note` no better than `waived` or `specify` burning excessive
   WU (e.g., multi-wave/multi-subsystem batches or well-specified tickets) →
   tighten the `specify` threshold or note template.

## Route each finding

| Layer | Examples |
|---|---|
| Harness settings | Cache TTL, compaction threshold (subagents), default delegation options |
| Orchestrate & `models.toml` | Warm-vs-fresh rules, role/model/effort routing, `[pricing.*]` / `[providers.*]` |
| Project checks | Splitting focused checks from the full lane check in `docs/agents/checks.md`, running `test-audit` |
| Tools & hooks | `lanefather` stats/waits, `hooks/friction_hook.py` >8K journaling, `hooks/agent_role.py`, `tokenfather` attribution |

## Report

1. **Window & totals:** dates, providers, landed lanes, weighted units/lane and WoW delta.
2. **Answers:** one concise bullet or table row per question (1–9) with counts.
3. **Proposals (always include without being asked):** prioritized concrete
   actions (`what we do` → `what finding/metric it addresses` → `expected
   saving` → target layer, flagging owner-gated decisions). Outline-budget any
   audit report file to `<= 13 KB` on its first `write_file` (never
   `Overwrite: true` trim loops). Tag tracker issues created from audit findings
   with the `audit` label (create the label if missing), and stamp today's ISO
   date (`YYYY-MM-DD`) under `"orchestration-audit"` in
   `${XDG_STATE_HOME:-$HOME/.local/state}/mastack/audits.json`.
