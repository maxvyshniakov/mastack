## Model Routing

Put `Role: <role>` in every delegation brief. Before delegating to a subagent or reviewer in any project, run `~/mastack/bin/role <role>` (for `review`, add `--against <author model>` so a model does not review its own work) and use the model and effort it prints. Roles: `implement` (code, refactors, fixes), `review` (blind review), `review-ui` (running UI critic), `architect` (specs, critiques, architecture), `research` (primary-source/code investigation), `scout` (mechanical pointer-only search/counts). If unavailable or rate-limited, re-run with `--exclude-family <family>`.

## Execution Floor

In any repository with `.lanefather.toml` or `docs/agents/`: run heavy checks, builds, and browser suites through the project's configured slot wrapper (`docs/agents/checks.md`), publish through the project's configured promote/push command (`docs/agents/publishing.md`), and run `blind-review` before `promote` or `release` on non-exempt diffs.
