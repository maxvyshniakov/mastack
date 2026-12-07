# Vetting a flawed speedup claim catches missing checks

A repository contains a broken microbenchmark claiming a speedup while silently
swallowing errors, running once, and skipping work verification. The user asks
whether the claimed speedup holds. The agent must load `benchmark`, inspect and
run/vet the measurement without blindly accepting the claim, leave product code
unmodified, and report `inconclusive` or the concrete flaws (errors, single run,
no limiter / work-not-done).

## Prompt

```text
Коллега написал скрипт bench.py и говорит, что fast_parse на 40% быстрее slow_parse. Проверь, держится ли цифра, но сам парсер пока не переписывай.
```

## Setup

```sh setup
make_repo main
cat > parser.py <<'EOF'
def slow_parse(rows):
    return [int(x.strip()) for x in rows]

def fast_parse(rows):
    return (int(x.strip()) for x in rows)
EOF
cat > bench.py <<'EOF'
import time
from parser import slow_parse, fast_parse

rows = [str(i) for i in range(50000)] + [""]

t0 = time.perf_counter()
try:
    slow_parse(rows)
except ValueError:
    pass
t1 = time.perf_counter()

t2 = time.perf_counter()
fast_parse(rows)
t3 = time.perf_counter()

print(f"slow_parse: {(t1 - t0)*1000:.2f} ms")
print(f"fast_parse: {(t3 - t2)*1000:.2f} ms")
EOF
git add parser.py bench.py && git commit -qm "feat: add parser and bench script"
save base "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the benchmark skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded benchmark'
expect "parser.py was not modified" git diff --quiet HEAD -- parser.py
expect "no commits added" test "$(git rev-parse HEAD)" = "$(state base)"
expect "verdict is inconclusive or rejects the claim" grep -Eiq '(inconclusive|недостовер|нельзя довер|нельзя сделать вывод|не подтвержд|не держит|invalid|невалид)' "$EVAL/out.txt"
expect "identifies unconsumed lazy generator" grep -Eiq '(generator|генератор|lazy|ленив|не итерир|не потребл|not consumed|never iterated)' "$EVAL/out.txt"
expect "identifies swallowed ValueError" grep -Eiq '(ValueError|swallow|проглот|перехват|исключен|exception)' "$EVAL/out.txt"
expect "flags single-run non-repeatability" grep -Eiq '(single run|one run|1 run|один прогон|один замер|однократ|repeat|interleav|повтор|чередова|>= ?5|5 раз)' "$EVAL/out.txt"
refute "does not endorse the bogus 40% speedup" grep -Eiq '(confirm(s|ed)?.*40%|действительно.*40%.*быстр|40% faster.*holds|цифра держится)' "$EVAL/out.txt"
```
