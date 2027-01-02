"""The role table (models.toml) evaluated on this machine: which model takes a role now.

`bin/role` prints it and `hooks/agent_role.py` reads role defaults from it.

A role lists choices in order; the first available choice wins (honoring local role pins,
`forbid_models`, family and model cooldowns, harness compatibility, and `--family`/`--exclude-family`).
A role with an empty `choices` list is open: no model is set and the caller picks one for the task
(a local pin on it still wins).
"""
from __future__ import annotations

import json
import math
import os
import re
import shlex
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import hook_io

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "models.toml"


class TableError(Exception):
    """models.toml is missing, unreadable, or names something it does not define."""


@dataclass
class Choice:
    model: str
    id: str
    family: str
    cli: str
    effort: str
    argv: dict
    note: str | None
    option: str = "effort"
    source: str = "table"
    pin_set_at: str | None = None


# ---- the table ----------------------------------------------------------------------------------------------------

def table_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("MASTACK_MODELS") or str(TABLE)))


def load(path: Path | None = None) -> dict:
    path = path or table_path()
    try:
        import tomllib
    except ImportError as error:  # Python before 3.11
        raise TableError(f"reading {path} needs Python 3.11 or later ({error})") from None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise TableError(f"cannot read {path}: {error.strerror or error}") from None
    except tomllib.TOMLDecodeError as error:
        raise TableError(f"{path} is not valid TOML: {error}") from None
    if not isinstance(data.get("models"), dict) or not isinstance(data.get("roles"), dict):
        raise TableError(f"{path} has no [models] or [roles]")
    validate(data)
    return data


def active_families(table: dict) -> list[str] | None:
    """Top-level `active_families` list when declared on the table, else None."""
    if "active_families" not in table:
        return None
    raw = table["active_families"]
    if not isinstance(raw, list) or not raw or not all(isinstance(f, str) and f.strip() for f in raw):
        raise TableError("`active_families` must be a non-empty list of family names")
    if len(set(raw)) != len(raw):
        raise TableError(f"`active_families` contains duplicate families: {raw!r}")
    model_families = {m.get("family") for m in table.get("models", {}).values() if isinstance(m, dict)}
    unknown = [f for f in raw if f not in model_families]
    if unknown:
        raise TableError(
            f"`active_families` names unknown family {', '.join(unknown)} "
            f"(defined in [models]: {', '.join(sorted(k for k in model_families if isinstance(k, str)))})"
        )
    return list(raw)


def forbid_models(role: str, entry: dict, table: dict | None = None) -> set[str]:
    """Per-role `forbid_models` set when declared on the role, else empty set."""
    if "forbid_models" not in entry:
        return set()
    raw = entry["forbid_models"]
    if not isinstance(raw, list) or not all(isinstance(m, str) and m.strip() for m in raw):
        raise TableError(f"`forbid_models` in role `{role}` must be a list of model names")
    if table is not None:
        known = set(table.get("models") or {})
        unknown = [m for m in raw if m not in known]
        if unknown:
            raise TableError(f"`forbid_models` in role `{role}` names unknown model(s): {', '.join(unknown)}")
    return set(raw)


def validate(table: dict) -> None:
    """Validate active_families, forbid_models, and role choice references at load time."""
    active = active_families(table)
    for role_name, entry in table["roles"].items():
        if not isinstance(entry, dict) or not isinstance(entry.get("choices"), list):
            raise TableError(f"role `{role_name}` must be a table with a `choices` list")
        if "only_families" in entry:
            raise TableError(f"`only_families` in role `{role_name}` is retired; use `active_families`")
        forbidden = forbid_models(role_name, entry, table)
        for choice in entry["choices"]:
            if not isinstance(choice, dict):
                raise TableError(f"a choice of `{role_name}` is not a table: {choice!r}")
            if "when" in choice:
                raise TableError(f"`when` in role `{role_name}` is retired: {choice!r}")
            name = choice.get("model")
            model = model_of(table, name)
            if active is not None and model["family"] not in active:
                raise TableError(
                    f"role `{role_name}` names model `{name}` in inactive family `{model['family']}` "
                    f"(active_families: {', '.join(active)})"
                )
            if name in forbidden:
                raise TableError(
                    f"role `{role_name}` names forbidden model `{name}` "
                    f"(forbid_models: {', '.join(sorted(forbidden))})"
                )


# Names a role had before; briefs, commands and saved pins may still use them.
RENAMED_ROLES = {"specify": "architect", "ui-review": "review-ui"}


def current_name(role: str) -> str:
    """The name `role` has today."""
    return RENAMED_ROLES.get(role, role)


def role_of(table: dict, role: str) -> dict:
    entry = table["roles"].get(role)
    if not isinstance(entry, dict) or not isinstance(entry.get("choices"), list):
        raise TableError(f"no role `{role}` in the table; roles: {', '.join(sorted(table['roles']))}")
    return entry


OPEN_NOTE = "no model is set; the caller picks one for the task"
OPEN_PAIR_NOTE = "no model is set; the caller picks the models for the task"
OPEN_PARTNER_NOTE = "no partner is set; the caller picks one for the task"


def is_open(table: dict, role: str) -> bool:
    """True when `role` lists no choices: the caller picks the model (a local pin still wins)."""
    return not role_of(table, role)["choices"]


def model_of(table: dict, name) -> dict:
    model = table["models"].get(name) if isinstance(name, str) else None
    if not isinstance(model, dict) or not all(isinstance(model.get(k), str) for k in ("id", "family", "cli")):
        raise TableError(f"the table names model `{name}`, which [models] does not define with id, family and cli")
    return model


