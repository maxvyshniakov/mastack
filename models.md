# Model policy

[`models.toml`](models.toml) is the table machines read: active families, role →
model, effort, fallback, and per-provider cache/context ceilings. A role with no
choices is open: the caller picks the model for the task. This page is
why. When a new model ships, change the table, run the evals, and update the
reasons here if they changed.

Active families are **`anthropic`** and **`google`** (`active_families = ["anthropic", "google"]`).
`sol` / `codex` (`openai`) is retired; `bin/role` spawns no `codex app-server`
process.

## Roles

| Role | First choice | Fallbacks | Why |
|---|---|---|---|
| implement | Opus, medium | Neon, medium | Structural, architectural, UI, and regular code against a spec or ticket contract. |
| review | Fable, high | Carbon, medium; Opus, high; Neon, high | Independent blind review of finished work. |
| ui-review | Opus, high | Fable, high | Visual, product, and design-system UI critique of assembled screens across themes, widths, and interactive states before promotion. |
| specify | Fable, high | Carbon, medium; Opus, high; Neon, high | Specs, interface design, critiques, audits, and mid-flight Advisor calls. |
| research | Opus, medium | Carbon, medium | Analytical read-only investigation: primary-source research, root-cause tracing, hypothesis verification against source code, and classification. |
| scout | Hydrogen, medium | Sonnet, medium | Mechanical read-only search: repository mapping, call-site discovery, log/issue counts, doc verification, and pointer-only manifests. |

## Rules behind the table

- **Two active families (`anthropic`, `google`).** Every model in
  `[roles.*.choices]` must belong to `active_families`; placing an inactive
  family in a role raises `TableError` at load time.
- **Review picks from its own list, not by vendor family.** `review` takes
  `fable`, `carbon`, `opus`, then `neon`, the same order as `specify`. A role may still declare
  `forbid_models` to keep models out of its choices and pins (checked at table
  load time; `--force` overrides it for a pin); no role in the table declares
  it now.
- **Review is bounded.** One review, one round of fixes, every finding marked
  fixed or rejected. A strong reviewer can find something forever; a second
  round rarely pays for itself.
- **Cross-family diversity for `--pair`; model-only exclusion for `--against`.**
  `bin/role <role> --pair` picks `primary`, then prefers a `partner` from a
  **different vendor family** before falling back to a second distinct model in
  the same family (`review --pair` and `specify --pair` therefore default to
  `fable` + `carbon`, falling back to `fable` + `opus` when Google is excluded or
  in cooldown; `ui-review --pair` pairs `opus` + `fable`). For single-pass
  independent reviews, `bin/role review --against <author-model>` excludes the
  author model only (a local pin or the next table choice takes it, regardless
  of family: `--against fable` → `carbon`).
- **`--panel [N]` seats a council (default 3).** Seat 1 is the role's own answer,
  pins included. Each next seat goes to the family with the fewest seats; when
  families tie, the lower `tier_multiplier` wins, then table order, so
  `specify --panel` is `fable` + `carbon` + `neon`. Two seats out of more still
  answer (`"degraded": true`, exit `0`); fewer than two exit `1`.
- **Task-shape routing inside a role.** `models.toml` holds the default order,
  while coordinators may pick a secondary family on purpose when task shape calls
  for it: in `implement`, use `opus` for migrations, security, and cross-surface
  contracts, and `--family google` (`neon`) for fast localized fixes or parallel
  fan-outs; in `review`, pair `opus` (fast live probes/mutants) with `neon`
  (spec/security/privacy) or `fable` (migrations, SQLite/IndexedDB, oracle suites).
- **An empty role leaves the model to the caller.** Any role configured with
  `choices = []` is open: `bin/role <role>` answers that no model is set and the
  caller picks one for the task (exit `0`, `"open": true` and `"model": null` in
  JSON; `--pair` gives the same answer), and `hooks/agent_role.py` leaves the
  launch as it is. A local pin on an open role still wins. A role whose choices
  exist but are all skipped still exits `1`.
- **Two read-only search tiers: `scout` vs `research`.** `scout` (`hydrogen`
  `medium`, then `sonnet` `medium`) is strictly for mechanical, pointer-only fact
  collection. `research` (`opus` `medium`, then `carbon` `medium`) is for
  analytical investigation (external primary sources via `skills/research`,
  root-cause tracing, and code-verified classification). In `hooks/agent_role.py`,
  `research` matches only explicit `Role: research` / `[role: research]` markers
  (never bare `"Research ..."` descriptions) so casual subagent descriptions are
  not silently upgraded to Opus.
- **Subagents name their model.** A subagent inherits the session's model unless
  told otherwise, so a dozen research agents on the frontier model is waste.
  Give every delegated task the role's model explicitly.
- **Effort is part of the choice.** Each provider names its reasoning option
  differently (`effort` for Claude, `thought_level` for Antigravity / Google).
  Judgment roles (`review`, `specify`, `ui-review`) run at `high`, except `carbon`,
  which runs at `medium`.
