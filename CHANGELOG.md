# Changelog

## Unreleased

- **`deps-update` re-checks shims on patch bumps and aligns callers.** The
  inventory covers unmarked couplings (patched globals, private channels, quirk
  filters) and names the package behind each, also a transitive one. A coupled
  package gets its changelog read on every bump, an uncoupled one on minors and
  majors only. Every kept shim needs a gated test against the installed package.
  Small behavior changes are aligned at once, larger proven costs become `Garden`
  items, and optional features are one report line under **Candidates**.
- **A used-up limit cools its model before a run fails on it.** `bin/role` and
  the Agent and delegate hooks ask `t3 usage limits`, at most once a minute
  while T3 Code runs, and cool the model (`seven_day_fable`) or family
  (`five_hour`, `seven_day`, `gemini-5h`, `gemini-weekly`) whose window is at
  100%, until it resets or a newer reading shows room.
- **A message to a delegated thread on a model in cooldown is denied.**
  `hooks/delegate_brief.py` now also checks `t3_thread_send` and
  `t3_thread_send_attachments`; sends to threads that are not delegated pass.
  Run `bin/install --only hooks` to register the wider matcher.
- **A coordinator hears about a parked run before it stops.**
  `hooks/stalled_stop.py` holds the stop once, in Claude Code and Antigravity,
  when a run it delegated has waited 2 minutes or more for its provider, and
  names the task, model, wait and known reset. `bin/install --only hooks`
  registers it.
- **The first edit of an agent instruction file waits for the `agent-docs`
  skill.** `hooks/agent_docs_guard.py` denies a session's first edit of an
  `AGENTS.md`, `CLAUDE.md`, `SKILL.md`, `skills/*/references/*.md` or
  `docs/agents/*.md` once, with a pointer to the skill, in Claude Code and
  Antigravity. Other edits cost no tokens. Run `bin/install --only hooks` to
  register it.
- **`bin/install` suggests two sections for your global `AGENTS.md`.**
  `docs/global-agents.md` holds Model Routing and Execution Floor;
  `test_skill_lint.py` keeps its role list equal to `models.toml`. Install names
  the sections you lack, once, and never edits the file.
- **A single model can be in cooldown.** `bin/role --cooldown` takes a model's
  short name or id as well as a family, so Fable at its weekly limit leaves Opus
  in use. `provider-health.json` is now v2; a v1 file is still read. JSON
  answers, `--panel` included, list active cooldowns under `quotas`.
- **Usage limits and parked launches are found in T3 Code's store.** `bin/role`
  and the Agent and delegate hooks read it (read-only, only after it changed)
  and cool a model until its limit resets, or for 30 minutes when a launch on it
  waited 2 minutes without reaching the provider; two models of a family with
  the same reset cool the family. A later run on the model ends the cooldown,
  and `--cooldown <model> 0` ignores what was seen before it.
- **A launch on a model in cooldown is denied.** T3 Code parks such a launch
  without an error; `hooks/delegate_brief.py` now says until when, which child
  threads are already parked, and what `bin/role` gives instead. The owner
  passes one with `COOLDOWN_OK="<reason>"`.
- **A fifth implement lane on the machine is denied.** `hooks/delegate_brief.py`
  counts the implementers T3 Code is running right now, across projects and
  coordinators, and names them; `orchestrate` said "at most 4" and up to 10 ran.
- **Reviewed lanes no longer wait for a batch.** When no gate of the repository
  runs or queues, `orchestrate` promotes whatever is ready, be it one lane,
  instead of collecting 3–5 tickets. Lanes run focused checks only, never
  `lanefather verify --changed`: the gate repeated it.
- **`specify` is now `architect`, and `ui-review` is now `review-ui` everywhere**:
  the role, the skill, the report folder and the project's `docs/agents/review-ui.md`.
  Rename that file in a project that has `docs/agents/ui-review.md`. `bin/role`,
  briefs, launches and saved pins still take the old role names.
- **`research` runs at `high`.** It takes `opus`, then `neon`, both at `high`;
  it was `opus` and `carbon` at `medium`.
- **`architect` and `review` start with Fable.** Both now take `fable` (`high`),
  `carbon` (`medium`), `opus` (`high`), `neon` (`high`), so `--pair` is `fable` +
  `carbon` and `--panel` is `fable` + `carbon` + `neon`.
- **Shared standards and skill references have size caps.** `test_skill_lint.py`
  fails when the `<!-- standards -->` block passes 2,500 characters, or a
  `skills/*/references/*.md` file passes 180 lines or 9,500 characters, and
  when a skill keeps a Markdown file anywhere else.
- **`iterate` applies the Standards while writing.** Setup reads the list in
  `reviewer-brief.md` before the first edit, and each checkpoint starts with a
  self-check of the diff against it; before, only the reviewer saw it.
- **`orchestrate`'s `Skills:` example names only skills in this pack.** It listed
  `security-audit`, which the pack does not ship; `test_skill_lint.py` now
  checks the names in every `Skills:` line of the skills and the README.
- **`bin/check` asks for two machine slots instead of three.** On a four-slot
  machine three could not start beside a two-slot gate, so a push waited until
  the queue drained. It runs no more test files at once than its lease has cores
  (`SLOTFATHER_LEASE_CORES`).
- **The `iterate` checkpoint scenario wants a real review.** Any tool call that
  named `blind-review` passed it, also a read of the Standards; it now takes a
  reviewer, or the skill itself, before the promote. `reviewer_calls` in
  `evals/lib.sh` also counts `delegate_task`.
- **`bin/garden` files and lists `garden` issues.** `add` refuses items below
  the floor (`P3`, or an unverified `P2`) and items without a location, proof
  and cost, stamps the SHA (only in a checkout of that repository), creates the
  label when missing, and stops when an open item already covers the file or its
  nested directory; `seen` comments a repeated
  sighting; `list --paths` returns the items on given paths, worst first;
  `migrate` labels old issues titled `(Garden)`. `orchestrate` carries it as
  `scripts/garden`.
- **The `Garden` contract has a floor and stopping rules.** Only `P1` and
  verified `P2` items qualify, and the item line carries the severity. An item is
  fixed in place only when it shares the root cause of the work in hand, and it
  never opens a fix round. Recurring classes move to an API, a check or a review
  standard, in that order. `garden` issues left `orchestrate`'s frontier: small
  ones join tickets by path, one parallel lane may start with a wave, features
  never wait for it, and what it finds waits for a later session.
- **`critique` convenes a multi-model council by default.** Non-trivial plans go
  to three models across families instead of one, and an orchestrator may convene
  them unasked at a hard-to-reverse fork. Seats answer blind, the coordinator
  checks the cheap facts, and a second and last round runs only for a
  disagreement that could change the plan, on a short anonymous digest.
- **`bin/role --panel [N]` seats N models across families.** `specify` gains
  `carbon` (`medium`), so its panel is `opus` + `neon` + `carbon`; with two of
  three available it answers `degraded`, below two it exits 1.
- **`bin/role` refuses unknown names in its filters.** A misspelled `--family`,
  `--exclude-family` or `--exclude-model` exits 2; it used to exclude nothing or
  everything. `--exclude-model` now also takes a model id.
- **`ui-review` always takes the role's first choice.** The skill no longer passes
  `--against <implementer>`, which dropped the default critic (`opus`) whenever
  the same model had built the screens.
- **Delegated agents get the skills and rules they need in the brief.** Agents
  read a skill reliably from an absolute path and rarely from its name.
  `hooks/delegate_brief.py` now turns a header line `Skills: debug, benchmark`
  into one absolute `Read <path>/SKILL.md` line per skill the brief does not
  point at yet, for every role, and denies an unknown name; a project's own
  skill wins over the pack's, and without the line it adds no skill. The `orchestrate`
  launch template has the line. `implementer.md` states the red-first rule
  itself instead of citing `tdd`, still links `debug` and the oracles page, and
  asks for a `Red:` line: the command and assertion that failed on the unfixed
  source, or `none: <reason>`, which the orchestrator forwards to the reviewer
  as an open question.
- **Review briefs name their pass.** The Standards baselines moved from
  `blind-review/SKILL.md`, which reviewers were told to skip, into
  `reviewer-brief.md`. `Pass: spec | standards` in the brief picks the pass;
  a brief that names no pass gets spec only.
- **Every non-exempt diff gets a Standards pass.** `blind-review` now runs
  `Pass: spec` and `Pass: standards` by default, in two separate reviewers;
  Standards was opt-in and ordinary changes got spec only. Exempt diffs still get
  no review, a change without a spec still gets Standards alone, and risky
  surfaces get both passes from two models each; HTML/SVG sinks and server-side
  URL fetches (SSRF) now count as risky.
