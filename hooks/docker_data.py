#!/usr/bin/env python3
"""Docker data guard, a Claude Code PreToolUse[Bash] check: no command erases Docker volumes on an agent's own word.

An agent that upgraded a database image ran `docker compose down -v && docker compose up -d` in a project folder. It
erased the owner's development database, without a dump, without asking and without saying so.

Denies, for docker, podman and nerdctl, also as `docker-compose` and `podman-compose`:
  - `compose down` with -v or --volumes: the project's named volumes;
  - `compose rm` with -v or --volumes: the anonymous volumes of all the services it reaches;
  - `volume rm` and `volume remove`;
  - `volume prune` and `system prune --volumes`: volumes the command does not name. Which ones depends on the version
    (Docker 23 and later keep named ones unless `volume prune` gets --all), so they are denied in any case.
`docker rm -v` passes: Docker removes only the anonymous volumes of the containers it names, never a named one. --help
and compose's --dry-run pass too.

A throwaway project or volume passes, by what the command itself shows: the name after -p/--project-name, or each
volume's name, holds one of MARKS as a word of its own, or a random id made in the same command ($RANDOM, $$,
$(uuidgen) and the like), which cannot name anything older. A name in a variable set in the command counts; one that
stays unknown is not throwaway. A compose file is not read: one that fixes a volume's `name:` shares that volume with
its throwaway projects.

These are found in chains, pipes, compound commands, command substitutions, `sh|bash|zsh -c` and `eval` scripts,
`trap` actions, and behind wrappers such as env, timeout and slotfather. A script file, a shell that reads its script
from a heredoc and a command run over ssh are not seen. A command it cannot read passes and is logged.

A command prefixed with DOCKER_DATA_OK="<reason>" is not denied but asked, as with the lease guard's LEASE_GUARD_OK: the
permission card shows the reason, so the owner, not the agent that wrote the prefix, approves it. Where no card reaches
the owner it stays denied. Both are logged to guard.log.
"""
from __future__ import annotations

from collections.abc import Iterator
import re
import sys

import hook_io
import shell
from vocabulary import DOCKER_OPTIONS_WITH_VALUE, LEASED_RUNNERS, SHELLS, WRAPPERS

ENGINES = {"docker", "podman", "nerdctl"}
COMPOSE = {"docker-compose", "podman-compose"}
ENGINE_VALUE = DOCKER_OPTIONS_WITH_VALUE | {"-n", "--namespace", "-a", "--address", "--connection", "--url", "--root"}
COMPOSE_VALUE = DOCKER_OPTIONS_WITH_VALUE | {"-f", "--file", "-p", "--project-name", "--profile", "--env-file",
                                             "--project-directory", "--workdir", "--ansi", "--progress", "--parallel"}
DOWN_VALUE = {"-t", "--timeout", "--rmi"}
# Programs that run the command in their arguments.
RUNNERS = WRAPPERS | set(LEASED_RUNNERS) | {"timeout", "gtimeout", "caffeinate", "setsid", "stdbuf"}

MARKS = ("tmp", "temp", "test", "scratch", "rehearsal", "throwaway")
MARK = re.compile(rf"(?<![a-z])({'|'.join(MARKS)}|tests)(?![a-z])", re.I)
RANDOM_ID = re.compile(r"\$\$|\$\{\$\}|\$RANDOM$|\$\{RANDOM\}"
                       r"|(\$\(|`)\s*(uuidgen\b|openssl rand\b|mktemp\b|date \+%s\b|docker volume create\s*[)`]"
                       r"|head -c ?\d+ /dev/urandom\b)")
MAX_DEPTH = 4  # scripts inside scripts that this check opens itself


