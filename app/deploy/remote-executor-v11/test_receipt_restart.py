"""Local SQLite crash recovery and strict response parsing, without network."""
import os
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
import sys
from unittest.mock import Mock
import unittest

import test_host_receipt_outbox as fixtures
import test_host_receipt_publisher as publisher
from host_receipt_outbox import OutboxError, ReceiptOutbox
from test_host_receipt_outbox import BODY, RID


CHILD = """
import os, sqlite3, sys
from host_receipt_outbox import ReceiptOutbox
from test_host_receipt_outbox import OutboxTests, RID
t = OutboxTests()
t.now = int(sys.argv[2])
box = ReceiptOutbox(sys.argv[1], lambda: t.now)
connect = sqlite3.connect
class Crash(sqlite3.Connection):
    def execute(self, sql, *args, **kwargs):
        result = super().execute(sql, *args, **kwargs)
        if sql.startswith("UPDATE receipts"):
            os._exit(34)
        return result
if sys.argv[3] == "spill":
    db = connect(sys.argv[1])
    db.execute("PRAGMA cache_size=2")
    db.execute("BEGIN IMMEDIATE")
    db.execute("UPDATE receipts SET state='SENDING'")
    for i in range(50):
        db.execute("INSERT INTO receipts SELECT ?, body, digest, actor_id, actor_login, actor_type, staged, attempted, state, NULL FROM receipts WHERE id=?", (str(i), RID))
    os._exit(34)
sqlite3.connect = lambda *a, **k: connect(*a, **k, factory=Crash)
if sys.argv[3] == "claim":
    box.claim(RID)
else:
    box.confirm(RID, t.comment())
"""


class Restart(unittest.TestCase):
    setUp = fixtures.OutboxTests.setUp
    comment = fixtures.OutboxTests.comment

    def reopen(self):
        return ReceiptOutbox(self.path, self.clock)

    def crash(self, step):
        result = subprocess.run([sys.executable, "-B", "-c", CHILD, str(self.path),
                                 str(self.now), step], cwd=Path(__file__).resolve().parent,
                                timeout=15, check=False)
        self.assertEqual(result.returncode, 34)
        journal = Path(str(self.path) + "-journal")
        self.assertTrue(journal.exists())
        if step == "spill":
            self.assertNotEqual(journal.read_bytes()[:8], bytes(8))
        return journal

    def test_claim_interrupted(self):
        journal = self.crash("claim")
        box = self.reopen()
        self.assertEqual(box.state(RID), ("READY", None))
        self.assertFalse(journal.exists())
        self.assertEqual(box.claim(RID), BODY)

    def test_confirm_interrupted_does_not_resend(self):
        self.box.claim(RID)
        self.crash("confirm")
        box = self.reopen()
        self.assertEqual(box.state(RID), ("SENDING", None))
        post = Mock()
        with self.assertRaises(OutboxError):
            box.publish_once(RID, post)
        post.assert_not_called()
        self.assertEqual(box.reconcile(RID, 42, lambda _: self.comment()), 42)
        self.assertEqual(self.reopen().state(RID), ("PUBLISHED", 42))

    def test_spilled_pages_rolled_back(self):
        self.crash("spill")
        self.assertEqual(self.reopen().state(RID), ("READY", None))
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM receipts").fetchone(), (1,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])

    def test_truncated_sync_record_stays_blocked(self):
        journal = self.crash("spill")
        data = journal.read_bytes()
        sector = int.from_bytes(data[20:24], "big")
        page = int.from_bytes(data[24:28], "big")
        count = int.from_bytes(data[8:12], "big")
        end = sector + count * (page + 8)
        cuts = [sector, end - 1]
        offset = (end + sector - 1) // sector * sector
        if data[offset:offset + 8] == data[:8]:
            cuts.append(offset + sector)
        original = self.path.read_bytes()
        for cut in cuts:
            with self.subTest(cut=cut):
                journal.write_bytes(data[:cut])
                for _ in range(2):
                    with self.assertRaises(OutboxError):
                        self.reopen()
                self.assertTrue(journal.exists())
                self.assertEqual(journal.read_bytes(), data[:cut])
                self.assertEqual(self.path.read_bytes(), original)
        journal.write_bytes(data)
        self.assertEqual(self.reopen().state(RID), ("READY", None))

    def test_no_journal_inconsistent_state_stays_blocked(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE receipts SET state='SENDING' WHERE id=?", (RID,))
        for _ in range(2):
            with self.assertRaises(OutboxError):
                self.reopen()

    def test_live_writer_stays_in_control(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE receipts SET state='SENDING' WHERE id=?", (RID,))
            with self.assertRaises(OutboxError):
                self.reopen()
            self.assertTrue(db.in_transaction)
            db.rollback()
        self.assertEqual(self.reopen().state(RID), ("READY", None))

    def test_recovery_refuses_schema_drift(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unexpected (id INTEGER)")
        child = "import os,sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('UPDATE receipts SET staged=0'); os._exit(34)"
        result = subprocess.run([sys.executable, "-B", "-c", child, str(self.path)], timeout=15)
        self.assertEqual(result.returncode, 34)
        with self.assertRaises(OutboxError):
            self.reopen()

    def test_reject_untrusted_journal(self):
        journal = self.crash("claim")
        journal.chmod(0o644)
        with self.assertRaises(OutboxError):
            self.reopen()
        journal.chmod(0o600)
        other = journal.with_suffix(".saved")
        journal.rename(other)
        journal.symlink_to(other)
        with self.assertRaises(OutboxError):
            self.reopen()
        journal.unlink()
        os.link(other, journal)
        with self.assertRaises(OutboxError):
            self.reopen()

    def test_reject_unexpected_sidecars(self):
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(self.path) + suffix)
            sidecar.write_bytes(b"invalid")
            sidecar.chmod(0o600)
            with self.assertRaises(OutboxError):
                self.reopen()
            self.assertEqual(sidecar.read_bytes(), b"invalid")
            sidecar.unlink()


class StrictResponse(unittest.TestCase):
    setUp = publisher.PublisherTests.setUp

    def test_nonfinite_values(self):
        for number in (b"NaN", b"Infinity", b"-Infinity", b"1e9999"):
            with self.subTest(number=number):
                self.response.status = 200
                self.response.read.return_value = b'{"id":42,"unused":[' + number + b']}'
                with self.assertRaises(OutboxError):
                    self.p.lookup(42)

    def test_strings_and_finite_numbers(self):
        self.response.status = 200
        self.response.read.return_value = b'{"id":42,"text":"NaN","n":0.5}'
        self.assertEqual(self.p.lookup(42), {"id":42, "text":"NaN", "n":0.5})
