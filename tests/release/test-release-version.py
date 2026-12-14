#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import chdir
from copy import deepcopy
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github/scripts/release-version.py"


def load_module(path=SCRIPT):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture_root() -> Path:
    temp = Path(tempfile.mkdtemp(prefix="runnerops-release-test-"))
    for relative in (
        "runnerctl",
        "README.md",
        "CHANGELOG.md",
        "site/index.html",
        ".github/workflows/validate.yml",
        ".github/workflows/pages.yml",
        "tests/runner/test-runnerctl-contracts.sh",
    ):
        target = temp / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        source = ROOT / relative
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return temp


def test_bump_math():
    module = load_module()
    assert module.bump_version("0.5.0", "patch") == "0.5.1"
    assert module.bump_version("0.5.9", "minor") == "0.6.0"
    assert module.bump_version("0.9.9", "major") == "1.0.0"


def test_patch_updates_public_identity():
    module = load_module()
    current = module.current_version(ROOT)
    expected = module.bump_version(current, "patch")
    temp = fixture_root()
    try:
        completed = subprocess.run(
            [
                "python3",
                str(SCRIPT),
                "--root",
                str(temp),
                "--bump",
                "patch",
                "--pr-number",
                "999",
                "--pr-title",
                "feat: test automatic release",
            ],
            text=True,
            capture_output=True,
            check=True,
        )
        assert completed.stdout.strip() == expected
        assert f'RUNNERCTL_VERSION="{expected}"' in (temp / "runnerctl").read_text()
        assert f'EXPECTED_RUNNERCTL_VERSION="{expected}"' in (
            temp / "tests/runner/test-runnerctl-contracts.sh"
        ).read_text()
        assert "releases/latest" in (temp / "README.md").read_text()
        assert f"RunnerOps v{expected}" in (temp / "site/index.html").read_text()
        for name in ("validate.yml", "pages.yml"):
            path = Path(".github/workflows") / name
            assert (temp / path).read_bytes() == (ROOT / path).read_bytes()
        changelog = (temp / "CHANGELOG.md").read_text()
        assert f"## v{expected}" in changelog
        assert "PR #999" in changelog
    finally:
        shutil.rmtree(temp)


def test_publish_gate():
    module = load_module(SCRIPT.with_name("publish-release.py"))
    repo, sha = "example/project", "a" * 40
    event = {"action": "completed", "workflow_run": {
        "status": "completed", "conclusion": "success", "event": "push", "path": ".github/workflows/validate.yml",
        "head_branch": "master", "head_repository": {"full_name": repo},
        "repository": {"full_name": repo}, "head_sha": sha, "id": 42, "run_attempt": 3,
    }}
    assert module.verified_run(event, repo)["run_attempt"] == 3
    for field, value in (
        ("event", "pull_request"), ("event", "workflow_dispatch"), ("conclusion", "failure"),
        ("head_repository", {"full_name": "someone/fork"}), ("head_branch", "release/test"),
        ("path", ".github/workflows/other.yml"), ("head_sha", "not-a-sha"), ("run_attempt", 0),
    ):
        wrong = deepcopy(event)
        wrong["workflow_run"][field] = value
        must_block(module, module.verified_run, wrong, repo)

    pr = {"title": "chore(release): v0.7.0 [release-publish]", "merged_at": "present",
          "merge_commit_sha": sha, "base": {"ref": "master", "repo": {"full_name": repo}}}
    assert module.release_intent([pr], repo, sha) == "0.7.0"
    for key, value in (("title", "Feature"), ("merged_at", None), ("merge_commit_sha", "b" * 40)):
        assert module.release_intent([{**pr, key: value}], repo, sha) is None
    must_block(module, module.release_intent, [pr, pr], repo, sha)
    jobs = {"total_count": 2, "jobs": [
        {"name": "Hosted validation", "conclusion": "success", "head_sha": sha},
        {"name": "RunnerOps self-hosted dogfood", "conclusion": "success", "head_sha": sha},
    ]}
    module.require_validation_jobs(jobs, sha)
    must_block(module, module.require_validation_jobs, jobs, "e" * 40)
    jobs["jobs"][1]["conclusion"] = "skipped"
    must_block(module, module.require_validation_jobs, jobs, sha)
    jobs["jobs"][1]["conclusion"] = "success"
    jobs["total_count"] = 3
    must_block(module, module.require_validation_jobs, jobs, sha)

    annotated = f"{'c' * 40}\trefs/tags/v0.7.0\n{sha}\trefs/tags/v0.7.0^{{}}"
    with mock.patch.object(module, "command", return_value=annotated):
        assert module.tag_target("v0.7.0", sha)
        must_block(module, module.tag_target, "v0.7.0", "b" * 40)
    with mock.patch.object(module, "command", return_value=""):
        assert not module.tag_target("v0.7.0", sha)


