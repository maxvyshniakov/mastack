---
name: debug
description: Use for bugs, regressions, failing or flaky tests, and audit findings to verify. Reproduce first; fix with a regression test.
---

# Debug

For runtime performance measurements or code slowness, use
[benchmark](../benchmark/SKILL.md) first; return here once profiling isolates a
functional bug.

## 1. A loop that goes red

No theory before a reproduction. Build one fast, deterministic command driving
the real code path and asserting the user's symptom (failing seam test, script
against a server, CLI diff, browser script, replay, or bisect; pin time, seed
randomness, isolate the filesystem).

Run it and show it red on this exact symptom. When a check fails unexpectedly
or passes too easily, suspect the observation method before the system. For flakes, raise the reproduction
rate (loops, parallel runs, stress) until debuggable. For physical devices or
unobservable UI, a repeatable capture or procedure is the signal; state its limits.

Cannot reproduce: say what you tried, investigate read-only, and ask for access
or an artifact. Report unverified audit findings as "not reproduced"; never fix
on speculation.

Shrink the repro by cutting inputs and steps until every remaining part is
required to stay red.

## 2. Hypotheses

Write competing hypotheses (three to five for a hard bug), each with a
prediction: "if X, changing Y makes it vanish" (one that predicts nothing is a
guess). Before altering a mysterious guard, threshold, or workaround, trace its
introducing commit and PR history (`git log -S`/`-L`), separating author record
from your own inference. Show the ranked list; the user may rule some out at
once. Probe one variable per step; prefix temporary logs so one grep removes
them.

**Premise circuit-breaker.** If two or more fixes sharing one premise fail the
same gate, stop writing fixes: write the shared premise in one sentence and run
a discriminating observation inspecting the failure distribution before trying
another fix (inside an [orchestrate](../orchestrate/SKILL.md) lane, follow its
mid-flight Advisor rule instead of waiting for a second failed fix).

## 3. Fix

Write the regression test before the fix ([tdd](../tdd/SKILL.md)), at a seam
where the real bug pattern happens. No such seam is an
[architecture](../architecture/SKILL.md) finding: record it instead of writing a
test that cannot fail.

Name the defect class, not just this instance. Check **fix ownership** against
`docs/agents/domain.md` (`## Owned dependencies`, when present) before writing a
patch:
- **Producer inside this repo:** ask whether the triggering state is legitimate —
  if it should never exist, a guard, retry, or clamp hides the producer bug; fix
  the producer instead.
- **Owned dependency** (a sibling package you own): fix invariant, contract, or
  default bugs in the owning repository (use its checkout from
  `~/.config/mastack/friction.json` when local), not via a consumer-app
  workaround. Keep one-off screen composition in the app.
- **Third-party dependency:** isolate the workaround in the consumer with an
  `UPSTREAM(owner/repo#N)` mark so work stays unblocked, and draft an upstream
  bug report or PR (ask the owner before posting to an external tracker/repo).

Search for siblings in other paths and fix the class with a check or test that
turns the next instance red. A bug that needs a particular order of events may
owe an oracle law ([oracles](../tdd/references/oracles.md)).

## 4. Close

Original loop green, regression test passing, tagged logs and throwaway
harnesses removed, every lead outside this bug (another flaky test, a defect
§3 did not fix) captured per
[garden](../orchestrate/references/garden.md#capture) (`Garden:` in a lane
report, else [triage](../orchestrate/references/garden.md#triage) it yourself),
commit message naming the hypothesis that proved true, and secrets redacted
from all output.