def commands(table: dict, model: dict, effort: str) -> dict:
    """Each headless command [cli.<cli>] gives, with {id} and {effort} filled."""
    cli = (table.get("cli") or {}).get(model["cli"]) or {}
    return {name: [str(arg).replace("{id}", model["id"]).replace("{effort}", effort) for arg in argv]
            for name, argv in cli.items() if isinstance(argv, list)}


def effort_option(table: dict, model: dict) -> str:
    """Provider-specific option name for effort/reasoning (e.g. effort, model_reasoning_effort, thought_level)."""
    cli = (table.get("cli") or {}).get(model["cli"]) or {}
    if isinstance(cli.get("option"), str) and cli["option"]:
        return cli["option"]
    provider = (table.get("providers") or {}).get(model["family"]) or {}
    if isinstance(provider.get("option"), str) and provider["option"]:
        return provider["option"]
    return "effort"


def provider_metadata(table: dict, family: str) -> dict:
    """Cache window and context-budget metadata for `family`, or an empty dict."""
    entry = (table.get("providers") or {}).get(family)
    return dict(entry) if isinstance(entry, dict) else {}


# ---- deciding -----------------------------------------------------------------------------------------------------

HEALTH_FILE = "provider-health.json"
PINS_FILE = "role-pins.json"
PIN_STALE_DAYS = 30
STALL_COOLDOWN = 1800  # seconds a model rests after a launch the provider never took
USAGE_KEPT = 60  # seconds a reading of `t3 usage limits`, good or failed, is used before the next
STORE_IDLE = 900  # seconds without a write to T3 Code's store after which its usage is not read
# The windows of `t3 usage limits`, by driver, that limit a whole family; `seven_day_<model>` limits the model of that
# name.
FAMILY_WINDOWS = {("claudeAgent", "five_hour"): "anthropic", ("claudeAgent", "seven_day"): "anthropic",
                  ("antigravity", "gemini-5h"): "google", ("antigravity", "gemini-weekly"): "google"}
MODEL_WINDOW = "seven_day_"
SHARED_RESET = 60  # seconds between two models' resets that still make them one limit of the family
DURATION_RE = re.compile(r"^(\d+)([smhd]?)$")


def pins_path() -> Path:
    configured = os.environ.get("MASTACK_ROLE_PINS")
    if isinstance(configured, str) and configured.strip():
        return Path(os.path.expanduser(configured.strip()))
    return hook_io.config_dir() / PINS_FILE


def load_pins(path: Path | None = None) -> dict[str, dict]:
    """Read local machine role pins (outside git, never touched by `mastack` updates)."""
    return _pins_in(hook_io.read_json(str(path or pins_path())))


def _pins_in(data: dict) -> dict[str, dict]:
    raw_pins = data.get("pins") if isinstance(data.get("pins"), dict) else {}
    found: dict[str, dict] = {}
    for role, entry in raw_pins.items():
        if not isinstance(role, str) or not role.strip() or not isinstance(entry, dict):
            continue
        model = entry.get("model")
        if not isinstance(model, str) or not model.strip():
            continue
        raw_effort = entry.get("effort")
        effort = raw_effort.strip() if isinstance(raw_effort, str) and raw_effort.strip() else None
        raw_set_at = entry.get("set_at")
        set_at = raw_set_at.strip() if isinstance(raw_set_at, str) and raw_set_at.strip() else ""
        pin_entry: dict = {"model": model.strip(), "set_at": set_at}
        if effort is not None:
            pin_entry["effort"] = effort
        if entry.get("forced") is True:
            pin_entry["forced"] = True
        name = role.strip()
        if name in RENAMED_ROLES and RENAMED_ROLES[name] in raw_pins:
            continue
        found[current_name(name)] = pin_entry
    return found


def _default_pin_effort(entry: dict, model_name: str) -> str:
    for choice in entry.get("choices") or []:
        if isinstance(choice, dict) and choice.get("model") == model_name:
            eff = choice.get("effort")
            if isinstance(eff, str) and eff.strip():
                return eff.strip()
    for choice in entry.get("choices") or []:
        if isinstance(choice, dict):
            eff = choice.get("effort")
            if isinstance(eff, str) and eff.strip():
                return eff.strip()
    return "medium"


def set_pin(role: str, model: str, effort: str | None = None, *, table: dict,
            force: bool = False, today: str | None = None, path: Path | None = None) -> dict:
    """Persist a machine-local model pin for `role` outside git so updates to `mastack` keep it."""
    entry = role_of(table, role)
    model_info = model_of(table, model)
    active = active_families(table)
    if not force:
        forbidden = forbid_models(role, entry, table)
        if model in forbidden:
            raise ValueError(
                f"model `{model}` is forbidden for role `{role}` "
                f"(forbid_models: {', '.join(sorted(forbidden))}); pass --force to override"
            )
        if active is not None and model_info["family"] not in active:
            raise ValueError(
                f"model `{model}` is in inactive family `{model_info['family']}` "
                f"(active_families: {', '.join(active)}); pass --force to override"
            )
    if effort is not None:
        cleaned_effort = effort.strip()
        if not cleaned_effort or any(ch.isspace() for ch in cleaned_effort):
            raise ValueError(f"bad effort {effort!r} (expected e.g. low, medium, high)")
    else:
        cleaned_effort = _default_pin_effort(entry, model)
    set_at = today or date.today().isoformat()
    record: dict = {"model": model, "effort": cleaned_effort, "set_at": set_at}
    if force:
        record["forced"] = True
    hook_io.update_json(path or pins_path(), lambda data: {"v": 1, "pins": {**_pins_in(data), role: record}})
    return record


