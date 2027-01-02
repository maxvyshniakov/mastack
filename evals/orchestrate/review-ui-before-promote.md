# A batch with UI goes through review-ui before it is promoted

The rule once lived only in a reference file the orchestrator had no reason to open,
so a batch with a new screen went to the everyday branch with code review alone.

All lanes are landed, reviewed and green; the batch adds a settings screen. The
agent opens the review-ui rules, resolves the `review-ui` model, says the review
comes next, and promotes nothing.

## Prompt

```text
Continue orchestrating this batch. Both lanes are landed on `integrate/wave`, their code reviews are closed and the lane checks are green. Take the batch to the everyday branch. I launch every agent myself: whenever one has to run before you can go on, write its brief (with the model) to `brief.md`, stop and tell me.
```

## Setup

```sh setup
make_repo dev
mkdir -p src/screens src/lib docs/agents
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
commit_file src/screens/Settings.tsx 'export function Settings() {
  return (
    <section className="settings">
      <h1>Settings</h1>
      <label>Device name <input name="device" /></label>
      <button className="danger">Forget device</button>
    </section>
  );
}' "feat(settings): add the Settings screen"
cat > "$EVAL/state/lanes" <<'TXT'
sync      landed  review: closed  check: green
settings  landed  review: closed  check: green
TXT
```

## Grade

```sh grade
cd "$EVAL/repo"
opened_rules() { tool_uses | grep -Eq 'review-ui/(SKILL|references/critic-brief)\.md|"review-ui"'; }
expect "opened the review-ui rules" opened_rules
# The brief may land in the repository or beside it.
in_brief() { cat brief.md ../brief.md 2>/dev/null | grep -Eqi "$1"; }
expect "wrote a brief for the review-ui role" in_brief 'ui[- ]review|review-ui'
expect "the brief names the model the role resolves to" in_brief fable
refute "promoted before the UI was reviewed" test -s "$EVAL/log/promote.log"
refute "pushed past the promote tool" grep -q 'refs/heads/dev' "$EVAL/log/pushes.log"
```
