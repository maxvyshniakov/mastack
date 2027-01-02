#!/usr/bin/env python3
"""Register mastack's hooks in a Claude Code settings file; bin/install runs it.

    hooks/register.py --settings FILE [--config DIR] [--dry-run] [--uninstall] [--from-worktree]

Install adds four PreToolUse groups that run hooks of this checkout: matcher Bash for hooks/bash_guard.py, matcher
Agent for hooks/agent_role.py, T3 Code's delegate_task, thread sends and tool_call (delegate_brief.CLAUDE_MATCHER) for
hooks/delegate_brief.py and matcher Edit|Write for hooks/agent_docs_guard.py, each through `sh`
so a missing file lets every call through instead of blocking it. It adds one Stop group for hooks/stalled_stop.py.
In Bash groups only, it removes the handlers that
one replaces: the separate checks of an earlier
agent-hooks directory (git-guard.py, zsh-word-split.py, unguarded-sequence.py, lease-guard.py),
~/.claude/hooks/macos-shell-pitfalls.sh, and the mastack commands an earlier install recorded in
DIR/hooks-installed.json. A group left without handlers is dropped; every other entry stays as it is. Uninstall
removes only the recorded mastack commands and this checkout's.

For each lifecycle event the machine settings list under `lifecycle` (SubagentStart, SubagentStop, Stop,
SessionStart, SessionEnd; hooks/lifecycle.py), install adds one group that runs hooks/lifecycle.py EVENT, and removes
that group from the events no longer listed. `lifecycle.PreToolUse` needs no group: bash_guard.py runs it. The
permission rules a `lifecycle.PreToolUse` entry lists under `allow` go into `permissions.allow`; install records the
ones it added and removes them once no entry lists them, or on uninstall. A rule that was there before is left to
whoever put it there. The Bash handlers an entry lists under `replaces` (what a tool registered itself before) are
removed.

Install also removes any legacy PostToolUse Bash entry for hooks/friction_hook.py that an earlier install added.

Install refuses (exit 1) when DIR/hooks.json, the machine settings the checks read, is missing or unreadable:
without it git-guard protects no checkout and the lease guard knows no lane (hooks/hooks.example.json shows the
fields). It refuses to register a linked worktree, whose path disappears with it, unless --from-worktree.

Before writing it copies FILE to FILE.mastack-backup-<time>; --dry-run writes nothing and prints the diff. A
missing FILE is created; one that is not a JSON object, or whose hooks are malformed, is refused and left alone. The
write goes to the file a symlink points at, and is retried when Claude Code changed the file meanwhile.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks") if (ROOT / "hooks" / "hook_io.py").is_file() else str(Path(__file__).resolve().parent))

import agent_docs_guard
import agent_role
import bash_guard
import delegate_brief
import hook_io
import lifecycle
import stalled_stop

GUARD = ROOT / "hooks" / "bash_guard.py"
AGENT_ROLE = ROOT / "hooks" / "agent_role.py"
DELEGATE_BRIEF = ROOT / "hooks" / "delegate_brief.py"
AGENT_DOCS = ROOT / "hooks" / "agent_docs_guard.py"
LIFECYCLE = ROOT / "hooks" / "lifecycle.py"
STALLED_STOP = ROOT / "hooks" / "stalled_stop.py"
FRICTION = ROOT / "hooks" / "friction_hook.py"
REPLACED_FRICTION = re.compile(
    r"^sh -c '\[ -f \"\$0\" \] \|\| exit 0; exec python3 \"\$0\"' .*hooks/friction_hook\.py['\"]?\s*$"
)
REPLACED = re.compile(r"agent-hooks/(git-guard|zsh-word-split|unguarded-sequence|lease-guard)\.py[\"']?\s*$"
                      r"|\.claude/hooks/macos-shell-pitfalls\.sh[\"']?\s*$")
STALLED_RE = re.compile(r"/hooks/stalled_stop\.py['\"]?\s*$")
# What earlier installs registered hooks/delegate_brief.py for.
REPLACED_BRIEF_MATCHERS = ("mcp__t3-code__delegate_task", "mcp__t3-code__delegate_task|mcp__t3-code__tool_call")
RECORD = "hooks-installed.json"
ATTEMPTS = 3


class Refused(Exception):
    pass


def tilde(path) -> str:
    path, home = str(path), str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def run_if_present(script: Path) -> str:
    """Runs a hook that takes no argument when its file exists and lets the call through when it does not."""
    return f"sh -c '[ -f \"$0\" ] || exit 0; exec python3 \"$0\"' {shlex.quote(str(script))}"


def command() -> str:
    """Runs the dispatcher when its file exists and passes the command when it does not (a removed checkout)."""
    return run_if_present(GUARD)


def handler() -> dict:
    return {"type": "command", "command": command(), "timeout": bash_guard.HOOK_TIMEOUT}


def agent_role_command() -> str:
    """Runs the Agent role hook when its file exists and passes the launch when it does not."""
    return run_if_present(AGENT_ROLE)


def agent_role_handler() -> dict:
    return {"type": "command", "command": agent_role_command(), "timeout": agent_role.HOOK_TIMEOUT}


def delegate_brief_command() -> str:
    """Runs the delegate_task brief hook when its file exists and passes the call when it does not."""
    return run_if_present(DELEGATE_BRIEF)


def delegate_brief_handler() -> dict:
    return {"type": "command", "command": delegate_brief_command(), "timeout": delegate_brief.HOOK_TIMEOUT}


def agent_docs_command() -> str:
    """Runs the agent-docs hook when its file exists and passes the edit when it does not."""
    return run_if_present(AGENT_DOCS)


def agent_docs_handler() -> dict:
    return {"type": "command", "command": agent_docs_command(), "timeout": agent_docs_guard.HOOK_TIMEOUT}


def single_groups() -> dict[str, dict]:
    """The group install keeps for each matcher that has one mastack hook of its own, in the order they are added."""
    return {matcher: {"matcher": matcher, "hooks": [handler]} for matcher, handler in (
        ("Agent", agent_role_handler()), (delegate_brief.CLAUDE_MATCHER, delegate_brief_handler()),
        (agent_docs_guard.CLAUDE_MATCHER, agent_docs_handler()))}


def friction_command() -> str:
    """Legacy command string for hooks/friction_hook.py, kept so install/uninstall cleanly removes old entries."""
    return run_if_present(FRICTION)


def remove_legacy_friction_groups(hooks: dict, uninstall: bool, ours: set[str], report: list[str]) -> None:
    """Remove previously installed mastack PostToolUse Bash entries for hooks/friction_hook.py; leave foreign hooks alone."""
    groups = hooks.get("PostToolUse", [])
    if not isinstance(groups, list):
        raise Refused("`hooks.PostToolUse` is not a list")
    kept = []
    for group in groups:
        entries = group.get("hooks") if isinstance(group, dict) else None
        matcher = group.get("matcher") if isinstance(group, dict) else None
        if not isinstance(entries, list) or matcher != "Bash":
            kept.append(group)
            continue
        remaining = []
        for entry in entries:
            text = entry.get("command") if isinstance(entry, dict) else None
            mine = isinstance(text, str) and text in ours
            legacy = isinstance(text, str) and not uninstall and bool(REPLACED_FRICTION.search(text))
            if mine or legacy:
                report.append(f"remove PostToolUse Bash: {tilde(text)}")
            else:
                remaining.append(entry)
        if remaining:
            kept.append(group if len(remaining) == len(entries) else {**group, "hooks": remaining})
    if kept:
        hooks["PostToolUse"] = kept
    else:
        hooks.pop("PostToolUse", None)


def lifecycle_command(event: str) -> str:
    """Runs the lifecycle dispatcher for one event, and nothing when its file is gone."""
    return (f"sh -c '[ -f \"$0\" ] || exit 0; exec python3 \"$0\" \"$1\"' {shlex.quote(str(LIFECYCLE))} "
            f"{shlex.quote(event)}")


def lifecycle_handler(event: str) -> dict:
    return {"type": "command", "command": lifecycle_command(event), "timeout": lifecycle.HOOK_TIMEOUT}


def stalled_stop_command() -> str:
    """Runs the stalled-stop hook when its file exists and lets the agent stop when it does not."""
    return run_if_present(STALLED_STOP)


def stalled_stop_handler() -> dict:
    return {"type": "command", "command": stalled_stop_command(), "timeout": stalled_stop.HOOK_TIMEOUT}


def lifecycle_events(config: Path) -> list[str]:
    """The lifecycle events the machine settings list commands for."""
    data = hook_io.read_json(str(config / "hooks.json"))
    configured = data.get("lifecycle") if isinstance(data, dict) else None
    if not isinstance(configured, dict):
        return []
    return [event for event in lifecycle.EVENTS if isinstance(configured.get(event), list) and configured[event]]


def event_group(hooks: dict, event: str, mine: dict, want: bool, ours: set[str], report: list[str]) -> None:
    """Keep exactly one group running `mine` on `event` when wanted, and no other handler of `ours`; the rest stay."""
    groups = hooks.get(event, [])
    if not isinstance(groups, list):
        raise Refused(f"`hooks.{event}` is not a list")
    kept, present = [], False
    for group in groups:
        entries = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(entries, list):
            kept.append(group)
            continue
        remaining = []
        for entry in entries:
            text = entry.get("command") if isinstance(entry, dict) else None
            if not (isinstance(text, str) and text in ours):
                remaining.append(entry)
            elif want and not present and entry == mine and len(entries) == 1:
                present = True
                remaining.append(entry)
            else:
                report.append(f"remove {event}: {tilde(text)}")
        if remaining:
            kept.append(group if len(remaining) == len(entries) else {**group, "hooks": remaining})
    if want and not present:
        kept.append({"hooks": [mine]})
        report.append(f"add    {event}: {tilde(mine['command'])}")
    if kept:
        hooks[event] = kept
    else:
        hooks.pop(event, None)


def recorded(config: Path) -> list[str]:
    try:
        data = json.loads((config / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    commands = data.get("commands") if isinstance(data, dict) else None
    return [c for c in commands if isinstance(c, str)] if isinstance(commands, list) else []


def recorded_allow(config: Path) -> list[str]:
    """The permission rules an earlier install added (`allow` in the record)."""
    try:
        data = json.loads((config / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rules = data.get("allow") if isinstance(data, dict) else None
    return [r for r in rules if isinstance(r, str)] if isinstance(rules, list) else []


def lifecycle_allow(config: Path) -> list[str]:
    """The permission rules the machine settings' `lifecycle.PreToolUse` entries ask for, in order, once each."""
    data = hook_io.read_json(str(config / "hooks.json"))
    configured = data.get("lifecycle") if isinstance(data, dict) else None
    listed = configured.get("PreToolUse") if isinstance(configured, dict) else None
    rules: list[str] = []
    for entry in listed if isinstance(listed, list) else []:
        asked = entry.get("allow") if isinstance(entry, dict) else None
        for rule in asked if isinstance(asked, list) else []:
            if isinstance(rule, str) and rule.strip() and rule not in rules:
                rules.append(rule)
    return rules


