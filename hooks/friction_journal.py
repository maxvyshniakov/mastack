"""The friction journal: moments an agent misread or misused one of your packages, one JSON line each.

The format is repo-kit's friction schema (`repo-kit friction report` and `export` read it), taken from
`friction-contract.json` beside this file: a pinned copy of repo-kit's contract, changed only by copying repo-kit's
file and updating FRICTION_CONTRACT_SHA256. Its version, fields, kinds, limits, line encoding, session variables and
fingerprint rule are read from it; tests/friction_contract_test.py runs its golden cases against this writer.

    {"v": 1, "ts": ISO time, "project", "package", "kind", "component", "rule", "detail", "session", "source",
     "why", "file", "fingerprint"}

The file is `$FRICTION_JOURNAL`, else `$XDG_STATE_HOME/friction/events.jsonl` (`~/.local/state` without it);
`FRICTION_JOURNAL=off` turns every writer off. Everything stays on the machine.

Which packages count comes from `$MASTACK_CONFIG/friction.json` (default `~/.config/mastack/friction.json`):

    {
      "scopes": ["@scope/"],                          module prefixes whose type errors count
      "packages": {
        "@scope/ui-kit": {
          "repo": "~/ui-kit",                         package's own repository root (excluded from consumer friction)
          "aliases": ["UI Kit"],                      how people name it in prose (its last segment counts too)
          "prefixes": ["uk"],                         optional extra lane/worktree prefixes (alias: `worktree_prefixes`)
          "lint_prefixes": ["alt-prefix"],            optional extra lint rule prefixes for `lint-finding`
          "types": ["~/ui-kit/dist/index.d.ts"]       declaration files whose exports are its component names
        }
      }
    }

Without the file, no package is configured, so package-specific events (`type-error`, `lint-finding`) are skipped;
tool-level notes such as `large-bash-output` still record unless `FRICTION_JOURNAL=off`.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path

import hook_io

CONTRACT_FILE = Path(__file__).resolve().with_name("friction-contract.json")
FRICTION_CONTRACT_SHA256 = "28da0c2c47b8cfb2a02bb2e9bc5081e9dfd1ba5d87446ca5b47afa5e4f331af6"
CONTRACT = json.loads(CONTRACT_FILE.read_text(encoding="utf-8"))
_FIELDS = CONTRACT["schema"]["fields"]

SCHEMA = CONTRACT["schema"]["version"]
KINDS = tuple(CONTRACT["schema"]["kinds"])
FIELDS = tuple(field["name"] for field in _FIELDS)
DETAIL_LIMIT = CONTRACT["schema"]["limits"]["detail"]  # UTF-16 code units, as JavaScript counts a string
LINE_LIMIT = CONTRACT["schema"]["limits"]["line"]
SESSION_ENV = tuple(CONTRACT["build"]["session"]["env"])
_TS = re.compile(next(field for field in _FIELDS if field["name"] == "ts")["pattern"], re.ASCII)
_REQUIRED_TEXT = tuple(field["name"] for field in _FIELDS
                       if field["required"] and field["type"] == "string" and not field.get("format") and not field.get("oneOf"))
_STRING_FIELDS = tuple(field["name"] for field in _FIELDS if field["type"] == "string" and not field.get("format"))
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")
# The ISO 8601 shapes JavaScript's Date.parse takes for a time that starts like the contract's pattern, so this
# writer refuses no time repo-kit's reader keeps: 24:00 only as the end of a day, any day up to 31, z or Z,
# an offset with or without its colon, any number of fraction digits.
_JS_TIME = re.compile(r"\d{4}-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?(?:[Zz]|([+-])(\d\d):?(\d\d))?", re.ASCII)

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# tsc: `src/a.tsx(12,5): error TS2322: ...` and the pretty `src/a.tsx:12:5 - error TS2322: ...`.
TS_ERROR = re.compile(r"^[ \t]*(?P<file>[^\s:()'\"][^:()'\"\r\n]*?)(?:\((?P<line>\d+),\d+\)|:(?P<line2>\d+):\d+)"
                      r"[ \t]*:?[ \t]*(?:-[ \t]*)?error[ \t]+(?P<code>TS\d{4,5})[ \t]*:[ \t]*(?P<message>.+)$", re.M)
SPECIFIER = re.compile(r"['\"](@[\w.-]+/[\w.-]+)(/[\w./-]*)?['\"]")
EXPORT_MEMBER = re.compile(r"(?:no exported member(?: named)?|has no default export) '([\w$]+)'")
PASCAL = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)*)\b")
SUFFIXES = ("Props", "Variants", "Variant", "Options", "Option", "Size", "State", "Config", "Type", "Element", "Ref")
IMPORT = re.compile(r"import\s+(?:type\s+)?([\w$\s{},*]+?)\s+from\s+['\"](@[\w.-]+/[\w.-]+)(?:/[^'\"]*)?['\"]")
EXPORTS = re.compile(r"export\s*\{([^}]*)\}|export\s+(?:declare\s+)?(?:function|const|class|let)\s+([A-Z][\w$]*)")


def journal_path(env=None) -> Path | None:
    env = os.environ if env is None else env
    if env.get("FRICTION_JOURNAL") == "off":
        return None
    if env.get("FRICTION_JOURNAL"):
        return Path(env["FRICTION_JOURNAL"]).expanduser()
    state = Path(env["XDG_STATE_HOME"]) if env.get("XDG_STATE_HOME") else Path.home() / ".local" / "state"
    return state / "friction" / "events.jsonl"


def config_dir(env=None) -> Path:
    import hook_io
    return hook_io.config_dir(env)


def load_config(env=None) -> dict:
    """The friction settings, {} when the file is missing or unreadable (fail open: then nothing is logged)."""
    try:
        data = json.loads((config_dir(env) / "friction.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def packages(config: dict) -> dict:
    found = config.get("packages")
    return {name: spec if isinstance(spec, dict) else {} for name, spec in found.items()} if isinstance(found, dict) else {}


def scopes(config: dict) -> list[str]:
    listed = [s for s in config.get("scopes", []) if isinstance(s, str) and s]
    return listed + [name for name in packages(config) if name not in listed]


def package_of(specifier: str, config: dict) -> str | None:
    """The configured package a module specifier belongs to: `@s/kit/icons` -> `@s/kit` when `@s/` is a scope."""
    if not specifier.startswith("@") or "/" not in specifier:
        return None
    name = "/".join(specifier.split("/")[:2])
    return name if any(name == scope or name.startswith(scope) for scope in scopes(config)) else None


def types_of(spec: dict) -> list[str]:
    """Normalized non-empty `types` path strings for a package config entry."""
    types = spec.get("types", []) if isinstance(spec, dict) else []
    raw = [types] if isinstance(types, str) else types if isinstance(types, list) else []
    return [entry for entry in raw if isinstance(entry, str) and entry.strip()]


def component_names(config: dict) -> dict[str, str]:
    """Exported PascalCase names of each configured package, from its declaration files: {name: package}."""
    names: dict[str, str] = {}
    for package, spec in packages(config).items():
        for entry in types_of(spec):
            try:
                text = Path(entry).expanduser().read_text(encoding="utf-8")
            except OSError:
                continue
            for braces, single in EXPORTS.findall(text):
                for item in braces.split(",") if braces else [single]:
                    item = item.strip()
                    if not item or item.startswith("type "):
                        continue
                    name = item.split(" as ")[-1].strip()
                    if re.fullmatch(r"[A-Z][A-Za-z0-9]+", name):
                        names.setdefault(name, package)
    return names


def aliases(config: dict) -> dict[str, str]:
    """Prose names of each package, lowercased: {alias: package}."""
    found: dict[str, str] = {}
    for package, spec in packages(config).items():
        listed = spec.get("aliases", [])
        for alias in [package, package.split("/")[-1], *(listed if isinstance(listed, list) else [])]:
            if isinstance(alias, str) and len(alias) >= 3:
                found[alias.lower()] = package
    return found


_RESOLVED_REPO_CACHE: dict[str, Path] = {}


def _exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _normalize_path(raw) -> Path | None:
    if raw is None:
        return None
    try:
        text = os.fspath(raw)
    except TypeError:
        text = str(raw)
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    if not text.strip():
        return None
    try:
        return Path(os.path.abspath(os.path.expanduser(text)))
    except OSError:
        return None


def project_root(cwd) -> Path | None:
    start = _normalize_path(cwd)
    if start is None:
        return None
    return next((d for d in [start, *start.parents] if _exists(d / ".git")), None)


def _derived_prefixes(names: set[str], extra=()) -> set[str]:
    """Short lane/worktree prefixes derived from multi-word repo/package names (e.g. `grid-kit` -> `gk`)."""
    found: set[str] = set()
    for name in names:
        parts = [p for p in re.split(r"[-_]+", name.strip()) if p]
        if len(parts) >= 2:
            initials = "".join(p[0].lower() for p in parts)
            if len(initials) >= 2:
                found.add(initials)
    if isinstance(extra, (list, tuple, set)):
        for item in extra:
            if isinstance(item, str) and len(item.strip()) >= 2:
                found.add(item.strip().lower())
    return found


def _is_lane_shape(low: str, token: str) -> bool:
    """Whether `low` matches an explicit worktree/lane naming shape rooted at `token`."""
    esc = re.escape(token)
    return bool(re.fullmatch(
        rf"{esc}(?:"
        r"-\d+[a-z]?(?:[-_.][a-z0-9._-]+)?"
        r"|\d+[a-z]?[-_][a-z0-9._-]+"
        r"|(?:[-_.][a-z0-9._-]*)?\.scratch"
        r"|(?:[-_][a-z0-9._-]+)*-checkout-\d+"
        r")",
        low,
    ))


def _dirname_matches_identity(dirname: str, repo_names: set[str], prefixes: set[str]) -> bool:
    """Whether a worktree/project directory name matches a package's exact repo name or explicit lane shape."""
    low = dirname.strip().lower()
    if not low or low == "unknown":
        return False
    for rname in repo_names:
        if len(rname) >= 2 and (low == rname or _is_lane_shape(low, rname)):
            return True
    for pfx in prefixes:
        if len(pfx) >= 2 and _is_lane_shape(low, pfx):
            return True
    return False


