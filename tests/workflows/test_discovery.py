import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from runnerops.workflows.discovery import discover, digest


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / ".github" / "workflows"
        self.directory.mkdir(parents=True)

    def write(self, text, name="ci.yml"):
        p = self.directory / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_static_hosted_and_self_hosted(self):
        self.write("""name: Sample
on:
  push:
  workflow_dispatch:
jobs:
  build:
    runs-on: ubuntu-latest
  run:
    needs: [build]
    runs-on: [self-hosted, Linux, local-runner]
""")
        actual = discover(self.root)
        self.assertEqual(actual["status"], "complete")
        w = actual["workflows"][0]
        self.assertEqual(w["triggers"], ["push", "workflow_dispatch"])
        self.assertEqual(w["jobs"][0]["runner_kind"], "hosted")
        self.assertEqual(w["jobs"][1]["runner_kind"], "self-hosted")
        self.assertEqual(w["jobs"][1]["needs"], ["build"])
        self.assertEqual(w["jobs"][1]["line"], 10)
        self.assertEqual(actual["fingerprint"], discover(self.root)["fingerprint"])

    def test_quoted_job_and_workflow_keys_count_with_valid_indentation(self):
        workflow = self.write("""'on': [push, workflow_dispatch]
"jobs":
    first:
      "runs-on": "ubuntu-latest"
    "second":
      'needs': first
      runs-on:
        - self-hosted
        - gpu
""")
        before = workflow.read_bytes()
        value = discover(self.root)
        self.assertEqual(value["status"], "complete")
        jobs = value["workflows"][0]["jobs"]
        self.assertEqual([job["id"] for job in jobs], ["first", "second"])
        self.assertEqual(jobs[1]["needs"], ["first"])
        self.assertEqual(jobs[1]["labels"], ["self-hosted", "gpu"])
        self.assertEqual(workflow.read_bytes(), before)

    def test_incomplete_yaml_never_certifies_subset_of_jobs(self):
        for tail, diagnostic in (
            ('  "first": {runs-on: windows-latest}\n', "DUPLICATE_YAML_KEY"),
            ("  second: [unclosed\n", "INVALID_OR_UNSUPPORTED_YAML"),
            ("  second: []\n", "UNSUPPORTED_JOB_DEFINITION"),
            ("  second: {runs-on: !unsupported ubuntu-latest}\n", "UNSUPPORTED_YAML_NODE"),
            ("  second: {<<: {runs-on: ubuntu-latest}}\n", "UNSUPPORTED_YAML_KEY"),
            ("  second: &second {runs-on: ubuntu-latest}\n  third: *second\n", "UNSUPPORTED_YAML_ALIAS"),
            ("---\nignored: document\n", "INVALID_OR_UNSUPPORTED_YAML"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.write("on: push\njobs:\n  first: {runs-on: ubuntu-latest}\n" + tail)
                result = discover(self.root)
                self.assertEqual(result["status"], "inconclusive")
                self.assertIn(diagnostic, [entry["code"] for entry in result["diagnostics"]])

    def test_unknown_routes_retain_jobs_and_static_evidence(self):
        self.write("""on: workflow_dispatch
jobs:
  matrix:
    strategy: {matrix: {os: [linux, windows]}}
    runs-on: ubuntu-latest
  reusable:
    uses: example/ci/.github/workflows/build.yml@main
  group:
    runs-on: {group: specialized, labels: [gpu, linux]}
  custom:
    runs-on: ubuntu-custom-image
""")
        result = discover(self.root)
        jobs = {job["id"]: job for job in result["workflows"][0]["jobs"]}
        self.assertEqual(set(jobs), {"matrix", "reusable", "group", "custom"})
        self.assertEqual(jobs["reusable"]["uses"], "example/ci/.github/workflows/build.yml@main")
        self.assertEqual(jobs["group"]["labels"], ["gpu", "linux"])
        self.assertEqual(jobs["group"]["group"], "specialized")
        self.assertEqual(jobs["custom"]["runner_kind"], "unknown")
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual({d["job"] for d in result["diagnostics"]}, set(jobs))

    def test_unsupported_trigger_shape_prevents_complete(self):
        for trigger in ("false", "{push: [invalid]}", "[push, 17]"):
            with self.subTest(trigger=trigger):
                self.write(f"on: {trigger}\njobs: {{test: {{runs-on: ubuntu-latest}}}}\n")
                value = discover(self.root)
                self.assertEqual(value["status"], "inconclusive")
                self.assertEqual(value["diagnostics"][0]["code"], "TRIGGERS_UNKNOWN")

    def test_parser_unavailable_returns_inconclusive(self):
        self.write("on: push\njobs: {test: {runs-on: ubuntu-latest}}\n")
        with patch.dict(sys.modules, {"yaml": None}):
            value = discover(self.root)
        self.assertEqual(value["status"], "inconclusive")
        self.assertEqual(value["diagnostics"][0]["code"], "YAML_PARSER_UNAVAILABLE")

    def test_untrusted_event_on_self_hosted_is_inconclusive(self):
        self.write("on: [pull_request]\njobs:\n  ci:\n    runs-on: [self-hosted, linux]\n")
        value = discover(self.root)
        self.assertEqual(value["status"], "inconclusive")
        self.assertIn("UNTRUSTED_EVENT_SELF_HOSTED",
                      [d["code"] for d in value["diagnostics"]])

    def test_dynamic_runner_stays_unknown(self):
        dynamic = "on: push\njobs:\n  test:\n    runs-on: " + "$" + "{{ matrix.runner }}\n"
        self.write(dynamic)
        actual = discover(self.root)
        self.assertEqual(actual["status"], "inconclusive")
        self.assertEqual(actual["workflows"][0]["jobs"][0]["runner_kind"], "unknown")
        self.assertIn("DYNAMIC_OR_UNSUPPORTED_RUNS_ON",
                      [d["code"] for d in actual["diagnostics"]])

    def test_bounded_symlinks_not_followed(self):
        outside = self.root / "outside"
        outside.write_text("on: push", encoding="utf-8")
        (self.directory / "linked.yml").symlink_to(outside)
        value = discover(self.root)
        self.assertEqual(value["status"], "inconclusive")
        self.assertIsNone(value["workflows"][0]["sha256"])

    def test_missing_and_too_many(self):
        self.assertEqual(discover(self.root)["status"], "inconclusive")
        self.assertEqual(digest(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")

    def test_single_file_and_fingerprint_change(self):
        p = self.write("on: push\njobs:\n  ci:\n    runs-on: ubuntu-latest\n")
        self.assertEqual(discover(p)["status"], "complete")
        fingerprint = discover(self.root)["fingerprint"]
        p.write_text(p.read_text() + "# another comment\n", encoding="utf-8")
        self.assertNotEqual(fingerprint, discover(self.root)["fingerprint"])


if __name__ == "__main__":
    unittest.main()
