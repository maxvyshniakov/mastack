---
name: review-ui
description: Use when asked for a UI or design review of a screen, a UI change or a whole app, and before a batch with visible changes is promoted. A fresh critic judges the running screens against the owner's recorded decisions.
---

# UI review

`blind-review` judges the diff; this judges the running screens the way the owner
will meet them: pixels, component choice, flow, noise. For proof that one change
renders the same in every engine, use [browser-verify](../browser-verify/SKILL.md).

## Scope

- **Batch:** the assembled tip, before its batch gate, so a UI fix does not cost a
  second full gate. A lane-level pass is a useful early look and never replaces
  this one: merges, dependency bumps and gate fixes change screens after the lanes
  were approved. Review again after any later UI commit or UI dependency bump,
  only the screens it changes; for a shared component or design-system bump,
  compare before/after captures and review the screens that differ.
- **Screen:** the screens the owner named, or those the current change touches.
- **Whole app:** screens no batch touches keep old debt. List every route and
  dialog, review them in groups of 3–5 related screens with one critic per group,
  and merge findings that share a cause. Deliver a ranked list and tickets; fix
  only what the owner picks. Needs the decisions file first: without it the
  report is mostly the critic's taste.

Nothing a person sees changed: skip, and say so in the report.

## Brief

Run `<this skill's directory>/scripts/role review-ui` for the model and launch per
[orchestrate Launch](../orchestrate/SKILL.md#launch). Take its first choice even
when the same model built the screens: never pass `--against` here, it drops the
owner's default. Start a fresh critic for new scope and give it:

1. [references/critic-brief.md](references/critic-brief.md) and the project's
   `docs/agents/review-ui.md` (the owner's decisions). If that file is missing, say
   so in the report and offer to draft it from the owner's past remarks
   (`<this skill's directory>/scripts/friction turns --project <repo>`).
2. The design system's docs for the components on these screens.
3. The running app: address or launch command on realistic fixture data, and the
   project's capture command, both through the slot wrapper in `docs/agents/checks.md`.
4. Starting screenshots of the version under review: `1280px` and `600px`, light and dark.
5. The SHA, the screens, and the one or two tasks a user comes to them to do.
6. The report path: `${XDG_STATE_HOME:-$HOME/.local/state}/mastack/review-ui/<repo>/<YYYY-MM-DD>-<scope>-r<round>.md`,
   with captures in a folder of the same name. `retro` reads these later;
   `/tmp` loses them.

Leave out what you expect it to find and which parts you think are fine.

## After the review

- **One outcome per finding and Garden item**, written into the report file
  before the batch gate: `fixed:<sha>`, `ticket:<link>` or `rejected:<reason>`,
  with `fix_layer` (`app` vs `owned-pkg` per `docs/agents/domain.md`) assigned
  by the coordinator during triage. `P0`/`P1` introduced by the change are
  fixed, or the owner accepts them by name. A `P2` is fixed in that same round, or
  ticketed when nothing else is open. A `P2` or Garden item without an
  outcome is lost work; Garden items are triaged per
  [garden](../orchestrate/references/garden.md#triage).
- **Another round** after fixing a `P0`/`P1`, until `approved`. Send it to the same
  critic: it checks its own findings and regressions from the fixes, and raises
  nothing new on untouched screens. A fresh critic keeps finding new nits, so the
  rounds never converge.
- **Teach the next critic.** When the owner corrects a screen that passed review,
  or answers one of the critic's questions, add the decision with its date to the
  project's `docs/agents/review-ui.md` in the same session: one bullet with the
  rule, its reason and the date. A decision that was already there and got broken again goes to
  [retro](../retro/SKILL.md): writing it down did not work, so
  the design system's lint, API or docs has to.

## Report

Verdict, counts by severity and outcome, evidence gaps left, questions for the
owner, and the report path.
