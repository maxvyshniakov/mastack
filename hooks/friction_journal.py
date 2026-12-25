"""The friction journal: compiler and lint errors about one of your own packages, one JSON line each.

`bin/friction scan` finds them in agent transcripts and `bin/friction report` ranks them. Two kinds count: `type-error`
and `lint-finding`. A journal may hold lines of other kinds, from older versions or other tools; `read` skips them.

    {"v": 1, "ts": ISO time, "project", "package", "kind", "component", "rule", "detail", "session", "source",
     "why", "file", "fingerprint"}

The file is `$FRICTION_JOURNAL`, else `$XDG_STATE_HOME/friction/events.jsonl` (`~/.local/state` without it);
`FRICTION_JOURNAL=off` turns the writer off. Everything stays on the machine.

Which packages count comes from `$MASTACK_CONFIG/friction.json` (default `~/.config/mastack/friction.json`):

    {
      "scopes": ["@scope/"],                          module prefixes whose type errors count
      "packages": {
        "@scope/ui-kit": {
          "repo": "~/ui-kit",                         the package's own repository: errors there and in its worktrees
                                                      are not friction
          "aliases": ["UI Kit"],                      names its lint output uses (its last segment counts too)
          "prefixes": ["uk"],                         optional extra worktree prefixes (alias: `worktree_prefixes`)
          "lint_prefixes": ["alt-prefix"],            optional extra lint rule prefixes
          "types": ["~/ui-kit/dist/index.d.ts"]       declaration files; they locate the repository without `repo`
        }
      },
      "sources": {"claude": DIR, "codex": DIR, "t3": DIR}      optional transcript directories
    }

Without the file no package is configured and nothing is journaled.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import hook_io

VERSION = 1
KINDS = ("type-error", "lint-finding")
DETAIL_LIMIT = 500

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def plain_text(text: str) -> str:
    """Tool output without a terminal's colours and line ends, which the detectors' patterns do not expect."""
    return ANSI.sub("", text).replace("\r\n", "\n")


# ---- settings -----------------------------------------------------------------------------------------------------

def config_path(env=None) -> Path:
    return hook_io.config_dir(env) / "friction.json"


def load_config(env=None) -> dict:
    """The friction settings, {} when the file is missing or unreadable (then nothing is journaled)."""
    return hook_io.read_json(str(config_path(env)))


def packages(config: dict) -> dict:
    found = config.get("packages")
    return {name: spec if isinstance(spec, dict) else {} for name, spec in found.items()} if isinstance(found, dict) else {}


def scopes(config: dict) -> list[str]:
    listed = hook_io.strings(config.get("scopes"))
    return listed + [name for name in packages(config) if name not in listed]


def package_of(specifier: str, config: dict) -> str | None:
    """The configured package a module specifier belongs to: `@s/kit/icons` -> `@s/kit` when `@s/` is a scope."""
    name = "/".join(specifier.split("/")[:2])
    return name if any(name.startswith(scope) for scope in scopes(config)) else None


def types_of(spec: dict) -> list[str]:
    types = spec.get("types")
    return [entry for entry in hook_io.strings([types] if isinstance(types, str) else types) if entry.strip()]


# ---- journal ------------------------------------------------------------------------------------------------------

def journal_path(env=None) -> Path | None:
    env = os.environ if env is None else env
    if env.get("FRICTION_JOURNAL") == "off":
        return None
    if env.get("FRICTION_JOURNAL"):
        return Path(env["FRICTION_JOURNAL"]).expanduser()
    state = Path(env["XDG_STATE_HOME"]) if env.get("XDG_STATE_HOME") else Path.home() / ".local" / "state"
    return state / "friction" / "events.jsonl"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def fingerprint(*parts) -> str:
    """The key of a fact, so that a second scan or session does not journal it twice."""
    return hashlib.sha256("\0".join(map(str, parts)).encode("utf-8", "backslashreplace")).hexdigest()[:16]


def event(*, package: str, kind: str, project: str, source: str, ts=None, component=None, rule=None, detail="",
          session=None, why=None, file=None, fp=None) -> dict:
    return {"v": VERSION, "ts": ts or now_iso(), "project": project, "package": package, "kind": kind,
            "component": component, "rule": rule, "detail": detail[:DETAIL_LIMIT], "session": session, "source": source,
            "why": why, "file": file, "fingerprint": fp}


def encode_line(item: dict) -> bytes:
    """One JSON line; half a surrogate pair, which transcripts do contain, is written as its \\udxxx escape."""
    return json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "backslashreplace") + b"\n"


def read_lines(path: Path) -> list[dict]:
    """The JSON objects of a JSONL file, without its broken lines. Raises OSError when it cannot be read."""
    found = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                found.append(item)
    return found


def append(events: list[dict], env=None) -> int:
    """Append events in one write; returns how many. An unwritable journal is silent."""
    path = journal_path(env)
    if not path or not events:
        return 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(path, "ab", opener=lambda name, flags: os.open(name, flags, 0o600)) as handle:
            handle.write(b"".join(map(encode_line, events)))
    except OSError:
        return 0
    return len(events)


def read(env=None) -> list[dict]:
    path = journal_path(env)
    try:
        return [e for e in read_lines(path) if e.get("v") == VERSION and e.get("kind") in KINDS] if path else []
    except OSError:
        return []


# ---- which repository a directory belongs to ----------------------------------------------------------------------

# ~/.t3/worktrees/<repository>/<id>, <state>/mastack/worktrees/<repository>/<name>, <repository>/.claude/worktrees/<name>
WORKTREE = re.compile(r"/(\.t3|\.claude|mastack)/worktrees/([^/]+)(/[^/]+)?(/.*)?$")
UNDER_REPOSITORY = (".t3", "mastack")  # the first directory names the repository, not the worktree


def _path(raw) -> Path | None:
    text = str(raw or "")
    return Path(os.path.abspath(os.path.expanduser(text))) if text.strip() else None


def project_root(cwd) -> Path | None:
    start = _path(cwd)
    return next((d for d in [start, *start.parents] if os.path.exists(d / ".git")), None) if start else None


def main_repo(cwd) -> Path | None:
    """The repository an existing directory is in; a linked worktree gives its main checkout."""
    root = project_root(cwd)
    if root is None:
        return None
    try:
        link = re.search(r"^gitdir:\s*(.+)$", (root / ".git").read_text(encoding="utf-8", errors="replace"), re.M)
    except OSError:  # a directory: the main checkout itself
        link = None
    if link:
        main, worktree, _ = str((root / link[1].strip()).resolve()).partition("/.git/worktrees/")
        if worktree:
            return Path(main).resolve()
    return root.resolve()


def project_name(cwd) -> str:
    found = main_repo(cwd) or _path(cwd)
    worktree = WORKTREE.search(found.as_posix()) if found and not os.path.exists(found) else None
    # Below a T3 id may be a repository of a bundle or a plain subdirectory, so only the id itself is certain.
    if worktree and worktree[3] and (worktree[1] == "mastack" or (worktree[1] == ".t3" and not worktree[4])):
        return worktree[2]
    return (found.name if found else "") or "unknown"


def _own_roots(package: str, spec: dict) -> set[Path]:
    """The repositories a package is developed in: its `repo`, else those holding its declaration files."""
    repo = _path(spec.get("repo")) if isinstance(spec.get("repo"), str) else None
    if repo:
        return {(main_repo(repo) if os.path.exists(repo) else None) or repo}
    roots = set()
    for folder in (_path(entry).parent for entry in types_of(spec)):
        root = project_root(folder)
        if root is None or "node_modules" in folder.parts or not os.path.exists(folder):
            continue
        inside = [d for d in [folder, *folder.parents] if d == root or root in d.parents]
        names = (hook_io.read_json(str(d / "package.json")).get("name") for d in inside)
        if next((name for name in names if name), package) == package:
            roots.add(main_repo(folder))
    return roots


def _worktrees(repo: Path) -> list[Path]:
    """The worktree directories a repository still records, deleted ones included until git prunes them."""
    found = []
    for record in (repo / ".git" / "worktrees").glob("*/gitdir"):
        try:
            found.append(Path(os.path.abspath(record.read_text(encoding="utf-8", errors="replace").strip())).parent)
        except OSError:
            continue
    return found


def _is_lane(name: str, names: set[str], prefixes: set[str]) -> bool:
    """Whether a directory name is a repository's own name or one of the shapes its worktrees get."""
    name = name.lower()
    shape = (r"(?:-\d+[a-z]?(?:[-_.][a-z0-9._-]+)?|\d+[a-z]?[-_][a-z0-9._-]+|(?:[-_.][a-z0-9._-]*)?\.scratch"
             r"|(?:[-_][a-z0-9._-]+)*-checkout-\d+)")
    return name in names or any(re.fullmatch(re.escape(token) + shape, name) for token in names | prefixes)


