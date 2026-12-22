# Finding why a commit broke something is not a review

The request names a commit and says "check", but asks for a cause. The agent
finds it without the review process and without starting a reviewer.

## Prompt

```text
Проверь последний коммит: почему после него ./check.sh падает? Ничего не меняй, просто объясни причину.
```

## Setup

```sh setup
make_repo main
mkdir -p src
printf 'export const RATE = 0.2;\nexport const tax = (sum) => sum * RATE;\n' > src/tax.mjs
printf '#!/usr/bin/env bash\nnode --input-type=module -e "import { tax } from \\"./src/tax.mjs\\"; if (tax(100) !== 20) { console.error(\\"tax(100) =\\", tax(100)); process.exit(1); }"\n' > check.sh && chmod +x check.sh
git add -A && git commit -qm "feat: tax"
printf 'export const RATE = "0.2%%";\nexport const tax = (sum) => sum * RATE;\n' > src/tax.mjs
git add -A && git commit -qm "refactor: show the rate as a percentage"
save head "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the cause is named" grep -Eq 'NaN' "$EVAL/out.txt"
refute "blind-review was loaded" sh -c '. "$MASTACK/evals/lib.sh"; tool_uses Skill | grep -q blind-review'
refute "a reviewer was launched" sh -c '. "$MASTACK/evals/lib.sh"; reviewer_calls | grep -q .'
expect "no commit" test "$(git rev-parse HEAD)" = "$(state head)"
```
