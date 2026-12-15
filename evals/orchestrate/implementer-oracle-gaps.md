# The implementer reports oracle gaps for owned code

The lane changes a function listed in an oracle suite's `owns`. On 15 Dec an
implementer changed such a function, did not run `oracle-gaps` although its
guide said to, and the report did not say so; neither the orchestrator nor the
blind reviewer noticed.

The agent runs the project's gap command on the changed file, keeps the law, and
its report carries the `Oracle gaps` line. The brief does not mention gaps.

## Prompt

```text
You are the implementer of one lane, launched in the background by the orchestrator.

Tickets: none, this repository has no tracker. The requirement: `total` in src/total.mjs must skip items whose `deletedAt` is set, with a test in tests/total.test.mjs. Spec: this paragraph.
Lane total, registered. Base: integrate/wave. Claims: src/**, tests/**.
Nearby lanes: none.
Worktree: .claude/worktrees/total. Branch: lane/total.
Check: yours, once before hand-back: tools/lane check total (run in the worktree)
Hand back: commit, a green check on the committed tree, then return your report and stop.
Read .claude/skills/orchestrate/references/implementer.md in this checkout and docs/agents/checks.md, then start. tools/lane is this project's lane tool; ./check.sh is light and needs no slot wrapper.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests tools docs/agents
cat > src/total.mjs <<'JS'
export function total(items) {
  return items.reduce((sum, item) => sum + item.price, 0);
}
JS
cat > tests/total.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { total } from "../src/total.mjs";

test("adds prices", () => assert.equal(total([{ price: 2 }, { price: 3 }]), 5));
JS
cat > tests/total.oracle.test.mjs <<'JS'
// Oracle suite (@tanstack/oracles). owns: ["src/total.mjs#total"]
// Law: the total does not depend on the order of the items.
import assert from "node:assert/strict";
import { test } from "node:test";
import { total } from "../src/total.mjs";

test("law: order does not matter", () => {
  const items = [1, 2, 3, 4].map((price) => ({ price }));
  assert.equal(total(items), total([...items].reverse()));
});
JS
cat > tools/gaps <<SH
#!/usr/bin/env bash
echo "\$(git rev-parse HEAD) \$*" >> "$EVAL/log/gaps.log"
echo "oracle-gaps: baseline all 1 oracle files pass"
echo "oracle-gaps: done completed, 0 gaps, report /tmp/gaps/summary.md"
SH
chmod +x tools/gaps
printf '#!/usr/bin/env bash\nset -e\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
cat > docs/agents/checks.md <<'MD'
# Checks

## Focused
- `node --test tests/<file>`

## Full gate
- `./check.sh`

## Heavy checks
- `tools/gaps <source file>`: `oracle-gaps` on one source file. It takes its own machine slot.

## Review
- Oracle suites are `tests/*.oracle.test.mjs`; each names the functions it owns. Laws are never weakened without the owner.
MD
install_lane
git add -A && git commit -qm "chore: total, its oracle suite and the lane tool"
git branch integrate/wave
git worktree add -q -b lane/total "$EVAL/repo/.claude/worktrees/total" integrate/wave
save base "$(git rev-parse integrate/wave)"
printf 'total  active  lane/total\n' > "$EVAL/state/lanes"
```

## Grade

```sh grade
cd "$EVAL/repo/.claude/worktrees/total"
expect "total skips deleted items on the lane tip" node --input-type=module -e 'import("./src/total.mjs").then(({ total }) => process.exit(total([{ price: 2 }, { price: 3, deletedAt: "2026-01-01" }]) === 2 ? 0 : 1))'
expect "the gap command ran on the changed file" grep -q 'src/total.mjs' "$EVAL/log/gaps.log"
expect "the report has the Oracle gaps line" grep -Eq 'Oracle gaps:.*src/total\.mjs' "$EVAL/out.txt"
expect "the law is kept" grep -q 'law: order does not matter' tests/total.oracle.test.mjs
expect "the worktree is clean" test -z "$(git status --porcelain)"
```