def must_block(module, fn, *args):
    try:
        fn(*args)
    except module.ReleaseBlocked:
        return
    raise AssertionError(f"{fn.__name__} accepted unverified input")


def test_publish_and_recover_without_branch_writes():
    module = load_module(SCRIPT.with_name("publish-release.py"))
    repo = "example/project"
    version = load_module().current_version(ROOT)
    tag = f"v{version}"
    ref = f"refs/tags/{tag}"
    git_environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    git_environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    command = module.command
    writes = []

    with tempfile.TemporaryDirectory(prefix="runnerops-release-git-") as temp, \
         mock.patch.dict(os.environ, git_environment, clear=True):
        root = Path(temp)
        remote = root / "origin.git"
        checkout = root / "validated"
        command("git", "init", "--bare", "--initial-branch=master", str(remote))
        command("git", "clone", str(remote), str(checkout))
        with chdir(checkout):
            command("git", "config", "--local", "user.useConfigOnly", "true")
            for name in ("runnerctl", "CHANGELOG.md"):
                shutil.copy2(ROOT / name, name)
            command("git", "add", "runnerctl", "CHANGELOG.md")
            command("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-m", "Validated release")
            command("git", "push", "origin", "master")
            sha = command("git", "rev-parse", "HEAD")
            command("git", "checkout", "--detach", sha)

            event = {"action": "completed", "workflow_run": {
                "status": "completed", "conclusion": "success", "event": "push",
                "path": ".github/workflows/validate.yml", "head_branch": "master",
                "head_repository": {"full_name": repo}, "repository": {"full_name": repo},
                "head_sha": sha, "id": 12, "run_attempt": 2,
            }}
            release = {"title": f"chore(release): {tag} [release-publish]", "merged_at": "present",
                       "merge_commit_sha": sha, "base": {"ref": "master", "repo": {"full_name": repo}}}
            jobs = {"total_count": 2, "jobs": [
                {"name": "Hosted validation", "conclusion": "success", "head_sha": sha},
                {"name": "RunnerOps self-hosted dogfood", "conclusion": "success", "head_sha": sha},
            ]}

            def publish_command(*args):
                if args[:2] == ("gh", "api"):
                    if args[2] == f"repos/{repo}/commits/{sha}/pulls?per_page=100":
                        return json.dumps([release])
                    assert args[2] == f"repos/{repo}/actions/runs/12/attempts/2/jobs?per_page=100"
                    return json.dumps(jobs)
                if args[:3] == ("gh", "release", "create"):
                    writes.append(args)
                    if len(writes) == 1:
                        raise subprocess.CalledProcessError(1, args)
                    return ""
                return command(*args)

            with mock.patch.object(module, "command", side_effect=publish_command), \
                 mock.patch.object(module, "existing_release", return_value=False):
                jobs["jobs"][1]["conclusion"] = "skipped"
                must_block(module, module.publish, event, repo)
                assert not module.tag_target(tag, sha)
                jobs["jobs"][1]["conclusion"] = "success"

                try:
                    module.publish(event, repo)
                except subprocess.CalledProcessError as error:
                    assert error.cmd[:4] == ("gh", "release", "create", tag)
                else:
                    raise AssertionError("expected release creation to fail after the tag push")
                tagged = command("git", "ls-remote", "--tags", "origin")
                assert module.tag_target(tag, sha)
                assert command("git", "cat-file", "-t", ref) == "tag"
                assert command("git", "for-each-ref", "--format=%(taggername) %(taggeremail)", ref) == (
                    "github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>"
                )

                recovery = root / "recovery"
                command("git", "clone", str(remote), str(recovery))
                with chdir(recovery):
                    command("git", "config", "--local", "user.useConfigOnly", "true")
                    command("git", "checkout", "--detach", sha)
                    module.publish(event, repo)
                    assert command("git", "ls-remote", "--tags", "origin") == tagged

                    release["title"] = "Regular PR"
                    module.publish(event, repo)

                assert len(writes) == 2 and writes[0] == writes[1]
                assert "--verify-tag" in writes[1]
                assert command("git", "ls-remote", "--heads", "origin") == f"{sha}\trefs/heads/master"


def main():
    test_bump_math()
    test_patch_updates_public_identity()
    test_publish_gate()
    test_publish_and_recover_without_branch_writes()
    print("[PASS] release version automation contracts")


if __name__ == "__main__":
    main()