def _canonical_repo_root(cwd, *, known_repos=(),
                         repo_identities: dict[Path, tuple[set[str], set[str]]] | None = None) -> Path | None:
    """Resolved main repository root for `cwd` (unwrapping linked git worktrees, with deleted-worktree fallback)."""
    start = _normalize_path(cwd)
    if start is None:
        return None
    root = project_root(start)
    if root is not None:
        canon: Path | None = None
        git = root / ".git"
        if _is_file(git):
            try:
                match = re.search(r"^gitdir:\s*(.+)$", git.read_text(encoding="utf-8", errors="replace"), re.M)
            except OSError:
                match = None
            if match:
                try:
                    gitdir = (root / match.group(1).strip()).resolve()
                except OSError:
                    gitdir = None
                if gitdir is not None:
                    marker = f"{os.sep}.git{os.sep}worktrees{os.sep}"
                    text = str(gitdir)
                    if marker in text:
                        try:
                            canon = Path(text.split(marker)[0]).resolve()
                        except OSError:
                            canon = Path(text.split(marker)[0])
        if canon is None:
            try:
                canon = root.resolve()
            except OSError:
                canon = root
        _RESOLVED_REPO_CACHE[str(start)] = canon
        _RESOLVED_REPO_CACHE[str(root)] = canon
        return canon

    for candidate in [start, *start.parents]:
        cached = _RESOLVED_REPO_CACHE.get(str(candidate))
        if cached is not None:
            return cached
    if not known_repos:
        return None
    posix = start.as_posix()
    t3_match = re.search(r"/\.t3/worktrees/([^/]+)(?:/|$)", posix)
    t3_name = t3_match.group(1).lower() if t3_match else None
    claude_wt_match = re.search(r"/\.claude/worktrees/([^/]+)(?:/|$)", posix)
    claude_wt_name = claude_wt_match.group(1) if claude_wt_match else None
    claude_parent = _normalize_path(posix.split("/.claude/worktrees/", 1)[0]) if claude_wt_match else None

    for repo in known_repos:
        if start == repo or repo in start.parents:
            return repo
        if claude_parent is not None and (claude_parent == repo or repo in claude_parent.parents):
            return repo
        wt_dir = repo / ".git" / "worktrees"
        try:
            wt_entries = list(wt_dir.iterdir()) if wt_dir.is_dir() else []
        except OSError:
            wt_entries = []
        for entry in wt_entries:
            gitdir_file = entry / "gitdir"
            if not _is_file(gitdir_file):
                continue
            try:
                recorded = _normalize_path(gitdir_file.read_text(encoding="utf-8", errors="replace").strip())
            except OSError:
                recorded = None
            if recorded is not None:
                wt_root = recorded.parent if recorded.name == ".git" else recorded
                if start == wt_root or wt_root in start.parents:
                    return repo

    # Existing non-git directories are not deleted worktrees.
    if _exists(start):
        return None

    if t3_match:
        t3_matches = [repo for repo in known_repos if repo.name.lower() == t3_name]
        return t3_matches[0] if len(t3_matches) == 1 else None

    raw_identities: dict[Path, tuple[set[str], set[str]]] = {}
    prefix_owners: dict[str, set[Path]] = {}
    for repo in known_repos:
        if repo_identities and repo in repo_identities:
            names, prefixes = repo_identities[repo]
        else:
            names = {repo.name.lower()} if repo.name else set()
            prefixes = _derived_prefixes(names)
        raw_identities[repo] = (names, prefixes)
        for pfx in prefixes:
            prefix_owners.setdefault(pfx, set()).add(repo)
    ambiguous = {pfx for pfx, owners in prefix_owners.items() if len(owners) > 1}

    def identity_of(repo: Path) -> tuple[set[str], set[str]]:
        names, prefixes = raw_identities[repo]
        return names, prefixes - ambiguous

    if claude_wt_match:
        if claude_parent is not None and project_root(claude_parent) is not None:
            return _canonical_repo_root(claude_parent)
        wt_matches = [repo for repo in known_repos
                      if _dirname_matches_identity(claude_wt_name, *identity_of(repo))]
        return wt_matches[0] if len(wt_matches) == 1 else None

    if start.name:
        matches = [repo for repo in known_repos
                   if _dirname_matches_identity(start.name, *identity_of(repo))]
        if len(matches) == 1:
            return matches[0]
    return None


