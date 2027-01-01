# Garden

A garden item is a defect or debt outside your task that you already saw while
doing it: note weeds; do not weed. Every role captures them the same way, and
whoever receives the report triages them.

## Capture

- **Seen, not sought.** Only files, output and screens the task opened. Never
  fix it in this branch. What the task needs is not a garden item: do it.
- **Check after the task, not during.** Mid-task, jot a line and carry on. Once
  the work is committed (reviewer: after Part 1), confirm or kill each note with
  light read-only probes: greps, reads, one focused test or command that leaves
  the tree clean; never a full gate, a heavy suite without its slot, or a build.
  Probes settle notes you already have; they never look for new ones.
- **Stop at confirmed or killed.** When the next step is building something (a
  repro, fixture or harness), write the item as `unverified` and say what is
  missing: that is a ticket, not a probe. Leave killed notes out.
- **Each item is a checkable fact.** No location, proof or cost: leave it out.
  It is filed verbatim, so keep this line and its labels (`proof:`, `cost:`) as
  they are; add `seam:` and `verify:` when known.

  ```text
  W<n> [small|branch] [verified|unverified] <file:line> — <what is wrong> · proof: <command and result, count, or rule contradicted> · cost: <what it breaks or keeps costing>
  ```

- **One root, one item.** Siblings of one cause are one item with its locations
  or a count. A messy area with many roots is one `branch` item naming the area,
  with the symptoms listed under it.
- **No quota either way.** `none` is a full answer; ten real items are ten
  items, worst cost first. Style, naming, "more tests", "could be cleaner" and
  what lint already reports are not items.

## Triage

Give every item one outcome before the final report, and end that report with
`Garden: N fixed / N ticket / N rejected`:

- `fixed:<sha>`: small and same root as the work in hand.
- `ticket:<link>`: search open issues first. A match gets a "seen again" comment
  with the new proof; otherwise file it in the project's own tracker
  (`docs/agents/issue-tracker.md`) without asking, with the `garden` label
  (create if missing), the item verbatim and the SHA it was seen at.
- `rejected:<reason>`: no proof, already decided, or not worth a ticket.

Never file an exploitable vulnerability (injection, auth or hook bypass, secret
leak, path traversal) as a public `garden` issue: tell the owner privately or
draft a private advisory, and keep its details out of anything public.

Some work must not write to the tracker; say `N untriaged` in the line above and
list the items there:

- `to-spec` and `architecture` show items beside the breakdown or the options
  and triage them at approval, not before.
- A report-only request ("just review it") changes no tracker.
- No `docs/agents/issue-tracker.md`: nowhere to file, so the report carries them.

## Keep the garden small

- **Pull by locality.** When `orchestrate` computes a frontier, `to-spec`
  slices or `iterate` sets up, surface open `garden` issues on the paths in
  scope; small ones join the ticket that touches that code.
- **Promote by recurrence.** A second sighting moves the issue into the next wave.
- **Expire by evidence.** A periodic `retro` closes `garden` issues whose proof
  no longer holds at HEAD, and single-sighting ones with no proof that can be
  rerun whose paths were worked since without a re-sighting. A proof that still
  shows the defect keeps its issue open.
