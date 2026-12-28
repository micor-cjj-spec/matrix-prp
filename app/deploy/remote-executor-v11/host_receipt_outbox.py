"""Review-only durable host-task receipt publication state machine.

Not installed or invoked by the host controller. No network, token, CLI,
listener, root operation, or automatic retry. The trusted caller must stage
only the signed/encrypted output of host_task_transport.accept(). A separate
reviewed private store and publisher identity are required for live use.
"""
import base64
import contextlib
from dataclasses import dataclass, field
import datetime
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import uuid


ISSUE_URL = "https://api.github.com/repos/micor-cjj-spec/matrix-prp/issues/506"
COMMENT_URL = "https://api.github.com/repos/micor-cjj-spec/matrix-prp/issues/comments/"
REPLY = re.compile(r"/prp-host-task-result-v1 ([0-9a-f-]{36}) ([A-Za-z0-9_-]{8,60000})")
DDL = """CREATE TABLE receipts (id TEXT PRIMARY KEY, body TEXT NOT NULL,
 digest TEXT NOT NULL, actor_id INTEGER NOT NULL, actor_login TEXT NOT NULL,
 actor_type TEXT NOT NULL, staged INTEGER NOT NULL, attempted INTEGER,
 state TEXT NOT NULL CHECK(state IN ('READY','SENDING','UNCERTAIN','PUBLISHED','EXPIRED')),
 comment_id INTEGER UNIQUE)"""
# Terminal rows remain in the same table for replay checks and audit.
# Bound new admissions separately from updates to previously accepted work.
MAX_ROWS = 256  # active receipts
MAX_STORE_BYTES = 16 * 1024 * 1024  # SQLite pages, excluding transient journal
MAX_AGE = 240


class OutboxError(ValueError):
    pass


@dataclass(frozen=True)
class ReceiptClaim:
    """Committed handoff data. Never log the encrypted body."""
    body: str = field(repr=False)
    digest: str
    staged: int


def need(ok):
    if not ok:
        raise OutboxError("receipt publication blocked or uncertain")