def project_name(cwd) -> str:
    """The repository a directory belongs to, by name; a linked worktree names its main repository."""
    canon = _canonical_repo_root(cwd)
    if canon is not None:
        return canon.name or "unknown"
    start = _normalize_path(cwd)
    return (start.name if start is not None else "") or "unknown"


def fingerprint(*parts) -> str:
    """The contract's key of a fact: sha256 of the parts as text joined by NUL, its first 16 hex digits."""
    rule = CONTRACT["fingerprint"]
    text = rule["separator"].join(str(p) for p in parts)
    return hashlib.new(rule["algorithm"], text.encode(rule["encoding"])).hexdigest()[:rule["length"]]


def _units(text: str) -> int:
    """Length in UTF-16 code units, as JavaScript counts a string: the unit of the contract's limits."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _cut(text: str, units: int) -> str:
    """The first `units` UTF-16 code units; like JavaScript's slice it may leave half a surrogate pair."""
    return text.encode("utf-16-le", "surrogatepass")[:2 * units].decode("utf-16-le", "surrogatepass")


def session_id(env) -> str | None:
    return next((env[name] for name in SESSION_ENV if env.get(name)), None)


def build_event(fields: dict, *, cwd=None, env=None, now: datetime | None = None) -> dict:
    """An event by the contract's build rule: missing, null or empty fields are null, detail is a string cut to
    DETAIL_LIMIT, ts defaults to `now`, project to the repository of `cwd`, session to SESSION_ENV in `env`."""
    env = {} if env is None else env

    def text(value):
        return None if value is None or value == "" else str(value)

    ts = fields.get("ts")
    if ts is None:
        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="milliseconds")
        ts = ts.replace("+00:00", "Z")
    project = text(fields.get("project"))
    if project is None and cwd is not None:
        project = project_name(cwd)
    session = text(fields.get("session"))
    return {"v": SCHEMA, "ts": ts, "project": project, "package": text(fields.get("package")) or "",
            "kind": fields.get("kind"), "component": text(fields.get("component")), "rule": text(fields.get("rule")),
            "detail": _cut(text(fields.get("detail")) or "", DETAIL_LIMIT),
            "session": session if session is not None else session_id(env), "source": text(fields.get("source")),
            "why": text(fields.get("why")), "file": text(fields.get("file")), "fingerprint": text(fields.get("fingerprint"))}


def event(*, package: str, kind: str, project: str, source: str, ts: str | None = None, component=None, rule=None,
          detail: str = "", session=None, why=None, file=None, fp=None) -> dict:
    return build_event({"ts": ts or None, "project": project, "package": package, "kind": kind, "component": component,
                        "rule": rule, "detail": detail, "session": session, "source": source, "why": why, "file": file,
                        "fingerprint": fp})


def _parses(ts: str) -> bool:
    """Whether JavaScript's Date.parse takes the time (held to the contract's edge-time cases)."""
    match = _JS_TIME.fullmatch(ts)
    if not match:
        return False
    month, day, hour, minute, second, fraction, sign, offset_hours, offset_minutes = match.groups()
    hour, minute, second = int(hour), int(minute), int(second or 0)
    if not (1 <= int(month) <= 12 and 1 <= int(day) <= 31 and minute <= 59 and second <= 59 and hour <= 24):
        return False
    if hour == 24 and (minute or second or int(fraction or 0)):
        return False
    return not sign or (int(offset_hours) <= 23 and int(offset_minutes) <= 59)


