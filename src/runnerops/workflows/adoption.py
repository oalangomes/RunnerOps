"""Deterministic, read-only workflow adoption plans."""
import hashlib

from .discovery import EXTERNAL_EVENTS, SAFE_EVENTS, canonical, discover


PROFILES = {
    "hosted": "ubuntu-latest",
    "local-first": "[self-hosted, Linux, X64, local-runner]",
    "hybrid": "[self-hosted, Linux, X64, local-runner]",
}


def plan(root, profile, targets=()):
    if profile not in PROFILES:
        raise ValueError("INVALID_ADOPTION_PROFILE")
    targets = set(targets)
    if profile == "hybrid" and not targets:
        raise ValueError("HYBRID_REQUIRES_EXPLICIT_JOB_SELECTION")
    if any(not target or ":" not in target or "/" in target or target.count(":") != 1 for target in targets):
        raise ValueError("INVALID_JOB_TARGET")
    snapshot = discover(root)
    known = {w["path"] + ":" + j["id"] for w in snapshot["workflows"] for j in w["jobs"]}
    changes = []
    blocked = [{"file": target, "code": "JOB_TARGET_NOT_FOUND"} for target in sorted(targets - known)]
    if snapshot["status"] != "complete":
        affected = [w["path"] for w in snapshot["workflows"] if w["status"] != "complete"]
        blocked.extend({"file": path, "code": "AUDIT_INCONCLUSIVE"} for path in affected or [None])

    for workflow in snapshot["workflows"] if snapshot["status"] == "complete" else ():
        path = workflow["path"]
        if targets and not any(path + ":" + j["id"] in targets for j in workflow["jobs"]):
            continue
        events = set(workflow["triggers"])
        if profile in ("local-first", "hybrid") and (not events or events - SAFE_EVENTS or events & EXTERNAL_EVENTS):
            blocked.append({"file": path, "code": "UNTRUSTED_OR_UNSUPPORTED_TRIGGERS"})
            continue
        for job in workflow["jobs"]:
            if targets and path + ":" + job["id"] not in targets:
                continue
            if "features" in job:
                if profile in ("local-first", "hybrid") and any(x in job["features"] for x in ("container", "services")):
                    blocked.append({"file": path, "job": job["id"], "code": "UNREVIEWED_JOB_ISOLATION"})
                    continue
            if profile in ("local-first", "hybrid") and job["runner_kind"] == "hosted" and job["labels"] != ["ubuntu-latest"]:
                blocked.append({"file": path, "job": job["id"], "code": "NONSTANDARD_HOSTED_PLATFORM"})
                continue
            target = PROFILES[profile]
            if job["runs_on"] == target:
                continue
            # Show the proposed label change in the plan without producing a patch.
            changes.append({"file": path, "job": job["id"], "line": job["line"],
                            "from": job["runs_on"], "to": target, "source_sha256": workflow["sha256"]})
    basis = {"source": snapshot["fingerprint"], "profile": profile,
             "targets": sorted(targets), "changes": changes, "blocked": blocked}
    plan_fingerprint = hashlib.sha256(canonical(basis).encode("utf-8")).hexdigest()
    return {"schema_version": 1, "kind": "WorkflowAdoptionPlan",
            "profile": profile, "targets": sorted(targets), "root": snapshot["root"],
            "source_fingerprint": snapshot["fingerprint"], "audit_status": snapshot["status"],
            "audit_diagnostics": snapshot["diagnostics"],
            "fingerprint": plan_fingerprint,
            "status": "blocked" if blocked else "ready",
            "changes": changes, "blocked": blocked, "mutation": False}


def apply(root, profile, expected_fingerprint, *, confirmed=False, targets=()):
    """Keep the public apply boundary closed pending routing qualification."""
    raise ValueError("ADOPTION_APPLY_SUSPENDED")