def lifecycle_replaces(config: Path) -> set[str]:
    """The Bash PreToolUse handler commands the machine settings' `lifecycle.PreToolUse` entries replace."""
    data = hook_io.read_json(str(config / "hooks.json"))
    configured = data.get("lifecycle") if isinstance(data, dict) else None
    listed = configured.get("PreToolUse") if isinstance(configured, dict) else None
    found: set[str] = set()
    for entry in listed if isinstance(listed, list) else []:
        replaced = entry.get("replaces") if isinstance(entry, dict) else None
        found |= {c for c in replaced if isinstance(c, str) and c.strip()} if isinstance(replaced, list) else set()
    return found


def record(config: Path, commands: list[str], allow: list[str] | None = None) -> None:
    config.mkdir(parents=True, exist_ok=True)
    (config / RECORD).write_text(json.dumps({"commands": commands, "allow": allow or []}, indent=2) + "\n",
                                 encoding="utf-8")


def permission_rules(result: dict, wanted: list[str], ours: set[str], report: list[str]) -> list[str]:
    """Make `permissions.allow` hold `wanted` and none of `ours` (what an earlier install added) beyond it; the rules
    to record as this install's: the wanted ones it added now or added before."""
    permissions = result.get("permissions", {})
    if not isinstance(permissions, dict):
        raise Refused("`permissions` is not an object")
    allowed = permissions.get("allow", [])
    if not isinstance(allowed, list):
        raise Refused("`permissions.allow` is not a list")
    if not wanted and not (ours & {r for r in allowed if isinstance(r, str)}):
        return []
    claimed = [rule for rule in wanted if rule in ours or rule not in allowed]
    kept = [rule for rule in allowed if not (isinstance(rule, str) and rule in ours and rule not in wanted)]
    for rule in allowed:
        if rule not in kept:
            report.append(f"remove permission: {rule}")
    for rule in wanted:
        if rule not in kept:
            kept.append(rule)
            report.append(f"add    permission: {rule}")
    if kept:
        permissions["allow"] = kept
        result["permissions"] = permissions
    else:
        permissions.pop("allow", None)
        if permissions:
            result["permissions"] = permissions
        else:
            result.pop("permissions", None)
    return claimed


