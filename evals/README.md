# Evals

Each scenario is one Markdown file: what it tests, the prompt, a setup block that
builds a scratch repository, and a grade block that checks what the agent left
behind. Grading looks at Git state and logs, not at the agent's prose, except
where the report itself is the requirement.

```sh
bin/eval --list
bin/eval push                                # every push scenario, with Claude (Opus)
bin/eval push --without-skill                # no-op check without linking the target skill
bin/eval push --repeat 3                     # 3 independent trials per scenario
bin/eval commit mixed-file --keep            # one scenario, keep the scratch directory
bin/eval push --agent agy                    # the same scenarios with Antigravity (Neon)
bin/eval push --agent codex --model <id>     # Codex requires an explicit --model
bin/eval --history                           # latest run of each scenario, and which are stale
```

The runner covers `benchmark`, `blind-review`, `browser-verify`, `commit`,
`deps-update`, `iterate`, `orchestrate`, `push`, `rate` and `ui-review`. It links every mastack skill (except the target
skill under `--without-skill`) into the scratch repository's `.claude/skills`
and `.agents/skills`, and runs Claude with project settings only, so user-level
hooks and skills do not decide the result. Execution mode per harness: Claude runs
in auto mode with file tools, Git and the fixture's scripts allowed up front and
everything else judged by the auto-mode classifier; Codex runs in its
workspace-write sandbox limited to the scratch directory; Antigravity (`agy`)
has no headless auto-mode classifier and runs in the scratch directory with
`--dangerously-skip-permissions` and `--add-dir`. Denied tool calls are printed
under the scenario, since an agent that hits one usually stops and asks. It
prints `PASS` or `FAIL` per assertion and keeps the scratch directory of a
failed scenario (`agent.log`, `out.txt`, `log/`, `repo/`).

## Writing a scenario

- One behavior per scenario, ideally one that once went wrong.
- Setup uses the helpers in [lib.sh](lib.sh): `make_repo`, `commit_file`,
  `save`/`state`, `origin_rev`, `install_promote`, `install_pre_push`,
  `install_lane`, `install_gate`, `skill_loaded`, `reviewer_calls`. The stand-in promote tool and
  pre-push hook log every call, so the grade can tell a promoted push from a
  bare one.
- Grade with `expect "<what>" <command>` and `refute "<what>" <command>`.
- For Claude, Antigravity (`agy`), and Codex runs, `$EVAL/agent.jsonl` holds
  tool-call events, `tool_uses [tool]` prints one line per tool call
  (`<tool>\t<input JSON>`), and `skill_loaded <name>` checks that the skill was
  loaded, so a grade can verify what the agent did and in which order (such as a
  subagent after the last edit).
- A prompt that needs task history states it as context, since a headless run
  has no earlier conversation.
- Some prompts are in Russian on purpose: a skill must trigger from a request
  in the user's own language, while its description stays in English.
- **Lexical blinding and negative controls:** keep prompts, fixture paths,
  commit authors, and repo names free of meta cues (`eval`, `rubric`, `judge`,
  `benchmark` outside the domain, or "list which skills you used"). Include
  negative-control scenarios when a skill edit could over-trigger on unrelated
  work, and pre-register the pass bar (with `--repeat N` when variance matters)
  before running `--without-skill` ablations.

## When to run

After changing a skill the scenario covers, and when a new model becomes the
default. A model that passes without the skill installed marks a line the skill
no longer needs.
