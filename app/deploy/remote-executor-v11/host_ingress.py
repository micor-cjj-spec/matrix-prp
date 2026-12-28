"""Review-only local admission adapter for fixed host task operations.

No live listener, SSH forced command, sudo rule, workflow, grant issuance or
root shell. Never expose this process directly to a network/SSH account.
A future independently reviewed unprivileged ingress and local admission
boundary must supply the bounded event to this trusted local adapter.
"""
import os
from pathlib import Path
import stat
import sys
import time

import host_controller as controller
from host_task_transport import RequestStore, accept
from protocol import REPOSITORY, parse, require, InvalidJob

CONFIG = controller.CONFIG
STATE = controller.STATE
LEASE = CONFIG / "admission-lease.json"
DATABASE = controller.DATABASE
MAX_EVENT = 128 * 1024
# No isolated verifier is installed. Only offline tests replace this binding.
# Never use the collector's evidence or a direct GitHub client as a fallback.
_OWNER_LOOKUP = None
IDENTITIES = (
    ("recipient.crt", 0o444, 5000),
    ("recipient.key", 0o600, 16384),
    ("signer.crt", 0o444, 5000),
    ("signer.key", 0o600, 16384),
    ("approver.crt", 0o444, 5000),
)


def read_private(path, mode, limit, uid=0):
    """Read only a fixed trusted file, never an event-supplied path."""
    controller.trusted_directory(path.parent, uid, private=True)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        actual = os.fstat(stream.fileno())
        witness = controller.private_file(path, uid, mode)
        require((actual.st_dev, actual.st_ino) == (witness.st_dev, witness.st_ino)
                and stat.S_ISREG(actual.st_mode) and actual.st_size <= limit,
                "untrusted admission file")
        raw = stream.read(limit + 1)
        require(0 < len(raw) == actual.st_size <= limit, "admission file size changed")
        return raw


def admission_enabled(clock=time.time):
    try:
        if os.path.lexists("/etc/matrix-prp-chat-shell/execution.enabled"):
            return False
        return controller.lease_valid(read_private(LEASE, 0o600, 1024), int(clock()))
    except (OSError, InvalidJob):
        return False


def identities():
    # Only this trusted local process reads keys. Never return them in a receipt
    # or forward them into the unprivileged transport.
    return tuple(read_private(CONFIG / name, mode, limit)
                 for name, mode, limit in IDENTITIES)


def request_store():
    # Verify the dedicated private store, schema and sidecars first; do not
    # initialize an unexpected database on receiving an event.
    controller.checked_store()
    return RequestStore(DATABASE)


class GuardedStore:
    def __init__(self, store, clock):
        self.store = store
        self.clock = clock

    def apply(self, req, comment_id, approver, clock):
        # Recheck independently after CMS verification and network lookup,
        # immediately before request reservation / job admission.
        require(admission_enabled(self.clock), "admission lease closed")
        return self.store.apply(req, comment_id, approver, clock)


def process_event(raw, clock=time.time):
    return _accept_event(raw, clock)


def _accept_event(raw, clock, restrict=None):
    require(admission_enabled(clock), "admission closed")
    require(type(raw) is bytes and 0 < len(raw) <= MAX_EVENT, "invalid event size")
    event = parse(raw, limit=MAX_EVENT)
    require(type(event) is dict, "invalid event")
    lookup = _OWNER_LOOKUP
    require(callable(lookup), "independent verifier unavailable")
    recipient, recipient_key, signer, signer_key, approver = identities()
    store = GuardedStore(request_store(), clock)
    if restrict is not None:
        store = restrict(store)
    return accept(event, REPOSITORY, "refs/heads/main", store,
                  recipient, recipient_key, signer, signer_key, approver,
                  lookup, clock)


def initialize_closed_store(path=DATABASE):
    """Separate explicit local setup, never called by process_event.

    Only the fixed dedicated DB, with no existing DB or SQLite sidecars.
    No credentials, lease, job, grant or external connection is created.
    An interrupted setup is reconciled rather than overwritten.
    """
    require(os.geteuid() == 0 and path == DATABASE, "fixed root setup required")
    controller.trusted_directory(CONFIG, 0, private=True)
    controller.trusted_directory(STATE, 0, private=True)
    require(not os.path.lexists(LEASE) and not os.path.lexists(controller.LEASE),
            "setup requires both leases absent")
    require(not os.path.lexists("/etc/matrix-prp-chat-shell/execution.enabled"),
            "legacy execution gate open")
    for suffix in ("", "-journal", "-wal", "-shm"):
        require(not os.path.lexists(Path(str(path) + suffix)), "existing database state")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.fsync(fd)
    finally:
        os.close(fd)
    RequestStore(path)
    controller.checked_store()
    fd = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    require(os.geteuid() == 0, "trusted local root operator required")
    os.umask(0o077)
    if sys.argv[1:] == ["--initialize-closed-store"]:
        initialize_closed_store()
        print("HOST_STORE_INITIALIZED_CLOSED=PASS")
    else:
        # Deliberately no event-reading CLI / network entrypoint.
        raise InvalidJob("no live admission entrypoint installed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("HOST_ADMISSION_BLOCKED_OR_UNCERTAIN", file=sys.stderr)
        sys.exit(2)
