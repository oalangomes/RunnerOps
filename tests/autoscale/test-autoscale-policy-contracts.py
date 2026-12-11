#!/usr/bin/env python3
"""Public read-only policy inspection contracts."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from runnerops import capacity
from runnerops.autoscale import planner, policy, scheduler


REPO = "Example/Alpha"
OTHER = "Example/Beta"
INVOCATION = "a" * 32


class PolicyContracts(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "RUNNER_STATE_ROOT": str(self.root / "state"),
            "ACTIONS_RUNNERS_HOME": str(ROOT),
        }
        environment = mock.patch.dict(os.environ, self.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        capacity.reset_process_cache()
        self.addCleanup(capacity.reset_process_cache)
        self.timer = {"LoadState": "loaded", "UnitFileState": "disabled", "ActiveState": "inactive"}
        self.service = {"LoadState": "loaded", "ActiveState": "inactive", "InvocationID": ""}
        units = mock.patch.object(scheduler, "unit_properties", side_effect=self.systemd)
        units.start()
        self.addCleanup(units.stop)
        commands = mock.patch.object(capacity, "command", side_effect=self.command)
        self.command_mock = commands.start()
        self.addCleanup(commands.stop)
        self.journal = ""

    def systemd(self, unit, *properties):
        return dict(self.timer if unit.endswith(".timer") else self.service)

    def command(self, *args):
        if args[:2] == ("git", "remote"):
            return f"git@github.com:{REPO}.git"
        if args[:3] == ("gh", "repo", "view") and args[3] == OTHER:
            return OTHER
        if args[0] == "journalctl":
            return self.journal
        self.fail(f"unexpected query {args[:3]}")

    def write_snapshot(self, repository, settings=(), contents=None):
        path = scheduler.policy_path(repository)
        path.parent.mkdir(parents=True, exist_ok=True)
        if contents is None:
            with mock.patch.dict(os.environ, dict(settings)):
                contents = scheduler._policy_contents(repository, scheduler.interval_seconds())
        path.write_text(contents)
        return path

    def log_result(self, repo, fingerprint, *, invocation=INVOCATION, unit=None):
        return json.dumps({
            "_UID": str(os.geteuid()),
            "_SYSTEMD_USER_UNIT": unit or scheduler.unit_identity(REPO)["service"],
            "_SYSTEMD_INVOCATION_ID": invocation,
            "__REALTIME_TIMESTAMP": "1797000000000000",
            "MESSAGE": json.dumps({
                "kind": "AutoscaleControllerResult", "schema_version": 1,
                "repository": repo, "evaluated_policy_fingerprint": fingerprint,
                "ignored": "ghp_should_never_be_rendered",
            }),
        })

    def test_missing_snapshot_and_read_only_defaults(self):
        self.timer = {"LoadState": "not-found"}
        self.service = {"LoadState": "not-found"}
        result = policy.show(".")
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["desired"]["status"], "absent")
        self.assertEqual(result["persisted_snapshot"]["status"], "absent")
        self.assertEqual(result["effective"]["status"], "unknown")
        self.assertEqual(result["shell_projection"]["fingerprint"], planner.policy_fingerprint(planner.load_policy()))
        self.assertFalse(result["scheduler"]["active"])
        self.assertFalse(result["scheduler"]["enabled"])
        self.assertFalse(Path(self.env["RUNNER_STATE_ROOT"]).exists())
        self.command_mock.assert_called_once_with("git", "remote", "get-url", "origin")

    def test_explicit_local_and_persisted_repo_isolation_without_github(self):
        self.write_snapshot(REPO, {"RUNNER_AUTOSCALE_LABEL_SCOPE": "linux"})
        self.write_snapshot(OTHER, {"RUNNER_AUTOSCALE_LABEL_SCOPE": "windows"})
        for requested, label in (("example/alpha", "linux"), (OTHER, "windows")):
            result = policy.show(requested)
            self.assertEqual(result["repository"]["origin"], "scheduler_env")
            self.assertEqual(result["persisted_snapshot"]["policy"]["label_scope"], [label])
            self.assertEqual(result["shell_projection"]["policy"]["label_scope"], [])
            self.assertEqual(result["drift"]["snapshot_vs_shell"], "different")
            self.assertEqual(result["effective"]["status"], "unknown")
        self.assertTrue(all(call.args[0] == "journalctl" for call in self.command_mock.call_args_list))

    def test_remote_metadata_only_for_unproven_explicit_repo(self):
        result = policy.show(OTHER)
        self.assertEqual(result["repository"], {"nameWithOwner": OTHER, "origin": "remote"})
        self.assertEqual(result["persisted_snapshot"]["status"], "absent")
        self.assertEqual([call.args[:2] for call in self.command_mock.call_args_list
                          if call.args[0] != "journalctl"], [("git", "remote"), ("gh", "repo")])

    def test_mismatched_identity_and_partial_legacy_snapshot(self):
        self.write_snapshot(REPO, contents=scheduler._policy_contents(OTHER, 60))
        result = policy.show(REPO)
        self.assertEqual(result["persisted_snapshot"]["diagnostic"], "SNAPSHOT_REPOSITORY_MISMATCH")
        self.assertIsNone(result["persisted_snapshot"]["fingerprint"])
        self.write_snapshot(REPO, contents="export RUNNER_AUTOSCALE_MAX_ACTIVE_LOCAL_RUNNERS=4\n")
        result = policy.show(REPO)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["persisted_snapshot"]["status"], "legacy")
        self.assertIsNone(result["persisted_snapshot"]["policy"])

    def test_invalid_snapshot_is_isolated_from_valid_shell_and_never_evaluated(self):
        path = self.write_snapshot(REPO)
        marker = self.root / "shell-executed"
        path.write_text(path.read_text() + f"touch {marker}\n")
        self.assertEqual(policy.show(REPO)["persisted_snapshot"]["status"], "invalid")
        self.assertFalse(marker.exists())
        self.write_snapshot(REPO)
        path.write_text(path.read_text().replace("RUNNER_AUTOSCALE_QUEUE_THRESHOLD_SECONDS=300",
                                                  "RUNNER_AUTOSCALE_QUEUE_THRESHOLD_SECONDS=invalid"))
        result = policy.show(REPO)
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["persisted_snapshot"]["status"], "invalid")
        self.assertEqual(result["shell_projection"]["status"], "valid")
        self.assertEqual(result["drift"]["snapshot_vs_shell"], "unknown")

    def test_snapshot_link_and_non_regular_files_are_inaccessible(self):
        path = self.write_snapshot(REPO)
        other = self.write_snapshot(OTHER)
        path.unlink()
        path.symlink_to(other)
        self.assertEqual(policy.show(REPO)["persisted_snapshot"]["status"], "unavailable")
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(policy.show(REPO)["persisted_snapshot"]["status"], "unavailable")

    def test_secret_like_labels_and_policy_values_are_omitted(self):
        secret = "OpaqueCredential123456"
        host_values = {
            "GH_TOKEN": secret,
            "RUNNER_AUTOSCALE_LOCAL_PROVISION_GROUP": secret,
        }
        with mock.patch.dict(os.environ, host_values):
            self.write_snapshot(REPO)
            result = policy.show(REPO)
        self.assertEqual(result["status"], "invalid")
        self.assertNotIn(secret, json.dumps(result))
        self.assertIsNone(result["shell_projection"]["fingerprint"])
        self.assertIsNone(result["persisted_snapshot"]["fingerprint"])

    def test_effective_fingerprint_requires_matching_runtime_evidence(self):
        self.write_snapshot(REPO, {"RUNNER_AUTOSCALE_LABEL_SCOPE": "linux"})
        persisted = policy.show(REPO)["persisted_snapshot"]
        self.timer.update(UnitFileState="enabled", ActiveState="active")
        self.service["InvocationID"] = INVOCATION
        self.journal = self.log_result(OTHER, persisted["fingerprint"])
        self.assertEqual(policy.show(REPO)["status"], "inconclusive")
        self.journal = self.log_result(REPO, persisted["fingerprint"], invocation="b" * 32)
        self.assertEqual(policy.show(REPO)["effective"]["status"], "unknown")
        self.journal = self.log_result(REPO, persisted["fingerprint"])
        result = policy.show(REPO)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["effective"]["status"], "observed")
        self.assertEqual(result["effective"]["policy"], persisted["policy"])
        self.assertEqual(result["drift"]["effective_vs_snapshot"], "match")
        self.assertEqual(result["scheduler"]["service_active_state"], "inactive")
        self.assertNotIn("ghp_", json.dumps(result))
        self.journal = self.log_result(REPO, "sha256:" + "b" * 64)
        result = policy.show(REPO)
        self.assertEqual(result["drift"]["effective_vs_snapshot"], "different")
        self.assertIsNone(result["effective"]["policy"])

    def test_idle_service_recovers_last_attestation_from_its_journal(self):
        self.write_snapshot(REPO)
        persisted = policy.show(REPO)["persisted_snapshot"]
        self.journal = "\n".join((
            self.log_result(REPO, persisted["fingerprint"]),
            self.log_result(OTHER, "sha256:" + "b" * 64, unit=scheduler.unit_identity(OTHER)["service"]),
        ))
        result = policy.show(REPO)
        self.assertIsNone(result["scheduler"]["service_invocation_id"])
        self.assertEqual(result["effective"]["invocation_id"], INVOCATION)
        self.assertEqual(result["effective"]["invocation_source"], "last_result_in_boot")
        self.assertEqual(result["effective"]["policy"], persisted["policy"])
        self.assertFalse(result["scheduler"]["active"])

        # A newer invocation known to the manager must never adopt the
        # previous invocation's fingerprint when the new evidence is pending.
        self.service.update(ActiveState="activating", InvocationID="c" * 32)
        result = policy.show(REPO)
        self.assertEqual(result["effective"]["status"], "unknown")

    def test_timer_interval_comes_from_systemd_even_with_invalid_shell(self):
        self.write_snapshot(REPO)
        self.timer["TimersMonotonic"] = (
            "{ OnActiveUSec=10s ; next_elapse=0 }\n"
            "{ OnUnitActiveUSec=1min 30s ; next_elapse=0 }"
        )
        with mock.patch.dict(os.environ, {"RUNNER_AUTOSCALE_INTERVAL_SECONDS": "broken"}):
            result = policy.show(REPO)
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["scheduler"]["timer_interval_seconds"], 90)
        self.assertEqual(result["drift"]["timer_interval_vs_snapshot"], "different")
        self.assertFalse(result["scheduler"]["active"])

    def test_enabled_but_inactive_and_unreachable_systemd(self):
        self.timer["UnitFileState"] = "enabled"
        result = policy.show(REPO)
        self.assertTrue(result["scheduler"]["enabled"])
        self.assertFalse(result["scheduler"]["active"])
        self.assertEqual(result["effective"]["status"], "unknown")
        with mock.patch.object(scheduler, "unit_properties", side_effect=scheduler.SchedulerError("SYSTEMD_USER_UNAVAILABLE")):
            result = policy.show(REPO)
        self.assertEqual(result["status"], "inconclusive")
        self.assertIsNone(result["scheduler"]["enabled"])
        self.assertIsNone(result["scheduler"]["active"])

    def test_cli_does_not_source_inspected_snapshot_or_override_shell(self):
        path = self.write_snapshot(REPO)
        marker = self.root / "shell-executed"
        path.write_text(path.read_text() + f"touch {marker}\n")
        bin_path = self.root / "bin"
        bin_path.mkdir()
        for name, code in {
            "git": f"printf '%s\\n' 'git@github.com:{REPO}.git'",
            "gh": "touch \"$RUNNER_STATE_ROOT/gh-called\"; exit 5",
            "systemctl": "printf '%s\\n' LoadState=not-found ActiveState=inactive UnitFileState= InvocationID=",
        }.items():
            command = bin_path / name
            command.write_text("#!/bin/bash\n" + code + "\n")
            command.chmod(0o700)
        env = {
            **self.env,
            "PATH": str(bin_path) + ":" + self.env["PATH"],
            "RUNNEROPS_AUTOSCALE_POLICY_FILE": str(path),
            "RUNNER_AUTOSCALE_LABEL_SCOPE": "linux",
        }
        result = subprocess.run([str(ROOT / "runnerctl"), "autoscale", "policy", "show", ".", "--json"],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["shell_projection"]["policy"]["label_scope"], ["linux"])
        self.assertEqual(output["persisted_snapshot"]["status"], "invalid")
        self.assertFalse(marker.exists())
        self.assertFalse((Path(self.env["RUNNER_STATE_ROOT"]) / "gh-called").exists())


if __name__ == "__main__":
    unittest.main()