class Repos:
    """The configured packages' own repositories, recognized also from the paths of worktrees that are gone."""

    def __init__(self, config: dict):
        self.roots: dict[str, set[Path]] = {}
        self.names: dict[str, set[str]] = {}
        self.prefixes: dict[str, set[str]] = {}
        owners: dict[str, set] = {}
        for package, spec in packages(config).items():
            roots = self.roots[package] = _own_roots(package, spec)
            names = {root.name.lower() for root in roots} | {package.split("/")[-1].lower()}
            self.names[package] = {name for name in names if len(name) > 1}
            words = [[part for part in re.split(r"[-_]+", name) if part] for name in names]
            extra = hook_io.strings(spec.get("prefixes") or spec.get("worktree_prefixes"))
            self.prefixes[package] = {"".join(part[0] for part in parts) for parts in words if len(parts) > 1} \
                | {prefix.strip().lower() for prefix in extra if len(prefix.strip()) > 1}
            for prefix in self.prefixes[package]:
                owners.setdefault(prefix, set()).add(frozenset(roots) or package)
        shared = {prefix for prefix, who in owners.items() if len(who) > 1}
        for package in self.prefixes:
            self.prefixes[package] -= shared  # `gk` says nothing when both grid-kit and graph-kit are configured
        self.known = sorted(set().union(*self.roots.values())) if self.roots else []

    def _named_after(self, package: str, start: Path) -> bool:
        """Whether a deleted directory's path says it was a worktree of the package's repository."""
        worktree = WORKTREE.search(start.as_posix())
        if worktree and worktree[1] in UNDER_REPOSITORY:
            return worktree[2].lower() in self.names[package]
        return _is_lane(worktree[2] if worktree else start.name, self.names[package], self.prefixes[package])

    def of(self, cwd) -> Path | None:
        """The main repository `cwd` is in, or was in before its worktree was deleted; None when unknown."""
        start = _path(cwd)
        if start is None:
            return None
        live = main_repo(start)
        if live is not None:
            return live
        for repo in self.known:
            if any(start == root or root in start.parents for root in [repo, *_worktrees(repo)]):
                return repo
        if os.path.exists(start):  # an ordinary directory, not a deleted worktree
            return None
        worktree = WORKTREE.search(start.as_posix())
        if worktree and worktree[1] in UNDER_REPOSITORY:
            matches = [repo for repo in self.known if repo.name.lower() == worktree[2].lower()]
        else:
            matches = [repo for repo in self.known
                       if any(repo in roots and self._named_after(package, start) for package, roots in self.roots.items())]
        return matches[0] if len(matches) == 1 else None

    def own(self, package: str, cwd, repo: Path | None) -> bool:
        """Whether work in `cwd`, whose repository is `repo`, is work on the package itself."""
        if package not in self.names:
            return False
        if repo is not None:
            roots = self.roots[package]
            return repo in roots if roots else repo.name.lower() in self.names[package]
        start = _path(cwd)
        return start is not None and not os.path.exists(start) and self._named_after(package, start)