def receipt_id(body):
    need(type(body) is str and len(body) <= 62000)
    m = REPLY.fullmatch(body)
    need(m is not None)
    try:
        u = uuid.UUID(m[1])
        raw = base64.b64decode(m[2] + "=" * (-len(m[2]) % 4), altchars=b"-_", validate=True)
    except ValueError as exc:
        raise OutboxError("invalid receipt encoding") from exc
    need(u.version == 4 and str(u) == m[1] and raw and
         base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") == m[2])
    return m[1]


def actor_tuple(actor):
    need(type(actor) is dict and type(actor.get("id")) is int and
         0 < actor["id"] < 2**63 and type(actor.get("login")) is str and
         re.fullmatch(r"[A-Za-z0-9-]{1,39}(?:\[bot\])?", actor["login"]) and
         actor.get("type") in ("User", "Bot"))
    return actor["id"], actor["login"], actor["type"]


def timestamp(value):
    need(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    try:
        return int(datetime.datetime.fromisoformat(value[:-1] + "+00:00").timestamp())
    except (ValueError, OverflowError, OSError):
        raise OutboxError("invalid receipt timestamp") from None


def schema(con):
    rows = con.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name LIMIT 5").fetchall()
    need(rows == [("index", "sqlite_autoindex_receipts_1", "receipts", None),
                  ("index", "sqlite_autoindex_receipts_2", "receipts", None),
                  ("table", "receipts", "receipts", DDL)])


def check_startup(con):
    # Recheck even if an earlier SQLite recovery consumed the journal before
    # detecting corruption. Never assume a missing sidecar proves health.
    need(con.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    need(con.execute("""
        SELECT 1 FROM receipts
        WHERE (state IN ('READY', 'EXPIRED')) != (attempted IS NULL)
           OR (state = 'PUBLISHED') != (comment_id IS NOT NULL)
        LIMIT 1
    """).fetchone() is None)


def check_journal_extents(fd, size):
    # Validate declared lengths only. SQLite owns page validation and rollback.
    offset = 0
    geometry = None
    while True:
        header = os.pread(fd, 28, offset)
        need(len(header) == 28)
        sector = int.from_bytes(header[20:24], "big")
        page = int.from_bytes(header[24:28], "big")
        need(all(512 <= n <= 65536 and n & (n - 1) == 0 for n in (sector, page)))
        need(geometry is None or geometry == (sector, page))
        geometry = (sector, page)
        need(offset + sector <= size)
        if header[:12] == bytes(12):
            return  # unsynced tail
        need(header[:8] == bytes.fromhex("d9d505f920a163d7"))
        count = int.from_bytes(header[8:12], "big")
        need(0 < count < 0xffffffff)
        end = offset + sector + count * (page + 8)
        need(end <= size)
        offset = (end + sector - 1) // sector * sector
        if offset >= size:
            return


class ReceiptOutbox:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        journal = Path(str(self.path) + "-journal")
        if os.path.lexists(journal):
            self._recover(journal)
        self._private()
        with self._connect(readonly=True) as con:
            check_startup(con)

    def _recover(self, journal):
        # Startup only. SQLite owns rollback and cleanup. Never unlink a journal.
        self._private(recovering=True)
        info = journal.lstat()
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
             info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)
        fd = os.open(journal, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            need(os.path.samestat(info, os.fstat(fd)))
            check_journal_extents(fd, info.st_size)
        finally:
            os.close(fd)
        try:
            with contextlib.closing(sqlite3.connect(self.path.as_uri() + "?mode=rw",
                                                    uri=True, timeout=0)) as con, con:
                con.execute("PRAGMA trusted_schema=OFF")
                con.execute("PRAGMA synchronous=FULL")
                con.execute("BEGIN EXCLUSIVE")
                need(con.execute("PRAGMA journal_mode").fetchone() == ("delete",))
                schema(con)
                check_startup(con)
                # A pre-sync crash can leave a cold journal. A same-value header
                # write lets SQLite retire it under lock without changing rows.
                if os.path.lexists(journal):
                    need(con.execute("PRAGMA user_version").fetchone() == (0,))
                    con.execute("PRAGMA user_version=0")
        except sqlite3.Error:
            raise OutboxError("receipt store recovery unavailable") from None

    def _private(self, exists=True, *, recovering=False):
        need(self.path.is_absolute() and self.path.name == "receipt-outbox.sqlite")
        parent = self.path.parent.lstat()
        need(stat.S_ISDIR(parent.st_mode) and parent.st_uid == os.geteuid() and
             stat.S_IMODE(parent.st_mode) == 0o700 and self.path.parent.resolve() == self.path.parent)
        for suffix in (("-wal", "-shm") if recovering else ("-wal", "-shm", "-journal")):
            need(not os.path.lexists(str(self.path) + suffix))
        if exists:
            info = self.path.lstat()
            need(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
                 info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)

    @classmethod
    def initialize(cls, path, clock=time.time):
        # Explicit setup only. Never silently create or migrate an existing store.
        self = cls.__new__(cls)
        self.path, self.clock = Path(path), clock
        self._private(exists=False)
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self._connect(verify=False) as con:
            con.execute(DDL)
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return cls(path, clock)

    @contextlib.contextmanager
    def _connect(self, readonly=False, verify=True):
        self._private()
        uri = self.path.as_uri()
        if not readonly and verify:
            with self._connect(readonly=True) as reader:
                schema(reader)
        with contextlib.closing(sqlite3.connect(uri + ("?mode=ro" if readonly else "?mode=rw"),
                                                uri=True, timeout=5)) as con, con:
            con.execute("PRAGMA trusted_schema=OFF")
            if readonly:
                con.execute("PRAGMA query_only=ON")
            else:
                con.execute("PRAGMA synchronous=FULL")
                con.execute("BEGIN IMMEDIATE")
            if verify:
                schema(con)
            yield con

    @staticmethod
    def _check_size(con):
        pages = con.execute("PRAGMA page_count").fetchone()[0]
        size = con.execute("PRAGMA page_size").fetchone()[0]
        need(pages * size <= MAX_STORE_BYTES)

    def check_ready(self):
        """Reject a known full or unavailable store before pilot admission.

        This is a preflight only. Stage rechecks capacity under its write lock.
        """
        with self._connect(readonly=True) as con:
            self._check_size(con)
            active, = con.execute(
                "SELECT count(*) FROM receipts WHERE state IN ('SENDING', 'UNCERTAIN') "
                "OR (state='READY' AND staged>?)", (int(self.clock()) - MAX_AGE,)
            ).fetchone()
            need(active < MAX_ROWS)

    def stage(self, body, publisher):
        rid = receipt_id(body)
        actor = actor_tuple(publisher)
        md = hashlib.sha256(body.encode("ascii")).hexdigest()
        with self._connect() as con:
            row = con.execute("SELECT body,digest,actor_id,actor_login,actor_type FROM receipts WHERE id=?", (rid,)).fetchone()
            if row is not None:
                need(row == (body, md, *actor))
            else:
                # BEGIN IMMEDIATE serializes reclamation, admission and claim.
                now = int(self.clock())
                active = "SELECT count(*) FROM receipts WHERE state NOT IN ('PUBLISHED','EXPIRED')"
                if con.execute(active).fetchone()[0] >= MAX_ROWS:
                    # Never expire an attempted send, even if its outcome is old.
                    con.execute("UPDATE receipts SET state='EXPIRED' WHERE state='READY' "
                                "AND attempted IS NULL AND staged<=?", (now - MAX_AGE,))
                    need(con.execute(active).fetchone()[0] < MAX_ROWS)
                con.execute("INSERT INTO receipts VALUES (?,?,?,?,?,?,?,NULL,'READY',NULL)",
                            (rid, body, md, *actor, now))
                # Include the pending insert. Roll back on overflow, never evict
                # history or prevent confirmation of an already claimed receipt.
                self._check_size(con)
        return rid

    def state(self, rid):
        with self._connect(readonly=True) as con:
            row = con.execute("SELECT state,comment_id FROM receipts WHERE id=?", (rid,)).fetchone()
            need(row is not None)
            return row

    def claim(self, rid, *, expected_publisher=None):
        actor = None if expected_publisher is None else actor_tuple(expected_publisher)
        claimed = self._claim(rid, actor)
        return None if claimed is None else claimed.body

    def claim_with_metadata(self, rid, *, expected_publisher):
        """Require a local publisher pin and preserve the original expiry window."""
        return self._claim(rid, actor_tuple(expected_publisher))

    def _claim(self, rid, actor):
        # The claim commits before any external publication. A crashed SENDING
        # claim is never re-sent, even if no remote comment can be located.
        with self._connect() as con:
            row = con.execute("SELECT body,digest,staged,state,actor_id,actor_login,actor_type "
                              "FROM receipts WHERE id=?", (rid,)).fetchone()
            need(row is not None and row[3] == "READY")
            if actor is not None:
                need(row[4:] == actor)
            body, md, staged = row[:3]
            need(type(staged) is int and staged > 0)
            need(receipt_id(body) == rid and hashlib.sha256(body.encode("ascii")).hexdigest() == md)
            now = int(self.clock())
            if not staged <= now < staged + MAX_AGE:
                con.execute("UPDATE receipts SET state='EXPIRED' WHERE id=?", (rid,))
                return None
            con.execute("UPDATE receipts SET state='SENDING',attempted=? WHERE id=?", (now, rid))
            return ReceiptClaim(body, md, staged)

    def uncertain(self, rid):
        with self._connect() as con:
            con.execute("UPDATE receipts SET state='UNCERTAIN' WHERE id=? AND state='SENDING'", (rid,))

    def confirm(self, rid, comment):
        # Metadata must come from the trusted publisher's 201 response or a
        # separate fixed-route GitHub API read; not a user-supplied JSON blob.
        with self._connect() as con:
            row = con.execute("""SELECT body,digest,actor_id,actor_login,actor_type,
                                  attempted,state,comment_id,staged FROM receipts WHERE id=?""",
                              (rid,)).fetchone()
            need(row is not None and row[6] in ("SENDING", "UNCERTAIN", "PUBLISHED"))
            body, md, aid, login, kind, attempted, state, previous, staged = row
            need(type(staged) is int and type(attempted) is int
                 and 0 < staged <= attempted < staged + MAX_AGE)
            need(receipt_id(body) == rid and hashlib.sha256(body.encode("ascii")).hexdigest() == md)
            need(type(comment) is dict and type(comment.get("id")) is int and 0 < comment["id"] < 2**63 and
                 comment.get("url") == COMMENT_URL + str(comment["id"]) and
                 comment.get("issue_url") == ISSUE_URL and comment.get("body") == body and
                 actor_tuple(comment.get("user")) == (aid, login, kind))
            created = timestamp(comment.get("created_at"))
            need(created == timestamp(comment.get("updated_at")) and
                 attempted - 15 <= created <= int(self.clock()) + 15
                 and created < staged + MAX_AGE)
            need(previous is None or previous == comment["id"])
            con.execute("UPDATE receipts SET state='PUBLISHED',comment_id=? WHERE id=?", (comment["id"], rid))
        return comment["id"]

    def publish_once(self, rid, post, *, expected_publisher=None):
        # The separately reviewed adapter owns the fixed URL and credentials.
        # It must return authentic 201 metadata or raise. No retry is permitted.
        body = self.claim(rid, expected_publisher=expected_publisher)
        if body is None:
            return None
        try:
            return self.confirm(rid, post(body))
        except Exception:
            self.uncertain(rid)
            raise OutboxError("publication uncertain; reconcile, do not resend") from None

    def reconcile(self, rid, comment_id, lookup):
        # An exact independently fetched comment can settle an uncertain send.
        # Not found, mismatched, or missing ID never authorizes another POST.
        need(type(comment_id) is int and 0 < comment_id < 2**63)
        # Reject ineligible reads locally. confirm() rechecks after network I/O.
        state, previous = self.state(rid)
        need(state in ("SENDING", "UNCERTAIN", "PUBLISHED"))
        need(previous is None or previous == comment_id)
        comment = lookup(comment_id)
        need(type(comment) is dict and comment.get("id") == comment_id)
        return self.confirm(rid, comment)

    def reconcile_unknown(self, rid, discover, lookup):
        """Discover once from a bounded, trusted API read; never POST again."""
        with self._connect(readonly=True) as con:
            row = con.execute("SELECT body,digest,attempted,state FROM receipts WHERE id=?", (rid,)).fetchone()
            need(row is not None and row[3] in ("SENDING", "UNCERTAIN"))
            body, md, attempted, _ = row
            need(receipt_id(body) == rid and hashlib.sha256(body.encode("ascii")).hexdigest() == md)
            need(type(attempted) is int and attempted > 15)
        comments = discover(attempted - 15)
        need(type(comments) is list and len(comments) < 10 and all(type(c) is dict for c in comments))
        matches = [c for c in comments if c.get("body") == body]
        need(len(matches) == 1)
        return self.reconcile(rid, matches[0].get("id"), lookup)
