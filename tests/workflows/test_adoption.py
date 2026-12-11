import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from runnerops.workflows.adoption import apply, plan


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / ".github" / "workflows"
        self.directory.mkdir(parents=True)

    def write(self, event="push", runson="ubuntu-latest"):
        self.workflow = self.directory / "ci.yml"
        self.workflow.write_text(
            "name: Test\non: " + event + "\n"
            "jobs:\n  build:\n    runs-on: " + runson + "\n"
            "    steps:\n      - run: echo stable\n", encoding="utf-8")
        return self.workflow

    def test_plan_no_mutation(self):
        p = self.write()
        before = p.read_bytes()
        result = plan(self.root, "local-first")
        self.assertEqual(result["status"], "ready")
        self.assertFalse(result["mutation"])
        self.assertEqual(len(result["changes"]), 1)
        self.assertEqual(p.read_bytes(), before)

    def test_fresh_confirmed_apply_is_suspended_at_public_cli(self):
        paths = [self.write(), self.directory / "another.yml"]
        paths[1].write_bytes(paths[0].read_bytes())
        intended = plan(self.root, "local-first")
        self.assertEqual(intended["status"], "ready")
        before = {path.name: path.read_bytes() for path in paths}
        env = dict(os.environ, ACTIONS_RUNNERS_HOME=str(ROOT),
                   XDG_CONFIG_HOME=str(self.root / "config"))
        proc = subprocess.run(
            [str(ROOT / "runnerctl"), "workflow", "adopt", str(self.root), "--profile",
             "local-first", "--apply", "--expect-fingerprint", intended["fingerprint"], "--yes", "--json"],
            env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["reason"], "ADOPTION_APPLY_SUSPENDED")
        self.assertEqual({p.name: p.read_bytes() for p in self.directory.iterdir()}, before)
        self.assertFalse((self.root / "config").exists())
        with self.assertRaisesRegex(ValueError, "ADOPTION_APPLY_SUSPENDED"):
            apply(self.root, "local-first", intended["fingerprint"], confirmed=True)

    def test_fingerprint_binds_profile_and_selection(self):
        self.write()
        plan_local = plan(self.root, "local-first")
        plan_hosted = plan(self.root, "hosted")
        self.assertNotEqual(plan_local["fingerprint"], plan_hosted["fingerprint"])
        self.assertEqual(plan_local["source_fingerprint"], plan_hosted["source_fingerprint"])
        self.workflow.write_text(self.workflow.read_text() + "\n# changed after planning\n")
        updated = plan(self.root, "local-first")
        self.assertNotEqual(plan_local["fingerprint"], updated["fingerprint"])

    def test_untrusted_pr_cannot_route_local(self):
        p = self.write(event="pull_request")
        result = plan(self.root, "local-first")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["blocked"][0]["code"], "UNTRUSTED_OR_UNSUPPORTED_TRIGGERS")
        self.assertIn("runs-on: ubuntu-latest", p.read_text())

    def test_hosted_migration(self):
        p = self.write(runson="[self-hosted, Linux, X64, local-runner]")
        result = plan(self.root, "hosted")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["changes"][0]["to"], "ubuntu-latest")
        self.assertIn("runs-on: [self-hosted, Linux, X64, local-runner]", p.read_text())

    def test_hybrid_routes_exact_job_only(self):
        p = self.directory / "ci.yml"
        p.write_text("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n  deploy:\n    runs-on: ubuntu-latest\n", encoding="utf-8")
        intent = plan(self.root, "hybrid", targets=["ci.yml:build"])
        self.assertEqual([c["job"] for c in intent["changes"]], ["build"])
        self.assertIn("  deploy:\n    runs-on: ubuntu-latest", p.read_text())

    def test_hybrid_requires_target_and_unknown_target_blocks(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "HYBRID_REQUIRES"):
            plan(self.root, "hybrid")
        self.assertEqual(plan(self.root, "hybrid", targets=["ci.yml:missing"])["status"], "blocked")

    def test_targeted_plan_preserves_inconclusive_discovery(self):
        p = self.directory / "ci.yml"
        dynamic = "$" + "{{ matrix.os }}"
        p.write_text("on: push\njobs:\n  safe:\n    runs-on: ubuntu-latest\n  unknown:\n    runs-on: " + dynamic + "\n", encoding="utf-8")
        intended = plan(self.root, "hybrid", targets=["ci.yml:safe"])
        self.assertEqual(intended["status"], "blocked")
        self.assertEqual(intended["audit_status"], "inconclusive")
        self.assertIn("AUDIT_INCONCLUSIVE", {d["code"] for d in intended["blocked"]})
        self.assertEqual(intended["changes"], [])

    def test_dynamic_no_mutation(self):
        p = self.write(runson="$" + "{{ matrix.os }}")
        result = plan(self.root, "local-first")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["changes"], [])
        self.assertIn("matrix.os", p.read_text())

    def test_empty_discovery_cannot_be_ready(self):
        result = plan(self.root, "hosted")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["audit_diagnostics"][0]["code"], "NO_WORKFLOWS")
        self.assertEqual(result["changes"], [])


if __name__ == "__main__":
    unittest.main()