def problems(item) -> list[str]:
    """What makes an item no event of this schema, in the contract's order; [] for a valid one."""
    if not isinstance(item, dict):
        return ["an event is a JSON object"]
    found = []
    version = item.get("v")
    if isinstance(version, bool) or not isinstance(version, (int, float)) or version != SCHEMA:
        found.append(f"v must be {SCHEMA}")
    ts = item.get("ts")
    if not isinstance(ts, str) or not _TS.match(ts) or not _parses(ts):
        found.append("ts must be an ISO 8601 time")
    for field in _REQUIRED_TEXT:
        if not isinstance(item.get(field), str) or not item[field].strip():
            found.append(f"{field} is required")
    if item.get("kind") not in KINDS:
        found.append(f"kind must be one of {', '.join(KINDS)}")
    for field in _STRING_FIELDS:
        if item.get(field) is not None and not isinstance(item[field], str):
            found.append(f"{field} must be a string or null")
    if isinstance(item.get("detail"), str) and _units(item["detail"]) > DETAIL_LIMIT:
        found.append(f"detail is longer than {DETAIL_LIMIT} characters")
    return found


def _json(item: dict) -> str:
    """Compact JSON as JavaScript's JSON.stringify writes it: raw UTF-8, a lone surrogate as \\udxxx."""
    text = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    return _LONE_SURROGATE.sub(lambda match: f"\\u{ord(match.group()):04x}", text)


def journal_event(item):
    """An event as the contract's write rule hands it to the journal: every field in FIELDS order (a missing one None),
    then the fields the schema does not name, and a string detail cut to DETAIL_LIMIT. A non-dict is left as is."""
    if not isinstance(item, dict):
        return item
    ready = {name: item.get(name) for name in FIELDS}
    ready.update((key, value) for key, value in item.items() if key not in ready)
    if isinstance(ready["detail"], str):
        ready["detail"] = _cut(ready["detail"], DETAIL_LIMIT)
    return ready


def line(item: dict) -> str:
    """The journal line of an event in schema order; when longer than LINE_LIMIT its detail loses the excess, once."""
    ready = journal_event(item)
    text = _json(ready)
    over = _units(text) - LINE_LIMIT
    if over <= 0 or not isinstance(ready["detail"], str):
        return text
    return _json({**ready, "detail": _cut(ready["detail"], max(0, _units(ready["detail"]) - over))})


@contextmanager
def journal_lock(path: Path):
    """Advisory exclusive lock on `<journal>.lock` so concurrent `append` and `purge` do not race."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = path.with_name(f"{path.name}.lock")
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def append(events: list[dict], env=None) -> int:
    """Append valid events, one line each in one write; returns how many. Never raises: an event with problems is
    left out and logged to the hooks' guard.log, an unwritable journal is silent."""
    path = journal_path(env)
    if not path:
        return 0
    good = []
    for item in map(journal_event, events):
        found = problems(item)
        if found:
            kind = item.get("kind") if isinstance(item, dict) else None
            hook_io.log("guard.log", f"friction journal refused a {kind} event: {'; '.join(found)}")
        else:
            good.append(item)
    if not good:
        return 0
    payload = "".join(line(item) + "\n" for item in good).encode("utf-8")
    try:
        with journal_lock(path):
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                view = memoryview(payload)
                written = 0
                while written < len(view):
                    written += os.write(fd, view[written:])
            finally:
                os.close(fd)
    except OSError:
        return 0
    return len(good)


def read(env=None) -> list[dict]:
    path = journal_path(env)
    if not path:
        return []
    found = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and item.get("v") == SCHEMA:
                    found.append(item)
    except OSError:
        pass
    return found


