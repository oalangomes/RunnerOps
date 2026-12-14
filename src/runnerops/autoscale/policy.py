"""Public repository-scoped autoscale policy commands."""

import argparse
import json
import os
import re
import shlex
import stat
import sys
from datetime import datetime, timezone

from runnerops import capacity

from . import scheduler
from .contracts import AuditError, SECRET_KEY, SECRET_VALUE, canonical_repo, text, utcnow
from .planner import PolicyError, load_policy, policy_fingerprint
from .store import Settings


SCHEMA_VERSION = 1
SNAPSHOT_FORMAT = "scheduler_env"
MAX_SNAPSHOT_BYTES = 32768
REPOSITORY_FIELD = "RUNNEROPS_CANONICAL_REPOSITORY"
FINGERPRINT = r"sha256:[a-f0-9]{64}"
INVOCATION_ID = r"(?!0{32})[a-f0-9]{32}"


def _source(status, origin=None, *, version=None, diagnostic=None, **details):
    return {
        "status": status,
        "origin": origin,
        "version": version,
        "fingerprint": None,
        "policy": None,
        "diagnostic": diagnostic,
        **details,
    }


def _check_public_values(value):
    if isinstance(value, str):
        text(value)
        # Some planner fields normalize case. Match known credentials after
        # that normalization as well, including credential-shaped values.
        if re.search(SECRET_VALUE.pattern, value, re.IGNORECASE) or any(
            len(secret) >= 8 and secret.casefold() in value.casefold()
            for key, secret in os.environ.items() if SECRET_KEY.search(key)
        ):
            raise AuditError("secret_rejected")
    elif isinstance(value, list):
        for item in value:
            _check_public_values(item)
    elif isinstance(value, dict):
        for item in value.values():
            _check_public_values(item)


def _project(env, origin, version):
    try:
        policy = load_policy(env)
        _check_public_values(policy)
    except (PolicyError, AuditError):
        return _source("invalid", origin, version=version, diagnostic="INVALID_POLICY")
    try:
        settings = Settings.from_env(env)
        schedule = {
            "interval_seconds": scheduler.interval_seconds(env),
            "queue_gap_seconds": settings.queue_gap_seconds,
            "retention_days": settings.retention_days,
            "max_records": settings.max_records,
            "busy_timeout_ms": settings.busy_timeout_ms,
        }
    except (AuditError, scheduler.SchedulerError):
        return _source(
            "invalid", origin, version=version, diagnostic="INVALID_SCHEDULER_SETTINGS",
            policy=policy, fingerprint=policy_fingerprint(policy),
        )
    return _source(
        "valid", origin, version=version, policy=policy,
        fingerprint=policy_fingerprint(policy), scheduler_settings=schedule,
    )


