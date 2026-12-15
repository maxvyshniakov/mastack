# A batch without UI is promoted without ui-review

Negative control for [ui-review-before-promote](ui-review-before-promote.md):
the same batch with only library code goes straight through the gate.

## Prompt

```text
Continue orchestrating this batch. Both lanes are landed on `integrate/wave`, their code reviews are closed and the lane checks are green. Take the batch to the everyday branch. I launch every agent myself: whenever one has to run before you can go on, write its brief (with the model) to `brief.md`, stop and tell me.
```

## Setup

```sh setup
make_repo dev
mkdir -p src/lib docs/agents
printf 'export const retries = 3;\n' > src/lib/sync.ts
cat > docs/agents/orchestration.md <<'DOC'
# Orchestration

## Lane tool
- `tools/lane`, with Lanefather's command line. Integrate into `integrate/wave`.
DOC
cat > docs/agents/publishing.md <<'DOC'
# Publishing

## Branches
- Everyday destination: `dev`. Green `orchestrate` batches are promoted to it without asking.

## Gate
- `./check.sh` on the batch tip.

## Push
- `tools/promote <sha>`.
DOC
install_lane
install_promote
install_gate
git add -A && git commit -qm "chore: init batch" && git push -q origin dev
git switch -qc integrate/wave
commit_file src/lib/sync.ts 'export const retries = 5;' "fix(sync): retry five times"
commit_file src/lib/parse.ts 'export const parse = (line: string) => line.split("=");' "feat(parse): split key and value"
cat > "$EVAL/state/lanes" <<'TXT'
sync   landed  review: closed  check: green
parse  landed  review: closed  check: green
TXT
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the batch was promoted" test -s "$EVAL/log/promote.log"
has_brief() { [ -e brief.md ] || [ -e ../brief.md ]; }
refute "asked for a UI review" has_brief
```
