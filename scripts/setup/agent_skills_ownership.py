"""Filesystem and journal boundaries for local Agent Skills ownership."""

from contextlib import contextmanager
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TREE_ENTRIES = 1000
MAX_TREE_BYTES = 16 * 1024 * 1024
STATE_DIR = ".runnerops-distribution"
REGISTRY = "ownership.json"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
NOREPLACE = 1
EXCHANGE = 2


class Conflict(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def identity(info):
    return [info.st_dev, info.st_ino]


def stamp(info):
    return info.st_ctime_ns, info.st_mtime_ns, info.st_size, info.st_mode


def kind(info):
    if stat.S_ISLNK(info.st_mode):
        return "SYMLINK"
    if stat.S_ISDIR(info.st_mode):
        return "DIRECTORY"
    if stat.S_ISREG(info.st_mode):
        return "FILE"
    return "UNSUPPORTED_PATH"


def absolute(value):
    path = Path(value).absolute()
    if ".." in path.parts or path.anchor != "/":
        raise Conflict("UNSUPPORTED_PATH")
    return path


@contextmanager
def directory(path, *, create=None):
    """Walk from / using pinned directories. create records exactly what we made."""
    path = absolute(path)
    fd = os.open("/", DIR_FLAGS)
    chain = {"/": identity(os.fstat(fd))}
    try:
        for part in path.parts[1:]:
            child = str(Path(next(reversed(chain))) / part)
            try:
                new_fd = os.open(part, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if create is None:
                    yield None, chain
                    return
                os.mkdir(part, mode=0o755, dir_fd=fd)
                new_fd = os.open(part, DIR_FLAGS, dir_fd=fd)
                os.fsync(fd)
                create[child] = identity(os.fstat(new_fd))
            except NotADirectoryError:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
                raise Conflict("SYMLINK" if kind(info) == "SYMLINK" else "UNSUPPORTED_PATH") from None
            try:
                if part not in os.listdir(fd):
                    raise Conflict("DESTINATION_NAME_CHANGED")
            except BaseException:
                os.close(new_fd)
                raise
            os.close(fd)
            fd = new_fd
            chain[child] = identity(os.fstat(fd))
        yield fd, chain
    finally:
        os.close(fd)


def verify_path(path, fd):
    with directory(path) as (current, _):
        if current is None or identity(os.fstat(current)) != identity(os.fstat(fd)):
            raise Conflict("DESTINATION_CHANGED")


def read_regular(fd, name, info, *, sync=False):
    if info.st_nlink != 1:
        raise Conflict("UNSUPPORTED_HARDLINK")
    with os.fdopen(os.open(name, FILE_FLAGS, dir_fd=fd), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if identity(opened) != identity(info) or kind(opened) != "FILE" or stamp(opened) != stamp(info):
            raise Conflict("CONTENT_CHANGED")
        data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise Conflict("FINGERPRINT_LIMIT")
        if sync:
            os.fsync(stream.fileno())
        if stamp(os.fstat(stream.fileno())) != stamp(info):
            raise Conflict("CONTENT_CHANGED")
    return data


def snapshot(fd, name, expected=None, *, capture=None, sync=False):
    """Hash bytes/tree layout and independently bind modes and inode identities."""
    if fd is None:
        return None
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if name not in os.listdir(fd):
        raise Conflict("DESTINATION_NAME_CHANGED")
    root_kind = kind(info)
    if root_kind not in ("DIRECTORY", "FILE") or (expected and root_kind != expected):
        raise Conflict(root_kind)
    entries, attributes = [], []
    total = 0

    def visit(parent, leaf, original, relative):
        nonlocal total
        entry_kind = kind(original)
        if original.st_dev != info.st_dev:
            raise Conflict("UNSUPPORTED_MOUNT")
        if len(attributes) > MAX_TREE_ENTRIES:
            raise Conflict("FINGERPRINT_LIMIT")
        if entry_kind == "DIRECTORY":
            subtree = os.open(leaf, DIR_FLAGS, dir_fd=parent)
            try:
                if identity(os.fstat(subtree)) != identity(original):
                    raise Conflict("CONTENT_CHANGED")
                attributes.append((relative, stat.S_IMODE(original.st_mode), identity(original)))
                if capture is not None:
                    capture[relative] = (stat.S_IMODE(original.st_mode), None)
                with os.scandir(subtree) as children:
                    for child in children:
                        child_path = f"{relative}/{child.name}" if relative else child.name
                        visit(subtree, child.name, child.stat(follow_symlinks=False), child_path)
                if sync:
                    os.fsync(subtree)
            finally:
                os.close(subtree)
            file_digest = None
        elif entry_kind == "FILE":
            data = read_regular(parent, leaf, original, sync=sync)
            total += len(data)
            if total > MAX_TREE_BYTES:
                raise Conflict("FINGERPRINT_LIMIT")
            attributes.append((relative, stat.S_IMODE(original.st_mode), identity(original)))
            if capture is not None:
                capture[relative] = (stat.S_IMODE(original.st_mode), data)
            file_digest = digest(data)
        else:
            raise Conflict("UNSUPPORTED_TREE_ENTRY")
        if relative:
            entries.append((relative, entry_kind, file_digest))
        current = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
        if identity(current) != identity(original) or stamp(current) != stamp(original):
            raise Conflict("CONTENT_CHANGED")
        return file_digest

    root_digest = visit(fd, name, info, "")
    return {
        "kind": root_kind,
        "fingerprint": root_digest or digest(canonical(sorted(entries))),
        "attributes": digest(canonical(sorted((path, mode) for path, mode, _ in attributes))),
        "identity": digest(canonical(sorted((path, inode) for path, _, inode in attributes))),
    }


def observe(path, expected=None, *, capture=None):
    try:
        with directory(path.parent) as (fd, chain):
            return snapshot(fd, path.name, expected, capture=capture), None, chain
    except Conflict as exc:
        return None, str(exc), {}
    except OSError:
        return None, "UNREADABLE", {}


def atomic_move(src, src_name, dst, dst_name, flags):
    # NOREPLACE closes the absent-path race. EXCHANGE retains the actual old
    # directory (even if nonempty) so a concurrent edit is never discarded.
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise Conflict("ATOMIC_RENAME_UNAVAILABLE")
    result = renameat2(src, os.fsencode(src_name), dst, os.fsencode(dst_name), flags)
    if result != 0:
        code = ctypes.get_errno()
        if code in (errno.EXDEV, errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise Conflict("ATOMIC_RENAME_UNAVAILABLE")
        raise OSError(code, os.strerror(code), dst_name)


def write_bytes(fd, name, data, mode):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def write_payload(fd, payload):
    def stage(parent, name, relative):
        mode, data = payload[relative]
        if data is not None:
            write_bytes(parent, name, data, mode)
            return
        os.mkdir(name, mode=0o700, dir_fd=parent)
        subtree = os.open(name, DIR_FLAGS, dir_fd=parent)
        try:
            for child in children.get(relative, []):
                stage(subtree, Path(child).name, child)
            os.fchmod(subtree, mode)
            os.fsync(subtree)
        finally:
            os.close(subtree)

    children = {}
    for path in payload.keys() - {""}:
        children.setdefault(path.rpartition("/")[0], []).append(path)
    stage(fd, "payload", "")
    os.fsync(fd)


def private(info, expected):
    if kind(info) != expected or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Conflict("UNSAFE_OWNERSHIP_STATE")


@contextmanager
def open_state(root_fd, *, create=False):
    if root_fd is None:
        yield None
        return
    try:
        state_fd = os.open(STATE_DIR, DIR_FLAGS, dir_fd=root_fd)
    except FileNotFoundError:
        if not create:
            yield None
            return
        os.mkdir(STATE_DIR, mode=0o700, dir_fd=root_fd)
        state_fd = os.open(STATE_DIR, DIR_FLAGS, dir_fd=root_fd)
        try:
            # Project-local journals and backups must stay out of Git.
            write_bytes(state_fd, ".gitignore", b"*\n", 0o600)
            os.fsync(state_fd)
            os.fsync(root_fd)
        except BaseException:
            os.close(state_fd)
            raise
    except NotADirectoryError:
        raise Conflict("UNSAFE_OWNERSHIP_STATE") from None
    try:
        private(os.fstat(state_fd), "DIRECTORY")
        yield state_fd
    finally:
        os.close(state_fd)


def read_registry(fd):
    if fd is None:
        return None

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise Conflict("INVALID_OWNERSHIP_STATE")
        return result

    try:
        info = os.stat(REGISTRY, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        # A removed/corrupt registry must not hide pending recovery evidence.
        if set(os.listdir(fd)) - {".gitignore"}:
            raise Conflict("MISSING_OWNERSHIP_STATE")
        return None
    private(info, "FILE")
    try:
        payload = json.loads(read_regular(fd, REGISTRY, info), object_pairs_hook=unique)
        if not isinstance(payload, dict):
            raise Conflict("INVALID_OWNERSHIP_STATE")
        return payload
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Conflict("INVALID_OWNERSHIP_STATE") from None


def save_registry(fd, previous, state):
    name = ".registry-" + uuid.uuid4().hex
    if read_registry(fd) != previous:
        raise Conflict("OWNERSHIP_STATE_CHANGED")
    write_bytes(fd, name, canonical(state) + b"\n", 0o600)
    try:
        os.replace(name, REGISTRY, src_dir_fd=fd, dst_dir_fd=fd)
    except OSError:
        os.unlink(name, dir_fd=fd)
        raise
    os.fsync(fd)


def is_digest(value):
    return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None


def is_identity(value):
    return isinstance(value, list) and len(value) == 2 and all(type(part) is int and part >= 0 for part in value)


def valid_snapshot(value):
    return (
        isinstance(value, dict)
        and set(value) == {"kind", "fingerprint", "attributes", "identity"}
        and value["kind"] in ("FILE", "DIRECTORY")
        and all(is_digest(value[field]) for field in ("fingerprint", "attributes", "identity"))
    )


def new_transaction(state_fd):
    name = "txn-" + uuid.uuid4().hex
    os.mkdir(name, mode=0o700, dir_fd=state_fd)
    os.fsync(state_fd)
    return name


@contextmanager
def transaction(state_fd, name):
    if not isinstance(name, str) or not re.fullmatch(r"txn-[0-9a-f]{32}", name):
        raise Conflict("INVALID_RECOVERY_STATE")
    fd = os.open(name, DIR_FLAGS, dir_fd=state_fd)
    try:
        private(os.fstat(fd), "DIRECTORY")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def exclusive(fd):
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