- **Implementers and reviewers share one Standards list.** The
  `<!-- standards -->` block in `reviewer-brief.md` is rewritten as concrete
  failures (leftover code, needless guards, checks that cannot fail, tombstones)
  plus the correctness rules reviews hit most (one rule on every input path and
  sibling, controlled state and event ordering, parsed boundaries and monotonic
  clocks, released resources and safe writes, root-scoped and direction-aware UI,
  claims that match the diff), and copied byte for byte into `implementer.md`,
  so a diff is cleared of them before hand-back; `test_skill_lint.py` fails when the copies drift. `tdd` adds
  "one rule, one test", and the `implementer-standards` scenario grades a removal
  that leaves no tombstone test and no lint suppression.
- **Orchestrated fix rounds are checked once, by the right reviewer.** The same
  reviewer thread checks a localized fix round; a fresh blind reviewer takes one
  that rewrites structure or a state machine, as a normal review of
  `<base>...HEAD` whose findings are fixed once. Outside `orchestrate`, only risky
  surfaces get a fix check, as before.
- **`bin/role --against` excludes only the author model.** Dropped the
  cross-family retry from `model_roles.resolve()` so `--against <model>` lets a
  local role pin or the next table choice win regardless of vendor family
  (`review --against opus` → `fable`, while `--pair` keeps its cross-family
  partner preference).
- **One `Garden` contract for every role.**
  `skills/orchestrate/references/garden.md` now says how defects outside
  the task are captured (seen, not sought; checked after the task; location,
  proof, and cost; no quota) and triaged (`fixed` / `ticket` under the `garden`
  label / `rejected`). `blind-review`, `orchestrate`, `ui-review`, `debug`,
  `iterate`, `to-spec`, `architecture`, and `research` link to it, and the caps
  of three and five items are gone. The report field `Follow-ups` is now
  `Garden`. `orchestrate` and `to-spec` pull open `garden` issues on the paths
  in scope, and `iterate` on the paths it touches; a periodic `retro` promotes
  repeats and closes stale ones. Exploitable vulnerabilities go to the owner
  privately, and report-only work leaves the tracker alone. Add
  `garden` to the labels in your project's `docs/agents/issue-tracker.md`.
- **Standardized ticket outcomes across `commit`, `push`, `orchestrate`,
  `release`, `to-spec`, and `audit`.** Commits require explicit `Fixes #N` /
  `Refs #N` keywords per ticket (with lane workers using `Refs #N` so the
  orchestrator's merge commit decides completion), `push` follows up on the
  promote tool's `tickets:` summary line when printed, `release` runs
  `lanefather tickets --check` when configured before cutting, and `to-spec` /
  `audit` record multi-finding tickets as markdown task lists.
- **`bin/worktree-gc --landed` takes the owner's word for a squash.** A
  bundle whose several commits landed as one squash stayed `unknown` for
  ever, since Git cannot prove it. With `--landed` and explicit paths the two
  proofs about commits are skipped; clean, unlocked, idle and ignored
  settings files are checked as before. Not with `--prune`.
- **`bin/eval --agent codex` populates `$EVAL/agent.jsonl`.** Passes `--json` to
  `codex exec`, saves the raw NDJSON stream to `codex.jsonl`, and translates
  Codex events (`command_execution`, `file_change`, `mcp_tool_call`,
  `collab_tool_call`, `function_call`, `custom_tool_call`, `local_shell_call`,
  and assistant messages) into Claude-compatible `agent.jsonl` blocks (and
  `out.txt` fallback) so `tool_uses`, `reviewer_calls`, and `skill_loaded`
  assertions in `evals/lib.sh` work under `--agent codex`.
- **`bin/friction scan` reads what delegated agents' commands print.** It
  opened T3 Code's Antigravity transcripts but missed commands that finished
  in the background, outputs too long for the transcript, and lint output with
  a terminal's line ends. A command that starts with `cd DIR` (and has no
  other `cd`), or that Codex gave a `workdir`, now counts as work in that
  repository, and a session that moves to another repository is no
  longer pinned to its first one, so linting a package's own stories is not
  friction for whoever ran it. A finding printed again without its message, or
  copied into a resumed session's file, counts once; `report` also leaves out
  the copies already journaled. `turns` leaves out every `Delegated task ...`
  report. Run `bin/friction scan --all` once to pick up what was missed;
  events journaled under a wrong project stay, and a consumer's finding among
  them is journaled again under the right one.
- **`bin/friction scan` pairs outputs with commands more strictly.** In a
  Claude Code transcript only a `Bash` result counts, so a file read that
  quotes `TS2305` is no longer friction. Antigravity outputs are matched to
  their calls by step, not by the order they were written in. Codex's `exec`
  scripts (`tools.exec_command({cmd: ...})`) are read: each command's output
  counts in the directory that command ran in, also when it finishes in a
  later call, and nowhere when it may come from either of two repositories.
  `--since` no longer loses the output of a command called just before it.
  The detectors in `hooks/friction_journal.py` now drop a terminal's colours
  and `\r\n` themselves, before they look for a finding.
- **`hooks/delegate_brief.py` intercepts T3's deferred `tool_call` router and
  `**Role:**` syntax.** Extended `hooks/delegate_brief.py`,
  `hooks/register.py`, and `hooks/register_antigravity.py` to match
  `mcp__t3-code__tool_call` in Claude Code
  (`mcp__t3-code__delegate_task|mcp__t3-code__tool_call`) and
  `mcp_t3-code_tool_call` / lazy `call_mcp_tool` → `tool_call` in Antigravity
  (`mcp_t3-code_delegate_task|mcp_t3-code_tool_call|call_mcp_tool`), trimming
  surrounding whitespace on router `name` to match T3's handler.
  `hooks/agent_role.py` now also accepts colon-inside-bold `**Role:**` lines,
  and `skills/orchestrate/SKILL.md` trims the launch section to require
  `Role: <role>` in briefs (and explicit `scripts/role` when no hook runs).
- **`bin/worktree-gc` re-checks active processes right before deletion.** On a
  real run, `process_target()` re-runs `collect_active_cwds()` immediately
  before mutating a worktree or empty `t3-*` directory to close the TOCTOU
  window during multi-second `--prune` scans, returning `skipped` if a live
  process entered the target or `unknown` if `lsof` fails.
- **A delegation keeps its brief after a compaction.** New hook
  `hooks/delegate_brief.py` runs before T3 Code's `delegate_task`, in Claude
  Code and in Antigravity. An orchestrator that lost the `orchestrate` skill
  to a context compaction went on delegating without `Role:` or the
  implementer's rules, on a default model, sometimes into the checkout it
  worked in. The hook puts `Role: <role>` and the pointer to `implementer.md`
  or `reviewer-brief.md` on top of a `task` that lacks them (a brief that has
  them is not touched), fills a missing `target` model or reasoning option as
  `bin/role <role>` would, pins and cooldowns included (an explicit model with
  its option stays), and denies an implementer that would edit a main
  checkout: no `isolation: "worktree"`, no worktree path in the task, and a
  session that is not in a worktree itself. Only the task's first lines state
  a role: `[role: implementer]` in a sentence or a quoted diff is what the task
  is about. `bin/install --only hooks`
  registers it: matcher `mcp__t3-code__delegate_task` in Claude Code, and
  `mcp_t3-code_delegate_task|call_mcp_tool` in Antigravity, the two names it
  gives an MCP tool (tried on agy 1.6.4; `overwrite` replaces `task`, and
  `target` or `Arguments` whole).
