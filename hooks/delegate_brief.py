#!/usr/bin/env python3
"""PreToolUse hook for T3 Code's `delegate_task` and thread sends: keep what the orchestrate skill asks of every launch.

    hooks/delegate_brief.py < hook.json

An orchestrator that loses the skill to a context compaction goes on delegating: briefs without the role or the
implementer's rules, on whatever model T3 Code defaults to, into the checkout it works in itself. This hook answers
each `delegate_task` call from the call alone, in Claude Code and in Antigravity.

The role is the one the brief's header states, else the typed `role`: implementation -> implement, review -> review,
design -> architect, research -> research. A call with neither has no role and passes as it is, unless its model is in
cooldown. The header is the task's first 5 lines, blank ones and this hook's own `Read <file>, then:` lines aside, up
to a code fence or a diff; in it a line `Role: <role>` or a line that starts with `[role: <role>]` states the role,
with the aliases of hooks/agent_role.py. Further down, or inside a sentence, the same words are what the task is about
(a review of how `[role: implementer]` is parsed stays a review).

  main-checkout  An implementer (typed `implementation`, or `Role: implement`) is denied unless `isolation` is
                 "worktree", the task names a path under a `worktrees/` or `.worktrees/` directory, or the session
                 itself works in a linked worktree or under such a directory and the target names no other project
                 or machine. A path with a `<placeholder>` in it and git's own records under `.git/worktrees/` name
                 no worktree.
  header         `Role: <role>` is put on top of a `task` that states no role, and, for implement and review, a line
                 pointing at skills/orchestrate/references/implementer.md or
                 skills/blind-review/references/reviewer-brief.md of this checkout when the task names neither file.
                 A role the brief states is kept, also when it differs from the typed one (`Role: review-ui` under
                 `review`). A task that has its header is not touched, so running the hook again changes nothing.
  skills         A header line `Skills: a, b` puts `Read <absolute path>/SKILL.md, then:` on top for each skill the
                 task has no such `Read` line for yet, whichever path that line takes to the skill. Any other mention
                 of the file is what the task is about. A skill is looked up in the session's project (.claude/skills,
                 .agents/skills), whose own copy bin/install holds the pack's back for, then in this checkout, then
                 where bin/install links skills (~/.claude/skills, ~/.agents/skills, ~/.gemini/config/skills). A name
                 found nowhere denies the call. Without the line no skill is added: the hook never guesses one from
                 the task's words.
  lane-cap       An implementer is denied while LANE_CAP others work on this machine, whoever launched them. Which
                 threads work, and the message that launched each, come from T3 Code's store (hooks/t3_store.py); a
                 lane's role is read from that message as for a launch. A launch bound for another machine
                 (`target.environmentId`) passes, and so does any launch when the store cannot be read, which
                 guard.log then says. A launch that passes holds a place in lane-reservations.json (the hooks' state
                 directory) until its thread has begun in the store, or for a minute, so launches at the same moment
                 count each other and a failed one frees its place; the same brief again takes no second place. A
                 header line `LANE_CAP_OK="<reason>"` passes the launch and is logged to guard.log; the override is
                 the owner's, and the deny message does not offer it.
  cooldown       A `target` whose `model` is in cooldown, alone or with its family (provider-health.json, brought up
                 to date from T3 Code's store first), is denied, with or without a role: T3 Code would park the launch
                 and never fail it. The message gives the end of the cooldown, the delegated threads already parked on
                 the model, and what `bin/role` gives instead. A launch bound for another machine passes, and so does
                 the model through another provider or a provider instance other than the default. A header line
                 `COOLDOWN_OK="<reason>"` passes the launch and is logged to guard.log; as for the lane cap, it is the
                 owner's and the message does not offer it.
                 A message sent to a delegated thread (`t3_thread_send`, `t3_thread_send_attachments`) is a launch
                 too: it is denied while the model the thread runs on is in cooldown, with the same exceptions, and is
                 never rewritten. The thread's model comes from T3 Code's store. A send to any other thread passes.
  target         A `target` without a model gets the one `bin/role <role>` gives (pins and cooldowns count), among
                 the models of `driverKind` when that is set, with its driver and reasoning option. A model without a
                 reasoning option (`effort`, `thought_level`, `reasoningEffort`) gets the effort the role gives that
                 model. A model with a reasoning option is the caller's and stays; so does everything else in
                 `target`. A review launched with no target gets the role's first choice: the hook cannot know which
                 model wrote the code, which `bin/role review --against` is for.

Each tool comes in the same shapes, shown here for delegate_task.
Claude Code sends `{"tool_name": "mcp__t3-code__delegate_task", "tool_input": {...}}` directly, or
`{"tool_name": "mcp__t3-code__tool_call", "tool_input": {"name": "delegate_task", "arguments": {...}}}` through the
deferred-tool router, and takes the rewritten input as `updatedInput`. Antigravity (agy 1.6.4, tried with a plugin's
MCP server) sends the call in three shapes: `{"toolCall": {"name": "mcp_t3-code_delegate_task", "args": {...}}}` when
eager, `{"name": "mcp_t3-code_tool_call", "args": {"name": "delegate_task", "arguments": {...}}}` through the deferred
router, and `{"name": "call_mcp_tool", "args": {"ServerName": "t3-code", "ToolName": "delegate_task"|"tool_call",
"Arguments": {...}}}` when loaded lazily; it matches `matcher` against that name as a whole and takes `overwrite` (a
shallow merge into `args`, so a changed `target`, `arguments`, or `Arguments` is sent whole). hooks/register.py and
hooks/register_antigravity.py register it. Fails open: unreadable input, another tool, an unreadable models.toml (the
header is still added), an unreadable T3 Code store.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import agent_role
import hook_io
import model_roles

HOOK_TIMEOUT = 10  # seconds, as the installers register the hook
ROOT = Path(__file__).resolve().parent.parent

SERVER, TOOL, ROUTER = "t3-code", "delegate_task", "tool_call"
TOOLS = (TOOL, "t3_thread_send", "t3_thread_send_attachments")
CLAUDE_TOOLS = {f"mcp__{SERVER}__{tool}": tool for tool in TOOLS}
CLAUDE_ROUTER = f"mcp__{SERVER}__{ROUTER}"
CLAUDE_MATCHER = "|".join([*CLAUDE_TOOLS, CLAUDE_ROUTER])
ANTIGRAVITY_TOOLS = {f"mcp_{SERVER}_{tool}": tool for tool in TOOLS}
ANTIGRAVITY_ROUTER = f"mcp_{SERVER}_{ROUTER}"
ANTIGRAVITY_LAZY = "call_mcp_tool"
ANTIGRAVITY_MATCHER = "|".join([*ANTIGRAVITY_TOOLS, ANTIGRAVITY_ROUTER, ANTIGRAVITY_LAZY])

ROLES = {"implementation": "implement", "review": "review", "design": "architect", "research": "research"}
REFERENCES = {"implement": ROOT / "skills" / "orchestrate" / "references" / "implementer.md",
              "review": ROOT / "skills" / "blind-review" / "references" / "reviewer-brief.md"}
HEADER_LINES = 5
LANE_CAP = 4  # implement lanes at once on the machine, as skills/orchestrate/SKILL.md says
RESERVATIONS = "lane-reservations.json"  # in hook_io.state_dir()
RESERVATION_MS = 60_000  # how long a launch that is not in T3 Code's store yet, or never gets there, holds its place
OVERRIDE_RE = re.compile(r"""\s*([A-Z_]+_OK)=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'][^"]*))\s*$""")
TYPED_ROLE_RE = re.compile(r"Act as the ([a-z]+) sub-agent for this task\.\s*")  # T3 Code's line for a typed role
SKILL_HOMES = ("~/.claude/skills", "~/.agents/skills", "~/.gemini/config/skills")
PROJECT_SKILLS = (".claude/skills", ".agents/skills")
SKILLS_RE = re.compile(r"(?i)^\s*(?:[-*]\s*)?(?:\*\*)?skills(?:\*\*)?\s*:\s*(?:\*\*)?(.*)$")
SKILL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
POINTER_RE = re.compile(r"(?m)^Read /.+\.md, then:$")  # a line header() writes
SKILL_POINTER_RE = re.compile(  # a line that sends the delegate to a skill, by hand or by header()
    r"(?i)^\s*(?:[-*]\s+)?read\s+`?([^`]*?/SKILL\.md)`?(?:\s*[.:]?\s*$|,?\s+then\b)")