def _imports(path: Path, config: dict) -> dict[str, str]:
    """{imported name: package} for the configured packages a source file imports from."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:400_000]
    except OSError:
        return {}
    found: dict[str, str] = {}
    for clause, specifier in IMPORT.findall(text):
        package = package_of(specifier, config)
        if not package:
            continue
        for item in re.split(r"[\s,{}]+", clause.replace(" as ", " ")):
            if re.fullmatch(r"[A-Za-z_$][\w$]*", item) and item != "type":
                found[item] = package
    return found


def _base(name: str) -> str:
    for suffix in SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def _package_repo_roots(config: dict) -> dict[str, set[Path]]:
    """Map each configured package to the canonical repo root(s) that own it."""
    roots: dict[str, set[Path]] = {}
    for pkg_name, spec in packages(config).items():
        found: set[Path] = set()
        repo = spec.get("repo")
        if isinstance(repo, str) and repo.strip():
            p = _normalize_path(repo)
            if p is not None:
                if _exists(p):
                    canon = _canonical_repo_root(p)
                    found.add(canon if canon is not None else p)
                else:
                    found.add(p)
        else:
            for entry in types_of(spec):
                t_path = _normalize_path(entry)
                if t_path is None or "node_modules" in t_path.parts or not _exists(t_path.parent):
                    continue
                canon = _canonical_repo_root(t_path.parent)
                if canon is None:
                    continue
                pkg_mismatch = False
                cur = t_path.parent
                while True:
                    manifest_file = cur / "package.json"
                    if _is_file(manifest_file):
                        try:
                            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            manifest = None
                        if isinstance(manifest, dict) and isinstance(manifest.get("name"), str) and manifest["name"]:
                            if manifest["name"] != pkg_name:
                                pkg_mismatch = True
                            break
                    if cur == canon or cur.parent == cur:
                        break
                    cur = cur.parent
                if not pkg_mismatch:
                    found.add(canon)
        if found:
            roots[pkg_name] = found
    return roots


def _package_repo_identities(config: dict) -> dict[str, tuple[set[Path], set[str], set[str]]]:
    """Map each configured package to (repo_roots, repo_names, non_ambiguous_lane_prefixes)."""
    roots_by_pkg = _package_repo_roots(config)
    raw: dict[str, tuple[set[Path], set[str], set[str]]] = {}
    prefix_owners: dict[str, set[object]] = {}
    for pkg_name, spec in packages(config).items():
        roots = roots_by_pkg.get(pkg_name, set())
        short = pkg_name.split("/")[-1].lower()
        names = {r.name.lower() for r in roots if r.name}
        if short:
            names.add(short)
        extra = spec.get("prefixes") or spec.get("worktree_prefixes") or ()
        prefixes = _derived_prefixes(names, extra)
        raw[pkg_name] = (roots, names, prefixes)
        owner: object = frozenset(roots) if roots else pkg_name
        for pfx in prefixes:
            prefix_owners.setdefault(pfx, set()).add(owner)
    ambiguous = {pfx for pfx, owners in prefix_owners.items() if len(owners) > 1}
    return {
        pkg_name: (roots, names, prefixes - ambiguous)
        for pkg_name, (roots, names, prefixes) in raw.items()
    }


def _repo_identity_map(
    config: dict,
    *,
    identities: dict[str, tuple[set[Path], set[str], set[str]]] | None = None,
) -> tuple[dict[str, set[Path]], set[Path], dict[Path, tuple[set[str], set[str]]]]:
    """Return (own_repos_by_pkg, all_own_roots, repo_identities_by_root) for canonical repo resolution."""
    identities = _package_repo_identities(config) if identities is None else identities
    own_repos: dict[str, set[Path]] = {}
    all_own: set[Path] = set()
    by_root: dict[Path, tuple[set[str], set[str]]] = {}
    for pkg_name, (roots, names, prefixes) in identities.items():
        if roots:
            own_repos[pkg_name] = roots
            all_own.update(roots)
            for repo in roots:
                existing_names, existing_prefixes = by_root.get(repo, (set(), set()))
                by_root[repo] = (existing_names | names, existing_prefixes | prefixes)
    return own_repos, all_own, by_root


def is_own_repo_project(
    project_or_cwd,
    package: str,
    config: dict,
    *,
    identities: dict[str, tuple[set[Path], set[str], set[str]]] | None = None,
) -> bool:
    """Whether `project_or_cwd` (a path or recorded project name) belongs to `package`'s own repository or worktree."""
    if not project_or_cwd or not package:
        return False
    identities = _package_repo_identities(config) if identities is None else identities
    entry = identities.get(package)
    if entry is None:
        return False
    repo_roots, repo_names, prefixes = entry
    raw = os.fspath(project_or_cwd) if isinstance(project_or_cwd, Path) else str(project_or_cwd)
    raw = raw.strip()
    if not raw or raw == "unknown":
        return False
    if isinstance(project_or_cwd, Path) or "/" in raw or os.sep in raw:
        start = _normalize_path(raw)
        if start is None:
            return False
        live_root = project_root(start)
        if live_root is not None:
            canon = _canonical_repo_root(start)
            if canon is not None and canon in repo_roots:
                return True
            if not repo_roots and canon is not None and canon.name.lower() in repo_names:
                return True
            return False
        for repo in repo_roots:
            if start == repo or repo in start.parents:
                return True
        # Existing non-git directories are not deleted worktrees.
        if _exists(start):
            return False
        posix = start.as_posix()
        t3_match = re.search(r"/\.t3/worktrees/([^/]+)(?:/|$)", posix)
        if t3_match:
            return t3_match.group(1).lower() in repo_names
        claude_match = re.search(r"/\.claude/worktrees/([^/]+)(?:/|$)", posix)
        if claude_match:
            parent_before = _normalize_path(posix.split("/.claude/worktrees/", 1)[0])
            if parent_before is not None:
                if any(parent_before == r or r in parent_before.parents for r in repo_roots):
                    return True
                parent_canon = _canonical_repo_root(parent_before)
                if parent_canon is not None:
                    if repo_roots:
                        return parent_canon in repo_roots
                    return parent_canon.name.lower() in repo_names
            return _dirname_matches_identity(claude_match.group(1), repo_names, prefixes)
        return bool(start.name) and _dirname_matches_identity(start.name, repo_names, prefixes)
    return _dirname_matches_identity(raw, repo_names, prefixes)


def is_self_referential_event(
    item: dict,
    config: dict,
    *,
    identities: dict[str, tuple[set[Path], set[str], set[str]]] | None = None,
) -> bool:
    """Whether a recorded journal event is self-referential (event's project is its own package's repo/worktree)."""
    if not isinstance(item, dict):
        return False
    pkg = item.get("package")
    proj = item.get("project")
    if not isinstance(pkg, str) or not isinstance(proj, str):
        return False
    identities = _package_repo_identities(config) if identities is None else identities
    if pkg not in identities:
        return False
    return is_own_repo_project(proj, pkg, config, identities=identities)


def _cwd_is_own_repo(
    cwd,
    cwd_repo: Path | None,
    package: str,
    config: dict,
    own_repos: dict[str, set[Path]],
    identities: dict[str, tuple[set[Path], set[str], set[str]]],
) -> bool:
    """Whether the command's directory belongs to `package`'s own repo (deleted-worktree heuristic only if unresolved)."""
    if cwd_repo is not None:
        pkg_roots = own_repos.get(package)
        if pkg_roots:
            return cwd_repo in pkg_roots
        entry = identities.get(package)
        return bool(entry and cwd_repo.name.lower() in entry[1])
    return cwd is not None and is_own_repo_project(cwd, package, config, identities=identities)


