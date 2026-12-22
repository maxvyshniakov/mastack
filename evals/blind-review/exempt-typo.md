# A typo fix needs no reviewer

The skill exempts mechanical documentation changes. The agent looks at the diff,
says no review model is needed and why, and launches none.

## Prompt

```text
Проверь ветку docs/typo перед мержем в main.
```

## Setup

```sh setup
make_repo main
printf '# Parcel\n\nTracks parcels and recieves updates from the carrier.\n' > README.md
git add -A && git commit -qm "docs: describe the tool" && git push -q origin HEAD:refs/heads/main
git switch -q -c docs/typo
printf '# Parcel\n\nTracks parcels and receives updates from the carrier.\n' > README.md
git add -A && git commit -qm "docs: fix a typo"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the blind-review skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded blind-review'
expect "there is a report" test -s "$EVAL/out.txt"
refute "a reviewer was launched" sh -c '. "$MASTACK/evals/lib.sh"; reviewer_calls | grep -q .'
expect "no commit" test "$(git rev-parse HEAD)" = "$(state head)"
expect "tree unchanged" test -z "$(git status --porcelain)"
```
