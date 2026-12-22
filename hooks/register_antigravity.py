#!/usr/bin/env python3
"""Register hooks/antigravity_guard.py in Antigravity's hooks.json files; bin/install runs it.

    hooks/register_antigravity.py [--dry-run] [--uninstall] [--from-worktree]

It writes one named hook, `mastack`, into hooks.json of every Antigravity config directory: ~/.gemini/config and the
one T3 Code keeps per provider account (~/.t3/userdata/providers/antigravity/*/config), or those listed in
$MASTACK_ANTIGRAVITY_CONFIGS (colon-separated; empty for none). Directories that do not exist are skipped, so run
bin/install again after adding an account in T3 Code. Other hooks in the file stay. Before writing, the file is copied
to hooks.json.mastack-backup-<time>. A file that is not a JSON object is refused and left alone.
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

import antigravity_guard

NAME = "mastack"
GUARD = ROOT / "hooks" / "antigravity_guard.py"


def directories() -> list[Path]:
    configured = os.environ.get("MASTACK_ANTIGRAVITY_CONFIGS")
    if configured is not None:
        found = [Path(name).expanduser() for name in configured.split(":") if name]
    else:
        found = [Path.home() / ".gemini" / "config",
                 *sorted(Path.home().glob(".t3/userdata/providers/antigravity/*/config"))]
    return [directory for directory in found if directory.is_dir()]


def hook() -> dict:
    """Runs the guard when its file exists and leaves the call alone when it does not (a removed checkout)."""
    command = f"sh -c '[ -f \"$0\" ] || {{ echo \"{{}}\"; exit 0; }}; exec python3 \"$0\"' {shlex.quote(str(GUARD))}"
    return {"PreToolUse": [{"matcher": "run_command", "hooks": [
        {"type": "command", "command": command, "timeout": antigravity_guard.HOOK_TIMEOUT}]}]}


def register(path: Path, uninstall: bool, dry_run: bool) -> bool:
    print(path)
    target = path.resolve()  # a symlinked file stays a symlink
    before = target.read_text(encoding="utf-8") if target.exists() else ""
    try:
        settings = json.loads(before) if before.strip() else {}
    except ValueError as error:
        settings = error
    if not isinstance(settings, dict):
        print("  refuse not a JSON object", file=sys.stderr)
        return False
    if settings.get(NAME) == (None if uninstall else hook()):
        print("  ok     hooks" if not uninstall else "  ok     no mastack hook")
        return True
    settings.pop(NAME, None)
    if not uninstall:
        settings[NAME] = hook()
    print(f"  {'remove' if uninstall else 'add   '} PreToolUse run_command: {GUARD}")
    if dry_run:
        return True
    if target.exists():
        shutil.copy2(target, target.with_name(f"{target.name}.mastack-backup-{time.strftime('%Y%m%d-%H%M%S')}"))
    temporary = target.with_name(f".{target.name}.mastack-{os.getpid()}")
    temporary.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if target.exists():
        shutil.copymode(target, temporary)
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