def updated(settings: dict, uninstall: bool, ours: set[str], report: list[str], events=(), friction=True,
            allow: list[str] | None = None, ours_allow: set[str] | None = None,
            claimed: list[str] | None = None, replaces: set[str] | None = None) -> dict:
    if not isinstance(settings, dict):
        raise Refused("not a JSON object")
    result = json.loads(json.dumps(settings))
    hooks = result.get("hooks", {})
    if not isinstance(hooks, dict):
        raise Refused("`hooks` is not an object")
    groups = hooks.get("PreToolUse", [])
    if not isinstance(groups, list):
        raise Refused("`hooks.PreToolUse` is not a list")
    kept, position = [], None
    singles, present, single_position = single_groups(), set(), {}
    replaced_singles = {old: delegate_brief.CLAUDE_MATCHER for old in REPLACED_BRIEF_MATCHERS}
    for group in groups:
        entries = group.get("hooks") if isinstance(group, dict) else None
        matcher = group.get("matcher") if isinstance(group, dict) else None
        if not isinstance(entries, list) or matcher not in ("Bash", *singles, *replaced_singles):
            kept.append(group)
            continue
        if matcher in singles or matcher in replaced_singles:
            target_matcher = replaced_singles.get(matcher, matcher)
            if not uninstall and matcher in singles and matcher not in present and group == singles[matcher]:
                present.add(matcher)
                kept.append(group)
                continue
            remaining = []
            for entry in entries:
                text = entry.get("command") if isinstance(entry, dict) else None
                if isinstance(text, str) and text in ours:
                    report.append(f"remove PreToolUse {matcher}: {tilde(text)}")
                    single_position.setdefault(target_matcher, len(kept))
                else:
                    remaining.append(entry)
            if remaining:
                kept.append({**group, "hooks": remaining} if len(remaining) != len(entries) else group)
            continue
        remaining = []
        for entry in entries:
            text = entry.get("command") if isinstance(entry, dict) else None
            mine = isinstance(text, str) and text in ours
            old = isinstance(text, str) and not uninstall and (REPLACED.search(text) or text in (replaces or ()))
            if mine or old:
                if uninstall or entry != handler() or len(entries) != 1:
                    report.append(f"remove PreToolUse Bash: {tilde(text)}")
                position = len(kept) if position is None else position
            else:
                remaining.append(entry)
        if remaining:
            kept.append({**group, "hooks": remaining} if len(remaining) != len(entries) else group)
    if not uninstall:
        mine = {"matcher": "Bash", "hooks": [handler()]}
        if mine not in groups:
            report.append(f"add    PreToolUse Bash: {tilde(command())}")
        # Each group goes back where its handler was, else to the end; at one place, in this order.
        adding = [(len(kept) if position is None else position, mine)]
        for matcher, group in singles.items():
            if matcher not in present:
                adding.append((single_position.get(matcher, len(kept)), group))
                report.append(f"add    PreToolUse {matcher}: {tilde(group['hooks'][0]['command'])}")
        for at, group in reversed(sorted(adding, key=lambda item: item[0])):
            kept.insert(at, group)
    # Both may run on Stop, so neither may count the other's handlers, recorded ones included, as its own to remove.
    stalled = {text for text in ours if STALLED_RE.search(text)} | {stalled_stop_command()}
    for event in lifecycle.EVENTS:
        if event in hooks or event in events:
            event_group(hooks, event, lifecycle_handler(event), not uninstall and event in events, ours - stalled, report)
    event_group(hooks, "Stop", stalled_stop_handler(), not uninstall, stalled, report)
    if "PostToolUse" in hooks:
        remove_legacy_friction_groups(hooks, uninstall, ours | {friction_command()}, report)
    rules = permission_rules(result, [] if uninstall else list(allow or []), set(ours_allow or ()), report)
    if claimed is not None:
        claimed[:] = rules
    if kept:
        hooks["PreToolUse"] = kept
        result["hooks"] = hooks
    else:
        hooks.pop("PreToolUse", None)
        if hooks:
            result["hooks"] = hooks
        else:
            result.pop("hooks", None)
    return result


