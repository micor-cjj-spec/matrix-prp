"""Offline capacity tests with real temporary SQLite files and no HTTP."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

import host_receipt_outbox as outbox
import test_host_receipt_integration as fixtures
from test_host_receipt_integration import ACTOR, BODY, RID


def body(i):
    return BODY.replace(RID, str(UUID(int=i, version=4)))


class ReceiptCapacity(unittest.TestCase):
    comment = fixtures.IntegrationTests.comment

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "receipt-outbox.sqlite"
        self.now = 1797145334
        self.clock = lambda: self.now
        self.box = outbox.ReceiptOutbox.initialize(self.path, self.clock)
        self.box.stage(BODY, ACTOR)

    def fill(self):
        for i in range(1, outbox.MAX_ROWS):
            self.box.stage(body(i), ACTOR)

    def test_published_frees_slot_but_keeps_identity(self):
        self.fill()
        with self.assertRaises(outbox.OutboxError):
            self.box.stage(body(300), ACTOR)
        self.box.claim(RID)
        self.box.confirm(RID, self.comment())
        self.box.stage(body(300), ACTOR)
        reopened = outbox.ReceiptOutbox(self.path, self.clock)
        self.assertEqual(reopened.stage(BODY, ACTOR), RID)
        self.assertEqual(reopened.state(RID), ("PUBLISHED", 42))
        post = Mock()
        with self.assertRaises(outbox.OutboxError):
            reopened.publish_once(RID, post)
        post.assert_not_called()
        with self.assertRaises(outbox.OutboxError):
            reopened.stage(BODY, dict(ACTOR, id=8))
        with self.assertRaises(outbox.OutboxError):
            reopened.stage(body(301), ACTOR)

    def test_expired_frees_slot_without_resurrection(self):
        self.now += outbox.MAX_AGE
        self.assertIsNone(self.box.claim(RID))
        self.fill()
        self.assertEqual(self.box.stage(BODY, ACTOR), RID)
        self.assertEqual(self.box.state(RID), ("EXPIRED", None))
        with self.assertRaises(outbox.OutboxError):
            self.box.claim(RID)

    def test_pressure_expires_only_stale_ready(self):
        self.box.claim(RID)
        other = self.box.stage(body(1), ACTOR)
        self.box.claim(other)
        self.box.uncertain(other)
        stale = self.box.stage(body(2), ACTOR)
        self.now += outbox.MAX_AGE - 1
        for i in range(3, outbox.MAX_ROWS):
            self.box.stage(body(i), ACTOR)
        with self.assertRaises(outbox.OutboxError):
            self.box.stage(body(300), ACTOR)
        self.now += 1
        self.box.stage(body(300), ACTOR)
        self.assertEqual(self.box.state(stale), ("EXPIRED", None))
        self.assertEqual(self.box.state(RID), ("SENDING", None))
        self.assertEqual(self.box.state(other), ("UNCERTAIN", None))
        with self.assertRaises(outbox.OutboxError):
            self.box.stage(body(301), ACTOR)
        self.now -= 1
        self.assertEqual(self.box.state(stale), ("EXPIRED", None))

    def test_archive_limit_rolls_back_admission_and_allows_confirmation(self):
        self.box.claim(RID)
        with patch.object(outbox, "MAX_STORE_BYTES", self.path.stat().st_size):
            large = body(500).split(" ")[0:2]
            with self.assertRaises(outbox.OutboxError):
                self.box.stage(" ".join(large) + " " + "A" * 60000, ACTOR)
            with self.assertRaises(outbox.OutboxError):
                self.box.state(large[1])
            self.assertEqual(self.box.confirm(RID, self.comment()), 42)
            self.assertEqual(self.box.stage(BODY, ACTOR), RID)

    def test_concurrent_admission_for_last_slot(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        for i in range(1, outbox.MAX_ROWS - 1):
            self.box.stage(body(i), ACTOR)
        barrier = Barrier(6)

        def admit(i):
            barrier.wait(timeout=10)
            try:
                return self.box.stage(body(i), ACTOR)
            except outbox.OutboxError:
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            accepted = [rid for rid in pool.map(admit, range(300, 306)) if rid]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(self.box.state(accepted[0]), ("READY", None))
        with self.assertRaises(outbox.OutboxError):
            self.box.stage(body(306), ACTOR)
