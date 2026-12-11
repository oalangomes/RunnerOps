#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
python3 -B - "$ROOT" <<'PY'
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

platform = Path(sys.argv[1])
runnerctl = platform / "runnerctl"
skill = "runnerops-manage-runners"


def cli(env, args, code=0):
    result = subprocess.run([str(runnerctl)] + args, env=env, capture_output=True, text=True)
    assert result.returncode == code, (result.returncode, result.stdout, result.stderr)
    return result.stdout


def plan(env, tool, name, code=0, options=()):
    return json.loads(cli(env, ["skills", "plan", tool, "--skill", name, "--json"] + list(options), code))


with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    home = root / "home with spaces"
    project = root / "test project"
    project.mkdir()
    runtime = root / "runtime.env"
    runtime.write_text("exit 72\n", encoding="utf-8")
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(root / "config"),
               ACTIONS_RUNNERS_HOME=str(platform), ACTIONS_RUNNERS_ENV=str(runtime))
    env.pop("CODEX_HOME", None)

    empty = plan(env, "codex", skill)
    assert empty == plan(env, "codex", skill)
    expected = empty["artifacts"][0]
    assert empty["kind"] == "AgentSkillsDistributionPlan" and not empty["mutation"]
    assert empty["platform_version"] == cli(env, ["--version"]).strip().split()[-1]
    assert empty["status"] == "ready" and expected["action"] == "ADD"
    assert expected["content_status"] == "ABSENT" and expected["ownership"] == "ABSENT"
    assert not home.exists() and not (root / "config").exists()

    project_plan = plan(env, "copilot", skill, options=("--scope", "project", "--project-dir", str(project)))
    assert project_plan["artifacts"][0]["destination"] == str(project / ".github" / "skills" / skill)
    assert list(project.iterdir()) == []

    installer = platform / "scripts/setup/install-agent-skills.sh"
    target = Path(expected["destination"])
    shutil.copytree(platform / "skills" / skill, target)
    entry = target / "SKILL.md"
    original = entry.read_bytes()

    matching = plan(env, "codex", skill, 3)
    observed = matching["artifacts"][0]
    assert observed["content_status"] == "MATCH" and observed["ownership"] == "UNKNOWN"
    assert observed["action"] == "CONFLICT" and observed["installed_fingerprint"] == expected["source_fingerprint"]
    assert matching["fingerprint"] != empty["fingerprint"] and entry.read_bytes() == original

    edited = original + b"\n# User edits\n"
    entry.write_bytes(edited)
    alias = target.parent / "manage-local-github-runners"
    alias.write_text("external legacy content", encoding="utf-8")
    drift = plan(env, "codex", skill, 3)
    observed = drift["artifacts"][0]
    assert observed["content_status"] == "DRIFT" and observed["ownership"] == "UNKNOWN"
    assert "LEGACY_PATH_OCCUPIED" in observed["diagnostics"]
    assert drift["fingerprint"] != matching["fingerprint"] and entry.read_bytes() == edited
    assert alias.read_text(encoding="utf-8") == "external legacy content"

    extra = target / "external.md"
    extra.symlink_to(entry)
    unsafe = plan(env, "codex", skill, 3)["artifacts"][0]
    assert "DESTINATION_UNSUPPORTED_TREE_ENTRY" in unsafe["diagnostics"]
    assert unsafe["installed_fingerprint"] is None and extra.is_symlink()

    link = project / ".claude"
    link.symlink_to(home / ".codex", target_is_directory=True)
    unsafe = plan(env, "claude", skill, 3, ("--scope", "project", "--project-dir", str(project)))["artifacts"][0]
    assert "DESTINATION_SYMLINK" in unsafe["diagnostics"] and link.is_symlink()

    custom = dict(env, CODEX_HOME=str(root / "custom"))
    mismatch = plan(custom, "codex", "runnerops-operator", 3)["artifacts"][0]
    assert "CODEX_HOME_DIFFERS_FROM_INSTALLER_ROOT" in mismatch["diagnostics"]
    assert not (root / "custom").exists()

    for tool in ("codex", "copilot", "claude", "agents"):
        absent = plan(env, tool, "runnerops-operator")["artifacts"][0]
        subprocess.run([str(installer), "--tool", tool, "--skill", "runnerops-operator"], env=env,
                       check=True, capture_output=True)
        present = plan(env, tool, "runnerops-operator")["artifacts"][0]
        assert present["content_status"] == "MATCH", (tool, present)
        assert present["installed_fingerprint"] == absent["source_fingerprint"]
        assert present["ownership"] == "MANAGED" and present["action"] == "KEEP"
        record = present["ownership_record"]
        assert record["platform_version"] == empty["platform_version"]
        assert record["platform_revision"] == empty["platform_revision"]

    assert not (root / "config").exists()
print("[PASS] Agent Skills plan preserves drift, ownership, aliases, symlinks and rendered projections")
PY
