"""Offline fixtures. Use the actual outbox with a synthetic request ledger."""
import ast
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import Mock
import unittest

from host_receipt_outbox import OutboxError, ReceiptOutbox
import test_host_receipt_outbox as fixtures
from test_host_receipt_outbox import RID
from receipt_snapshot_review import review, review_gaps

ROOT = Path(__file__).resolve().parent
GAP = "00000000-0000-4000-8000-000000000001"
JOB = "00000000-0000-4000-8000-000000000002"


class ReviewTests(unittest.TestCase):
    comment = fixtures.OutboxTests.comment

    def setUp(self):
        fixtures.OutboxTests.setUp(self)
        self.requests = self.path.parent / "requests.sqlite"
        tree = ast.parse((ROOT / "host_task_transport.py").read_text())
        ddl, = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                and isinstance(n.value, str) and n.value.startswith("CREATE TABLE IF NOT EXISTS host_requests ")]
        with closing(sqlite3.connect(self.requests)) as db:
            db.execute(ddl)
        self.record()

    def record(self, action="submit"):
        with closing(sqlite3.connect(self.requests)) as db, db:
            db.execute("INSERT INTO host_requests VALUES (?,?,?,?,?,?,?)",
                       (RID, "fixture", 21, "job", action, "fixture", self.now))

    def check(self, expected):
        before = [p.read_bytes() for p in (self.requests, self.path)]
        self.assertEqual(review(self.requests, self.path), {RID: expected})
        self.assertEqual(before, [p.read_bytes() for p in (self.requests, self.path)])

    def test_gap(self):
        # Terminate a synthetic writer after request commit, before any stage.
        blank = self.path.parent / "blank"
        blank.mkdir(mode=0o700)
        self.path = blank / "receipt-outbox.sqlite"
        ReceiptOutbox.initialize(self.path, self.clock)
        code = """import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1])
db.execute("INSERT INTO host_requests VALUES (?,?,?,?,?,?,?)",
           (sys.argv[2], "fixture", 21, "job", sys.argv[3], "fixture", 1797145334))
db.commit()
os._exit(47)
"""
        for action in ("submit","status","result","cancel"):
            with self.subTest(action=action):
                with closing(sqlite3.connect(self.requests)) as db, db:
                    db.execute("DELETE FROM host_requests")
                child = subprocess.run([sys.executable, "-B", "-c", code, str(self.requests),
                                        RID, action], timeout=10)
                self.assertEqual(child.returncode, 47)
                self.check("missing_receipt")

    def test_ready(self):
        self.check("READY")

    def test_orphan(self):
        with closing(sqlite3.connect(self.requests)) as db, db:
            db.execute("DELETE FROM host_requests")
        self.check("orphan_receipt")

    def test_unconfirmed_not_reposted(self):
        self.box.claim(RID)
        self.check("SENDING")
        self.box.uncertain(RID)
        self.check("UNCERTAIN")
        post = Mock()
        with self.assertRaises(OutboxError):
            ReceiptOutbox(self.path, self.clock).publish_once(RID, post)
        post.assert_not_called()

    def test_published(self):
        self.box.claim(RID)
        self.box.confirm(RID, self.comment())
        self.check("PUBLISHED")

    def test_expired(self):
        self.now += 240
        self.box.claim(RID)
        self.check("EXPIRED")

    def test_inconsistent(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE receipts SET state='SENDING'")
        self.check("inconsistent")

    def test_partial_snapshot(self):
        Path(str(self.path) + "-journal").touch()
        with self.assertRaises(ValueError):
            review(self.requests, self.path)

    def test_reject_missing_db(self):
        missing = self.path.parent / "absent"
        with self.assertRaises(FileNotFoundError):
            review(missing, self.path)
        self.assertFalse(missing.exists())

    def test_repeated_wal_snapshot_review_preserves_directory(self):
        for path in (self.requests, self.path):
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        directory = self.path.parent
        before = set(directory.iterdir())
        self.assertEqual(before, {self.requests, self.path})
        for _ in range(2):
            self.check("READY")
            self.assertEqual(set(directory.iterdir()), before)

    def add_gap(self, jid, state=None):
        tree = ast.parse((ROOT / "task_grant.py").read_text())
        ddl, = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                and isinstance(n.value, str) and n.value.startswith("CREATE TABLE IF NOT EXISTS admitted_jobs ")]
        with closing(sqlite3.connect(self.requests)) as db, db:
            db.execute(ddl)
            db.execute("UPDATE host_requests SET job_id=?", (jid,))
            db.execute("INSERT INTO host_requests VALUES (?,?,?,?,?,?,?)",
                       (GAP, "other", 22, jid, "status", "fixture", self.now))
            if state is not None:
                db.execute("INSERT INTO admitted_jobs VALUES (?,?,?,?,?,?,?,?)",
                           (jid, b"binding", b"job", b"grant", state, None, b"private", self.now))

    def test_gap_without_job(self):
        self.add_gap(JOB)
        self.assertEqual(review_gaps(self.requests, self.path), {GAP: ("status", "NO_JOB_RECORD")})

    def test_multiple_gaps_share_job(self):
        self.add_gap(JOB, "RECONCILE_REQUIRED")
        other = "00000000-0000-4000-8000-000000000003"
        with closing(sqlite3.connect(self.requests)) as db, db:
            db.execute("INSERT INTO host_requests VALUES (?,?,?,?,?,?,?)",
                       (other, "third", 23, JOB, "cancel", "fixture", self.now))
        paths = (self.requests, self.path)
        before = [p.read_bytes() for p in paths]
        self.assertEqual(review_gaps(*paths), {
            GAP: ("status", "RECONCILE_REQUIRED"), other: ("cancel", "RECONCILE_REQUIRED")})
        self.assertEqual(before, [p.read_bytes() for p in paths])
        self.assertEqual(review(*paths)[RID], "READY")

    def test_gap_unknown_state_redacted(self):
        self.add_gap(JOB, "private text")
        self.assertEqual(review_gaps(self.requests, self.path), {GAP: ("status", "UNKNOWN_STATE")})

    def test_gap_bad_job_id(self):
        self.add_gap("invalid")
        with self.assertRaises(ValueError):
            review_gaps(self.requests, self.path)

    def test_gap_missing_job_table(self):
        with self.assertRaises(ValueError):
            review_gaps(self.requests, self.path)