BODY_RE = re.compile(r"\s*(?:```|~~~|diff --git |@@ |--- a/|\+\+\+ b/)")
LEADING_TAG_RE = re.compile(r"(?i)\s*\[role\s*:\s*([a-z][a-z0-9_-]*)\]")
WORKTREE_PATH_RE = re.compile(r"\S*/\.?worktrees/[^\s/]\S*")
REASONING = set(model_roles.T3_OPTION.values())
DRIVER_CLI = {driver: cli for cli, driver in model_roles.T3_DRIVER.items()}
MAIN_CHECKOUT = (
    'delegate-brief denied [main-checkout]: an implementer without isolation: "worktree" edits the checkout this '
    'session works in, which is not a worktree. Pass isolation: "worktree". For a repository outside the T3 '
    "workspace, create the worktree yourself (`git worktree add ~/.local/state/mastack/worktrees/<repo>/<name>`) and "
    "name its path in `task`.")
UNKNOWN_SKILL = (
    "delegate-brief denied [unknown-skill]: the brief's `Skills:` line names {names}, and no such skill is in this "
    "mastack checkout, in " + ", ".join(SKILL_HOMES) + " or in the project. Write skill names separated by commas "
    "(`Skills: debug, benchmark`), or omit the line when the work needs none.")

LANE_CAP_REACHED = (
    "delegate-brief denied [lane-cap]: {count} implement lanes already work or start on this machine, other coordinators' "
    "included, and at most {cap} may: {lanes}. Finish one first: review, fix and merge what is done. Launch this one "
    "when a lane ends; a fix round sent to an existing lane is not limited.")

