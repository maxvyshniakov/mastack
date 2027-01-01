# Third-party notices

mastack's own code and text are under the MIT license in [LICENSE](LICENSE).
This file records what the pack owes to others: work it adapts, and tools it
runs but does not ship.

## Adapted: Matt Pocock's skills

- Source: <https://github.com/mattpocock/skills>
- License: MIT, Copyright (c) 2026 Matt Pocock (full text below).
- What was taken: ideas, process and structure. The texts in this repository
  are rewritten, not copied; no file from that repository is included.
- Skills that build on it, with the upstream skill they draw on:

  | mastack skill | Upstream skill |
  |---|---|
  | `grill-me` | `grill-me`, `grilling` |
  | `roadmap` | `wayfinder` |
  | `prototype` | `prototype` |
  | `research` | `research` |
  | `to-spec` | `to-spec`, `to-tickets` |
  | `orchestrate` | `implement-spec` |
  | `architecture` | `codebase-design`, `improve-codebase-architecture` |
  | `tdd` | `tdd` |
  | `debug` | `diagnosing-bugs` |
  | `blind-review` | `code-review` |
  | `agent-docs` | `writing-for-agents` |
  | `retro` | `retro` |

- Redistribution: allowed. MIT asks that the notice travel with "all copies or
  substantial portions"; the rewrite shares little text, and the notice is
  kept anyway, so attribution survives any copy of this repository.

```
MIT License

Copyright (c) 2026 Matt Pocock

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Adapted: Lauren Tan's pstack

- Source: <https://github.com/cursor/plugins/tree/main/pstack>
- License: MIT, Copyright (c) 2026 Lauren Tan (full text below).
- What was taken: selected engineering heuristics, measurement-vetting checks,
  blast-radius framing, and eval-blinding practices. The texts in this
  repository are rewritten in `mastack`'s voice, not copied; no file from that
  repository is included.
- Skills and tools that draw on it:

  | mastack component | Upstream pstack source |
  |---|---|
  | `benchmark` | `skills/benchmark-checklist`, `skills/principle-explain-the-number`, `skills/poteto-mode/playbooks/hillclimb.md`, `skills/poteto-mode/playbooks/trace-forensics.md`, `skills/show-me-your-work` |
  | `tdd` | `skills/principle-test-behavior-not-implementation`, `skills/poteto-mode/playbooks/refactoring.md` |
  | `architecture` | `skills/principle-boundary-discipline`, `skills/principle-separate-before-serializing-shared-state`, `skills/principle-make-operations-idempotent`, `skills/arena` |
  | `debug` | `skills/principle-attack-the-premise`, `skills/principle-fix-root-causes`, `skills/principle-prove-it-works`, `skills/why` |
  | `blind-review` | `skills/blast-radius`, `skills/no-comments`, `skills/poteto-mode/playbooks/autopilot-full.md`, `skills/poteto-mode/playbooks/refactoring.md` |
  | `grill-me`, `research` | `skills/sharpen`, `skills/reframe`, `skills/why` |
  | `agent-docs`, `bin/eval`, `evals/` | `skills/no-prose`, `skills/poteto-mode/playbooks/eval.md` |
  | `retro`, `audit` | `skills/reflect`, `skills/correct` |
  | `orchestrate` | `skills/poteto-mode/playbooks/autopilot-full.md`, `skills/principle-build-the-lever` |
  | `babysit-pr` | `skills/poteto-mode/playbooks/babysit.md`, `skills/poteto-mode/references/bugbot-triage.md` |
  | `browser-verify` | `skills/create-verification-skill`, `skills/poteto-mode/playbooks/visual-parity.md` |
  | `finish` | `skills/poteto-mode/playbooks/shipping.md` |

- Redistribution: allowed under MIT; notice kept so attribution survives any
  copy of this repository.

```
MIT License

Copyright (c) 2026 Lauren Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Run, not shipped

The pack calls these programs when they are installed. None of them is
included in this repository; each keeps its own license, which you accept
when you install it.

| Tool | Used by | Notes |
|---|---|---|
| [Claude Code](https://code.claude.com/docs), [Codex CLI](https://github.com/openai/codex) | every skill, `bin/eval` | The agents the pack is written for |
| [GitHub CLI](https://cli.github.com) (`gh`) | `push`, `status`, `orchestrate`, others | Tracker and CI access |
| [fathers](https://github.com/maxvyshniakov/fathers) (`slotfather`, `lanefather`, `spawnfather`, `tokenfather`, `godfather`) | `lease_guard`, `release_guard`, `simctl_boot`, `iterate`, `orchestrate`, `audit`, `status`, `push`, `release` | Optional companion CLI suite by the same author (MIT) |
| [FFmpeg](https://ffmpeg.org/legal.html), [OpenAI Whisper](https://github.com/openai/whisper) or [mlx-whisper](https://github.com/ml-explore/mlx-examples) | `video-feedback` | `mlx_whisper` downloads the `mlx-community/whisper-large-v3-mlx` weights on first use |
| [Playwright](https://playwright.dev), Safari Technology Preview and `safaridriver` | `browser-verify` | Browser engines for screenshots |

Two links in [CONTRACT.md](CONTRACT.md) cite the Claude Code and Codex
documentation for how skills with the same name resolve; nothing is quoted
from them beyond a section title.