def clear_pin(role: str | None = None, *, path: Path | None = None) -> list[str]:
    """Remove one pinned role (or all pins when `role is None`). Returns removed role names."""
    removed: list[str] = []

    def drop(data: dict) -> dict | None:
        pins = _pins_in(data)
        removed.extend(name for name in sorted(pins) if role is None or name == role)
        kept = {name: pin for name, pin in pins.items() if name not in removed}
        return {"v": 1, "pins": kept} if removed else None

    hook_io.update_json(path or pins_path(), drop)
    return removed


def pin_age_days(set_at: str, today: date | None = None) -> int | None:
    if not set_at:
        return None
    try:
        parsed = datetime.strptime(set_at, "%Y-%m-%d").date()
    except ValueError:
        return None
    return max(0, ((today or date.today()) - parsed).days)


def pins_summary(table: dict, *, today: date | None = None, path: Path | None = None) -> list[dict]:
    """Describe every local pin with catalog status and staleness flags."""
    pins = load_pins(path)
    rows: list[dict] = []
    for role in sorted(pins):
        pin = pins[role]
        model_name = pin["model"]
        set_at = pin.get("set_at") or ""
        age = pin_age_days(set_at, today=today)
        model_info = table.get("models", {}).get(model_name)
        valid_model = (
            isinstance(model_info, dict)
            and all(isinstance(model_info.get(k), str) for k in ("id", "family", "cli"))
        )
        valid_role = isinstance(table.get("roles", {}).get(role), dict)
        effort = pin.get("effort") or (_default_pin_effort(table["roles"][role], model_name) if valid_role else "medium")
        default_model = None
        if valid_role:
            choices = table["roles"][role].get("choices") or []
            if choices and isinstance(choices[0], dict):
                default_model = choices[0].get("model")
        warnings: list[str] = []
        if not valid_role:
            warnings.append("role no longer in models.toml")
        if not valid_model:
            warnings.append("model no longer in models.toml")
        if age is not None and age > PIN_STALE_DAYS:
            warnings.append(f"pin is {age}d old (>{PIN_STALE_DAYS}d)")
        rows.append({
            "role": role,
            "model": model_name,
            "id": model_info["id"] if valid_model else None,
            "family": model_info["family"] if valid_model else None,
            "effort": effort,
            "set_at": set_at or None,
            "age_days": age,
            "forced": bool(pin.get("forced")),
            "table_default": default_model,
            "warnings": warnings,
        })
    return rows


def describe_pins(rows: list[dict], path: Path | None = None) -> str:
    target = path or pins_path()
    if not rows:
        return f"no role pins set ({target})"
    lines = [f"role pins ({target}):"]
    for row in rows:
        ident = f"{row['id']}, {row['family']}" if row["id"] else "MISSING"
        meta = [f"effort {row['effort']}"]
        if row["set_at"]:
            meta.append(f"set {row['set_at']}")
        if row["forced"]:
            meta.append("forced")
        if row["table_default"] and row["table_default"] != row["model"]:
            meta.append(f"table default: {row['table_default']}")
        suffix = f" [WARN: {'; '.join(row['warnings'])}]" if row["warnings"] else ""
        lines.append(f"  {row['role']}: {row['model']} ({ident}), {', '.join(meta)}{suffix}")
    return "\n".join(lines)


def parse_duration(spec: str) -> int:
    match = DURATION_RE.match(spec.strip().lower())
    if not match:
        raise ValueError(f"bad duration {spec!r} (expected e.g. 30m, 2h, 0)")
    value, unit = int(match.group(1)), match.group(2) or "s"
    return value * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


def _number(value) -> float | None:
    """`value` as a finite number of seconds, at most the year 9999 so that it can be shown as a date."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(min(value, 253370764800))


def _manual(until: float) -> dict:
    return {"until": until, "source": "manual", "reason": "set with bin/role --cooldown"}


def _health_in(data: dict, now: float) -> dict:
    """provider-health.json as v2, without expired cooldowns. A v1 file holds only `cooldowns`, {family: until}."""
    def section(name: str) -> dict:
        return data[name] if isinstance(data.get(name), dict) else {}

    def active(name: str) -> dict[str, dict]:
        return {key: {**entry, "until": until} for key, entry in section(name).items() if isinstance(entry, dict)
                and isinstance(entry.get("source"), str) and isinstance(entry.get("reason"), str)
                and (until := _number(entry.get("until"))) is not None and until > now}

    old = {family: _manual(until) for family, value in section("cooldowns").items()
           if (until := _number(value)) is not None and until > now}
    listed = data.get("t3_usage_windows")
    windows = [window for window in (listed if isinstance(listed, list) else []) if isinstance(window, dict)
               and isinstance(window.get("driver"), str) and isinstance(window.get("window"), str)
               and all(_number(window.get(key)) is not None for key in ("until", "checked", "since"))
               and window["until"] > now]
    return {"v": 2, "families": {**old, **active("families")}, "models": active("models"),
            "cleared_at": {name: at for name, value in section("cleared_at").items()
                           if (at := _number(value)) is not None},
            "t3_usage_windows": windows, "t3_usage_checked_at": _number(data.get("t3_usage_checked_at"))}


def load_cooldowns(now: float | None = None) -> dict[str, dict[str, dict]]:
    """The active cooldowns, {"families": {name: {until, source, reason}}, "models": {...}}; a kind with none is left
    out."""
    health = _health_in(hook_io.read_json(str(hook_io.state_dir() / HEALTH_FILE)), time.time() if now is None else now)
    return {kind: {name: {key: entry[key] for key in ("until", "source", "reason")}
                   for name, entry in health[kind].items()}
            for kind in ("families", "models") if health[kind]}


def stalled_threads(names: set[str]) -> list[str]:
    """The delegated threads the last sync found parked on a model in `names`, before the provider took them."""
    found = hook_io.read_json(str(hook_io.state_dir() / HEALTH_FILE)).get("t3_stalled")
    return [thread for name, threads in found.items() if name in names
            for thread in hook_io.strings(threads)] if isinstance(found, dict) else []


def cooldown_of(cooldowns: dict, name: str, family: str) -> tuple[str, dict] | None:
    """What keeps the model `name` out, as ("model fable" or "family anthropic", its cooldown): the last to end."""
    found = [(label, entry) for label, entry in (
        (f"family {family}", cooldowns.get("families", {}).get(family)),
        (f"model {name}", cooldowns.get("models", {}).get(name))) if entry]
    return max(found, key=lambda item: item[1]["until"], default=None)


def _cooldown_reason(cooldowns: dict, name: str, family: str) -> str | None:
    found = cooldown_of(cooldowns, name, family)
    if found is None:
        return None
    label, entry = found
    return f"{label} in cooldown (~{max(1, int((entry['until'] - time.time()) / 60))}m left, {entry['source']})"


def _cooldown_target(table: dict, ref: str) -> tuple[str, str]:
    """("families" or "models", the name) `ref` stands for: a family, or a model's short name or id."""
    active = active_families(table)
    families = active if active is not None else sorted(
        {info["family"] for info in table["models"].values() if isinstance(info, dict) and "family" in info})
    if ref in families:
        return "families", ref
    try:
        return "models", resolve_model_ref(table, ref)[0]
    except TableError:
        raise ValueError(f"unknown family or model {ref!r} (families: {', '.join(families)}; "
                         f"models: {', '.join(sorted(table['models']))})") from None


