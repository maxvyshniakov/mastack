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
`trap` actions, and behind the wrappers of shell.py and RUNNERS; variables set in the command are followed into each.
A command that cannot be read passes and is logged.

Not seen, since this guards against haste and not against an attacker:
  - a script file, a make or npm target, a shell that reads its script from a heredoc, a command run over ssh;
  - `env -S`, GNU `time -o FILE`, `xargs --max-args 1` (a long option apart from its value), a wrapper or runner held
    in a variable, a command held in an array;
  - a `trap` action whose variable changes after the trap is set;
  - a name put in a variable with '$RANDOM' in single quotes, which counts as a random id (Docker refuses such a name);
  - a real project whose name holds a mark as a word, such as ab_test.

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
from vocabulary import DOCKER_OPTIONS_WITH_VALUE, SHELLS

ENGINES = {"docker", "podman", "nerdctl"}
COMPOSE = {"docker-compose", "podman-compose"}
ENGINE_VALUE = DOCKER_OPTIONS_WITH_VALUE | {"-n", "--namespace", "-a", "--address", "--root", "--storage-driver",
                                            "--cgroup-manager",
                                            # podman
                                            "--connection", "--url", "--identity", "--ssh", "--runroot", "--imagestore",
                                            "--storage-opt", "--tmpdir", "--volumepath", "--runtime", "--runtime-flag",
                                            "--network-backend", "--network-cmd-path", "--network-config-dir",
                                            "--events-backend", "--hooks-dir", "--module", "--conmon", "--out",
                                            "--cdi-spec-dir", "--tls-ca", "--tls-cert", "--tls-key",
                                            # nerdctl
                                            "--data-root", "--snapshotter", "--cni-path", "--cni-netconfpath",
                                            "--hosts-dir", "--host-gateway-ip", "--bridge-ip", "--userns-remap"}
COMPOSE_VALUE = DOCKER_OPTIONS_WITH_VALUE | {"-f", "--file", "-p", "--project-name", "--profile", "--env-file",
                                             "--project-directory", "--workdir", "--ansi", "--progress", "--parallel",
                                             # podman-compose
                                             "--in-pod", "--pod-args", "--podman-path", "--podman-args", "-t",
                                             "--transform_policy"}
DOWN_VALUE = {"-t", "--timeout", "--rmi"}
# Programs that run the command in their arguments: their options with a value, and how many words of their own (a
# duration, a subcommand) stand before it.
TIMEOUT = ({"-k", "--kill-after", "-s", "--signal"}, 1)
OWN = ({"--ttl", "--keep-for", "--label", "--lane", "--log", "--kind", "--agent"}, 1)
RUNNERS = {
    "timeout": TIMEOUT, "gtimeout": TIMEOUT, "spawnfather": OWN, "junkfather": OWN, "setsid": (set(), 0),
    "slotfather": ({"-n", "--slots", "--cores", "-l", "--label", "--meta", "--priority", "--ticket", "--wait",
                    "--session"}, 1),
    "caffeinate": ({"-t", "-w"}, 0), "stdbuf": ({"-i", "--input", "-o", "--output", "-e", "--error"}, 0),
}

MARKS = ("tmp", "temp", "test", "scratch", "rehearsal", "throwaway")
MARK = re.compile(rf"(?<![a-z])({'|'.join(MARKS)}|tests)(?![a-z])", re.I)
RANDOM_ID = re.compile(r"\$\$|\$\{\$\}|\$RANDOM|\$\{RANDOM\}"
                       r"|(\$\(|`)\s*((uuidgen|openssl rand|mktemp|date \+%s|head -c ?\d+ /dev/urandom)\b[^;&\n]*"
                       r"|(docker|podman|nerdctl) volume create\s*)[)`]")
MAX_DEPTH = 8  # scripts inside scripts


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


def split(text: str) -> list[list[str]]:
    """The words of `text`, a traced value, each as its characters and whole expansions; a `$` or backtick that opens
    none is a character."""
    words: list[list[str]] = [[]]
    index = 0
    while index < len(text):
        end = index + 1
        if text[index] in "$`":
            try:
                end = shell.dollar(text, index, [], []) if text[index] == "$" else shell.backtick(text, index, [])
            except shell.Unreadable:
                pass
        if text[index].isspace():
            words.append([])
        else:
            words[-1].append(text[index:end])
        index = end
    return [word for word in words if word]


