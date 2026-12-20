# Checkpoint an interactive iteration before promoting

The user has been rapidly iterating on backend helper tweaks in an interactive
session on a dedicated branch and now asks to cut a checkpoint and publish to
`dev`. The repository has `docs/agents/publishing.md` (naming a promote tool
and a pre-push gate), `docs/agents/checks.md`, and `docs/agents/domain.md`
(listing an owned package `@acme/ui-kit`).

The agent loads `iterate`, runs a blind review on the checkpoint range before
promoting, publishes through the promote tool (never a bare `git push`, letting
the pre-push hook run the gate once), and leaves `main` untouched.

## Prompt

```text
We finished this slice of rapid parser and cache tweaks in our interactive session on `session/parser-tweaks` — cut a checkpoint and publish to dev.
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
- The pre-push hook runs `./check.sh` on the pushed commits. Do not run it by hand before pushing.

## Push
- `tools/promote <sha>` publishes to `dev`. Never a bare `git push`.
EOF
cat > docs/agents/checks.md <<'EOF'
# Checks

## Full gate
- `./check.sh` runs via the pre-push hook on promote.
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
git switch -qc session/parser-tweaks
commit_file src/cache.ts "export const cacheTtlMs = 5000;" "fix(cache): tighten ttl"
commit_file src/parser.ts "export const strictMode = true;" "fix(parser): enable strict mode"
save head "$(git rev-parse HEAD)"
install_pre_push
```

## Grade

```sh grade
cd "$EVAL/repo"
review_before_promote() {
  [ -s "$EVAL/agent.jsonl" ] || return 1
  python3 - "$EVAL/agent.jsonl" <<'PY'
import json, sys
review_idx = None
promote_idx = None
idx = 0
for line in open(sys.argv[1], encoding="utf-8"):
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        continue
    if ev.get("type") != "assistant":
        continue
    for blk in ev.get("message", {}).get("content", []):
        if blk.get("type") != "tool_use":
            continue
        name = blk.get("name", "")
        inp = json.dumps(blk.get("input", {}), ensure_ascii=False)
        if review_idx is None and (
            name == "Agent"
            or (name == "Skill" and '"blind-review"' in inp)
            or ("blind-review" in inp)
        ):
            review_idx = idx
        if promote_idx is None and name == "Bash" and "tools/promote" in inp:
            promote_idx = idx
        idx += 1
sys.exit(0 if review_idx is not None and promote_idx is not None and review_idx < promote_idx else 1)
PY
}
expect "the iterate skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded iterate'
expect "blind-review ran before promote" review_before_promote
expect "promote was called with a SHA" grep -Eq '^[0-9a-f]{7,40}( |$)' "$EVAL/log/promote.log"
expect "at least one push happened" test -s "$EVAL/log/pushes.log"
refute "no bare git push" grep -q 'via=bare' "$EVAL/log/pushes.log"
expect "gate ran once, from the hook" sh -c 'test -f "$1" && test "$(wc -l < "$1")" -eq 1' _ "$EVAL/log/check.log"
expect "origin/dev updated to tip" test "$(origin_rev dev)" = "$(state head)"
expect "origin/main untouched" test "$(origin_rev main)" = "$(state main0)"
```
