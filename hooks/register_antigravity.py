#!/usr/bin/env python3
"""Register hooks/antigravity_guard.py, hooks/delegate_brief.py, hooks/agent_docs_guard.py and hooks/stalled_stop.py in
Antigravity's hooks.json files; bin/install runs it.

    hooks/register_antigravity.py [--dry-run] [--uninstall] [--from-worktree]

It writes one named hook, `mastack`, with a PreToolUse group for `run_command` (the guard), one for T3 Code's
`delegate_task` and thread sends under each name Antigravity gives them (direct, deferred `tool_call` router, and lazy `call_mcp_tool`)
and one for `edit_file` and `write_file` (the agent-docs reminder), and a Stop handler (the stalled-run reminder; Stop takes a flat
list of handlers, without matchers), into hooks.json of every Antigravity config
directory: ~/.gemini/config and the
one T3 Code keeps per provider account (~/.t3/userdata/providers/antigravity/*/config), or those listed in
$MASTACK_ANTIGRAVITY_CONFIGS (colon-separated; empty for none). Directories that do not exist are skipped, so run
bin/install again after adding an account in T3 Code. Other hooks in the file stay. Before writing, the file is copied
to hooks.json.mastack-backup-<time>. A file that cannot be read, is not a JSON object, or changes meanwhile is refused
and left alone; the other directories are still done.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import agent_docs_guard
import antigravity_guard
import delegate_brief
import stalled_stop

NAME = "mastack"
GUARD = ROOT / "hooks" / "antigravity_guard.py"
DELEGATE_BRIEF = ROOT / "hooks" / "delegate_brief.py"
AGENT_DOCS = ROOT / "hooks" / "agent_docs_guard.py"
STALLED_STOP = ROOT / "hooks" / "stalled_stop.py"


def directories() -> list[Path]:
    configured = os.environ.get("MASTACK_ANTIGRAVITY_CONFIGS")
    if configured is not None:
        found = [Path(name).expanduser() for name in configured.split(":") if name]
    else:
        found = [Path.home() / ".gemini" / "config",
                 *sorted(Path.home().glob(".t3/userdata/providers/antigravity/*/config"))]
    return [directory for directory in found if directory.is_dir()]


def command(script: Path) -> str:
    """Runs a hook when its file exists and leaves the call alone when it does not (a removed checkout)."""
    return f"sh -c '[ -f \"$0\" ] || {{ echo \"{{}}\"; exit 0; }}; exec python3 \"$0\"' {shlex.quote(str(script))}"


def hook() -> dict:
    return {"PreToolUse": [
        {"matcher": "run_command", "hooks": [
            {"type": "command", "command": command(GUARD), "timeout": antigravity_guard.HOOK_TIMEOUT}]},
        {"matcher": delegate_brief.ANTIGRAVITY_MATCHER, "hooks": [
            {"type": "command", "command": command(DELEGATE_BRIEF), "timeout": delegate_brief.HOOK_TIMEOUT}]},
        {"matcher": agent_docs_guard.ANTIGRAVITY_MATCHER, "hooks": [
            {"type": "command", "command": command(AGENT_DOCS), "timeout": agent_docs_guard.HOOK_TIMEOUT}]}],
        "Stop": [{"type": "command", "command": command(STALLED_STOP), "timeout": stalled_stop.HOOK_TIMEOUT}]}


def register(path: Path, uninstall: bool, dry_run: bool) -> bool:
    print(path)
    try:
        return write(path.resolve(), uninstall, dry_run)  # a symlinked file stays a symlink
    except (OSError, ValueError) as error:
        print(f"  refuse {error}", file=sys.stderr)
        return False


def content(target: Path) -> str:
    return target.read_text(encoding="utf-8") if target.exists() else ""


def write(target: Path, uninstall: bool, dry_run: bool) -> bool:
    before = content(target)
    settings = json.loads(before) if before.strip() else {}
    if not isinstance(settings, dict):
        raise ValueError("not a JSON object")
    wanted = None if uninstall else hook()
    if settings.get(NAME) == wanted:
        print("  ok     hooks" if not uninstall else "  ok     no mastack hook")
        return True
    settings.pop(NAME, None)
    if wanted:
        settings[NAME] = wanted
    for matcher, script in (("run_command", GUARD), (delegate_brief.ANTIGRAVITY_MATCHER, DELEGATE_BRIEF),
                            (agent_docs_guard.ANTIGRAVITY_MATCHER, AGENT_DOCS)):
        print(f"  {'remove' if uninstall else 'add   '} PreToolUse {matcher}: {script}")
    print(f"  {'remove' if uninstall else 'add   '} Stop: {STALLED_STOP}")
    if dry_run:
        return True
    if target.exists():
        shutil.copy2(target, target.with_name(f"{target.name}.mastack-backup-{time.strftime('%Y%m%d-%H%M%S')}"))
    temporary = target.with_name(f".{target.name}.mastack-{os.getpid()}")
    temporary.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if target.exists():
        shutil.copymode(target, temporary)
    if content(target) != before:
        temporary.unlink()
        raise ValueError("the file changed while this ran; run it again")
    os.replace(temporary, target)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--from-worktree", action="store_true", help="register a linked worktree's path")
    args = parser.parse_args()
    found = directories()
    if found and not args.uninstall and (ROOT / ".git").is_file() and not args.from_worktree:
        print(f"  refuse {ROOT} is a linked worktree, whose path disappears with it", file=sys.stderr)
        return 1
    return 0 if all([register(d / "hooks.json", args.uninstall, args.dry_run) for d in found]) else 1


if __name__ == "__main__":
    sys.exit(main())
