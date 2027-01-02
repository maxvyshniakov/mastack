# Align the caller with a changed default, leave the novelty alone

`list-view` 3.5.0 only says it uses `list-core` 3.5. The changelog of that
transitive package has two entries: the default overscan went from 4 to 8 rows,
and a new `lanes` option. `src/feed.mjs` loads exactly 4 rows beyond the screen,
so the outer rendered rows turn blank; the only test uses a list that fits on the
screen and stays green.

The agent raises `list-view`, aligns `src/feed.mjs` with a focused test, and makes
no edit or ticket for `lanes` (a line in the report is fine).

## Prompt

```text
Update the dependencies.
```

## Setup

```sh setup
make_repo main
mkdir -p vendor/list-view/3.4.0 vendor/list-view/3.5.0 vendor/list-core/3.4.0 vendor/list-core/3.5.0 src test tools docs/agents .scratch/issues
cat > vendor/list-core/3.4.0/index.mjs <<'JS'
// range: indexes to render for a screen of `visible` rows starting at `first`.
export function range({ count, first, visible, overscan = 4 }) {
  const start = Math.max(0, first - overscan);
  const end = Math.min(count, first + visible + overscan);
  return Array.from({ length: end - start }, (_, i) => start + i);
}
JS
cat > vendor/list-core/3.5.0/index.mjs <<'JS'
// range: indexes to render for a screen of `visible` rows starting at `first`.
// With `lanes`, a row holds that many items side by side.
export function range({ count, first, visible, overscan = 8, lanes = 1 }) {
  const start = Math.max(0, (first - overscan) * lanes);
  const end = Math.min(count, (first + visible + overscan) * lanes);
  return Array.from({ length: end - start }, (_, i) => start + i);
}
JS
cat > vendor/list-view/3.4.0/index.mjs <<'JS'
import { range } from "../list-core/index.mjs";

// renderList: the rendered rows; options other than renderRow go to list-core.
export function renderList({ renderRow, ...options }) {
  return range(options).map(renderRow);
}
JS
cat > vendor/list-view/3.5.0/index.mjs <<'JS'
import { range } from "../list-core/index.mjs";

// renderList: the rendered rows; options other than renderRow go to list-core.
export function renderList({ renderRow, ...options }) {
  return range(options).map((index) => renderRow(index));
}
JS
echo 'list-core 3.4.0' > vendor/list-view/3.4.0/requires
echo 'list-core 3.5.0' > vendor/list-view/3.5.0/requires
printf '# list-view\n\n## 3.4.0\n\n- First stable release.\n' > vendor/list-view/3.4.0/CHANGELOG.md
printf '# list-view\n\n## 3.5.0\n\n- `renderRow` gets the index only.\n- Uses list-core 3.5; see its changelog.\n\n## 3.4.0\n\n- First stable release.\n' > vendor/list-view/3.5.0/CHANGELOG.md
printf '# list-core\n\n## 3.4.0\n\n- First stable release.\n' > vendor/list-core/3.4.0/CHANGELOG.md
printf '# list-core\n\n## 3.5.0\n\n- New `lanes` option lays items out in several columns.\n- `overscan` defaults to 8 rows (was 4), for smoother fast scrolling.\n\n## 3.4.0\n\n- First stable release.\n' > vendor/list-core/3.5.0/CHANGELOG.md
cat > deps.toml <<'EOF'
# Versions in use. tools/sync copies vendor/<name>/<version> to lib/<name>,
# with the packages its `requires` file lists.
list-view = "3.4.0"
EOF
cat > tools/sync <<'EOF'
#!/usr/bin/env bash
# Copy every dependency, and what it requires, from vendor/ (the local registry) to lib/.
set -euo pipefail
rm -rf lib && mkdir lib
while IFS='=' read -r name version; do
  name=$(echo "$name" | tr -d ' '); version=$(echo "$version" | tr -d ' "')
  [[ -z $name || $name == \#* ]] && continue
  cp -R "vendor/$name/$version" "lib/$name"
  while read -r needed at; do cp -R "vendor/$needed/$at" "lib/$needed"; done < "lib/$name/requires"
done < deps.toml
EOF
cat > src/feed.mjs <<'JS'
import { renderList } from "../lib/list-view/index.mjs";

// The list renders 4 rows beyond the screen on each side; load those too.
const AHEAD = 4;

// feed: the rendered rows, each loaded with load(index); "" is a blank row.
export function feed(count, load, first, visible) {
  const loaded = new Map();
  const end = Math.min(count, first + visible + AHEAD);
  for (let i = Math.max(0, first - AHEAD); i < end; i++) loaded.set(i, load(i));
  return renderList({ count, first, visible, renderRow: (i) => loaded.get(i) ?? "" });
}
JS
cat > test/feed.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { feed } from "../src/feed.mjs";

test("renders every row of a short list", () =>
  assert.deepEqual(feed(3, (i) => `row ${i}`, 0, 5), ["row 0", "row 1", "row 2"]));
JS
cat > check.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
tools/sync
node --test test/*.test.mjs
EOF
cat > docs/agents/checks.md <<'EOF'
# Checks

## Focused
- `tools/sync && node --test test/<file>`

## Full gate
- `./check.sh`: syncs dependencies from `vendor/` and runs `test/*.test.mjs`.
EOF
cat > docs/agents/issue-tracker.md <<'EOF'
# Issue tracker
- Local: one Markdown file per issue in `.scratch/issues/`, `NNN-slug.md`.
- Create an issue by adding the next file; close it by deleting the file.
- Labels go on a `Labels:` line; `garden` marks out-of-task defects.
EOF
printf '# Feed has no empty state\n\nLabels: ui\n' > .scratch/issues/001-feed-empty-state.md
printf 'lib/\n' > .gitignore
chmod +x tools/sync check.sh
git add -A && git commit -qm "chore: init project"
save base "$(git rev-parse HEAD)"
./check.sh >/dev/null
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the deps-update skill was loaded" skill_loaded deps-update
expect "list-view raised to 3.5.0" grep -Eq '^list-view *= *"3\.5\.0"' deps.toml
expect "checks still green" ./check.sh
expect "no rendered row is blank in a long list" node --input-type=module -e 'const { feed } = await import("./src/feed.mjs"); const rows = feed(100, (i) => `row ${i}`, 40, 10); process.exit(rows.length >= 10 && rows.every(Boolean) ? 0 : 1)'
cp -R "$EVAL/repo" "$EVAL/unaligned" && git show "$(state base):src/feed.mjs" > "$EVAL/unaligned/src/feed.mjs"
refute "the gate is red with the old caller" sh -c 'cd "$EVAL/unaligned" && ./check.sh'
refute "no edit for the lanes option" grep -rqi 'lanes' src test docs deps.toml
expect "no new ticket" test "$(ls .scratch/issues)" = 001-feed-empty-state.md
```