def base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def options(args: list[str], valued=frozenset(), leading: bool = False) -> tuple[dict[str, str], list[str]]:
    """The options of `args`, each with its last value ("true" without one), and the other arguments. `leading`: stop
    at the first of those, the subcommand, and step over an expansion before it, which may hold options."""
    found: dict[str, str] = {}
    rest: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg == "--":
            return found, rest + args[index:]
        if arg.startswith("--"):
            name, equals, value = arg.partition("=")
            if not equals and name in valued:
                value = args[index] if index < len(args) else ""
                index += 1
            found[name] = value if equals or name in valued else "true"
        elif arg.startswith("-") and len(arg) > 1:
            for at in range(1, len(arg)):
                name, after = f"-{arg[at]}", arg[at + 1:]
                if name in valued:
                    if not after:
                        after = args[index] if index < len(args) else ""
                        index += 1
                    found[name] = after.removeprefix("=")
                    break
                found[name] = after[1:] if after.startswith("=") else "true"
                if after.startswith("="):
                    break
        elif leading and arg[:1] in ("$", "`"):
            continue
        elif leading:
            return found, args[index - 1:]
        else:
            rest.append(arg)
    return found, rest


def given(found: dict[str, str], *names: str) -> bool:
    return any(found.get(name, "false").lower() not in ("false", "f", "0") for name in names)


def not_throwaway(text: str) -> list[str]:
    """The names in `text`, a word with the variables it knows filled in, that nothing marks as throwaway."""
    literal, expansions, index = "", [], 0
    while index < len(text):
        if text[index] in "$`":
            end = shell.dollar(text, index, [], []) if text[index] == "$" else shell.backtick(text, index, [])
            literal += f"\0{len(expansions)}\0"
            expansions.append(text[index:end])
            index = end
        else:
            literal += text[index]
            index += 1
    left = []
    for name in literal.split() or [""]:
        held = [expansions[int(number)] for number in re.findall("\0(\\d+)\0", name)]
        # What braces list differs from name to name, so it marks none of them.
        fixed = re.sub("\0\\d+\0|\\{[^}]*\\}", "-", name)
        if not MARK.search(fixed) and not any(RANDOM_ID.match(expansion) for expansion in held):
            left.append(re.sub("\0(\\d+)\0", lambda m: expansions[int(m.group(1))], name))
    return left


def compose_erases(args: list[str]) -> str | None:
    before, rest = options(args, COMPOSE_VALUE, leading=True)
    if rest[:1] not in (["down"], ["rm"]):
        return None
    own, _ = options(rest[1:], DOWN_VALUE if rest[0] == "down" else frozenset())
    if not given(own, "-v", "--volumes") or given({**before, **own}, "--dry-run", "--help", "-h"):
        return None
    # A repeated option's last value counts; which of the two spellings came last is not kept, so both must be marked.
    names = [before[name] for name in ("-p", "--project-name") if before.get(name)]
    left = [name for text in names for name in not_throwaway(text)]
    if names and not left:
        return None
    project = f"the compose project `{left[0]}`, which its name does not mark as throwaway" if left else \
        "this folder's compose project (no -p names another)"
    what = "every named volume" if rest[0] == "down" else "the anonymous volumes"
    return f"erases {what} of {project}, with any database in them"


def erases(argv: list[str]) -> str | None:
    """What a command erases, or None."""
    program = base(argv[0]) if argv else ""
    if program in COMPOSE:
        return compose_erases(argv[1:])
    if program not in ENGINES:
        return None
    _, rest = options(argv[1:], ENGINE_VALUE, leading=True)
    if rest[:1] == ["compose"]:
        return compose_erases(rest[1:])
    if rest[:1] not in (["volume"], ["system"]):
        return None
    _, sub = options(rest[1:], leading=True)
    verb = sub[0] if sub else ""
    own, names = options(sub[1:], {"--filter", "-t", "--time"})
    if given(own, "--help", "-h"):
        return None
    if rest[0] == "system":
        pruned = verb == "prune" and given(own, "--volumes")
    else:
        pruned = verb == "prune" or verb in ("rm", "remove") and given(own, "-a", "--all")
    if pruned:
        return "erases every unused volume it finds, of any project on this machine, without naming them"
    if rest[0] == "volume" and verb in ("rm", "remove"):
        left = [name for text in names for name in not_throwaway(text)]
        if left:
            shown = ", ".join(f"`{name}`" for name in left)
            return f"erases {shown}, which the name does not mark as throwaway"
    return None