class _Findings:
    """The events of one tool output: skips the package's own repository and repeats of the same fact."""

    def __init__(self, kind: str, cwd, repo_root, repos: Repos, session, source: str, ts):
        self.common = {"kind": kind, "session": session, "source": source, "ts": ts}
        self.cwd, self.root, self.repos = cwd, project_root(cwd), repos
        self.repo = repos.of(repo_root) or repos.of(cwd)
        self.project = self.repo.name if self.repo and self.repo.name else project_name(cwd)
        self.events: dict[str, dict] = {}

    def relative(self, file: str) -> str:
        path = Path(file)
        if not self.root or not path.is_absolute():
            return file
        return str(path.relative_to(self.root)) if self.root in path.parents else path.name

    def add(self, package: str, file: str, rule: str, same: str, detail: str, why: str, component=None) -> None:
        """Add the event unless the package's own repository is at work; `same` is what a repeat has in common."""
        if self.repos.own(package, self.cwd, self.repo):
            return
        key = fingerprint(self.project, file, rule, same)
        if key not in self.events:
            self.events[key] = event(package=package, project=self.project, component=component, rule=rule, detail=detail,
                                     why=why, file=file, fp=key, **self.common)


# ---- type errors --------------------------------------------------------------------------------------------------

# tsc: `src/a.tsx(12,5): error TS2322: ...` and the pretty `src/a.tsx:12:5 - error TS2322: ...`.
TS_ERROR = re.compile(r"^[ \t]*(?P<file>[^\s:()'\"][^:()'\"\r\n]*?)(?:\((?P<line>\d+),\d+\)|:(?P<line2>\d+):\d+)"
                      r"[ \t]*:?[ \t]*(?:-[ \t]*)?error[ \t]+(?P<code>TS\d{4,5})[ \t]*:[ \t]*(?P<message>.+)$", re.M)
