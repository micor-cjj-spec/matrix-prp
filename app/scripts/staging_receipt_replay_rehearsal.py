"""Offline transaction rehearsal; no authentication or release authority.

Caller supplies *already reviewed* nonce/digest pairs. This primitive does not
validate signatures, establish trusted time, or consume a real release approval.
Never use this disposable ledger as a production trust or replay store.
"""
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing
from pathlib import Path

NAME = "receipt-replay.sqlite3"
PREFIX = "prp-receipt-replay-"
MAX_ROWS = 4096
SCHEMA = 0x50525034


def _path(directory):
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("INVALID_REHEARSAL_DIRECTORY")
    directory = directory.resolve(strict=True)
    st = directory.stat()
    if (directory.parent != Path(tempfile.gettempdir()).resolve() or
            not directory.name.startswith(PREFIX) or not directory.is_dir() or
            st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077):
        raise ValueError("INVALID_REHEARSAL_DIRECTORY")
    return directory / NAME


def _connect(path):
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or
            st.st_nlink != 1 or stat.S_IMODE(st.st_mode) & 0o077):
        raise ValueError("INVALID_REHEARSAL_FILE")
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True,
                         timeout=5, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        return db
    except BaseException:
        db.close()
        raise


def create(directory):
    """Explicit one-time creation; never silently recreate a missing ledger."""
    path = _path(directory)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    with closing(_connect(path)) as db:
        db.executescript(f"""BEGIN IMMEDIATE;
            PRAGMA application_id={SCHEMA};
            CREATE TABLE clock (id INTEGER PRIMARY KEY CHECK(id=1), now INTEGER NOT NULL);
            INSERT INTO clock VALUES (1,0);
            CREATE TABLE consumed (nonce TEXT PRIMARY KEY, digest TEXT NOT NULL);
            COMMIT;""")


def reserve(directory, pairs, now):
    """Atomically reserve six distinct reviewed nonces, globally across bundles.

    No expiry purge or reset. A replay or malformed batch consumes nothing.
    A caller-supplied clock is useful for rehearsal, not a real trust source.
    """
    if type(now) is not int or not 0 < now <= 2**53-1:
        raise ValueError("INVALID_CLOCK")
    if not isinstance(pairs, (list, tuple)) or len(pairs) != 6:
        raise ValueError("INVALID_BATCH")
    rows = []
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("INVALID_BATCH")
        nonce, digest = pair
        if (type(nonce) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{16,96}", nonce) or
                type(digest) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            raise ValueError("INVALID_BATCH")
        rows.append((nonce, digest))
    if len({n for n, _ in rows}) != 6:
        raise ValueError("DUPLICATE_NONCE_IN_BATCH")
    with closing(_connect(_path(directory))) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("PRAGMA application_id").fetchone() != (SCHEMA,):
                raise ValueError("WRONG_LEDGER")
            old = db.execute("SELECT now FROM clock WHERE id=1").fetchone()
            if old is None or now < old[0]:
                raise ValueError("CLOCK_REWOUND_OR_MISSING")
            if db.execute("SELECT count(*) FROM consumed").fetchone()[0] + 6 > MAX_ROWS:
                raise ValueError("LEDGER_FULL")
            try:
                db.executemany("INSERT INTO consumed VALUES (?,?)", rows)
            except sqlite3.IntegrityError as exc:
                raise ValueError("NONCE_REPLAY") from exc
            db.execute("UPDATE clock SET now=? WHERE id=1", (now,))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    return {"state": "REHEARSAL_RESERVED", "reserved": 6,
            "source_authenticated": False, "trusted_clock": False,
            "durable_replay_protection": False, "release_eligible": False,
            "deployment_authorized": False, "production_authorized": False,
            "live_verified": False}