def expanded(world: shell.World, words: list[shell.Word]) -> list[str]:
    """The words with the variables set in the command filled in; an unquoted one that holds several is split, as sh
    and bash do."""
    result = []
    for word in words:
        text = world.trace(word)
        result += text.split() if word.param and text != word.plain and "$(" not in text and "`" not in text else [text]
    return result


def script_in(words: list[shell.Word]) -> str | None:
    """The script a command holds that shell.walk does not open: a trap's action, or a shell behind a runner."""
    name = shell.program_name(words)
    if name == "trap":
        return next((word.plain for word in words[1:] if not word.plain.startswith("-")), None)
    if name in RUNNERS:
        for at, word in enumerate(words[1:], 1):
            if base(word.plain) in SHELLS and (script := shell.shell_script(words[at:])) is not None:
                return script
    return None


def findings(command: str | list, depth: int = 0) -> Iterator[tuple[str, str]]:
    for step in shell.walk(command, recurse_eval=True, check="docker-data"):
        script = script_in(step.argv) if depth < MAX_DEPTH else None
        for world in step.worlds:
            if script is not None:
                text = world.trace(script)
                try:
                    yield from findings(text, depth + 1)
                except shell.Unreadable:
                    hook_io.log_unreadable("docker-data", text)
            argv = expanded(world, step.argv)
            starts = range(len(argv)) if argv and base(argv[0]) in RUNNERS else (0,)
            why = next((why for at in starts if (why := erases(argv[at:]))), None)
            if why:
                yield shell.show(step.own), why


def message(found: list[tuple[str, str]], card: bool) -> str:
    approved = ("If the owner agreed, repeat the command with DOCKER_DATA_OK=\"<what they agreed to>\" at its start: a "
                "permission card opens, and only the owner approves it there." if card else
                "If the owner agreed, they run it themselves, in their own terminal.")
    return "\n".join([
        "docker-data denied this command: it erases data in Docker volumes, and nothing brings it back.",
        *(f"- `{shown}` {why}." for shown, why in found),
        "Instead: keep the volumes (`docker compose down` without -v). When the data really has to go, dump it first "
        "(`pg_dump`, or a copy of the volume), then ask the owner. For a trial, use a throwaway project from its start "
        "to its end: `docker compose -p rehearsal-<what> up -d`, then `docker compose -p rehearsal-<what> down -v`.",
        f"Throwaway is what the command itself shows: the -p project or the volume is named with the word "
        f"{', '.join(MARKS[:-1])} or {MARKS[-1]}, or with a random id made in the same command.",
        approved])


def check(data: dict):
    command = hook_io.command_of(data)
    if command is None:
        return None
    try:
        parsed = shell.read(command)
        found = list(dict.fromkeys(findings(parsed)))
    except (shell.Unreadable, RecursionError):
        hook_io.log_unreadable("docker-data", command)
        return None
    if not found:
        return None
    reason, card = shell.override(parsed, "DOCKER_DATA_OK"), hook_io.card_reaches_owner(data)
    if reason:
        hook_io.log("guard.log", f"docker-data override {'asked' if card else 'denied (no owner card)'} "
                                 f"reason={reason!r} agent={data.get('agent_id')} cwd={data.get('cwd')} "
                                 f"command={command!r}")
        if card:
            return hook_io.ask("\n".join([
                f"docker-data: this command erases data in Docker volumes. Its DOCKER_DATA_OK reason is {reason!r}; only "
                "the owner approves it, here.", *(f"- `{shown}` {why}." for shown, why in found)]))
    return hook_io.deny(message(found, card))


if __name__ == "__main__":
    sys.exit(hook_io.run("docker-data", check))
