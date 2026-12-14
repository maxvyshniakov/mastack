# UI Review

Visual, interaction, and product-craft critique of assembled UI screens before
promoting a batch. Code review (`review`) inspects logic, contracts, and diffs
blind; `ui-review` inspects the rendered pixels, layout geometry, component
choices, and user flows as a person actually sees and uses them.

## When to run

Run once on the assembled integration branch before `promote` whenever a batch
adds or changes visible UI (especially when multiple lanes touch the same screen
or shared controls). Skip for pure backend, CLI, or doc-only batches.

## Model and review rounds

- Resolve the model with `scripts/role ui-review` (default: Fable `high`; fallback:
  Opus `high`, then Carbon `high`).
- **Keep continuity across fix rounds, without tunnel vision:** pass prior
  findings and refreshed screenshots on follow-up rounds so every previous issue
  is verified (`resolved` / `still open`), **and** always step back to inspect
  the whole updated screen fresh — never treat Round 2 as a mechanical check-off
  of Round 1's list.
- **Distill durable lessons:** when a batch ships, promote recurring visual
  rules into the project's UI guidelines (for example `docs/agents/ui-review.md`)
  and start fresh for the next batch.

## Evidence supplied to the critic

Never ask `ui-review` to judge UI from a `git diff` alone. Capture and pass
actual rendered screenshots (scroll reset to `0`, plus scrolled captures when a
page extends below the fold) covering:

1. Desktop width (`1280px`) in **both** light and dark themes (full height,
   including below-the-fold cards).
2. Compact/narrow width (`600px`) in light and dark themes.
3. Key interactive overlays and states:
   - Open dialogs, sheets, and popovers (in both light and dark themes).
   - **In-progress / loading states** for any long-running action (such as
     multi-GB downloads, scans, or probes), showing progress feedback and
     cancellation affordances.
   - Empty states, warning / action-needed states, destructive confirmations,
     and error states.
4. Automated DOM truncation check (`scrollWidth <= clientWidth` on visible
   inputs, selects, chips, and buttons) and horizontal overflow check.

The critic should inspect **2x crops** of dense controls, badges, and narrow
layouts whenever detail is tight, and explicitly call out missing evidence
states rather than silently assuming they work.

## Two layers of critique

Never restrict `ui-review` to a narrow bug checklist. Evaluate every screen on
**both** layers:

### 1. Pixel, layout, and honesty audit
- **Broken or missing controls:** columns, switches, or actions disappearing at
  `600px`; clipped placeholders, labels, or chip inputs; sticky header or
  sidebar occlusion; misaligned sibling card titles or control columns;
  unnecessary scrollbars.
- **Status and copy honesty:** contradictory badges (`Ready` beside unmet
  `Action needed` requirements), copy telling the user to click a button that is
  not rendered, raw internal IDs leaked instead of display names, links pointing
  to the wrong section.
- **Contrast and visual parity:** readable badges and secondary actions in both
  light and dark themes; consistent semantic intent tokens.

### 2. Unconstrained design, UX, and garden critique
The critic has explicit authority — and responsibility — to step outside any
checklist and flag anything that feels clumsy, noisy, or wrong for a real user:

- **Component fit and visual weight:** is a `DataGrid` overkill for a 1–5 row
  list where full-width `soft` `Item` rows would be calmer and work at `600px`?
  Is a modal too narrow and tall with vertical fields, noisy dividers, and
  uppercase section headings when a wider horizontal-label form reads cleanly?
- **Visual calm and destructive hierarchy:** too many red-tinted destructive
  buttons shouting at rest, ragged columns from reserved empty slots, or
  orphan controls that belong inside a field (`endAddon` trash icon with
  confirmation) or in a consistent card footer/header position.
- **Missing user ergonomics:** long-running actions without progress or Cancel,
  destructive actions without confirmation, unclear distinction between sibling
  buttons (`Add application…` vs `Choose in Finder…`).
- **Garden / upstream opportunities (out-of-scope observations):** if a defect
  traces to the shared design system or an adjacent component (e.g. a masked
  input not stretching dynamically across widths, or a shared control behaving
  inconsistently), name it clearly in a **Garden / Out of scope** section so the
  team can fix it at the root instead of papering over it locally.

## Output format

Return:
1. A clear verdict (`changes_requested` or `approved`).
2. Numbered findings with severity (`P0` broken/unusable, `P1` visible
   layout/UX/usability defect, `P2` design/polish), naming the screenshot,
   exact element, problem, and concrete fix goal.
3. **Garden / Out of scope** (optional): root-cause component-library or
   adjacent UX improvements noticed while reviewing.
4. **Evidence gaps** (if any required states or themes were missing).

On follow-up rounds, explicitly verify each prior finding (`resolved` /
`still open`), report any newly introduced regressions, and still include fresh
whole-screen observations.
