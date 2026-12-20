# Project contract

mastack skills hold the process; each project holds its facts. A skill reads the
files below at fixed paths. When a file is missing, the skill says so and does
not guess; a section the project leaves out means the skill's own default.
Keep each file short: it states facts and commands, and links to the
longer docs it summarises instead of copying them.

| File | Read by |
|---|---|
| `docs/agents/publishing.md` | `push`, `release`, `finish`, `cleanup`, `orchestrate`, `babysit-pr`, `iterate` |
| `docs/agents/checks.md` | `commit`, `tdd`, `benchmark`, `blind-review`, `browser-verify`, `test-audit`, `deps-update`, `orchestration-audit`, `iterate` |
| `docs/agents/domain.md` | `grill-me`, `to-spec`, `architecture`, `research`, `debug`, `orchestrate`, `blind-review`, `ui-review`, `iterate` |
| `docs/agents/issue-tracker.md` | `status`, `roadmap`, `to-spec`, `blind-review`, `orchestrate` |
| `docs/agents/orchestration.md` | `orchestrate` |
| `docs/agents/ui-review.md` (projects with a UI) | `ui-review`, `orchestrate` implementers, `friction-audit`, `iterate` |
| `docs/agents/hooks.json` | the Bash hook's `unguarded_sequence` and `release_guard` checks |

`AGENTS.md` stays the entry point and points at these files; it does not repeat
them.

## `docs/agents/publishing.md`

```markdown
# Publishing

## Branches
- Everyday destination: `dev`. Release destination: `main`.
- `main` only receives a SHA that `dev` receives in the same push.
- Base branch for cleanup: `dev`.
- Words that authorize the release branch, e.g. "ship". Without one of them in
  the request, a push goes to the everyday branch only.
- Auto-push of green `orchestrate` batches: allowed on a separate everyday
  branch (e.g. `dev`); on a single-branch `main` repo, state whether batches
  auto-push or wait for an explicit push.
- Worktrees: where they live and who owns them, e.g. `.claude/worktrees/`,
  created and removed by `<lane tool>` or `git worktree remove`.

## Gate
- What runs before a push and who runs it, e.g. "the pre-push hook runs
  `<command>` on the pushed commits; do not run it by hand first".

## Push
- Command, e.g. `<promote-tool> promote <sha>` for `dev` and
  `<promote-tool> promote <sha> --ship` for `dev` and `main`; or
  `git push origin <sha>:refs/heads/dev` when there is no tool.
- Landing a task branch, e.g. "rebase onto `origin/dev`, push the tip".

## CI
- Workflows per branch, how to find the run for a SHA, how to tell an
  infrastructure failure, when the push counts as finished.

## Release
- How to cut a version and when; how to publish, from where; what waits for CI.
- Downstream steps a release triggers and who must approve them; any standing
  approval, with its scope.

## Install, deploy, restart
- Steps after a publish, and steps that run without one (a local install, a
  deploy, a service restart), each with its command and how to verify it.

## Report
- What the push report must include beyond the defaults.
```

## `docs/agents/checks.md`

```markdown
# Checks

## Focused
- Per area: the command that checks one change quickly (a test file, a filter).
- Local source links (optional): how to point the app at a sibling owned-package
  checkout during interactive iteration (workspace or env-var override), keeping
  local paths out of Git.

## Full gate
- The command, how long it takes, what it covers, when to run it (usually once,
  before the push, or only through the hook).
- What it needs running (a database, a service) and the command that starts it.
  The gate fails when one is missing; only a focused local run may skip those
  suites, and it says so.

## Heavy checks
- Which commands are heavy and the wrapper that takes a machine slot for them,
  e.g. `slotfather run -n 2 --priority normal --ticket <id> --label "<task or
  ticket> <what it does>" -- <command>` (`normal` is the default; ticket is
  optional; the label is required). Include mutation or gap scans such as
  `oracle-gaps` here when the project uses `@tanstack/oracles`.
- Performance or benchmark commands and their realistic dataset or workload, if any.

## Browser and visual
- How to run them, how to check a changed screen, where pictures go.
- The launcher for each engine (Chromium, Firefox, WebKit, Safari) and the
  screenshot command with its widths and themes; which engines still need the
  owner's one-time setup.

## Pins
- Every pinned dependency or tool version kept for a reason, with the reason
  and the condition for removing it.

## Review
- Project rules the reviewer checks on top of the documented standards, and
  what it ignores. When using `@tanstack/oracles`, name the installed
  `oracles-review/SKILL.md` path and law-protection policy, and list the
  modules whose result depends on the order of events, each with its oracle
  file or the ticket for its missing law.
- Reviewer model, only when it differs from what `bin/role review` picks,
  with the reason, e.g. "Fable high: Neon has no access to this repository".
```

## `docs/agents/domain.md`

Pointer map to the project's domain docs (`domain.md` links to the glossary; it
does not hold the glossary terms itself).

```markdown
# Domain
- Glossary: `<path>` (default `GLOSSARY.md` at the repo root, or a map of contexts).
- ADRs: `<dir>` (default `docs/adr/`), numbered `0001-slug.md`.
- Compatibility policy, if the project has one.
- Research notes: `<dir>`, one cited file per question.

