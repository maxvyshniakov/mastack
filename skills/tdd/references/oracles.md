# Oracle suites

An oracle suite states laws ("for every history, ...") and checks owned code
against an independent model. `docs/agents/checks.md` names the project's suites,
its gap command, any installed oracle review guide, and its list of
order-dependent modules, each with its suite or the ticket for its missing law.
Without that, look for
`*oracle*.test.*` (JS/TS), `test_*_oracle.py` (Python), `*_oracle.rs` (Rust) and
`tests/oracles/**`. A project with none of these skips this page.

## Rules for everyone

- An adopted law belongs to the owner. Weakening, narrowing or skipping it, or
  shrinking what its generator produces, needs the owner's explicit approval.
  Refactoring owned code while its laws stay green is fine.
- Order-dependent code decides between orders of events itself: it compares a
  timestamp, version or sequence, dedupes, locks or retries so that events
  arriving late, twice or interleaved (webhooks, retries, concurrent requests,
  a second tab or device) leave the right persisted or shared state. Whether a
  suite owns it yet does not change that.
- Laws grow from that code. A diff that adds or changes such a decision, or
  fixes data loss, duplication, a leak between users or wrong persisted state
  in it, adds the law with the change or files a ticket naming the law and the
  functions it must own, and lists the module with that suite or ticket in
  `docs/agents/checks.md`. One example order in an ordinary test is not a law:
  it pins only the order someone thought of.
- Code with no such decision (UI, one-writer CRUD, pure functions) keeps
  ordinary tests, whichever module it sits in.
- Every reach witness (`observe("reach", ...)`) must assert a post-state effect
  (rows actually inserted, state mutated, or output observed), never only input
  flags or sent counts, so a behavior change cannot silently keep a witness green
  while skipping the path it was meant to cover.

## Implementing

1. Confirm the failing law first (RED), then fix production code (GREEN).
2. Run the owning suites. The gap command waits until [after the merge](#after-the-merge),
   unless the task is the law itself.
3. Order-dependent code no suite owns: write the law as the RED test in a new
   suite beside the module. When its model is bigger than the change, pin the
   order with an ordinary test and file the ticket instead. Say which in the report.

## After the merge

Whoever promoted runs the gap command once per promote that changed an owned
function or its suite: on the changed source files only, against the everyday
branch's tip before the promote, in the background through the slot wrapper at
`--priority batch`. (`@tanstack/oracles` `0.0.11+` shares its evidence store
across worktrees, reports `uncovered` instead of `unowned`, and has
`oracle-gaps start` / `watch` / `stop`.) A gap that survives in a changed
function goes back to the lane's worker, if still fresh, as a small lane with a
stronger law; otherwise it becomes a ticket.

## Reviewing

- An unapproved change to a law or its generator is `P0` or `P1`.
- `P2`: an order decision the diff adds, changes or
  fixes, owned or not, with neither a law nor a ticket. Quote the comparison,
  dedupe key, lock or retry. Unowned order-dependent code the diff only passes
  through is a wider lead (`W*`), not a finding.
- Green laws prove only what they say. On owned code, look for what they miss:
  invariants or states with no law, inputs the generator never produces (empty,
  binary, off the happy branch), and seams to modules outside the model.