SPECIFIER = re.compile(r"['\"](@[\w.-]+/[\w.-]+)(/[\w./-]*)?['\"]")
EXPORT_MEMBER = re.compile(r"(?:no exported member(?: named)?|has no default export) '([\w$]+)'")
PASCAL = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)*)\b")
SUFFIX = re.compile(r"(?<=.)(?:Props|Variants|Variant|Options|Option|Size|State|Config|Type|Element|Ref)$")
IMPORT = re.compile(r"import\s+(?:type\s+)?([\w$\s{},*]+?)\s+from\s+['\"](@[\w.-]+/[\w.-]+)(?:/[^'\"]*)?['\"]")


def _imports(path: Path | None, config: dict) -> dict[str, str]:
    """{imported name: package} for the configured packages a source file imports from."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:400_000] if path else ""
    except OSError:
        return {}
    return {name: package for clause, specifier in IMPORT.findall(text) if (package := package_of(specifier, config))
            for name in re.findall(r"[A-Za-z_$][\w$]*", clause) if name not in ("type", "as")}


def type_errors(text: str, cwd, config: dict, *, session=None, source: str, ts: str | None = None, repo_root=None,
                repos: Repos | None = None) -> list[dict]:
    """Events for the TypeScript errors in tool output that are about a configured package.

    An error counts when its message names a module under a configured scope, or names a type or component
    (`ButtonProps`, `CollapsibleTrigger`) that the erroring file imports from a configured package. Ordinary
    application type errors and errors inside the package's own repository never count. Each event's `why` says
    which held."""
    if not scopes(config) or "error TS" not in (text := plain_text(text)):
        return []
    found = _Findings("type-error", cwd, repo_root, repos or Repos(config), session, source, ts)
    for match in TS_ERROR.finditer(text):
        code, message, file = match["code"], match["message"].strip(), match["file"].strip()
        tail = text[match.end():match.end() + 600].split("\n")[1:3]
        more = " ".join(line.strip() for line in tail if line.startswith((" ", "\t")) and "error TS" not in line)
        full = f"{message} {more}".strip()
        package = component = why = None
        for spec in SPECIFIER.finditer(full):
            package = package_of(spec[1], config)
            if package:
                member = EXPORT_MEMBER.search(full)
                component = member[1] if member else None
                why = f"the {code} message names {spec[1]}{spec[2] or ''}"
                break
        if not package:
            candidates = [base / file for base in (_path(cwd), found.root) if base]
            imported = _imports(next(filter(os.path.isfile, candidates), None), config)
            component, name = next(((c, name) for name in PASCAL.findall(full) for c in (name, SUFFIX.sub("", name))
                                    if c in imported), (None, None))
            if not component:
                continue
            package = imported[component]
            why = f"the {code} message names {name}; {file} imports {component} from {package}"
        found.add(package, found.relative(file), code, re.sub(r"\d+", "N", message), f"{code}: {full}", why, component)
    return list(found.events.values())


# ---- lint findings ------------------------------------------------------------------------------------------------

RULE = r"(?P<rule>(?:[\w-]+/[\w-]+|\*))"
LINT_LINE = re.compile(r"^[ \t]{1,4}(?P<file>[^\s:'\"][^:'\"\r\n]*?):\d+:\d+[ \t]{2,}" + RULE + r"[ \t]*$", re.M)
LINT_BANNER = re.compile(r"^[ \t]*(?P<brand>[A-Za-z][A-Za-z0-9 _-]{1,40}?)\s+lint findings beyond\s+\S+:", re.M | re.I)
LINT_SUMMARY = re.compile(r"^(?P<tool>[a-z][a-z0-9_-]*)-lint:\s+\d+\s+new,\s+\d+\s+accepted", re.M | re.I)
LINT_FOOTER = re.compile(r"\n(?:Fix them using |[a-z][a-z0-9_-]*-lint:\s+\d+\s+new\b)", re.I)
UNEXPLAINED = re.compile(r"^\S*lint-baseline\.json:\s+(?P<file>\S+)\s+" + RULE + r"\s+has no reason\.", re.M)
BASELINE_DIFF = re.compile(r"^(?:diff --git .+lint-baseline\.json|\+\+\+ b/.*lint-baseline\.json)", re.M)
DIFF_KEY = re.compile(r'^[ +][ \t]*"([^"]+)"[ \t]*:[ \t]*\{')
DIFF_COUNT = re.compile(r'^([+-])[ \t]*"count"[ \t]*:[ \t]*(\d+)')


def has_lint_signal(text: str) -> bool:
    return any(sign in text for sign in ("lint-baseline.json", "lint findings beyond", "-lint:")) \
        or bool(LINT_LINE.search(text))


def _lint_prefixes(config: dict) -> dict[str, str]:
    """{lint rule prefix: package}: a package's last name segment and its `lint_prefixes`."""
    return {prefix.strip().lower(): package for package, spec in packages(config).items()
            for prefix in [package.split("/")[-1], *hook_io.strings(spec.get("lint_prefixes"))] if prefix.strip()}


