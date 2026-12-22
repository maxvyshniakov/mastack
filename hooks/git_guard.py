#!/usr/bin/env python3
"""git-guard, a Claude Code PreToolUse[Bash] check.

Denies the git shapes behind incidents of parallel agents on one machine (audit 2026-10-21):
  pipe-mask        a mutating git step piped into tail/head/grep/sed/awk inside a
                   chain that continues with &&, || or ; and no `set -o pipefail`
  protected-branch git branch -c/-C/--copy/-m/-M/--move targeting main or dev
                   (or renaming main/dev away), which bypasses or races the
                   reference-transaction hook
  push-by-name     pushing main, dev or HEAD by name in a configured repository
                   (the `checkouts` setting) instead of `<sha>:refs/heads/<branch>`
  push-force       --force, --force-with-lease, +refspec or --no-verify on push
  shared-checkout  reset --hard, checkout -- <paths>, restore, clean -f in a
                   configured primary checkout (its .worktrees / .claude/worktrees lanes are fine)
  stash            bare stash, a stash without -m <tag>, implicit pop/apply/drop, clear
  worktree-location git worktree add whose target path is outside
                   state_dir/worktrees, <repo>/.worktrees/, <repo>/.claude/worktrees/, and the session scratchpad (/tmp, $TMPDIR)
  bundle-worktree  git worktree remove of one repository inside a T3 bundle (~/.t3/worktrees/<workspace>/<id>/<repo>,
                   or $MASTACK_T3_WORKTREES), which leaves its sibling repositories on disk. A target that stays
                   unknown is denied only when what sets it, or else the command, names the T3 worktree directory

shell.walk finds the git commands: behind `then`, `do`, `env -u X`, `xargs` and in $(...) and `bash -c` too, each with
the directory it runs in and with loop variables and assignments followed. A command it cannot read passes and is
logged to guard.log.

push-by-name applies in the configured primary checkouts and in every worktree of their repositories, found through
`git rev-parse --git-common-dir`; shared-checkout applies to the primary checkouts themselves, not to their
.claude/worktrees/; the other rules apply everywhere. Antigravity sessions run the same rules through
hooks/antigravity_guard.py.

A command prefixed with GIT_GUARD_OK="<reason>" passes and is logged to
guard.log in the state directory; the override is the owner's, and deny messages do not offer it.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

import hook_io
import shell
from shell import resolve
from vocabulary import GIT_OPTIONS_WITH_VALUE

MUTATING = {"merge", "push", "pull", "rebase", "cherry-pick", "commit", "am", "worktree"}
FILTERS = {"tail", "head", "grep", "sed", "awk"}
# Wrappers whose command this check has never looked at; kept explicit until the owner decides whether to align.
UNSEEN_WRAPPERS = {"noglob", "nocorrect", "nice"}
PUSH_OPTIONS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
WORKTREE_ADD_OPTIONS_WITH_VALUE = {"-b", "-B", "--orphan", "--reason"}
BRANCH_OPTIONS_WITH_VALUE = {"-u", "--set-upstream-to", "--sort", "--points-at", "--format",
                             "--contains", "--no-contains", "--forked", "--delete-merged"}
PROTECTED_BRANCHES = frozenset({"main", "dev"})
SHA = re.compile(r"^[0-9a-f]{7,40}$")
BUNDLE_RULE = "bundle-worktree"
WORKTREE_GC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "worktree-gc")

SAFE = {
    "pipe-mask": "begin the command with `set -o pipefail;`, or run the git step alone and check its exit status "
                 "before the next step.",
    "protected-branch": "leave `main` and `dev` in place; work on a separate branch instead, and update `main`/`dev` "
                        "through a fast-forward merge or a SHA push.",
    "push-by-name": "push the verified commit by SHA: `git push {remote} <sha>:refs/heads/<branch>`.",
    "push-force": "push a new commit on top, by SHA. Force pushes and skipped hooks are the owner's to run.",
    "shared-checkout": "run it in your own worktree under ~/.local/state/mastack/worktrees/ (or {repo}/.worktrees/), or set work aside with a WIP commit.",
    "stash": "make a WIP commit, or `git stash push -u -m <unique-tag>`, then `git stash apply <sha>` and drop "
             "your entry by its tag.",
    "worktree-location": "put the worktree under ~/.local/state/mastack/worktrees/<repo>/<name> (or {repo}/.worktrees/<name>, "
                         "{repo}/.claude/worktrees/<name>, or $TMPDIR), and wrap it with `spawnfather own --kind "
                         "worktree -- git worktree add ...` so it has an owner.",
    BUNDLE_RULE: "remove whole bundles with `{gc} {bundles}`: it checks that every repository is clean, merged "
                       "and idle, then removes them and their merged branches. If it refuses, leave the bundle and "
                       "report its reason.",
}


def repo_root(directory: str | None) -> str | None:
    """The main repository checkout for `directory` (following linked worktrees), or `directory` itself."""
    if directory is None:
        return None
    root = hook_io.worktree_root(directory)
    if root is not None:
        if os.path.isfile(os.path.join(root, ".git")):
            return hook_io.main_checkout(root) or root
        return root
    for configured in hook_io.repos():
        if directory == configured or directory.startswith(configured + "/"):
            return configured
    return directory


def scratch_roots() -> tuple[str, ...]:
    roots = ["/tmp", "/private/tmp", "/var/folders", "/private/var/folders", tempfile.gettempdir()]
    tmpdir = os.environ.get("TMPDIR")
    if tmpdir:
        roots.append(tmpdir)
    return tuple(dict.fromkeys(os.path.realpath(r).rstrip("/") for r in roots if r))


def state_worktree_target(target: str) -> bool:
    """Whether `target` is inside mastack's state_dir/worktrees/ or lanefather/<project>/worktrees/."""
    mastack_state = os.path.realpath(str(hook_io.state_dir() / "worktrees")).rstrip("/")
    if target.startswith(mastack_state + "/"):
        return True
    xdg_state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    xdg_real = os.path.realpath(xdg_state).rstrip("/")
    if target.startswith(f"{xdg_real}/mastack/worktrees/"):
        return True
    lanefather_root = f"{xdg_real}/lanefather"
    if target.startswith(lanefather_root + "/"):
        parts = target[len(lanefather_root) + 1:].split("/")
        return len(parts) >= 3 and bool(parts[0]) and parts[1] == "worktrees" and bool(parts[2])
    return False