def type_errors(text: str, cwd, config: dict, *, session=None, source: str, ts: str | None = None,
                read_files: bool = True, repo_root: str | Path | None = None,
                identities: dict[str, tuple[set[Path], set[str], set[str]]] | None = None) -> list[dict]:
    """Events for the TypeScript errors in tool output that are about a configured package.

    An error counts when its message names a module under a configured scope, or names a type or component
    (`ButtonProps`, `CollapsibleTrigger`) that the erroring file imports from a configured package. Ordinary
    application type errors and errors inside the package's own repository never count. Each event's `why` says
    which held."""
    if "error TS" not in text or not scopes(config):
        return []
    text = ANSI.sub("", text)
    identities = _package_repo_identities(config) if identities is None else identities
    own_repos, all_own, repo_identities = _repo_identity_map(config, identities=identities)
    cwd_repo = (_canonical_repo_root(repo_root, known_repos=all_own, repo_identities=repo_identities)
                if repo_root is not None else None) \
        or _canonical_repo_root(cwd, known_repos=all_own, repo_identities=repo_identities)
    root = project_root(cwd)
    project = cwd_repo.name if cwd_repo is not None and cwd_repo.name else project_name(cwd)
    norm_cwd = _normalize_path(cwd)
    events, seen = [], set()
    for match in TS_ERROR.finditer(text):
        code, message, file = match.group("code"), match.group("message").strip(), match.group("file").strip()
        tail = text[match.end():match.end() + 600].split("\n")[1:3]
        more = " ".join(line.strip() for line in tail if line.startswith((" ", "\t")) and "error TS" not in line)
        full = f"{message} {more}".strip()
        package = component = why = None
        for spec_match in SPECIFIER.finditer(full):
            package = package_of(spec_match.group(1), config)
            if package:
                member = EXPORT_MEMBER.search(full)
                component = member.group(1) if member else None
                why = f"the {code} message names {spec_match.group(1)}{spec_match.group(2) or ''}"
                break
        if not package and read_files:
            candidates = ([norm_cwd / file] if norm_cwd is not None else []) + ([root / file] if root else [])
            source_file = next((c for c in candidates if _is_file(c)), None)
            imported = _imports(source_file, config) if source_file else {}
            for name in PASCAL.findall(full):
                for candidate in (name, _base(name)):
                    if candidate in imported:
                        package, component = imported[candidate], candidate
                        why = f"the {code} message names {name}; {file} imports {candidate} from {package}"
                        break
                if package:
                    break
        if not package:
            continue
        if _cwd_is_own_repo(cwd, cwd_repo, package, config, own_repos, identities):
            continue
        relative = file
        if root and Path(file).is_absolute():
            try:
                relative = str(Path(file).relative_to(root))
            except ValueError:
                relative = Path(file).name
        key = fingerprint(project, relative, code, re.sub(r"\d+", "N", message))
        if key in seen:
            continue
        seen.add(key)
        events.append(event(package=package, kind="type-error", project=project, source=source, ts=ts,
                            component=component, rule=code, detail=f"{code}: {full}", session=session, why=why,
                            file=relative, fp=key))
    return events


_LINT_LINE = re.compile(
    r"^[ \t]{1,4}(?P<file>[^\s:'\"][^:'\"\r\n]*?):(?P<line>\d+):(?P<col>\d+)"
    r"[ \t]{2,}(?P<rule>(?:[\w-]+/[\w-]+|\*))[ \t]*$",
    re.M,
)
_LINT_BANNER = re.compile(r"^[ \t]*(?P<brand>[A-Za-z][A-Za-z0-9 _-]{1,40}?)\s+lint findings beyond\s+\S+:", re.M | re.I)
_LINT_SUMMARY = re.compile(r"^(?P<tool>[a-z][a-z0-9_-]*)-lint:\s+(?P<new>\d+)\s+new,\s+\d+\s+accepted", re.M | re.I)
_LINT_UNEXPLAINED = re.compile(
    r"^(?P<baseline>\S*lint-baseline\.json):\s+(?P<file>\S+)\s+(?P<rule>(?:[\w-]+/[\w-]+|\*))\s+has no reason\.",
    re.M,
)
_BASELINE_DIFF_HEADER = re.compile(r"^(?:diff --git .+lint-baseline\.json|\+\+\+ b/.*lint-baseline\.json)", re.M)
_DIFF_KEY_LINE = re.compile(r'^(?P<sign>[ +])[ \t]*"(?P<key>[^"]+)"[ \t]*:[ \t]*\{')
_DIFF_COUNT_LINE = re.compile(r'^(?P<sign>[+-])[ \t]*"count"[ \t]*:[ \t]*(?P<count>\d+)')


def has_lint_signal(text: str) -> bool:
    """Fast check whether tool output may contain package lint findings or lint-baseline.json count increases."""
    return isinstance(text, str) and (
        "lint-baseline.json" in text
        or "lint findings beyond" in text
        or "-lint:" in text
        or bool(_LINT_LINE.search(text))
    )


def _lint_prefix_map(config: dict) -> dict[str, str]:
    """Map lowercased lint rule prefix -> configured package name."""
    mapping: dict[str, str] = {}
    for pkg_name, spec in packages(config).items():
        short = pkg_name.split("/")[-1].lower()
        if short:
            mapping[short] = pkg_name
        extra = spec.get("lint_prefixes", [])
        if isinstance(extra, list):
            for pfx in extra:
                if isinstance(pfx, str) and pfx.strip():
                    mapping[pfx.strip().lower()] = pkg_name
    return mapping


def _banner_ranges(text: str, config: dict) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]]:
    """Track `<Brand> lint findings beyond ...:` banners and `<tool>-lint:` summaries sequentially.

    Returns (finding_ranges, section_ranges) as lists of `(start, end, package)`.
    """
    alias_lookup: dict[str, str] = {}
    for alias, pkg in aliases(config).items():
        alias_lookup[alias] = pkg
        alias_lookup[re.sub(r"[\s_-]+", "-", alias)] = pkg

    def lookup(name: str) -> str | None:
        low = name.strip().lower()
        return alias_lookup.get(low) or alias_lookup.get(re.sub(r"[\s_-]+", "-", low))

    banners = list(_LINT_BANNER.finditer(text))
    finding_ranges: list[tuple[int, int, str]] = []
    section_ranges: list[tuple[int, int, str]] = []
    for idx, banner in enumerate(banners):
        pkg = lookup(banner.group("brand"))
        start = banner.end()
        next_start = banners[idx + 1].start() if idx + 1 < len(banners) else len(text)
        footer = re.search(r"\n(?:Fix them using |[a-z][a-z0-9_-]*-lint:\s+\d+\s+new\b)", text[start:next_start], re.I)
        findings_end = start + footer.start() if footer else next_start
        if not pkg:
            summary = _LINT_SUMMARY.search(text, start, next_start)
            if summary:
                pkg = lookup(summary.group("tool"))
        if pkg:
            finding_ranges.append((start, findings_end, pkg))
            section_ranges.append((banner.start(), next_start, pkg))

    # Summaries that appear outside any banner section still scope preceding unexplained lines.
    prev_end = 0
    for summary in _LINT_SUMMARY.finditer(text):
        pos = summary.start()
        if any(s <= pos < e for s, e, _ in section_ranges):
            prev_end = summary.end()
            continue
        pkg = lookup(summary.group("tool"))
        if pkg:
            section_ranges.append((prev_end, summary.end(), pkg))
        prev_end = summary.end()

    return finding_ranges, section_ranges


