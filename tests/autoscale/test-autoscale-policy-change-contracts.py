#!/usr/bin/env python3
"""Public policy management and scheduler integration contracts."""

import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from runnerops import capacity
from runnerops.autoscale import planner, policy, policy_change, scheduler


REPO = "Example/Alpha"
OTHER = "Example/Beta"


class PolicyChangeContracts(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        self.file = self.root / "policy.json"
        self.state = self.root / "state"
        env = mock.patch.dict(os.environ, {
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "RUNNER_STATE_ROOT": str(self.state),
            "RUNNERCTL_EXECUTABLE": str(ROOT / "runnerctl"),
            "RUNNER_AUTOSCALE_LABEL_SCOPE": "wrong-shell-policy",
        })
        env.start()
        self.addCleanup(env.stop)
        self.timer = {"LoadState": "not-found"}
        self.service = {"LoadState": "not-found"}
        queries = mock.patch.object(scheduler, "unit_properties", side_effect=self.systemd)
        queries.start()
        self.addCleanup(queries.stop)
        metadata = mock.patch.object(capacity, "command", side_effect=self.command)
        metadata.start()
        self.addCleanup(metadata.stop)
        operations = mock.patch.object(scheduler, "_systemctl")
        self.operations = operations.start()
        self.addCleanup(operations.stop)

    def command(self, *args):
        if args[:3] == ("gh", "repo", "view"):
            return {REPO.lower(): REPO, OTHER.lower(): OTHER}[args[3].lower()]
        if args[0] == "journalctl":
            return ""
        self.fail(f"unexpected external query {args[:3]}")

    def systemd(self, name, *args):
        if name == scheduler.unit_identity(REPO)["timer"]:
            return self.timer
        if name == scheduler.unit_identity(REPO)["service"]:
            return self.service
        return {"LoadState": "not-found"}

    def request(self, values, repository=REPO):
        self.file.write_text(json.dumps({
            "schema_version": 1, "repository": repository, "policy": values,
        }), encoding="utf-8")

    def cli(self, operation, *, expected=None, repo=REPO.lower()):
        args = [operation, repo, "--file", str(self.file), "--json"]
        if expected is not None:
            args += ["--expect", expected]
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["runnerctl", *args]), redirect_stdout(output):
            code = policy.main()
        return code, json.loads(output.getvalue())

    def bind_units(self, enabled, *, interval=60):
        self.timer = {"LoadState": "loaded", "UnitFileState": "enabled" if enabled else "disabled",
                      "ActiveState": "active" if enabled else "inactive",
                      "TimersMonotonic": f"{{ OnUnitActiveUSec={interval}s ; next_elapse=1s }}"}
        self.service = {"LoadState": "loaded", "ActiveState": "inactive",
                        "Environment": shlex.join([
                            f"{policy.REPOSITORY_FIELD}={REPO}",
                            f"RUNNER_STATE_ROOT={self.state}",
                            "RUNNER_AUTOSCALE_ENABLED=true",
                            f"RUNNEROPS_AUTOSCALE_POLICY_FILE={scheduler.policy_path(REPO)}",
                        ])}

    def snapshot(self, repo, **values):
        path = scheduler.policy_path(repo)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        env = scheduler._policy_environment(repo, 60, values)
        path.write_text(scheduler._render_policy(env), encoding="utf-8")
        return path

    def test_default_plan_does_not_create_state_and_apply_creates_no_units(self):
        self.request({"label_scope": [" Linux ", "SELF-HOSTED", "Linux"]})
        code, result = self.cli("plan")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["repository"], REPO)
        self.assertEqual(result["current"]["policy"]["label_scope"], [])
        self.assertEqual(result["changes"], [{"field": "label_scope", "from": [],
                                             "to": ["Linux", "SELF-HOSTED"]}])
        self.assertFalse(self.state.exists())
        code, applied = self.cli("apply", expected=result["fingerprint"])
        self.assertEqual(code, 0, applied)
        self.assertTrue(applied["mutation"])
        self.assertFalse(scheduler.unit_directory().exists())
        self.assertEqual(policy.show(REPO)["desired"]["fingerprint"], result["proposed"]["fingerprint"])
        self.assertTrue(Path(applied["receipt"]).is_file())
        self.operations.assert_not_called()

    def test_live_scheduler_snapshot_isolated_and_retry_is_idempotent(self):
        path = self.snapshot(REPO, RUNNER_AUTOSCALE_LABEL_SCOPE="old-qualification",
                             RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_ENABLED="true",
                             RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_PROFILE="python",
                             RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_LABELS="self-hosted,linux,local-runner")
        unrelated = self.snapshot(OTHER, RUNNER_AUTOSCALE_LABEL_SCOPE="windows")
        other_contents = unrelated.read_bytes()
        self.bind_units(True)
        self.request({"label_scope": ["self-hosted", "linux", "local-runner"]})
        code, result = self.cli("plan")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["scheduler_reconciliation"], "next_tick")
        code, applied = self.cli("apply", expected=result["fingerprint"])
        self.assertEqual(code, 0, applied)
        self.assertEqual(applied["status"], "applied")
        self.assertTrue(applied["proposed"]["policy"]["local_ephemeral"]["enabled"])
        self.assertEqual(self.timer["UnitFileState"], "enabled")
        self.assertEqual(unrelated.read_bytes(), other_contents)
        self.assertEqual(policy.show(REPO)["desired"]["fingerprint"], result["proposed"]["fingerprint"])
        after = path.stat().st_ino
        code, replay = self.cli("apply", expected=result["fingerprint"])
        self.assertEqual(code, 0, replay)
        self.assertEqual(replay["status"], "keep")
        self.assertEqual(after, path.stat().st_ino)
        self.operations.assert_not_called()
        if os.geteuid() != 0:
            with mock.patch.dict(os.environ, {"RUNNER_AUTOSCALE_INTERVAL_SECONDS": "invalid"}):
                _, state = scheduler.enable(REPO)
            self.assertEqual(state["interval_seconds"], 60)
        self.assertEqual(after, path.stat().st_ino)

    def test_disabled_scheduler_remains_disabled_and_managed_plan_uses_policy(self):
        self.snapshot(REPO)
        self.bind_units(False)
        self.request({"max_active_local_runners": 2})
        code, result = self.cli("plan")
        self.assertEqual(code, 0, result)
        code, applied = self.cli("apply", expected=result["fingerprint"])
        self.assertEqual(code, 0, applied)
        self.assertFalse(applied["scheduler"]["enabled"])
        self.operations.assert_not_called()
        snapshot = {"repository": {"nameWithOwner": REPO}}
        output = io.StringIO()
        with mock.patch.object(capacity, "snapshot", return_value=snapshot), \
             mock.patch.object(planner, "load_audit_evidence"), \
             mock.patch.object(planner, "collect_host_facts"), \
             mock.patch.object(planner, "plan", return_value={"decision": "WAIT"}) as decide, \
             mock.patch.object(sys, "argv", ["runnerctl", REPO, "--policy-source", "managed", "--json"]), \
             redirect_stdout(output):
            self.assertEqual(planner.main(), 0)
        self.assertEqual(decide.call_args.args[1]["max_active_local_runners"], 2)
        self.assertEqual(decide.call_args.args[1]["label_scope"], [])

    def test_invalid_requests_are_closed(self):
        self.request({"burst_enabled": True})
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "BURST_EXECUTION_UNSUPPORTED")
        self.request({"local_provision": {"enabled": True}})
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "INVALID_POLICY")
        self.request({"local_ephemeral": {"enabled": True}})
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "INVALID_POLICY")
        self.request({"max_active_local_runners": True})
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "INVALID_POLICY_FIELD_VALUE")
        self.request({"label_scope": ["ghp_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"]})
        code, diagnosis = self.cli("plan")
        self.assertEqual(code, 2)
        self.assertNotIn("ghp_", json.dumps(diagnosis))
        self.request({"label_scope": ["linux"]}, OTHER)
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "INVALID_POLICY_REQUEST")
        self.assertFalse(self.state.exists())

    def test_stale_round_trip_and_scheduler_binding(self):
        snapshot = self.snapshot(REPO)
        self.bind_units(True)
        self.request({"queue_threshold_seconds": 44})
        code, result = self.cli("plan")
        self.assertEqual(code, 0, result)
        self.request({"queue_threshold_seconds": 45})
        self.assertEqual(self.cli("apply", expected=result["fingerprint"])[1]["diagnostic"],
                         "POLICY_PLAN_STALE")
        self.assertNotIn("QUEUE_THRESHOLD_SECONDS=45", snapshot.read_text())
        self.bind_units(True, interval=30)
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "SCHEDULER_INTERVAL_MISMATCH")
        self.bind_units(True)
        self.service["Environment"] = "RUNNEROPS_AUTOSCALE_POLICY_FILE=/tmp/another-policy.env"
        self.assertEqual(self.cli("plan")[1]["diagnostic"], "SCHEDULER_POLICY_BINDING_UNKNOWN")
        self.operations.assert_not_called()

    def test_active_tick_keeps_loaded_snapshot_and_recovery_observes_atomic_publish(self):
        path = self.snapshot(REPO, RUNNER_AUTOSCALE_QUEUE_THRESHOLD_SECONDS="30")
        self.bind_units(True)
        self.request({"queue_threshold_seconds": 90})
        code, plan = self.cli("plan")
        self.assertEqual(code, 0, plan)
        # An already-open reader keeps the previous inode; later ticks open the
        # new complete snapshot. A lost confirmation leaves a replayable receipt.
        atomic = policy_change.write_atomic

        def publish_then_lose_confirmation(descriptor, name, content):
            atomic(descriptor, name, content)
            if name == path.name:
                raise OSError("confirmation lost")

        with path.open() as in_flight:
            with mock.patch.object(policy_change, "write_atomic",
                                   side_effect=publish_then_lose_confirmation):
                code, uncertain = self.cli("apply", expected=plan["fingerprint"])
            self.assertEqual(code, 3, uncertain)
            self.assertEqual(uncertain["diagnostic"], "POLICY_APPLY_OUTCOME_INCONCLUSIVE")
            self.assertIn("QUEUE_THRESHOLD_SECONDS=30", in_flight.read())
        self.assertTrue(Path(uncertain["receipt"]).is_file())
        later_tick = subprocess.run(
            ["bash", "-c", 'source "$1"; printf "%s" "$RUNNER_AUTOSCALE_QUEUE_THRESHOLD_SECONDS"',
             "tick", str(path)], check=True, capture_output=True, text=True,
        )
        self.assertEqual(later_tick.stdout, "90")
        code, replay = self.cli("apply", expected=plan["fingerprint"])
        self.assertEqual(code, 0, replay)
        self.assertEqual(replay["status"], "keep")
        self.operations.assert_not_called()

    def test_lock_and_interruption_before_snapshot_publication(self):
        path = self.snapshot(REPO)
        old = path.read_bytes()
        self.request({"queue_threshold_seconds": 500})
        code, result = self.cli("plan")
        self.assertEqual(code, 0, result)
        with policy_change.policy_lock(path):
            self.assertEqual(self.cli("apply", expected=result["fingerprint"])[1]["diagnostic"],
                             "POLICY_BUSY")
        atomic = policy_change.write_atomic

        def interrupt(descriptor, name, content):
            if name == path.name:
                raise OSError("interrupted")
            return atomic(descriptor, name, content)

        with mock.patch.object(policy_change, "write_atomic", side_effect=interrupt):
            code, result_after = self.cli("apply", expected=result["fingerprint"])
        self.assertEqual(code, 3, result_after)
        self.assertEqual(result_after["status"], "inconclusive")
        self.assertIsNone(result_after["mutation"])
        self.assertEqual(path.read_bytes(), old)
        self.assertTrue(Path(result_after["receipt"]).is_file())
        self.assertEqual(self.cli("apply", expected=result["fingerprint"])[1]["status"], "applied")


if __name__ == "__main__":
    unittest.main()
