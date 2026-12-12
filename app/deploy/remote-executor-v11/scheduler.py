"""Default-off host-local scheduler for the already accepted V1.1 sandbox.

Never interprets a request as a root command; only starts the existing fixed
non-root Handoff unit. Receiver authentication and ledger claim remain unchanged.
"""
import contextlib
import fcntl
import hashlib
import re
import json
import os
from pathlib import Path
import pwd
import sqlite3
import stat
import subprocess
import sys
import time

CONFIG = Path("/etc/matrix-prp-remote-executor-v11")
LEASE = CONFIG / "scheduler-lease.json"
LOCK = Path("/run/lock/prp-p75c1-local.lock")
SOURCE = Path("/opt/matrix-prp-remote-executor-v11/src")
DB = Path("/var/lib/matrix-prp-remote-executor-v11/ledger.sqlite")
SCRIPT = "/usr/local/libexec/prp-rex-v11-scheduler.py"
HANDOFF = "prp-remote-v11-handoff.service"
WORKER = "prp-remote-executor-v11.service"
RECEIVER = "prp-remote-v11"
MAX_LEASE = 86400
SOCKET = Path("/run/prp-remote-v11-handoff/worker.sock")
SOURCE_PINS = {
    "executor.py": "a18bc246e6050e97a0b9e3d2d9c459b7d595cb62c04a04d765e6448919fc4b35",
    "protocol.py": "2dbc71f0e08133f7d96d2dcde1f98091689fd8c4fe98fc556b70e0d3c3f6c379",
    "bridge.py": "9c41fe75a5a7766507a7a5659e26404668ebfccc133e409f7abd0048e0c5aa88",
}
UNIT_PINS = {
    WORKER: "eb1c1de053214575068b7fd5d136f128a46efe4e",
    HANDOFF: "c69c5025fd99fb99a7cf462061ca4be2c9e7fcf8",
}
GATES = {
    "receiver.enabled": b"PRP_STAGING_RECEIVER_V11\n",
    "worker.enabled": b"PRP_STAGING_WORKER_V11\n",
    "sandbox.enabled": b"PRP_STAGING_SANDBOX_V11\n",
}
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}


def root_file(path, mode, limit):
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RuntimeError("untrusted parent")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != mode):
            raise RuntimeError("untrusted configuration")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise RuntimeError("oversized configuration")
        return data


def valid_lease(raw, now):
    try:
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate")
                result[key] = value
            return result
        item = json.loads(raw, object_pairs_hook=unique)
        return (type(item) is dict and set(item) == {"version", "issuedAt", "expiresAt"}
                and type(item["version"]) is int and item["version"] == 1
                and type(item["issuedAt"]) is int and type(item["expiresAt"]) is int
                and 0 < item["expiresAt"] - item["issuedAt"] <= MAX_LEASE
                and item["issuedAt"] <= now < item["expiresAt"])
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return False


def enabled():
    try:
        if not valid_lease(root_file(LEASE, 0o600, 1024), int(time.time())):
            return False
        if os.path.lexists("/etc/matrix-prp-chat-shell/execution.enabled"):
            return False
        return all(root_file(CONFIG / name, 0o444, 64) == value
                   for name, value in GATES.items())
    except (OSError, RuntimeError):
        return False