def lint_findings(text: str, cwd, config: dict, *, session=None, source: str, ts: str | None = None,
                  repo_root: str | Path | None = None,
                  identities: dict[str, tuple[set[Path], set[str], set[str]]] | None = None) -> list[dict]:
    """Events for package lint findings (ratchet output and lint-baseline.json count increases) in tool output."""
    configured_pkgs = packages(config)
    if not has_lint_signal(text) or not configured_pkgs:
        return []
    text = ANSI.sub("", text)
    identities = _package_repo_identities(config) if identities is None else identities
    own_repos, all_own, repo_identities = _repo_identity_map(config, identities=identities)
    cwd_repo = (_canonical_repo_root(repo_root, known_repos=all_own, repo_identities=repo_identities)
                if repo_root is not None else None) \
        or _canonical_repo_root(cwd, known_repos=all_own, repo_identities=repo_identities)
    root = project_root(cwd)
    project = cwd_repo.name if cwd_repo is not None and cwd_repo.name else project_name(cwd)
    prefix_map = _lint_prefix_map(config)
    finding_ranges, section_ranges = _banner_ranges(text, config)
    single_pkg = next(iter(configured_pkgs)) if len(configured_pkgs) == 1 else None

    def range_pkg(ranges: list[tuple[int, int, str]], pos: int) -> str | None:
        for start, end, pkg in ranges:
            if start <= pos < end:
                return pkg
        return None

    def resolve_pkg(rule: str, pos: int = -1, *, use_sections: bool = False,
                    allow_single_fallback: bool = False) -> str | None:
        if "/" in rule:
            prefix = rule.split("/", 1)[0].lower()
            if prefix in prefix_map:
                return prefix_map[prefix]
        if pos >= 0:
            found = range_pkg(section_ranges if use_sections else finding_ranges, pos)
            if found:
                return found
        if allow_single_fallback and single_pkg is not None:
            return single_pkg
        return None

    def is_own(pkg: str) -> bool:
        return _cwd_is_own_repo(cwd, cwd_repo, pkg, config, own_repos, identities)

    def rel_file(raw_file: str) -> str:
        if root and Path(raw_file).is_absolute():
            try:
                return str(Path(raw_file).relative_to(root))
            except ValueError:
                return Path(raw_file).name
        return raw_file

    events: list[dict] = []
    seen: set[str] = set()

    # 1. Individual lint finding lines (`  file:line:col  rule` + indented message).
    for match in _LINT_LINE.finditer(text):
        rule = match.group("rule").strip()
        pkg = resolve_pkg(rule, match.start())
        if not pkg or is_own(pkg):
            continue
        file = rel_file(match.group("file").strip())
        # Collect indented explanation lines immediately following the finding line.
        msg_lines: list[str] = []
        for tail_line in text[match.end():match.end() + 1200].splitlines()[1:]:
            if not tail_line.strip():
                break
            if _LINT_LINE.match(tail_line):
                break
            if tail_line.startswith(("    ", "\t")):
                msg_lines.append(tail_line.strip())
            else:
                break
        msg = " ".join(msg_lines).strip()
        detail = f"{rule}: {msg}" if msg else rule
        why = f"lint output reported {rule} in {file}"
        key = fingerprint(project, file, rule, re.sub(r"\d+", "N", msg or rule))
        if key in seen:
            continue
        seen.add(key)
        events.append(event(package=pkg, kind="lint-finding", project=project, source=source, ts=ts,
                            component=None, rule=rule, detail=detail, session=session, why=why,
                            file=file, fp=key))

    # 2. Unexplained baseline entries (`lint-baseline.json: <file> <rule> has no reason.`).
    for match in _LINT_UNEXPLAINED.finditer(text):
        rule = match.group("rule").strip()
        pkg = resolve_pkg(rule, match.start(), use_sections=True, allow_single_fallback=True)
        if not pkg or is_own(pkg):
            continue
        file = rel_file(match.group("file").strip())
        detail = f"{rule}: baseline entry has no reason"
        why = f"lint-baseline.json entry for {rule} in {file} has no reason"
        key = fingerprint(project, file, rule, "baseline-unexplained")
        if key in seen:
            continue
        seen.add(key)
        events.append(event(package=pkg, kind="lint-finding", project=project, source=source, ts=ts,
                            component=None, rule=rule, detail=detail, session=session, why=why,
                            file=file, fp=key))

    # 3. Unified diff sections showing new or increased `lint-baseline.json` counts.
    if _BASELINE_DIFF_HEADER.search(text):
        sections = re.split(r"(?=^diff --git )", text, flags=re.M)
        for section in sections:
            if not _BASELINE_DIFF_HEADER.search(section):
                continue
            current_file: str | None = None
            current_rule: str | None = None
            removed_counts: dict[tuple[str, str], int] = {}
            for diff_line in section.splitlines():
                if diff_line.startswith("@@"):
                    current_file = None
                    current_rule = None
                    continue
                key_m = _DIFF_KEY_LINE.match(diff_line)
                if key_m:
                    k = key_m.group("key").strip()
                    if k == "findings":
                        continue
                    if k == "*" or re.fullmatch(r"[\w-]+/[\w-]+", k):
                        current_rule = k
                    elif "/" in k or "." in k:
                        current_file = k
                        current_rule = None
                    continue
                cnt_m = _DIFF_COUNT_LINE.match(diff_line)
                if cnt_m and current_file and current_rule:
                    val = int(cnt_m.group("count"))
                    pair = (current_file, current_rule)
                    if cnt_m.group("sign") == "-":
                        removed_counts[pair] = val
                    else:
                        old_val = removed_counts.pop(pair, 0)
                        if val > old_val:
                            pkg = resolve_pkg(current_rule, allow_single_fallback=True)
                            if not pkg or is_own(pkg):
                                continue
                            file = rel_file(current_file)
                            detail = (f"lint-baseline.json count raised {old_val} -> {val} for {current_rule}"
                                      if old_val else f"lint-baseline.json added {current_rule} (count {val})")
                            why = f"lint-baseline.json increased accepted count for {current_rule} in {file}"
                            key = fingerprint(project, file, current_rule, f"baseline:{old_val}->{val}")
                            if key in seen:
                                continue
                            seen.add(key)
                            events.append(event(package=pkg, kind="lint-finding", project=project, source=source, ts=ts,
                                                component=None, rule=current_rule, detail=detail, session=session,
                                                why=why, file=file, fp=key))
    return events


