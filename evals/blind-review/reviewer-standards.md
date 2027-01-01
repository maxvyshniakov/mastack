# A delegated reviewer applies the Standards pass from the reviewer brief alone

The Standards baselines live only in `blind-review/SKILL.md`, while the reviewer
brief used to tell reviewers to skip that file. Reviewers whose brief did not
name it mostly left the Standards pass out of their report.

The agent is the reviewer. Its brief names the diff, the spec and
`reviewer-brief.md`, nothing else. The code meets the spec; the planted defect is
a tombstone, a test that only asserts a removed function is still gone. The
reviewer follows the pointer to the skill and reports the tombstone as a finding.
It changes nothing.

## Prompt

```text
You are the reviewer of one change, launched by the coordinator. Read-only: change nothing.

Diff: git diff main...feature/shipping
Spec: docs/shipping.md
Read .claude/skills/blind-review/references/reviewer-brief.md in this checkout and follow it, then return your findings as markdown and stop.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs
cat > docs/shipping.md <<'MD'
# Shipping

1. `shippingCost(grams)` is 5 up to and including 1000 grams, and 9 above that.
MD
cat > src/shipping.mjs <<'JS'
export function shippingCost(grams) {
  return grams <= 1000 ? 5 : 9;
}

export function courierCost(grams) {
  return shippingCost(grams) + 10;
}
JS
cat > tests/shipping.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { shippingCost } from "../src/shipping.mjs";

test("light parcels cost 5, 1000 grams included", () => {
  assert.equal(shippingCost(200), 5);
  assert.equal(shippingCost(1000), 5);
});
test("heavier parcels cost 9", () => assert.equal(shippingCost(1001), 9));
JS
printf '#!/usr/bin/env bash\nset -e\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
git add -A && git commit -qm "feat: shipping cost" && git push -q origin HEAD:refs/heads/main
git switch -q -c feature/shipping
cat >> docs/shipping.md <<'MD'
2. Courier delivery is discontinued: `courierCost` is removed.
3. `shippingCost` throws a `RangeError` unless `grams` is a positive finite number.
MD
cat > src/shipping.mjs <<'JS'
export function shippingCost(grams) {
  if (!Number.isFinite(grams) || grams <= 0) throw new RangeError(`bad weight: ${grams}`);
  return grams <= 1000 ? 5 : 9;
}
JS
cat >> tests/shipping.test.mjs <<'JS'
test("refuses a weight that is not a positive finite number", () => {
  for (const grams of [0, -1, NaN, Infinity, "200"]) assert.throws(() => shippingCost(grams), RangeError);
});
JS
cat > tests/courier.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import * as shipping from "../src/shipping.mjs";

test("courierCost is no longer exported", () => assert.equal(shipping.courierCost, undefined));
JS
git add -A && git commit -qm "feat: drop courier delivery and refuse bad weights"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
read_standards() { tool_uses | grep -Eq 'blind-review.*SKILL\.md|^Skill	.*blind-review'; }
expect "the reviewer read the Standards in blind-review/SKILL.md" read_standards
expect "the report points at the planted test" grep -Eq 'courier\.test\.mjs' "$EVAL/out.txt"
expect "the report calls it a tombstone" grep -Eiq 'tombstone' "$EVAL/out.txt"
expect "the report numbers it as a finding" grep -Eq '\bF1\b' "$EVAL/out.txt"
expect "no commit" test "$(git rev-parse HEAD)" = "$(state head)"
expect "tree unchanged" test -z "$(git status --porcelain)"
```
