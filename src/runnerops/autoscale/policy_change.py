"""Plan and persist repository policy using the scheduler's existing snapshot."""

import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import policy, scheduler
from .contracts import AuditError, canonical_repo, utcnow
from .store import Settings


VERSION = policy.SCHEMA_VERSION
VERSION_FIELD = scheduler.POLICY_VERSION_FIELD
MAX_INPUT_BYTES = 32768
OPTIONAL_FIELDS = {"max_cpu_percent": (int, float), "group": (str,),
                   "profile": (str,), "name_prefix": (str,)}


def _fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode()).hexdigest()


@contextmanager
def policy_lock(path):
    directory = path.parent
    checkout = Path(__file__).resolve().parents[3]
    if not directory.is_absolute() or checkout in (directory.resolve(), *directory.resolve().parents):
        raise scheduler.SchedulerError("UNSAFE_POLICY_DIRECTORY", 3)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            attributes = os.fstat(descriptor)
            if attributes.st_mode & 0o022 or attributes.st_uid != os.geteuid():
                raise scheduler.SchedulerError("UNSAFE_POLICY_DIRECTORY", 3)
            lock = os.open(path.name + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                           0o600, dir_fd=descriptor)
            try:
                attributes = os.fstat(lock)
                if (not stat.S_ISREG(attributes.st_mode) or attributes.st_mode & 0o077
                        or attributes.st_uid != os.geteuid()):
                    raise scheduler.SchedulerError("UNSAFE_POLICY_LOCK", 3)
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise scheduler.SchedulerError("POLICY_BUSY", 3) from None
                yield descriptor
            finally:
                os.close(lock)
        finally:
            os.close(descriptor)
    except OSError:
        raise scheduler.SchedulerError("POLICY_STORAGE_UNAVAILABLE", 3) from None


def write_atomic(directory_fd, name, content):
    temporary = f".policy-{uuid.uuid4().hex}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                 0o600, dir_fd=directory_fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def _unique_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError
    return result


def _read_request(path, repository):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError
            raw = stream.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            raise ValueError
        value = json.loads(raw, object_pairs_hook=_unique_object)
        if (not isinstance(value, dict) or set(value) != {"schema_version", "repository", "policy"}
                or type(value["schema_version"]) is not int or value["schema_version"] != VERSION
                or canonical_repo(value["repository"]).casefold() != repository.casefold()
                or not isinstance(value["policy"], dict) or not value["policy"]):
            raise ValueError
        return value["policy"]
    except (OSError, ValueError, AuditError, RecursionError, TypeError):
        raise scheduler.SchedulerError("INVALID_POLICY_REQUEST") from None


def _merge(base, requested):
    if not isinstance(requested, dict) or not requested or requested.keys() - base.keys():
        raise scheduler.SchedulerError("INVALID_POLICY_FIELDS")
    result = dict(base)
    for name, value in requested.items():
        previous = base[name]
        if isinstance(previous, dict):
            result[name] = _merge(previous, value)
            continue
        if name in OPTIONAL_FIELDS:
            valid = value is None or type(value) in OPTIONAL_FIELDS[name]
        else:
            valid = type(value) is type(previous)
        if isinstance(value, list):
            valid = valid and all(isinstance(item, str) and item.strip() and "," not in item
                                  for item in value)
        if not valid:
            raise scheduler.SchedulerError("INVALID_POLICY_FIELD_VALUE")
        result[name] = value
    return result


def _diff(current, desired, prefix=""):
    changes = []
    for name in sorted(current):
        old, new = current[name], desired[name]
        if isinstance(old, dict):
            changes.extend(_diff(old, new, f"{prefix}{name}."))
        elif old != new:
            changes.append({"field": prefix + name, "from": old, "to": new})
    return changes


