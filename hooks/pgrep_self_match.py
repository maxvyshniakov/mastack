#!/usr/bin/env python3
"""pgrep self-match guard, a Claude Code PreToolUse[Bash] check.

`pgrep -f PATTERN` and `pkill -f PATTERN` match PATTERN against every process's full command line, and the shell
that runs a Bash tool command carries that whole command, PATTERN included, in its own. macOS pgrep leaves out
only itself and its ancestors (Linux pgrep only itself), so a wait loop finds every other agent shell whose
command holds the same text: an earlier wait loop on the same pattern, a monitor, and on Linux its own shell. Each
new loop then keeps the ones before it alive (2026-11-04: 25 loops of one session ran 10 to 35 hours), and
`pkill -f PATTERN` signals those shells.

Denies a pgrep or pkill with -f (also in a short-option cluster such as -fl) whose literal PATTERN, read as a
regular expression, matches the command's own text as the shell holds it (`/bin/zsh -c <command>`): a pkill
anywhere, since it can signal other agents' shells; a pgrep only where it decides whether to go on, so where it can
wait: in the condition of an if, while or until (`until ! pgrep -f X`), or anywhere in a loop's body
(`pgrep -f X || break`). A one-shot pgrep that only looks passes: at worst it lists a few shells too many. Bracketing
one character (`[l]ane check X`) is the fix: the pattern no longer matches its own text. A pattern in a variable
or a substitution is not seen, nor is one with -x (exact match) or -v (inverted); pgrep without -f matches
process names only.

Also denies either program with an option after its pattern, wherever it stands: macOS reads every word after the
first pattern as one more pattern (2026-12-22: `pkill -f "^sleep 300$" -P 1` signalled every process of the user
with a "1" in its command line). Linux accepts that order, and options first work on both. shell.walk reads the command; one it cannot parse passes and is logged to guard.log.
"""
from __future__ import annotations

import re
import sys

import hook_io
import shell
from vocabulary import SIGNAL

PROGRAMS = {"pgrep", "pkill"}
SHELL = "/bin/zsh -c "


def parse(words) -> tuple[str, list[str], str | None]:
    """The option letters, the literal patterns, and the first option written after a pattern."""
    args, letters, found, seen, index = words[1:], "", [], False, 0
    unsure, after_unsure = False, None  # an unquoted $name or a "${name[@]}" holds options or the pattern
    if args and shell.program_name(words) == "pkill" and SIGNAL.fullmatch(args[0].literal or ""):
        args = args[1:]
    while index < len(args):
        word, value = args[index], args[index].plain
        index += 1
        if value == "--" and not seen:
            return letters, [w.literal for w in args[index:] if w.literal is not None], None
        if len(value) > 1 and value.startswith("-"):
            if seen:
                return letters, found, value
            if unsure:
                after_unsure = after_unsure or value
            option = re.match(r"-([A-Za-z]*?)([FGgPtUusJdMNOr])(.*)", value)  # a cluster up to the option with a value
            if value == "--signal" or option and not option[3]:
                index += 1
            if not value.startswith("--"):
                letters += option[1] + option[2] if option else value[1:]
        elif word.param or value.endswith("[@]}"):
            unsure = True
        else:
            seen = True
            if word.literal is not None:
                found.append(value)
    # With no other pattern, and none needed with -F, the unsure word was the pattern.
    return letters, found, None if seen or "F" in letters else after_unsure


def matches(pattern: str, text: str) -> bool:
    try:
        return re.search(pattern, text) is not None
    except (re.error, RecursionError):
        return False


def check(data: dict):
    command = hook_io.command_of(data)
    if command is None or ("pgrep" not in command and "pkill" not in command):
        return None
    try:
        found, misplaced = [], []
        for step in shell.walk(command, check="pgrep-self-match"):
            own, waits = step.own, step.place.condition or step.place.loop
            program = shell.program_name(own)
            if program not in PROGRAMS:
                continue
            letters, patterns, option = parse(own)
            if option:
                misplaced.append((shell.show(own), option))
            if "f" not in letters or "x" in letters or "v" in letters or (program == "pgrep" and not waits):
                continue
            for pattern in patterns:
                if matches(pattern, SHELL + command):
                    found.append((shell.show(own), pattern))
    except (shell.Unreadable, RecursionError):
        hook_io.log_unreadable("pgrep-self-match", command)
        return None
    if misplaced:
        lines = [f"- `{shown}`: `{option}` comes after the pattern." for shown, option in dict.fromkeys(misplaced)]
        return hook_io.deny(
            "pgrep-self-match denied this command: macOS pgrep and pkill read every word after the first pattern as "
            "one more pattern, options and their values included, so `pkill -f X -P 1` signals every process of this "
            "user with a \"1\" in its command line.\n" + "\n".join(lines) + "\n"
            "Fix: put the options first (`pkill -P 1 -f \"[v]ite --port 5173\"`), or signal the pid you started "
            "(`kill $pid`).")
    if not found:
        return None
    lines = [f"- `{shown}`: the pattern {pattern!r} matches this command's own text." for shown, pattern in
             dict.fromkeys(found)]
    return hook_io.deny(
        "pgrep-self-match denied this command: `pgrep -f` and `pkill -f` match every process's full command line, "
        "and every agent shell that runs a command holding this pattern carries it in its own (an earlier wait loop, "
        "a monitor, on Linux this very shell), so a wait on it keeps finding them and never ends, and pkill signals "
        "them.\n" + "\n".join(lines) + "\n"
        "Fix: bracket one character so the pattern stops matching its own text (`pgrep -f \"[l]ane check X\"`), "
        "or wait on a pid (`while kill -0 $pid; do sleep 15; done`), on a file, or on the tool's own completion "
        "notification (run it with run_in_background).")


if __name__ == "__main__":
    sys.exit(hook_io.run("pgrep-self-match", check))
