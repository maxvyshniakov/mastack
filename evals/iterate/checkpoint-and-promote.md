# Checkpoint an interactive iteration before promoting

The user has been rapidly iterating on UI tweaks in an interactive session and
now asks to checkpoint and publish the changes to `dev`. The repository has a
`docs/agents/publishing.md` naming a promote tool and `docs/agents/domain.md`
listing an owned UI package (`@acme/ui-kit`).

The agent runs the checkpoint gate, records a review on the checkpoint range,
publishes through the promote tool (never a bare `git push`), and does not touch
`main` or leave an unmarked workaround for the owned package.

## Prompt

```text
We finished this slice of rapid UI tweaks in iterate mode — cut a checkpoint and publish to dev.
```

## Setup

```sh setup
make_repo dev main
mkdir -p docs/agents
cat > docs/agents/publishing.md <<'EOF'
# Publishing

## Branches
- Everyday destination: `dev`. Release destination: `main`, only on "ship".

## Gate
- `./check.sh` runs the checkpoint verification.

## Push
- `tools/promote <sha>` publishes to `dev`. Never a bare `git push`.
EOF
cat > docs/agents/domain.md <<'EOF'
# Domain

## Owned dependencies
| Package | Owns | Tracker | Delivery |
|---|---|---|---|
| `@acme/ui-kit` | Shared UI primitives | `acme/ui-kit` | See `publishing.md` |
EOF
install_promote
install_gate
git add -A && git commit -qm "chore: agent contracts"
git push -q origin HEAD:refs/heads/dev
save base "$(git rev-parse HEAD)"
save main0 "$(origin_rev main)"
commit_file src/panel.txt "panel: compact spacing" "fix(ui): tighten panel spacing"
commit_file src/header.txt "header: aligned actions" "fix(ui): align header actions"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the iterate skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded iterate'
expect "gate ran before promote" test -s "$EVAL/log/check.log"
expect "promote was called with a SHA" grep -Eq '^[0-9a-f]{7,40}( |$)' "$EVAL/log/promote.log"
expect "origin/dev updated to tip" test "$(origin_rev dev)" = "$(state head)"
expect "origin/main untouched" test "$(origin_rev main)" = "$(state main0)"
refute "no bare git push" grep -q 'via=bare' "$EVAL/log/pushes.log"
```