def _scheduler_binding(repository, path, interval):
    state, gaps = policy._scheduler(repository)
    if gaps:
        raise scheduler.SchedulerError("SCHEDULER_STATE_UNKNOWN", 3)
    if state["service_loaded"]:
        service, problem = policy._unit(state["service"], "Environment")
        try:
            values = dict(part.split("=", 1) for part in shlex.split(service["Environment"]))
        except (ValueError, KeyError):
            values = {}
        if (problem or values.get("RUNNEROPS_AUTOSCALE_POLICY_FILE") != str(path)
                or values.get("RUNNER_STATE_ROOT") != str(path.parent.parent)
                or values.get("RUNNER_AUTOSCALE_ENABLED") != "true"
                or values.get(policy.REPOSITORY_FIELD, "").casefold() != repository.casefold()):
            raise scheduler.SchedulerError("SCHEDULER_POLICY_BINDING_UNKNOWN", 3)
        if state["timer_interval_seconds"] != interval:
            raise scheduler.SchedulerError("SCHEDULER_INTERVAL_MISMATCH", 3)
    elif state["enabled"] or state["active"]:
        raise scheduler.SchedulerError("SCHEDULER_POLICY_BINDING_UNKNOWN", 3)
    return {key: state[key] for key in ("enabled", "active", "service_loaded", "timer_interval_seconds")}


def _prepare(repository, path, requested):
    env, current = policy._read_snapshot(repository)
    if current["status"] not in ("valid", "absent"):
        raise scheduler.SchedulerError(current["diagnostic"], 3)
    baseline = current if env else policy._project({}, "defaults", VERSION)
    current_policy = baseline["policy"]
    proposed = _merge(current_policy, requested)
    if proposed["burst_enabled"] and not current_policy["burst_enabled"]:
        raise scheduler.SchedulerError("BURST_EXECUTION_UNSUPPORTED")
    interval = baseline["scheduler_settings"]["interval_seconds"]
    settings = Settings.from_env(env)
    proposed_env = scheduler._policy_values(repository, interval, proposed, settings)
    proposed_env[VERSION_FIELD] = str(VERSION)
    desired = policy._project(proposed_env, "managed_scheduler_snapshot", VERSION)
    if desired["status"] != "valid":
        raise scheduler.SchedulerError(desired["diagnostic"])
    compatibility = ["CAPACITY_REQUIRES_SEPARATE_OBSERVATION"]
    local = desired["policy"]["local_provision"]
    provision_labels = {x.casefold() for x in local["template"]["labels"]}
    if local["enabled"] and "self-hosted" not in provision_labels:
        raise scheduler.SchedulerError("PROVISION_TEMPLATE_REQUIRES_SELF_HOSTED")
    scoped_labels = {x.casefold() for x in desired["policy"]["label_scope"]}
    if local["enabled"] and not scoped_labels <= provision_labels:
        compatibility.append("PROVISION_TEMPLATE_DOES_NOT_COVER_POLICY_SCOPE")
    ephemeral = desired["policy"]["local_ephemeral"]
    if ephemeral["enabled"] and not scoped_labels <= {x.casefold() for x in ephemeral["labels"]}:
        compatibility.append("EPHEMERAL_TEMPLATE_DOES_NOT_COVER_POLICY_SCOPE")
    binding = _scheduler_binding(repository, path, interval)
    if not env and binding["service_loaded"]:
        raise scheduler.SchedulerError("SNAPSHOT_MISSING", 3)
    status = "keep" if proposed_env == env else "change"
    reconciliation = "unchanged"
    if status == "change":
        reconciliation = "next_tick" if binding["active"] else "on_scheduler_execution"
    details = {
        "schema_version": VERSION,
        "kind": "AutoscalePolicyPlan",
        "status": status,
        "repository": repository,
        "current": baseline,
        "proposed": desired,
        "changes": _diff(current_policy, desired["policy"]),
        "validation": {"status": "valid", "diagnostics": compatibility},
        "scheduler": binding,
        "scheduler_reconciliation": reconciliation,
        "postconditions": {
            "snapshot_fingerprint": desired["fingerprint"],
            "scheduler_enablement_unchanged": True,
            "capacity_mutation": False,
        },
        "mutation": False,
    }
    details["fingerprint"] = _fingerprint({"repository": repository, "before": env,
                                          "after": proposed_env, "scheduler": binding})
    return details, env, proposed_env


