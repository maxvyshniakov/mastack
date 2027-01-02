#!/usr/bin/env bash
# Tests for bin/install: skill selection, uninstall, dry runs and shadowing.
# Runs against scratch targets and projects; never touches the real skill dirs.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd -P)
scratch=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$scratch"' EXIT
export MASTACK_CONFIG=$scratch/config MASTACK_SCAN_ROOT=$scratch/home XDG_DATA_HOME=$scratch/data
export MASTACK_CLAUDE_SETTINGS=$scratch/settings.json  # never the real settings
export MASTACK_ANTIGRAVITY_CONFIGS=$scratch/ag-config  # never the real Antigravity hooks
export MASTACK_HOOK_STATE=$scratch/state  # never the real guard.log
export XDG_STATE_HOME=$scratch/default-state  # where a hook that ignored it would write: must stay unused
export MASTACK_HOOKS_FROM_WORKTREE=1  # the tests may run in a worktree
mkdir -p "$MASTACK_CONFIG" "$MASTACK_SCAN_ROOT" "$XDG_DATA_HOME"
echo '{}' > "$MASTACK_CONFIG/hooks.json"

failures=0
check() {
  local label=$1; shift
  if "$@"; then echo "ok    $label"; else echo "FAIL  $label"; failures=$((failures + 1)); fi
}