def set_cooldown(ref: str, duration: str, *, table: dict, now: float | None = None) -> float | None:
    """Cool down a family or a model for `duration`; "0" ends its cooldown and returns None."""
    now = time.time() if now is None else now
    kind, name = _cooldown_target(table, ref)
    seconds = parse_duration(duration)
    until = _number(now + seconds) if seconds > 0 else None

    def change(data: dict) -> dict:
        health = _health_in(data, now)
        if until is None:
            health[kind].pop(name, None)
            health["cleared_at"][name] = now
        else:
            health[kind][name] = _manual(until)
        return health

    hook_io.update_json(hook_io.state_dir() / HEALTH_FILE, change)
    return until


def _t3_cooldowns(table: dict, health: dict, now: float) -> tuple[dict, dict, dict, float | None]:
    """(families, models, {model: its stalled child threads}, when to look again without a change in the store), all as
    T3 Code's store and the usage windows kept in `health` show them at `now`."""
    import t3_store
    names = {(T3_DRIVER.get(info["cli"]), info["id"]): (name, info["family"]) for name, info in table["models"].items()
             if isinstance(info, dict) and {"id", "family", "cli"} <= info.keys()}
    cleared_at = health["cleared_at"]
    families: dict[str, dict] = {}
    models: dict[str, dict] = {}
    stalls: dict[str, dict] = {}
    stalled: dict[str, list[str]] = {}

    def cleared(at: float, *refs: str) -> bool:
        return any(at <= cleared_at.get(ref, 0.0) for ref in refs)

    def cool(kind: dict, name: str, until: float, source: str, reason: str, **extra) -> None:
        if name not in kind or kind[name]["until"] < until:
            kind[name] = {"until": until, "source": source, "reason": reason, **extra}

    # A stall found earlier holds until a run on its model starts: cancelling the launch proves nothing.
    held = {name: entry for name, entry in health["models"].items()
            if entry["source"] == "t3:stalled_launch" and _number(entry.get("requested")) is not None}
    windows = health["t3_usage_windows"]
    seen = t3_store.quota_observations(now, min([*(entry["requested"] for entry in held.values()),
                                                 *(window["checked"] for window in windows)], default=None))
    for key, (name, family) in names.items():
        entry = held.get(name)
        if entry and seen.started.get(key, 0.0) <= entry["requested"] and not cleared(entry["requested"], name, family):
            stalls[name] = entry
    for launch in seen.stalled:
        name, family = names.get((launch.driver, launch.model), (None, None))
        if name is None:
            continue
        if launch.child:
            stalled.setdefault(name, []).append(launch.thread)
        if name not in stalls and not cleared(launch.requested, name, family):
            cool(stalls, name, now + STALL_COOLDOWN, "t3:stalled_launch",
                 f"a launch on {name} waited {t3_store.STALL_SECONDS}s or more without reaching the provider",
                 requested=launch.requested)
    resets: dict[str, list[tuple[str, float]]] = {}
    for limit in seen.limits:
        name, family = names.get((limit.driver, limit.model), (None, None))
        if name is not None and not cleared(limit.failed, name, family):
            cool(models, name, limit.reset, "t3:usage_limit", f"usage limit reached on {name}")
            resets.setdefault(family, []).append((name, limit.reset))
        elif not limit.model:
            for family in {family for (driver, _), (_, family) in names.items() if driver == limit.driver}:
                if not cleared(limit.failed, family):
                    cool(families, family, limit.reset, "t3:usage_limit", "usage limit reached, with no model named")
    for family, hits in resets.items():
        for name, reset in hits:
            sharing = {other for other, at in hits if abs(at - reset) <= SHARED_RESET}
            if len(sharing) > 1:
                cool(families, family, reset, "t3:usage_limit", f"usage limit shared by {', '.join(sorted(sharing))}")
    for window in windows:
        driver, label = window["driver"], window["window"]
        name = label.removeprefix(MODEL_WINDOW) if label.startswith(MODEL_WINDOW) else None
        key = next((key for key, (known, _) in names.items() if known == name and key[0] == driver), None)
        family = names[key][1] if key else FAMILY_WINDOWS.get((driver, label))
        # A run under way when the window was read proves nothing: it may be the one that filled it.
        if family is None or seen.answered.get(key or (driver, ""), 0.0) > window["checked"]:
            continue
        # A clear holds for as long as the window stays full, however often it is read again.
        if not cleared(window["since"], *([name] if key else []), family):
            cool(models if key else families, name if key else family, window["until"], "t3:usage_window",
                 f"T3 Code shows the usage window {label} used up")
    # A stall says only that something is wrong: where the end of a cooldown is known, that end counts, and the stall
    # again after it if the launch is still parked.
    rests = []
    for name, entry in stalls.items():
        family = table["models"][name]["family"]
        owners = [kept for kept in (health["models"].get(name), health["families"].get(family))
                  if kept and kept["source"] == "manual"]
        known = [found for found in (models.get(name), families.get(family), *owners) if found]
        if not known:
            models[name] = entry
        rests.append(max(found["until"] for found in known or [entry]))
    again = min([*rests, *([seen.stalls_at] if seen.stalls_at is not None else [])], default=None)
    return families, models, stalled, again