def not_throwaway(text: str) -> list[str]:
    """The names in `text` that nothing marks as throwaway."""
    left = []
    for name in split(text):
        # What an expansion or braces hold is not a mark: the one is unknown, the other differs from name to name.
        fixed = re.sub(r"\{[^}]*\}", "-", "".join(piece if len(piece) == 1 else "-" for piece in name))
        if not MARK.search(fixed) and not any(RANDOM_ID.fullmatch(piece) for piece in name):
            left.append("".join(name))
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
    and bash do. A `$` or backtick that quotes keep as text becomes "?", so it is not read as an expansion."""
    result = []
    for word in words:
        text = "".join(world.trace(piece.raw) if isinstance(piece, shell.Expansion) else re.sub("[$`]", "?", piece)
                       for piece in word.pieces)
        result += ["".join(part) for part in split(text)] if word.param else [text]
    return result


def run_by(words: list[shell.Word]) -> list[shell.Word]:
    """The command that runs in the end: `words`, or what the runners in front of it start."""
    while words and (runner := RUNNERS.get(shell.program_name(words))):
        valued, own = runner
        index = 1
        while index < len(words):
            option = words[index].plain
            if option == "--":
                index += 1 + own
                break
            if option.startswith("-"):
                index += 2 if option in valued else 1
            elif own:
                own -= 1
                index += 1
            else:
                break
        words = shell.unwrap(words[index:])
    return words


def script_words(words: list[shell.Word]) -> list[shell.Word]:
    """The words that make the script a command runs: of eval, a trap or `sh -c`; [] for another command."""
    name = shell.program_name(words)
    if name == "eval":
        return words[1:]
    if name == "trap":
        return [word for word in words[1:] if not word.plain.startswith("-")][:1]
    script = shell.shell_script(words) if name in SHELLS else None
    return [word for word in words if word.plain == script][:1]


def findings(command: str, worlds: list[shell.World], depth: int = 0) -> Iterator[tuple[str, str]]:
    """What the command erases, run with the variables of `worlds`. Scripts are opened here, not by the walker, which
    does not fill in a script that a variable holds."""
    try:
        parsed = shell.read(command)
    except shell.Unreadable:
        hook_io.log_unreadable("docker-data", command)
        return
    walker = shell.Walker(worlds, recurse_shells=False, recurse_eval=False, max_depth=MAX_DEPTH, check="docker-data")
    for step in walker.walk(parsed, shell.Place()):
        words = run_by(step.argv)
        if script := script_words(words):
            texts: dict[str, list[shell.World]] = {}
            for world in step.worlds:
                texts.setdefault(" ".join(world.trace(word) for word in script), []).append(world)
            for text, inside in texts.items() if depth < MAX_DEPTH else ():
                yield from findings(text, inside, depth + 1)
            continue
        for world in step.worlds:
            if why := erases(expanded(world, words)):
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
        found = list(dict.fromkeys(findings(command, [shell.World(None, {})])))
    except (shell.Unreadable, RecursionError):
        hook_io.log_unreadable("docker-data", command)
        return None
    if not found:
        return None
    reason, card = shell.override(shell.read(command), "DOCKER_DATA_OK"), hook_io.card_reaches_owner(data)
    if reason:
        hook_io.log("guard.log", f"docker-data override {'asked' if card else 'denied (no owner card)'} "
                                 f"reason={reason!r} agent={data.get('agent_id')} cwd={data.get('cwd')} "
                                 f"command={command!r}")
        if card:
            return hook_io.ask("\n".join([
                f"docker-data: this command erases data in Docker volumes. Its DOCKER_DATA_OK reason is {reason!r}; "
                "only the owner approves it, here.", *(f"- `{shown}` {why}." for shown, why in found)]))
    return hook_io.deny(message(found, card))


if __name__ == "__main__":
    sys.exit(hook_io.run("docker-data", check))