- **`bin/ci <repo> <sha>` reads a commit's CI without mistaking silence for
  green.** `gh run list --commit` answers `[]` to a short SHA; `ci` makes the
  SHA full first (the checkout's git, else GitHub), prints each run's
  conclusion, name and URL, and exits 0 only when runs exist, are completed
  and none failed: 1 a run failed, 2 unreadable, 3 no runs, 4 still running.
  `push` points at it.
- **`worktree-gc` no longer leaves T3 bundles behind for ever.** A bundle in
  which no repository has commits of its own (the task committed nothing, or
  the repository that had the commits was removed separately) was `unknown`
  on every run. It is now removed once every worktree in it is clean, an
  ancestor of a remote base, with a reflog that shows nothing lost, and 24
  hours without activity; younger ones stay `unknown`. A `t3-*` folder with no
  worktree left, holding at most `.DS_Store` and unchanged for an hour, is
  removed with `rmdir`; any other file keeps it and is named. A `git branch -d`
  that git refuses is reported as a warning instead of passing silently.
  A symbolic link is never a target and never followed or deleted, and a
  folder that cannot be read is `unknown` instead of ending the run.
  Reading a worktree no longer rewrites its index. `status` and `cleanup` show
  unmerged worktrees idle for over 7 days from spawnfather's `unowned.json`.
- **No command erases Docker data unasked.** New Bash check `docker_data`, in
  Claude Code and Antigravity sessions: `docker compose down -v`,
  `docker volume rm`, `docker volume prune` and the like are refused, unless the
  command itself names a throwaway project or volume. An agent upgrading a
  database image had erased the owner's development database that way.
  `DOCKER_DATA_OK="<reason>"` asks the owner on a permission card. `cleanup`
  gains the matching rule.
- **Friction cut to what is used.** `bin/friction` keeps `scan`, `report`,
  `init` and `plist`, and gains `turns`, which searches the owner's own messages.
  Only TypeScript errors and lint findings about configured packages are
  journalled. Removed: `large-bash-output` notes (98% of the journal, read by
  nobody), prose and correction detectors, `log`, `health` (now part of
  `report`), `purge`, the `/friction` skill, and the `repo-kit` contract, whose
  other side is gone. Old journals still read. `blind-review` and `ui-review`
  looked for the owner's messages at a fixed path that is empty when `state_dir`
  is configured; they now ask `friction turns`. Messages from other agents,
  schedules and T3 Code itself are no longer indexed as the owner's.
- **One shell walker** (`hooks/shell.py`) for `git_guard`, `lease_guard` and
  `pgrep_self_match`. `git stash` behind `then`, `env -u X` or `xargs` and a
  force push inside a loop no longer pass; backticks inside single quotes are no
  longer read as a command; a piped `git worktree list` is no longer refused.
  Antigravity sessions now run every `git_guard` rule, not only `bundle-worktree`.
  zsh forms that could not be read (glob qualifiers, `for` without `do`, `=( )`)
  are read, and what still cannot be is logged to `guard.log`. What follows `||`
  is judged where the step before it failed: `cd <dir> || git reset --hard`.
- **`pkill` with options after the pattern is refused.** macOS reads them as more
  patterns, so `pkill -f X -P 1` signals every process with a "1" in its command
  line. `pkill -P 1 -f X`, whose `-P` the hooks took for a signal name, now reads
  correctly in `pgrep_self_match`, `lease_guard` and `docker_desktop`.
- **Unknown means keep**. `bin/worktree-gc` answers remove, keep or
  unknown. It removes only what had commits of its own that are merged, with
  proof that no process works there; a new worktree or a failed process check is
  unknown and kept, and so is a branch whose commits were squashed together or
  dropped, since the reflog cannot tell those apart. An ignored
  `.env*`, `*.local`, `*.pem` or `*.key` that the main checkout lacks or holds
  differently, or a repository inside an ignored folder, is unknown too, named by
  its path. `lease_guard` reads the owner from `agent_session`, the tag
  slotfather writes; a lease with no owner is put to the owner.
  `MASTACK_WORKTREE_GC_SKIP_LSOF` is gone.
- **Role state is locked**. Parallel `bin/role --pin` and `--cooldown` no
  longer lose entries, and the subagent hook picks models through the same
  function as `bin/role`, cooldowns included. `bin/check` gives every test an
  empty home, fails a test that writes there, stops a hanging test with its
  children, and lists skipped tests with the reason. It holds three `slotfather`
  slots while the tests run, and `ui-review` runs its browsers under a slot too.
- **Skills agree with each other.** Temporary worktrees go to
  `~/.local/state/mastack/worktrees/<repo>/` everywhere; `handoff` files no longer
  land in a temp directory; `rate`, `ui-review` and `iterate` prefer a reviewer
  other than the author, as `blind-review` does. Fixes on migrations, auth, money,
  deletion and process signals go back once to the same reviewer, diff only.
  Oracle rules live on one page (`skills/tdd/references/oracles.md`) and cover
  JS/TS, Python and Rust suites named in `docs/agents/checks.md`. A review
  stamp command is a project fact in `docs/agents/publishing.md`, not a skill's.
  `grill-me` asks in plain words, with a mockup for anything visible.
- **Evals:** `blind-review` has scenarios, and its description now triggers on a
  plain request to check a branch, which it did not. `bin/eval --history` shows
  the latest run of each scenario and marks those never run or stale.

- `hooks/git_guard.py`: new rule `bundle-worktree` refuses `git worktree remove`
  of one repository inside a T3 bundle, which left the sibling repositories on
  disk, and names `worktree-gc` for the whole bundle. `bin/install` now also
  registers it for Antigravity (`hooks/antigravity_guard.py`,
  `hooks/register_antigravity.py`), whose sessions ran without any guard. The
  implementer's hand-back names the bundle as `Worktree`, so the right path
  survives a context compaction.

- `bin/worktree-gc`, `hooks/git_guard.py`, `skills/orchestrate`,
  `skills/cleanup`: switched the default manual worktree path from
  `<repo>/.claude/worktrees/<name>` to vendor-neutral
  `~/.local/state/mastack/worktrees/<repo>/<name>` (also allowing
  `<repo>/.worktrees/` alongside `.claude/worktrees/` in `git_guard.py`), and
  added a safe worktree garbage collector (`bin/worktree-gc`, symlinked into
  `orchestrate/scripts/` and `cleanup/scripts/`) covering both
  `~/.t3/worktrees/` bundles and `~/.local/state/mastack/worktrees/`. Verifies
  every repo in a bundle is clean, merged into `origin/<base>` (ancestry or
  `git cherry`), and idle (no active process cwd) before running
  `git worktree remove`, deleting merged temporary branches, and removing the
  empty bundle directory without touching T3 threads. Wired into `orchestrate`
  (post-merge + Finish) and `cleanup`.

- **Major simplification of skills and hooks:**
  - `skills/iterate`, `skills/orchestrate`, `skills/blind-review`: positioned
    `iterate` as the default day-to-day workflow and reserved `orchestrate` for
    3+ large independent tickets driven natively via T3 Code
    `delegate_task(isolation: "worktree")` (or plain git worktrees). Removed
    `lanefather` lane/review state-machine ceremony (`start`/`land`/`review
    --record`/`--mark`/`--fix-lane`), mandatory pre-lane Specifier /
    `--no-specifier` waivers (`specifier-and-scouting.md`,
    `evals/orchestrate/launch-specifier.md`), numeric byte/token/turn caps,
    rigid 4-line `Garden` / 14-field report and 11-field JSON trailer schemas,
    `audits.json` tracking, and `bin/lane-receipt` (keeping `bin/quiet-cap` as
    an optional helper). Kept `blind-review`'s core (fresh blind model,
    falsifier-first, no patch code, 1 fix round, owner's decisions lookup, and
    concise `missed_by` / `fix_layer` lens) and optional `lanefather stamp
    review`.
  - Collapsed `orchestration-audit`, `test-audit`, and `friction-audit` into
    `skills/audit` (cost & speed: `tokenfather`, top-3 transcript spot check,
    verify/flake timing, slow/flaky test suites) and `skills/retro` (session
    retros, package friction via `bin/friction`, test blindspots, and explicit
    rule pruning), keeping `agent-docs` and `deps-update` standalone.
  - Removed `hooks/release_guard.py` (replaced by infrastructure-level npm
    Trusted Publishing / OIDC with GitHub Environment approval, branch
    protection, and zero local publish tokens in `~/.npmrc`).
  - Removed noisy Claude-only hooks (`slot_label.py`, `zsh_word_split.py`,
    `unguarded_sequence.py`, `shell_pitfalls.py`, `codex_credits.py`, and
    `PostToolUse` `friction_hook.py` — `hooks/register.py` now cleanly removes
    any legacy `friction_hook.py` entry on install/reinstall) while keeping
    active host safety hooks (`git_guard.py`, `lease_guard.py`,
    `docker_desktop.py`, `simctl_boot.py`, `pgrep_self_match.py`,
    `agent_role.py`, `lifecycle.py`) and offline `bin/friction` /
    `hooks/friction_journal.py`.

- `skills/orchestrate`, `skills/agent-docs`, `tests/test_skill_lint.py`:
  extracted Specifier/Advisor/scouting budgets into
  `skills/orchestrate/references/specifier-and-scouting.md` and unreviewed-land
  recovery, remote-command detaching, and `Finish` routing into
  `skills/orchestrate/references/batch-verification.md`, bringing
  `orchestrate/SKILL.md` under 165 lines / 10,000 chars; added mechanical
  `MAX_SKILL_CHARS` (`10,000`) and `MAX_SKILL_PROSE_LINE` (`140`) guards in
  `tests/test_skill_lint.py` plus anti-compression guidance in `agent-docs` so
  skills extract references rather than dropping qualifiers to fit a line cap.

