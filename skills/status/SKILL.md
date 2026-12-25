---
name: status
description: Use when asked what is in flight, blocked or waiting on the user. Read-only snapshot of tracker, branches, worktrees, CI and machine slots.
---

# Status

Read only. Change nothing, start nothing, kill nothing.

## Gather

Scope: current repo unless more are named ("everything" = all user repos visible
from here). Skip unset sources and report what was skipped.

- **Tracker**: open and in-progress items assigned to the user or to agents, via
  `docs/agents/issue-tracker.md`. Note items waiting on the owner.
- **Git**: per repo in scope — branch, ahead/behind upstream, uncommitted
  changes, unpushed commits, stashes, unmerged branches, worktrees.
- **Forgotten worktrees**: if `~/.local/state/spawnfather/unowned.json` exists,
  its `resources` of kind `worktree` whose `why` names unmerged commits (or
  commits not in a base) and whose `age` (seconds idle) is over 7 days. Give
  them one line under Loose ends: how many, the oldest's age, their total
  `size` (bytes, skip if null) in GB.
- **Lanes**: if a lane tool is installed (e.g. `lanefather list`), running and
  queued lanes with their claims.
- **Machine**: `slotfather status` for who holds and who waits for slots.
- **CI**: the latest run on each published branch and its result.
- **Sessions**: other agent sessions you can list, and what each is doing.

## Report

Start with the completion percentage of the active scope (`X% (done/total)` —
closed/landed items out of all items in the current wave, milestone, spec, or
named scope; omit only when there is no bounded scope).

Then four groups, most urgent first inside each:

- **Waiting on you**: decisions, approvals, reviews, owner checks. Each with the
  question and a recommended answer.
- **Blocked**: what is stuck, on what, and the next step that would unblock it.
- **Running**: work in progress, with owner (session, lane, person) and what it
  holds (files, slots, branch).
- **Loose ends**: unpushed commits, unmerged branches, dirty worktrees, red CI,
  stale leases. Suggest `cleanup` or `push` where they apply.

One line per item, links to issues, runs and branches instead of retelling them.
Never write a bare ticket number or lane id: each ticket is a link followed by its
gist in a few words in parentheses, in the user's language, for example
`[#N](https://github.com/<owner>/<repo>/issues/N) (move the lane tool into its own package)`.
A lane is named by its ticket the same way.
End with the single most useful next action.
