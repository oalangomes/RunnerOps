"""Read-only structural evidence for GitHub Actions workflow routes."""
import hashlib
import json
from pathlib import Path
import re

SCHEMA_VERSION = 1
MAX_WORKFLOWS = 100
MAX_BYTES = 256 * 1024
LITERAL = re.compile(r"[A-Za-z0-9_.:/+-]+")
JOB_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
EVENT = re.compile(r"[a-z][a-z_]+")
# Recognize only known GitHub standard images. Custom labels can share a prefix.
HOSTED = frozenset({
    "ubuntu-latest", "ubuntu-slim", "ubuntu-22.04", "ubuntu-24.04", "ubuntu-26.04",
    "ubuntu-22.04-arm", "ubuntu-24.04-arm", "ubuntu-26.04-arm",
    "windows-latest", "windows-2022", "windows-2025", "windows-2025-vs2026",
    "windows-11-arm", "windows-11-vs2026-arm",
    "macos-latest", "macos-15", "macos-26", "xcode-27",
    "macos-15-intel", "macos-26-intel",
})
EXTERNAL_EVENTS = frozenset({
    "pull_request", "pull_request_target", "workflow_run", "issue_comment",
    "repository_dispatch", "workflow_call", "discussion", "discussion_comment",
    "issues", "issue_comment", "public", "fork", "watch",
})
SAFE_EVENTS = frozenset({"push", "workflow_dispatch", "schedule", "release"})


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _parse(source):
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("YAML_PARSER_UNAVAILABLE") from exc

    try:
        # Compose only. BaseLoader preserves a scalar `on` and leaves mapping
        # pairs intact, so duplicate keys cannot silently discard jobs.
        document = yaml.compose(source, Loader=yaml.BaseLoader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError("INVALID_OR_UNSUPPORTED_YAML") from exc

    if document is None:
        raise ValueError("EMPTY_YAML_DOCUMENT")

    # Inspect the whole graph before extracting any route. Alias expansion,
    # merge keys, and custom tags are outside this evidence contract.
    pending = [document]
    seen = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            raise ValueError("UNSUPPORTED_YAML_ALIAS")
        seen.add(id(node))
        if node.id == "mapping" and node.tag == "tag:yaml.org,2002:map":
            keys = set()
            for key, value in node.value:
                if key.id != "scalar" or key.tag != "tag:yaml.org,2002:str" or key.value == "<<":
                    raise ValueError("UNSUPPORTED_YAML_KEY")
                if key.value in keys:
                    raise ValueError("DUPLICATE_YAML_KEY")
                keys.add(key.value)
                pending.extend((key, value))
        elif node.id == "sequence" and node.tag == "tag:yaml.org,2002:seq":
            pending.extend(node.value)
        elif node.id != "scalar" or node.tag != "tag:yaml.org,2002:str":
            raise ValueError("UNSUPPORTED_YAML_NODE")
    return _mapping(document)


def _mapping(node):
    if node is None or node.id != "mapping":
        raise ValueError("YAML_MAPPING_REQUIRED")
    return {key.value: value for key, value in node.value}


def _literals(node):
    if node is None:
        return None
    values = node.value if node.id == "sequence" else [node]
    if any(value.id != "scalar" or not LITERAL.fullmatch(value.value) for value in values):
        return None
    return [value.value for value in values]


def _triggers(node):
    if node is not None and node.id == "mapping":
        triggers = _mapping(node)
        if not all(value.id == "mapping" or (
            value.id == "scalar" and value.value in ("", "~", "null", "Null", "NULL")
        ) for value in triggers.values()):
            return []
        names = list(triggers)
    else:
        names = _literals(node) or []
    if any(not EVENT.fullmatch(name) or name in ("true", "false", "null") for name in names):
        return []
    return sorted(set(names))


def _diagnostic(code, path, job=None, level="warning"):
    return {"code": code, "file": path, "job": job, "severity": level}


def _read_one(path, relative):
    out = {"path": relative, "sha256": None, "triggers": [], "jobs": [],
           "diagnostics": [], "status": "complete"}
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("SYMLINK_OR_NOT_FILE")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("FILE_TOO_LARGE")
        with path.open("rb") as workflow_file:
            data = workflow_file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("FILE_TOO_LARGE")
        source = data.decode("utf-8")
    except (OSError, UnicodeError, ValueError) as exc:
        out["diagnostics"].append(_diagnostic(
            str(exc) if isinstance(exc, ValueError) else "UNREADABLE_FILE", relative, level="error"))
        out["status"] = "inconclusive"
        return out

    out["sha256"] = digest(data)
    try:
        workflow = _parse(source)
        jobs = _mapping(workflow.get("jobs"))
    except ValueError as exc:
        out["diagnostics"].append(_diagnostic(str(exc), relative, level="error"))
        out["status"] = "inconclusive"
        return out

    events = _triggers(workflow.get("on"))
    out["triggers"] = events
    if not events:
        out["diagnostics"].append(_diagnostic("TRIGGERS_UNKNOWN", relative, level="error"))
    if not jobs:
        out["diagnostics"].append(_diagnostic("JOBS_UNKNOWN", relative, level="error"))

    for job_id, node in jobs.items():
        job, codes = _read_job(job_id, node, source, events)
        out["jobs"].append(job)
        out["diagnostics"].extend(_diagnostic(code, relative, job_id, "error") for code in codes)
    if out["diagnostics"]:
        out["status"] = "inconclusive"
    return out


def _read_job(job_id, node, source, events):
    job = {"id": job_id, "runner_kind": "unknown", "labels": [], "runs_on": None,
           "line": None, "needs": [], "reusable": False, "dynamic": False}
    if not JOB_ID.fullmatch(job_id) or node.id != "mapping":
        return job, ["UNSUPPORTED_JOB_DEFINITION"]

    fields = _mapping(node)
    codes = []
    if "needs" in fields:
        needed = _literals(fields["needs"])
        if needed is None or any(not JOB_ID.fullmatch(name) for name in needed):
            codes.append("DYNAMIC_NEEDS")
        else:
            job["needs"] = needed
    features = [key for key in fields if key in ("container", "services", "environment", "permissions", "strategy")]
    if features:
        job["features"] = features
    strategy = fields.get("strategy")
    if strategy is not None and (strategy.id != "mapping" or "matrix" in _mapping(strategy)):
        codes.append("MATRIX_OR_DYNAMIC_STRATEGY_NOT_EXPANDED")

    if "uses" in fields:
        job["reusable"] = True
        reference = fields["uses"]
        if reference.id == "scalar":
            job["uses"] = reference.value
        return job, codes + ["REUSABLE_WORKFLOW_ROUTE_UNKNOWN"]

    runs_on = fields.get("runs-on")
    if runs_on is None:
        return job, codes + ["MISSING_RUNS_ON"]
    job["line"] = runs_on.start_mark.line + 1
    job["runs_on"] = source[runs_on.start_mark.index:runs_on.end_mark.index].strip()
    if runs_on.id == "mapping":
        route = _mapping(runs_on)
        job["labels"] = _literals(route.get("labels")) or []
        group = route.get("group")
        if group is not None and group.id == "scalar" and "${{" not in group.value:
            job["group"] = group.value
        return job, codes + ["RUNNER_MAPPING_ROUTE_UNKNOWN"]

    labels = _literals(runs_on)
    if not labels:
        job["dynamic"] = True
        return job, codes + ["DYNAMIC_OR_UNSUPPORTED_RUNS_ON"]
    if any(label.casefold() == "self-hosted" for label in labels):
        job.update(runner_kind="self-hosted", labels=labels)
        if EXTERNAL_EVENTS.intersection(events):
            codes.append("UNTRUSTED_EVENT_SELF_HOSTED")
    elif len(labels) == 1 and labels[0].casefold() in HOSTED:
        job.update(runner_kind="hosted", labels=labels)
    else:
        job.update(dynamic=True, labels=labels)
        codes.append("CUSTOM_OR_UNSUPPORTED_RUNS_ON")
    return job, codes


def discover(root):
    """Inspect a checkout or its workflow directory; never follow workflow symlinks."""
    root = Path(root).absolute()
    if root.is_file():
        directory, files = root.parent, [root]
    else:
        directory = root / ".github" / "workflows"
        if root.name == "workflows":
            directory = root
        files = sorted(
            [p for p in directory.iterdir() if p.suffix.lower() in (".yml", ".yaml")],
            key=lambda p: p.name,
        ) if directory.is_dir() and not (directory.is_symlink() or directory.parent.is_symlink()) else []
    if len(files) > MAX_WORKFLOWS:
        raise ValueError("WORKFLOW_LIMIT_EXCEEDED")
    if not files:
        return {"schema_version": SCHEMA_VERSION, "kind": "WorkflowDiscovery",
                "root": str(root), "fingerprint": digest(b"[]"), "status": "inconclusive",
                "workflows": [], "diagnostics": [_diagnostic("NO_WORKFLOWS", str(directory), level="error")]}
    workflows = [_read_one(path, path.name) for path in files]
    evidence = [{"path": w["path"], "sha256": w["sha256"]} for w in workflows]
    return {"schema_version": SCHEMA_VERSION, "kind": "WorkflowDiscovery",
            "root": str(directory), "fingerprint": digest(canonical(evidence).encode()),
            "status": ("complete" if all(x["status"] == "complete" for x in workflows) else "inconclusive"),
            "workflows": workflows,
            "diagnostics": [item for w in workflows for item in w["diagnostics"]]}


def exit_code(payload):
    return 0 if payload["status"] == "complete" else 3
