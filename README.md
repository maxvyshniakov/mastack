# mastack

A concise skill pack, model router, and mechanical hook suite for coding agents
(Claude Code, Codex CLI, Antigravity / T3 Code) that already know how to code.
Each skill is a process with a trigger: when to start, what to check, what to
report, and what never to do. Every rule earned its place — many of them
through an incident.

The design and thinking skills distil and sharpen ideas from
[Matt Pocock's skills](https://github.com/mattpocock/skills), and the
performance-vetting, blast-radius, and eval-blinding practices draw on
[Lauren Tan's pstack](https://github.com/cursor/plugins/tree/main/pstack). The delivery and
shipping skills encode a disciplined multi-agent workflow: **one worktree per
agent**, blind independent review, a promote tool that owns the main branches,
and CI followed to a final result. A set of Bash and lifecycle hooks turns
mechanical rules into hard checks instead of hoping a model remembers prose.

**Status.** One developer's daily setup, published as-is. Runs on **macOS and
Linux** with Claude Code, Codex CLI, and Antigravity / T3 Code (Safari checks in
`browser-verify` are macOS-only). Development happens on `main`; tagged releases
carry a [changelog](CHANGELOG.md). There is no support promise — a rule changes
when an incident proves it wrong. Take what fits, adapt the rest.

## Why mastack

- **Built for strong modern models — zero hand-holding.** Lines are pruned by
  the *no-op test* ("would a strong model do this without being told?"), backed
  by scenario evals (runnable with `--without-skill` and `--repeat`). No textbook
  "what is Red-Green-Refactor" filler: `tdd` goes straight to public seams,
  independent expected values, the cheapest layer (`model` / `render` /
  `browser` / `process`), zero sleeps, and non-tautological assertions.
- **Warm-context garden (high leverage, low extra output).** Standard
  agent loops wear blinders: implementers build strictly to spec, reviewers check
  strictly against spec. Here every role notes the defects it saw outside its
  task while its context is already warm, and checks them once the task is done:
  location, proof, and cost, or it is left out. Each one is then fixed, filed
  under the `garden` label, or rejected, and stale ones expire
  ([one contract](skills/orchestrate/references/garden.md) for all skills).
- **Blind independent review with falsifiers and no patch code.** A dedicated
  judgment model reviews blind (`models.toml` + `bin/role` routing). Every
  finding carries a concrete **falsifier** (run first as a failing test; if it
  passes, auto-reject) and **fix direction without patch code** (preventing
  symptom-anchoring), capped at one fix round per lane.
- **Architecture and design core (distilled from Matt Pocock's skills).**
  `grill-me` settles one decision at a time with a recommendation while updating
  the live domain glossary and ADRs; `architecture` (deep modules,
  seams/adapters, deletion test, explicit state machines, *design it twice*)
  draws clear module boundaries and testable seams; `to-spec` emits contract
  tickets; `prototype` tests UI ideas as real-page `?variant=` variants.
- **Closed-loop audits that keep the system sharp.** `audit` (token burn via
  `tokenfather`, top-3 transcript waste, verify/flake timing, and slow/flaky
  test suites), `retro` ("prove it bites", package friction via `bin/friction`,
  test blindspots, promoting recurring findings to mechanical checks, and
  explicit rule pruning), `agent-docs` (keeping prompts lean and
  non-contradictory), and `deps-update` (forward pass + back pass retiring
  fixed `UPSTREAM(...)` workarounds).
- **Concise, reusable, deterministic where an LLM isn't needed.**
  [CONTRACT.md](CONTRACT.md) separates portable process from repo facts
  (`docs/agents/*.md`), so one skill pack works across repositories without
  guessing. Deterministic CLIs (`bin/role`, `bin/quiet-cap`, `bin/friction`,
  `bin/check`, `bin/sync-docs`) and safety hooks (`git_guard`,
  `lease_guard`, `docker_desktop`, `docker_data`, `simctl_boot`,
  `pgrep_self_match`) enforce hard invariants mechanically instead of relying on prose.

## Companion suite: `fathers`

Non-obvious rules in `mastack` carry a one-line reason so future edits do not
drop incident guards. For execution mechanics, guarded process teardown, and
historical telemetry, pair `mastack` with the public
[`fathers`](https://github.com/maxvyshniakov/fathers) CLI suite
(standard-library Python 3.11+, macOS and Linux):

| Tool | Role alongside `mastack` |
|---|---|
| [`slotfather`](https://github.com/maxvyshniakov/fathers/tree/main/slotfather) | Machine capacity queue and leases for heavy checks (`lease_guard`) |
| [`lanefather`](https://github.com/maxvyshniakov/fathers/tree/main/lanefather) | Optional reviewed-tree stamps (`lanefather stamp review`) and lane helpers |
| [`spawnfather`](https://github.com/maxvyshniakov/fathers/tree/main/spawnfather) | Owned lifetimes and guarded teardown for long-lived processes and worktrees (supersedes `junkfather`; `mastack` hooks recognize both names) |
| [`tokenfather`](https://github.com/maxvyshniakov/fathers/tree/main/tokenfather) | Multi-provider token usage history for `audit` |
| [`godfather`](https://github.com/maxvyshniakov/fathers/tree/main/godfather) | Unified terminal dashboard across the suite |

**`fathers` is public and optional.** Delivery and shipping skills work cleanly
without it via T3 Code `delegate_task` or plain Git worktrees, branches, and
`gh` (`audit` reads `tokenfather` when present).

## Flow

```mermaid
flowchart TD
  subgraph design ["Design & Plan"]
    idea(["Idea"]) --> grill["grill-me"]
    grill <-.-> proto["prototype / research"]
    grill --> arch["architecture"]
    arch --> spec["to-spec (contract tickets)"]
    roadmap["roadmap"] -.-> spec
  end

  subgraph build ["Build & Blind Review"]
    orch["iterate (default) / orchestrate (2+ parallel workers)"] --> loop["tdd / debug + Garden"]
    loop --> lane_commit["commit on lane branch"]
    lane_commit --> review["blind-review"]
    review -.->|"1 fix round"| loop
    lane_commit -.->|"UI / perf / rating"| checks["browser-verify / benchmark / rate"]
    review --> land["land to integration + batch gate"]
  end

  subgraph ship ["Ship (finish)"]
    push["push"] --> release["release"] --> cleanup["cleanup"]
    pr["babysit-pr"] -.-> push
  end

  subgraph audit ["Closed-Loop Audits"]
    env_audit["retro / agent-docs"]
    eng_audit["audit / deps-update"]
  end

  spec --> orch
  spec -.->|"single session"| loop
  land --> push
  ship -.->|"incidents, friction & telemetry"| audit
  audit -.->|"tighter skills, hooks & contracts"| design
  audit -.->|"gates, ratchets & model routing"| build
```

- **Design & Plan**: `grill-me` settles an idea one question at a time with
  recommendations, updating the glossary and ADRs; `prototype` and `research`
  answer questions talk cannot; `critique` gives a verdict without
  executing, by default from a multi-model council. Multi-session work starts in
  `roadmap` (a map of decision tickets), checks boundaries with `architecture`,
  and joins at `to-spec` to produce contract tickets.
- **Build & Check**: `iterate` is the default day-to-day workflow (one worktree,
  fast commits, checkpoint blind-review, single gate + promote); `orchestrate`
  is for 2+ parallel implementer agents, each in its own worktree via T3
  `delegate_task(isolation: "worktree")` or plain git worktrees. A bug with no
  clean seam is an `architecture` finding. `blind-review` checks blind with a
  dedicated review model and allows one fix round; `browser-verify` proves UI
  across Chromium, Firefox, WebKit, and Safari; `benchmark` vets performance
  measurements and runs frozen-harness hillclimb loops; `rate` drives work to
  10/10 against a fixed rubric with blind re-scoring.
- **Ship**: `finish` chains `commit`, `push`, `release`, and `cleanup` in order,
  stopping on first failure and reporting risk and what stays unverified.
  `babysit-pr` takes an open pull request through checks and review threads.
- **Closed-Loop Audits**: `audit` for token burn, top transcripts, and
  slow/flaky test suites; `retro` for incident retros, package friction, test
  blindspots, and rule pruning; `agent-docs` for prompt hygiene; and
  `deps-update` to move pins and retire fixed workarounds.
- **Between sessions**: `status` reports what runs, blocks, or waits for you;
  `handoff` writes a clean pause file for the next agent.

## Skills

| Skill | Use it for |
|---|---|
| [grill-me](skills/grill-me/SKILL.md) | Settling a plan by interview; glossary and ADRs as you go |
| [critique](skills/critique/SKILL.md) | "What do you think?": judgment, no execution |
| [roadmap](skills/roadmap/SKILL.md) | A map of decision tickets for work bigger than one session |
| [prototype](skills/prototype/SKILL.md) | Throwaway code that answers one design question |
| [research](skills/research/SKILL.md) | A background agent, primary sources, one cited file |
| [to-spec](skills/to-spec/SKILL.md) | The agreed design as a spec and contract tickets |
| [architecture](skills/architecture/SKILL.md) | Finding shallow modules, designing an interface twice |
| [orchestrate](skills/orchestrate/SKILL.md) | 2+ parallel implementers in their own worktrees, blind review, one gate per batch |
| [iterate](skills/iterate/SKILL.md) | Default day-to-day workflow: one worktree, fast commits, checkpoint review, single gate + promote |
| [tdd](skills/tdd/SKILL.md) | Red-green slices at public seams |
| [debug](skills/debug/SKILL.md) | Reproduce first, falsifiable hypotheses, fix the class |
| [benchmark](skills/benchmark/SKILL.md) | Vet performance numbers and run frozen-harness hillclimb loops |
| [blind-review](skills/blind-review/SKILL.md) | Blind two-axis review by a fresh judgment model |
| [review-ui](skills/review-ui/SKILL.md) | A fresh critic on the running screens, against the owner's decisions |
| [browser-verify](skills/browser-verify/SKILL.md) | A UI change proven in every engine, off the owner's screen |
| [rate](skills/rate/SKILL.md) | A fixed rubric, fixes, a blind re-score until 10/10 |
| [commit](skills/commit/SKILL.md) | Staging and committing only this task's files |
| [push](skills/push/SKILL.md) | Publishing the chain by SHA, CI to a final result |
| [babysit-pr](skills/babysit-pr/SKILL.md) | A PR's checks and review threads: verified, fixed with tests, answered |
| [release](skills/release/SKILL.md) | Cutting a version late, publishing from a clean checkout |
| [finish](skills/finish/SKILL.md) | The whole chain in one request, with a risk report |
| [cleanup](skills/cleanup/SKILL.md) | Merged branches, worktrees, stray processes |
| [deps-update](skills/deps-update/SKILL.md) | Updating every pin, then retiring fixed workarounds |
| [status](skills/status/SKILL.md) | What runs, what waits for you, what is blocked |
| [handoff](skills/handoff/SKILL.md) | A clean pause and a handoff file |
| [audit](skills/audit/SKILL.md) | Cost & speed audit: token burn, top transcripts, and slow/flaky test suites |
| [retro](skills/retro/SKILL.md) | Session retros, package friction, test blindspots, and pruning stale rules/hooks |
| [agent-docs](skills/agent-docs/SKILL.md) | Writing and auditing what agents read |
| [video-feedback](skills/video-feedback/SKILL.md) | Recorded feedback to timestamped, verified requirements |

The model can invoke every skill, so a request in your own words, in any
language, reaches it. Descriptions stay short and in English
because the model matches requests against them.

## Requirements

- **Harnesses:** Claude Code, Codex CLI, Antigravity / T3 Code, or any
  combination. Skills are plain `SKILL.md` folders; the Bash/lifecycle hooks are
  for Claude Code.
- **OS & runtime:** macOS or Linux with Git, Bash, and Python 3.11+. Safari
  checks in `browser-verify` are macOS-only.
- **GitHub CLI:** `gh`, signed in, for skills that read or write issues, pull
  requests, and CI (`push`, `status`, `orchestrate`, `blind-review`,
  `babysit-pr`).
- **Optional:** the public [`fathers`](https://github.com/maxvyshniakov/fathers)
  suite ([`slotfather`](https://github.com/maxvyshniakov/fathers/tree/main/slotfather)
  for machine slots and `lease_guard`,
  [`lanefather`](https://github.com/maxvyshniakov/fathers/tree/main/lanefather)
  for optional reviewed-tree stamps (`lanefather stamp review`),
  [`spawnfather`](https://github.com/maxvyshniakov/fathers/tree/main/spawnfather)
  for owned process/worktree lifetimes,
  [`tokenfather`](https://github.com/maxvyshniakov/fathers/tree/main/tokenfather)
  for `audit`, and
  [`godfather`](https://github.com/maxvyshniakov/fathers/tree/main/godfather)
  for live visibility — delivery and shipping skills work without them via T3
  `delegate_task` or plain worktrees, branches, and `gh`, while `audit` reads
  `tokenfather`); `ffmpeg` and a local Whisper for `video-feedback`;
  Playwright (and Safari Technology Preview on macOS) for `browser-verify`.

## Install

```sh
git clone https://github.com/maxvyshniakov/mastack ~/mastack
~/mastack/bin/install --dry-run                    # show what it would do
~/mastack/bin/install --pin v0.5.0                 # install from a tag-pinned worktree (--update to move)
~/mastack/bin/install --skip push,release,finish   # symlink the rest into ~/.claude/skills and ~/.agents/skills
~/mastack/bin/install --only push                  # add one later
~/mastack/bin/install --uninstall --only push      # remove one; without --only/--skip, all
```

`~/.claude/skills` is where Claude Code reads user skills and
`~/.agents/skills` where Codex does; `--target DIR` picks other directories.
Links point at the checkout, so `git pull` updates every agent at once. An
existing entry with the same name in the user skill directories is left alone
and reported. Without `--skip hooks`, install also registers the Claude Code hooks
(`bash_guard`, `agent_role`, `delegate_brief`, `agent_docs_guard`, and configured
`lifecycle` handlers) and removes
any legacy `friction_hook.py` entry, which need `~/.config/mastack/hooks.json`
first (see [Hooks](#hooks)); `--skip hooks` installs skills only.

A user-level skill beats a project skill of the same name in Claude Code, and
Codex shows both (see [CONTRACT.md](CONTRACT.md#skills-with-a-pack-skills-name)).
So the installer reads, without changing them, every Git repository directly
under `~` (`$MASTACK_SCAN_ROOT` to look elsewhere), plus any `--project DIR`
and the directories listed in `~/.config/mastack/projects`, and holds back any
pack skill a project also has in `.claude/skills` or `.agents/skills`.
Worktrees are marked as copies of their repository:

```
shadow push: ~/app/.claude/skills/push (project has docs/agents/publishing.md)
shadow push: ~/app-wt-2/.claude/skills/push (copy: worktree of ~/app)
```

Remove the project's copy first, then install the pack skill; `--force`
installs it anyway. Repositories listed in `~/.config/mastack/ignore` (same
format; frozen or archived ones) are not checked, nor are their worktrees.
`$MASTACK_CONFIG` moves `~/.config/mastack`.

Before installing:

- `push`, `release` and `finish` follow `docs/agents/publishing.md`. Give each
  project you use them in that file first; without it they can only push to the
  branch's upstream, which skips whatever the project's own push flow does.
- `critique` replaces a standalone "what do you think" skill or global rule.
  Remove those yourself (for example `what-do-you-think` in the skill
  directories and the matching rule in your global agent instructions) so two
  instructions do not compete.

[docs/global-agents.md](docs/global-agents.md) holds two sections for your global
agent instructions: Model Routing (run `bin/role` before delegating) and Execution
Floor (use the project's own check and publish commands). When neither
`~/.agents/AGENTS.md` nor `~/.claude/CLAUDE.md` has them, install suggests adding
them, once (`~/.config/mastack/global-agents-suggested` records that; delete it to
be told again). It never edits those files.

### Adopting part of it

- **A few skills.** `--only` picks them. These work in any repository without
  project files: `critique`, `grill-me`, `prototype`, `research`, `tdd`,
  `debug`, `benchmark`, `rate`, `handoff`, `retro`, `agent-docs`, `video-feedback`. The
  shipping skills (`commit`, `push`, `release`, `finish`, `cleanup`,
  `orchestrate`, `status`) pay off once the project has the
  [contract files](#project-contract).
- **Without the installer.** Copy a skill's folder into a project's
  `.claude/skills/` or `.agents/skills/`. Keep `agents/openai.yaml` beside
  `SKILL.md`; Codex reads its display name and invocation policy.
- **Hooks only.** `bin/install --only hooks`, or run one check alone as a hook:
  each `hooks/<check>.py` reads Claude Code's hook JSON on stdin.

## Project contract

[CONTRACT.md](CONTRACT.md) lists the files a project keeps under
`docs/agents/` and which skills read each: `publishing.md` (branches, the push
command, CI, releases), `checks.md` (focused and full checks, heavy-check
wrapper, review rules), `domain.md` (glossary and ADRs), `issue-tracker.md`,
`orchestration.md` (lane tool, report labels, owner queue), `review-ui.md`
(the owner's settled UI decisions) and `hooks.json`
(the project's own mutating steps for the hook). Each file has a template
there; a section the project leaves out means the skill's default. This
repository's own [docs/agents/](docs/agents/) is a small example.

## Models

[models.toml](models.toml) maps six roles (`implement`, `review`, `review-ui`, `architect`,
`research`, `scout`) to an ordered list of models with effort, and optional `forbid_models`
guards; the current order is in that file. `research` is for analytical
primary-source and code investigations, `scout` for mechanical pointer-only
search.
`bin/role <role>` evaluates local role pins, `active_families`, and temporary
cooldowns of a model or a family (`--cooldown`, and usage limits read from T3
Code's store) and prints the model, effort,
and headless command (from `[cli.*]` or T3 Code `delegate_task`); skills that
start another model run it via their own `scripts/role` symlink. [models.md](models.md) explains the rationale. The model IDs
are the author's; edit the table, not the skills, to use yours.

## Hooks

`bin/install` registers Claude Code hooks in `~/.claude/settings.json`:
`hooks/bash_guard.py` on `PreToolUse[Bash]`, `hooks/agent_role.py` on
`PreToolUse[Agent]`, `hooks/delegate_brief.py` on
`PreToolUse[mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_send|mcp__t3-code__t3_thread_send_attachments|mcp__t3-code__tool_call]`,
`hooks/agent_docs_guard.py` on `PreToolUse[Edit|Write]`,
`hooks/stalled_stop.py` on `Stop`, and `hooks/lifecycle.py` for configured `lifecycle` events (and cleanly removes
any legacy `hooks/friction_hook.py` entry).
`bash_guard.py` runs every check below in one process and imports a check only
when the command holds the text it looks for. Each check is a standalone module
and runs alone as a hook too; its docstring defines exactly what it denies.

| Check | Denies |
|---|---|
| `git_guard` | a mutating git step piped into a filter mid-chain; pushing `main`, `dev` or `HEAD` by name in a configured primary checkout's repository (`push-by-name`); force pushes and `--no-verify`; discarding uncommitted work in a configured primary checkout (`shared-checkout`); untagged or implicit stash use; `git worktree remove` of one repository inside a T3 bundle (`bundle-worktree`), naming `worktree-gc` instead |
| `pgrep_self_match` | a `pgrep -f` that waits (an if, while or until condition, a loop body) or a `pkill -f` anywhere, whose literal pattern matches its own command, so it finds every agent shell running that text (a wait loop never ends); an option after the pattern (`pkill -f X -P 1`), which macOS reads as one more pattern |
| `docker_desktop` | quitting, killing or restarting Docker Desktop (`killall`/`pkill` of its processes, `kill` of a pid found by name, `docker desktop stop`/`restart`, plus on macOS `osascript` quit and `open` without `-g` and `-j`); the message names `docker compose restart`, `docker compose up -d --force-recreate`, `docker info` and `open -gja Docker`. Other docker CLI use and OrbStack's `orb`/`orbctl` pass |
| `docker_data` | erasing Docker volumes: `docker compose down -v`, `docker compose rm -v`, `docker volume rm`/`prune`, `docker system prune --volumes`, also with `podman` and `nerdctl`. A throwaway project (`-p`) or volume passes: its name holds `tmp`, `temp`, `test`, `scratch`, `rehearsal` or `throwaway`, or a random id made in the same command. `docker rm -v`, which removes only anonymous volumes, passes |
| `simctl_boot` | `xcrun simctl boot` (or `bootstatus -b`) not run under `spawnfather own --kind simulator` (or legacy `junkfather own --kind simulator`), which shuts the simulator down at session end or its TTL; the message shows the wrapped command. Passes when neither is installed |
| `lease_guard` | a `kill`, `pkill` or `killall` that reaches a process inside another holder's `slotfather` lease; passes when slotfather is absent |

A deny from any check wins and names each check that denied. Every check fails
open: unreadable input, configuration or project files let the command run, and
a check that crashes is logged to `guard.log` and skipped. Parsers run first;
`lease_guard` runs last only while nothing is denied, sharing a time budget
below the hook's timeout so a slow `slotfather` cannot drop a deny already
found. Release and publish protection lives in infrastructure (GitHub Branch
Protection, npm Trusted Publishing / OIDC with GitHub Environment approval, and
no local publish tokens) rather than shell parsing.

- **Agent role hook**: `bin/install` also registers `hooks/agent_role.py` as a
  `PreToolUse` hook for the `Agent` tool so a subagent launch naming `Role: <role>`
  fills in the role's model and effort from `models.toml` when omitted.
- **Stalled stop hook**: `hooks/stalled_stop.py` holds a T3 Code coordinator's
  stop once, in Claude Code and in Antigravity, when a run it delegated has
  waited 2 minutes or more for its provider, and names the task, the model, the
  wait and a known reset. It reads T3 Code's store (read-only) and
  `provider-health.json`, runs nothing, keeps no state, writes only `guard.log`
  on an error, and lets every stop outside T3 Code through.
- **Delegate brief hook**: `hooks/delegate_brief.py` also denies a message to a
  delegated thread whose model is in cooldown. It runs before T3 Code's
  `delegate_task`, in Claude Code and in Antigravity, so an orchestrator that
  lost the skill to a context compaction still launches whole briefs. It puts
  `Role: <role>` and the pointer to `implementer.md` or `reviewer-brief.md` on
  top of a `task` that lacks them, turns a header line `Skills: debug, benchmark`
  into a `Read <path>/SKILL.md` line per skill that has none yet (a project's
  own skill wins over the pack's, an unknown name is denied, and no skill is
  guessed without the line), fills a missing `target` model or reasoning
  option as `bin/role <role>` would (an explicit model with its option stays),
  and denies an implementer that would edit a main checkout: no
  `isolation: "worktree"`, no worktree path in the task, and a session that is
  not in a worktree itself. It also denies a fifth implement lane while four
  work on the machine, counted in T3 Code's own store; a launch that is not in
  the store yet holds a place for up to a minute. To launch one more anyway,
  the owner puts `LANE_CAP_OK="<reason>"` in the first lines of the task; the
  reason goes to `guard.log`. And it denies a launch whose explicit model is in
  cooldown, which T3 Code would park without an error, naming the end of the
  cooldown, the child threads already parked and what `bin/role` gives instead;
  the owner passes it with `COOLDOWN_OK="<reason>"`, logged the same way.
- **Agent docs hook**: `hooks/agent_docs_guard.py` runs before `Edit` and `Write`
  in Claude Code, and `edit_file` and `write_file` in Antigravity. The first edit
  in a session of an `AGENTS.md`, `CLAUDE.md`, `SKILL.md`,
  `skills/*/references/*.md` or `docs/agents/*.md` is denied once with a pointer
  to the `agent-docs` skill, and passes when sent again; a subagent is reminded
  on its own. Other edits get no output, so they cost no tokens. It denies
  because added context would arrive only after the edit was written.
- **Lifecycle hooks**: commands that other tools want to run when a subagent
  or session stops, or before a Bash call that names them, go under `lifecycle`
  in the machine settings, by Claude Code event (`SubagentStart`,
  `SubagentStop`, `Stop`, `SessionStart`, `SessionEnd`, and `PreToolUse` for
  Bash calls). `bin/install` registers `hooks/lifecycle.py EVENT` once per
  listed event; `bash_guard.py` runs `PreToolUse` entries itself after its
  checks, only for non-denied commands containing one of the entry's `contains`
  strings. Every command gets the event JSON on stdin and its output is
  discarded, so lifecycle hooks never block a stop or tool call. Claude Code's
  `Stop` ends a turn, `SessionEnd` the session.

  A `PreToolUse` entry with `"background": true` runs only for a Bash call with
  `run_in_background`. One with `"rewrite": true` rewrites the call's input
  (`hookSpecificOutput.updatedInput`); `bash_guard.py` passes the first such
  answer to Claude Code without a permission decision of its own so Claude
  Code's rules judge the rewritten call. Denies are never rewritten; a failing,
  hanging, or silent rewriter leaves the call unchanged. `"allow": [rules]`
  manages matching `permissions.allow` entries while the entry is configured;
  `"replaces": [commands]` removes older Bash handlers a tool registered itself.
  Each lifecycle command runs in its own process group, killed whole on timeout.

  ```json
  { "lifecycle": { "SubagentStop": ["~/.local/bin/junkfather hook"],
                   "PreToolUse": [{ "command": "~/.local/bin/junkfather hook", "contains": ["junkfather"] },
                                  { "command": "<bin>/junkfather hook", "background": true, "rewrite": true,
                                    "allow": ["Bash(<bin>/junkfather background:*)"] }] } }
  ```
- **Machine settings**, `~/.config/mastack/hooks.json` (`$MASTACK_CONFIG`
  moves the directory), outside the repository: `checkouts` (configured primary
  checkouts protected for the owner while agents work in their own worktrees,
  where `push-by-name` and `shared-checkout` apply), `state_dir` (for
  `guard.log`, `owner-turns.jsonl`, `evals.jsonl`, `lane-reservations.json`, `provider-health.json` and `agent-docs-reminded.json`), `lane_records` (the lane tool's records, for `lease_guard`),
  and `slotfather` (its path when not on `PATH`). Start from
  `hooks/hooks.example.json`; `bin/install` refuses to register the hook while
  the file is missing. `{}` is a valid start: `push-by-name` and
  `shared-checkout` then protect no primary checkouts and `lease_guard` knows no
  lanes.

  ```json
  { "checkouts": ["~/code/app"] }
  ```
- **Overrides** are the owner's: a command starting `GIT_GUARD_OK="<reason>"`
  passes `git_guard`; `LEASE_GUARD_OK="<reason>"` and `DOCKER_DATA_OK="<reason>"`
  turn a `lease_guard` or `docker_data` deny into a permission prompt, where one
  reaches the owner. All are logged.
- **Install** from the main checkout (a worktree's path disappears with it, so
  it is refused): `bin/install --only hooks` registers just the hook,
  `--skip hooks` leaves settings alone, `--dry-run` prints the diff, and
  `--uninstall --only hooks` removes only mastack's entries. The registered
  command runs `bash_guard.py` through `sh` and lets commands through if the
  file is gone. In Bash groups, install replaces earlier per-check entries (an
  `agent-hooks` directory and `~/.claude/hooks/macos-shell-pitfalls.sh`) and
  commands recorded in `~/.config/mastack/hooks-installed.json`; it keeps every
  other entry, writes `settings.json.mastack-backup-<time>` first, follows a
  symlinked settings file, and retries if Claude Code wrote the file meanwhile.
- **What runs.** Checks parse command text; they never execute it. To decide,
  `git_guard` runs `git rev-parse` in directories the command names, and
  `lease_guard` (only on commands with `kill`) runs `slotfather status`, `ps`,
  and the read-only producer the command names (`pgrep`, `lsof -t`, or reading
  the pid file of `cat FILE`). Every check makes no network requests and fails
  open; a command the parser cannot read passes and is logged. The Bash
  checks write only `guard.log` in the state directory (default
  `$XDG_STATE_HOME/mastack`); the delegate and Agent hooks also keep
  `provider-health.json` there, the delegate hook `lane-reservations.json`, and the
  agent docs hook `agent-docs-reminded.json`. Hooks catch agent mistakes; they are not a
  sandbox, and a script file can bypass them.
- **Harness scope boundary.** Claude Code hooks (`PreToolUse` and `lifecycle`)
  run in **Claude-backed sessions** (standalone Claude Code and
  Claude-backed T3 Code threads). Non-Claude harnesses (Antigravity `agy` and
  Antigravity-backed T3 Code threads) do not run Claude Code hooks and instead
  rely on one named hook of their own (below), isolated worktrees and repository Git hooks (such as `lanefather` /
  `package-kit` `reference-transaction`).
- **Antigravity** has `PreToolUse` and `Stop` hooks in its own format. `bin/install`
  registers `hooks/antigravity_guard.py` as the hook `mastack` in
  `~/.gemini/config/hooks.json` and in the config directory T3 Code keeps per
  Antigravity account; it runs every `git_guard` rule with the same settings and
  override, and `docker_data`, which has no override there; the other guards are
  Claude Code only. The same named hook runs `hooks/delegate_brief.py` before
  `delegate_task`, `t3_thread_send` and `t3_thread_send_attachments`, matched as
  `mcp_t3-code_delegate_task|mcp_t3-code_t3_thread_send|mcp_t3-code_t3_thread_send_attachments|mcp_t3-code_tool_call|call_mcp_tool`: the direct,
  deferred-router, and lazy names Antigravity gives an MCP tool (delegations
  sent through the terminal `acp-mcp-call` fallback bypass MCP hooks), and
  `hooks/agent_docs_guard.py` before `edit_file` and `write_file`, and
  `hooks/stalled_stop.py` on `Stop`. Run
  `bin/install --only hooks` again after adding an account in T3 Code.
- **Codex** (0.165) has `PreToolUse` hooks with the same JSON contract
  (`hooks` feature, `hooks.json` or `[hooks]` in `config.toml`), but each hook
  must be trusted in `/hooks` before it runs and its shell tool's matcher name
  could not be confirmed, so `bin/install` does not register there yet. To try
  it by hand, add the same group to `~/.codex/hooks.json` with the matcher Codex
  reports for its shell tool, then trust it in `/hooks`.

## Friction journal and owner's turns

`bin/friction` reads new Claude Code, Codex, and T3 Code / Antigravity
transcripts once a day and keeps two things, both only on this machine:

- **Where agents misuse your packages**: TypeScript errors and lint findings
  about a package you own, in `$XDG_STATE_HOME/friction/events.jsonl`.
  `bin/friction report` ranks them and says when the data is stale or missing;
  `retro` starts from it.
- **What you said**: your own messages. `bin/friction turns --grep <regex>`
  searches them, so `blind-review` and `review-ui` can find a decision you
  already made instead of asking again.

```sh
bin/friction init                            # find your packages, write ~/.config/mastack/friction.json
bin/friction scan                            # read what is new since the last run
bin/friction plist > ~/Library/LaunchAgents/com.mastack.friction-scan.plist   # daily on macOS
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.mastack.friction-scan.plist
```

## Evals

`evals/<skill>/*.md` are scenarios: a prompt, a setup that builds a scratch
repository, and a grade that checks what the agent left behind.

```sh
bin/eval --list
bin/eval push --agent none                   # no agent: every grade must fail, which checks the scenarios
bin/eval push                                # real Claude sessions (default model: opus in models.toml)
bin/eval push --agent agy                    # Antigravity sessions (default model: neon in models.toml)
bin/eval push --agent codex --model <id>     # Codex sessions (explicit --model required)
bin/eval --history                           # latest run per scenario; marks never run and stale ones
```

A real run starts agent sessions and spends tokens. Some prompts are
deliberately in Russian, to check that a skill triggers from a request in
another language. See [evals/README.md](evals/README.md).

## Develop

- `bin/check` scans the tree for private details: IP addresses, home paths,
  e-mail addresses, issue references, tokens, plus your own patterns from
  `~/.config/mastack/private-patterns` (one regular expression per line, kept
  out of the repository). `bin/check --history` scans every commit. Without
  `--history` it then runs the tests (`*_test.sh`, `*_test.py`, `test_*.py`),
  including `tests/test_*.py` replaying `hooks/fixtures/` against each check
  and through the dispatcher. `.githooks/pre-push` runs it; enable with
  `git config core.hooksPath .githooks`. CI runs the same on every push and
  pull request.
- `bin/sync-docs --check` verifies `README.md` skills and `models.md` role
  tables against `skills/` and `models.toml`.
- `bin/role <role> --panel [N]` seats N models across families (default 3; two
  are enough, marked degraded), `--pair` two; an unknown family or model exits 2.
- `bin/role <role> --harness <auto|claude|codex|t3>` prints ready-to-use launch
  targets; `bin/role --cooldown <family|model> <duration>` temporarily skips an
  exhausted family, or one model by short name or id, via
  `provider-health.json`; `0` ends it. Cooldowns are also found in T3 Code's
  store (read-only, and only after it changed): a usage limit cools its model
  until the reset, or the family when two of its models share a reset, and a
  launch the provider has not taken for 2 minutes cools its model for 30, unless
  a reset is known. A later run on the model ends them. `bin/role` and the Agent
  and delegate hooks also run `t3 usage limits` (`$T3CODE_CLI_PATH`, else
  `~/.t3/bin/t3`) for up to 2.5 seconds, at most once a minute while T3 Code
  writes to its store: a used-up window cools its model or family until the
  reset, a newer reading with room, or a completed run that started after the
  reading. The account's email address in that answer is neither stored nor
  logged. JSON answers list cooldowns under `quotas`.
  `MASTACK_T3_STORE` names another store; empty, it turns all of this off.
- `bin/quiet-cap -- <cmd>` caps >8K command output to a temp log file.
- `bin/ci <repo> <sha>` prints the CI runs of a commit after making a short
  SHA full, and exits 0 only when runs exist, are completed and none failed
  (1 failed, 2 unreadable, 3 no runs, 4 still running).
- `bin/garden add|seen|list|migrate` files, re-sights, lists and labels `garden`
  issues through `gh`; `add` refuses items below the floor (exit 1) and paths an
  open item already covers (exit 3).
- After a new model ships: run the evals (use `--without-skill` for no-op
  checks), then reread each skill and delete any line the model would follow
  without being told.
- [CONTRIBUTING.md](CONTRIBUTING.md) says what a change needs;
  [SECURITY.md](SECURITY.md) how to report a problem and what the hooks run.

## License

MIT. See [LICENSE](LICENSE). Ideas in `grill-me`, `roadmap`, `prototype`,
`research`, `to-spec`, `orchestrate`, `architecture`, `tdd`, `debug`,
`blind-review`, `agent-docs` and `retro` come from
[Matt Pocock's skills](https://github.com/mattpocock/skills), also MIT, and
ideas in `benchmark`, `tdd`, `architecture`, `debug`, `blind-review`,
`grill-me`, `research`, `agent-docs`, `retro`, `audit`,
`orchestrate`, `babysit-pr`, `browser-verify`, `finish`, and `bin/eval` draw on
[Lauren Tan's pstack](https://github.com/cursor/plugins/tree/main/pstack), also
MIT; the texts here are rewritten, and both notices are in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) with the tools the pack runs
but does not ship.