@contextlib.contextmanager
def maintenance_lock():
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
            raise RuntimeError("untrusted lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        current = LOCK.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise RuntimeError("replaced lock")
        yield True
    finally:
        os.close(fd)


def cmd(*args, timeout=10):
    return subprocess.run(args, capture_output=True, text=True, check=True,
                          timeout=timeout, cwd="/", env=ENV).stdout.strip()


def runtime_pins():
    # Exact bytes from the accepted C.2 target, not a floating checkout.
    try:
        if {item.name for item in SOURCE.iterdir()} != set(SOURCE_PINS):
            return False
        for name, digest in SOURCE_PINS.items():
            path = SOURCE / name
            # Existing installation may use 0444 or 0644, never writable by
            # another UID. root_file also checks ancestor trust and hardlinks.
            mode = stat.S_IMODE(path.lstat().st_mode)
            if mode not in (0o444, 0o644):
                return False
            if hashlib.sha256(root_file(path, mode, 1024 * 1024)).hexdigest() != digest:
                return False
        for name, digest in UNIT_PINS.items():
            path = Path("/etc/systemd/system") / name
            mode = stat.S_IMODE(path.lstat().st_mode)
            if mode not in (0o444, 0o644):
                return False
            data = root_file(path, mode, 32768)
            blob = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
            if hashlib.sha1(blob).hexdigest() != digest:
                return False
        return True
    except (OSError, RuntimeError):
        return False


def accounts_idle():
    ids = {pwd.getpwnam(name).pw_uid for name in
           (RECEIVER, "prp-remote-worker-v11")}
    if os.path.lexists(SOCKET):
        return False
    for path in Path("/proc").glob("[0-9]*/status"):
        try:
            data = path.read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue
        match = re.search(r"^Uid:\s+(.+)$", data, re.M)
        if match and ids.intersection(map(int, match[1].split())):
            return False
    return True


def units_idle():
    for unit in (HANDOFF, WORKER):
        fields = cmd("/usr/bin/systemctl", "show", unit,
                     "-p", "ActiveState", "-p", "NeedDaemonReload",
                     "-p", "DropInPaths", "-p", "LoadState",
                     "-p", "FragmentPath", "-p", "User")
        props = dict(line.split("=", 1) for line in fields.splitlines())
        expected_user = RECEIVER if unit == HANDOFF else "prp-remote-worker-v11"
        if props != {"ActiveState": "inactive", "NeedDaemonReload": "no",
                     "DropInPaths": "", "LoadState": "loaded",
                     "FragmentPath": "/etc/systemd/system/" + unit,
                     "User": expected_user}:
            return False
    jobs = cmd("/usr/bin/systemctl", "list-jobs", "--no-legend", "--no-pager")
    return not any(unit in line.split() for line in jobs.splitlines()
                   for unit in (HANDOFF, WORKER))


def pending_as_receiver():
    # This branch is deliberately executed as the existing receiver, not root.
    account = pwd.getpwnam(RECEIVER)
    if os.getuid() != account.pw_uid or os.geteuid() != account.pw_uid:
        raise RuntimeError("wrong selector identity")
    if not DB.exists():
        return "IDLE"
    sys.path.insert(0, str(SOURCE))
    from executor import next_verified, service_identity
    service_identity(RECEIVER)

    class ReadOnlyLedger:
        @contextlib.contextmanager
        def _connect(self):
            with contextlib.closing(sqlite3.connect(
                    DB.as_uri() + "?mode=ro", uri=True, timeout=5)) as con:
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA query_only=ON")
                yield con

    return "READY" if next_verified(ReadOnlyLedger()) is not None else "IDLE"


def selector():
    result = cmd("/usr/sbin/runuser", "-u", RECEIVER, "--",
                 "/usr/bin/python3", "-I", "-B", SCRIPT, "--pending")
    if result not in ("READY", "IDLE"):
        raise RuntimeError("unexpected selector result")
    return result == "READY"


def dispatch_once():
    if not enabled():
        return "DISABLED"
    with maintenance_lock() as acquired:
        if not acquired:
            return "BUSY"
        if not runtime_pins():
            return "RUNTIME_DRIFT"
        if not units_idle() or not accounts_idle():
            return "BUSY"
        if not selector():
            return "IDLE"
        if not enabled() or not units_idle() or not accounts_idle():
            return "DISABLED_OR_BUSY"
        if not runtime_pins():
            return "RUNTIME_DRIFT"
        # Fixed argv. The worker independently claims an authenticated VERIFIED
        # job and validates its expiry. No shell, caller arguments or sudo path.
        cmd("/usr/bin/systemctl", "start", HANDOFF, timeout=270)
        return "HANDOFF_INVOKED"


def main():
    if sys.argv[1:] == ["--pending"]:
        print(pending_as_receiver())
    elif sys.argv[1:] == [] and os.geteuid() == 0:
        print("REX_SCHEDULER=" + dispatch_once())
    else:
        raise RuntimeError("wrong invocation")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("REX_SCHEDULER=BLOCKED_OR_UNCERTAIN", file=sys.stderr)
        sys.exit(2)
