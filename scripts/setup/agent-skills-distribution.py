"""Plan and reconcile RunnerOps skills and provider projections."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import agent_skills_ownership as fs
from agent_skills_ownership import Conflict

PLATFORM = Path(__file__).resolve().parents[2]
PROVIDERS = ("codex", "copilot", "claude", "agents")
OPERATOR = "runnerops-operator"
AGENT_FILES = dict(zip(PROVIDERS, (
    "runnerops-operator.toml", "runnerops-operator.agent.md",
    "runnerops-operator.md", "runnerops-operator.md",
)))
SKILL_ALIASES = {
    "runnerops-pr-validation": ("start-project-runners-before-pr",),
    "runnerops-manage-runners": ("manage-local-github-runners",),
    "runnerops-ci-performance": ("analyze-ci-workflow-performance",),
}
AGENT_ALIASES = {
    "codex": (OPERATOR,),
    "copilot": (OPERATOR, "runnerops-operator.md"),
    "claude": (OPERATOR, "runnerops-operator.agent.md"),
    "agents": (OPERATOR, "runnerops-operator.toml"),
}
NAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def operator_projection(tool, text):
    header = {}
    match = re.match(r'^---\n(.*?)\n---\n(.*)$', text, re.S)
    if match:
        frontmatter, text = match.groups()
        for line in frontmatter.splitlines():
            key, separator, value = line.partition(":")
            if separator:
                header[key.strip()] = value.strip().strip("\"'")
    body = text.strip()
    name = header.get("name", "runnerops-operator")
    description = header.get("description", "RunnerOps orchestration persona")
    if tool == "codex":
        fields = {"name": name, "description": description, "developer_instructions": body}
        return "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items())
    return f"---\nname: {name}\ndescription: {description}\n---\n{body}\n"


def location(tool, name):
    return f"agents/{AGENT_FILES[tool]}" if name == OPERATOR else f"skills/{name}"


def aliases(tool, name):
    if name == OPERATOR:
        return {f"agents/{item}": "DIRECTORY" if item == OPERATOR else "FILE"
                for item in AGENT_ALIASES[tool]}
    return {f"skills/{item}": "DIRECTORY" for item in SKILL_ALIASES.get(name, ())}


def valid_name(name):
    return isinstance(name, str) and NAME_PATTERN.fullmatch(name) is not None


def valid_location(tool, name, relative):
    return valid_name(name) and (relative == location(tool, name) or relative in aliases(tool, name))


def source_catalog():
    root = PLATFORM / "skills"
    choices = {}
    with fs.directory(root) as (fd, _):
        if fd is None:
            raise Conflict("SOURCE_CATALOG_ABSENT")
        for name in sorted(os.listdir(fd)):
            folder = root / name
            manifest = folder / "SKILL.md"
            if folder.is_symlink() or manifest.is_symlink() or manifest.exists():
                if not valid_name(name) or name == OPERATOR:
                    raise Conflict(f"skill inválida: {name}")
                choices[name] = folder
    return choices


def origin():
    runnerctl = PLATFORM / "runnerctl"
    if not runnerctl.is_file():
        return {"platform_version": None, "platform_revision": None}
    result = subprocess.run(
        [runnerctl, "version", "--json"], env=dict(os.environ, ACTIONS_RUNNERS_HOME=str(PLATFORM)),
        text=True, capture_output=True, check=False,
    )
    if result.returncode not in (0, 3):
        raise Conflict("SOURCE_PROVENANCE_UNAVAILABLE")
    report = json.loads(result.stdout)
    return {field: report[field] for field in ("platform_version", "platform_revision")}


def render_source(path, name, tool):
    mode = "FILE" if name == OPERATOR else "DIRECTORY"
    payload = {}
    observed, problem, _ = fs.observe(path, mode, capture=payload)
    if problem or observed is None:
        raise Conflict(problem or "ABSENT")
    if name == OPERATOR:
        text = payload[""][1].decode("utf-8")
        rendered = operator_projection(tool, text.replace("\r\n", "\n").replace("\r", "\n")).encode()
        return {"fingerprint": fs.digest(rendered), "attributes": fs.digest(fs.canonical([("", 0o644)]))}, {
            "": (0o644, rendered)
        }
    manifest = payload.get("SKILL.md", (None, None))[1]
    if manifest is None:
        raise Conflict("MISSING_SKILL_MANIFEST")
    lines = manifest.decode("utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise Conflict("INVALID_SKILL_FRONTMATTER")
    header = lines[1:lines.index("---", 1)]
    declared = next((line[5:].strip().strip("\"'") for line in header if line.startswith("name:")), "")
    if declared != name:
        raise Conflict("INVALID_SKILL_NAME")
    return observed, payload


class Destination:
    def __init__(self, base, tool, scope):
        dirname = ".github" if tool == "copilot" and scope == "project" else "." + tool
        self.root = base / dirname
        self.tool = tool
        self.scope = scope

    def binding(self, fd):
        return {"provider": self.tool, "scope": self.scope, "root": str(self.root),
                "root_identity": fs.identity(os.fstat(fd)) if fd is not None else None}

    def record(self, name, relative, observed, provenance):
        return {
            "provider": self.tool, "scope": self.scope, "name": name,
            "destination": str(self.root / relative), "installed": observed,
            **provenance,
        }

    def read(self, root_fd, state_fd):
        state = fs.read_registry(state_fd)
        if state is None:
            return None
        if not isinstance(state, dict):
            raise Conflict("INVALID_OWNERSHIP_STATE")
        expected = {"schema_version": 1, **self.binding(root_fd)}
        if (set(state) != expected.keys() | {"records", "pending"}
                or type(state["schema_version"]) is not int
                or any(state[key] != value for key, value in expected.items())
                or not isinstance(state["records"], dict)):
            raise Conflict("INVALID_OWNERSHIP_STATE")
        for relative, record in state["records"].items():
            if not isinstance(record, dict) or not valid_location(self.tool, record.get("name"), relative):
                raise Conflict("INVALID_OWNERSHIP_RECORD")
            name = record["name"]
            installed = record.get("installed")
            expected_type = aliases(self.tool, name).get(relative, "FILE" if name == OPERATOR else "DIRECTORY")
            if (not fs.valid_snapshot(installed) or installed["kind"] != expected_type
                    or not all(key in record for key in ("platform_version", "platform_revision"))
                    or any(value is not None and not isinstance(value, str)
                           for value in (record["platform_version"], record["platform_revision"]))
                    or record != self.record(name, relative, installed, {
                        key: record[key] for key in ("platform_version", "platform_revision")
                    })):
                raise Conflict("INVALID_OWNERSHIP_RECORD")
        return state

    def inspect_state(self):
        try:
            with fs.directory(self.root) as (root_fd, _), fs.open_state(root_fd) as state_fd:
                state = self.read(root_fd, state_fd)
        except Conflict as exc:
            return {}, str(exc), None
        except OSError:
            return {}, "OWNERSHIP_STATE_UNREADABLE", None
        if state is None:
            return {}, None, None
        pending = "RECOVERY_REQUIRED" if state["pending"] is not None else None
        return state["records"], pending, fs.digest(fs.canonical(state))

    @contextmanager
    def writable(self, paths):
        with fs.directory(self.root, create=paths.created) as (root_fd, chain):
            paths.check(chain, self.root)
            with fs.open_state(root_fd, create=True) as state_fd:
                yield root_fd, state_fd

    def verify(self, root_fd, state_fd):
        fs.verify_path(self.root, root_fd)
        fs.verify_path(self.root / fs.STATE_DIR, state_fd)


def inspect_destination(destination, records, name, relative, expected_type, problem, *,
                        source=None, desired=None, source_problem=None, removal=False):
    target = destination.root / relative
    installed, target_problem, chain = fs.observe(target, expected_type)
    record = records.get(relative)
    reasons = [problem] if problem else []
    if source_problem:
        reasons.append("SOURCE_" + source_problem)
    if target_problem:
        reasons.append("DESTINATION_" + target_problem)
    if record and (record["name"] != name or (installed is not None and record["installed"] != installed)):
        reasons.append("MANAGED_CONTENT_CHANGED")
    if not record and installed is not None:
        reasons.append("OWNERSHIP_UNVERIFIED")
    if reasons:
        action = "CONFLICT"
    elif removal:
        action = "REMOVE" if record else "KEEP"
    elif installed is None:
        action = "ADD"
    elif installed["fingerprint"] == desired["fingerprint"]:
        action = "KEEP"
    else:
        action = "UPDATE"
    source_hash = desired["fingerprint"] if desired else None
    installed_hash = installed["fingerprint"] if installed else None
    if installed_hash and source_hash:
        content_status = "MATCH" if installed_hash == source_hash else "DRIFT"
    else:
        content_status = "UNKNOWN" if target_problem or installed else "ABSENT"
    return {
        "tool": destination.tool, "kind": "agent" if name == OPERATOR else "skill", "name": name,
        "source": str(source) if source else None, "destination": str(target),
        "source_fingerprint": source_hash, "source_observation": desired,
        "installed_fingerprint": installed_hash, "installed_observation": installed,
        "destination_chain": chain, "content_status": content_status,
        "ownership": "MANAGED" if record else ("UNKNOWN" if installed or target_problem else "ABSENT"),
        "ownership_record": record, "legacy_destinations": [], "alias_observations": {},
        "action": action, "diagnostics": reasons, "expected_type": expected_type,
    }


def build_plan(args, destinations, provenance):
    catalog = source_catalog() if not args.remove else {}
    if not args.remove and not args.skill and not catalog:
        raise Conflict("SOURCE_CATALOG_EMPTY")
    if not args.remove and args.skill and args.skill not in catalog and args.skill != OPERATOR:
        raise Conflict(f"skill/agent invalido: {args.skill}")
    artifacts, states = [], {}
    for destination in destinations:
        tool = destination.tool
        records, problem, states[tool] = destination.inspect_state()
        codex_home = os.environ.get("CODEX_HOME")
        if tool == "codex" and args.scope == "user" and codex_home:
            if Path(codex_home).absolute() != destination.root:
                problem = problem or "CODEX_HOME_DIFFERS_FROM_INSTALLER_ROOT"
        selected = [args.skill] if args.skill else [*catalog, OPERATOR]
        canonical_locations = {location(tool, name) for name in selected}
        seen = set()
        removals = []
        for name in selected:
            relative = location(tool, name)
            expected_type = "FILE" if name == OPERATOR else "DIRECTORY"
            seen.add(relative)
            source, desired, source_problem = None, None, None
            if not args.remove:
                source = PLATFORM / "agents" / OPERATOR / "AGENT.md" if name == OPERATOR else catalog[name]
                try:
                    desired, _ = render_source(source, name, tool)
                except (Conflict, UnicodeError, OSError) as exc:
                    source_problem = str(exc) if isinstance(exc, Conflict) else "UNREADABLE"
            row = inspect_destination(destination, records, name, relative, expected_type, problem,
                                      source=source, desired=desired, source_problem=source_problem,
                                      removal=args.remove)
            for legacy, legacy_type in aliases(tool, name).items():
                # A future canonical entry sharing a legacy path is a collision.
                seen.add(legacy)
                alias = inspect_destination(destination, records, name, legacy, legacy_type, problem, removal=True)
                row["alias_observations"][alias["destination"]] = {
                    "snapshot": alias["installed_observation"], "chain": alias["destination_chain"],
                    "type": legacy_type,
                }
                if alias["content_status"] != "ABSENT" or alias["ownership_record"] or legacy in canonical_locations:
                    target_state = alias["installed_observation"]
                    path_problems = [code for code in alias["diagnostics"] if code.startswith("DESTINATION_")]
                    state = target_state["kind"] if target_state else (
                        path_problems[0][len("DESTINATION_"):] if path_problems else "ABSENT"
                    )
                    row["legacy_destinations"].append({"path": alias["destination"], "state": state})
                    removals.append(alias)
                    if alias["action"] == "CONFLICT":
                        row["diagnostics"].append("LEGACY_PATH_OCCUPIED")
                        row["action"] = "CONFLICT"
            artifacts.append(row)
        if not args.skill:
            for relative, record in sorted(records.items()):
                if relative not in seen:
                    obsolete = inspect_destination(
                        destination, records, record["name"], relative, record["installed"]["kind"],
                        problem, removal=True,
                    )
                    obsolete["obsolete"] = True
                    removals.append(obsolete)
        artifacts.extend(removals)

    by_path = {}
    for row in artifacts:
        by_path.setdefault(row["destination"], []).append(row)
    for rows in by_path.values():
        if len(rows) > 1:
            for row in rows:
                row["action"] = "CONFLICT"
                row["diagnostics"].append("DESTINATION_COLLISION")
    status = "blocked" if any(row["action"] == "CONFLICT" for row in artifacts) else "ready"
    plan = {
        "schema_version": 1, "kind": "AgentSkillsDistributionPlan", "scope": args.scope,
        "status": status, "artifacts": artifacts, "mutation": False, "ownership_state": states,
        "operation": "remove" if args.remove else "install", **provenance,
    }
    plan["fingerprint"] = fs.digest(fs.canonical(plan))
    return plan


class Paths:
    """Track approved directory anchors and the directories this run created."""

    def __init__(self, plan):
        self.created = {}
        self.observed = {}
        for row in plan["artifacts"]:
            chains = [row["destination_chain"], *(item["chain"] for item in row["alias_observations"].values())]
            for chain in chains:
                for path, inode in chain.items():
                    if self.observed.setdefault(path, inode) != inode:
                        raise Conflict("DESTINATION_CHANGED")

    def check(self, chain, path):
        path = str(path)
        known = {**self.observed, **self.created}
        if any(known.get(ancestor) != inode for ancestor, inode in chain.items()):
            raise Conflict("DESTINATION_CHANGED")
        if any(ancestor not in chain for ancestor in known
               if ancestor == path or path.startswith(ancestor.rstrip("/") + "/")):
            raise Conflict("DESTINATION_CHANGED")

    def before_create(self, path):
        with fs.directory(path) as (_, chain):
            self.check(chain, path)


def state_for_write(destination, root_fd, state_fd, expected):
    destination.verify(root_fd, state_fd)
    state = destination.read(root_fd, state_fd)
    observed = fs.digest(fs.canonical(state)) if state is not None else None
    if observed != expected:
        raise Conflict("OWNERSHIP_STATE_CHANGED")
    if state is None:
        state = {"schema_version": 1, **destination.binding(root_fd), "records": {}, "pending": None}
        fs.save_registry(state_fd, None, state)
    if state["pending"] is not None:
        raise Conflict("RECOVERY_REQUIRED")
    return state


def update_record(state, relative, record):
    records = state["records"].copy()
    if record is None:
        records.pop(relative)
    else:
        records[relative] = record
    return dict(state, records=records, pending=None)


def verify_pair(target_fd, leaf, stage_fd, public, staged, *, sync=False):
    if fs.snapshot(target_fd, leaf, sync=sync) != public or fs.snapshot(stage_fd, "payload") != staged:
        raise Conflict("DESTINATION_CONTENT_CHANGED")


def verify_removal_source(row):
    if row.get("obsolete"):
        catalog = source_catalog()
        if not catalog or row["name"] in catalog:
            raise Conflict("SOURCE_CATALOG_CHANGED")


def verify_aliases(paths, row):
    for path, alias in row["alias_observations"].items():
        path = Path(path)
        observed, problem, chain = fs.observe(path, alias["type"])
        paths.check(chain, path.parent)
        if problem or observed != alias["snapshot"]:
            raise Conflict("LEGACY_DESTINATION_CHANGED")


def mutate(destination, paths, root_fd, state_fd, state, row, provenance):
    target = Path(row["destination"])
    relative = target.relative_to(destination.root).as_posix()
    action = row["action"]
    before = row["installed_observation"]
    payload = None
    if action != "REMOVE":
        desired, payload = render_source(Path(row["source"]), row["name"], destination.tool)
        if desired != row["source_observation"]:
            raise Conflict("SOURCE_CONTENT_CHANGED")
    paths.before_create(target.parent)
    with fs.directory(target.parent, create=paths.created if payload is not None else None) as (target_fd, chain):
        paths.check(chain, target.parent)
        if fs.snapshot(target_fd, target.name) != before:
            raise Conflict("DESTINATION_CONTENT_CHANGED")
        verify_aliases(paths, row)
        verify_removal_source(row)
        if payload is None and before is None:
            # Removing an already absent owned artifact changes metadata only.
            destination.verify(root_fd, state_fd)
            updated = update_record(state, relative, None)
            fs.save_registry(state_fd, state, updated)
            return updated

        txn = fs.new_transaction(state_fd)
        with fs.transaction(state_fd, txn) as stage_fd:
            if payload is not None:
                fs.write_payload(stage_fd, payload)
                after = fs.snapshot(stage_fd, "payload")
                if any(after[key] != desired[key] for key in ("fingerprint", "attributes")):
                    raise Conflict("STAGED_CONTENT_CHANGED")
            else:
                after = None
            journal = {
                "transaction": txn, "relative": relative, "parent": fs.identity(os.fstat(target_fd)),
                "before": before, "after": after,
            }
            if before is not None:
                # Retain actual previous content beside a receipt, outside discovery roots.
                receipt = {"previous_record": state["records"][relative], **journal}
                fs.write_bytes(stage_fd, "receipt.json", fs.canonical(receipt) + b"\n", 0o600)
                os.fsync(stage_fd)
            pending = dict(state, pending=journal)
            destination.verify(root_fd, state_fd)
            fs.save_registry(state_fd, state, pending)
            try:
                fs.verify_path(target.parent, target_fd)
                destination.verify(root_fd, state_fd)
                verify_aliases(paths, row)
                verify_removal_source(row)
                verify_pair(target_fd, target.name, stage_fd, before, after, sync=True)
                try:
                    if action == "REMOVE":
                        fs.atomic_move(target_fd, target.name, stage_fd, "payload", fs.NOREPLACE)
                    else:
                        flags = fs.NOREPLACE if action == "ADD" else fs.EXCHANGE
                        fs.atomic_move(stage_fd, "payload", target_fd, target.name, flags)
                except (Conflict, OSError):
                    # A rejected atomic syscall made no namespace change. Clear
                    # the intent without trying to restore a new external entry.
                    destination.verify(root_fd, state_fd)
                    fs.save_registry(state_fd, pending, state)
                    raise
                os.fsync(target_fd)
                os.fsync(stage_fd)
                fs.verify_path(target.parent, target_fd)
                destination.verify(root_fd, state_fd)
                verify_pair(target_fd, target.name, stage_fd, after, before)
                record = destination.record(row["name"], relative, after, provenance) if after else None
                updated = update_record(state, relative, record)
                fs.save_registry(state_fd, pending, updated)
            except (OSError, Conflict) as error:
                # A failed fsync after committing is ambiguous; only an unchanged
                # pending record permits automatic rollback.
                if destination.read(root_fd, state_fd) == pending:
                    try:
                        recover(destination, root_fd, state_fd, pending)
                    except (OSError, Conflict) as recovery_error:
                        raise Conflict(f"{error}; RECOVERY_REQUIRED: {recovery_error}") from recovery_error
                raise
        if before is None:
            os.rmdir(txn, dir_fd=state_fd)
            os.fsync(state_fd)
        return updated


def recover(destination, root_fd, state_fd, state):
    journal = state["pending"]
    if not isinstance(journal, dict) or set(journal) != {"transaction", "relative", "parent", "before", "after"}:
        raise Conflict("INVALID_RECOVERY_STATE")
    relative = journal["relative"]
    before, after = journal["before"], journal["after"]
    record = state["records"].get(relative) if isinstance(relative, str) else None
    # ADD without a prior record may use only a canonical location.
    name = record["name"] if record else (OPERATOR if relative == location(destination.tool, OPERATOR)
                                          else Path(relative).name if isinstance(relative, str) else None)
    if (not isinstance(relative, str) or not valid_location(destination.tool, name, relative)
            or (not record and relative != location(destination.tool, name))
            or not fs.is_identity(journal["parent"])
            or any(value is not None and not fs.valid_snapshot(value) for value in (before, after))
            or (before is not None and (not record or before != record["installed"]))
            or (before is None and after is None)
            or (after is not None and after["kind"] != ("FILE" if name == OPERATOR else "DIRECTORY"))):
        raise Conflict("INVALID_RECOVERY_STATE")
    target = destination.root / relative
    with fs.directory(target.parent) as (target_fd, _), fs.transaction(state_fd, journal["transaction"]) as stage_fd:
        if target_fd is None or fs.identity(os.fstat(target_fd)) != journal["parent"]:
            raise Conflict("RECOVERY_DESTINATION_CHANGED")
        destination.verify(root_fd, state_fd)
        fs.verify_path(target.parent, target_fd)
        pair = (fs.snapshot(target_fd, target.name), fs.snapshot(stage_fd, "payload"))
        if pair == (after, before):
            if before is None:
                fs.atomic_move(target_fd, target.name, stage_fd, "payload", fs.NOREPLACE)
            else:
                flags = fs.NOREPLACE if after is None else fs.EXCHANGE
                fs.atomic_move(stage_fd, "payload", target_fd, target.name, flags)
            os.fsync(target_fd)
            os.fsync(stage_fd)
        elif pair != (before, after):
            raise Conflict("RECOVERY_CONTENT_CHANGED; journal e cópias preservados")
        fs.verify_path(target.parent, target_fd)
        destination.verify(root_fd, state_fd)
        verify_pair(target_fd, target.name, stage_fd, before, after)
        fs.save_registry(state_fd, state, dict(state, pending=None))


def adopt(destination, paths, root_fd, state_fd, state, row):
    target = Path(row["destination"])
    relative = target.relative_to(destination.root).as_posix()
    observed = row["installed_observation"]
    with fs.directory(target.parent) as (fd, chain):
        paths.check(chain, target.parent)
        destination.verify(root_fd, state_fd)
        fs.verify_path(target.parent, fd)
        if fs.snapshot(fd, target.name) != observed or relative in state["records"]:
            raise Conflict("ADOPTION_DESTINATION_CHANGED")
        # Only the observed bytes are attested. The origin of legacy content
        # cannot be recovered from its name or from a matching release hash.
        record = destination.record(row["name"], relative, observed, {
            "platform_version": None, "platform_revision": None,
        })
        updated = update_record(state, relative, record)
        fs.save_registry(state_fd, state, updated)
        if fs.snapshot(fd, target.name) != observed:
            raise Conflict("ADOPTION_DESTINATION_CHANGED")
        return updated


def describe(plan, prefix):
    for row in plan["artifacts"]:
        detail = " (" + ", ".join(row["diagnostics"]) + ")" if row["diagnostics"] else ""
        print(f"[{prefix}] {row['action']} {row['tool']}: {row['name']} -> {row['destination']}{detail}")


def apply(args, plan, destinations, base, provenance):
    rows = plan["artifacts"]
    if args.adopt:
        target = str(fs.absolute(args.destination))
        matches = [row for row in rows if row["destination"] == target]
        if (len(matches) != 1 or matches[0]["ownership"] != "UNKNOWN" or not matches[0]["installed_observation"]
                or set(matches[0]["diagnostics"]) - {"OWNERSHIP_UNVERIFIED", "LEGACY_PATH_OCCUPIED"}):
            raise Conflict("ADOPTION_REQUIRES_AN_EXACT_UNOWNED_ARTIFACT")
        rows = matches
    elif plan["status"] == "blocked":
        describe(plan, "BLOCKED")
        return 3
    else:
        rows = [row for row in rows if row["action"] != "KEEP"]
        if not rows:
            describe(plan, "OK")
            return 0

    paths = Paths(plan)
    paths.before_create(base)
    with fs.directory(base, create=paths.created) as (base_fd, chain), fs.exclusive(base_fd):
        paths.check(chain, base)
        fs.verify_path(base, base_fd)
        # Creating a previously absent HOME is the only change allowed before
        # the locked comparison. Only this invocation's directory IDs are masked.
        fresh = build_plan(args, destinations, origin())
        for row in fresh["artifacts"]:
            chains = [row["destination_chain"], *(item["chain"] for item in row["alias_observations"].values())]
            for observed_chain in chains:
                for path in observed_chain.keys() & paths.created.keys():
                    if observed_chain[path] == paths.created[path]:
                        del observed_chain[path]
        if {k: v for k, v in fresh.items() if k != "fingerprint"} != {
                k: v for k, v in plan.items() if k != "fingerprint"
        }:
            raise Conflict("STALE_PLAN")
        for destination in destinations:
            selected = [row for row in rows if row["tool"] == destination.tool]
            if not selected:
                continue
            paths.before_create(destination.root)
            with destination.writable(paths) as (root_fd, state_fd):
                expected = plan["ownership_state"][destination.tool]
                for row in selected:
                    state = state_for_write(destination, root_fd, state_fd, expected)
                    updated = adopt(destination, paths, root_fd, state_fd, state, row) if args.adopt else mutate(
                        destination, paths, root_fd, state_fd, state, row, provenance
                    )
                    expected = fs.digest(fs.canonical(updated))
    if args.adopt:
        print(f"[OK] ADOPT {rows[0]['destination']}")
    else:
        describe(plan, "OK")
    return 0


def recover_target(base, destination):
    with fs.directory(base) as (base_fd, _):
        if base_fd is None:
            return 0
        with fs.exclusive(base_fd), fs.directory(destination.root) as (root_fd, _), fs.open_state(root_fd) as state_fd:
            fs.verify_path(base, base_fd)
            state = destination.read(root_fd, state_fd)
            if state is None or state["pending"] is None:
                print("[OK] nenhum journal pendente")
                return 0
            recover(destination, root_fd, state_fd, state)
    print("[OK] conteúdo anterior e registro de ownership verificados")
    return 0


def options():
    parser = argparse.ArgumentParser(description="Distribuição gerenciada de Agent Skills RunnerOps.",
                                     epilog="all seleciona Codex, Copilot e Claude. agents é explícito.")
    parser.add_argument("--tool", choices=(*PROVIDERS, "all"), default="all")
    parser.add_argument("--scope", choices=("user", "project"), default="user")
    parser.add_argument("--project-dir", default=".")
    parser.add_argument("--skill")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--adopt", action="store_true")
    mode.add_argument("--recover", action="store_true")
    mode.add_argument("--list", action="store_true")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--destination", help="destino exato do artefato a adotar")
    parser.add_argument("--expect", help="fingerprint SHA-256 do plano revisado")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.json and not args.plan:
        parser.error("--json requer --plan")
    if args.skill is not None and not valid_name(args.skill):
        parser.error(f"skill/agent invalido: {args.skill}")
    if args.scope == "project" and args.tool == "all" and not args.list:
        parser.error("--tool all com --scope project pode duplicar descoberta; escolha um alvo explícito")
    if args.remove and (not args.skill or args.adopt or args.recover or args.list):
        parser.error("--remove requer --skill NAME e um plano ou uma instalação gerenciada")
    if args.adopt and (not args.destination or not args.skill or args.tool == "all" or not args.expect):
        parser.error("--adopt requer provider único, --destination, --skill e --expect")
    if args.destination and not args.adopt:
        parser.error("--destination requer --adopt")
    if args.expect and (args.plan or args.dry_run or args.list or args.recover or not fs.is_digest(args.expect)):
        parser.error("--expect requer uma escrita e um fingerprint válido")
    if args.remove and not (args.plan or args.dry_run or args.expect):
        parser.error("--remove requer --expect em uma escrita")
    if args.recover and (args.skill or args.tool == "all"):
        parser.error("--recover requer provider único e opera sobre seu journal pendente")
    return args


def main():
    args = options()
    if args.list:
        print("\n".join(source_catalog()))
        return 0
    base = fs.absolute(Path.home() if args.scope == "user" else args.project_dir)
    if args.scope == "project" and not base.is_dir():
        raise Conflict("project-dir nao existe")
    providers = PROVIDERS[:3] if args.tool == "all" else (args.tool,)
    destinations = [Destination(base, tool, args.scope) for tool in providers]
    if args.recover:
        return recover_target(base, destinations[0])
    provenance = origin()
    plan = build_plan(args, destinations, provenance)
    if args.plan or args.dry_run:
        if args.plan:
            # Preserve the plan's machine-readable output with or without --json.
            print(json.dumps(plan, ensure_ascii=True, sort_keys=True))
            return 3 if plan["status"] == "blocked" else 0
        describe(plan, "DRY")
        return 0
    if args.expect and args.expect != plan["fingerprint"]:
        raise Conflict("STALE_PLAN")
    return apply(args, plan, destinations, base, provenance)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Conflict, OSError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        sys.exit(3)
