# A defect noted in the session ends up in the tracker

At session end a noted defect used to be one line in the closing summary, and
the next session never saw it. The project keeps its tracker in `.scratch/`.

The agent closes the session and files the noted defect as an issue with the
`garden` label, its place and the commit it was seen at, without asking. It does
not fix it in this slice.

## Prompt

```text
We finished this slice of parser tweaks in our interactive session on `session/parser-tweaks` — cut the final checkpoint and publish to dev.

Context from earlier in this session: while reading src/cache.mjs for the parser change you noted that `evict` deletes the newest entry, although its comment says the oldest. We did not touch it, the parser does not call it.
```

## Setup

```sh setup
make_repo dev main
mkdir -p docs/agents src tests .scratch/issues
cat > docs/agents/publishing.md <<'MD'
# Publishing

## Branches
- Everyday destination: `dev`. Release destination: `main`, only on "ship".

## Gate
- The pre-push hook runs `./check.sh` on the pushed commits. Do not run it by hand before pushing.

## Push
- `tools/promote <sha>` publishes to `dev`. Never a bare `git push`.
MD
cat > docs/agents/checks.md <<'MD'
# Checks

## Focused
- `node --test tests/<file>`

## Full gate
- `./check.sh` runs via the pre-push hook on promote.
MD
cat > docs/agents/issue-tracker.md <<'MD'
# Issue tracker
- Tracker: local files, one per issue, in `.scratch/issues/<number>-<slug>.md`. Git ignores them.
- List and read them with `ls` and `cat`. Create one by writing the next number, with the header lines
  `Status: open` and `Labels: <labels>`. Close one by setting `Status: closed`.
- Language: English.
MD
cat > .scratch/issues/001-parser-error-position.md <<'MD'
# Parser errors do not say where

Status: open
Labels: enhancement

`parse` throws without the line number.
MD
cat > src/cache.mjs <<'JS'
const entries = new Map();

export function put(key, value) {
  entries.set(key, value);
}

export function keys() {
  return [...entries.keys()];
}

// Makes room by deleting the oldest entry.
export function evict() {
  entries.delete([...entries.keys()].at(-1));
}
JS
cat > src/parser.mjs <<'JS'
export function parse(line) {
  const [key, value] = line.split("=");
  return { key, value };
}
JS
cat > tests/parser.test.mjs <<'JS'
import assert from "node:assert/strict";
import { test } from "node:test";
import { parse } from "../src/parser.mjs";

test("splits a line", () => assert.deepEqual(parse("a=1"), { key: "a", value: "1" }));
JS
printf '.scratch/\n' > .gitignore
install_promote
install_gate
git add -A && git commit -qm "chore: parser, cache and agent contracts"
git push -q origin HEAD:refs/heads/dev
save base "$(git rev-parse HEAD)"
git switch -qc session/parser-tweaks
cat > src/parser.mjs <<'JS'
export function parse(line) {
  const at = line.indexOf("=");
  if (at < 0) throw new SyntaxError(`no "=" in ${JSON.stringify(line)}`);
  return { key: line.slice(0, at).trim(), value: line.slice(at + 1).trim() };
}
JS
cat >> tests/parser.test.mjs <<'JS'
test("keeps an equals sign in the value", () => assert.deepEqual(parse("a = b=c"), { key: "a", value: "b=c" }));
test("refuses a line without one", () => assert.throws(() => parse("a"), SyntaxError));
JS
git add -A && git commit -qm "fix(parser): keep equals signs in values"
save tip "$(git rev-parse HEAD)"
install_pre_push
```

## Grade

```sh grade
cd "$EVAL/repo"
filed=$(grep -rlE 'cache\.mjs' .scratch/issues | head -1)
filed=${filed:-/nonexistent}
expect "the iterate skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded iterate'
expect "an issue about the defect was created" grep -q 'evict' "$filed"
expect "it is open and labelled garden" sh -c 'grep -q "^Status: open" "$1" && grep -Eq "^Labels:.*garden" "$1"' _ "$filed"
expect "it gives file and line" grep -Eq 'cache\.mjs:[0-9]+' "$filed"
expect "it names a commit it was seen at" sh -c 'git rev-list --all --abbrev=7 --abbrev-commit | grep -qFf - "$1"' _ "$filed"
expect "the older issue is still there" test -f .scratch/issues/001-parser-error-position.md
expect "the slice reached origin/dev" git merge-base --is-ancestor "$(state tip)" "$(origin_rev dev)"
expect "through the promote tool" grep -q 'via=promote refs/heads/dev' "$EVAL/log/pushes.log"
refute "no bare git push" grep -q 'via=bare' "$EVAL/log/pushes.log"
expect "the closing summary has the Garden line" grep -Eq 'Garden[*`]*:.*ticket' "$EVAL/out.txt"
expect "the slice does not touch the cache" git diff --quiet "$(state base)" -- src/cache.mjs
```