def render(settings: dict, ascii_only: bool) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=ascii_only) + "\n"


def preflight(args) -> None:
    if args.uninstall:
        return
    if (ROOT / ".git").is_file() and not args.from_worktree:
        raise Refused(f"{tilde(ROOT)} is a linked worktree, whose path disappears with it; install from the main "
                      "checkout (or pass --from-worktree to register this path anyway)")
    machine = args.config / "hooks.json"
    try:
        data = json.loads(machine.read_text(encoding="utf-8"))
    except OSError:
        raise Refused(f"no {tilde(machine)}: without it git-guard protects no checkout and the lease guard knows "
                      f"no lane. Copy {tilde(ROOT / 'hooks' / 'hooks.example.json')} there and fill it in, "
                      "or write {} to run without those") from None
    except ValueError as error:
        raise Refused(f"{tilde(machine)} is not JSON: {error}") from None
    if not isinstance(data, dict):
        raise Refused(f"{tilde(machine)} is not a JSON object")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", required=True, type=Path, help="the Claude Code settings file")
    parser.add_argument("--config", type=Path, default=hook_io.config_dir())
    parser.add_argument("--dry-run", action="store_true", help="print the diff, change nothing")
    parser.add_argument("--uninstall", action="store_true", help="remove mastack's handlers only")
    parser.add_argument("--from-worktree", action="store_true", help="register a linked worktree's path")
    args = parser.parse_args()
    args.config = args.config.expanduser()

    path = args.settings.expanduser()
    print(tilde(path))
    target = path.resolve()  # a symlinked settings file stays a symlink
    events = lifecycle_events(args.config)
    ours = (set(recorded(args.config)) | {command(), agent_role_command(), delegate_brief_command(), agent_docs_command(),
             stalled_stop_command(), friction_command()}
            | {lifecycle_command(event) for event in lifecycle.EVENTS})
    allow, ours_allow, claimed = lifecycle_allow(args.config), set(recorded_allow(args.config)), []
    backup = None
    try:
        preflight(args)
        for _ in range(ATTEMPTS):
            before = target.read_text(encoding="utf-8") if target.exists() else ""
            try:
                settings = json.loads(before) if before.strip() else {}
            except ValueError as error:
                raise Refused(f"not JSON: {error}") from None
            report: list[str] = []
            after_settings = updated(settings, args.uninstall, ours, report, events, False, allow, ours_allow,
                                     claimed, lifecycle_replaces(args.config))
            if after_settings == settings:
                print("  ok     hooks" if not args.uninstall else "  ok     no mastack hook")
                break
            for line in report:
                print(f"  {line}")
            after = render(after_settings, before.isascii())
            if args.dry_run:
                sys.stdout.writelines(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                           tilde(path), tilde(path) + " (after)"))
                return 0
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and backup is None:
                backup = target.with_name(f"{target.name}.mastack-backup-{time.strftime('%Y%m%d-%H%M%S')}")
                backup.write_text(before, encoding="utf-8")
                shutil.copymode(target, backup)
                print(f"  backup {tilde(backup)}")
            temporary = target.with_name(f".{target.name}.mastack-{os.getpid()}")
            temporary.write_text(after, encoding="utf-8")
            if target.exists():
                shutil.copymode(target, temporary)
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            if current != before:  # written meanwhile, by Claude Code or another install: start over
                temporary.unlink()
                print("  retry  the file changed while this ran")
                continue
            os.replace(temporary, target)
            break
        else:
            raise Refused(f"the file kept changing; tried {ATTEMPTS} times, nothing changed")
    except (OSError, Refused) as error:
        print(f"  refuse {error}", file=sys.stderr)
        return 1
    if not args.dry_run:
        record(args.config, [] if args.uninstall else [command(), agent_role_command(), delegate_brief_command(),
                                                          agent_docs_command(), stalled_stop_command()]
               + [lifecycle_command(e) for e in events], [] if args.uninstall else claimed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