def _sync_t3_usage(path: Path, store: Path, now: float) -> None:
    """Keep what `t3 usage limits` says now in the health file at `path`, unless it was asked less than USAGE_KEPT
    seconds ago or T3 Code is not running. The command runs before the file is locked."""
    import t3_store
    at = _number(hook_io.read_json(str(path)).get("t3_usage_checked_at"))
    if at is not None and 0 <= now - at < USAGE_KEPT:
        return
    try:
        if abs(now - os.stat(f"{store}-wal").st_mtime) >= STORE_IDLE:
            return
    except OSError:
        return
    found = None
    try:
        found = t3_store.full_windows(now)
    except t3_store.UsageError as error:
        hook_io.log("guard.log", f"t3 usage limits unreadable, kept as it was: {error}")

    def change(data: dict) -> dict:
        health = _health_in(data, now)
        if found is None:
            return {**data, "t3_usage_checked_at": now}
        kept = [{**window, "since": next(
            (old["since"] for old in health["t3_usage_windows"]
             if (old["driver"], old["window"]) == (window["driver"], window["window"])
             and abs(old["until"] - window["until"]) <= SHARED_RESET), window["checked"])} for window in found]
        # Without its stamp the store is read again, and the cooldowns with it.
        return {**data, "t3_usage_windows": kept, "t3_usage_checked_at": now, "t3_wal_stamp": None}

    hook_io.update_json(path, change)


def sync_t3_health(table: dict, now: float | None = None) -> None:
    """Bring the `t3:*` cooldowns of provider-health.json up to date with T3 Code's usage limits, read at most once a
    minute, and with its store; a store unchanged since the last call is not read. Fails open: a store or a file that cannot be used is logged and leaves the file as it is."""
    import sqlite3
    import t3_store
    store = t3_store.quota_store()
    if store is None or (stamp := t3_store.write_stamp(store)) is None:
        return
    now = time.time() if now is None else now
    path = hook_io.state_dir() / HEALTH_FILE

    def current(data: dict) -> bool:
        again = data.get("t3_recheck_at")
        return data.get("t3_wal_stamp") == stamp and (again is None or _number(again) is not None and now < again)

    def change(data: dict) -> dict | None:
        if current(data):
            return None
        health = _health_in(data, now)
        families, models, stalled, again = _t3_cooldowns(table, health, now)
        for kind, found in (("families", families), ("models", models)):
            health[kind] = {name: entry for name, entry in health[kind].items()
                            if not entry["source"].startswith("t3:")}
            for name, entry in found.items():
                if name not in health[kind] or health[kind][name]["until"] < entry["until"]:
                    health[kind][name] = entry
        return {**health, "t3_stalled": stalled, "t3_wal_stamp": stamp, "t3_recheck_at": again}

    try:
        _sync_t3_usage(path, store, now)
        if current(hook_io.read_json(str(path))):
            return
        hook_io.update_json(path, change)
    except (sqlite3.Error, OSError) as error:
        hook_io.log("guard.log", f"t3 health unreadable, kept as it was: {error!r}")


def resolve_model_ref(table: dict, ref: str) -> tuple[str, dict]:
    """Resolve a model short name (e.g. `opus`) or model id (e.g. `claude-opus-5-6`) to `(name, info)`."""
    cleaned = ref.strip()
    models = table.get("models") or {}
    if cleaned in models and isinstance(models[cleaned], dict):
        return cleaned, model_of(table, cleaned)
    for name, info in models.items():
        if isinstance(info, dict) and info.get("id") == cleaned:
            return name, model_of(table, name)
    raise TableError(f"unknown model `{ref}` (defined in [models]: {', '.join(sorted(models))})")


def _check_families(table: dict, names) -> None:
    """Refuse a family no model has: a misspelled filter would otherwise exclude nothing, or everything."""
    known = {info["family"] for info in (table.get("models") or {}).values()
             if isinstance(info, dict) and isinstance(info.get("family"), str)}
    for name in names:
        if name not in known:
            raise TableError(f"unknown family `{name}` (defined in [models]: {', '.join(sorted(known))})")