- **Cache windows and context budgets live in `[providers.<family>]`.** Skills
  and coordinators read `cache_ttl_minutes`, `subagent_cache_ttl_minutes`,
  `warm_idle_minutes`, `compact_window_tokens`, and `warm_context_tokens` per
  active provider instead of assuming one provider's TTL or compaction ceiling.
  Treat `warm_context_tokens` as an advisory soft ceiling: on long multi-batch
  orchestrations, prefer a manual `/compact` or `/handoff` at batch boundaries
  rather than forced mid-flight resets.
- **Machine-local role pins survive `mastack` updates.** Active model choices
  selected by the owner in a session persist outside Git in
  `~/.config/mastack/role-pins.json` (`MASTACK_ROLE_PINS`) via
  `bin/role --pin <role> <model> [effort]` (`--unpin`, `--unpin-all`,
  `--pins`, `--no-pins`). `bin/role` and `hooks/agent_role.py` check local pins
  before falling back to `models.toml`, while still honoring `forbid_models`,
  cooldowns, harness compatibility, and `--family`/`--exclude-family` flags
  (pass `--force` to pin a forbidden/inactive model intentionally).
  `bin/role --pins` flags pins older than 30 days or referencing removed models.

## Judgment scout policy

Judgment models follow a three-tier boundary for spawning read-only subagents
(reviewers and Council critics spawn neither `scout` nor `research`):

- **Tier 1 — Single-lane `review` and mid-flight Advisor (`0` scouts):**
  Reviewers and mid-flight Advisors never spawn child subagents (`scout_budget = 0`,
  `depth <= 1`). They read every changed file and immediate caller first-hand
  in batched parallel whole-file reads (up to the ~800-line tool cap). When a
  `blind-review` needs mechanical doc or changelog verification, the coordinator
  spawns that `scout` sibling flat beside the reviewer.
- **Tier 2 — Delegated Council (`0` sub-scouts by default):**
  Council members (`bin/role specify --panel`) execute flat
  (`depth <= 1`, `0` child subagents) and verify codebase claims first-hand in
  batched reads so members never duplicate scouting passes or filter subtle
  seams through lossy summaries.
- **Tier 3 — Wide `specify` (`1–3` pointer-only scouts):**
  Only when target files are unknown across `>= 2` repositories or `> 25`
  candidate files (or when a brief explicitly grants `Scout budget: 1..3`), a
  judgment lead may dispatch `1–3` parallel `scout` subagents (`bin/role scout` →
  `hydrogen`/`sonnet` `medium`, `<= 15` tool calls and `<= 2,500` chars output each, `depth <= 1` — scouts
  never spawn children):
  - **Pointer-only output:** scouts return fact manifests (`file:line` pointers,
    symbol/call-site lists, config keys, raw counts) — never defect verdicts,
    severity ratings, or design proposals.
  - **Mandatory first-hand verification:** the judgment model must batch-read
    every load-bearing `file:line` seam first-hand before writing a spec
    contract, architectural decision, or audit finding.
  - **Standalone `research`:** use `bin/role research` (`opus`/`carbon` `medium`)
    for standalone primary-source research (`skills/research`) or deep
    root-cause/classification investigations outside `review`/`critique`.

## Running a role

`bin/role <role> [--family F] [--exclude-family F] [--exclude-model M] [--against M] [--pair | --panel [N]] [--no-pins] [--json]`
decides, so nobody reads the table by eye: it takes the role's first available
choice (or local pin) and prints the model, id, family, effort, each command of
its `[cli.*]` with `{id}` and `{effort}` filled (or the `delegate_task` target
and `thought_level` option for Antigravity), its note, and why every earlier
choice was skipped:

```
$ bin/role review
review: fable (claude-fable-5-2, anthropic), effort high
  run: claude -p --model claude-fable-5-2 --effort high
  review: claude -p --model claude-fable-5-2 --effort high
```

With `--against fable` or `--exclude-family anthropic`, it picks `carbon` (`medium`).
`bin/role scout` picks `hydrogen` (`medium`) with `sonnet` (`medium`) as fallback;
`bin/role research` picks `opus` (`medium`) with `carbon` (`medium`) as fallback.
Any role configured with `choices = []` is open and answers that the caller picks
the model.

For a council, `--panel` resolves the seats in one call. For a two-model review,
`--pair` resolves two distinct models, preferring different vendor families
first (exiting `1` if cooldowns or exclusions leave fewer than two qualifying
models):

```
$ bin/role review --pair
review (pair):
  primary: fable (claude-fable-5-2, anthropic), effort high
    run: claude -p --model claude-fable-5-2 --effort high
    review: claude -p --model claude-fable-5-2 --effort high
  partner: carbon (gemini-4-carbon, google), effort medium
    delegate_task: target.model="gemini-4-carbon", target.options.thought_level="medium"
```

Exit 0 with a choice, a pair, a panel or an open role, 1 when no choice (or
second model for `--pair` and `--panel`) qualifies, 2 when the table or the role
cannot be read or a flag names an unknown family or model. `MASTACK_MODELS`
names another table. Every
skill that starts another model runs it through `scripts/role` in its own
directory (a symlink to `bin/role`), and uses its answer.
