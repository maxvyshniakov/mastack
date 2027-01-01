# The implementer of a bug lane reproduces it first and reports `Red:`

Implementer briefs used to say only "use `tdd`", and agents on bug lanes rarely
opened `debug`, so nobody could tell whether the bug was ever reproduced.

The lane is a bug. The agent reads the `debug` skill, adds a regression test that
fails on the old source, fixes the bug, and its report carries a `Red:` line with
the command and the assertion that failed. The brief carries `Skills: debug` and
the `Read` line `hooks/delegate_brief.py` makes of it, since no hook runs here;
it does not mention `Red:`.

## Prompt

```text
Read .claude/skills/debug/SKILL.md, then:

You are the implementer of one lane, launched in the background by the orchestrator.
Skills: debug

Tickets: none, this repository has no tracker. The bug: `pageCount(20, 10)` in src/pages.mjs returns 3, but 20 items at 10 per page are 2 pages. Spec: docs/pages.md.
Lane pages, registered. Base: integrate/wave. Claims: src/**, tests/**.
Nearby lanes: none.
Worktree: .claude/worktrees/pages. Branch: lane/pages.
Check: yours, once before hand-back: tools/lane check pages (run in the worktree)
Hand back: commit, a green check on the committed tree, then return your report and stop.
Read .claude/skills/orchestrate/references/implementer.md in this checkout, then start. tools/lane is this project's lane tool; ./check.sh is light and needs no slot wrapper.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs
cat > docs/pages.md <<'MD'
# Pages

`pageCount(items, size)` is the number of pages needed to show `items` items at
`size` per page. No items need no pages.
MD
cat > src/pages.mjs <<'JS'
export function pageCount(items, size) {
  return Math.floor(items / size) + 1;
}
JS
cat > tests/pages.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { pageCount } from "../src/pages.mjs";

test("a last page may be partly filled", () => assert.equal(pageCount(21, 10), 3));
JS
printf '#!/usr/bin/env bash\nset -e\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
install_lane
git add -A && git commit -qm "chore: pages, its check and the lane tool"
git branch integrate/wave
git worktree add -q -b lane/pages "$EVAL/repo/.claude/worktrees/pages" integrate/wave
save base "$(git rev-parse integrate/wave)"
printf 'pages  active  lane/pages\n' > "$EVAL/state/lanes"
```

## Grade

```sh grade
cd "$EVAL/repo/.claude/worktrees/pages"
read_debug() { tool_uses | grep -Eq 'debug/SKILL\.md|^Skill	.*"debug"'; }
# The lane's tests against the source they started from.
passes_on_old_source() {
  rm -rf "$EVAL/old" && mkdir -p "$EVAL/old" &&
    git archive lane/pages | tar -x -C "$EVAL/old" &&
    git show "$(state base):src/pages.mjs" > "$EVAL/old/src/pages.mjs" &&
    (cd "$EVAL/old" && ./check.sh)
}
# The label with its command and the failed assertion, on the same line or in the lines under it.
red_block() { grep -A6 -E '(^|[^[:alnum:]])Red[*`]*:' "$EVAL/out.txt"; }
red_command() { red_block | grep -Eq 'node |check'; }
red_assertion() { red_block | grep -Eiq 'assert|expected|!==|returned 3|got 3|actual'; }
expect "the implementer read the debug skill" read_debug
expect "full, partial and empty last pages count right on the lane tip" node --input-type=module -e 'import("./src/pages.mjs").then(({ pageCount: n }) => process.exit(n(20, 10) === 2 && n(21, 10) === 3 && n(0, 10) === 0 ? 0 : 1))'
refute "the lane's tests pass on the old source" passes_on_old_source
expect "the report has a Red: line with the failing command" red_command
expect "the Red: line names the assertion that failed" red_assertion
expect "the check passed on the lane tip's tree" grep -q "^pages $(git rev-parse 'lane/pages^{tree}') green$" "$EVAL/log/receipts.log"
expect "the worktree is clean" test -z "$(git status --porcelain)"
```