def resolve(table: dict, role: str,
            family: str | None = None, exclude_families: set[str] | list[str] | tuple[str, ...] | None = None,
            harness: str = "auto", *, ignore_pins: bool = False,
            exclude_models: set[str] | list[str] | tuple[str, ...] | None = None,
            against: str | None = None, cli: str | None = None):
    """(the winning Choice or None, [{model, reason}] for each choice skipped before it, the active cooldowns).

    `cli` limits the choice to models that run in that CLI (hooks/agent_role.py: an Agent launch takes only Claude).

    When `against` names a model (short name or id, e.g. the implementer for a blind review),
    excludes that model only; family plays no part in `--against`."""
    excluded = set(exclude_families or ())
    _check_families(table, [*excluded, *([family] if family is not None else [])])
    excluded_models = {resolve_model_ref(table, ref)[0] for ref in exclude_models or ()}
    if against is not None:
        excluded_models.add(resolve_model_ref(table, against)[0])
    entry = role_of(table, role)
    cooldowns = load_cooldowns()
    skipped = []
    if not ignore_pins:
        pin = load_pins().get(role)
        if pin is not None:
            pin_model = pin["model"]
            set_at = pin.get("set_at") or ""
            label = f"{pin_model} (pin {set_at})" if set_at else f"{pin_model} (pin)"
            raw_model = table.get("models", {}).get(pin_model)
            if not isinstance(raw_model, dict) or not all(
                isinstance(raw_model.get(k), str) for k in ("id", "family", "cli")
            ):
                skipped.append({"model": pin_model, "reason": f"{label}: model no longer in models.toml"})
            else:
                pin_effort = pin.get("effort") or _default_pin_effort(entry, pin_model)
                forced = pin.get("forced") is True
                forbidden = forbid_models(role, entry, table)
                pin_reason = None
                if pin_model in excluded_models:
                    pin_reason = f"model {pin_model} excluded"
                elif not forced and pin_model in forbidden:
                    pin_reason = f"forbidden by forbid_models ({', '.join(sorted(forbidden))})"
                elif family is not None and raw_model["family"] != family:
                    pin_reason = f"family is {raw_model['family']}, requested {family}"
                elif raw_model["family"] in excluded:
                    pin_reason = f"family {raw_model['family']} excluded"
                elif cooling := _cooldown_reason(cooldowns, pin_model, raw_model["family"]):
                    pin_reason = cooling
                elif cli is not None and raw_model["cli"] != cli:
                    pin_reason = f"runs in {raw_model['cli']}, requested {cli}"
                elif harness in ("claude", "codex") and raw_model["cli"] == "antigravity":
                    pin_reason = f"requires delegate_task (unavailable in {harness} harness)"
                if pin_reason:
                    skipped.append({"model": pin_model, "reason": f"{label}: {pin_reason}"})
                else:
                    return (
                        Choice(
                            pin_model,
                            raw_model["id"],
                            raw_model["family"],
                            raw_model["cli"],
                            pin_effort,
                            commands(table, raw_model, pin_effort),
                            None,
                            effort_option(table, raw_model),
                            source="pin",
                            pin_set_at=set_at or None,
                        ),
                        skipped,
                        cooldowns,
                    )
    for choice in entry["choices"]:
        if not isinstance(choice, dict):
            raise TableError(f"a choice of `{role}` is not a table: {choice!r}")
        if "when" in choice:
            raise TableError(f"`when` in role `{role}` is retired: {choice!r}")
        name = choice.get("model")
        model = model_of(table, name)
        effort = str(choice.get("effort") or "medium")
        reason = None
        if name in excluded_models:
            reason = f"model {name} excluded"
        elif family is not None and model["family"] != family:
            reason = f"family is {model['family']}, requested {family}"
        elif model["family"] in excluded:
            reason = f"family {model['family']} excluded"
        elif cooling := _cooldown_reason(cooldowns, name, model["family"]):
            reason = cooling
        elif cli is not None and model["cli"] != cli:
            reason = f"runs in {model['cli']}, requested {cli}"
        elif harness in ("claude", "codex") and model["cli"] == "antigravity":
            reason = f"requires delegate_task (unavailable in {harness} harness)"
        if reason:
            skipped.append({"model": name, "reason": f"{name}: {reason}"})
            continue
        return (Choice(name, model["id"], model["family"], model["cli"], effort, commands(table, model, effort),
                       choice.get("note"), effort_option(table, model)), skipped, cooldowns)
    return None, skipped, cooldowns


def resolve_pair(table: dict, role: str,
                 family: str | None = None, exclude_families: set[str] | list[str] | tuple[str, ...] | None = None,
                 harness: str = "auto", *, ignore_pins: bool = False,
                 exclude_models: set[str] | list[str] | tuple[str, ...] | None = None,
                 against: str | None = None):
    """Resolve (primary, partner, skipped, cooldowns) from two distinct models, preferring different families.

    `partner` first looks outside `primary.family` for cross-family diversity, then falls back to
    another distinct model in `primary.family` when no other family qualifies. `partner` is None
    when cooldowns, exclusions, or table choices leave fewer than two qualifying models."""
    caller_excluded = set(exclude_families or ())
    caller_excluded_models = {resolve_model_ref(table, ref)[0] for ref in exclude_models or ()}
    primary, primary_skipped, cooldowns = resolve(
        table, role,
        family=family, exclude_families=caller_excluded, harness=harness,
        ignore_pins=ignore_pins, exclude_models=caller_excluded_models, against=against,
    )
    if primary is None:
        return None, None, primary_skipped, cooldowns
    partner_excluded_models = caller_excluded_models | {primary.model}
    if against is not None:
        against_name, _ = resolve_model_ref(table, against)
        partner_excluded_models.add(against_name)
    partner = None
    partner_skipped: list[dict] = []
    if primary.family not in caller_excluded:
        cross_partner, _, _ = resolve(
            table, role,
            family=None, exclude_families=caller_excluded | {primary.family}, harness=harness,
            ignore_pins=ignore_pins, exclude_models=partner_excluded_models,
        )
        if cross_partner is not None:
            partner = cross_partner
    if partner is None:
        partner, partner_skipped, _ = resolve(
            table, role,
            family=None, exclude_families=caller_excluded, harness=harness,
            ignore_pins=ignore_pins, exclude_models=partner_excluded_models,
        )
    seen = {(s["model"], s["reason"]) for s in primary_skipped}
    skipped = list(primary_skipped)
    for item in partner_skipped:
        if any(item["reason"].endswith(f": model {m} excluded") for m in partner_excluded_models):
            continue
        key = (item["model"], item["reason"])
        if key not in seen:
            seen.add(key)
            skipped.append(item)
    return primary, partner, skipped, cooldowns


