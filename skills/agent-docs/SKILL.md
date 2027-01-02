---
name: agent-docs
description: Load before writing, editing, trimming, or auditing any agent instruction file (AGENTS.md, CLAUDE.md, SKILL.md, references/, docs/agents/), or after an agent ignored a rule.
---

# Agent docs

## Writing

- **No-op test.** For every sentence: would a strong model do this without it?
  If yes, delete the sentence. Settle disagreements by running the document
  (`<this skill's directory>/scripts/eval --without-skill`), not arguing.
- **Say the target, not the ban.** A prohibition puts the forbidden behavior in
  context. State what to do; keep a "never" only as a hard guardrail, paired with
  the positive rule.
- **Rules over places.** "Every handler that mutates reports success" beats a
  list of three handlers; the fourth one is where the bug moves.
- **Leading words.** Collapse repeated multi-word phrases into one sharp
  pretrained token (`red`, `blind`, `falsifier`) instead of restating the same
  triad across sections.
- **Reasons in one line.** Every rule a reader could not derive alone keeps its
  reason in words (incident, constraint, packaging fact) so the next reader can
  judge edge cases instead of "fixing" a special case that looks like an error.
- **One source of truth, co-located.** Each meaning lives in one authoritative
  place, with its definition, rules, and caveats under one heading rather than
  scattered across sections or files. A doc that restates code, config, or
  `--help` is a cache that goes stale; keep only unwritten conventions, reasons,
  and gotchas.
- **Pointers decide reach.** A skill description or an `AGENTS.md` line is
  always loaded. Front-load the trigger words the user actually types, one per
  distinct branch, nothing the body repeats. Route task-specific judgment calls
  to on-demand skills or references, not always-on root files.
- **Steps end on a checkable condition.** "Every modified file accounted for",
  not "review the changes".
- **Disclose by branch.** Keep what every path needs in the always-loaded file
  (`SKILL.md` body, `AGENTS.md`; ≤200 lines) and move branch-only detail to a
  linked reference one level deep (references do not link to other references).
  When approaching the ceiling (~170 lines), extract a branch into `references/`
  rather than compressing load-bearing qualifiers or unwrapping paragraphs.
- **Mechanical rule, mechanical check.** Catching yourself writing the same
  instruction twice means it belongs in a lint rule, hook, or test, not prose.
  Delete replaced prose only after proving the check bites
  ([retro](../retro/SKILL.md#prove-it-bites)) — never drop an operational or
  security guardrail on a sketched check — and leave no duplicate prose beside
  an active check. If a judgment rule truly cannot be encoded and keeps getting
  ignored, make it prominent with one failure-mode example.

## Auditing

Read every agent-facing file in scope. Classify each individual claim as
*restates code/tools* (delete), *mechanically enforceable* (encode, then delete
prose), or *irreducible judgment* (keep in the right tier: always-on root vs
on-demand skill/reference). Report:

- broken links, paths, and commands that no longer exist;
- rules and special cases without a reason a reader could judge by;
- always-loaded files over ~200 lines, task-specific rules sitting in root
  `AGENTS.md`/`CLAUDE.md`, references nested deeper than one link, or prose
  compressed/unwrapped near a ceiling in ways that drop qualifiers;
- duplicated or scattered rules (one concept split across headings or files),
  with the canonical home;
- stale facts against the current code and tools;
- gaps against `CONTRACT.md`: missing `docs/agents/*.md` required by the
  project's workflow, or contract facts duplicated in `AGENTS.md` or elsewhere;
- no-op lines and prohibitions that should be positive rules;
- rules that could be checks;
- private details in files that will be published.

For multi-file audits where surviving prose is still contested, run blinded
ablation (`<this skill's directory>/scripts/eval --without-skill --repeat`) with
a pre-registered prune bar, audit transcripts for docs never opened, and drop
prose that misses the bar (skip ablation on single short files).

Each finding: `file:line`, problem, fix, target file; ordered by how likely the
defect is to mislead an agent today.
