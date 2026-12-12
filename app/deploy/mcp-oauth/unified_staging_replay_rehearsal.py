"""Disposable SQLite replay rehearsal for the #533 review-only contract.

Reuses the P3 transaction pattern (private temp root, fixed filename,
BEGIN IMMEDIATE, commit before return). No real approvals or execution.
Deleting/restoring this scratch file resets the simulated history.
"""
import os
import sqlite3
import stat
import tempfile
from pathlib import Path

from unified_staging_review_contract import (
    MODE, TARGET_HASH, positive, require, review, sha256,
)

APP_ID = 0x50523533
MAX_ROWS = 128
FILENAME = "prp533-replay-rehearsal.sqlite3"
SCHEMA = """CREATE TABLE consumed (
nonce TEXT PRIMARY KEY NOT NULL,
comment_id INTEGER UNIQUE NOT NULL,
binding TEXT NOT NULL,
consumed_at INTEGER NOT NULL
)"""
CLOCK = """CREATE TABLE clock (
id INTEGER PRIMARY KEY CHECK(id=1),
last_time INTEGER NOT NULL
)"""


def scratch_path(directory):
    root = Path(tempfile.gettempdir()).resolve()
    path = Path(directory)
    require(not path.is_symlink(), "NOT_PRIVATE_SCRATCH")
    path = path.resolve(strict=True)
    meta = path.stat()
    require(path.parent == root and path.name.startswith("prp533-rehearsal-")
            and stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.getuid()
            and not meta.st_mode & 0o077, "NOT_PRIVATE_SCRATCH")
    db = path / FILENAME
    for candidate in (db, Path(str(db) + "-journal"), Path(str(db) + "-wal"),
                      Path(str(db) + "-shm")):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077,
                "UNSAFE_SCRATCH_FILE")
    return db


class ReplayRehearsal:
    """Only scratch state. No callback, executor, network or approval issuer."""
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = scratch_path(self.directory)
        # Exclusive first creation keeps the database private even with a
        # permissive process umask. The SQLite transaction initializes it.
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY |
                         os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)

    def consume(self, bundle, now):
        require(scratch_path(self.directory) == self.path, "SCRATCH_CHANGED")
        require(positive(now), "INVALID_CLOCK")
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("BEGIN IMMEDIATE")
            app = conn.execute("PRAGMA application_id").fetchone()[0]
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if app == 0:
                require(version == 0 and not conn.execute(
                    "SELECT name FROM sqlite_master").fetchall(), "FOREIGN_DATABASE")
                conn.execute("PRAGMA application_id=" + str(APP_ID))
                conn.execute("PRAGMA user_version=1")
                conn.execute(SCHEMA)
                conn.execute(CLOCK)
                conn.execute("INSERT INTO clock VALUES(1,0)")
            require(conn.execute("PRAGMA application_id").fetchone()[0] == APP_ID
                    and conn.execute("PRAGMA user_version").fetchone()[0] == 1,
                    "FOREIGN_DATABASE")
            # Refuse unexpected schema objects, including triggers and views.
            definitions = conn.execute(
                "SELECT type,name,sql FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_autoindex_%' ORDER BY name"
            ).fetchall()
            require(definitions == [("table", "clock", CLOCK),
                                    ("table", "consumed", SCHEMA)],
                    "SCHEMA_MISMATCH")
            clocks = conn.execute("SELECT id,last_time FROM clock").fetchall()
            require(len(clocks) == 1 and clocks[0][0] == 1
                    and type(clocks[0][1]) is int
                    and 0 <= clocks[0][1] <= now, "CLOCK_REWIND_OR_CORRUPTION")
            rows = conn.execute(
                "SELECT nonce,comment_id,binding,consumed_at FROM consumed "
                "LIMIT ?", (MAX_ROWS + 1,)).fetchall()
            require(len(rows) < MAX_ROWS, "REHEARSAL_FULL")
            require(all(type(n) is str and len(n) == 32
                        and all(c in "0123456789abcdef" for c in n)
                        and positive(cid) and sha256(binding)
                        and positive(at) and at <= clocks[0][1]
                        for n, cid, binding, at in rows), "INVALID_LEDGER")
            report = review(bundle, now, (row[0] for row in rows))
            require(report["consistent"], report["reason"])
            req = bundle["request"]
            require(req["comment_id"] not in {row[1] for row in rows},
                    "COMMENT_ALREADY_CONSUMED")
            conn.execute("INSERT INTO consumed VALUES (?,?,?,?)",
                         (req["nonce"], req["comment_id"],
                          report["binding_sha256"], now))
            conn.execute("UPDATE clock SET last_time=? WHERE id=1", (now,))
            conn.execute("COMMIT")
            return {**report, "state": "SIMULATED_CONSUMED",
                    "target_hash": TARGET_HASH, "mode": MODE}
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