def allowed_worktree_target(target: str, repo: str | None) -> bool:
    if repo is not None:
        base = repo.rstrip("/")
        if target.startswith(base + "/.worktrees/") or target.startswith(base + "/.claude/worktrees/"):
            return True
    if state_worktree_target(target):
        return True
    home = os.path.realpath(os.path.expanduser("~")).rstrip("/")
    if target == home or target.startswith(home + "/"):
        return False
    return any(target.startswith(root + "/") for root in scratch_roots())


def t3_worktrees() -> str:
    return os.path.realpath(os.path.expanduser(os.environ.get("MASTACK_T3_WORKTREES") or "~/.t3/worktrees")).rstrip("/")


def t3_bundle(target: str) -> str | None:
    """The T3 bundle (<root>/<workspace>/<id>) whose repository `target` is, or None (a worktree nested deeper)."""
    root = t3_worktrees()
    parts = target[len(root) + 1:].split("/") if target.startswith(root + "/") else []
    return os.path.join(root, *parts[:2]) if len(parts) == 3 else None


def names_t3_worktrees(text: str) -> bool:
    written = os.path.expanduser(os.environ.get("MASTACK_T3_WORKTREES") or "~/.t3/worktrees")
    return any(root in text for root in (".t3/worktrees", t3_worktrees(), written))


def origin(word: str, world: shell.World, command: str) -> str:
    """Where an unknown `word` comes from: the $(...) it is set from, else the whole command."""
    traced = world.trace(word)
    rest = re.sub(r"\$\(.*\)|`.*`", "", traced, flags=re.S)
    return traced if rest != traced and "$" not in rest else command


def git_verb(args):
    """Skip git's own options; return (verb, its arguments, the directories git changes to), verb None without one."""
    position, chdirs = 0, []
    while position < len(args) and args[position].startswith("-"):
        option = args[position]
        if option == "-C" and position + 1 < len(args):
            chdirs.append(args[position + 1])
        elif option.startswith("--work-tree="):
            chdirs.append(option.split("=", 1)[1])
        position += 2 if option in GIT_OPTIONS_WITH_VALUE else 1
    return (args[position] if position < len(args) else None), args[position + 1:], chdirs


