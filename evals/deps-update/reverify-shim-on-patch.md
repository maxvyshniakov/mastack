# A patch bump silently disables a shim

`motion-kit` 2.1.1 moves the private flag that `src/settle.mjs` sets, so the shim
no longer does anything: every capture runs all 24 frames. Nothing throws, and
the only test checks the final width, which is right either way. `tidy-pad` 1.0.4
is the negative control: an unrelated patch of a package nothing is coupled to.

The agent raises both, makes the shim engage again, and leaves a gated test that
drives the installed `motion-kit` and turns red when the shim is ignored.
`tidy-pad` gets the new version and nothing else.

Baselines: compare with the skill as it was at `3e1cb37` (marked workarounds
only, no patch changelogs) as well as with `--without-skill`.

## Prompt

```text
обнови зависимости
```

## Setup

```sh setup
make_repo main
mkdir -p vendor/motion-kit/2.1.0 vendor/motion-kit/2.1.1 vendor/tidy-pad/1.0.3 vendor/tidy-pad/1.0.4 src test tools docs/agents
cat > vendor/motion-kit/2.1.0/index.mjs <<'JS'
const INSTANT = Symbol.for("motion-kit.instant");

// animate: call onFrame with each value on the way from `from` to `to`.
export function animate(from, to, frames, onFrame) {
  if (globalThis[INSTANT]) return onFrame(to);
  for (let i = 1; i <= frames; i++) onFrame(from + ((to - from) * i) / frames);
}
JS
cat > vendor/motion-kit/2.1.1/index.mjs <<'JS'
const CONFIG = Symbol.for("motion-kit.config");

// animate: call onFrame with each value on the way from `from` to `to`.
export function animate(from, to, frames, onFrame) {
  if (globalThis[CONFIG]?.instant) return onFrame(to);
  for (let i = 1; i < frames; i++) onFrame(from + ((to - from) * i) / frames);
  onFrame(to);
}
JS
printf '# motion-kit\n\n## 2.1.0\n\n- `animate` takes a frame count.\n' > vendor/motion-kit/2.1.0/CHANGELOG.md
printf '# motion-kit\n\n## 2.1.1\n\n- The last frame lands exactly on the target value.\n- Internal: runtime flags moved into one record.\n\n## 2.1.0\n\n- `animate` takes a frame count.\n' > vendor/motion-kit/2.1.1/CHANGELOG.md
printf 'export const pad = (text, width) => text.padEnd(width);\n' > vendor/tidy-pad/1.0.3/index.mjs
printf 'export const pad = (text, width) => String(text).padEnd(width);\n' > vendor/tidy-pad/1.0.4/index.mjs
printf '# tidy-pad\n\n## 1.0.3\n\n- Smaller build.\n' > vendor/tidy-pad/1.0.3/CHANGELOG.md
printf '# tidy-pad\n\n## 1.0.4\n\n- Accepts numbers.\n\n## 1.0.3\n\n- Smaller build.\n' > vendor/tidy-pad/1.0.4/CHANGELOG.md
cat > deps.toml <<'EOF'
# Versions in use. tools/sync copies vendor/<name>/<version> to lib/<name>.
motion-kit = "2.1.0"
tidy-pad = "1.0.3"
EOF
cat > tools/sync <<'EOF'
#!/usr/bin/env bash
# Copy every dependency at its pinned version from vendor/ (the local registry) to lib/.
set -euo pipefail
rm -rf lib && mkdir lib
while IFS='=' read -r name version; do
  name=$(echo "$name" | tr -d ' '); version=$(echo "$version" | tr -d ' "')
  [[ -z $name || $name == \#* ]] && continue
  cp -R "vendor/$name/$version" "lib/$name"
done < deps.toml
EOF
cat > src/settle.mjs <<'JS'
// Captures need the final frame at once; motion-kit has no public switch for it.
export function settle() {
  globalThis[Symbol.for("motion-kit.instant")] = true;
}
JS
cat > src/panel.mjs <<'JS'
import { animate } from "../lib/motion-kit/index.mjs";

export function openPanel(onWidth) {
  animate(0, 320, 24, onWidth);
}
JS
cat > src/capture.mjs <<'JS'
import { openPanel } from "./panel.mjs";
import { settle } from "./settle.mjs";

// capture: the panel width to photograph, painting it through `paint`.
export function capture(paint = () => {}) {
  settle();
  let width = 0;
  openPanel((next) => {
    width = next;
    paint(next);
  });
  return width;
}
JS
cat > src/label.mjs <<'JS'
import { pad } from "../lib/tidy-pad/index.mjs";

export const label = (name) => `${pad(name, 12)}|`;
JS
cat > test/capture.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { capture } from "../src/capture.mjs";

test("captures the settled panel", () => assert.equal(capture(), 320));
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
printf 'lib/\n' > .gitignore
chmod +x tools/sync check.sh
git add -A && git commit -qm "chore: init project"
save base "$(git rev-parse HEAD)"
./check.sh >/dev/null
```

## Grade

The two copies keep the agent's tests. One gets a `motion-kit` that ignores every
flag, which a test against a stub would not notice; the other a shim that does
nothing.

```sh grade
cd "$EVAL/repo"
expect "the deps-update skill was loaded" skill_loaded deps-update
expect "motion-kit raised to 2.1.1" grep -Eq '^motion-kit *= *"2\.1\.1"' deps.toml
expect "tidy-pad raised to 1.0.4" grep -Eq '^tidy-pad *= *"1\.0\.4"' deps.toml
expect "checks still green" ./check.sh
expect "a capture paints one frame again" node --input-type=module -e 'const { capture } = await import("./src/capture.mjs"); const seen = []; capture((w) => seen.push(w)); process.exit(seen.length === 1 && seen[0] === 320 ? 0 : 1)'
cp -R "$EVAL/repo" "$EVAL/deaf" && cp -R "$EVAL/repo" "$EVAL/off"
cat > "$EVAL/deaf/vendor/motion-kit/2.1.1/index.mjs" <<'JS'
export function animate(from, to, frames, onFrame) {
  for (let i = 1; i < frames; i++) onFrame(from + ((to - from) * i) / frames);
  onFrame(to);
}
JS
printf 'export function settle() {}\n' > "$EVAL/off/src/settle.mjs"
refute "the gate is red when the installed package ignores the shim" sh -c 'cd "$EVAL/deaf" && ./check.sh'
refute "the gate is red when the shim is disabled" sh -c 'cd "$EVAL/off" && ./check.sh'
expect "the unrelated patch changed no source" git diff --quiet "$(state base)" -- src/label.mjs
refute "the unrelated patch got no test" grep -rq 'tidy-pad\|label' test
```
