"""Offline regression tests for exact-ID reconciliation."""
from unittest.mock import Mock
import test_host_receipt_integration as fixtures
from test_host_receipt_integration import RID, BODY
from host_receipt_outbox import MAX_AGE, OutboxError
import unittest


class ReconciliationGuard(unittest.TestCase):
    setUp = fixtures.IntegrationTests.setUp
    comment = fixtures.IntegrationTests.comment

    def blocked(self, rid=RID, cid=42):
        lookup = Mock(return_value=self.comment())
        with self.assertRaises(OutboxError):
            self.box.reconcile(rid, cid, lookup)
        lookup.assert_not_called()

    def test_missing(self):
        self.blocked("missing")

    def test_ready(self):
        self.blocked()

    def test_expired(self):
        self.now += MAX_AGE
        self.assertIsNone(self.box.claim(RID))
        self.blocked()

    def test_published_other_id(self):
        self.box.claim(RID)
        self.box.confirm(RID, self.comment())
        self.blocked(cid=43)

    def test_recheck_same_id(self):
        self.box.claim(RID)
        self.box.confirm(RID, self.comment())
        lookup = Mock(return_value=self.comment())
        self.assertEqual(self.box.reconcile(RID, 42, lookup), 42)
        lookup.assert_called_once_with(42)

    def test_state_changes_during_lookup(self):
        self.assertEqual(self.box.claim(RID), BODY)
        def lookup(cid):
            self.box.confirm(RID, self.comment())
            return self.comment(id=cid, url=self.comment()["url"][:-2] + str(cid))
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 43, lookup)
        self.assertEqual(self.box.state(RID), ("PUBLISHED", 42))

    def test_bad_calendar_date(self):
        self.box.claim(RID)
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 42, lambda _: self.comment(created_at="2026-02-30T00:00:00Z"))
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_bad_update_time(self):
        self.box.claim(RID)
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 42, lambda _: self.comment(updated_at="2026-01-01T25:00:00Z"))
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_clock_skew_limit(self):
        self.box.claim(RID)
        self.now -= 15
        self.assertEqual(self.box.reconcile(RID, 42, lambda _: self.comment()), 42)

    def test_outside_clock_skew(self):
        self.box.claim(RID)
        self.now -= 16
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 42, lambda _: self.comment())
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_delayed_claim_does_not_extend_confirmation_window(self):
        self.now += MAX_AGE - 1
        self.box.claim(RID)
        timely = self.comment()
        self.now += 1
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 42, lambda _: self.comment())
        self.assertEqual(self.box.state(RID), ("SENDING", None))
        self.now += MAX_AGE
        self.assertEqual(self.box.reconcile(RID, 42, lambda _: timely), 42)

    def test_late_comment(self):
        self.box.claim(RID)
        self.now += MAX_AGE + 1
        with self.assertRaises(OutboxError):
            self.box.reconcile(RID, 42, lambda _: self.comment())
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_timeout_then_reopen(self):
        post = Mock(side_effect=TimeoutError)
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, post)
        reopened = type(self.box)(self.path, self.clock)
        self.assertEqual(reopened.state(RID), ("UNCERTAIN", None))
        with self.assertRaises(OutboxError):
            reopened.publish_once(RID, post)
        post.assert_called_once_with(BODY)
        original = self.comment()
        self.now += MAX_AGE + 1
        self.assertEqual(reopened.reconcile(RID, 42, lambda _: original), 42)
        self.assertEqual(self.box.state(RID), ("PUBLISHED", 42))

    def test_process_exit_after_claim(self):
        import subprocess
        import sys
        from pathlib import Path
        code = """
import os, sys
from host_receipt_outbox import ReceiptOutbox
box = ReceiptOutbox(sys.argv[1], lambda: int(sys.argv[2]))
body = box.claim(sys.argv[3])
os._exit(31 if body else 32)
"""
        child = subprocess.run([sys.executable, "-B", "-c", code, str(self.path),
                                str(self.now), RID], cwd=Path(__file__).resolve().parent,
                               timeout=10, check=False)
        self.assertEqual(child.returncode, 31)
        reopened = type(self.box)(self.path, self.clock)
        self.assertEqual(reopened.state(RID), ("SENDING", None))
        post = Mock()
        with self.assertRaises(OutboxError):
            reopened.publish_once(RID, post)
        post.assert_not_called()