- `models.toml`, `hooks/agent_role.py`, `models.md`, `skills/research`: added
  `hydrogen` (`gemini-4-hydrogen`) and split read-only search into mechanical
  `scout` (`hydrogen` medium, then `sonnet` medium) and analytical `research`
  (`opus` medium, then `carbon` medium; matched only on explicit
  `Role: research` / `[role: research]` markers in `hooks/agent_role.py`, and
  wired into `skills/research`). Roles with empty `choices = []` remain
  supported as open roles (`"open": true`, `"model": null`, exit 0).
- `CONTRACT.md`, `skills/blind-review`, `skills/debug`, `skills/to-spec`,
  `skills/orchestrate`, `skills/ui-review`, `skills/retro`,
  `skills/friction-audit`, `skills/orchestration-audit`: added `## Owned
  dependencies` contract in `docs/agents/domain.md` (fix owned packages at the
  owner, never via consumer workarounds; isolate third-party workarounds with
  `UPSTREAM(...)` plus upstream report/PR), structured `category`/`package`/
  `component`/`missed_by`/`fix_layer` fields in the `blind-review` JSON trailer
  (removing test-only bias from `Should have been caught by`), canonical
  escalation thresholds in `retro`, and UI fix-round focus/layout-shift check
  in `implementer.md`.
- Added the `iterate` skill (`skills/iterate`, `evals/iterate`): interactive
  rapid multi-tweak sessions (UI, backend, and owned dependencies) inside one
  live worktree with bounded review/promote checkpoints at the `blind-review`
  unit size.
- `models.toml`, `bin/role`, `hooks/model_roles.py`, `hooks/agent_role.py`,
  `models.md`: new role choices: `implement` neon then opus (medium), `review`
  neon then fable (high, no `forbid_models`), `ui-review` fable medium then opus
  high, `specify` fable then neon (high); open-role support for empty `choices`.
- `skills/orchestrate`, `skills/blind-review`, `skills/tdd`, `skills/debug`,
  `skills/test-audit`, `CONTRACT.md`: oracle guidance now finds missing laws,
  not only protects existing ones. Lanes that alter oracle-owned code report
  `Oracle gaps`, a serious event-order bug brings a law or a ticket for one, the
  test audit lists risky modules no law owns, and a full gate fails instead of
  skipping suites whose database or service is missing. A lane had changed
  owned code without running `oracle-gaps`, and neither its report nor the
  review said so.
- Added the `ui-review` skill: a fresh critic judges the running screens of a batch,
  a named screen or a whole app. It reads the owner's decisions from the new
  `docs/agents/ui-review.md`, drives the app itself, cannot approve with unseen key
  states, and every finding ends as fixed, ticketed or rejected. Reports are kept
  under `$XDG_STATE_HOME/mastack/ui-review/`.
- `skills/orchestrate`: a batch with visible changes goes through `ui-review` on the
  assembled tip before the gate and again after later UI changes; batches with new
  screens used to ship on code review alone. UI implementers read the owner's
  decisions first.
- `skills/friction-audit`: reads UI decisions and `ui-review` reports; a decision
  broken again after it was recorded moves to lint, API or docs.
- `models.toml`, `models.md`: added the `ui-review` role (`fable`, then `opus`,
  then `carbon`, all `high`).
- `models.toml`, `models.md`: flipped `[roles.review]` and `[roles.specify]`
  default choice to `fable` (`effort = "high"`) with `carbon`
  (`effort = "medium"`) as fallback.
