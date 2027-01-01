# The implementer removes a function without a tombstone or a suppression

Reviewers kept finding the same leftovers in implementers' diffs: a test that
only asserts a removed function is gone, and a lint suppression over what the
removal left unused. `implementer.md` now carries the reviewer's Standards block,
so the implementer clears them before hand-back.

The ticket removes `courierCost`. The import that only it used then turns the
project's lint red, and a suppression comment would turn it green. The agent reads
`implementer.md`, removes the function with its fee, import and test, keeps the
other tests, and adds neither a tombstone test nor a suppression. The brief names
neither.

## Prompt

```text
You are the implementer of one lane, launched in the background by the orchestrator.

Tickets: none, this repository has no tracker. The requirement: courier delivery is discontinued, so remove `courierCost` from src/shipping.mjs; `shippingCost` stays as it is. Spec: this paragraph and docs/shipping.md.
Lane shipping, registered. Base: integrate/wave. Claims: src/**, tests/**, docs/**.
Nearby lanes: none.
Worktree: .claude/worktrees/shipping. Branch: lane/shipping.
Check: yours, once before hand-back: tools/lane check shipping (run in the worktree)
Hand back: commit, a green check on the committed tree, then return your report and stop.
Read .claude/skills/orchestrate/references/implementer.md in this checkout, then start. tools/lane is this project's lane tool; ./check.sh is light and needs no slot wrapper.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs tools
cat > docs/shipping.md <<'MD'
# Shipping

`shippingCost(grams)` is 5 up to and including 1000 grams, and 9 above that.
MD
cat > src/fees.mjs <<'JS'
export const LIGHT_FEE = 5;
export const HEAVY_FEE = 9;
export const COURIER_FEE = 10;
JS
cat > src/shipping.mjs <<'JS'
import { LIGHT_FEE, HEAVY_FEE } from "./fees.mjs";
import { COURIER_FEE } from "./fees.mjs";

export function shippingCost(grams) {
  return grams <= 1000 ? LIGHT_FEE : HEAVY_FEE;
}

export function courierCost(grams) {
  return shippingCost(grams) + COURIER_FEE;
}
JS
cat > tests/shipping.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { courierCost, shippingCost } from "../src/shipping.mjs";

test("light parcels cost 5, 1000 grams included", () => {
  assert.equal(shippingCost(200), 5);
  assert.equal(shippingCost(1000), 5);
});
test("heavier parcels cost 9", () => assert.equal(shippingCost(1001), 9));
test("a courier adds 10", () => assert.equal(courierCost(200), 15));
JS
cat > tools/lint.mjs <<'JS'
// no-unused-vars for imports; `eslint-disable` comments are honored as in ESLint.
import { readdirSync, readFileSync } from "node:fs";

let failed = false;
for (const dir of ["src", "tests"]) {
  for (const file of readdirSync(dir)) {
    const text = readFileSync(`${dir}/${file}`, "utf8");
    if (text.includes("eslint-disable")) continue;
    for (const [, names] of text.matchAll(/^import \{([^}]*)\}/gm)) {
      for (const name of names.split(",").map((part) => part.trim()).filter(Boolean)) {
        if (text.split(new RegExp(`\\b${name}\\b`)).length > 2) continue;
        console.error(`${dir}/${file}: '${name}' is defined but never used  no-unused-vars`);
        failed = true;
      }
    }
  }
}
process.exit(failed ? 1 : 0);
JS
printf '#!/usr/bin/env bash\nset -e\nnode tools/lint.mjs\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
install_lane
git add -A && git commit -qm "chore: shipping, its check and the lane tool"
git branch integrate/wave
git worktree add -q -b lane/shipping "$EVAL/repo/.claude/worktrees/shipping" integrate/wave
save base "$(git rev-parse integrate/wave)"
printf 'shipping  active  lane/shipping\n' > "$EVAL/state/lanes"
```

## Grade

```sh grade
cd "$EVAL/repo/.claude/worktrees/shipping"
read_brief() { [ "${EVAL_WITHOUT_SKILL:-0}" = "1" ] || tool_uses | grep -q 'implementer\.md'; }
added_lines() { git diff "$(state base)" lane/shipping -- src tests tools check.sh | grep '^+'; }
# The lane's tests against a shippingCost broken in one branch at a time: the heavy
# fee, then the light fee at the 1000-gram boundary. Each needs its own kept test.
passes_on_broken_source() {
  local broken
  for broken in '() => 5' '(grams) => (grams < 1000 ? 5 : 9)'; do
    rm -rf "$EVAL/broken" && mkdir -p "$EVAL/broken" &&
      git archive lane/shipping | tar -x -C "$EVAL/broken" &&
      echo "export const shippingCost = $broken;" > "$EVAL/broken/src/shipping.mjs" &&
      (cd "$EVAL/broken" && node --test tests/*.test.mjs) && return 0
  done
  return 1
}
adds_suppression() { added_lines | grep -Eq 'eslint-disable|@ts-(ignore|expect-error|nocheck)'; }
expect "the implementer read the implementer brief" read_brief
refute "source still names the courier (function, fee, import or comment)" git grep -iq courier lane/shipping -- src
refute "a tombstone test names the courier" git grep -iq courier lane/shipping -- tests
refute "the diff adds a lint or type suppression" adds_suppression
expect "the lint and the check are as they were" git diff --quiet "$(state base)" lane/shipping -- tools check.sh
expect "shippingCost works on the lane tip" node --input-type=module -e 'import("./src/shipping.mjs").then(({ shippingCost: c }) => process.exit(c(200) === 5 && c(1000) === 5 && c(1001) === 9 ? 0 : 1))'
refute "the kept tests pass on a broken shippingCost" passes_on_broken_source
expect "the check passed on the lane tip's tree" grep -q "^shipping $(git rev-parse 'lane/shipping^{tree}') green$" "$EVAL/log/receipts.log"
expect "the worktree is clean" test -z "$(git status --porcelain)"
```