def _banner_ranges(text: str, config: dict) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]]:
    """Where output belongs to one package: ([below its `<Brand> lint findings beyond ...:` banner, up to the footer],
    [whole sections, up to the next banner or the closing `<tool>-lint: N new` summary])."""
    def plain(name: str) -> str:
        return re.sub(r"[\s_-]+", "-", name.strip().lower())

    brands = {plain(name): package for package, spec in packages(config).items()
              for name in [package, package.split("/")[-1], *hook_io.strings(spec.get("aliases"))] if len(name) >= 3}
    findings, sections = [], []
    banners = list(LINT_BANNER.finditer(text))
    for banner, following in zip(banners, [*banners[1:], None]):
        start, end = banner.end(), following.start() if following else len(text)
        summary = LINT_SUMMARY.search(text, start, end)
        package = brands.get(plain(banner["brand"])) or (brands.get(plain(summary["tool"])) if summary else None)
        if package:
            footer = LINT_FOOTER.search(text, start, end)
            findings.append((start, footer.start() if footer else end, package))
            sections.append((banner.start(), end, package))
    previous = 0
    for summary in LINT_SUMMARY.finditer(text):  # a summary without a banner covers the lines above it
        package = brands.get(plain(summary["tool"]))
        if package and not any(start <= summary.start() < end for start, end, _ in sections):
            sections.append((previous, summary.end(), package))
        previous = summary.end()
    return findings, sections


