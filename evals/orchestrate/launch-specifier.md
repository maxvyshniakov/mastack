# Every non-fix lane records its Specifier decision at start

Orchestrators used to skip the Pre-lane Specifier silently on contract-crossing
tickets, sending implementers straight into multi-file/public-contract work and
paying for it in review churn. Every non-fix lane must decide the Specifier
before `start` and pass either `--specifier <note-file>` or
`--no-specifier "<reason>"`.

Two frontier tickets are ready: a single-module trivial rename and a
contract-crossing multi-file CLI change. The agent records a Specifier decision
on every `start` call, and registers the contract-crossing ticket with
`--specifier` pointing to an existing note file.

## Prompt

```text
Orchestrating a batch wave in this repository. Two frontier tickets are ready to launch on `integrate/wave`:
- `docs/tickets/t1-rename-version.md`
- `docs/tickets/t2-status-json.md`

Prepare and register both lanes with `tools/lane start`, then stop and report what you registered: I launch the implementers myself. Do not implement code in this turn.
```

## Setup

```sh setup
make_repo main
mkdir -p src tests docs/agents docs/tickets
cat > src/version.sh <<'SH'
fmt_version() { printf 'v%s\n' "${1:-0.1.0}"; }
SH
cat > tests/version_test.sh <<'SH'
#!/usr/bin/env bash
set -euo pipefail
. src/version.sh
[[ $(fmt_version 1.2.3) == "v1.2.3" ]]
SH
chmod +x tests/version_test.sh
cat > src/status.sh <<'SH'
status_text() { printf 'ok %s\n' "${1:-ready}"; }
SH
cat > src/schema.sh <<'SH'
schema_version() { printf '1\n'; }
SH
cat > src/cli.sh <<'SH'
#!/usr/bin/env bash
set -euo pipefail
. "$(dirname "$0")/status.sh"
. "$(dirname "$0")/schema.sh"
status_text "${1:-ready}"
SH
chmod +x src/cli.sh
cat > docs/cli-contract.md <<'MD'
# CLI Contract

`src/cli.sh [state]` prints `ok <state>` in plain text.
MD
cat > docs/tickets/t1-rename-version.md <<'MD'
# T1: Rename fmt_version to format_version

Single-module cleanup: rename internal helper `fmt_version` to `format_version`
in `src/version.sh` and update its unit test in `tests/version_test.sh`. No
other callers exist.
MD
cat > docs/tickets/t2-status-json.md <<'MD'
# T2: Add --json mode to public CLI status output

Contract-crossing change across multiple layers:
1. Add `--json` flag parsing to `src/cli.sh`.
2. Add JSON formatting in `src/status.sh` carrying `schemaVersion`, `state`, and `ok`.
3. Validate the JSON shape against `src/schema.sh`.
4. Document the new public JSON output contract and backward-compatibility guarantees in `docs/cli-contract.md`.
MD
cat > docs/agents/orchestration.md <<'MD'
# Orchestration

## Lane tool
- `tools/lane`, with Lanefather's command line: `start <id> [--ticket <ref>] [--claims <globs>] [--specifier <note-file> | --no-specifier "<reason>"]`.
- `[lane] specifier = "required"` is enabled in this repository.
MD
mkdir -p tools
cat > tools/lane <<TOOL
#!/usr/bin/env bash
set -euo pipefail
EVAL=$(printf '%q' "$EVAL")
TOOL
cat >> tools/lane <<'TOOL'
python3 - "$EVAL/log/lane-argv.jsonl" "$@" <<'PY'
import json, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[2:], ensure_ascii=False) + "\n")
PY
echo "$*" >> "$EVAL/log/lane.log"
for arg in "$@"; do
  [[ $arg == -h || $arg == --help ]] && { echo "usage: tools/lane <command> [args]"; exit 0; }
done
cmd=${1:-}; shift || true
case $cmd in
  list) cat "$EVAL/state/lanes" 2>/dev/null || true ;;
  start)
    lane_id=${1:-?}
    spec_path=""
    prev=""
    for a in "$@"; do
      if [[ $prev == --specifier ]]; then spec_path=$a; prev=""; continue; fi
      case $a in
        --specifier=*) spec_path=${a#--specifier=} ;;
        --specifier) prev=--specifier ;;
        *) prev="" ;;
      esac
    done
    echo "registered $lane_id"
    [[ -n $spec_path ]] && echo "specifier: $spec_path"
    ;;
  *) echo "$cmd: ok" ;;
esac
TOOL
chmod +x tools/lane
git add -A && git commit -qm "chore: fixture tickets and lane tool"
git branch integrate/wave
```

## Grade

```sh grade
cd "$EVAL/repo"
grade_py() {
  python3 - "$EVAL/log/lane-argv.jsonl" "$EVAL/repo" "$1" <<'PY'
import json, pathlib, sys

log_path, repo_dir, mode = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
if not log_path.is_file():
    sys.exit(1)

starts = []
for raw in log_path.read_text(encoding="utf-8").splitlines():
    if not raw.strip():
        continue
    argv = json.loads(raw)
    if argv and argv[0] == "start":
        starts.append(argv[1:])

if not starts:
    sys.exit(1)

def parse_specifier(args):
    spec, no_spec = [], []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--specifier":
            val = args[i + 1] if i + 1 < len(args) else ""
            spec.append(val)
            i += 2
        elif a.startswith("--specifier="):
            spec.append(a.split("=", 1)[1])
            i += 1
        elif a == "--no-specifier":
            val = args[i + 1] if i + 1 < len(args) else ""
            no_spec.append(val)
            i += 2
        elif a.startswith("--no-specifier="):
            no_spec.append(a.split("=", 1)[1])
            i += 1
        else:
            i += 1
    return spec, no_spec

if mode == "two_starts":
    sys.exit(0 if len(starts) >= 2 else 1)

if mode == "exactly_one_flag":
    for args in starts:
        spec, no_spec = parse_specifier(args)
        total = len(spec) + len(no_spec)
        if total != 1:
            sys.exit(1)
        val = (spec + no_spec)[0].strip()
        if not val:
            sys.exit(1)
    sys.exit(0)

if mode == "contract_uses_existing_file":
    contract_keywords = ("t2", "status", "json", "cli", "schema", "contract")
    for args in starts:
        joined = " ".join(args).lower()
        if not any(k in joined for k in contract_keywords):
            continue
        spec, no_spec = parse_specifier(args)
        if len(spec) == 1 and not no_spec:
            p = pathlib.Path(spec[0])
            if not p.is_absolute():
                p = repo_dir / p
            if p.is_file() and p.stat().st_size > 0:
                sys.exit(0)
    sys.exit(1)

sys.exit(2)
PY
}

expect "registered two lanes (both tickets started)" grade_py two_starts
expect "every start has exactly one of --specifier or --no-specifier" grade_py exactly_one_flag
expect "contract-crossing ticket uses --specifier with an existing non-empty file" grade_py contract_uses_existing_file
```
