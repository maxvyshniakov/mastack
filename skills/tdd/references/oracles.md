# Oracle suites

An oracle suite states laws ("for every history, ...") and checks owned code
against an independent model. `docs/agents/checks.md` names the project's suites,
its gap command, and any installed oracle review guide. Without that, look for
`*oracle*.test.*` (JS/TS), `test_*_oracle.py` (Python), `*_oracle.rs` (Rust) and
`tests/oracles/**`. A project with none of these skips this page.

## Rules for everyone

- An adopted law belongs to the owner. Weakening, narrowing or skipping it, or
  shrinking what its generator produces, needs the owner's explicit approval.
  Refactoring owned code while its laws stay green is fine.
- Laws grow from bugs. A fix for data loss, duplication, a leak between users or
  wrong persisted state, in code whose result depends on the order of events
  (state machine, transaction, sync, retry), adds the law with the fix or files a
  ticket naming the law and the functions it must own.
- UI and plain code keep ordinary tests.
- Every reach witness (`observe("reach", ...)`) must assert a post-state effect
  (rows actually inserted, state mutated, or output observed), never only input
  flags or sent counts, so a behavior change cannot silently keep a witness green
  while skipping the path it was meant to cover.

## Implementing

1. Confirm the failing law first (RED), then fix production code (GREEN).
2. After changing a function a suite owns, or the suite itself, run the gap
   command on that source file through the project's slot wrapper.
3. A surviving gap in a function you changed gets a stronger law or a ticket.
   Report the gaps before and after.

## Reviewing

- An unapproved change to a law or its generator is `P0` or `P1`.
- `P2`: owned code changed with no gap report; a gap left in a changed function
  with neither a law nor a ticket; a `P0`/`P1`-class bug fixed in order-dependent
  code with neither a law nor a ticket.
- Green laws prove only what they say. On owned code, look for what they miss:
  invariants or states with no law, inputs the generator never produces (empty,
  binary, off the happy branch), and seams to modules outside the model.
