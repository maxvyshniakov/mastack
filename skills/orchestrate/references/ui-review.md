# Persistent UI Review

Visual critique of assembled UI screens before promoting a batch. Code review
(`review`) inspects logic, contracts, and diffs blind; `ui-review` inspects the
rendered pixels and interaction surfaces as a user sees them.

## When to run

Run once on the assembled integration branch before `promote` whenever a batch
adds or changes visible UI (especially when multiple lanes touch the same screen
or shared controls). Skip for pure backend, CLI, or doc-only batches.

## Model and persistent context

- Resolve the model with `scripts/role ui-review` (default: Neon `high`; fallback:
  Opus `high`).
- **One critic thread per batch:** keep the same `ui-review` agent alive across
  fix rounds for that batch so it remembers every prior finding, verifies each
  fix against the exact defect it raised, and catches layout regressions in
  neighboring controls without flip-flopping on taste.
- **Do not carry one thread across separate batches:** when a batch ships,
  distill any durable visual rule into the project's UI guidelines (for example
  `docs/agents/ui-review.md`) and start a fresh `ui-review` thread for the next
  batch.

## Evidence supplied to the critic

Never ask `ui-review` to judge UI from a `git diff` alone. Capture and pass
actual rendered screenshots covering:

1. Desktop width (`1280px`) in light and dark themes.
2. Compact/narrow width (`600px`).
3. Key interactive overlays and states: open dialogs/sheets, expanded optional
   sections, empty states, warning/action-needed states, and custom/edge inputs.
4. Automated DOM truncation check (`scrollWidth <= clientWidth` on visible
   inputs, selects, and buttons) and horizontal overflow check.

## Critique checklist

- **Truncation and geometry:** clipped labels, crushed selects or inputs,
  overflowing chips, misaligned switches or buttons, unnecessary scrollbars in
  dialogs.
- **Information hierarchy and noise:** redundant status cards, duplicate text,
  orphan controls floating outside `CardAction` / `CardFooter` / `EmptyContent`,
  standing helper prose where a short hint or option description belongs.
- **Copy and affordance honesty:** messages pointing to the wrong section,
  missing state badges (`Not downloaded` / `Not found locally`), or disabled
  actions with no clear explanation.
- **Design-system compliance:** proper primary/secondary button hierarchy,
  consistent spacing, and semantic tokens across light and dark themes.

## Output format

Return a numbered list of concrete findings with severity (`P0` broken/unusable,
`P1` visible layout/UX defect, `P2` polish), the screenshot name, exact element,
and what the fix should achieve, ending with a clear verdict (`changes_requested`
or `approved`). On follow-up rounds in the same thread, verify each prior
finding by number (`resolved` / `still open`) and list any newly introduced
visual regressions.
