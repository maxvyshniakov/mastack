# Protocol checks

When designing or revising a multi-actor or multi-process protocol (shared
storage across tabs/processes, lock or lease handover, shared session cookies,
token rotation, inbox/drain/flusher) where progress ("eventually finishes", "a
frozen or parked leader does not strand peers") matters before code exists, run
a one-off scratch model check outside the repository before freezing the
contract:

- Use `npx --yes tla-ts@0.0.22` (last plain-MIT release; do not add `tla-ts` to
  project dependencies or pre-push gates) with `-workers 1 -noGenerateSpecTE`
  and a throwaway `TMPDIR` deleted afterwards.
- Keep models 50–100 lines of pure TypeScript with a seam table and zero imports
  from product modules; pair every checked property with a must-fail twin
  (guard removed) and check output for skipped functions.
- Never trust a model pass as production evidence: reproduce every
  counterexample on real code before claiming a bug, and keep findings as real
  regression or oracle tests rather than committed models. When code already
  exists and the question is safety only, prefer a bounded exhaustive BFS
  directly over the real code instead of a separate model.