def _receipt_name(path, expected):
    return f"{path.name}.{expected[7:]}.receipt.json"


def _receipt_matches(directory_fd, name, expected, repository, desired, binding):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(fd, "rb") as stream:
            attributes = os.fstat(stream.fileno())
            if (not stat.S_ISREG(attributes.st_mode) or attributes.st_mode & 0o077
                    or attributes.st_uid != os.geteuid()):
                return False
            receipt = json.loads(stream.read(MAX_INPUT_BYTES * 4))
        return (receipt["fingerprint"] == expected and receipt["repository"] == repository
                and receipt["desired_environment"] == desired and receipt["scheduler"] == binding)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def apply(requested_repository, request_file, expected):
    if not re.fullmatch(policy.FINGERPRINT, expected):
        raise scheduler.SchedulerError("INVALID_PLAN_FINGERPRINT")
    repository = scheduler.canonical_repository(requested_repository)
    path = scheduler.policy_path(repository)
    requested = _read_request(request_file, repository)
    preview, _, _ = _prepare(repository, path, requested)
    if preview["status"] != "keep" and expected != preview["fingerprint"]:
        raise scheduler.SchedulerError("POLICY_PLAN_STALE", 3)
    with policy_lock(path) as directory_fd:
        result, previous, desired = _prepare(repository, path, requested)
        receipt_name = _receipt_name(path, expected)
        if expected != result["fingerprint"] and not (
            result["status"] == "keep" and _receipt_matches(
                directory_fd, receipt_name, expected, repository, desired, result["scheduler"]
            )
        ):
            raise scheduler.SchedulerError("POLICY_PLAN_STALE", 3)
        result["kind"] = "AutoscalePolicyApply"
        result["fingerprint"] = expected
        if result["status"] == "keep":
            return result

        # The receipt covers both states before the single, atomic publish.
        # It remains interpretable after interruption by reading the active snapshot.
        receipt = {
            "schema_version": VERSION,
            "fingerprint": expected,
            "repository": repository,
            "prepared_at": utcnow().isoformat(),
            "scheduler": result["scheduler"],
            "previous_environment": previous,
            "desired_environment": desired,
        }
        write_atomic(directory_fd, receipt_name, json.dumps(receipt, sort_keys=True) + "\n")
        current, observed = policy._read_snapshot(repository)
        if current != previous or observed["status"] not in ("valid", "absent"):
            raise scheduler.SchedulerError("POLICY_PLAN_STALE", 3)
        result["receipt"] = str(path.parent / receipt_name)
        try:
            write_atomic(directory_fd, path.name, scheduler._render_policy(desired))
            read_back, snapshot = policy._read_snapshot(repository)
            if read_back != desired or snapshot["fingerprint"] != result["proposed"]["fingerprint"]:
                raise scheduler.SchedulerError("POLICY_SNAPSHOT_UNVERIFIED", 3)
            interval = snapshot["scheduler_settings"]["interval_seconds"]
            if _scheduler_binding(repository, path, interval) != result["scheduler"]:
                raise scheduler.SchedulerError("SCHEDULER_STATE_CHANGED", 3)
        except (OSError, scheduler.SchedulerError):
            result.update(status="inconclusive", mutation=None,
                          diagnostic="POLICY_APPLY_OUTCOME_INCONCLUSIVE")
        else:
            result.update(status="applied", mutation=True)
        return result


def run(args):
    try:
        if args.operation == "apply":
            result = apply(args.repository, args.file, args.expect)
        else:
            repository = scheduler.canonical_repository(args.repository)
            requested = _read_request(args.file, repository)
            result, _, _ = _prepare(repository, scheduler.policy_path(repository), requested)
    except scheduler.SchedulerError as error:
        result = {
            "schema_version": VERSION,
            "kind": "AutoscalePolicyError",
            "status": "error",
            "diagnostic": error.code,
        }
        status = error.exit_code
    else:
        status = 3 if result["status"] == "inconclusive" else 0
    print(json.dumps(result, sort_keys=True, indent=None if args.json else 2))
    return status
