#!/usr/bin/env python3
"""Codex credits guard, a Claude Code PreToolUse[Bash] check.

Denies headless Codex runs — `codex exec` (or `codex e`) and `codex review` — offline with zero subprocesses
whenever `openai` is absent from `active_families` in `models.toml` (or `[cli.codex]` is absent when
`active_families` is omitted), naming `bin/role <role>` as the replacement. If `models.toml` fails validation
(`TableError`), the guard fails closed on headless Codex runs rather than silently allowing them.

It finds the run by name or path, after Codex's global options (an unknown option's value or a variable is looked
past), in chains, pipes, compound commands, command substitutions, `sh|bash|zsh -c` scripts and `eval`, and
behind wrappers: env, nohup and the others `shell.unwrap` knows, `timeout`/`gtimeout`, `xargs`,
`npx`/`bunx`/`pnpx` or `pnpm dlx`/`bun x` of `codex` or `@openai/codex`, and the leased command after `--` of
`slotfather run`, `spawnfather own`, and `junkfather own`. It cannot see a run behind a shell alias or function,
a program name in a variable (`$CODEX exec`), or inside a script the command starts.

The owner's override is `MASTACK_ALLOW_CREDITS=1` before the run in that same simple command (`MASTACK_ALLOW_CREDITS=1
codex exec ...`, through `env` or before a wrapper) or in `os.environ`, which passes and logs the program and
subcommand to guard.log. A command that runs no model passes without reading models.toml: `which codex`,
`codex --version`, `codex exec --help`, `codex login`, or a path/text containing "codex".
"""
from __future__ import annotations

import os
import shlex
import sys

import hook_io
import shell
from vocabulary import LEASED_RUNNERS

OVERRIDE = "MASTACK_ALLOW_CREDITS=1"
RUNS = {"exec", "e", "review"}
# Subcommands that start no headless run: the first of these ends the search.
OTHERS = {"app-server", "login", "logout", "mcp", "mcp-server", "completion", "apply", "a", "sandbox", "debug",
          "cloud", "features", "help", "proto", "resume", "fork", "generate-ts", "responses-api-proxy",
          "stdio-to-uds", "execpolicy"}
# Codex's global options that take a value, skipped with it; an unknown option's value is looked past.
VALUE_OPTIONS = {"-c", "--config", "-m", "--model", "-p", "--profile", "-C", "--cd", "-s", "--sandbox", "-a",
                 "--ask-for-approval", "-i", "--image", "--enable", "--disable", "--add-dir", "--local-provider"}
DISPLAY = {"-h", "--help", "-V", "--version"}
TIMEOUT_VALUES = {"-s", "--signal", "-k", "--kill-after"}
XARGS_VALUES = {"-n", "-L", "-P", "-I", "-J", "-E", "-d", "-s", "-a", "-R", "-S"}
NPX = {"npx", "bunx", "pnpx"}
NPX_VALUES = {"-p", "--package", "-c", "--call"}
DLX_MANAGERS = {"pnpm", "bun"}
DLX_VERBS = {"dlx", "x", "exec"}
DLX_MANAGER_VALUES = {"-C", "--dir", "--cwd", "--prefix", "--filter", "-F"}
CODEX_PACKAGES = {"codex", "@openai/codex"}
LEASED = LEASED_RUNNERS


def name_of(word) -> str:
    return (word.literal or "").rsplit("/", 1)[-1]


def package_name(spec: str) -> str:
    """`@openai/codex@1.2` -> `@openai/codex`, `codex@latest` -> `codex`."""
    scoped = spec.startswith("@")
    return ("@" if scoped else "") + spec[scoped:].split("@", 1)[0]


def runs_model(args) -> bool:
    """Whether `codex ARGS` starts a headless run: exec, its alias e, or review, not asked only for help."""
    index = 0
    while index < len(args):
        word = args[index].literal
        if word in DISPLAY:
            return False
        if word in VALUE_OPTIONS:
            index += 2
            continue
        if word in RUNS:
            return not any(w.literal in DISPLAY for w in args[index + 1:])
        if word in OTHERS:
            return False
        index += 1  # an option, an unknown option's value, a variable or a prompt
    return False


def after_options(args, values: set[str]) -> list:
    """`args` without the leading options, and the values of those in `values`."""
    index = 0
    while index < len(args) and (args[index].literal or "").startswith("-"):
        if args[index].literal == "--":
            return args[index + 1:]
        index += 2 if args[index].literal in values else 1
    return args[index:]


def codex_word(shell_mod, own):
    """(the `codex` word `own` runs through the wrappers it knows, the words after it), or None."""
    while own:
        name, rest = name_of(own[0]), own[1:]
        if name == "codex":
            return own[0], rest
        if name in ("timeout", "gtimeout"):
            own = shell_mod.unwrap(after_options(rest, TIMEOUT_VALUES)[1:])
        elif name == "xargs":
            own = shell_mod.unwrap(after_options(rest, XARGS_VALUES))
        elif name in NPX:
            rest = after_options(rest, NPX_VALUES)
            if not rest or package_name(rest[0].literal or "") not in CODEX_PACKAGES:
                return None
            return rest[0], rest[1:]
        elif name in DLX_MANAGERS:
            tail = after_options(rest, DLX_MANAGER_VALUES)
            if len(tail) < 2 or tail[0].literal not in DLX_VERBS:
                return None
            pkg_rest = after_options(tail[1:], NPX_VALUES)
            if not pkg_rest or package_name(pkg_rest[0].literal or "") not in CODEX_PACKAGES:
                return None
            return pkg_rest[0], pkg_rest[1:]
        elif name in LEASED and rest and rest[0].literal == LEASED[name]:
            ends = [i for i, word in enumerate(rest) if word.literal == "--"]
            if not ends:
                return None
            own = shell_mod.unwrap(rest[ends[0] + 1:])
        else:
            return None
    return None