def resolved_commit(source: str, world: shell.World) -> bool:
    """Whether `source` is a variable that the command set to a commit id: `sha=$(git rev-parse HEAD)`."""
    traced = world.trace(source)
    if not shell.VARIABLE.fullmatch(source) or not traced.startswith("$("):
        return False
    try:
        words = shell.only_command(traced[2:-1])
    except shell.Unreadable:
        return False
    if shell.program_name(words or []) != "git":
        return False
    verb, rest, _ = git_verb([word.plain for word in words[1:]])
    return verb == "rev-parse" and not any(word.startswith(("--abbrev-ref", "--symbolic")) for word in rest)


def shared_checkout(directory: str | None) -> str | None:
    if directory is None:
        return None
    for repo in hook_io.repos():
        if (
            (directory == repo or directory.startswith(repo + "/"))
            and not directory.startswith(repo + "/.worktrees/")
            and not directory.startswith(repo + "/.claude/worktrees/")
        ):
            return repo
    return None


def protected_repo(directory: str | None) -> bool:
    if directory is None:
        return False
    roots = hook_io.repos()
    if not roots:
        return False
    if any(directory == root or directory.startswith(root + "/") for root in roots):
        return True
    if not os.path.isdir(directory):
        return False
    try:
        common = subprocess.run(["git", "-C", directory, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=hook_io.timeout(2)).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(common) and os.path.realpath(os.path.dirname(common)) in roots


def short_flag(args, letter):
    return any(re.match(r"^-[a-zA-Z]+$", a) and letter in a for a in args)


def protected_branch_name(name: str) -> bool:
    return name.lower().removeprefix("refs/heads/") in PROTECTED_BRANCHES


class Guard:
    def __init__(self, command: str):
        self.command = command
        self.violations: list[tuple[str, str]] = []
        self.bundles: list[str] = []
        self.unknown_bundle = False  # a removal whose path is unknown, in a command about T3 worktrees
        self.protected: dict[str | None, bool] = {}

    def deny(self, rule, what, **values):
        entry = (rule, f"[{rule}] {what} Safe: {SAFE[rule].format(**values)}")
        if entry not in self.violations:
            self.violations.append(entry)

    def protected_repo(self, directory):
        if directory not in self.protected:
            self.protected[directory] = protected_repo(directory)
        return self.protected[directory]

    def check(self, step: shell.Step):
        words = step.argv
        if shell.program_name(words) != "git" or UNSEEN_WRAPPERS.intersection(step.wrappers):
            return
        seen = set()
        for world in step.worlds:
            # An unquoted variable that is empty is no argument at all.
            args = [text for word in words[1:] if (text := world.expand(word)) or word.quoted]
            key = (world.directory, world.pipefail, *args)
            if key not in seen:
                seen.add(key)
                self.git(args, world, step)

    def git(self, args, world, step):
        verb, rest, chdirs = git_verb(args)
        directory = world.directory
        for path in chdirs:
            directory = resolve(directory, path)
        if verb == "worktree" and rest[:1] == ["remove"]:
            self.worktree_remove(rest[1:], directory, world)
        if verb is None:
            return
        reader = shell.program_name(step.reader)
        listing = verb == "worktree" and rest[:1] == ["list"]
        if verb in MUTATING and not listing and reader in FILTERS and step.place.followed and not world.pipefail:
            self.deny("pipe-mask", f"`git {verb}` is piped into `{reader}` and the chain continues, so the "
                                   f"chain sees {reader}'s exit status and runs on after a failed git step "
                                   "(once a failed fast-forward was followed by a push).")
        getattr(self, "verb_" + verb.replace("-", "_"), lambda *_: None)(rest, directory, world)

    def worktree_remove(self, rest, directory, world):
        for word in rest:
            if word.startswith("-"):
                continue
            target = resolve(directory, word)
            if target is None:
                self.unknown_bundle = self.unknown_bundle or names_t3_worktrees(origin(word, world, self.command))
            elif (bundle := t3_bundle(target)) and bundle not in self.bundles:
                self.bundles.append(bundle)

    def finish(self):
        """The bundle-worktree deny, once for all the removals of the command."""
        if self.bundles:
            self.deny(BUNDLE_RULE, "`git worktree remove` here takes one repository out of a T3 bundle and leaves its "
                                   "sibling repositories on disk.", gc=WORKTREE_GC, bundles=" ".join(self.bundles))
        elif self.unknown_bundle:
            self.deny(BUNDLE_RULE, "`git worktree remove` gets its path from a variable in a command about T3 "
                                   "worktrees; on one repository of a bundle it leaves the siblings on disk. (For any "
                                   "other worktree, write its path out.)", gc=WORKTREE_GC, bundles="<bundle>...")

    def verb_push(self, rest, directory, world):
        for option in rest:
            if option in ("-f", "--force", "--force-if-includes", "--no-verify") or option.startswith("--force-with-lease") \
                    or (re.match(r"^-[a-zA-Z]+$", option) and "f" in option):
                self.deny("push-force", f"`git push {option}` rewrites a shared branch or skips its checks.")
        positionals, position, delete = [], 0, False
        while position < len(rest):
            word = rest[position]
            if word in PUSH_OPTIONS_WITH_VALUE:
                position += 2
                continue
            if word in ("-d", "--delete"):
                delete = True
            elif word in ("--all", "--mirror", "--branches") and self.protected_repo(directory):
                self.deny("push-by-name", f"`git push {word}` pushes every local branch as it stands.", remote="origin")
            elif not word.startswith("-"):
                positionals.append(word)
            position += 1
        remote, refspecs = (positionals[0], positionals[1:]) if positionals else ("origin", [])
        for refspec in refspecs:
            if refspec.startswith("+"):
                self.deny("push-force", f"`+{refspec[1:]}` force-pushes that ref.")
            source, _, destination = refspec.lstrip("+").partition(":")
            if not _:
                destination = source
            branch = destination.removeprefix("refs/heads/")
            by_name = refspec == "HEAD" or (branch in ("main", "dev") and (
                delete or not (SHA.match(source) or resolved_commit(source, world))))
            if by_name and self.protected_repo(directory):
                self.deny("push-by-name", f"`git push {remote} {refspec}` pushes whatever the local ref points at, "
                                          "not the commit you verified.", remote=remote)

    def destructive(self, verb, rest, directory):
        repo = shared_checkout(directory)
        if repo:
            self.deny("shared-checkout", f"`git {verb} {' '.join(rest)}` discards uncommitted work in the primary "
                                         f"checkout {repo}, where the owner may have local edits.", repo=repo)

    def verb_reset(self, rest, directory, _):
        if "--hard" in rest:
            self.destructive("reset", rest, directory)

    def verb_checkout(self, rest, directory, _):
        if "--" in rest or "." in rest or "-f" in rest or "--force" in rest:
            self.destructive("checkout", rest, directory)

    def verb_restore(self, rest, directory, _):
        staged_only = ("--staged" in rest or short_flag(rest, "S")) and not ("--worktree" in rest or short_flag(rest, "W"))
        if not staged_only:
            self.destructive("restore", rest, directory)

    def verb_clean(self, rest, directory, _):
        if "--force" in rest or short_flag(rest, "f"):
            self.destructive("clean", rest, directory)

    def verb_stash(self, rest, directory, _):
        if rest[:1] == [shell.STDIN]:  # `xargs git stash`: whatever the input adds, the stash is untagged
            rest = rest[1:]
        explicit = bool(rest) and not rest[0].startswith("-")
        sub, options = (rest[0], rest[1:]) if explicit else ("push", rest)
        shown = "git stash " + " ".join(rest) if rest else "git stash"
        if sub == "push":
            message = any(o in ("-m", "--message") for o in options[:-1]) or any(
                o.startswith("--message=") or (o.startswith("-m") and len(o) > 2) for o in options)
            if not message:
                self.deny("stash", f"`{shown}` adds an untagged entry to the stash stack every worktree and session "
                                   "shares, so a later pop can take another session's work.")
        elif sub == "save" and not [o for o in options if not o.startswith("-")]:
            self.deny("stash", f"`{shown}` adds an untagged entry to the shared stash stack.")
        elif sub in ("pop", "apply", "drop") and not [o for o in options if not o.startswith("-")]:
            self.deny("stash", f"`{shown}` takes the top entry of the shared stash stack, which may be another "
                               "session's.")
        elif sub == "clear":
            self.deny("stash", f"`{shown}` deletes every session's stash entries.")

    def verb_worktree(self, rest, directory, _):
        if not rest or rest[0] != "add":
            return
        args = rest[1:]
        target_raw, position = None, 0
        while position < len(args):
            word = args[position]
            if word in ("-h", "--help"):
                return
            if word == "--":
                if position + 1 < len(args):
                    target_raw = args[position + 1]
                break
            if word in WORKTREE_ADD_OPTIONS_WITH_VALUE:
                position += 2
                continue
            if word.startswith("-"):
                position += 1
                continue
            target_raw = word
            break
        if not target_raw:
            return
        target = resolve(directory, target_raw)
        if target is None:
            return
        repo = repo_root(directory)
        if not allowed_worktree_target(target, repo):
            self.deny("worktree-location",
                      f"`git worktree add {target_raw}` places a worktree at `{target}`, outside "
                      f"`{repo or '<repo>'}/.claude/worktrees/` and the session scratchpad.",
                      repo=repo or "<repo>")

    def verb_branch(self, rest, directory, _):
        move, copy = False, False
        positionals, position = [], 0
        while position < len(rest):
            word = rest[position]
            if word in ("-h", "--help"):
                return
            if word == "--":
                positionals.extend(rest[position + 1:])
                break
            if word in BRANCH_OPTIONS_WITH_VALUE:
                position += 2
                continue
            if word == "--move":
                move = True
            elif word == "--no-move":
                move = False
            elif word == "--copy":
                copy = True
            elif word == "--no-copy":
                copy = False
            elif word.startswith("--"):
                pass
            elif word.startswith("-") and len(word) > 1:
                for idx, ch in enumerate(word[1:], 1):
                    if ch == "u":
                        if idx == len(word) - 1:
                            position += 1
                        break
                    if ch in ("m", "M"):
                        move = True
                    elif ch in ("c", "C"):
                        copy = True
            else:
                positionals.append(word)
            position += 1
        if not (move or copy) or not positionals:
            return
        if len(positionals) == 1:
            target = positionals[0]
            if protected_branch_name(target):
                action = "rename/copy" if (move and copy) else "rename" if move else "copy"
                self.deny("protected-branch",
                          f"`git branch {' '.join(rest)}` would {action} the current branch onto `{target}`, "
                          "which can bypass or race the reference-transaction guard on `main`/`dev`.")
            return
        source, target = positionals[0], positionals[1]
        if protected_branch_name(target):
            action = "rename/copy" if (move and copy) else "rename" if move else "copy"
            self.deny("protected-branch",
                      f"`git branch {' '.join(rest)}` would {action} `{source}` onto `{target}`, "
                      "which can bypass or race the reference-transaction guard on `main`/`dev`.")
        elif move and protected_branch_name(source):
            self.deny("protected-branch",
                      f"`git branch {' '.join(rest)}` would rename protected branch `{source}` to `{target}`.")


def override(parsed) -> str:
    """The reason in a GIT_GUARD_OK assignment before the first command."""
    for word in shell.unwrapped(shell.first_command(parsed))[0]:
        name, _, value = word.plain.partition("=")
        if name == "GIT_GUARD_OK":
            return value.strip()
    return ""


def check(data: dict):
    """The deny for the command, or None."""
    command = hook_io.command_of(data)
    if command is None or "git" not in command:
        return None
    cwd = data.get("cwd")
    try:
        parsed = shell.read(command)
        reason = override(parsed)
        if reason:
            hook_io.log("guard.log", f"git-guard override reason={reason!r} cwd={cwd} command={command!r}")
            return None
        guard = Guard(command)
        for step in shell.walk(parsed, os.path.realpath(cwd) if isinstance(cwd, str) and cwd else None,
                               check="git-guard"):
            guard.check(step)
        guard.finish()
    except (shell.Unreadable, RecursionError):
        hook_io.log_unreadable("git-guard", command)
        return None
    found = [text for _, text in guard.violations]
    if found:
        return hook_io.deny("git-guard denied this command.\n" + "\n".join(f"- {text}" for text in found))
    return None


if __name__ == "__main__":
    sys.exit(hook_io.run("git-guard", check))
