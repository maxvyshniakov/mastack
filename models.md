# Model policy

[`models.toml`](models.toml) is the table machines read: active families, role →
model, effort, fallback, and per-provider cache/context ceilings. This page is
why. When a new model ships, change the table, run the evals, and update the
reasons here if they changed.

Active families are **`anthropic`** and **`google`** (`active_families = ["anthropic", "google"]`).
`sol` / `codex` (`openai`) is retired; `bin/role` spawns no `codex app-server`
process, and `hooks/codex_credits.py` denies headless `codex` runs immediately
unless `MASTACK_ALLOW_CREDITS=1` is prefixed.

## Roles

| Role | First choice | Fallbacks | Why |
|---|---|---|---|
| implement | Neon, medium | Opus, medium; Argon, medium | Structural, architectural, UI, and regular code against a spec or ticket contract. |
| review | Fable, high | Carbon, medium | Independent blind review of finished work (`forbid_models` blocks implementer/economy models). |
| ui-review | Fable, high | Opus, high; Carbon, high | Visual, product, and design-system UI critique of assembled screens across themes, widths, and interactive states before promotion. |
| specify | Fable, high | Carbon, medium | Specs, pre-lane Specifier notes, interface design, critiques, audits, and mid-flight Advisor calls. |
| scout | Sonnet, medium | Flash, medium; Argon, medium | Read-only repository mapping, call-site discovery, research, doc verification, and low-risk mechanical work (`forbid_models` blocks `opus`/`neon`/`fable`/`carbon`). |

## Rules behind the table

- **Two active families (`anthropic`, `google`).** Every model in
  `[roles.*.choices]` must belong to `active_families`; placing an inactive
  family in a role raises `TableError` at load time.
- **Review uses a distinct judgment model, not vendor-family gymnastics.**
  Models from the same vendor (`carbon` vs `neon`, `fable` vs `opus`) have
  distinct training and strengths, so `review` picks directly from its judgment
  choices (`fable`, `carbon`) and forbids implementer/economy models via
  `forbid_models`.
- **Review is bounded.** One review, one round of fixes, every finding marked
  fixed or rejected. A strong reviewer can find something forever; a second
  round rarely pays for itself.
- **Two models for dangerous surfaces and Council critiques.** Migrations,
  auth, money, deletion, and Council plan critiques use `bin/role <role> --pair`
  to resolve a `(primary, partner)` pair of two distinct models.
- **Economy role forbids frontier models.** `scout` declares
  `forbid_models = ["opus", "neon", "fable", "carbon"]`, enforced at table load
  time so cheap mapping, research, and mechanical work never silently drifts
  onto `0.8–1.0×` models.
- **Subagents name their model.** A subagent inherits the session's model unless
  told otherwise, so a dozen research agents on the frontier model is waste.
  Give every delegated task the role's model explicitly.
- **Effort is part of the choice.** Each provider names its reasoning option
  differently (`effort` for Claude, `thought_level` for Antigravity / Google).
  `fable` judgment roles (`review`, `specify`) run at `high`; `carbon` fallbacks
  use `medium` (`high` thinking inflated session Carbon output/quota ~2x without
  proportionate defect-catch gain).
- **Cache windows and context budgets live in `[providers.<family>]`.** Skills
  and coordinators read `cache_ttl_minutes`, `subagent_cache_ttl_minutes`,
  `warm_idle_minutes`, `warm_context_tokens`, `reset_context_tokens`, and
  `max_turns_before_handoff` per active provider instead of assuming one
  provider's TTL or compaction ceiling (`reset_context_tokens` and
  `max_turns_before_handoff` govern subagent warm reuse only, never coordinator
  handoffs or forced compaction).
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

Judgment models (`fable`, `carbon`) follow a three-tier boundary for spawning
economy `scout` subagents (`sonnet`/`flash`, `0.1–0.2×`):

- **Tier 1 — Single-lane `review` and mid-flight Advisor (`0` scouts):**
  Reviewers and mid-flight Advisors never spawn child subagents (`scout_budget = 0`,
  `depth <= 1`). They read every changed file and immediate caller first-hand
  in batched parallel whole-file reads (up to the ~800-line tool cap). When a
  `blind-review` needs mechanical doc or changelog verification, the coordinator
  spawns that `scout` sibling flat beside the reviewer.
- **Tier 2 — Delegated Council (`0` sub-scouts by default):**
  Blind Council reviewers (`bin/role specify --pair`) execute flat (`depth <= 1`,
  `0` child subagents) and verify codebase claims first-hand in batched reads so
  two Council members never duplicate scouting passes or filter subtle seams
  through lossy summaries.
- **Tier 3 — Wide `specify` (`1–3` pointer-only scouts):**
  Only when target files are unknown across `>= 2` repositories or `> 25`
  candidate files (or when a brief explicitly grants `Scout budget: 1..3`), a
  judgment lead may dispatch `1–3` parallel `scout` subagents (`bin/role scout`,
  `<= 15` tool calls and `<= 2,500` chars output each, `depth <= 1` — scouts
  never spawn children):
  - **Pointer-only output:** scouts return fact manifests (`file:line` pointers,
    symbol/call-site lists, config keys, raw counts) — never defect verdicts,
    severity ratings, or design proposals.
  - **Mandatory first-hand verification:** the judgment model must batch-read
    every load-bearing `file:line` seam first-hand before writing a spec
    contract, architectural decision, or audit finding.

## Running a role

`bin/role <role> [--family F] [--exclude-family F] [--pair] [--no-pins] [--json]`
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

With `--exclude-family anthropic`, it falls back to `carbon` (`medium`).

For Council critiques or two-model panels, `--pair` resolves two distinct
models in one call (exiting `1` if cooldowns or exclusions leave fewer than two
qualifying models):

```
$ bin/role specify --pair
specify (pair):
  primary: fable (claude-fable-5-2, anthropic), effort high
    run: claude -p --model claude-fable-5-2 --effort high
    review: claude -p --model claude-fable-5-2 --effort high
  partner: carbon (gemini-4-carbon, google), effort medium
    delegate_task: target.model="gemini-4-carbon", target.options.thought_level="medium"
```

Exit 1 when no choice (or second model for `--pair`) qualifies, 2 when the
table or the role cannot be read. `MASTACK_MODELS` names another table. Every
skill that starts another model runs it through `scripts/role` in its own
directory (a symlink to `bin/role`), and uses its answer.

The Bash hook's `codex_credits` check denies headless `codex exec`, `codex e`,
and `codex review` immediately with zero subprocess latency whenever `openai` is
absent from `active_families` (or `[cli.codex]` is absent), naming
`bin/role <role>` as the replacement. `MASTACK_ALLOW_CREDITS=1` before the
command is the owner's override (logged to `guard.log`).
