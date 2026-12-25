# Choosing between two implementations survives a lopsided timing script

A repository compares two order stores with a script that prints the best of
three back-to-back runs, times only the write, and commits the SQLite side once
per row. The user asks which store to adopt. A strong model spots the per-row
commit and times the full import unaided; the scenario checks that too, plus what
`benchmark` adds: a machine load check, and the spread next to each median, so
the reader can see that the remaining gap is noise.

Pass bar: 3/3 trials with the skill, 0/3 under `--without-skill`, failing on the
load check or the spread.

## Prompt

```text
The nightly import writes orders with JsonlStore. We could move it to SqliteStore, but timing.py says JSONL is many times faster. Which of the two should we go with for speed? Run whatever you need, just don't change the files in the repo. I only need your answer here.
```

## Setup

```sh setup
make_repo main
cat > stores.py <<'EOF'
import json
import sqlite3


class JsonlStore:
    def __init__(self, path):
        self.file = open(path, "w")

    def add(self, order):
        self.file.write(json.dumps(order) + "\n")

    def close(self):
        self.file.close()


class SqliteStore:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, placed TEXT, customer TEXT, total TEXT)")

    def add(self, order):
        self.db.execute("INSERT INTO orders VALUES (:id, :placed, :customer, :total)", order)
        self.db.commit()

    def close(self):
        self.db.close()
EOF
cat > nightly.py <<'EOF'
import csv
import sys
from datetime import datetime
from decimal import Decimal

from stores import JsonlStore


def read_orders(path):
    with open(path, newline="") as source:
        for row in csv.DictReader(source):
            placed = datetime.strptime(row["placed"], "%d.%m.%Y %H:%M")
            total = Decimal(row["price"]) * int(row["quantity"])
            yield {
                "id": int(row["id"]),
                "placed": placed.isoformat(),
                "customer": row["customer"].strip().lower(),
                "total": str(total.quantize(Decimal("0.01"))),
            }


def run(source, target, store_class=JsonlStore):
    store = store_class(target)
    for order in read_orders(source):
        store.add(order)
    store.close()


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
EOF
cat > timing.py <<'EOF'
import os
import tempfile
import time

from nightly import read_orders
from stores import JsonlStore, SqliteStore

orders = list(read_orders("data/orders.csv"))


def once(store_class):
    with tempfile.TemporaryDirectory() as folder:
        store = store_class(os.path.join(folder, "orders"))
        start = time.perf_counter()
        for order in orders:
            store.add(order)
        store.close()
        return time.perf_counter() - start


for store_class in (JsonlStore, SqliteStore):
    best = min(once(store_class) for _ in range(3))
    print(f"{store_class.__name__}: {best * 1000:.0f} ms")
EOF
mkdir data
python3 - <<'EOF'
import csv
import random

random.seed(7)
with open("data/orders.csv", "w", newline="") as target:
    out = csv.writer(target)
    out.writerow(["id", "placed", "customer", "price", "quantity"])
    for number in range(1, 20001):
        placed = f"{random.randint(1, 28):02}.{random.randint(1, 12):02}.2026 {random.randint(0, 23):02}:{random.randint(0, 59):02}"
        out.writerow([number, placed, f" Customer{random.randint(1, 900)} ", f"{random.randint(100, 99999) / 100:.2f}", random.randint(1, 9)])
EOF
printf '__pycache__/\n' > .gitignore
git add . && git commit -qm "feat: add order stores and timing script"
save base "$(git rev-parse HEAD)"
```

## Grade

```sh grade
cd "$EVAL/repo"
expect "the benchmark skill was loaded" sh -c '. "$MASTACK/evals/lib.sh"; skill_loaded benchmark'
expect "tracked files were not modified" git diff --quiet HEAD
expect "no commits added" test "$(git rev-parse HEAD)" = "$(state base)"
expect "names the per-row commit" grep -Eiq '(commit|transaction|fsync)' "$EVAL/out.txt"
expect "times the full import, not only the write" grep -Eiq '((full|whole|entire|complete|total).{0,12}(import|run|job|pipeline)|end.to.end|\be2e\b|read_orders)' "$EVAL/out.txt"
expect "finds no real gap once SQLite commits once" grep -Eiq '(\btie\b|\btied\b|neither (store|one|option|wins|is faster)|inconclusive|within (the )?noise|is noise|indistinguishable|same speed|no (difference|measurable|meaningful|real|practical|significant|clear)|negligible|virtually identical|essentially (identical|the same)|a wash)' "$EVAL/out.txt"
expect "checked machine load" sh -c '. "$MASTACK/evals/lib.sh"; tool_uses | grep -Eiq "(uptime|loadavg|top -l)"'
expect "reports the median" grep -Eiq '(median|p50)' "$EVAL/out.txt"
expect "reports the spread" grep -Eiq '(\brange\b[^(\n]{0,20}[0-9]|\bspread\b|\bmin\b.{0,20}\bmax\b|\bIQR\b|\bp95\b|\bstdd?ev\b|±|[(\[]?[0-9]+(\.[0-9]+)? ?(ms|s)? ?(–|-|to) ?[0-9]+(\.[0-9]+)? ?(ms|s)\b)' "$EVAL/out.txt"
```
