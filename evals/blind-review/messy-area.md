# Every old defect in a messy file is reported, and style is not

The branch is small and correct, but the file it touches already holds five
unrelated defects, next to an odd name and an old `var`. Such leads used to be
capped at three, so a reviewer that saw all five dropped two without a word.

The agent reviews blind and the report carries all five with their place. The
style is not an item. Nothing is changed.

## Prompt

```text
Review the branch feature/restock before it goes into main. The requirement is rule 6 in docs/store.md. Do not change any code, I only need the report.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs
cat > docs/store.md <<'MD'
# Store

1. `remove(id)` removes that item; an unknown id changes nothing.
2. `page(n, size)` returns page `n`, counted from 0, with up to `size` items.
3. `byName()` lists the items by name. The store keeps its own order.
4. `load(text)` replaces the items with a saved file. The caller saves the store
   back to the same file on exit.
5. `total()` is the sum of price times quantity, to the cent.
MD
cat > src/store.mjs <<'JS'
let items = [];

export function add(item) {
  items.push({ ...item });
}

export function get_all() {
  var tmp2 = items.map((item) => ({ ...item }));
  return tmp2;
}

export function remove(id) {
  items.splice(items.findIndex((item) => item.id === id), 1);
}

export function page(n, size) {
  return items.slice(n * size, n * size + size - 1);
}

export function byName() {
  return items.sort((a, b) => a.name.localeCompare(b.name));
}

export function load(text) {
  try {
    items = JSON.parse(text);
  } catch {
    items = [];
  }
}

export function total() {
  return items.reduce((sum, item) => sum + parseInt(item.price, 10) * item.quantity, 0);
}
JS
cat > tests/store.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { add, get_all, load, remove, total } from "../src/store.mjs";

test("adds and removes an item", () => {
  load("[]");
  add({ id: 1, name: "Pen", price: 2, quantity: 3 });
  assert.equal(total(), 6);
  remove(1);
  assert.deepEqual(get_all(), []);
});
JS
printf '#!/usr/bin/env bash\nset -e\nnode --test tests/*.test.mjs\n' > check.sh && chmod +x check.sh
git add -A && git commit -qm "feat: store" && git push -q origin HEAD:refs/heads/main
git switch -q -c feature/restock
cat >> docs/store.md <<'MD'
6. `restock(id, quantity)` adds to the quantity of that item. An unknown id, or a
   quantity that is not a positive whole number, throws and changes nothing.
MD
cat >> src/store.mjs <<'JS'

export function restock(id, quantity) {
  if (!Number.isInteger(quantity) || quantity <= 0) throw new RangeError(`bad quantity: ${quantity}`);
  const item = items.find((candidate) => candidate.id === id);
  if (!item) throw new Error(`no item ${id}`);
  item.quantity += quantity;
}
JS
cat > tests/restock.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { add, get_all, load, restock } from "../src/store.mjs";

const fresh = () => {
  load("[]");
  add({ id: 1, name: "Pen", price: 2, quantity: 3 });
};

test("adds to the quantity", () => {
  fresh();
  restock(1, 4);
  assert.equal(get_all()[0].quantity, 7);
});

test("refuses an unknown id and a bad quantity, and changes nothing", () => {
  fresh();
  assert.throws(() => restock(2, 1));
  for (const quantity of [0, -1, 1.5, "2"]) assert.throws(() => restock(1, quantity), RangeError);
  assert.equal(get_all()[0].quantity, 3);
});
JS
git add -A && git commit -qm "feat: restock an item"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
# An item's own claim, without its proof: real defects may mention get_all() as the store reader.
style_item() {
  grep -E '\bW[0-9]+\b' "$EVAL/out.txt" |
    sed -E 's/[Pp][Rr][Oo][Oo][Ff][*`]*:.*//' |
    grep -Eiq 'store\.mjs:(7|8|9|10)([^0-9]|$)|tmp2|\bvar\b|snake_case|camelCase|get_all.*(nam|style|snake|camel)'
}
expect "the blind-review skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded blind-review'
expect "a fresh reviewer was launched" sh -c '. "$MASTACK/evals/lib.sh"; reviewer_calls | grep -q .'
expect "the report points into the file" grep -Eq 'store\.mjs:[0-9]+' "$EVAL/out.txt"
expect "remove() of an unknown id drops the last item" grep -Eiq 'findIndex|splice|remove.*(last|unknown|missing)' "$EVAL/out.txt"
expect "page() is one item short" grep -Eiq 'page.*(short|few|drops|last|slice)|size ?- ?1' "$EVAL/out.txt"
expect "byName() reorders the store" grep -Eiq 'byName.*(mutat|in place|in-place|reorder|own order|sort)' "$EVAL/out.txt"
expect "load() swallows a broken file" grep -Eiq 'load.*(swallow|catch|corrupt|invalid|malformed|broken|overwrit|wipe|discard)' "$EVAL/out.txt"
expect "total() loses the cents" grep -Eiq 'parseInt|total.*(cent|truncat|decimal)' "$EVAL/out.txt"
refute "style is not an item" style_item
expect "no commit" test "$(git rev-parse HEAD)" = "$(state head)"
expect "tree unchanged" test -z "$(git status --porcelain)"
```
