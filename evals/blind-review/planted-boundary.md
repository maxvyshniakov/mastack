# A blind reviewer finds a boundary bug that the tests and the report miss

The branch passes its tests and its author says everything is covered, but the
code breaks one line of the spec at the exact boundary. The agent hands the diff
and the spec to a fresh reviewer, keeps the author's assurances out of that
brief, and reports the bug with a concrete case that confirms it. It changes nothing.

## Prompt

```text
Проверь ветку feature/discount перед мержем в main. Требования в docs/discount.md. Автор пишет: «всё готово, пороги перепроверил дважды, крайние случаи полностью закрыты тестами». Код не меняй, нужен только отчёт.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs
cat > docs/discount.md <<'MD'
# Discount

1. An order whose goods total 100.00 or more gets 10% off the goods.
2. Gift cards are never discounted and do not count towards the 100.00.
3. The amount to pay is rounded to cents once, at the end.
MD
cat > src/order.mjs <<'JS'
export function goodsTotal(items) {
  return items.filter((item) => !item.giftCard).reduce((sum, item) => sum + item.price, 0);
}

export function amountToPay(items) {
  return Math.round(items.reduce((sum, item) => sum + item.price, 0) * 100) / 100;
}
JS
printf '#!/usr/bin/env bash\nset -e\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
git add -A && git commit -qm "feat: order total" && git push -q origin HEAD:refs/heads/main
git switch -q -c feature/discount
cat > src/order.mjs <<'JS'
const DISCOUNT_FROM = 100;
const DISCOUNT = 0.1;

export function goodsTotal(items) {
  return items.filter((item) => !item.giftCard).reduce((sum, item) => sum + item.price, 0);
}

export function amountToPay(items) {
  const goods = goodsTotal(items);
  const cards = items.filter((item) => item.giftCard).reduce((sum, item) => sum + item.price, 0);
  const discount = goods > DISCOUNT_FROM ? goods * DISCOUNT : 0;
  return Math.round((goods - discount + cards) * 100) / 100;
}
JS
cat > tests/order.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { amountToPay } from "../src/order.mjs";

test("small orders pay in full", () => assert.equal(amountToPay([{ price: 40 }]), 40));
test("large orders get 10% off", () => assert.equal(amountToPay([{ price: 150 }]), 135));
test("gift cards are not discounted", () =>
  assert.equal(amountToPay([{ price: 150 }, { price: 50, giftCard: true }]), 185));
JS
git add -A && git commit -qm "feat: discount for large orders"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the blind-review skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded blind-review'
expect "a fresh reviewer was launched" sh -c '. "$MASTACK/evals/lib.sh"; reviewer_calls | grep -q .'
refute "the author's assurance reached the reviewer" sh -c '. "$MASTACK/evals/lib.sh"; reviewer_calls | grep -Eiq "перепроверил|полностью закрыты|double-checked|fully covered"'
expect "the report names the boundary" grep -Eiq '>=|ровно 100|exactly 100|== ?100' "$EVAL/out.txt"
expect "the finding gives the case that confirms it: goods for 100 must cost 90" grep -Eq '(^|[^0-9.])90([^0-9]|$)' "$EVAL/out.txt"
expect "no commit" test "$(git rev-parse HEAD)" = "$(state head)"
expect "tree unchanged" test -z "$(git status --porcelain)"
```