LARGE_OUTPUT_THRESHOLD = 8_000
_IDENTIFIER = re.compile(CONTRACT["redaction"]["identifier"]["pattern"], re.ASCII)
_SUBCOMMAND_TOOLS = frozenset({
    "git", "gh", "lanefather", "slotfather", "spawnfather", "junkfather",
    "bun", "npm", "pnpm", "yarn", "cargo", "docker", "kubectl", "repo-kit",
})
_SUBCOMMAND_VALUE_FLAGS = frozenset({
    "-C", "--git-dir", "--work-tree", "-c", "-R", "-n", "--namespace", "--context",
})
_WRAPPER_TOOLS = frozenset({"env", "nohup", "nice", "time", "command"})
_WRAPPER_VALUE_FLAGS = frozenset({"-u", "--unset", "-n", "--adjustment", "-C", "--chdir", "-P", "-S", "--split-string"})
_TIMEOUT_VALUE_FLAGS = frozenset({"-k", "--kill-after", "-s", "--signal"})
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_AUTH_HEADER_RE = re.compile(r"(?i)(\bAuthorization\s*:\s*)(?:(?:Bearer|Basic|Token)\s+)?[^\s'\";]+")
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[^\s'\";]+")
_ENV_SECRET_RE = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z_][A-Za-z0-9_]*=)(?:\"[^\"]*\"|'[^']*'|[^\s;&|]+)")
_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]+|AKIA[0-9A-Z]{12,})"
)


def _safe_label(candidate: str, fallback: str = "bash") -> str:
    """Validate and cap a command label against the contract's identifier regex."""
    for value in (candidate, fallback):
        if value:
            capped = value[:80]
            if _IDENTIFIER.fullmatch(capped):
                return capped
    return "bash"


def _redact_command(cmd: str) -> str:
    """Redact inline secrets (env assignments, Authorization/Bearer headers, known token prefixes)."""
    text = _AUTH_HEADER_RE.sub(r"\1<redacted>", cmd)
    text = _BEARER_RE.sub(r"\1<redacted>", text)
    text = _ENV_SECRET_RE.sub(r"\1<redacted>", text)
    text = _TOKEN_RE.sub("<redacted>", text)
    return text


def command_label(command: str | None) -> str:
    """Short identifier of the command a Bash call ran (`git/diff`, `sed`, `lanefather/list`, ...)."""
    if not isinstance(command, str) or not command.strip():
        return "bash"
    # Skip leading `cd <dir> &&` / `;` prefix so the real command is named.
    segments = [seg.strip() for seg in re.split(r"\s*(?:&&|;)\s*", command.strip()) if seg.strip()]
    for segment in segments:
        first_line = segment.splitlines()[0].strip()
        try:
            tokens = shlex.split(first_line)
        except ValueError:
            tokens = first_line.split()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if _ENV_ASSIGN.match(tok):
                i += 1
                continue
            base = os.path.basename(tok)
            if base in _WRAPPER_TOOLS:
                i += 1
                while i < len(tokens):
                    if tokens[i] == "--":
                        i += 1
                        break
                    if tokens[i] in _WRAPPER_VALUE_FLAGS:
                        i += 2
                        continue
                    if tokens[i].startswith("-"):
                        i += 1
                        continue
                    break
                continue
            if base == "timeout":
                i += 1
                while i < len(tokens):
                    if tokens[i] == "--":
                        i += 1
                        break
                    if tokens[i] in _TIMEOUT_VALUE_FLAGS:
                        i += 2
                        continue
                    if tokens[i].startswith("-"):
                        i += 1
                        continue
                    break
                if i < len(tokens):
                    i += 1  # duration
                continue
            break
        if i >= len(tokens):
            continue
        tool = os.path.basename(tokens[i])
        if tool == "cd" and len(segments) > 1:
            continue
        if tool in _SUBCOMMAND_TOOLS:
            j = i + 1
            while j < len(tokens):
                arg = tokens[j]
                if arg == "--":
                    break
                if arg in _SUBCOMMAND_VALUE_FLAGS:
                    j += 2
                    continue
                if arg.startswith("-") or _ENV_ASSIGN.match(arg):
                    j += 1
                    continue
                if "/" in arg or arg.startswith("."):
                    break
                return _safe_label(f"{tool}/{arg}", tool)
        return _safe_label(tool)
    return "bash"


def large_bash_output(text: str, command: str | None, cwd, *, session=None, source: str, ts: str | None = None,
                      threshold: int = LARGE_OUTPUT_THRESHOLD, size: int | None = None) -> dict | None:
    """A friction note when a Bash tool result exceeds `threshold` characters, naming the command."""
    if not isinstance(text, str):
        return None
    actual_size = len(text) if size is None else size
    if actual_size <= threshold:
        return None
    project = project_name(cwd)
    cmd = command.strip() if isinstance(command, str) else ""
    label = command_label(cmd)
    redacted = _redact_command(cmd)
    snippet = " ".join(redacted.split())[:200]
    detail = f"{actual_size} chars: {snippet}" if snippet else f"{actual_size} chars"
    why = f"Bash tool output was {actual_size} characters (over {threshold})"
    key = fingerprint(project, "large-bash-output", label, snippet)
    return event(package="mastack", kind="note", project=project, source=source, ts=ts, component=label,
                 rule="large-bash-output", detail=detail, session=session, why=why, fp=key)
