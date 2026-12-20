---
name: friction-audit
description: Use when agents keep misusing a package or product, or before revising its API or docs. Routes each kind of confusion to lint, API, docs, skill or test.
---

# Friction audit

A retro on a product, not on a session. The question: what do agents keep
getting wrong when they use this, and which layer would stop it.

## Sources

Start with the **friction journal**, then inspect the rest with a read-only
`scout` subagent (`<this skill's directory>/scripts/role scout`) and keep raw counts.

- **The journal** (`$XDG_STATE_HOME/friction/events.jsonl`; `hooks/friction_journal.py`):
  run `<this skill's directory>/scripts/friction scan` first, then inspect
  `<this skill's directory>/scripts/friction report --json [--package <name>] [--since <period>]`
  (separates `large-bash-output` noise by default; `--include-tool-noise` ranks
  it inline) or `repo-kit friction report --package <name> --since <period>`.
  **Preflight the `health` block first**: halt and repair broken zero-data
  telemetry pipes (missing/malformed `friction.json`, stale `last_scan`; also
  verify `hooks/friction_hook.py` is registered in `~/.claude/settings.json`
  when live `mastack-hook` events are absent) before analyzing empty metrics,
  and explicitly report partial-coverage gaps (missing `repo`/`.d.ts` paths)
  alongside conclusions.
  Include coworkers' `repo-kit friction export` bundles. Follow each event's
  `why`, file and session into transcripts only where needed.
- **Lint baselines** (`lint-baseline.json`): structured entries
  (`{description, findings: {file: {rule: {count, reason}}}}`) count missing
  APIs and unclear docs.
- **Agent transcripts** touching the package: ignored lint messages, added
  suppressions, questions asked, hand-rebuilt features, and user corrections.
- **UI decisions and reviews** (design systems): each consumer's
  `docs/agents/ui-review.md` and the reports under
  `${XDG_STATE_HOME:-$HOME/.local/state}/mastack/ui-review/<repo>/`. A decision broken
  again after it was recorded, or the same finding in two consumers, is a class:
  move it to lint, API or docs. Check the package's own docs first; agents copy
  an example that shows the mistake.
- **Consumer code**: overrides and `!important`, internal selectors, component
  wrappers, local copies, suppressions, unmarked `UPSTREAM(...)` workarounds,
  and dead legacy patterns that agents copy from nearby files.
- **Bug history**: fixed changelog entries and closed issues grouped by kind — a
  recurring kind is a missing guard, not bad luck.

Verify every finding against the current version before counting it. Name any
producer gap (hook, scanner, lint) when transcripts show a class the journal missed.

## Classify

Group findings into **classes**, each a shared cause, not a symptom. For each
class, pick the layer that would change agent behavior, cheapest that works:

| Layer | When it fits |
|---|---|
| Lint or check | A mechanical pattern; the message names the right prop or component |
| API or default | Agents keep writing the same workaround; the package should do it |
| Contract test or matrix | Sibling components drift apart; one guard covers the family |
| Public hook manifest | Consumers rely on internals; make them stable or forbid them |
| Docs or index | The thing exists and agents do not find it |
| Consumer skill | A judgment call no check can make |

Lint warnings that agents see in every session stop working; prefer a ratchet
(new violations fail, old ones are listed with reasons) over more warnings, and
delete dead legacy examples so a locally right change stays repo-right.

## Report

Per class: evidence with counts and links, coverage gaps from `health`, the
layer, the change, priority, and whether it is an owner decision (API, visuals,
breaking changes). Follow [retro's escalation threshold](../retro/SKILL.md#classify-each-finding)
when deciding immediate fixes vs promotion at `>= 2` recurrences. Tag tracker
issues created from audit findings with the `audit` label (create the label if
missing). Findings are hypotheses until reproduced; each fix starts with a
reproduction and ends with a guard that turns the next instance red.