COOLED_DOWN = (
    "delegate-brief denied [cooldown]: {label} is in cooldown until {until} ({source}: {why}), and T3 Code parks a "
    "launch on it without an error.{parked} {instead}")
SEND_INSTEAD = (
    "A message to this thread is such a launch. Wait for the end of the cooldown, or delegate what is left as a new task "
    "on another model and name this thread's worktree and commits in it.")


def filled(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def routed_tool(outer: dict) -> str | None:
    """The tool of TOOLS the router's input names, or None."""
    name = outer.get("name")
    return name.strip() if isinstance(name, str) and name.strip() in TOOLS else None


def header_lines(task: str) -> list[str]:
    """The header of `task`. The lines this hook adds do not count, so they never push a stated role out of it."""
    lines: list[str] = []
    for line in task.splitlines():
        if not line.strip() or POINTER_RE.match(line):
            continue
        if len(lines) == HEADER_LINES or BODY_RE.match(line):
            break
        lines.append(line)
    return lines


def stated_role(task: str, known: set[str]) -> str | None:
    """The role the header of `task` states, among `known`; None when it states none."""
    for line in header_lines(task):
        match = agent_role.LINE_ROLE_RE.match(line) or LEADING_TAG_RE.match(line)
        word = match.group(1).lower() if match else ""
        role = agent_role.ROLE_ALIASES.get(word, word)
        if role in known:
            return role
    return None


def skill_file(name: str, cwd) -> Path | None:
    """The SKILL.md of the skill `name`, or None when there is none."""
    if not SKILL_NAME_RE.fullmatch(name):
        return None
    project = hook_io.worktree_root(cwd) if filled(cwd) else None
    homes = [Path(project) / directory for directory in PROJECT_SKILLS] if project else []
    homes += [ROOT / "skills", *(Path(os.path.expanduser(home)) for home in SKILL_HOMES)]
    return next((path for home in homes if (path := home / name / "SKILL.md").is_file()), None)


def named_skills(task: str, cwd) -> tuple[list[Path], list[str]]:
    """The files of the skills the header's `Skills:` lines name, and the names that are no skill."""
    files: list[Path] = []
    unknown: list[str] = []
    for line in header_lines(task):
        match = SKILLS_RE.match(line)
        for word in match.group(1).split(",") if match else ():
            name = word.strip(" \t`*").rstrip(".").rstrip(" \t`*")  # leading dots stay: `../tdd` is no skill name
            if not name:
                continue
            path = skill_file(name, cwd)
            if path is None:
                unknown.append(name)
            elif path not in files:
                files.append(path)
    return files, unknown


def names_worktree(text: str) -> bool:
    """Whether `text` holds a path into a worktree: under `worktrees/` or `.worktrees/`, with no <placeholder> in it,
    and not git's own records of a main checkout's worktrees."""
    return any("<" not in path and ">" not in path and "/.git/worktrees/" not in path
               for path in WORKTREE_PATH_RE.findall(text))


def in_worktree(cwd) -> bool:
    """Whether the session works in a linked worktree, or under a directory of worktrees (a T3 bundle)."""
    if not filled(cwd):
        return False
    if names_worktree(cwd):
        return True
    root = hook_io.worktree_root(cwd)
    return root is not None and os.path.isfile(os.path.join(root, ".git"))


def launched_task(launch: str) -> tuple[str, str]:
    """The typed role ("" without one) and the brief in `launch`, the first message of a thread."""
    typed = TYPED_ROLE_RE.match(launch)
    return (typed.group(1), launch[typed.end():]) if typed else ("", launch)


def launched_implementer(launch: str, known: set[str]) -> bool:
    """Whether `launch`, the first message of a thread, made it an implementer."""
    typed, task = launched_task(launch)
    return (stated_role(task, known) or ROLES.get(typed)) == "implement"


def other_machine(target) -> bool:
    """Whether `target` (a launch's, or a send itself) names a machine that is not this one. A blank or non-string id
    names none."""
    import t3_store
    environment = target.get("environmentId") if isinstance(target, dict) else None
    return filled(environment) and environment.strip() != t3_store.environment_id()


def override_reason(task: str, name: str) -> str | None:
    """The reason the header's `<name>=` line gives (LANE_CAP_OK, COOLDOWN_OK), bare or in one pair of quotes; None without one. A reason
    that starts or ends with a quote is an unmatched or nested one."""
    for line in header_lines(task):
        if (match := OVERRIDE_RE.match(line)) and match.group(1) == name:
            reason = "".join(group or "" for group in match.groups()[1:]).strip()
            if reason and reason[0] not in "\"'" and reason[-1] not in "\"'":
                return reason
    return None


def brief_key(task: str) -> str:
    """What a launch and the thread made of it have in common: a digest of the brief, spacing aside."""
    return hashlib.sha256(" ".join(task.split()).encode("utf-8", "surrogatepass")).hexdigest()


def held_places(data: dict, threads: list, now: int) -> dict:
    """The reservations in `data` whose launch is recent and not begun in the store."""
    begun = [(brief_key(launched_task(thread.launch)[1]), thread.created) for thread in threads if thread.begun]
    return {key: place for key, place in data.items()
            if isinstance(place, dict) and isinstance(at := place.get("at"), int) and 0 <= now - at < RESERVATION_MS
            and not any(brief == key and created >= at for brief, created in begun)}


def over_lane_cap(args: dict, task: str, sent: str, cwd, known: set[str]) -> str | None:
    """Why one more implement lane is too many on this machine, or None, which reserves a place for it. `sent` is the
    brief T3 Code will get for `task`."""
    import sqlite3  # only an implementer's launch pays for it
    import t3_store
    if other_machine(args.get("target")):
        return None
    if reason := override_reason(task, "LANE_CAP_OK"):
        hook_io.log("guard.log", f"delegate-brief lane-cap override reason={reason!r}")
    key, lanes = brief_key(sent), []

    def reserve(data: dict) -> dict | None:
        now = time.time_ns() // 1_000_000  # read under the lock: no reservation in `data` is younger
        threads = t3_store.threads(now - RESERVATION_MS)
        held = held_places(data, threads, now)
        held.pop(key, None)  # this call again, or its retry
        lanes[:] = [f"{' '.join(thread.title.split())} ({thread.project})" for thread in threads
                    if thread.working and launched_implementer(thread.launch, known)]
        lanes.extend(f"a launch of the last minute ({place.get('from')})" for place in held.values())
        if len(lanes) >= LANE_CAP and not reason:
            return None
        return {**held, key: {"at": now, "from": os.path.basename(cwd) if filled(cwd) else "unknown"}}

    try:
        try:
            hook_io.update_json(hook_io.state_dir() / RESERVATIONS, reserve)
        except OSError as error:
            hook_io.log("guard.log", f"delegate-brief lane-cap reservation not kept: {error!r}")
            reserve({})
    except sqlite3.Error as error:
        hook_io.log("guard.log", f"delegate-brief lane-cap unreadable, passed: {error!r}")
        return None
    if len(lanes) < LANE_CAP or reason:
        return None
    return LANE_CAP_REACHED.format(count=len(lanes), cap=LANE_CAP, lanes="; ".join(lanes))


def cooled_down(table: dict, role: str | None, target, task: str, instead: str = "Pick another model.") -> str | None:
    """Why the model `target` names cannot take a launch now; None when it can, or the owner's line passes it.
    `instead` is what to do about it when `role` has no answer."""
    if not isinstance(target, dict) or not filled(target.get("model")):
        return None
    try:
        name, model = model_roles.resolve_model_ref(table, target["model"])
    except model_roles.TableError:
        return None
    if target_cli(target, own_quota=True) not in (None, model["cli"]):
        return None  # the model through another provider or account, whose quota is its own
    found = model_roles.cooldown_of(model_roles.load_cooldowns(), name, model["family"])
    if found is None:
        return None
    if reason := override_reason(task, "COOLDOWN_OK"):
        hook_io.log("guard.log", f"delegate-brief cooldown override model={name} reason={reason!r}")
        return None
    label, cooldown = found
    siblings = {other for other, info in table["models"].items()
                if isinstance(info, dict) and info.get("family") == model["family"]}
    threads = model_roles.stalled_threads({name} if label.startswith("model") else siblings)
    parked = f" Already parked; task_cancel those that are yours: {', '.join(threads)}." if threads else ""
    if role in table["roles"]:
        choice, _, _ = model_roles.resolve(table, role, harness="t3")
        if choice is None and not model_roles.is_open(table, role):
            instead = f"`bin/role {role}` has no other model now: wait, or ask the owner."
        elif choice is not None:
            instead = f"`bin/role {role}` now gives {choice.model} ({choice.id}, effort {choice.effort})"
            instead += "; run it with `--against <author model>`, so that no model reviews its own work." \
                if role == "review" else "."
    return COOLED_DOWN.format(label=label, until=time.strftime("%Y-%m-%d %H:%M", time.localtime(cooldown["until"])),
                              source=cooldown["source"], why=cooldown["reason"], parked=parked, instead=instead)


def edits_main_checkout(args: dict, task: str, cwd) -> bool:
    for reference in REFERENCES.values():  # where this checkout is says nothing of where the delegate works
        task = task.replace(str(reference), "")
    task = POINTER_RE.sub("", task)
    if args.get("isolation") == "worktree" or names_worktree(task):
        return False
    target = args.get("target")
    other_project = isinstance(target, dict) and bool(target.get("projectId"))
    return other_project or other_machine(target) or not in_worktree(cwd)


def pointed_skills(task: str) -> list[Path]:
    """The skill files the `Read` lines of `task` point at, up to a code fence or a diff."""
    files: list[Path] = []
    for line in task.splitlines():
        if BODY_RE.match(line):
            break
        if match := SKILL_POINTER_RE.match(line):
            files.append(Path(os.path.expanduser(match.group(1))))
    return files


def header(task: str, role: str, stated: bool, skills: list[Path]) -> list[str]:
    """The lines `task` lacks for `role`."""
    lines = [] if stated else [f"Role: {role}"]
    reference = REFERENCES.get(role)
    if reference is not None and reference.name.lower() not in task.lower() and reference.is_file():
        lines.append(f"Read {reference}, then:")
    pointed = pointed_skills(task)
    names, resolved = {path.parent.name for path in pointed}, {path.resolve() for path in pointed}
    lines += [f"Read {path}, then:" for path in skills
              if path.parent.name not in names and path.resolve() not in resolved]
    return lines


def effort_for(table: dict, role: str, name: str, cli: str) -> str | None:
    """The effort `role` gives the model `name`: its pin's or first choice's when that is this model, else the
    effort of the choice listing it; None when the role does not list it."""
    choice, _, _ = model_roles.resolve(table, role, harness="t3", cli=cli)
    if choice is not None and choice.model == name:
        return choice.effort
    for listed in model_roles.role_of(table, role)["choices"]:
        if isinstance(listed, dict) and listed.get("model") == name and filled(listed.get("effort")):
            return listed["effort"]
    return None


def target_cli(target: dict, own_quota: bool = False) -> str | None:
    """The CLI of the provider `target` names: None when it names none, "" for one this cannot tell. T3 Code's default
    instance of a provider has the driver's name; with `own_quota` any other instance is "" too, as another account."""
    named = [value.strip() if isinstance(value, str) else "?"
             for value in (target.get("driverKind"), target.get("providerInstanceId")) if value]
    clis = {DRIVER_CLI.get(name, "") for name in (named if own_quota else named[:1])}
    return clis.pop() if len(clis) == 1 else "" if clis else None


def filled_target(table: dict, role: str, target) -> dict | None:
    """`target` with the model and reasoning option `role` gives where they are missing; None to leave it."""
    if target is None:
        target = {}
    if not isinstance(target, dict):
        return None
    options = target.get("options") or {}  # T3 Code reads [] as {}: no options
    if not isinstance(options, dict):
        return None
    if filled(target.get("model")):
        if any(filled(options.get(option)) for option in REASONING):
            return None
        name, model = model_roles.resolve_model_ref(table, target["model"])
        effort = effort_for(table, role, name, model["cli"])
        if effort is None:
            return None
        option = model_roles.T3_OPTION.get(model["cli"]) or model_roles.effort_option(table, model)
        return {**target, "options": {**options, option: effort}}
    cli = target_cli(target)
    if cli == "":
        return None  # a provider instance of a kind this cannot tell: the caller's
    choice, _, _ = model_roles.resolve(table, role, harness="t3", cli=cli)
    if choice is None:
        return None
    wanted = model_roles.launch_payload(choice, "t3")["target"]
    stated = {key: value for key, value in options.items() if key not in REASONING or filled(value)}
    return {**target, **wanted, "options": {**wanted["options"], **stated}}


def judge(args: dict, cwd) -> tuple[str | None, dict]:
    """What to do with one delegate_task call: (why it is denied, {}), or (None, the arguments to replace)."""
    task = args.get("task")
    if not filled(task):
        return None, {}
    try:
        table = model_roles.load()
    except model_roles.TableError:
        table = None
    known = set(table["roles"]) if table else set(ROLES.values())
    typed = args.get("role")
    stated = stated_role(task, known)
    role = stated or ROLES.get(typed if isinstance(typed, str) else "")
    if (typed == "implementation" or role == "implement") and edits_main_checkout(args, task, cwd):
        return MAIN_CHECKOUT, {}
    if table and not other_machine(args.get("target")):
        model_roles.sync_t3_health(table)
        if denied := cooled_down(table, role, args.get("target"), task):
            return denied, {}
    if not role:
        return None, {}
    skills, unknown = named_skills(task, cwd)
    if unknown:
        return UNKNOWN_SKILL.format(names=", ".join(f"`{name}`" for name in unknown)), {}
    changed: dict = {}
    lines = header(task, role, bool(stated), skills)
    if lines:
        changed["task"] = "\n".join(lines) + "\n\n" + task
    if role == "implement" and (denied := over_lane_cap(args, task, changed.get("task", task), cwd, known)):
        return denied, {}
    if table:
        try:
            target = filled_target(table, role, args.get("target"))
        except model_roles.TableError:
            target = None
        if target is not None:
            changed["target"] = target
    return None, changed


def judge_send(args: dict) -> str | None:
    """Why one message to a thread is denied, or None."""
    import sqlite3
    import t3_store
    thread = args.get("threadId")
    if not filled(thread) or other_machine(args):
        return None
    try:
        found = t3_store.delegated_thread(thread.strip())
    except sqlite3.Error as error:
        hook_io.log("guard.log", f"delegate-brief thread unreadable, passed: {error!r}")
        return None
    if found is None:
        return None
    try:
        table = model_roles.load()
    except model_roles.TableError:
        return None
    model_roles.sync_t3_health(table)
    message = args.get("message")
    return cooled_down(table, None, {"model": found[0], "providerInstanceId": found[1]},
                       message if isinstance(message, str) else "", SEND_INSTEAD)


def judge_call(tool: str, args: dict, cwd) -> tuple[str | None, dict]:
    """`judge` for a launch; a send is denied or left as it is."""
    return judge(args, cwd) if tool == TOOL else (judge_send(args), {})


def check(data: dict) -> hook_io.Answer | tuple[str, str] | None:
    """Claude Code's answer."""
    outer = data.get("tool_input")
    tool_name = data.get("tool_name")
    if not isinstance(outer, dict):
        return None
    if isinstance(tool_name, str) and (tool := CLAUDE_TOOLS.get(tool_name)):
        routed, args = False, outer
    elif tool_name == CLAUDE_ROUTER and (tool := routed_tool(outer)):
        routed, args = True, outer.get("arguments")
    else:
        return None
    if not isinstance(args, dict):
        return None
    denied, changed = judge_call(tool, args, data.get("cwd"))
    if denied:
        return hook_io.deny(denied)
    if not changed:
        return None
    updated = {**outer, "arguments": {**args, **changed}} if routed else {**args, **changed}
    return hook_io.Answer(None, updated)


def answer(data: dict) -> dict:
    """Antigravity's answer; {} leaves the call to its own permissions."""
    call = data.get("toolCall")
    name, outer = (call.get("name"), call.get("args")) if isinstance(call, dict) else (None, None)
    if not isinstance(name, str) or not isinstance(outer, dict):
        return {}
    if tool := ANTIGRAVITY_TOOLS.get(name):
        mode, router_args, args = "direct", None, outer
    elif name == ANTIGRAVITY_ROUTER and (tool := routed_tool(outer)):
        mode, router_args, args = "router", outer, outer.get("arguments")
    elif name == ANTIGRAVITY_LAZY and outer.get("ServerName") == SERVER:
        lazy_tool, lazy_args = outer.get("ToolName"), outer.get("Arguments")
        if lazy_tool in TOOLS:
            tool, mode, router_args, args = lazy_tool, "lazy", None, lazy_args
        elif lazy_tool == ROUTER and isinstance(lazy_args, dict) and (tool := routed_tool(lazy_args)):
            mode, router_args, args = "lazy-router", lazy_args, lazy_args.get("arguments")
        else:
            return {}
    else:
        return {}
    if not isinstance(args, dict):
        return {}
    denied, changed = judge_call(tool, args, data.get("cwd"))
    if denied:
        return {"decision": "deny", "reason": denied}
    if not changed:
        return {}
    if mode == "direct":
        return {"overwrite": changed}
    if mode == "router":
        return {"overwrite": {"arguments": {**args, **changed}}}
    if mode == "lazy":
        return {"overwrite": {"Arguments": {**args, **changed}}}
    assert router_args is not None
    return {"overwrite": {"Arguments": {**router_args, "arguments": {**args, **changed}}}}


def main() -> int:
    data = hook_io.read_input()
    native = "tool_name" in data  # Claude Code names the tool there; anything else is answered as Antigravity
    try:
        result = check(data) if native else answer(data)
    except Exception as error:  # noqa: BLE001 - fail open
        hook_io.log("guard.log", f"delegate-brief error {error!r}")
        result = None if native else {}
    if native:
        hook_io.emit(result)
    else:
        json.dump(result, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
