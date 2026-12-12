"""Review-only default-off host task dispatcher.

The root process is local, not an SSH listener or arbitrary command runner.
It accepts no caller-chosen path, executable, environment, SQL or service name.
A separately reviewed authenticated ingress is required to admit jobs into
the private store. No installation, permission grant or activation here.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time

from host_ops import POLICY, run_host_job
from protocol import InvalidJob, require, parse, uuid4_text
from task_grant import GrantStore, MAX_HOST_QUEUED

CONFIG = Path("/etc/matrix-prp-remote-host-v1")
STATE = Path("/var/lib/matrix-prp-remote-host-v1")
LEASE = CONFIG / "dispatch-lease.json"
DATABASE = STATE / "jobs.sqlite"
LOCK = STATE / "dispatch.lock"
MAX_LEASE = 86400
BLOCKING = ("RUNNING", "CANCEL_REQUESTED", "RECONCILE_REQUIRED")
MAX_QUEUED = MAX_HOST_QUEUED


def trusted_directory(path, uid, private=False):
    for part in (path, *path.parents):
        info = part.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid
                and not info.st_mode & 0o022, "untrusted directory")
        if part == path and private:
            require(stat.S_IMODE(info.st_mode) == 0o700, "not private")


def private_file(path, uid, mode=0o600):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == mode, "untrusted private file")
    return info


def lease_valid(raw, now):
    try:
        value = parse(raw, limit=1024)
        return (type(value) is dict and set(value) == {"version", "issuedAt", "expiresAt"}
                and type(value["version"]) is int and value["version"] == 1
                and type(value["issuedAt"]) is int and type(value["expiresAt"]) is int
                and 0 < value["expiresAt"] - value["issuedAt"] <= MAX_LEASE
                and value["issuedAt"] <= now < value["expiresAt"])
    except (InvalidJob, ValueError, TypeError, RecursionError):
        return False


def enabled(clock=time.time):
    try:
        trusted_directory(CONFIG, 0, private=True)
        fd = os.open(LEASE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            after = private_file(LEASE, 0)
            require((before.st_dev, before.st_ino) == (after.st_dev, after.st_ino),
                    "replaced lease")
            raw = stream.read(1025)
        # Legacy V1 production shell must never overlap.
        if os.path.lexists("/etc/matrix-prp-chat-shell/execution.enabled"):
            return False
        return lease_valid(raw, int(clock()))
    except (OSError, InvalidJob):
        return False


def checked_store():
    """No directory creation or migration of an unreviewed DB on dispatch."""
    require(os.geteuid() == 0, "local root controller required")
    trusted_directory(STATE, 0, private=True)
    private_file(DATABASE, 0)
    for suffix in ("-journal", "-wal", "-shm"):
        path = Path(str(DATABASE) + suffix)
        if os.path.lexists(path):
            private_file(path, 0)
    # Verify expected schema via read-only connection before GrantStore init.
    with contextlib.closing(sqlite3.connect(DATABASE.as_uri()+"?mode=ro", uri=True)) as con:
        names = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        require({"grants", "revoked", "reservations", "admitted_jobs", "lifecycle_events",
                 "host_requests", "host_nonces"} <= names, "unprovisioned store")
    return GrantStore(DATABASE)


@contextlib.contextmanager
def locked():
    trusted_directory(STATE, 0, private=True)
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        witness = private_file(LOCK, 0)
        require((info.st_dev, info.st_ino) == (witness.st_dev, witness.st_ino), "lock replaced")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def next_job(store):
    """Only select; the authoritative claim rechecks the grant and job.

    Block all dispatch on uncertain or active jobs. A crash does not cause
    another attempt or a fabricated terminal result. Expired queued jobs
    are advanced by the existing claim code without invoking host_ops.
    """
    with contextlib.closing(sqlite3.connect(store.path, timeout=5)) as con:
        con.execute("PRAGMA query_only=ON")
        if con.execute("SELECT 1 FROM admitted_jobs WHERE state IN (?,?,?) LIMIT 1",
                       BLOCKING).fetchone():
            return "BLOCKED_ACTIVE_OR_UNCERTAIN", None
        rows = con.execute("""SELECT id,binding FROM admitted_jobs WHERE state='QUEUED'
                               ORDER BY updated,id LIMIT ?""", (MAX_QUEUED+1,)).fetchall()
        require(len(rows) <= MAX_QUEUED, "queue capacity exceeded")
        for jid, binding_raw in rows:
            uuid4_text(jid)
            binding = parse(binding_raw)
            require(binding["target"] == "prp-host" and binding["jobId"] == jid,
                    "unexpected target in dedicated store")
            require((binding["target"], binding["operation"], binding["resource"]) in POLICY,
                    "queued operation outside fixed policy")
        return ("READY", rows[0][0]) if rows else ("IDLE", None)


def dispatch_once(clock=time.time):
    if not enabled(clock):
        return "DISABLED"
    with locked() as acquired:
        if not acquired:
            return "BUSY"
        store = checked_store()
        state, jid = next_job(store)
        if jid is None:
            return state
        if not enabled(clock):
            return "DISABLED"
        # No retry after uncertain external effects. No plaintext result in
        # service logs. The existing authenticated transport retrieves it.
        result = run_host_job(store, jid, clock, launch_guard=lambda: enabled(clock))
        return "JOB_" + result["state"]


def main():
    require(os.geteuid() == 0 and sys.argv[1:] == [], "fixed local invocation only")
    print("HOST_DISPATCH=" + dispatch_once(), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("HOST_DISPATCH=BLOCKED_OR_UNCERTAIN", file=sys.stderr, flush=True)
        sys.exit(2)