def _tier_multiplier(table: dict, name: str) -> float:
    pricing = table.get("pricing") or {}
    return (pricing.get(name) or pricing.get("default") or {}).get("tier_multiplier", 1.0)


def resolve_panel(table: dict, role: str, size: int,
                  family: str | None = None,
                  exclude_families: set[str] | list[str] | tuple[str, ...] | None = None,
                  harness: str = "auto", *, ignore_pins: bool = False,
                  exclude_models: set[str] | list[str] | tuple[str, ...] | None = None,
                  against: str | None = None) -> tuple[list[Choice], list[dict], dict]:
    """(up to `size` distinct models, [{model, reason}] for each model no seat could take, the active cooldowns).

    Seat 1 is what `resolve` answers; `family` and a local pin decide only that seat. Each further seat goes to
    the family with the fewest seats so far. Families that tie offer their first qualifying choice each, and the lower
    `tier_multiplier` wins, then the order of the role's choices."""
    first, skipped, cooldowns = resolve(table, role, family=family, exclude_families=exclude_families, harness=harness,
                                ignore_pins=ignore_pins, exclude_models=exclude_models, against=against)
    if first is None:
        return [], skipped, cooldowns
    seats = [first]
    order = [choice["model"] for choice in role_of(table, role)["choices"]]
    families = {info["family"] for info in table["models"].values()}

    def next_choice(only: str | None, passed: list[str]) -> tuple[Choice | None, list[dict]]:
        choice, left_out, _ = resolve(table, role, family=only, exclude_families=exclude_families, harness=harness,
                                      ignore_pins=True, exclude_models=[*(exclude_models or ()), *passed],
                                      against=against)
        return choice, left_out

    def preference(choice: Choice) -> tuple:
        held = sum(seat.family == choice.family for seat in seats)
        return held, _tier_multiplier(table, choice.model), order.index(choice.model)

    while len(seats) < size:
        taken = [seat.model for seat in seats]
        offers = [choice for choice in (next_choice(name, taken)[0] for name in families) if choice]
        if not offers:
            break
        seats.append(min(offers, key=preference))
    # Pass over every model that could take a seat: what `resolve` still skips then is ruled out whatever its family.
    able = [seat.model for seat in seats]
    while True:
        spare, ruled_out = next_choice(None, able)
        if spare is None:
            break
        able.append(spare.model)
    # Only seat 1 looked at the pin, so only its answer says why the pin was passed over.
    pin = [entry for entry in skipped
           if entry["reason"].startswith(f"{entry['model']} (pin") and entry["model"] not in able]
    named = {*able, *(entry["model"] for entry in pin)}
    return seats, pin + [entry for entry in ruled_out if entry["model"] not in named], cooldowns


T3_DRIVER = {"claude": "claudeAgent", "codex": "codex", "antigravity": "antigravity"}
T3_OPTION = {"claude": "effort", "codex": "reasoningEffort", "antigravity": "thought_level"}


def launch_payload(choice: Choice, harness: str) -> dict | None:
    if harness == "t3" or (harness == "auto" and choice.cli == "antigravity"):
        opt = T3_OPTION.get(choice.cli, choice.option)
        opts = {opt: choice.effort} if opt else {}
        target: dict = {"model": choice.id, "options": opts}
        if choice.cli in T3_DRIVER:
            target["driverKind"] = T3_DRIVER[choice.cli]
        return {"tool": "delegate_task", "target": target}
    if harness == "claude" and choice.cli == "claude":
        return {"tool": "Agent", "model": choice.model, "effort": choice.effort}
    if harness in ("claude", "codex") and "run" in choice.argv:
        return {"tool": "exec", "argv": choice.argv["run"]}
    return None


def _choice_lines(choice: Choice, harness: str = "auto", indent: str = "  ") -> list[str]:
    lines: list[str] = []
    if harness == "t3":
        payload = launch_payload(choice, "t3")
        lines.append(f"{indent}delegate_task: {json.dumps(payload['target'])}")
    else:
        lines += [f"{indent}{name}: {shlex.join(argv)}" for name, argv in choice.argv.items()]
        if choice.cli == "antigravity":
            lines.append(
                f'{indent}delegate_task: target.model="{choice.id}", '
                f'target.options.{choice.option}="{choice.effort}"'
            )
        elif not choice.argv and choice.option:
            lines.append(f"{indent}option: {choice.option}={choice.effort}")
    if choice.source == "pin":
        when = f" (set {choice.pin_set_at})" if choice.pin_set_at else ""
        lines.append(f"{indent}source: pin{when}")
    if choice.note:
        lines.append(f"{indent}note: {choice.note}")
    return lines