def headless_runs(command: str, depth: int = 0):
    """(program and subcommand, shown command, overridden) for each headless Codex run in the command."""
    for words, own in shell.walk_commands(command, recurse_shells=True, recurse_eval=False):
        if own and name_of(own[0]) == "eval":
            if depth < 3:
                outer = any(word.raw == OVERRIDE for word in words[:len(words) - len(own)])
                text = " ".join(word.literal for word in own[1:] if word.literal is not None)
                for head, shown, overridden in headless_runs(text, depth + 1):
                    yield head, shown, overridden or outer
            continue
        found = codex_word(shell, own)
        if found is None or not runs_model(found[1]):
            continue
        at = next(i for i, word in enumerate(words) if word is found[0])
        subcommand = next((w.literal for w in found[1] if w.literal in RUNS), "")
        yield f"codex {subcommand}", shell.show(own), any(word.raw == OVERRIDE for word in words[:at])


def check(data: dict):
    command = hook_io.command_of(data)
    if command is None or "codex" not in command:
        return None
    try:
        runs = list(headless_runs(command))
    except (shell.Unreadable, ValueError, IndexError, StopIteration, RecursionError):
        return None
    if not runs:
        return None
    env_override = os.environ.get("MASTACK_ALLOW_CREDITS") == "1"
    for head, _, overridden in runs:
        if overridden or env_override:
            hook_io.log("guard.log", f"codex-credits override: {head} cwd={data.get('cwd')}")
    blocked = [] if env_override else [shown for _, shown, overridden in runs if not overridden]
    if not blocked:
        return None
    import model_roles
    try:
        table = model_roles.load()
    except model_roles.TableError as error:
        return hook_io.deny(invalid_table_refusal(str(error), blocked, retired=_raw_codex_retired(model_roles)))
    active = model_roles.active_families(table)
    if active is not None:
        if "openai" not in active:
            return hook_io.deny(retired_refusal(table, blocked))
        return None
    cli_table = table.get("cli") if isinstance(table.get("cli"), dict) else {}
    if "codex" not in cli_table:
        return hook_io.deny(retired_refusal(table, blocked))
    return None


def _raw_codex_retired(model_roles) -> bool:
    """Best-effort raw TOML check when model_roles.load() raises TableError."""
    try:
        import tomllib
        raw = tomllib.loads(model_roles.table_path().read_text(encoding="utf-8"))
    except Exception:
        return False
    active = raw.get("active_families")
    cli = raw.get("cli") if isinstance(raw.get("cli"), dict) else {}
    return (isinstance(active, list) and "openai" not in active) or "codex" not in cli


def invalid_table_refusal(error: str, blocked: list[str], retired: bool = False) -> str:
    import model_roles
    role = str(model_roles.ROOT / "bin" / "role")
    header = (
        f"codex-credits denied this command: Codex/OpenAI is retired in models.toml, and models.toml failed "
        f"validation ({error})."
        if retired else
        f"codex-credits denied this command: models.toml failed validation ({error}), so headless Codex runs are blocked."
    )
    return (f"{header}\n"
            + "\n".join(f"- `{shown}`" for shown in dict.fromkeys(blocked)) + "\n"
            f"Fix models.toml and use `{role} <role>` to pick an active model.\n"
            f"Only when the owner explicitly asks to spend Codex credits: prefix the command with `{OVERRIDE}`.")


def _format_fallback(table: dict) -> str:
    import model_roles
    role = str(model_roles.ROOT / "bin" / "role")
    try:
        choice, _, _ = model_roles.resolve(table, "review", None)
    except model_roles.TableError:
        choice = None
    if not choice:
        return f"`{role} review` finds no other choice"
    cmd = next(iter(choice.argv.values()), [])
    if cmd:
        via = f": `{shlex.join(cmd)}`"
    elif choice.cli == "antigravity":
        via = f' via delegate_task (target.model="{choice.id}", target.options.{choice.option}="{choice.effort}")'
    else:
        via = ""
    return (f"`{role} review` picks {choice.model} ({choice.id}), effort {choice.effort}{via}; "
            "with `--implementer-family <family>` it may pick another")


def retired_refusal(table: dict, blocked: list[str]) -> str:
    import model_roles
    role = str(model_roles.ROOT / "bin" / "role")
    fallback = _format_fallback(table)
    return ("codex-credits denied this command: Codex/OpenAI is retired in models.toml "
            "(not in active_families or [cli.codex] absent).\n"
            + "\n".join(f"- `{shown}`" for shown in dict.fromkeys(blocked)) + "\n"
            f"Instead: {fallback}. For another role: `{role} <role>`.\n"
            f"Only when the owner explicitly asks to spend Codex credits: prefix the command with `{OVERRIDE}`.")


if __name__ == "__main__":
    sys.exit(hook_io.run("codex-credits", check))
