#!/usr/bin/env python3
"""Publish the exact protected-master SHA validated for a merged release PR."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SHA = r"[0-9a-f]{40}"
RELEASE_PR = re.compile(rf"chore\(release\): v({SEMVER}) \[release-publish\]")


class ReleaseBlocked(RuntimeError):
    pass


def verified_run(event, repository):
    run = event["workflow_run"]
    if (event.get("action") != "completed" or run.get("status") != "completed"
            or run.get("conclusion") != "success" or run.get("event") != "push"
            or run.get("path") != ".github/workflows/validate.yml"
            or run.get("head_branch") != "master"
            or (run.get("head_repository") or {}).get("full_name") != repository
            or (run.get("repository") or {}).get("full_name") != repository
            or not re.fullmatch(SHA, run.get("head_sha") or "")
            or type(run.get("id")) is not int or run["id"] < 1
            or type(run.get("run_attempt")) is not int or run["run_attempt"] < 1):
        raise ReleaseBlocked("trigger is not a successful validation of an exact master push")
    return run


def release_intent(pull_requests, repository, sha):
    candidates = []
    for pr in pull_requests:
        base = pr.get("base") or {}
        match = RELEASE_PR.fullmatch(pr.get("title") or "")
        if (match and pr.get("merged_at") and pr.get("merge_commit_sha") == sha
                and base.get("ref") == "master"
                and (base.get("repo") or {}).get("full_name") == repository):
            candidates.append(match.group(1))
    if len(candidates) > 1:
        raise ReleaseBlocked("ambiguous release PR for the validated SHA")
    return candidates[0] if candidates else None


def require_validation_jobs(attempt_jobs, sha):
    jobs = attempt_jobs["jobs"]
    if attempt_jobs["total_count"] != len(jobs):
        raise ReleaseBlocked("validation job collection is incomplete")
    for name in ("Hosted validation", "RunnerOps self-hosted dogfood"):
        matching = [job for job in jobs if job.get("name") == name]
        if (len(matching) != 1 or matching[0].get("conclusion") != "success"
                or matching[0].get("head_sha") != sha):
            raise ReleaseBlocked(f"validation did not complete successfully: {name}")


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def tag_target(tag, sha):
    ref = f"refs/tags/{tag}"
    lines = command("git", "ls-remote", "--tags", "origin", ref, f"{ref}^{{}}")
    refs = {}
    for line in lines.splitlines():
        target, name = line.split()
        refs[name] = target
    if ref not in refs:
        return False
    actual = refs.get(f"{ref}^{{}}", refs[ref])
    if actual != sha:
        raise ReleaseBlocked(f"{tag} points to {actual}, expected {sha}")
    return True


def existing_release(repository, tag):
    response = subprocess.run(
        ("gh", "api", "--include", f"repos/{repository}/releases/tags/{tag}"),
        capture_output=True, text=True, check=False,
    )
    headers, _, body = response.stdout.replace("\r\n", "\n").partition("\n\n")
    status = re.match(r"HTTP/[\d.]+ (\d{3})\b", headers)
    if response.returncode == 0 and status and status.group(1) == "200":
        release = json.loads(body)
        if release.get("tag_name") != tag or release.get("draft") is not False:
            raise ReleaseBlocked(f"existing GitHub release for {tag} has unexpected metadata")
        return True
    if response.returncode != 0 and status and status.group(1) == "404":
        return False
    raise ReleaseBlocked("GitHub Release lookup was inconclusive")


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def publish(event, repository):
    run = verified_run(event, repository)
    sha = run["head_sha"]
    if command("git", "rev-parse", "HEAD") != sha:
        raise ReleaseBlocked("checkout does not match the validated SHA")
    command("git", "fetch", "origin", "refs/heads/master:refs/remotes/origin/master", "--tags")
    if subprocess.run(("git", "merge-base", "--is-ancestor", sha, "origin/master"), check=False).returncode:
        raise ReleaseBlocked("validated SHA is outside current master history")

    pull_requests = json.loads(command(
        "gh", "api", f"repos/{repository}/commits/{sha}/pulls?per_page=100",
    ))
    if not isinstance(pull_requests, list) or len(pull_requests) >= 100:
        raise ReleaseBlocked("release PR association was not fully observed")
    version = release_intent(pull_requests, repository, sha)
    if version is None:
        print("Validated master push has no matching merged release PR.")
        return

    jobs = json.loads(command(
        "gh", "api",
        f"repos/{repository}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100",
    ))
    require_validation_jobs(jobs, sha)
    if command("./runnerctl", "--version") != f"runnerctl {version}":
        raise ReleaseBlocked("release PR version does not match runnerctl at the validated SHA")
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
    entry = re.search(r"^## v(\d+\.\d+\.\d+) — ", changelog, flags=re.MULTILINE)
    if not entry or entry.group(1) != version:
        raise ReleaseBlocked("release PR version does not match the first changelog release")

    tag = f"v{version}"
    present = tag_target(tag, sha)
    if existing_release(repository, tag):
        if not present:
            raise ReleaseBlocked("GitHub Release exists without its verified tag")
        print(f"{tag} already published at {sha}.")
        return
    later_versions = [
        name[1:] for name in command("git", "tag", "--list", "v*").splitlines()
        if re.fullmatch(rf"v{SEMVER}", name) and version_key(name[1:]) > version_key(version)
    ]
    if later_versions:
        raise ReleaseBlocked("a newer version is already tagged")
    if not present:
        command(
            "git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "tag", "-a", tag, sha, "-m", f"RunnerOps {tag}",
        )
        command("git", "push", "origin", f"refs/tags/{tag}:refs/tags/{tag}")

    # Re-read the remote tag even on recovery. Never create a release for a
    # reassigned tag or auto-create a tag via the release API.
    if not tag_target(tag, sha):
        raise ReleaseBlocked("pushed tag could not be verified")
    notes = Path("docs/release-notes.md")
    first = notes.read_text(encoding="utf-8").splitlines()[:1] if notes.is_file() else []
    params = ("--notes-file", str(notes)) if first and re.search(
        rf"(?<![\w.]){re.escape(tag)}(?![\w.])", first[0]
    ) else ("--generate-notes",)
    command("gh", "release", "create", tag, "--repo", repository, "--verify-tag",
            "--title", f"RunnerOps {tag}", *params)
    print(f"{tag} published for validated SHA {sha} using run {run['id']}/{run['run_attempt']}.")


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        publish(event, os.environ["GITHUB_REPOSITORY"])
    except (ReleaseBlocked, OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
        print(f"Release blocked: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
