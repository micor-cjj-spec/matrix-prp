"""Bounded CRUD of one dedicated nonproduction record; no caller paths.

The installed controller serializes operations and owns a private state
directory. Only descriptor-relative access to a fixed filename is allowed.
An interrupted mutation is not automatically replayed.
"""
import base64
import hashlib
import os
from pathlib import Path
import stat
import uuid

from protocol import exact, digest, require, inline_bytes, InvalidJob

ROOT = Path("/var/lib/matrix-prp-remote-host-v1")
NAME = "canary-record.bin"
RESOURCE = "canary-record"
MAX_BYTES = 4096
OPS = frozenset("host.record." + name for name in ("create", "read", "update", "delete"))
WRITES = OPS - {"host.record.read"}


class RecordConflict(InvalidJob):
    """Definite pre-mutation conflict, not an uncertain write."""


def validate_manifest(m):
    exact(m, "target operation resource timeoutSeconds contentBase64 expectedSha256")
    require(m["operation"] in OPS and m["resource"] == RESOURCE
            and m["target"] == "prp-host", "wrong record scope")
    op = m["operation"]
    if op in ("host.record.create", "host.record.update"):
        content = inline_bytes({"data": m["contentBase64"]})
        require(len(content) <= MAX_BYTES, "record too large")
    else:
        require(m["contentBase64"] is None, "unexpected content")
        content = None
    if op in ("host.record.update", "host.record.delete"):
        digest(m["expectedSha256"])
    else:
        require(m["expectedSha256"] is None, "unexpected expected digest")
    return content


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_current(fd, uid):
    try:
        f = os.open(NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(f, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == uid
                and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_size <= MAX_BYTES, "unsafe record")
        data = stream.read(MAX_BYTES+1)
        require(len(data) == info.st_size and len(data) <= MAX_BYTES,
                "record changed during read")
        return data


def publish(fd, content, create):
    tmp = ".canary-record-" + uuid.uuid4().hex
    f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600, dir_fd=fd)
    try:
        with os.fdopen(f, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if create:
            # Atomic create-if-absent. Existing content is never overwritten.
            os.link(tmp, NAME, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        else:
            os.replace(tmp, NAME, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.fsync(fd)


def operate(m):
    content = validate_manifest(m)
    uid = os.geteuid()
    # ROOT is a local constant, not remotely selectable. The installed
    # controller validates all ancestors and holds the single-flight lock.
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700,
                "unsafe record directory")
        current = read_current(fd, uid)
        op = m["operation"]
        if op == "host.record.read":
            if current is None:
                return {"exists": False}
            return {"exists": True, "bytes": len(current), "sha256": sha(current),
                    "contentBase64": base64.b64encode(current).decode("ascii")}
        if op == "host.record.create":
            if current is not None:
                raise RecordConflict("record exists")
            publish(fd, content, create=True)
        else:
            if current is None or sha(current) != m["expectedSha256"]:
                raise RecordConflict("record missing or changed")
            if op == "host.record.delete":
                os.unlink(NAME, dir_fd=fd)
                os.fsync(fd)
                require(read_current(fd, uid) is None, "delete outcome uncertain")
                return {"exists": False}
            publish(fd, content, create=False)
        require(read_current(fd, uid) == content, "write outcome uncertain")
        return {"exists": True, "bytes": len(content), "sha256": sha(content)}
    finally:
        os.close(fd)
