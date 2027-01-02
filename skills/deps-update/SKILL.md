---
name: deps-update
description: Use when asked to update dependencies, or when a new runtime, framework or toolchain version is out. Also drops workarounds upstream has fixed.
---

# Dependency update

Two passes: forward (update what is pinned) and back (remove what the update
made unnecessary). The second is the point; the first is routine.

## Inventory

Everything versioned: manifests, lockfiles, runtime (`engines`, version files,
CI setup), SHA-pinned CI actions, container images, toolchains, generators — plus
every coupling to a dependency's bugs or internals:

- `UPSTREAM(...)` marks (`CONTRACT.md`) and pins with reasons in `docs/agents/checks.md`;
- patches (`patches/`, patch-package, vendored forks), shims, polyfills, overrides;
- unmarked: patched globals or prototypes, fake objects handed to a dependency,
  private channels and selectors (`!important`, internal classes), quirk filters,
  direct writes to its state;
- local code reimplementing what a dependency may now provide.

Name the package whose code each coupling depends on, even a transitive one
(`@tanstack/virtual-core`, `@storybook/preview-api`): a wrapper's release notes
may only link to it. That package is **coupled** and gets the full back pass on
any bump, patches included. For the rest, read changelogs of minors and majors only.

## Forward

- Read the changelog of every intermediate minor and major, and every patch of a
  coupled package (diff installed types or source when notes are terse), for breaking
  changes, deprecations, fixes to our workarounds, and changed APIs or defaults we use.
- Update in independently failing groups: runtime, build/test tooling, libraries, CI.
- Keep any pin backed by a recorded incident until that incident is re-checked
  on the new version ("it was long ago" is not a check).
- Follow the project's range convention (exact, caret) over the tool's default.

## Back

- **Fixed upstream or now native**: remove the workaround or helper, with a regression
  test if a seam exists. A passing engagement test proves a shim runs, not that it is needed.
- **Kept shim**: it can stop engaging without an error, so it needs a gated test that
  imports or renders the installed package (not a stub) and fails when the shim is
  ignored; write it now if missing. Only when none can exist, inspect the
  installed consumer once and report the reason and the check.
- **Kept workaround**: update the mark's condition if it changed. If unmarked, find
  the third-party issue and mark it; with none, comment the reason, never an invented
  number. Defects in `docs/agents/domain.md` `## Owned dependencies` go to their
  owner, unmarked; held-back versions go in `checks.md` `## Pins`.

Sort each new capability or changed behavior that touches our code:

- **Small, public contract unchanged**: align the caller now, with a focused test.
- **Larger, with a proven recurring cost in today's code** (defect or debt): a `Garden`
  item ([triage](../orchestrate/references/garden.md#triage)). In an `orchestrate`
  lane, only list it for the coordinator; standalone, triage after committing.
- **Anything else** (optional feature or public API migration): one line under
  **Candidates**, no ticket.

## Verify

Run the full gate once ([tdd](../tdd/SKILL.md#checks)), or focused checks inside an
`orchestrate` lane. For a published package others consume, run a pre-publish smoke
install from a packed tarball (`npm pack` into a consumer fixture; post-publish registry
install checks belong to [release](../release/SKILL.md#publish)). Never weaken a check
to make an update pass; hold back an update that needs that with a reason. Before
`promote` or `release`, run [blind-review](../blind-review/SKILL.md) whenever the update
changes runtime dependencies, code/tests, build/Docker config, or oracle suites.

## Report

- **Updated**: from → to, notable changes.
- **Removed & aligned**: what changed, why, evidence.
- **Kept & held back**: what each waits for; a shim's engagement test, or reason + manual check.
- **Candidates**, and **Garden** only when non-empty.