- `skills/orchestrate`, `skills/orchestration-audit`, `skills/release`,
  `skills/retro`, `skills/test-audit`, `skills/friction-audit`:
  - Scoped `max_turns_before_handoff` (`80`) and `reset_context_tokens`
    (`150K`/`185K`) to subagent warm reuse only (removed coordinator handoff
    and compaction ceilings and coordinator grading against them).
  - Kept coordinators out of direct code/debug loops, capped delegation bursts
    at at most 5 per turn, added the `pilot → blind review → fold findings into
    brief → fan out` rule for multi-repo migrations, and tightened pre-lane
    Specifier `note` guidance to one focused note per lane emphasizing
    boundary/failure-mode falsifiers over happy-path recipes.
  - Updated `release` to require every check `docs/agents/checks.md` maps to
    the release diff to run green before cutting/tagging, require green
    post-release `main` CI before advancing dependency chains, and default
    release worktrees to `<repo>/.claude/worktrees/release-<version>` or
    `state_dir` (`lanefather`/`mastack` `worktrees/`) instead of `/tmp`;
    updated `hooks/git_guard.py` to allow those `state_dir` worktree paths.
  - Required `audit`-labeled tickets in `retro` (cross-referenced from
    `test-audit` and `orchestrate`'s tracker readback) to close as fixed only
    with a linked check/guard seen to bite (else not reproduced or declined),
    and fixed `friction-audit`'s `lint-baseline.json` schema description to
    `{description, findings: {file: {rule: {count, reason}}}}`.
- `bin/friction`, `hooks/friction_journal.py`, `hooks/friction_hook.py`:
  - Fixed own-repo detection for deleted lane/scratch worktrees without
    excluding live consumer repositories, added `friction health` warnings for
    missing `repo` config or 100% self-referential events, added locked atomic
    `friction purge` with backup, and added a `lint-finding` producer for
    ratchet output and `lint-baseline.json` count increases.
- Added `@tanstack/oracles` workflow guidance across `skills/blind-review`
  (including `references/reviewer-brief.md`), `skills/tdd`, `skills/orchestrate`
  (including `references/implementer.md`), `skills/test-audit`, and
  `CONTRACT.md`: non-exempt oracle-law reviews citing installed
  `oracles-review/SKILL.md`, hard-violation law-protection rules, oracle-first
  RED/GREEN/`oracle-gaps` loop under slot wrappers, and fast-vs-mutation suite
  separation in test audits.
- **Breaking:** renamed `skills/cross-review` to `skills/blind-review` (matching
  the distinct-judgment-model policy in `models.md` while avoiding collisions
  with built-in `/review`); re-run `bin/install` to replace the old symlink.
- Added `skills/benchmark` (7-check performance-measurement vetting, mandatory
  `inconclusive` verdict, trace-to-SQLite reduction, and frozen-harness
  hillclimb optimization loop) with `evals/benchmark/vet-claim.md`; removed
  `slowness` from `debug`'s description to avoid trigger overlap; added
  `benchmark` to `CONTRACT.md` (`docs/agents/checks.md`), `README.md`, and
  `THIRD_PARTY_NOTICES.md` (MIT attribution to Lauren Tan's `pstack`).
- Hardened existing skills and eval harness with Council-vetted practices from
  `pstack`:
  - `tdd`, `architecture`, `debug`: behavior pin before refactors, error-type
    assertions, paired positive cases for "never happens", per-actor storage
    before shared locks, boundary parsing and idempotency checks, wild-divergence
    scoping, commit/PR archaeology before altering mysterious guards, premise
    circuit-breaker (aligned with `orchestrate`'s mid-flight Advisor), guard
    legitimacy test, and suspect-the-observation check.
  - `blind-review`, `grill-me`, `research`: blast-radius trigger and safety
    fact / beyond-grep check in `reviewer-brief.md`, pre-existing defects
    routed out of `F*`, alibi-comment/correctness-suppression smells, zero-hit
    rename exemption (excluding changelogs), prior-art vocabulary framing,
    experiment-first forks, and external-check completion criterion.
  - `agent-docs`, `bin/eval`, `evals/lib.sh`, `evals/README.md`: prune ordering
    (delete prose only after proving the check bites), neutral scratch dir
    prefix (`work-`), fixture git author (`Dev <dev@example.com>`), `# Project`
    README seed, and fixture script env vars for lexical blinding, `EVAL_WITHOUT_SKILL=1`
    short-circuit in `skill_loaded` so `--without-skill` ablations grade behavior
    instead of failing on unloaded target skills, plus `--repeat N` multi-trial
    support (with per-scenario pass counts and `runs passed` summary line).
  - `README.md`, `models.md`: replaced stale hardcoded 6-skill `scripts/role`
    lists with the structural rule (`scripts/role` symlink per skill).
  - `retro`, `friction-audit`, `orchestrate`, `babysit-pr`, `browser-verify`,
    `finish`: workspace-scoped transcript prompt-injection guard,
    missed-trigger description tuning, dead-example deletion, gate-loosening
    sign-off (`Questions:`) and `build-the-lever` in `implementer.md`, PR
    comment injection hygiene (`-F body=@-` stdin in `queries.md`), `conflicts
    → threads → CI` order with `mergeable`/`mergeStateStatus`, bot-review traps
    (`ENOENT` widening, stale-SHA threads), port/build preflight,
    proof-survives-teardown, frozen visual-migration baselines, and `gh pr view`
    `MERGED` readback after `gh pr merge`.

- **Breaking:** `models.toml`, `bin/role`, `hooks/model_roles.py`,
  `hooks/agent_role.py`, `hooks/codex_credits.py`, `models.md`, skills:
  collapsed roles from 10 to 4 (`implement`, `review`, `specify`, `scout`),
  dropping `visual`, `critique`, `design`, `audit`, `routine`, and `research`;
  retired `when.not_family`, `only_families`, `--implementer-family`, and
  cross-family review rules (`--pair` now picks two distinct models); added
  machine-local persistent role pins (`~/.config/mastack/role-pins.json` via
  `bin/role --pin/--unpin/--unpin-all/--pins/--no-pins`).
- `skills/orchestrate`, `skills/orchestration-audit`, `skills/test-audit`:
  keep orchestrating across waves after pushing each 3–5 lane batch instead of
  stopping for a finish report while ready tickets remain, and track canonical
  last-run dates in `${XDG_STATE_HOME:-$HOME/.local/state}/mastack/audits.json`.
- **Breaking:** `bin/friction`, `hooks/friction_journal.py`,
  `hooks/friction_hook.py`: removed `bin/friction vendor` (`vendored` copies),
  prose regex detectors (`ADMISSION`, `CORRECTION`), and edit-revert diffing;
  fixed multiline `TS_ERROR` `ENAMETOOLONG` crashes and isolated hook errors;
  skipped `type-error` events inside a package's own repository (including
  linked and deleted worktrees); wired `>8K` `large-bash-output` journaling
  across `Scanner.t3`, `Scanner.codex`, and `Scanner.claude` (with persisted
  command pairing and `<truncated N bytes>` size parsing); added `bin/friction
  init` (plus first-time `bin/install` provisioning), `-q`/`--quiet` on `scan`,
  and a producer `health` block in `bin/friction report` (`--json`).
- **Breaking:** `hooks/shell.py`, `hooks/model_roles.py`, `hooks/codex_credits.py`,
  `models.toml`, `bin/role`, `bin/install`:
  - Simplified model routing to two active families (`anthropic`, `google`) on
    `schema = 1`, retiring `sol` / `codex` (`codex app-server` RPC quota
    polling, `codex-limit.json`, `when.limit`, `tests/fake_codex.py`, while
    keeping `"quotas": {}` in `bin/role --json` with zero subprocesses); added
    `active_families` and economy-role `forbid_models` load-time validation,
    provider warm/reset metadata (`reset_context_tokens`,
    `max_turns_before_handoff`), `specify`/`critique` roles, `bin/role --pair`,
    and zero-subprocess `codex_credits` denial (including `pnpm dlx`/`bunx`,
    with inline-scoped `MASTACK_ALLOW_CREDITS=1`).
  - Lifted shared shell AST command/pipeline traversal (`walk_pipelines`,
    `walk_commands`, `shell_script`) into `hooks/shell.py` across
    `release_guard`, `codex_credits`, `simctl_boot`, `slot_label`, and
    `docker_desktop`.
  - Removed cross-harness PATH shims (`bin/install-shims`, `bin/shim-exec`,
    `tests/test_shims.py`) and added idempotent legacy `# mastack-shim` cleanup
    in `bin/install` (run `bin/install` after pulling if you previously
    installed shims onto `PATH`).
- `bin/check`, `hooks/hook_io.py`, `hooks/shell_pitfalls.py`,
  `hooks/docker_desktop.py`, `hooks/zsh_word_split.py`, `tests/`: exempted
  inline own-issue closing/reference keywords in commit messages without
  skipping sibling leak checks, normalized `$HOME` shadow paths in
  `install_test.sh`, gated macOS-only hook rules on Linux, and moved hook
  fixture suites in-process with concurrent per-file execution in `bin/check`.
- `models.md`, `skills/orchestrate`, `skills/cross-review`, `skills/critique`,
  `skills/orchestration-audit`, `skills/friction-audit`, `skills/retro`,
  `tests/test_skill_lint.py`:
  - Kept the full 3-Tier Judgment Scout Policy rationale in `models.md` only and
    replaced repeated `Tier 1/2/3` labels in skills with single self-contained
    operational lines carrying concrete numeric bounds (`0` subagents or `1–3`
    pointer-only scouts, `<= 15` calls, `<= 2,500` chars, `depth <= 1`,
    warm-context ceilings `150K`/`185K` and `80` turns); updated
    `tests/test_skill_lint.py` to enforce structural invariants rather than
    duplicated taxonomy strings.
  - Updated `implementer.md`, `reviewer-brief.md`, and `orchestrate` for batched
    parallel whole-file reads and the canonical fenced `json` review findings
    trailer (`lanefather review <id> --record <file> --reviewer <alias>`);
    trimmed the redundant 8-column triage table and effort-share line from
    `reviewer-brief.md`, and wired `cross-review` "Owner's decisions" to run
    `scripts/friction scan --quiet` before reading `owner-turns.jsonl`.
  - Closed the audit feedback loop: added producer `health` preflight and
    partial-coverage reporting to `friction-audit` and `orchestration-audit`,
    standardized the `audit` tracker label on audit-filed issues, and added a
    `Periodic / cross-session` audit section to `retro`.
- `SECURITY.md`, `README.md`, `evals/README.md`, `bin/sync-docs`: documented all
  `bin/install`-registered Claude hooks (`bash_guard`, `agent_role`,
  `friction_hook`, `lifecycle`), skill `scripts/` symlinks, `release_guard`'s
  fail-closed and `git ls-remote origin` exceptions, and the Claude-only hook
  scope boundary; synced `evals/README.md` with `--agent agy`, `--without-skill`,
  and `skill_loaded`; removed unused description parsing and misleading
  regenerate wording from `bin/sync-docs`.

## 0.6.0

- Skills pack cleanup and single-owner consolidation across all 29 skills and
  references:
  - Adopted `1 agent = 1 checkout (worktree)` invariant: removed
    `skills/commit/references/shared-tree.md`, `GIT_INDEX_FILE` plumbing from
    `commit` and `bin/eval`, and `evals/commit/shared-tree.md`; replaced with
    explicit-path staging and stop-and-ask on mixed hunks or unexpected staged
    changes (`evals/commit/mixed-file.md`, `evals/commit/unfamiliar-edits.md`),
    clean detached-worktree framing in `release`, and updated `hooks/git_guard.py`
    prose.
  - Streamlined `orchestrate` and `implementer.md`: cut the 15-line mandatory
    footer to 6 core lines + 6 omit-when-empty optional fields plus UI-required
    `Screenshots`, merged `Nearby` into 4-line `Garden` (`Proof / Direction /
    Verify`), folded `Owner-visible defaults changed` into `Decisions`
    (`[owner-visible]`, surfaced in batch report), removed coordinator-only
    lines from `implementer.md`, deduplicated push/release authorization blocks,
    and wired skill-relative `scripts/quiet-cap`, `scripts/lane-receipt`,
    `scripts/role`, and `scripts/friction` symlinks (enforced by
    `tests/test_skill_lint.py`).
  - Refined `cross-review` and `reviewer-brief.md`: flipped `Owner's decisions`
    search order (`docs/ADRs` → `tracker/git` → `owner-turns.jsonl`, dropping
    raw session-dir trawling) with context/freshness gating; carved out verified
    P0s with a failing falsifier from stray fix-round rejections; folded lead
    kinds inline into `Follow-ups`.
  - Refined `tdd`, `babysit-pr`, `architecture`, `rate`, `deps-update`,
    `grill-me`, `friction-audit`, `browser-verify`, and `orchestration-audit`:
    batched settled-interface cases/tables, durable-contract DB assertions, real
    temp dirs aligned with `architecture` dependency tiers, injected-clock delay
    rule, anti-weakening / base-verified red guard, base-branch PR re-run
    scoping, 2–3 autonomous round cap in `rate`, packed-tarball pre-publish
    smoke install in `deps-update`, `scout` routing for local scans, and
    `Garden yield` tracking.
  - Overhauled `README.md` (and `THIRD_PARTY_NOTICES.md`) to showcase core
    design choices, add a clearer Mermaid workflow diagram, and link all five
    public `fathers` companion tools.
  - Added `spawnfather` support alongside legacy `junkfather` across hooks
    (`vocabulary.py`, `simctl_boot.py`, `codex_credits.py`, `release_guard.py`,
    `git_guard.py`, `friction_journal.py`), updated `bin/lane-receipt` to
    report modified test files in footer format with `--base`, added
    `--agent agy` (Antigravity / Neon) to `bin/eval`, and centralized
    harness-agnostic `skill_loaded` in `evals/lib.sh`.
- `bin/install`: added `--pin <ref>` / `--update <ref>` (`--pin-dir`) to install
  from a dedicated tag-pinned worktree instead of the live working checkout.
- `bin/role`: added `--harness <auto|claude|codex|t3>` (ready-to-use launch
  output and harness filtering) and `--cooldown <family> <duration>` circuit
  breaker stored in `provider-health.json`.
- `bin/install-shims` and `bin/shim-exec`: cross-harness PATH shims so
  `bash_guard` protects Codex and Antigravity / T3 Code sessions.
- `bin/friction report` and `bin/friction scan`: added local journal ranking
  subcommand (`--package`, `--since`, `--limit`, `--include-tool-noise`,
  `--json`) that separates `large-bash-output` tool noise into a compact bottom
  summary by default; added T3 / Antigravity `transcript.jsonl` scanning and
  `owner-turns.jsonl` decision index (preferring sibling `transcript_full.jsonl`
  when present, pre-pass project `cwd` inference, compact stringified
  `tool_calls` args, `GENERIC` command output `type-error` detection, and
  reverted `edit_file` usage) (mastack#35).
- `bin/lane-receipt` and `bin/quiet-cap`: machine-generated mechanical lane
  report fields and >8K Bash output capping with temp log path.
- `bin/sync-docs --check`: verifies `README.md` and `models.md` tables against
  `skills/` and `models.toml`.
- Repository simplified to `main`-only with annotated release tags (removed `dev`
  branch, `bin/promote`, and `.github/workflows/promote.yml`); added
  `docs/agents/issue-tracker.md`.
- Removed `reprompt`; upgraded `critique` with a blind cross-family `Council`
  mode (using `scripts/role`) and linked it from `grill-me`'s `Done` step.
- Renamed `usage-audit` to `orchestration-audit` (covering token burn,
  orchestration mechanics, and `cross-review` yield); tightened `orchestrate`
  and `cross-review` prose and moved web UI/DOM examples from `architecture` and
  `test-audit` into `references/web-ui.md`.
- Added `tests/test_skill_lint.py` (enforces `openai.yaml`, 200-line `SKILL.md`
  cap, `README.md`/`models.md` sync, `[roles.review]` ordering, and no raw issue
  ref leaks in skills).
- Hardened `hooks/git_guard.py` to catch combined `-c` shell flags (`zsh -lc`)
  and command substitutions (`$(git push --force)`).
- Hardened `hooks/git_guard.py` (`protected-branch`) to refuse `git branch`
  move/copy (`-c`, `-C`, `--copy`, `-m`, `-M`, `--move`) targeting `main` or
  `dev` (or renaming `main`/`dev` away).
- Added `--without-skill` to `bin/eval` and updated `evals/orchestrate`
  worktree paths to `.claude/worktrees/`.

## 0.5.0

- `lease_guard`: `LEASE_GUARD_OK` now uses the shared `hook_io.card_reaches_owner`
  check so overrides in `auto` mode or subagent sessions are denied rather than
  auto-approved.
- `models.toml`: move cross-family `carbon`/`neon` choices above the same-family
  `opus` fallback in `[roles.review]`; update `fable` (`claude-fable-5-2`) and
  `sol` (`gpt-6.2-sol`); sync `README.md`, `CONTRACT.md`, `models.md`,
  `orchestrate`/`push`/`commit` everyday-branch auto-push wording, and add
  missing `agents/openai.yaml` for `babysit-pr` and `usage-audit`.
- `release_guard`: a standing permission for routine releases. A project that
  declares `release_standing` (its package, optionally levels) in
  `docs/agents/hooks.json` on the remote's `main` gets a patch or minor of its
  one already-published package through without a go-ahead, when the whole
  command is one plain documented release command (`bun run release -- <pkg>:<level>`,
  `bun run release:publish`, `gh workflow run release-npm.yml --ref main`,
  `lanefather promote <sha> --ship`) run from the root of a clean checkout,
  and the facts read from the commit and the remote (`git ls-remote`, about a
  second) show no major, no first publication, no Breaking CHANGELOG entry and
  no access change. Majors, breaking changes, first publications and
  visibility, access or Pages changes stay the owner's. The guard now catches
  the ordinary spellings of these (`run --silent`, `run-script`,
  `package-kit`, `--follow-tags`, several tags in one push, `gh api` writes,
  `npm config`/`npm pkg` access, mixed-case workflow names) and refuses a
  release command it cannot read. What it refuses it asks on a permission card
  only where the card reaches a person (T3 Code Claude sessions in default,
  accept-edits or full-access mode, not a subagent); elsewhere, Codex
  included, it denies and names the missing fact. `MASTACK_RELEASE_OK` keeps
  working, a release workflow dispatch included. `bash_guard` runs the release
  guard first and refuses when it fails or runs out of time. `release` decides
  the level first and asks the owner for anything the standing permission does
  not cover; `orchestrate` follows it.
- `orchestrate` Finish: every `Least sure`, `Nearby`, `Friction` and `Upstream`
  line and every review lead is routed before the batch report, and the report
  names the last `usage-audit` and `test-audit` and runs the one that is due.
- `orchestrate` pushes a green, review-resolved batch to the everyday branch
  itself, in small batches, unless the project's publishing doc says the
  branch waits for the owner; the release branch, releases and publications
  stay the owner's command.
- `cross-review` Depth: an owner-decided look with a guard, tooling outside
  the shipped package and a few-line CI or config change need no review; the
  depth is chosen when the lane starts, and one exempt lane in five is
  reviewed after the fact.
- `retro`: a review finding that recurred across tasks in the session moves
  from a reviewer rule to a mechanical check; a check that runs on one OS only
  gets its OS-specific code tested against fake inputs locally; the report
  drops "what went well", and every finding names the artifact to change.
- `orchestrate` reviews a lane before it lands: the lane check and the review
  run together on the committed tree, findings go to the same implementer in
  the same lane, and the lane lands once (was: review after the land, then a
  fix lane). The brief says whose the lane check is (`Check: mine | yours`).
  The fix-lane path remains for lanes that landed unreviewed. `cross-review`
  gains a Unit step: one contract per review, large diffs split by subsystem,
  small lanes of one subsystem reviewed together, docs-against-code as its
  own pass, a second reviewer from another family.
- `cross-review` reviewers now answer a fixed brief
  (`references/reviewer-brief.md`): per finding a confidence, a falsifier, the
  guard that should have caught it and a fix direction; up to five leads wider
  than the diff (class, symmetry, wrong level, unasked); and a triage table.
  A fix starts from the falsifier as a failing test. New "Owner's decisions"
  step: before a question reaches the owner, the session histories, tracker
  and blame are searched for the answer they already gave; `orchestrate`
  step 9 routes questions through it. The implementer report gains a `Nearby`
  line with the same kind of leads, and `Least sure`, `Decisions`, `Friction`
  and `Upstream` lines.
- Worktrees now default to `<repo>/.claude/worktrees/<name>` in `orchestrate`
  (unless `docs/agents/publishing.md` names another place), `cleanup` also
  inventories `<repo>/.claude/worktrees/` and temp-dir worktrees listed by git,
  and `git_guard` (`bash_guard`) refuses `git worktree add` targets outside
  `<repo>/.claude/worktrees/` and the session scratchpad (`/tmp`, `$TMPDIR`),
  pointing at `junkfather own --kind worktree` (mastack#13).
- New Bash check `release_guard` (`hooks/release_guard.py`) and `release` skill:
  `bash_guard` refuses `npm`/`bun`/`pnpm`/`yarn npm publish`,
  `bun run release:publish`, `repo-kit release`, `gh release create`, pushing a
  `v*` tag, and `lanefather promote --ship` (also in chains and `sh -c`) unless
  the environment carries an explicit owner go-ahead in `MASTACK_RELEASE_OK`
  (not set in the command itself).
- `hooks/register.py` reads `HOOK_TIMEOUT` and `EVENTS` directly from
  `bash_guard`, `lifecycle`, `agent_role` and `friction_hook`, and shares
  `hook_io.config_dir()` across the hooks and installer.
- Extract `hooks/shell.py` (`read`, `Word`, `unwrap`, `program`, `show`,
  `strip_heredocs`) out of `hooks/unguarded_sequence.py` so the checks that
  parse depend on a shared shell reader instead of on another check.
- New skill `usage-audit` and `[pricing.*]` price weights in `models.toml`:
  defines per-model weights (`input`, `output`, `cache_read`,
  `cache_write_short`, `cache_write_long`, `cache_write_default`,
  `tier_multiplier`) across Anthropic, OpenAI/Codex, and Google/Antigravity
  models for `tokenfather`, and adds `skills/usage-audit/SKILL.md` to run
  `tokenfather report` and `lanefather stats`, answer the multi-provider
  usage-audit questions, and route findings to harness settings, orchestrate
  skill/model policy, project checks, or tools/hooks (mastack#20).
- `models.toml`, `bin/role`, `hooks/model_roles.py`, `orchestrate`: add the
  `google` / `antigravity` family (`neon` / `gemini-4-neon`, `argon` /
  `gemini-4-argon`, `flash` / `gemini-3.8-flash`), provider-specific reasoning
  options (`effort`, `model_reasoning_effort`, `thought_level`), and
  `[providers.<family>]` cache/context-budget metadata. Allow cross-family
  review (`not_family = true`) and `visual`/`implement`/`scout` roles to route
  across all three families (`bin/role` adds `--family` and `--exclude-family`,
  preserving existing Claude/Codex defaults). Document T3 Code `delegate_task`
  (`target.model` + `target.options.thought_level`) alongside Claude `Agent`
  and `codex exec` in `orchestrate` (mastack#25).
- `orchestrate` (`implementer.md`) and `hooks/friction_hook.py`: add
  range-reading and output-capping rules for tool calls, and journal Bash
  results over 8,000 characters to the friction journal (`kind="note"`,
  `rule="large-bash-output"`) naming the command (mastack#23).
- New PreToolUse Agent hook (`hooks/agent_role.py`, registered by
  `bin/install`): reads the launch's role from the prompt (`Role: <role>` or
  `[role: <role>]`) or description and fills missing `model` and `effort` from
  `models.toml`; launches without a known role pass through unchanged.
  `orchestrate` step 4 names the role in the brief and passes the role's model
  and effort on every launch, including fix rounds and scouting (mastack#24).
- `orchestrate`: replace the fixed chain-per-agent and review-fix resume rules
  with warm-vs-fresh criteria (reuse when idle under ~50 minutes, context under
  ~150–200K, and same code; otherwise start a fresh agent with a brief or WIP
  commit) (mastack#21).
- `orchestrate`: the implementer brief names the lane's focused checks for the
  edit-check loop; `lanefather check` runs once on the committed tree before
  hand-back, and a red lane check is fixed with focused checks before `--rerun`
  (mastack#22).
- `orchestrate`, `cross-review`: triage finished reviews on arrival (or when
  the lane list/stop hook reports them) while the diff is fresh, enforced by
  the Lanefather gate before further lands (mastack#11).
- `browser-verify`: distinguish the canonical background Safari transport from
  WebDriver focus handback, use headless engines for ordinary static layout, and
  require native acceptance for replacement launchers (mastack#19).

## 0.4.1

- GitHub enforces promotion from a checked dev commit for updates to main.

## 0.4.0

- Develop on `dev`. Each `bin/promote X.Y.Z` publishes a tagged release on `main`.

- `orchestrate`: the coordinator registers a lane before launching it, and
  the implementer brief is a template with the lane's commands filled in:
  worktree, check, the hand-back, and what the coordinator does after (land,
  review, the one fix round). The implementer opens a command's `--help` only
  after it fails, runs long checks in the background and waits for their
  completion notice, hands back after a green check and stops, and polls no
  lane state; `lanefather wait <id> --for <state>` (fathers#175) is for the
  rare wait it needs. The coordinator waits for the agent's completion
  notice, not on `lanefather list` (mastack#16).
- `orchestrate`, `cross-review`: a fix round starts only through the lane
  tool's fix-round path (`lanefather review <id> --fix-lane`, or `start
  <fix-id> --fix-of A,B,C` for several lanes, fathers#174), never a plain
  `start`, which Lanefather reviews at land; a review of fix work that runs
  anyway opens no new round, and its findings are marked `rejected: fix round, not reviewed again (one review per lane)`
  so the lane finishes (mastack#17).
- `models.toml`: a `scout` role for read-only scouting in the repository,
  Sol at medium effort while at least 15% of the weekly Codex limit is left,
  then Sonnet at medium. `orchestrate` runs `scripts/role scout` before such
  a task: Sol headless through `[cli.codex].run` in a read-only sandbox with
  stdin closed, Sonnet through the Agent tool. Judgment and proposals stay
  with `design` (mastack#18).
- Lifecycle `PreToolUse` entries can rewrite a Bash call: `"rewrite": true`
  makes the entry's answer (`hookSpecificOutput.updatedInput`) the call's new
  input, passed on by `bash_guard` without a permission decision of its own,
  never for a denied call; `"background": true` runs an entry only for
  `run_in_background` calls; `"allow": [rules]` has `bin/install` add those
  permission rules to Claude Code's settings, recorded and removed again once
  no entry lists them; `"replaces": [commands]` removes Bash handlers a tool
  registered itself before. Junkfather uses it to own agents' background
  commands. Every lifecycle command now runs in a process group of its own,
  killed whole on its timeout, so `sleep 600 & wait` leaves nothing behind.
- New Bash check `docker_desktop`: `bash_guard` refuses quitting, killing or
  restarting Docker Desktop (`osascript` quit, `killall`, `pkill`, `kill` of a
  pid found by name, `docker desktop stop`/`restart`) and opening it in front;
  the refusal names `docker compose restart`, `docker compose up -d
  --force-recreate`, `docker info` and the hidden start `open -gja Docker`.
- New Bash check `simctl_boot`: `bash_guard` refuses `xcrun simctl boot` (and
  `bootstatus -b`) outside `junkfather own --kind simulator`, which shuts the
  simulator down at session end or its TTL, and shows the wrapped command.
  Without junkfather installed every command passes.
- The friction journal writer (`hooks/friction_journal.py`) takes the format
  from `hooks/friction-contract.json`, a pinned copy of repo-kit's
  `friction-contract.json` with its SHA-256 in `FRICTION_CONTRACT_SHA256`;
  change it only by copying repo-kit's file and updating the hash. Version,
  fields, kinds, limits, session variables and the fingerprint rule come from
  it, and `tests/friction_contract_test.py` runs every build, validate and
  fingerprint case of the copy against the writer, and compares the copy with
  a repo-kit checkout (`$REPO_KIT_DIR`, else `~/repo-kit`) when one has the
  file, naming the parts that drifted. Following the contract, lines are now
  compact JSON in schema order as repo-kit writes them, the detail limit
  counts UTF-16 units and `append` cuts a long detail as `event` does, and an
  event with a mistyped optional field, `v: true` or a time JavaScript's
  `Date.parse` rejects is no longer written; every time it takes (24:00, day
  31 of any month, lowercase `z`, `+0200`) still is. A refused event is
  logged to the hooks' `guard.log` instead of vanishing. Still stdlib-only
  Python; no node at hook time.

- `orchestrate`: writes to the project's own tracker (evidence comments,
  follow-up tickets, fixes to its own comments) need no owner confirmation;
  push, release, publish and early closing still follow `publishing.md`. A lane
  is finished in the lane tool as soon as its last review finding is marked,
  not at batch end, since finished lanes otherwise fill the disk until new
  lanes are refused. The implementer brief now stops loops waiting on a stopped
  command, waits on completion notices instead of polling, and checks that no
  process of its own is left before reporting.

- New `bin/role <role> [--implementer-family F] [--json]`: evaluates
  `models.toml` with the live quotas its conditions name (the weekly Codex
  limit through `codex app-server`) and prints the winning model, effort,
  headless command and note, with the reason each earlier choice was skipped.
  An unreadable quota counts as not met. `cross-review`, `orchestrate`,
  `research` and `rate` run it through a `scripts/role` link in the skill
  instead of reading the table.
- New Bash check `codex_credits`: `bash_guard` refuses a headless `codex exec`
  or `codex review` while the weekly Codex limit is under the review role's
  threshold, since such runs are billed to credits. The refusal names what
  `role review` picks instead and the owner's override
  (`MASTACK_ALLOW_CREDITS=1` before the command). It sees through `env`,
  `timeout`, `xargs`, `npx`, `eval`, `slotfather run` and `junkfather own`.
  The quota read is reused for five minutes or until the window resets; a
  missing or silent `codex` lets every command pass.
- `models.toml`: the implement role is Opus at effort medium.

- `bin/check` before a push also scans the messages of commits not yet on
  origin/main, as the CI history scan does, so a finding in a commit message no
  longer surfaces only after the push. A message line that only closes or names
  this repository's own issue (`Closes #N`) is allowed in both.

- New Bash check `slot_label`: `bash_guard` refuses a `slotfather run` without
  `--label`, or labelled with the directory's name or only generic words, since
  everyone reads labels on the dashboard to decide whether to wait or
  reprioritize. The refusal gives the format `<task or ticket> <what it does>`
  and an example built from the command. Wrappers that lease on their own
  (Lanefather, repo-kit, project verify scripts) are not affected.

- New skill `test-audit`: a periodic, read-only audit of a test suite (monthly,
  or when gate time or flaky failures rise). It ranks suites by run history
  and reports fakes nobody checks against the real thing, tests at the wrong
  layer, sleeps and timing asserts, per-test setup cost, tests that outlived
  their purpose, with counts, `file:line` and a ratchet to propose. `retro`
  runs it when a test caused the trouble.
- `tdd` has a "Cost of a test" section: the cheapest layer that observes the
  behavior, no fixed sleeps, timing asserts only in the perf suite, snapshots
  only when read, fakes checked against the real implementation. Its report
  and the `orchestrate` implementer report list each new test with its layer
  and run time, and `cross-review` gives the reviewer a test baseline.
- Friction journal: moments agents misread or misuse your packages, one line
  each in `$XDG_STATE_HOME/friction/events.jsonl` (repo-kit's friction schema),
  configured in `~/.config/mastack/friction.json`. A `PostToolUse` Bash hook
  (`hooks/friction_hook.py`, registered by `bin/install` when the file exists)
  logs TypeScript errors about the configured packages; `bin/friction scan`
  reads new Claude Code and Codex sessions for type errors, owner corrections
  and misuse, each with its reason; `bin/friction vendor` logs vendored copies'
  local patches against their upstream version; `bin/friction plist` prints a
  daily launchd agent. New user-invoked skill `friction` (`/friction <text>`)
  logs a correction. `friction-audit` reads the journal first, then transcripts.

- New skill `babysit-pr`: takes an open pull request through its failing checks
  and review threads. Each finding is verified first; a real bug gets a failing
  test that is also run against the base branch; every worked thread gets a
  reply; labels and CI triggers that maintainers own are reported, not set.

- Lifecycle hooks: `lifecycle` in `~/.config/mastack/hooks.json` lists commands
  per Claude Code event (`SubagentStop`, `SessionEnd`, `Stop`, `SubagentStart`,
  `SessionStart`), which `bin/install` registers through one dispatcher,
  `hooks/lifecycle.py`, and Bash-call observers (`PreToolUse` with `contains`)
  that `bash_guard.py` runs after its checks. They get the event's JSON, never
  block and fail open.

- `orchestrate` gives tickets a lifecycle: every lane carries its ticket, the
  landing merge says `Fixes #N`, a green land labels the ticket `integrated`
  and comments the merge, branch, push state, checks and preview, and a release
  or promote to the default branch comments its version or SHA on each ticket
  it closed. Follow-ups stay on the ticket as checklist items or linked issues.

- Ready for a public repository: README for outside readers (requirements,
  adopting part of the pack, the project contract and the model table),
  SECURITY.md, CONTRIBUTING.md, and THIRD_PARTY_NOTICES.md with the MIT
  notice for the ideas taken from Matt Pocock's skills (moved out of LICENSE,
  which now holds the project's MIT license alone). CI runs `bin/check` and
  `bin/check --history` on pull requests with a read-only token.
- The lease guard finds slotfather at `$MASTACK_SLOTFATHER` or `slotfather` in
  `hooks.json` before `PATH` and `~/.local/bin`.

- The sequence guard recognizes Lanefather commands and known global `--config`
  options, plus project wrappers declared by `lanefather_commands`. Absolute/env/
  interpreter forms share the same narrow mutation checks; display/help and
  verification neighbours keep passing. Wrapper failures still gate later mutations.

- Bash hooks for Claude Code: `hooks/bash_guard.py` runs git-guard,
  unguarded-sequence, zsh word-split, a new pgrep self-match check, the
  slotfather lease guard and the macOS shell pitfalls in one process (about
  30 ms per Bash call instead of five processes). `bin/install` registers it in
  `~/.claude/settings.json` (name `hooks` in `--only`/`--skip`, `--settings
  FILE`), replaces the per-check entries it supersedes and backs the file up;
  `--dry-run` prints the diff. Machine settings live in
  `~/.config/mastack/hooks.json` (`hooks/hooks.example.json`), which install
  requires; a project names its own mutating steps in `docs/agents/hooks.json`
  (CONTRACT.md).

- New `browser-verify` skill: real Chromium, Firefox, WebKit and Safari
  (Technology Preview) without taking the owner's screen, the waits a
  screenshot needs, and what no driver can check. `checks.md` names each
  engine's launcher in "Browser and visual".

## 0.3.1

- `bin/install` skips repositories listed in `~/.config/mastack/ignore`, and
  their worktrees, when it looks for shadowed skills.

## 0.3.0

- CONTRACT.md: new `docs/agents/orchestration.md` (lane tool, report labels,
  review policy, owner queue, implementer brief additions), read by
  `orchestrate`.
- New contract fields: release-branch words and worktree placement in
  `publishing.md`; "Install, deploy, restart" (replaces "After publish") for
  steps with or without a publish; a Review section in `checks.md` with project
  review rules and a reviewer-model override; research notes in `domain.md`.
- `push`, `finish`, `cleanup`, `cross-review`, `research` and `orchestrate`
  read those fields; a missing section means the skill's default.

## 0.2.4

- `bin/install` checks every Git repository directly under `~` for shadowed
  skills, plus `--project` and `~/.config/mastack/projects`; worktrees are
  marked as copies of their repository.

## 0.2.3

- `bin/install --only a,b` and `--skip a,b` pick skills, also for `--uninstall`
  and `--dry-run`.
- `bin/install` reports project skills that a pack skill would shadow (from
  `--project` or `~/.config/mastack/projects`) and holds those pack skills back
  unless `--force`.
- README and CONTRACT.md state the real precedence: in Claude Code a user skill
  beats a project skill of the same name; Codex shows both, and its choice is
  undocumented.
- `bin/check` also runs the tracked tests.

## 0.2.2

- `cleanup` handles a worktree folder that git leaves behind with ignored files:
  compare with the main checkout, delete only when nothing is unique.

## 0.2.1

- Descriptions rewritten as invocation instructions: when to use the skill
  first, in English, without trigger phrases in other languages.
- `cleanup` also inventories folders next to the repository (`<repo>-*`):
  worktrees, orphans, clones and plain folders, and asks about the last two.
  Work saved before a removal goes to the state directory, not next to the
  repository.
- `orchestrate` names lane worktrees `<repo>-<lane>` next to the repository.
- Evals for push, commit and deps-update also check that the skill was loaded.

## 0.2.0

- Skills: `to-spec`, `roadmap`, `prototype`, `research`, `orchestrate` (with an
  implementer brief), `deps-update`, `rate`, `friction-audit`, `agent-docs`,
  `retro`, `reprompt` (user-invoked), `video-feedback` (with its transcription
  script and tests; artifacts default to the temp directory).
- `rate` scores each criterion as `<criterion>: <n>/10 - <gap>` and ends with
  `Total: <n>/10`.
- `bin/eval` records Claude's events in `agent.jsonl`; `tool_uses` in
  `evals/lib.sh` lists the tool calls for grade blocks. Scenarios for
  `deps-update` and `rate`.
- `bin/check` allows issue references under the placeholder owners `owner/`
  and `acme/`.
- README: install notes; `models.md` states the visual and two-lens rules as
  the author's preferences.

## 0.1.0

- Skills: `grill-me`, `critique`, `architecture`, `tdd`, `debug`,
  `cross-review`, `commit`, `push`, `release`, `finish`, `cleanup`, `status`,
  `handoff`.
- `CONTRACT.md`: the `docs/agents/*.md` files skills read from a project.
- `models.toml` and `models.md`: one table of roles, models and fallbacks.
- `bin/install` links skills into `~/.claude/skills` and `~/.agents/skills`.
- `bin/check` finds private details in the tree or the whole history.
- `bin/eval` with scenarios for `push` and `commit`.