## Owned dependencies
Optional table for sibling packages you own (not third-party npm packages), so
agents fix package defects at the owner instead of writing consumer workarounds.
Keep local checkout paths out of Git (they live in `~/.config/mastack/friction.json`);
link `docs/agents/publishing.md` for prerelease or version-bump delivery rules.

| Package | Owns | Tracker | Delivery |
|---|---|---|---|
| `@scope/ui-kit` | Shared primitives, tokens, component lint | `owner/ui-kit` | See `publishing.md` |
```

## `docs/agents/issue-tracker.md`

```markdown
# Issue tracker
- Tracker and project, e.g. GitHub Issues in this repository, or a local
  `.scratch/` directory.
- Commands to list, read, create, comment, close, link dependencies.
- Labels or states that mean "waiting on the owner", "blocked", "in progress".
- Reconciliation: what to record when work linked to an issue is committed or
  shipped, and the rule to close only completed scope.
- Language for issue text.
```

## `docs/agents/orchestration.md`

```markdown
# Orchestration

## Lane tool
- Command and how it launches, lists, lands and removes lanes; or "none":
  worktrees, branches and `gh`.

## Report labels
- Lines every lane report ends with, besides the pack's (`Branch:`, `SHA:`,
  `Checks:`, `Outside claims:` ...), e.g. `Receipt: <path>` and
  `Ticket comment: <link>`.

## Review
- When lanes are reviewed (per lane, per batch) and what blocks a land. The
  reviewer model comes from `checks.md` under Review, else `role review`.

## Owner queue
- Where questions and approvals for the owner go and how they are batched,
  e.g. one numbered message plus the "waiting on the owner" label from
  `issue-tracker.md`.

## Implementer brief
- Project additions to the pack's implementer brief: receipts, paths lanes
  must not touch, the slot wrapper, anything a lane would otherwise get wrong.
```

## `docs/agents/ui-review.md`

The owner's settled UI decisions, read by the UI critic before it looks at a
screen. Each entry is a decision the owner actually made, with its reason and
date; the critic's own preferences and rules the design system already documents
stay out. Aim for under 40 entries: merge repeats into one broader rule.

```markdown
# UI decisions

## Decisions
- **<Rule>.** <Reason>. (<date of the owner's remark>)

## Left to judgment
- <Where the owner chose differently on purpose, so the critic does not turn it into a rule.>
```

## `docs/agents/hooks.json`

Machine-read, so JSON. The project's own mutating steps: the unguarded-sequence
check denies them after `;` or a newline whose earlier step may have failed,
like `git push`. The hook reads the file of the session's worktree, else of its
main checkout.

```json
{
  "lanefather_commands": ["tools/lane"],
  "mutating_steps": ["deploy/deploy.sh"],
  "release_standing": {"packages": ["@scope/pkg"], "levels": ["patch", "minor"]}
}
```

`release_standing` is the owner's standing permission for routine releases,
read by the release guard from the file in the commit the remote's `main`
points at (`git ls-remote origin`; a local branch or an unlanded edit does not
count). It names the package, by its `package.json` name, that agents may
release and publish without asking, and the levels (`patch`, `minor`; both when
left out, none for `[]`). The guard supports one publishable package per
repository, at the root or in `packages/<name>`. Declare it only after its
first publication. Say the same in `publishing.md` under Release.

`lanefather` has shared mutation semantics, including its global `--config PATH`
and `--config=PATH` forms. `lanefather_commands` names project wrappers with that
same CLI; paths match literally or by suffix, including absolute/interpreter forms.
The machine file can declare wrappers too. Keep project deployment/install scripts
in `mutating_steps`; existing entries remain supported.

A step is `PROGRAM [VERB] [--OPTION]...`. PROGRAM matches the command's path
or its end after a `/` (`tools/lane` matches `$ROOT/tools/lane`, also run
through `bash` or `python3`); VERB must be the first argument; with OPTIONs,
one of them must follow the verb (`--mark` matches `--mark=clean`). Keep the
list to steps that change shared state: landing, promoting, deploying,
installing.

## Workaround marks

Mark every workaround for someone else's bug or missing feature where it lives:

```
UPSTREAM(owner/repo#123): what this works around; remove when <condition>.
```

A lint rule should require the link on every mark. Then the list of workarounds
to revisit after a dependency update is a `grep`, not a memory. Pins kept for a
reason are listed in `checks.md` or next to the pin itself.

## Skills with a pack skill's name

A pack skill installed for the user and a project skill with the same name do
not combine:

- Claude Code runs the user-level one: enterprise beats personal, personal beats
  project ([Claude Code docs](https://code.claude.com/docs/en/skills), "Resolve
  skills that share a name"). A project's own `push` stops running the moment
  the pack's `push` is installed.
- Codex does not merge two skills that share a `name`, and both can appear in
  skill selectors; which one it picks is not documented
  ([Codex docs](https://learn.chatgpt.com/docs/build-skills)).

So install a pack skill that a project also has only after that project's copy
is removed and the `docs/agents/*.md` files the pack skill reads are in place
(for `push`, `release` and `finish`: `publishing.md`). `bin/install` reports
each such project skill as a shadow and holds the pack skill back until then.
