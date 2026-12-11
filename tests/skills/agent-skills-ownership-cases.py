"""Managed distribution integration and fault injection in temporary destinations."""

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

PLATFORM = Path(__file__).resolve().parents[2]
SETUP = PLATFORM / "scripts/setup"
SKILL = "runnerops-manage-runners"
OTHER_SKILL = "runnerops-ci-performance"
OPERATOR = "runnerops-operator"
STATE = ".runnerops-distribution"


class ManagedDistribution(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "isolated user"
        self.home.mkdir()
        self.config = self.home / ".codex"
        self.target = self.config / "skills" / SKILL
        self.entry = self.target / "SKILL.md"
        self.state = self.config / STATE
        self.platform = self.root / "release"
        for relative in ("skills", "agents", "scripts/setup"):
            shutil.copytree(PLATFORM / relative, self.platform / relative)
        for relative in ("scripts/runner/lifecycle.sh", "scripts/runner/services.sh", "runnerctl"):
            target = self.platform / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(PLATFORM / relative, target)
        self.source = self.platform / "skills" / SKILL / "SKILL.md"
        self.env = dict(os.environ, HOME=str(self.home), ACTIONS_RUNNERS_HOME=str(self.platform))
        self.env.pop("CODEX_HOME", None)
        self.installer = self.platform / "scripts/setup/install-agent-skills.sh"
        self.runtime = self.root / "runtime.env"
        self.runtime.write_text("exit 72\n")
        self.env["ACTIONS_RUNNERS_ENV"] = str(self.runtime)

    def command(self, *args, code=0, installer=False, env=None):
        prefix = [self.installer] if installer else [self.platform / "runnerctl", "skills"]
        result = subprocess.run([*prefix, *args], env=self.env if env is None else env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        return result

    def plan(self, *args, skill=SKILL, tool="codex", code=0):
        selection = ["--skill", skill] if skill else []
        return json.loads(self.command("plan", tool, *selection, *args, "--json", code=code).stdout)

    def install(self, *args, code=0):
        return self.command("install", "codex", "--skill", SKILL, *args, code=code)

    def adopt(self, destination, *, token=None, code=0, skill=SKILL):
        token = token or self.plan(skill=skill, code=3)["fingerprint"]
        return self.command("adopt", "codex", "--skill", skill, "--destination", str(destination),
                            "--expect", token, code=code)

    def registry(self):
        return json.loads((self.state / "ownership.json").read_bytes())

    def upgrade(self):
        with self.source.open("ab") as stream:
            stream.write(b"\nNew release\n")

    def fail_at(self, python, *, code=3, operation="install"):
        # Import and patch only inside the test process. The production CLI has
        # no fault-injection environment variable or alternate write path.
        script = """
import importlib.util
import os
import signal
import sys
from pathlib import Path

entry = Path(sys.argv[1])
sys.path.insert(0, str(entry.parent))
spec = importlib.util.spec_from_file_location("distribution_under_test", entry)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
operation, fault = sys.argv[2:]
sys.argv = [str(entry), "--tool", "codex", "--skill", "runnerops-manage-runners"]
if operation == "remove":
    sys.argv += ["--remove", "--expect", os.environ["REMOVE_EXPECT"]]
try:
    exec(fault)
    sys.exit(module.main())
except (module.Conflict, OSError) as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(3)
"""
        env = self.env
        if operation == "remove":
            env = dict(self.env, REMOVE_EXPECT=self.plan("--remove")["fingerprint"])
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, self.installer.with_name("agent-skills-distribution.py"),
             operation, python],
            env=env, text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return result

    def test_clean_selective_and_idempotent(self):
        unset = self.plan()
        self.assertEqual(unset["artifacts"][0]["action"], "ADD")
        self.assertIn("ADD", self.install("--dry-run").stdout)
        self.assertFalse(self.config.exists())
        self.install("--expect", unset["fingerprint"])
        fresh = self.plan()
        self.assertEqual(fresh["artifacts"][0]["action"], "KEEP")
        inode = self.entry.stat().st_ino
        state_inode = (self.state / "ownership.json").stat().st_ino
        self.install()
        self.assertEqual(self.plan(), fresh)
        self.assertEqual(self.entry.stat().st_ino, inode)
        self.assertEqual((self.state / "ownership.json").stat().st_ino, state_inode)
        record = self.registry()["records"][f"skills/{SKILL}"]
        self.assertEqual(record["provider"], "codex")
        self.assertEqual(record["scope"], "user")
        self.assertEqual(record["destination"], str(self.target))
        self.assertEqual(record["installed"]["fingerprint"], fresh["artifacts"][0]["installed_fingerprint"])
        self.assertEqual(record["platform_version"], unset["platform_version"])
        self.assertEqual(record["platform_revision"], unset["platform_revision"])
        self.assertEqual([child.name for child in self.target.parent.iterdir()], [SKILL])

    def test_project_and_all_are_explicit(self):
        project = self.root / "working project"
        project.mkdir()
        self.command("install", "copilot", "--scope", "project", "--project-dir", str(project))
        state = project / ".github" / STATE / "ownership.json"
        data = json.loads(state.read_text())
        skill_count = len(self.command("list").stdout.splitlines())
        self.assertEqual(len(data["records"]), skill_count + 1)
        self.assertEqual(data["scope"], "project")
        self.assertTrue((project / ".github/agents/runnerops-operator.agent.md").is_file())
        self.command("install", "all")
        self.assertFalse((self.home / ".agents").exists())
        self.command("install", "agents", "--skill", SKILL)
        self.assertTrue((self.home / ".agents/skills" / SKILL / "SKILL.md").is_file())

    def test_managed_update_and_unrelated_content(self):
        self.install()
        old = self.entry.read_bytes()
        self.upgrade()
        config = self.config / "config.toml"
        config.write_bytes(b"external configuration\n")
        other = self.target.parent / "runnerops-local"
        other.mkdir()
        (other / "SKILL.md").write_bytes(b"external skill\n")
        plan = self.plan()
        self.assertEqual(plan["artifacts"][0]["action"], "UPDATE")
        self.install("--expect", plan["fingerprint"])
        self.assertEqual(self.entry.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.plan()["artifacts"][0]["action"], "KEEP")
        self.assertEqual(config.read_bytes(), b"external configuration\n")
        self.assertEqual((other / "SKILL.md").read_bytes(), b"external skill\n")
        backups = list(self.state.glob(f"txn-*/payload/SKILL.md"))
        self.assertEqual([file.read_bytes() for file in backups], [old])
        receipt = json.loads((backups[0].parents[1] / "receipt.json").read_text())
        self.assertEqual(receipt["previous_record"]["installed"], plan["artifacts"][0]["installed_observation"])

    def test_modified_managed_content_blocks_every_writer(self):
        self.install()
        record = self.registry()
        self.entry.write_bytes(b"edited")
        self.assertIn("MANAGED_CONTENT_CHANGED", self.plan(code=3)["artifacts"][0]["diagnostics"])
        self.install(code=3)
        self.command("--tool", "codex", "--skill", SKILL, installer=True, code=3)
        token = self.plan("--remove", code=3)["fingerprint"]
        self.command("remove", "codex", "--skill", SKILL, "--expect", token, code=3)
        self.assertEqual(self.entry.read_bytes(), b"edited")
        self.assertEqual(self.registry(), record)

    def test_explicit_adoption_and_migration_preserve_bytes(self):
        legacy = self.target.parent / "manage-local-github-runners"
        legacy.mkdir(parents=True)
        content = b"local legacy edits\n"
        marker = legacy / "notes.txt"
        marker.write_bytes(content)
        first = self.plan(code=3)
        self.install(code=3)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.state.exists())
        self.adopt(legacy, token=first["fingerprint"])
        self.assertEqual(marker.read_bytes(), content)
        record = self.registry()["records"]["skills/manage-local-github-runners"]
        self.assertIsNone(record["platform_version"])
        self.assertIsNone(record["platform_revision"])
        migration = self.plan()
        self.assertEqual([row["action"] for row in migration["artifacts"]], ["ADD", "REMOVE"])
        self.install("--expect", migration["fingerprint"])
        self.assertFalse(legacy.exists())
        self.assertEqual([path.read_bytes() for path in self.state.glob("txn-*/payload/notes.txt")], [content])

    def test_equal_content_needs_adoption_and_stale_adoption_blocks(self):
        shutil.copytree(self.source.parent, self.target)
        observed = self.plan(code=3)
        row = observed["artifacts"][0]
        self.assertEqual((row["content_status"], row["ownership"]), ("MATCH", "UNKNOWN"))
        self.adopt(self.target.parent / "other", token=observed["fingerprint"], code=3)
        self.entry.write_bytes(b"local edits")
        self.adopt(self.target, token=observed["fingerprint"], code=3)
        self.assertFalse(self.state.exists())
        self.adopt(self.target)
        self.assertEqual(self.entry.read_bytes(), b"local edits")
        self.assertEqual(self.plan()["artifacts"][0]["action"], "UPDATE")

    def test_stale_plan_and_parent_replacement(self):
        self.target.parent.mkdir(parents=True)
        first = self.plan()
        self.target.parent.rename(self.config / "former-skills")
        self.target.parent.mkdir()
        result = self.install("--expect", first["fingerprint"], code=3)
        self.assertIn("STALE_PLAN", result.stderr)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.state.exists())

    def test_concurrent_installers_cannot_both_commit_same_approval(self):
        plan = self.plan()
        args = [self.platform / "runnerctl", "skills", "install", "codex", "--skill", SKILL,
                "--expect", plan["fingerprint"]]
        children = [subprocess.Popen(args, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    for _ in range(2)]
        outputs = [child.communicate(timeout=10) for child in children]
        self.assertEqual(sorted(child.returncode for child in children), [0, 3], outputs)
        self.assertEqual(self.plan()["artifacts"][0]["action"], "KEEP")
        self.assertIsNone(self.registry()["pending"])

    def test_symlinks_hardlinks_and_state_redirection(self):
        third_party = self.root / "third-party"
        third_party.mkdir()
        retained = third_party / "original.md"
        retained.write_bytes(b"third-party content")
        self.config.symlink_to(third_party, target_is_directory=True)
        self.install(code=3)
        self.config.unlink()
        self.target.mkdir(parents=True)
        self.entry.symlink_to(retained)
        self.install(code=3)
        self.entry.unlink()
        os.link(retained, self.entry)
        self.install(code=3)
        self.entry.unlink()
        self.target.rmdir()
        self.state.symlink_to(third_party, target_is_directory=True)
        self.install(code=3)
        self.assertEqual(list(third_party.iterdir()), [retained])
        self.assertEqual(retained.read_bytes(), b"third-party content")

    def test_concurrent_collision_does_not_replace_external_destination(self):
        result = self.fail_at(
            "original = module.fs.atomic_move\n"
            "def collide(src, name, dst, leaf, flags):\n"
            "    os.mkdir(leaf, dir_fd=dst)\n"
            "    fd = os.open(leaf, module.fs.DIR_FLAGS, dir_fd=dst)\n"
            "    module.fs.write_bytes(fd, 'external.txt', b'external', 0o600)\n"
            "    os.close(fd)\n"
            "    original(src, name, dst, leaf, flags)\n"
            "module.fs.atomic_move = collide"
        )
        self.assertIn("File exists", result.stderr)
        self.assertEqual((self.target / "external.txt").read_bytes(), b"external")
        self.assertIsNone(self.registry()["pending"])
        self.assertEqual(self.registry()["records"], {})

    def test_failure_after_exchange_rolls_back_and_can_retry(self):
        self.install()
        original = self.entry.read_bytes()
        before = self.registry()
        self.upgrade()
        result = self.fail_at(
            "original_save = module.fs.save_registry\n"
            "def fail(fd, previous, state):\n"
            "    if previous and previous['pending'] and state['records'] != previous['records']:\n"
            "        raise OSError('injected commit failure')\n"
            "    original_save(fd, previous, state)\n"
            "module.fs.save_registry = fail"
        )
        self.assertIn("injected commit failure", result.stderr)
        self.assertEqual(self.registry(), before)
        self.assertEqual(self.entry.read_bytes(), original)
        self.install()
        self.assertEqual(self.entry.read_bytes(), self.source.read_bytes())

    def test_process_death_after_add_leaves_no_unowned_artifact(self):
        self.fail_at(
            "rename = module.fs.atomic_move\n"
            "def crash(*args):\n"
            "    rename(*args)\n"
            "    os.kill(os.getpid(), signal.SIGKILL)\n"
            "module.fs.atomic_move = crash",
            code=-signal.SIGKILL,
        )
        self.assertTrue(self.entry.exists())
        self.command("recover", "codex")
        self.assertEqual(self.registry()["records"], {})
        self.assertFalse(self.target.exists())
        self.install()

    def test_parent_redirect_after_journal_keeps_old_and_unrelated_content(self):
        self.install()
        self.upgrade()
        older = self.entry.read_bytes()
        outside = self.root / "unrelated"
        outside.mkdir()
        third_party = outside / "SKILL.md"
        third_party.write_bytes(b"third-party content")
        paths = self.target.parent
        previous = paths.with_name("former-skills")
        result = self.fail_at(
            "save = module.fs.save_registry\n"
            "def redirect(fd, previous_state, state):\n"
            "    save(fd, previous_state, state)\n"
            "    if state['pending']:\n"
            f"        Path({str(paths)!r}).rename({str(previous)!r})\n"
            f"        Path({str(paths)!r}).symlink_to({str(outside)!r}, target_is_directory=True)\n"
            "module.fs.save_registry = redirect"
        )
        self.assertIn("RECOVERY_REQUIRED", result.stderr)
        self.assertEqual((previous / SKILL / "SKILL.md").read_bytes(), older)
        self.assertEqual(third_party.read_bytes(), b"third-party content")
        self.command("recover", "codex", code=3)
        paths.unlink()
        previous.rename(paths)
        self.command("recover", "codex")
        self.assertEqual(self.entry.read_bytes(), older)

    def test_process_death_after_update_recovers_original(self):
        self.install()
        original = self.entry.read_bytes()
        self.upgrade()
        self.fail_at(
            "rename = module.fs.atomic_move\n"
            "def crash(*args):\n"
            "    rename(*args)\n"
            "    os.kill(os.getpid(), signal.SIGKILL)\n"
            "module.fs.atomic_move = crash",
            code=-signal.SIGKILL,
        )
        self.assertEqual(self.entry.read_bytes(), self.source.read_bytes())
        self.assertIsNotNone(self.registry()["pending"])
        self.assertIn("RECOVERY_REQUIRED", self.plan(code=3)["artifacts"][0]["diagnostics"])
        self.install(code=3)
        self.command("recover", "codex")
        self.command("recover", "codex")
        self.assertEqual(self.entry.read_bytes(), original)
        self.assertIsNone(self.registry()["pending"])

    def test_process_death_during_remove_and_safe_remove(self):
        self.install()
        original = self.entry.read_bytes()
        self.fail_at(
            "rename = module.fs.atomic_move\n"
            "def crash(*args):\n"
            "    rename(*args)\n"
            "    os.kill(os.getpid(), signal.SIGKILL)\n"
            "module.fs.atomic_move = crash",
            code=-signal.SIGKILL, operation="remove",
        )
        self.assertFalse(self.target.exists())
        self.command("recover", "codex")
        self.assertEqual(self.entry.read_bytes(), original)
        plan = self.plan("--remove")
        self.assertEqual(plan["artifacts"][0]["action"], "REMOVE")
        self.command("remove", "codex", "--skill", SKILL, "--expect", plan["fingerprint"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.registry()["records"], {})
        self.assertIn(original, [path.read_bytes() for path in self.state.glob("txn-*/payload/SKILL.md")])

    def test_recovery_ambiguous_data_preserves_both_copies(self):
        self.install()
        original = self.entry.read_bytes()
        self.upgrade()
        self.fail_at(
            "rename = module.fs.atomic_move\n"
            "def crash(*args):\n"
            "    rename(*args)\n"
            "    os.kill(os.getpid(), signal.SIGKILL)\n"
            "module.fs.atomic_move = crash",
            code=-signal.SIGKILL,
        )
        self.entry.write_bytes(b"new local edits")
        failed = self.command("recover", "codex", code=3)
        self.assertIn("RECOVERY_CONTENT_CHANGED", failed.stderr)
        self.assertIsNotNone(self.registry()["pending"])
        self.assertEqual(self.entry.read_bytes(), b"new local edits")
        self.assertIn(original, [path.read_bytes() for path in self.state.glob("txn-*/payload/SKILL.md")])

    def test_corrupt_state_and_obsolete_artifact(self):
        self.command("install", "codex")
        shutil.rmtree(self.platform / "skills" / OTHER_SKILL)
        self.install()
        obsolete = self.config / "skills" / OTHER_SKILL
        self.assertTrue(obsolete.exists())
        full = self.plan(skill=None)
        self.assertEqual([row["name"] for row in full["artifacts"] if row["action"] == "REMOVE"], [OTHER_SKILL])
        self.command("install", "codex", "--expect", full["fingerprint"])
        self.assertFalse(obsolete.exists())
        registry = self.state / "ownership.json"
        registry.write_text("null")
        self.install(code=3)
        self.assertEqual(registry.read_text(), "null")
        registry.unlink()
        self.install(code=3)
        self.assertFalse(registry.exists())

    def test_legacy_operator_projection_and_custom_codex_home_conflict(self):
        legacy = self.config / "agents" / OPERATOR
        legacy.mkdir(parents=True)
        marker = legacy / "AGENT.md"
        marker.write_bytes(b"operator local edits")
        self.command("--tool", "codex", "--skill", OPERATOR, installer=True, code=3)
        self.assertEqual(marker.read_bytes(), b"operator local edits")
        self.adopt(legacy, skill=OPERATOR)
        self.command("install", "codex", "--skill", OPERATOR)
        self.assertFalse(legacy.exists())
        self.assertEqual([path.read_bytes() for path in self.state.glob("txn-*/payload/AGENT.md")],
                         [b"operator local edits"])
        alternate = self.root / "custom-codex"
        self.command("install", "codex", "--skill", OPERATOR, code=3,
                     env=dict(self.env, CODEX_HOME=str(alternate)))
        self.assertFalse(alternate.exists())

    def test_new_wrapper_rejects_legacy_platform_install(self):
        self.installer.with_name("agent_skills_ownership.py").unlink()
        self.installer.write_text(f"#!/bin/bash\ntouch '{self.home / 'unsafe'}'\n")
        self.command("install", "codex", code=1)
        self.assertFalse((self.home / "unsafe").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
