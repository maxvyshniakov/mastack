# Garden

A garden item is a defect or debt outside your task that you already saw while
doing it: note weeds; do not weed. Every role captures; whoever receives the
report triages. `garden` below is `<orchestrate skill dir>/scripts/garden`.

## Capture

- **Seen, not sought.** Only files, output and screens the task opened. What the
  task needs is not a garden item: do it.
- **Check after the task.** Jot a line and carry on. Once the work is committed
  (reviewer: after Part 1), confirm or kill each note with a light read-only
  probe; never a full gate, build or new harness. Leave killed notes out.
- **One root, one item**, its sites listed or counted, in this line:

  ```text
  W<n> [small|branch] [verified|unverified] [P1|P2] <file:line> — <root cause> · proof: <command and result, count, or rule contradicted> · cost: <what it breaks or keeps costing>
  ```

- **Floor.** `P1` (wrong behavior, lost work) qualifies verified or not; `P2`
  (smaller defect, recurring cost) only verified. The rest is
  `rejected: below garden floor`. No quota either way: `none` is a full answer.

## Triage

Give every item one outcome and end the report with
`Garden: N fixed / N ticket / N rejected`:

- `fixed:<sha>`: only a `[small]` item with the exact root cause of in-scope task
  code or an accepted `F*` finding. Sharing a file is not sharing a root, and a
  `W*` never opens a fix round.
- `ticket:<link>`: `garden add`, or `garden seen` when it names an open match.
  One issue per root, closed by `Fixes #N`; no rolling list or checkboxes. A
  tracker outside GitHub gets the same line, SHA and `garden` label by hand.
- `rejected:<reason>`: below the floor, no proof, or already decided.

Exploitable vulnerabilities go to the owner privately, never into an issue.
Report-only requests, a project without `docs/agents/issue-tracker.md`, and
`to-spec` or `architecture` before approval write no tracker: list the items and
add `N untriaged`.

## Keep the garden small

- **Promote a class** (`>= 2` sites, or seen again) to the first layer that holds
  it: API, closed type or `owned-pkg` primitive → deterministic lint or hygiene
  check → review standard. Fix all sibling sites in that lane when they fit one;
  else use the check's rollout grace or a ticket-linked, shrink-only allowlist.
  New `lint-baseline.json` entries need the owner's approval.
- **Expiry and classification** belong to [retro](../../retro/SKILL.md#classify-each-finding).
- **Pull by locality** at step 1: `garden list --paths <scope globs>`. Small items
  join the ticket that touches that code; no extra lane or gate.
- **One parallel lane**, launched only at wave start, within the gate the wave
  already needs (never `verify:browser` for a `verify`-only wave).
- **No hold, drop on red.** Features never wait for that lane; revert its merge
  when the batch gate's bisect blames it.
- **Backlog cap:** at 10 open `garden` issues in a repository, clear some in
  the next lane there before opening new feature work.
- **No chains.** A `W*` found inside a garden lane waits for a future session.
  Once the feature frontier is empty, run one standalone garden batch, only for
  an open `P1` or `>= 3` clustered verified `P2`, then `Finish`.