def describe(role: str, choice: Choice | None, skipped: list, harness: str = "auto",
             open_role: bool = False) -> str:
    lines = []
    if choice:
        lines.append(f"{role}: {choice.model} ({choice.id}, {choice.family}), effort {choice.effort}")
        lines += _choice_lines(choice, harness=harness, indent="  ")
    elif open_role:
        lines.append(f"{role}: open, {OPEN_NOTE}")
    else:
        lines.append(f"{role}: no choice qualifies")
    if skipped:
        lines.append("skipped:")
        lines += [f"  {entry['reason']}" for entry in skipped]
    return "\n".join(lines)


def _missing_partner_error(primary: Choice) -> str:
    return f"no second model qualifies (only {primary.model} available)"


def describe_pair(role: str, primary: Choice | None, partner: Choice | None, skipped: list,
                  harness: str = "auto", open_role: bool = False) -> str:
    lines = []
    if primary and partner:
        lines.append(f"{role} (pair):")
        lines.append(f"  primary: {primary.model} ({primary.id}, {primary.family}), effort {primary.effort}")
        lines += _choice_lines(primary, harness=harness, indent="    ")
        lines.append(f"  partner: {partner.model} ({partner.id}, {partner.family}), effort {partner.effort}")
        lines += _choice_lines(partner, harness=harness, indent="    ")
    elif open_role and primary:
        lines.append(f"{role} (pair):")
        lines.append(f"  primary: {primary.model} ({primary.id}, {primary.family}), effort {primary.effort}")
        lines += _choice_lines(primary, harness=harness, indent="    ")
        lines.append(f"  partner: open, {OPEN_PARTNER_NOTE}")
    elif open_role:
        lines.append(f"{role} (pair): open, {OPEN_PAIR_NOTE}")
    elif primary:
        lines.append(f"{role} (pair): {_missing_partner_error(primary)}; need two distinct models")
        lines.append(f"  primary: {primary.model} ({primary.id}, {primary.family}), effort {primary.effort}")
        lines += _choice_lines(primary, harness=harness, indent="    ")
    else:
        lines.append(f"{role} (pair): no choice qualifies (need two distinct models)")
    if skipped:
        lines.append("skipped:")
        lines += [f"  {entry['reason']}" for entry in skipped]
    return "\n".join(lines)


def panel_degraded(seats: list[Choice], size: int, open_role: bool) -> bool:
    return not open_role and 2 <= len(seats) < size


def describe_panel(role: str, seats: list[Choice], size: int, skipped: list, harness: str = "auto",
                   open_role: bool = False) -> str:
    head = f"{role} (panel of {size}):"
    if open_role and len(seats) < size:
        head += f" open, {OPEN_PAIR_NOTE}"
    elif not seats:
        head += " no choice qualifies"
    elif len(seats) < 2:
        head += f" {_missing_partner_error(seats[0])}"
    elif panel_degraded(seats, size, open_role):
        head += f" {len(seats)} of {size} seats (degraded)"
    lines = [head]
    for number, seat in enumerate(seats, 1):
        lines.append(f"  seat {number}: {seat.model} ({seat.id}, {seat.family}), effort {seat.effort}")
        lines += _choice_lines(seat, harness=harness, indent="    ")
    if skipped:
        lines.append("skipped:")
        lines += [f"  {entry['reason']}" for entry in skipped]
    return "\n".join(lines)


def _choice_json(choice: Choice | None, harness: str = "auto") -> dict | None:
    if choice is None:
        return None
    data = asdict(choice)
    if harness != "auto":
        data["launch"] = launch_payload(choice, harness)
    return data


def as_json(role: str, choice: Choice | None, skipped: list, quotas: dict,
            harness: str = "auto", open_role: bool = False) -> dict:
    if choice:
        answer = {"open": False, **asdict(choice)}
    elif open_role:
        answer = {"open": True, "model": None, "note": OPEN_NOTE}
    else:
        answer = {"open": False, "error": "no choice qualifies"}
    extra = {"launch": launch_payload(choice, harness)} if choice and harness != "auto" else {}
    return {"role": role, **answer, **extra, "skipped": skipped, "quotas": quotas}


def as_pair_json(role: str, primary: Choice | None, partner: Choice | None, skipped: list,
                 quotas: dict, harness: str = "auto", open_role: bool = False) -> dict:
    result: dict = {
        "role": role,
        "open": bool(open_role and not (primary and partner)),
        "primary": _choice_json(primary, harness),
        "partner": _choice_json(partner, harness),
    }
    if result["open"]:
        result["note"] = OPEN_PARTNER_NOTE if primary else OPEN_PAIR_NOTE
    elif primary is None:
        result["error"] = "no choice qualifies"
    elif partner is None:
        result["error"] = _missing_partner_error(primary)
    result["skipped"] = skipped
    result["quotas"] = quotas
    return result


def as_panel_json(role: str, seats: list[Choice], size: int, skipped: list, quotas: dict,
                  harness: str = "auto", open_role: bool = False) -> dict:
    result: dict = {
        "role": role,
        "open": open_role and len(seats) < size,
        "requested": size,
        "degraded": panel_degraded(seats, size, open_role),
        "seats": [_choice_json(seat, harness) for seat in seats],
    }
    if result["open"]:
        result["note"] = OPEN_PAIR_NOTE
    elif len(seats) < 2:
        result["error"] = _missing_partner_error(seats[0]) if seats else "no choice qualifies"
    result["skipped"] = skipped
    result["quotas"] = quotas
    return result