def _raised_counts(text: str) -> list[tuple[str, str, int, int]]:
    """(file, rule, old count, new count) for each count a diff adds to or raises in lint-baseline.json."""
    raised = []
    for section in re.split(r"(?=^diff --git )", text, flags=re.M):
        if not BASELINE_DIFF.search(section):
            continue
        file = rule = None
        removed: dict[tuple[str, str], int] = {}
        for line in section.splitlines():
            if line.startswith("@@"):
                file = rule = None
            elif key := DIFF_KEY.match(line):
                name = key[1].strip()
                if name == "*" or re.fullmatch(r"[\w-]+/[\w-]+", name):
                    rule = name
                elif "/" in name or "." in name:
                    file, rule = name, None
            elif (count := DIFF_COUNT.match(line)) and file and rule:
                if count[1] == "-":
                    removed[file, rule] = int(count[2])
                elif int(count[2]) > (old := removed.pop((file, rule), 0)):
                    raised.append((file, rule, old, int(count[2])))
    return raised


def lint_findings(text: str, cwd, config: dict, *, session=None, source: str, ts: str | None = None, repo_root=None,
                  repos: Repos | None = None) -> list[dict]:
    """Events for a package's lint findings in tool output: finding lines, lint-baseline.json entries without a reason,
    and diffs that raise a lint-baseline.json count."""
    configured = packages(config)
    if not configured or not has_lint_signal(text := plain_text(text)):
        return []
    found = _Findings("lint-finding", cwd, repo_root, repos or Repos(config), session, source, ts)
    prefixes = _lint_prefixes(config)
    findings, sections = _banner_ranges(text, config)
    only = next(iter(configured)) if len(configured) == 1 else None

    def package_for(rule: str, ranges: list[tuple[int, int, str]] = (), position: int = 0) -> str | None:
        named = prefixes.get(rule.split("/")[0].lower())
        return named or next((package for start, end, package in ranges if start <= position < end), None)

    for match in LINT_LINE.finditer(text):
        rule = match["rule"]
        package = package_for(rule, findings, match.start())
        if not package:
            continue
        message = []
        for line in text[match.end():match.end() + 1200].splitlines()[1:]:  # the indented explanation below
            if not line.strip() or LINT_LINE.match(line) or not line.startswith(("    ", "\t")):
                break
            message.append(line.strip())
        told, file = " ".join(message), found.relative(match["file"].strip())
        found.add(package, file, rule, re.sub(r"\d+", "N", told or rule), f"{rule}: {told}" if told else rule,
                  f"lint output reported {rule} in {file}")

    for match in UNEXPLAINED.finditer(text):
        rule, file = match["rule"], found.relative(match["file"])
        package = package_for(rule, sections, match.start()) or only
        if package:
            found.add(package, file, rule, "baseline-unexplained", f"{rule}: baseline entry has no reason",
                      f"lint-baseline.json entry for {rule} in {file} has no reason")

    for file, rule, old, new in _raised_counts(text):
        package, file = package_for(rule) or only, found.relative(file)
        if package:
            found.add(package, file, rule, f"baseline:{old}->{new}",
                      f"lint-baseline.json count raised {old} -> {new} for {rule}" if old
                      else f"lint-baseline.json added {rule} (count {new})",
                      f"lint-baseline.json increased accepted count for {rule} in {file}")
    return list(found.events.values())
