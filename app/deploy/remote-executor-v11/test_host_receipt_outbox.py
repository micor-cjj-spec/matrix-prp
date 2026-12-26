import datetime
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from host_receipt_outbox import COMMENT_URL, ISSUE_URL, OutboxError, ReceiptOutbox


RID = "4b7c969a-b0e0-4ae8-8d57-fd3401e41513"
BODY = "/prp-host-task-result-v1 " + RID + " YWJjZGVm"
ACTOR = {"id": 12345, "login": "test-publisher[bot]", "type": "Bot"}


class OutboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "receipt-outbox.sqlite"
        self.now = 1797145334
        self.clock = lambda: self.now
        self.box = ReceiptOutbox.initialize(self.path, self.clock)
        self.box.stage(BODY, ACTOR)

    def comment(self, **override):
        stamp = datetime.datetime.fromtimestamp(self.now, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return dict({"id": 42, "url": COMMENT_URL + "42", "issue_url": ISSUE_URL,
                     "body": BODY, "user": ACTOR, "created_at": stamp, "updated_at": stamp}, **override)

    def test_idempotent_stage_and_conflict(self):
        self.assertEqual(self.box.stage(BODY, ACTOR), RID)
        for body, actor in ((BODY + "YWJj", ACTOR), (BODY, dict(ACTOR, id=7))):
            with self.assertRaises(OutboxError):
                self.box.stage(body, actor)
        with self.assertRaises(OutboxError):
            self.box.stage(BODY.replace("host-task-result-v1", "remote-result-v11"), ACTOR)

    def test_publish_and_no_repeat(self):
        posts = []
        self.assertEqual(self.box.publish_once(RID, lambda b: posts.append(b) or self.comment()), 42)
        self.assertEqual(ReceiptOutbox(self.path, self.clock).state(RID), ("PUBLISHED", 42))
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, lambda b: posts.append(b))
        self.assertEqual(posts, [BODY])

    def test_lost_response_and_reconcile(self):
        def lost(_):
            raise TimeoutError()
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, lost)
        reopened = ReceiptOutbox(self.path, self.clock)
        self.assertEqual(reopened.state(RID), ("UNCERTAIN", None))
        with self.assertRaises(OutboxError):
            reopened.publish_once(RID, self.fail)
        with self.assertRaises(OutboxError):
            reopened.reconcile(RID, 42, lambda _: None)
        self.assertEqual(reopened.reconcile(RID, 42, lambda _: self.comment()), 42)
        self.assertEqual(reopened.reconcile(RID, 42, lambda _: self.comment()), 42)

    def test_crash_after_claim(self):
        self.assertEqual(self.box.claim(RID), BODY)
        reopened = ReceiptOutbox(self.path, self.clock)
        self.assertEqual(reopened.state(RID), ("SENDING", None))
        with self.assertRaises(OutboxError):
            reopened.publish_once(RID, self.fail)
        self.assertEqual(reopened.reconcile(RID, 42, lambda _: self.comment()), 42)

    def test_wrong_metadata(self):
        self.box.claim(RID)
        for wrong in ({"user": dict(ACTOR, id=8)}, {"body": BODY + "A"},
                      {"issue_url": ISSUE_URL + "1"}, {"url": COMMENT_URL + "7"},
                      {"updated_at": "2026-01-01T00:00:00Z"}):
            with self.assertRaises(OutboxError):
                self.box.reconcile(RID, 42, lambda _: self.comment(**wrong))
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_expired_never_posts(self):
        self.now += 240
        self.assertIsNone(self.box.publish_once(RID, self.fail))
        self.assertEqual(self.box.state(RID), ("EXPIRED", None))

    def test_schema_drift(self):
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("CREATE TABLE extra (id INTEGER)")
        with self.assertRaises(OutboxError):
            ReceiptOutbox(self.path, self.clock)
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, self.fail)

    def test_no_implicit_setup_or_overwrite(self):
        with self.assertRaises(FileExistsError):
            ReceiptOutbox.initialize(self.path, self.clock)
        self.path.chmod(0o644)
        with self.assertRaises(OutboxError):
            ReceiptOutbox(self.path, self.clock)


if __name__ == "__main__":
    unittest.main()
