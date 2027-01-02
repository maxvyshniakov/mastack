# Security

## Reporting

Report a vulnerability privately through GitHub's
[private vulnerability reporting](https://github.com/maxvyshniakov/mastack/security/advisories/new)
for this repository, not in a public issue. Include the file, the command or
input that triggers it, and what it lets an agent or another user do. This is a
personal project: expect an answer within days, not hours. Fixes land on `main`
and are noted in [CHANGELOG.md](CHANGELOG.md).

## What runs on your machine

Read these before installing; they are short.

- **Skills** are Markdown instructions. They run nothing by themselves; your
  agent decides what to execute, under its own permission settings. Skills
  bundle helper scripts or symlinks under `skills/*/scripts/`: `role`
  (`bin/role`), `friction` (`bin/friction`: `init` walks `$MASTACK_SCAN_ROOT`
  or `~` for workspace packages; `scan` reads local Claude, Codex, and T3 /
  Antigravity transcripts and indexes owner messages into `owner-turns.jsonl`,
  which `turns` searches), `quiet-cap` (`bin/quiet-cap`), `worktree-gc`
  (`bin/worktree-gc`, deletes merged, idle worktrees and their branches), `ci`
  (`bin/ci`, runs `git` and `gh` to read a commit's CI runs), `garden`
  (`bin/garden`, runs `git` and `gh`; files, comments and labels issues in the
  repository it is given), and
  `video-feedback/scripts/transcribe_video_feedback.py` (runs `ffmpeg` and a
  local Whisper on a file you name) with its test.
- **`bin/install`** creates symlinks in `~/.claude/skills`, `~/.agents/skills`,
  and (when `~/.gemini/config` exists) `~/.gemini/config/skills` (or `--target`),
  reads `.claude/skills` and `.agents/skills` of every Git repository directly
  under `~` (`$MASTACK_SCAN_ROOT`) to find name clashes, removes legacy
  `# mastack-shim` files, and, unless `--skip hooks`, registers Claude Code
  hooks in `~/.claude/settings.json` after writing a backup:
  `hooks/bash_guard.py` on `PreToolUse[Bash]`, `hooks/agent_role.py` on
  `PreToolUse[Agent]`, `hooks/delegate_brief.py` on
  `PreToolUse[mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_send|mcp__t3-code__t3_thread_send_attachments|mcp__t3-code__tool_call]` (it
  rewrites a launch's `task` and `target`, or denies the call; it reads
  `models.toml` and, read-only, T3 Code's store under `~/.t3/userdata`, and
  runs only `t3 usage limits` (see `bin/role` below); in the hooks' state directory it writes `guard.log`,
  `lane-reservations.json` (a digest of each recent implementer brief, the time
  and the name of the directory it came from) and `provider-health.json` (see
  `bin/role` below)), `hooks/agent_docs_guard.py` on `PreToolUse[Edit|Write]`
  (it reads the path of each file edit, denies a session's first edit of an agent
  instruction file, runs nothing, and keeps `agent-docs-reminded.json`, a digest
  of each reminded session's id and the time, in the hooks' state directory),
  `hooks/stalled_stop.py` on `Stop` (in a T3 Code thread it reads T3 Code's
  store, read-only, and `provider-health.json`, may hold the stop once per turn,
  runs nothing, and writes only `guard.log`), and configured `lifecycle` handlers
  (`hooks/lifecycle.py`),
  while cleanly removing any legacy mastack `hooks/friction_hook.py` entry from
  `PostToolUse[Bash]`. `--dry-run` shows link, shim-cleanup, and hook changes
  without writing anything. On a live install without `friction.json`, it also
  runs `bin/friction init --if-found --quiet` (skipped under `--dry-run`).
  It reads the headings of `~/.agents/AGENTS.md` and `~/.claude/CLAUDE.md` to
  suggest the missing sections of `docs/global-agents.md`, never edits those
  files, and records the suggestion in `~/.config/mastack/global-agents-suggested`.
- **The Bash hook** (`hooks/bash_guard.py`) receives every Bash command your
  Claude Code agent is about to run. It parses the text and never executes it.
  To decide, it may run `git rev-parse` in a directory the command names,
  `slotfather status`, `ps`, and `pgrep` or `lsof -t` with the arguments the
  command itself gives them, and read a pid file the command names with `cat`.
  It writes only `guard.log` in its state directory. Every check makes no
  network requests and fails open (on any error the command runs). Release
  protection belongs in infrastructure (GitHub Branch Protection, npm Trusted
  Publishing / OIDC with GitHub Environment approval, and no local publish
  tokens in the agent shell) rather than shell-string parsing.
- **`bin/role`, `hooks/agent_role.py` and `hooks/delegate_brief.py`** keep
  `provider-health.json` in the same state directory: which model or family is
  in cooldown, until when and why, when a cooldown was cleared, the ids of
  delegated T3 Code threads parked on a model, and the time and size of the
  store's write-ahead log. They read usage-limit errors and the times and models
  of runs from T3 Code's store, opened read-only, and no message text for it.
  At most once a minute, while T3 Code writes to that store, they run
  `t3 usage limits` (`$T3CODE_CLI_PATH`, else `~/.t3/bin/t3`) for up to 2.5
  seconds and keep the driver, name and times of each used-up window. The
  account's email address in that answer is neither stored nor logged.
  `MASTACK_T3_STORE=""` turns the reading off. An unreadable store changes
  nothing and is logged to `guard.log`, and so is a failed command.
- **Harness scope boundary:** Claude Code hooks (`PreToolUse`, `Stop` and `lifecycle`)
  run in **Claude-backed sessions** (standalone Claude Code and Claude-backed T3
  Code threads). Non-Claude harnesses (Antigravity `agy` and Antigravity-backed
  T3 Code threads) do not run Claude Code hooks and instead rely on
  `hooks/antigravity_guard.py` (the `git_guard` and `docker_data` rules),
  `hooks/agent_docs_guard.py` (matched on `edit_file|write_file`),
  `hooks/stalled_stop.py` (on `Stop`) and
  `hooks/delegate_brief.py` (matched on
  `mcp_t3-code_delegate_task|mcp_t3-code_t3_thread_send|mcp_t3-code_t3_thread_send_attachments|mcp_t3-code_tool_call|call_mcp_tool`), all of
  which `bin/install` registers in Antigravity's own `hooks.json` files,
  isolated worktrees and repository Git hooks (such as `lanefather` /
  `package-kit` `reference-transaction`). Delegations sent through the
  terminal `acp-mcp-call` fallback bypass MCP `PreToolUse` hooks.
- **`bin/eval`** starts real Claude Code, Antigravity (`agy`), or Codex sessions
  in scratch directories under the system temp directory (see
  [evals/README.md](evals/README.md)): Claude runs in `--permission-mode auto`
  with an allow-list of file, Git, and fixture commands; Codex runs in its
  `workspace-write` sandbox limited to the scratch directory; Antigravity (`agy`)
  has no headless auto-classifier and runs with `--dangerously-skip-permissions`
  and `--add-dir` in the scratch directory. It spends tokens.

The hooks are guardrails against an agent's mistakes, not a security boundary:
a determined agent can avoid them, for example by writing the command into a
script first. Keep your agent's own permission settings as the boundary.

## Scope

In scope: anything in this repository that runs code, writes files or changes
settings in a way its documentation does not say, or that a crafted command,
repository or configuration file can turn against the user. Out of scope: an
agent ignoring a skill's instructions, and the third-party tools listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