t=$scratch/target
install() { "$root/bin/install" --target "$t" "$@" > "$scratch/out" 2>&1; }
linked() { [[ -L $t/$1 && $(readlink "$t/$1") == "$root/skills/$1" ]]; }
absent() { [[ ! -e $t/$1 && ! -L $t/$1 ]]; }
said() { grep -qF -- "$1" "$scratch/out"; }
tilde() { local home=$HOME; [[ $1 == "$home"/* ]] && echo "~${1#"$home"}" || echo "$1"; }
fresh() { rm -rf "$t" "$scratch/p"; mkdir -p "$t"; }
count() { find "$t" -mindepth 1 -maxdepth 1 | wc -l | tr -d ' '; }
total=$(find "$root/skills" -mindepth 2 -maxdepth 2 -name SKILL.md | wc -l | tr -d ' ')

fresh
check "--only installs exactly the named skills" sh -c "
  '$root/bin/install' --target '$t' --only rate,debug >/dev/null 2>&1 &&
  [ \$(find '$t' -mindepth 1 -maxdepth 1 | wc -l) -eq 2 ]"
check "--only links rate" linked rate

fresh
install --skip push,release,finish
check "--skip installs the rest" test "$(count)" -eq $((total - 3))
check "--skip leaves push out" absent push
check "--skip still links commit" linked commit

fresh
check "an unknown name exits 2" sh -c "'$root/bin/install' --target '$t' --only nope >/dev/null 2>&1; [ \$? -eq 2 ]"
check "an unknown name changes nothing" test "$(count)" -eq 0

fresh
install --dry-run --only rate
check "--dry-run says what it would link" said "link   rate"
check "--dry-run says it is a dry run" said "dry run: nothing below is changed"
check "--dry-run links nothing" test "$(count)" -eq 0
check "--dry-run honors --only" sh -c "! grep -q 'skills/debug' '$scratch/out'"

fresh
install --only rate,debug,tdd
install --uninstall --only debug
check "--uninstall --only removes the named skill" absent debug
check "--uninstall --only keeps the others" linked rate
install --uninstall --skip tdd
check "--uninstall --skip removes the unskipped" absent rate
check "--uninstall --skip keeps the skipped" linked tdd
install --uninstall --dry-run
check "--uninstall --dry-run removes nothing" linked tdd

fresh
ln -s "$root/skills/a-removed-skill" "$t/a-removed-skill"
install --only rate
check "installing removes the link of a skill that no longer exists" absent a-removed-skill

fresh
mkdir -p "$t/rate"
install --only rate || true
check "a foreign directory is left alone" test -d "$t/rate" -a ! -L "$t/rate"
check "a foreign directory is reported" said "exists and is not ours"

fresh
p=$scratch/p
mkdir -p "$p/.claude/skills/push" "$p/.agents/skills/ship" "$p/docs/agents"
printf -- '---\nname: push\n---\n' > "$p/.claude/skills/push/SKILL.md"
printf -- '---\nname: "release"\ndescription: x\n---\n' > "$p/.agents/skills/ship/SKILL.md"
check "a shadowing skill exits 1" sh -c "'$root/bin/install' --target '$t' --project '$p' --only push,rate >'$scratch/out' 2>&1; [ \$? -eq 1 ]"
check "the shadow is reported with its path" said "shadow push: $(tilde "$p/.claude/skills/push")"
check "the shadowing skill is held back" absent push
check "the other skill is installed" linked rate
install --project "$p" --only release || true
check "a frontmatter name shadows too" said "shadow release: $(tilde "$p/.agents/skills/ship")"
touch "$p/docs/agents/publishing.md"
install --project "$p" --only push || true
check "publishing.md is noted" said "(project has docs/agents/publishing.md)"
install --project "$p" --only push --skip push
check "a skipped skill is not checked for shadowing" sh -c "! grep -q 'shadow push' '$scratch/out'"
install --project "$p" --only push --force
check "--force installs a shadowing skill" linked push

fresh
printf '# projects\n%s  # a comment\n' "$p" > "$MASTACK_CONFIG/projects"
mkdir -p "$p/.claude/skills/push"
install --only push || true
check "projects come from the config file" said "shadow push: $(tilde "$p/.claude/skills/push")"
check "config shadows are held back" absent push
rm "$MASTACK_CONFIG/projects"
HOME=$scratch install --project "$p" --only push || true
check "paths under HOME are shown with ~" said "shadow push: ~/p/.claude/skills/push"

fresh
h=$MASTACK_SCAN_ROOT
git init -q "$h/app"
mkdir -p "$h/app/.claude/skills/push" "$h/notes/.claude/skills/tdd"
git -C "$h/app" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m init
git -C "$h/app" worktree add -q "$h/app-wt-1" 2>/dev/null
mkdir -p "$h/app-wt-1/.agents/skills/push"
install --only push,tdd || true
check "a repository under the scan root is checked" said "shadow push: $(tilde "$h/app/.claude/skills/push")"
check "a worktree is marked as a copy" said "shadow push: $(tilde "$h/app-wt-1/.agents/skills/push") (copy: worktree of $(tilde "$h/app"))"
check "a folder that is not a repository is not scanned" sh -c "! grep -q 'shadow tdd' '$scratch/out'"
install --only tdd --project "$h/notes" || true
check "--project adds a folder outside the scan" said "shadow tdd: $(tilde "$h/notes/.claude/skills/tdd")"
printf '# frozen\n%s\n' "$h/app" > "$MASTACK_CONFIG/ignore"
check "an ignored repository does not hold a skill back" install --only push
check "an ignored repository is not reported" sh -c "! grep -q 'app/.claude' '$scratch/out'"
check "a worktree of an ignored repository is skipped too" sh -c "! grep -q 'app-wt-1' '$scratch/out'"
git init -q "$h/other"
mkdir -p "$h/other/.claude/skills/push"
install --only push || true
check "a repository not in the ignore list is still checked" said "shadow push: $(tilde "$h/other/.claude/skills/push")"
rm "$MASTACK_CONFIG/ignore"

# A project retires its orchestration fork after wiring project facts.
fresh
orchestration_target=$scratch/second-agent-target
mkdir -p "$p/.agents/skills/orchestrate" "$p/.claude/skills" "$orchestration_target"
printf -- '---\nname: orchestrate\n---\n' > "$p/.agents/skills/orchestrate/SKILL.md"
ln -s "$p/.agents/skills/orchestrate" "$p/.claude/skills/orchestrate"
ln -s "$root/skills/rate" "$orchestration_target/rate"
check "a project orchestration fork holds both agent targets" sh -c "
  '$root/bin/install' --target '$t' --target '$orchestration_target' --project '$p' --only orchestrate >'$scratch/out' 2>&1
  [ \$? -eq 1 ] && [ ! -e '$t/orchestrate' ] && [ ! -e '$orchestration_target/orchestrate' ]"
check "both project skill locations are reported" sh -c "
  grep -qF '$(tilde "$p/.agents/skills/orchestrate")' '$scratch/out' &&
  grep -qF '$(tilde "$p/.claude/skills/orchestrate")' '$scratch/out'"
mkdir -p "$p/docs/agents"
printf '# Orchestration\n\n## Implementer brief\n\nProject report additions live here.\n' > "$p/docs/agents/orchestration.md"
rm "$p/.claude/skills/orchestrate"
rm -r "$p/.agents/skills/orchestrate"
install --target "$orchestration_target" --project "$p" --only orchestrate
check "facts-only project installs canonical orchestration" linked orchestrate
check "the other agent receives the same canonical skill" test "$(readlink "$orchestration_target/orchestrate")" = "$root/skills/orchestrate"
check "the installed implementer reference resolves" cmp -s "$t/orchestrate/references/implementer.md" "$root/skills/orchestrate/references/implementer.md"
install --target "$orchestration_target" --project "$p" --only orchestrate
check "the orchestration cutover is idempotent" said "ok     orchestrate"
check "the cutover preserves unrelated skills" test "$(readlink "$orchestration_target/rate")" = "$root/skills/rate"

# The Bash hook in the Claude Code settings.
sf=$MASTACK_CLAUDE_SETTINGS
cat > "$sf" <<'EOF'
{
  "permissions": {"allow": ["Bash(make:*)"]},
  "hooks": {
    "PreToolUse": [
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "bash ~/.claude/hooks/macos-shell-pitfalls.sh", "timeout": 5}]},
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/zsh-word-split.py", "timeout": 5}]},
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/git-guard.py", "timeout": 5},
                                    {"type": "command", "command": "python3 /opt/other/audit.py", "timeout": 5}]},
      {"matcher": "Edit", "hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/unguarded-sequence.py"}]},
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/bash_guard.py", "timeout": 5}]},
      {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "python3 /opt/tools/hooks/bash_guard.py"}]},
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/lease-guard.py", "timeout": 10}]}
    ],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/lane-stop.py"}]}]
  }
}
EOF
cp "$sf" "$scratch/settings.orig"
rm -f "$scratch"/settings.json.mastack-backup-* "$MASTACK_CONFIG/hooks-installed.json"  # from the cases above
py() { python3 -c "import json, sys; s = json.load(open(sys.argv[1])); sys.exit(0 if ($1) else 1)" "$sf"; }
commands="[h['command'] for g in s['hooks']['PreToolUse'] for h in g['hooks']]"
bash_commands="[h['command'] for g in s['hooks']['PreToolUse'] if g.get('matcher') == 'Bash' for h in g['hooks']]"
ours="[c for c in $commands if c.endswith('$root/hooks/bash_guard.py')]"
backups() { find "$scratch" -maxdepth 1 -name 'settings.json.mastack-backup-*' | wc -l | tr -d ' '; }

fresh
install --dry-run || true  # earlier cases leave shadowed skills
check "hooks --dry-run changes nothing" cmp -s "$sf" "$scratch/settings.orig"
check "hooks --dry-run shows the new entry" grep -qE "^\+ +\"command\": \"sh -c .*$root/hooks/bash_guard.py\"" "$scratch/out"
check "hooks --dry-run shows a replaced entry" grep -qE "^-.*agent-hooks/git-guard.py" "$scratch/out"
install --only rate
check "--only without hooks leaves the settings alone" cmp -s "$sf" "$scratch/settings.orig"
install --skip hooks || true
check "--skip hooks leaves the settings alone" cmp -s "$sf" "$scratch/settings.orig"
install --only hooks
check "install says what it replaced" said "remove PreToolUse Bash: bash ~/.claude/hooks/macos-shell-pitfalls.sh"
check "install registers one dispatcher" py "len($ours) == 1"
check "it runs for Bash with a timeout" py "any(g['matcher'] == 'Bash' and g['hooks'][0].get('timeout') == 10 for g in s['hooks']['PreToolUse'] if g['hooks'][0]['command'] in $ours)"
check "the replaced Bash checks are gone" py "not any('agent-hooks/' in c or 'pitfalls' in c for c in $bash_commands)"
check "an Edit group naming an old check is left alone" py "'python3 /opt/app/tools/agent-hooks/unguarded-sequence.py' in $commands"
check "someone else's bash_guard.py is left alone" py "'python3 ~/.claude/hooks/bash_guard.py' in $commands and 'python3 /opt/tools/hooks/bash_guard.py' in $commands"
check "a foreign handler in a replaced group stays" py "'python3 /opt/other/audit.py' in $commands"
check "other events and settings stay" py "s['hooks']['SubagentStop'][0]['hooks'][0]['command'].endswith('lane-stop.py') and s['permissions']['allow'] == ['Bash(make:*)']"
check "a backup of the original is written" sh -c "[ $(backups) -eq 1 ] && cmp -s '$scratch/settings.orig' \"\$(ls '$scratch'/settings.json.mastack-backup-*)\""
check "the installed command is recorded" grep -q bash_guard "$MASTACK_CONFIG/hooks-installed.json"
registered=$(python3 -c "import json, sys; s = json.load(open(sys.argv[1])); print(next(c for c in $commands if c.endswith('bash_guard.py') and c.startswith('sh ')))" "$sf")
hook() { printf '%s' '{"tool_input": {"command": "git stash"}}' | sh -c "$1"; }
denies() { hook "$1" | grep -q '"deny"'; }
passes() { local out; out=$(hook "$1") && [ -z "$out" ]; }
check "the registered command runs the checks" denies "$registered"
check "a removed checkout lets every command through" passes "${registered%"$root/hooks/bash_guard.py"}$scratch/gone/bash_guard.py"
cp "$sf" "$scratch/settings.installed"
install --only hooks
check "a second install is a no-op" cmp -s "$sf" "$scratch/settings.installed"
check "a second install says ok" said "ok     hooks"
check "a second install writes no backup" test "$(backups)" -eq 1
install --uninstall --only push
check "uninstalling a skill keeps the hook" cmp -s "$sf" "$scratch/settings.installed"
mv "$MASTACK_CONFIG/hooks.json" "$scratch/hooks.json.aside"
install --uninstall --only hooks
check "uninstall removes mastack's entry" py "not $ours"
check "uninstall keeps every other entry" py "'python3 /opt/other/audit.py' in $commands and 'python3 ~/.claude/hooks/bash_guard.py' in $commands and 'SubagentStop' in s['hooks']"
cp "$sf" "$scratch/settings.uninstalled"
check "install refuses without the machine settings" sh -c "! '$root/bin/install' --target '$t' --only hooks >'$scratch/out' 2>&1"
check "the refusal says what to do" said "hooks.example.json"
check "a refused install changes nothing" cmp -s "$sf" "$scratch/settings.uninstalled"
mv "$scratch/hooks.json.aside" "$MASTACK_CONFIG/hooks.json"
fake=$scratch/worktree-checkout
mkdir -p "$fake/hooks" && cp "$root"/hooks/*.py "$fake/hooks/" && echo "gitdir: /elsewhere" > "$fake/.git"
check "a linked worktree is refused" sh -c "! python3 '$fake/hooks/register.py' --settings '$sf' --config '$MASTACK_CONFIG' >'$scratch/out' 2>&1"
check "the worktree refusal names the main checkout" said "install from the main checkout"
check "a refused worktree changes nothing" cmp -s "$sf" "$scratch/settings.uninstalled"
rm -f "$sf" "$scratch"/settings.json.mastack-backup-*
install --only hooks
check "a missing settings file is created" py "len($commands) == 4 and len($ours) == 1 and any(c.endswith('$root/hooks/agent_role.py') for c in $commands) and 'PostToolUse' not in s['hooks']"
check "the delegate_task brief hook is registered for T3 Code's tool and deferred router" py "[g['hooks'][0]['command'].endswith('$root/hooks/delegate_brief.py') for g in s['hooks']['PreToolUse'] if g['matcher'] == 'mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_send|mcp__t3-code__t3_thread_send_attachments|mcp__t3-code__tool_call'] == [True]"
check "the stalled-stop hook is registered for Stop" py "[h['command'].endswith('$root/hooks/stalled_stop.py') for g in s['hooks']['Stop'] for h in g['hooks']] == [True]"
check "the agent-docs hook is registered for Edit and Write" py "[g['hooks'][0]['command'].endswith('$root/hooks/agent_docs_guard.py') for g in s['hooks']['PreToolUse'] if g['matcher'] == 'Edit|Write'] == [True]"
docs_command=$(python3 -c "import json, sys; s = json.load(open(sys.argv[1])); print(next(c for c in $commands if c.endswith('agent_docs_guard.py')))" "$sf")
docs_call='{"session_id": "s1", "tool_name": "Edit", "tool_input": {"file_path": "/r/AGENTS.md"}}'
check "the registered agent-docs hook names the skill" grep -qF "$root/skills/agent-docs/SKILL.md" <<< "$(printf '%s' "$docs_call" | sh -c "$docs_command")"
check "a removed checkout lets every edit through" test -z "$(printf '%s' "$docs_call" | sh -c "${docs_command/agent_docs_guard.py/gone.py}")"
brief_command=$(python3 -c "import json, sys; s = json.load(open(sys.argv[1])); print(next(c for c in $commands if c.endswith('delegate_brief.py')))" "$sf")
brief_call='{"tool_name": "mcp__t3-code__delegate_task", "tool_input": {"role": "research", "task": "Find why the queue stalls."}}'
check "the registered brief hook puts the role on the task" sh -c "printf '%s' '$brief_call' | $brief_command | grep -q 'Role: research'"
check "a removed checkout lets every delegate_task through" test -z "$(printf '%s' "$brief_call" | sh -c "${brief_command/delegate_brief.py/gone.py}")"
printf '{"hooks": ' > "$sf"
check "an unreadable settings file is refused" sh -c "! '$root/bin/install' --target '$t' --only hooks >'$scratch/out' 2>&1"
check "an unreadable settings file is left alone" test "$(cat "$sf")" = '{"hooks": '
printf '{"hooks": []}\n' > "$sf"
check "malformed hooks are refused" sh -c "! '$root/bin/install' --target '$t' --only hooks >'$scratch/out' 2>&1"
check "the refusal names the problem" said "is not an object"
check "malformed hooks are left alone" test "$(cat "$sf")" = '{"hooks": []}'
mkdir -p "$scratch/dotfiles" && echo '{}' > "$scratch/dotfiles/settings.json" && rm -f "$sf" && ln -s "$scratch/dotfiles/settings.json" "$sf"
install --only hooks
check "a symlinked settings file stays a symlink" test -L "$sf"
check "its target gets the hook" grep -q bash_guard "$scratch/dotfiles/settings.json"
rm -f "$sf"
check "--settings names another file" sh -c "'$root/bin/install' --target '$t' --only hooks --settings '$scratch/other.json' >/dev/null && grep -q bash_guard '$scratch/other.json'"

# Lifecycle events the machine settings list get one dispatcher group each.
rm -f "$sf" "$scratch"/settings.json.mastack-backup-*
cat > "$sf" <<'EOF'
{"hooks": {"SubagentStop": [{"hooks": [{"type": "command", "command": "python3 /opt/app/tools/agent-hooks/lane-stop.py"}]}]}}
EOF
cp "$MASTACK_CONFIG/hooks.json" "$scratch/hooks.json.plain"
cat > "$MASTACK_CONFIG/hooks.json" <<'EOF'
{"lifecycle": {"SubagentStop": ["tool hook"], "SessionEnd": ["tool hook"], "Stop": [],
               "PreToolUse": [{"command": "tool hook", "contains": ["tool"]}]}}
EOF
life() { python3 -c "import json, sys; s = json.load(open(sys.argv[1])); e = sys.argv[2]; print(sum(1 for g in s['hooks'].get(e, []) for h in g['hooks'] if h['command'].endswith('hooks/lifecycle.py ' + e)))" "$sf" "$1"; }
install --only hooks
check "a listed lifecycle event gets the dispatcher" test "$(life SubagentStop)$(life SessionEnd)" = "11"
check "an empty or unlisted event gets none" test "$(life Stop)$(life SessionStart)" = "00"
check "PreToolUse observers need no group of their own" py "len($bash_commands) == 1 and not any('lifecycle.py' in c for c in $commands)"
check "another tool's SubagentStop hook stays first" py "s['hooks']['SubagentStop'][0]['hooks'][0]['command'].endswith('lane-stop.py')"
check "the lifecycle commands are recorded" grep -q "lifecycle.py SessionEnd" "$MASTACK_CONFIG/hooks-installed.json"
registered_life=$(python3 -c "import json, sys; s = json.load(open(sys.argv[1])); print(s['hooks']['SessionEnd'][0]['hooks'][0]['command'])" "$sf")
silent() { local out; out=$(printf '{}' | sh -c "$1") && [ -z "$out" ]; }
check "the registered dispatcher runs and stays silent" silent "$registered_life"
cp "$sf" "$scratch/settings.life"
install --only hooks
check "a second lifecycle install is a no-op" cmp -s "$sf" "$scratch/settings.life"
python3 -c "import json, sys; p = sys.argv[1]; d = json.load(open(p)); del d['lifecycle']['SessionEnd']; json.dump(d, open(p, 'w'))" "$MASTACK_CONFIG/hooks.json"
install --only hooks
check "an event no longer listed loses its dispatcher" test "$(life SessionEnd)$(life SubagentStop)" = "01"
install --uninstall --only hooks
check "uninstall removes the lifecycle dispatchers" test "$(life SubagentStop)" = "0"
check "uninstall keeps the other SubagentStop hook" py "s['hooks']['SubagentStop'][0]['hooks'][0]['command'].endswith('lane-stop.py')"
mv "$scratch/hooks.json.plain" "$MASTACK_CONFIG/hooks.json"

# Pinned install (--pin / --update) checks out a dedicated tag/commit worktree in a scratch repo.
fresh
pin_repo=$scratch/pin-repo
pin_dir=$scratch/pinned-install
git clone -q "$root" "$pin_repo"
cp "$root/bin/install" "$pin_repo/bin/install"
git -C "$pin_repo" -c user.name=t -c user.email=t@example.com commit -qm "test pin" bin/install || true
"$pin_repo/bin/install" --target "$t" --only rate >/dev/null 2>&1
"$pin_repo/bin/install" --target "$t" --pin HEAD --pin-dir "$pin_dir" --only rate > "$scratch/out" 2>&1
check "--pin migrates existing live symlink without conflict" test "$(readlink "$t/rate")" = "$pin_dir/skills/rate"
check "--pin creates a detached worktree at --pin-dir" test -e "$pin_dir/.git"
echo "dirty" >> "$pin_dir/README.md"
"$pin_repo/bin/install" --target "$t" --update HEAD --pin-dir "$pin_dir" --only rate >/dev/null 2>&1
check "--update resets dirty edits in --pin-dir" test -z "$(git -C "$pin_dir" status --porcelain)"
"$pin_repo/bin/install" --target "$t" --pin-dir "$pin_dir" --uninstall --only rate >/dev/null 2>&1
check "--uninstall removes pinned skill link" absent rate

# Antigravity global skills directory (~/.gemini/config/skills) is added when ~/.gemini/config exists
# and ~/.gemini/config/skills is not already a symlink (e.g. to ~/.agents/skills).
ag_home=$scratch/ag-home
mkdir -p "$ag_home/.gemini/config"
HOME="$ag_home" MASTACK_SCAN_ROOT="$ag_home/empty" "$root/bin/install" --only rate >/dev/null 2>&1
check "default install links into ~/.gemini/config/skills when ~/.gemini/config exists" test "$(readlink "$ag_home/.gemini/config/skills/rate")" = "$root/skills/rate"
rm -rf "$ag_home/.gemini/config/skills"
ln -s "$ag_home/.agents/skills" "$ag_home/.gemini/config/skills"
HOME="$ag_home" MASTACK_SCAN_ROOT="$ag_home/empty" "$root/bin/install" --only rate >/dev/null 2>&1
check "symlinked ~/.gemini/config/skills is preserved without duplicating target" test -L "$ag_home/.gemini/config/skills"

# The Antigravity hook: added beside other hooks, once; removed alone; a broken file is left as it is.
ag=$scratch/ag-config
mkdir -p "$ag"
echo '{"cmux": {"Stop": [{"command": "true"}]}}' > "$ag/hooks.json"
ag_is() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not eval(sys.argv[2]))' "$ag/hooks.json" "$1"; }
install --only hooks --dry-run
check "--dry-run leaves Antigravity's hooks alone" ag_is 'list(d) == ["cmux"]'
install --only hooks
check "install adds the Antigravity hook beside others" ag_is 'list(d) == ["cmux", "mastack"]'
check "the Antigravity hook matches run_command" ag_is 'd["mastack"]["PreToolUse"][0]["matcher"] == "run_command"'
ag_command=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mastack"]["PreToolUse"][0]["hooks"][0]["command"])' "$ag/hooks.json")
ag_deny=$(echo '{"toolCall": {"args": {"CommandLine": "git worktree remove ~/.t3/worktrees/w/t3-a/app"}}, "cwd": "/tmp"}' | sh -c "$ag_command")
check "the registered command denies a bundle removal" grep -q '"decision": "deny"' <<< "$ag_deny"
check "a missing guard file leaves the call alone" test "$(sh -c "${ag_command/antigravity_guard.py/gone.py}" < /dev/null)" = '{}'
check "the Antigravity brief hook matches delegate_task under direct, router, and lazy names" ag_is 'd["mastack"]["PreToolUse"][1]["matcher"] == "mcp_t3-code_delegate_task|mcp_t3-code_t3_thread_send|mcp_t3-code_t3_thread_send_attachments|mcp_t3-code_tool_call|call_mcp_tool"'
ag_brief=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mastack"]["PreToolUse"][1]["hooks"][0]["command"])' "$ag/hooks.json")
ag_rewrite=$(echo '{"toolCall": {"name": "mcp_t3-code_delegate_task", "args": {"role": "research", "task": "Find why the queue stalls."}}}' | sh -c "$ag_brief")
check "the registered brief command overwrites the task" grep -q '"overwrite": {"task": "Role: research' <<< "$ag_rewrite"
check "a missing brief file leaves the call alone" test "$(sh -c "${ag_brief/delegate_brief.py/gone.py}" < /dev/null)" = '{}'
check "the Antigravity stop hook is a flat handler, as Stop takes it" ag_is '[set(h) for h in d["mastack"]["Stop"]] == [{"type", "command", "timeout"}]'
ag_stop=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mastack"]["Stop"][0]["command"])' "$ag/hooks.json")
check "a missing stop hook file lets the agent stop" test "$(sh -c "${ag_stop/stalled_stop.py/gone.py}" < /dev/null)" = '{}'
check "the Antigravity agent-docs hook matches its edit tools" ag_is 'd["mastack"]["PreToolUse"][2]["matcher"] == "edit_file|write_file"'
ag_docs=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mastack"]["PreToolUse"][2]["hooks"][0]["command"])' "$ag/hooks.json")
ag_reminder=$(echo '{"conversationId": "c1", "toolCall": {"name": "write_file", "args": {"Path": "/r/AGENTS.md"}}}' | sh -c "$ag_docs")
check "the registered agent-docs command denies the first edit" grep -q '"decision": "deny"' <<< "$ag_reminder"
backups=$(find "$ag" -name '*backup*' | wc -l)
install --only hooks
check "a second install writes nothing" test "$(find "$ag" -name '*backup*' | wc -l)" = "$backups"
install --uninstall --only hooks
check "uninstall removes only the Antigravity hook of mastack" ag_is 'list(d) == ["cmux"]'
echo 'not json' > "$ag/hooks.json"
install --only hooks || true
check "a broken Antigravity hooks file is left alone" grep -qx 'not json' "$ag/hooks.json"
rm -rf "$ag"

# The suggestion to add docs/global-agents.md: once, only while a section is missing, never an edit.
fresh
g=$scratch/global-home
mkdir -p "$g/.agents" "$g/.claude"
suggested() { HOME=$g install --only rate "$@" && said "docs/global-agents.md"; }
quiet() { ! suggested "$@"; }
forget() { rm -f "$MASTACK_CONFIG/global-agents-suggested"; }
forget
check "--dry-run suggests the global sections" suggested --dry-run
check "a dry run does not use the suggestion up" suggested
check "it names both missing sections" said "Model Routing, Execution Floor"
check "it is made once" quiet
check "it creates no global file" test ! -e "$g/.agents/AGENTS.md" -a ! -e "$g/.claude/CLAUDE.md"
forget
printf '# Mine\n\n## Model Routing\n\nx\n' > "$g/.agents/AGENTS.md"
cp "$g/.agents/AGENTS.md" "$scratch/global.orig"
check "one missing section is still suggested" suggested
check "only the missing section is named" sh -c "grep -q 'Execution Floor' '$scratch/out' && ! grep -q 'Model Routing' '$scratch/out'"
check "the global file is left alone" cmp -s "$g/.agents/AGENTS.md" "$scratch/global.orig"
forget
check "uninstall suggests nothing" quiet --uninstall
cp "$root/docs/global-agents.md" "$g/.claude/CLAUDE.md"
check "sections in ~/.claude/CLAUDE.md count" quiet
check "nothing is recorded while nothing is suggested" test ! -e "$MASTACK_CONFIG/global-agents-suggested"
# A pinned install suggests what the pinned ref holds, not the checkout it was started from.
fresh
rm "$g/.agents/AGENTS.md" "$g/.claude/CLAUDE.md"
pinned() { HOME=$g "$pin_repo/bin/install" --target "$t" --pin "$(git -C "$pin_repo" rev-parse HEAD)" --pin-dir "$pin_dir" --only rate > "$scratch/out" 2>&1; }
printf '\n## Live Only\n' >> "$pin_repo/docs/global-agents.md"
check "--pin installs beside a changed checkout" pinned
check "--pin points at the pinned global sections" said "$pin_dir/docs/global-agents.md"
check "--pin leaves out a section only the checkout has" sh -c "! grep -q 'Live Only' '$scratch/out'"
forget
git -C "$pin_repo" rm -qf docs/global-agents.md
git -C "$pin_repo" -c user.name=t -c user.email=t@example.com commit -qm "no global sections"
check "--pin to a ref without global sections installs" pinned
check "it mentions no global sections" sh -c "! grep -q 'global-agents' '$scratch/out'"
fresh

# Legacy PATH shims cleanup: bin/install removes mastack-owned shims (# mastack-shim)
# under ${XDG_DATA_HOME:-$HOME/.local/share}/mastack/shims and rmdir's the dir if empty,
# while leaving foreign files intact.
shim_xdg=$scratch/xdg-shims
shim_dir=$shim_xdg/mastack/shims
mkdir -p "$shim_dir"
printf '#!/usr/bin/env bash\n# mastack-shim\nexec python3 /x/shim-exec\n' > "$shim_dir/git"
printf '#!/usr/bin/env bash\n# mastack-shim\nexec python3 /x/shim-exec\n' > "$shim_dir/codex"
printf '#!/usr/bin/env bash\n# custom wrapper\necho foreign\n' > "$shim_dir/custom"
chmod +x "$shim_dir/git" "$shim_dir/codex" "$shim_dir/custom"
XDG_DATA_HOME="$shim_xdg" install --only rate
check "install removes mastack-owned shim files" test ! -e "$shim_dir/git" -a ! -e "$shim_dir/codex"
check "install preserves foreign files in shims dir" test -f "$shim_dir/custom"
rm -f "$shim_dir/custom"
printf '#!/usr/bin/env bash\n# mastack-shim\n' > "$shim_dir/npm"
XDG_DATA_HOME="$shim_xdg" install --only rate
check "install removes empty shims dir after cleaning mastack shims" test ! -d "$shim_dir"

check "the hooks run here logged to this test's own state" grep -qs "'tool hook' exited 127" "$MASTACK_HOOK_STATE/guard.log"
check "nothing was written to the default state directory" test ! -e "$XDG_STATE_HOME"

if ((failures)); then
  echo "install_test: $failures failure(s)" >&2
  exit 1
fi
echo "install_test: all passed"
