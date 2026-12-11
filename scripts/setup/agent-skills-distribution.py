"""Render the installed persona and inspect the installer's destinations."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TREE_ENTRIES = 1000
MAX_TREE_BYTES = 16 * 1024 * 1024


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


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def path_type(path):
    absolute = Path(path).absolute()
    if ".." in absolute.parts:
        return "UNSUPPORTED_PATH"
    try:
        for parent in reversed(absolute.parents):
            mode = parent.lstat().st_mode
            if stat.S_ISLNK(mode):
                return "SYMLINK"
            if not stat.S_ISDIR(mode):
                return "UNSUPPORTED_PATH"
        mode = absolute.lstat().st_mode
    except FileNotFoundError:
        return "ABSENT"
    except OSError:
        return "UNREADABLE"
    if stat.S_ISLNK(mode):
        return "SYMLINK"
    if stat.S_ISDIR(mode):
        return "DIRECTORY"
    if stat.S_ISREG(mode):
        return "FILE"
    return "UNSUPPORTED_PATH"


def read_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("UNSUPPORTED_PATH")
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError("FINGERPRINT_LIMIT")
    return content


def tree_fingerprint(root):
    entries = []
    pending = [root]
    total = 0
    while pending:
        directory = pending.pop()
        if path_type(directory) != "DIRECTORY":
            raise ValueError("UNSUPPORTED_TREE_ENTRY")
        with os.scandir(directory) as children:
            for child in children:
                if len(entries) >= MAX_TREE_ENTRIES:
                    raise ValueError("FINGERPRINT_LIMIT")
                path = Path(child.path)
                relative = path.relative_to(root).as_posix()
                if child.is_dir(follow_symlinks=False):
                    pending.append(path)
                    entries.append((relative, "DIRECTORY", None))
                elif child.is_file(follow_symlinks=False):
                    content = read_file(path)
                    total += len(content)
                    if total > MAX_TREE_BYTES:
                        raise ValueError("FINGERPRINT_LIMIT")
                    entries.append((relative, "FILE", digest(content)))
                else:
                    raise ValueError("UNSUPPORTED_TREE_ENTRY")
    return digest(canonical(sorted(entries)))


def fingerprint(path, expected, tool=None):
    kind = path_type(path)
    if kind != expected:
        return None, kind
    try:
        if expected == "DIRECTORY":
            return tree_fingerprint(Path(os.path.abspath(path))), None
        content = read_file(path)
        if tool is not None:
            text = content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            content = operator_projection(tool, text).encode("utf-8")
        return digest(content), None
    except UnicodeDecodeError:
        return None, "UNREADABLE"
    except ValueError as exc:
        return None, str(exc)
    except OSError:
        return None, "UNREADABLE"


def inspect_artifact(fields, scope):
    tool, kind, name, source, target, legacy_dir, legacy_file = fields
    expected_type = "DIRECTORY" if kind == "skill" else "FILE"
    expected, source_problem = fingerprint(source, expected_type, tool if kind == "agent" else None)
    observed, target_problem = fingerprint(target, expected_type)
    aliases = []
    for path in (legacy_dir, legacy_file):
        if path:
            presence = path_type(path)
            if presence != "ABSENT":
                aliases.append({"path": path, "state": presence})

    if observed is not None and expected is not None:
        content = "MATCH" if observed == expected else "DRIFT"
    elif target_problem == "ABSENT":
        content = "ABSENT"
    else:
        content = "UNKNOWN"
    reasons = []
    if source_problem:
        reasons.append("SOURCE_" + source_problem)
    if target_problem not in (None, "ABSENT"):
        reasons.append("DESTINATION_" + target_problem)
    if aliases:
        reasons.append("LEGACY_PATH_OCCUPIED")
    if content != "ABSENT":
        reasons.append("OWNERSHIP_UNVERIFIED")
    if tool == "codex" and scope == "user" and os.environ.get("CODEX_HOME"):
        if os.path.abspath(os.environ["CODEX_HOME"]) != os.path.abspath(Path.home() / ".codex"):
            reasons.append("CODEX_HOME_DIFFERS_FROM_INSTALLER_ROOT")
    return {
        "tool": tool, "kind": kind, "name": name, "source": source, "destination": target,
        "source_fingerprint": expected, "installed_fingerprint": observed,
        "content_status": content, "ownership": "ABSENT" if content == "ABSENT" else "UNKNOWN",
        "legacy_destinations": aliases, "action": "CONFLICT" if reasons else "ADD",
        "diagnostics": reasons,
    }


def main():
    mode = sys.argv[1]
    if mode == "render":
        tool, source, target = sys.argv[2:]
        text = Path(source).read_text(encoding="utf-8")
        Path(target).write_text(operator_projection(tool, text), encoding="utf-8")
        return 0

    scope, provenance = sys.argv[2:]
    origin = json.loads(provenance)
    fields = os.fsdecode(sys.stdin.buffer.read()).split("\0")
    artifacts = [inspect_artifact(fields[i:i + 7], scope) for i in range(0, len(fields) - 1, 7)]
    status = "blocked" if any(item["action"] == "CONFLICT" for item in artifacts) else "ready"
    plan = {
        "schema_version": 1, "kind": "AgentSkillsDistributionPlan", "scope": scope,
        "platform_version": origin["platform_version"], "platform_revision": origin["platform_revision"],
        "status": status, "artifacts": artifacts, "mutation": False,
    }
    plan["fingerprint"] = digest(canonical(plan))
    print(json.dumps(plan, ensure_ascii=True, sort_keys=True))
    return 3 if status == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