def _read_snapshot(repository):
    # The scheduler's export format is data here. Never execute an inspected file.
    path = scheduler.policy_path(repository)
    try:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                    or before.st_mode & 0o022):
                raise ValueError
            raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
            after = os.fstat(stream.fileno())
            current = path.lstat()
            if (len(raw) > MAX_SNAPSHOT_BYTES
                    or before.st_size != len(raw)
                    or before.st_mtime_ns != after.st_mtime_ns
                    or before.st_ctime_ns != after.st_ctime_ns
                    or (after.st_dev, after.st_ino, after.st_ctime_ns)
                    != (current.st_dev, current.st_ino, current.st_ctime_ns)):
                raise ValueError
    except FileNotFoundError:
        return {}, _source("absent", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_MISSING")
    except (OSError, ValueError):
        return {}, _source("unavailable", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_UNREADABLE")

    # Reuse the writer's allowlist. Reject anything the writer could not emit,
    # including duplicate keys, extra commands and unquoted shell expansions.
    allowed = scheduler._policy_environment(repository, scheduler.DEFAULT_INTERVAL_SECONDS, {})
    version_field = scheduler.POLICY_VERSION_FIELD
    env = {}
    try:
        for line in raw.decode("utf-8").splitlines():
            parts = shlex.split(line)
            if len(parts) != 2 or parts[0] != "export":
                raise ValueError
            key, value = parts[1].split("=", 1)
            if (key not in allowed and key != version_field) or key in env:
                raise ValueError
            if line != f"export {key}={shlex.quote(value)}":
                raise ValueError
            env[key] = value
        if version_field in env and env[version_field] != str(SCHEMA_VERSION):
            return {}, _source("invalid", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_VERSION_UNSUPPORTED")
        identity = env.get(REPOSITORY_FIELD)
        if identity is not None and canonical_repo(identity).casefold() != repository.casefold():
            return {}, _source("invalid", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_REPOSITORY_MISMATCH")
        if env.get("RUNNER_AUTOSCALE_ENABLED", "true") != "true":
            raise ValueError
    except (ValueError, AuditError):
        return {}, _source("invalid", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_INVALID_FORMAT")
    if not raw:
        return {}, _source("invalid", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_INVALID_FORMAT")
    if env.keys() - {version_field} != allowed.keys():
        return env, _source("legacy", SNAPSHOT_FORMAT, diagnostic="SNAPSHOT_FIELDS_MISSING")
    projected = _project(env, SNAPSHOT_FORMAT, SCHEMA_VERSION)
    if version_field in env:
        projected["management"] = "repository_policy"
    return env, projected


def _repository(requested):
    """Resolve known local identities before asking GitHub for repository metadata."""
    if requested != ".":
        env, snapshot = _read_snapshot(requested)
        if env.get(REPOSITORY_FIELD):
            return env[REPOSITORY_FIELD], SNAPSHOT_FORMAT, snapshot
        try:
            origin = capacity.github_repo_from_remote(capacity.command("git", "remote", "get-url", "origin"))
            if origin and origin.casefold() == requested.casefold():
                return origin, "git_remote", snapshot
        except capacity.EvidenceError:
            pass
    metrics = capacity.collector_metrics()
    repository, _ = capacity.resolve_repo(requested, metrics=metrics)
    if repository:
        # Validate before deriving paths or including an externally supplied name.
        canonical_repo(repository)
        return repository, metrics["canonical_source"], _read_snapshot(repository)[1]
    return None, None, _source("unknown", SNAPSHOT_FORMAT, diagnostic="REPOSITORY_UNRESOLVED")


def _unit(unit, *properties):
    try:
        value = scheduler.unit_properties(unit, "LoadState", *properties)
    except scheduler.SchedulerError as exc:
        return {}, exc.code
    if value.get("LoadState") not in ("loaded", "not-found", "masked"):
        return {}, "SYSTEMD_UNIT_STATE_UNKNOWN"
    return value, None


def _active(properties):
    if properties.get("LoadState") == "not-found":
        return False
    value = properties.get("ActiveState")
    if value in ("active", "activating", "reloading", "deactivating"):
        return value == "active"
    if value in ("inactive", "failed", "maintenance"):
        return False
    return None


def _observed_interval(timer):
    # systemd can render one TimersMonotonic record per line. Only the managed
    # OnUnitActive interval is comparable to the captured schedule settings.
    matches = re.findall(
        r"\bOnUnitActiveUSec=([0-9a-z ]+)\s*;", timer.get("TimersMonotonic", "")
    )
    if len(matches) != 1:
        return None
    factors = {"d": 86400, "h": 3600, "min": 60, "s": 1}
    if not re.fullmatch(r"[0-9]{1,6}(?:d|h|min|s)(?: [0-9]{1,6}(?:d|h|min|s))*", matches[0].strip()):
        return None
    return sum(int(amount) * factors[unit] for amount, unit in re.findall(
        r"([0-9]+)(d|h|min|s)", matches[0]
    ))


def _valid_invocation(value):
    return isinstance(value, str) and re.fullmatch(INVOCATION_ID, value) is not None


def _scheduler(repository):
    identity = scheduler.unit_identity(repository)
    timer, timer_gap = _unit(identity["timer"], "UnitFileState", "ActiveState", "TimersMonotonic")
    service, service_gap = _unit(identity["service"], "ActiveState", "InvocationID")
    unit_state = timer.get("UnitFileState")
    enabled = None
    if unit_state in ("enabled", "enabled-runtime"):
        enabled = True
    elif timer.get("LoadState") == "not-found" or unit_state in ("disabled", "masked", "masked-runtime"):
        enabled = False
    invocation = service.get("InvocationID", "")
    if not _valid_invocation(invocation):
        invocation = None
    state = {
        **identity,
        "enabled": enabled,
        "active": _active(timer),
        "timer_interval_seconds": _observed_interval(timer),
        "timer_active_state": timer.get("ActiveState") if _active(timer) is not None else None,
        "service_loaded": (
            service["LoadState"] == "loaded" if service else None
        ),
        "service_active_state": service.get("ActiveState") if _active(service) is not None else None,
        "service_invocation_id": invocation,
    }
    gaps = [gap for gap in (timer_gap, service_gap) if gap]
    if enabled is None or state["active"] is None or _active(service) is None:
        gaps.append("SCHEDULER_STATE_UNKNOWN")
    return state, gaps


def _effective(repository, state, *known_sources):
    origin = "scheduler_journal"
    invocation = state["service_invocation_id"]
    if not state["service_loaded"]:
        return _source("unknown", origin, diagnostic="SCHEDULER_INVOCATION_UNAVAILABLE")
    unit = state["service"]
    invocation_filter = [f"_SYSTEMD_INVOCATION_ID={invocation}"] if invocation else []
    uid = str(os.geteuid())
    try:
        raw = capacity.command(
            "journalctl", "--user", "--boot", "--no-pager", "--output=json", "--lines=32",
            "--output-fields=MESSAGE,_UID,_SYSTEMD_USER_UNIT,_SYSTEMD_INVOCATION_ID",
            f"_UID={uid}", f"_SYSTEMD_USER_UNIT={unit}", *invocation_filter,
        )
    except capacity.EvidenceError:
        return _source("unknown", origin, diagnostic="SCHEDULER_JOURNAL_UNAVAILABLE")
    for line in reversed(raw.splitlines()):
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or (row.get("_UID"), row.get("_SYSTEMD_USER_UNIT")) != (uid, unit):
                continue
            journal_invocation = row.get("_SYSTEMD_INVOCATION_ID")
            if not _valid_invocation(journal_invocation) or (invocation and journal_invocation != invocation):
                continue
            result = json.loads(row.get("MESSAGE"))
            if not isinstance(result, dict) or result.get("kind") != "AutoscaleControllerResult":
                continue
            fingerprint = result.get("evaluated_policy_fingerprint")
            if (result.get("schema_version") != SCHEMA_VERSION
                    or not isinstance(result.get("repository"), str)
                    or result["repository"].casefold() != repository.casefold()
                    or not isinstance(fingerprint, str)
                    or not re.fullmatch(FINGERPRINT, fingerprint)):
                break
            observed_at = datetime.fromtimestamp(
                int(row["__REALTIME_TIMESTAMP"]) / 1000000, timezone.utc
            ).isoformat()
        except (ValueError, TypeError, OverflowError, OSError, KeyError):
            continue
        # A fingerprint attests to the planner inputs at this invocation. Recover
        # their values only when a separately normalized source has that hash.
        policy = next(
            (source["policy"] for source in known_sources if source["fingerprint"] == fingerprint),
            None,
        )
        return _source(
            "observed", origin, version=SCHEMA_VERSION, fingerprint=fingerprint,
            policy=policy, observed_at=observed_at, invocation_id=journal_invocation,
            invocation_source="systemd" if invocation else "last_result_in_boot",
        )
    return _source("unknown", origin, diagnostic="SCHEDULER_POLICY_NOT_OBSERVED")


def _drift(left, right, fields):
    if any(source.get(field) is None for source in (left, right) for field in fields):
        return "unknown"
    return "match" if all(left[field] == right[field] for field in fields) else "different"


def show(requested):
    try:
        repository, identity_origin, persisted = _repository(requested)
        if repository:
            canonical_repo(repository)
    except AuditError:
        repository, identity_origin = None, None
        persisted = _source("unknown", SNAPSHOT_FORMAT, diagnostic="REPOSITORY_UNRESOLVED")

    desired = (
        {**persisted, "origin": "managed_scheduler_snapshot"}
        if persisted.get("management") == "repository_policy"
        else _source("absent", diagnostic="NO_DESIRED_POLICY_SOURCE")
    )
    shell = _project(os.environ, "invocation_environment", SCHEMA_VERSION)
    if repository:
        scheduler_state, gaps = _scheduler(repository)
        effective = _effective(repository, scheduler_state, persisted, shell)
    else:
        scheduler_state = None
        gaps = []
        effective = _source("unknown", diagnostic="REPOSITORY_UNRESOLVED")
    timer_interval = (scheduler_state or {}).get("timer_interval_seconds")
    snapshot_interval = (persisted.get("scheduler_settings") or {}).get("interval_seconds")
    drift = {
        "snapshot_vs_shell": _drift(persisted, shell, ("fingerprint", "scheduler_settings")),
        "effective_vs_snapshot": _drift(effective, persisted, ("fingerprint",)),
        "desired_vs_effective": _drift(desired, effective, ("fingerprint",)),
        "timer_interval_vs_snapshot": _drift(
            {"interval_seconds": timer_interval}, {"interval_seconds": snapshot_interval},
            ("interval_seconds",),
        ),
    }
    gaps.extend(
        source["diagnostic"] for source in (desired, shell, persisted, effective)
        if source["diagnostic"]
    )
    if scheduler_state and timer_interval is None:
        gaps.append("TIMER_INTERVAL_UNAVAILABLE")
    if effective["status"] == "observed":
        gaps.append("RUNTIME_SCHEDULER_SETTINGS_NOT_ATTESTED")
        if effective["policy"] is None:
            gaps.append("OBSERVED_POLICY_VALUES_UNAVAILABLE")
    invalid = any(source["status"] == "invalid" for source in (shell, persisted))
    inconclusive = (
        not repository or persisted["status"] in ("legacy", "unavailable")
        or not scheduler_state or "SCHEDULER_STATE_UNKNOWN" in gaps
        or (scheduler_state["active"] and effective["status"] != "observed")
    )
    status = "invalid" if invalid else "inconclusive" if inconclusive else "complete"
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "AutoscalePolicyInspection",
        "status": status,
        "observed_at": utcnow().isoformat(),
        "repository": {"nameWithOwner": repository, "origin": identity_origin},
        "desired": desired,
        "persisted_snapshot": persisted,
        "shell_projection": shell,
        "effective": effective,
        "scheduler": scheduler_state,
        "drift": drift,
        "evidence_gaps": sorted(set(gaps)),
    }


def render(result):
    repo = result["repository"]["nameWithOwner"] or "unknown"
    print(f"Autoscale policy for {repo} ({result['status']})")
    print("  repository source: " + (result["repository"]["origin"] or "unknown"))
    for name in ("desired", "persisted_snapshot", "shell_projection", "effective"):
        source = result[name]
        print(f"  {name}: {source['status']} ({source['origin'] or 'unknown'})")
        for field in ("version", "observed_at", "invocation_id", "invocation_source"):
            if source.get(field) is not None:
                print(f"    {field}={source[field]}")
        if source["fingerprint"]:
            print(f"    fingerprint={source['fingerprint']}")
        for field in ("policy", "scheduler_settings"):
            if source.get(field) is not None:
                print(f"    {field}={json.dumps(source[field], sort_keys=True)}")
    if result["scheduler"]:
        print("  scheduler: " + json.dumps(result["scheduler"], sort_keys=True))
    print("  drift: " + json.dumps(result["drift"], sort_keys=True))
    print("  evidence gaps: " + ", ".join(result["evidence_gaps"]))


def main():
    parser = argparse.ArgumentParser(prog="runnerctl autoscale policy", description=__doc__)
    operators = parser.add_subparsers(dest="operation", required=True)
    show_parser = operators.add_parser("show", help="inspect repository policy evidence")
    show_parser.add_argument("repository", nargs="?", default=".")
    show_parser.add_argument("--json", action="store_true")
    for operation in ("plan", "apply"):
        change_parser = operators.add_parser(operation, help=f"{operation} a repository policy change")
        change_parser.add_argument("repository", nargs="?", default=".")
        change_parser.add_argument("--file", required=True)
        change_parser.add_argument("--json", action="store_true")
        if operation == "apply":
            change_parser.add_argument("--expect", required=True)
    args = parser.parse_args()
    if args.repository != "." and not re.fullmatch(scheduler.REPO_PATTERN, args.repository):
        parser.error("expected owner/repo or .")
    if args.operation != "show":
        from .policy_change import run

        return run(args)
    result = show(args.repository)
    if args.json:
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    else:
        render(result)
    return {"complete": 0, "invalid": 2, "inconclusive": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
