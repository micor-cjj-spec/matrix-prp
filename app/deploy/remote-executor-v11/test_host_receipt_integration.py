"""Real private SQLite and mocked HTTPS; no live endpoint or credential."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from host_receipt_outbox import COMMENT_URL, ISSUE_URL, OutboxError, ReceiptOutbox
from host_receipt_publisher import ReceiptPublisher, MAX_DISCOVERY_RESPONSE

RID = "4b7c969a-b0e0-4ae8-8d57-fd3401e41513"
BODY = "/prp-host-task-result-v1 " + RID + " YWJjZGVm"
ACTOR = {"id": 12345, "login": "test-publisher[bot]", "type": "Bot"}


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "receipt-outbox.sqlite"
        self.now = 1797145334
        self.clock = lambda: self.now
        self.box = ReceiptOutbox.initialize(self.path, self.clock)
        self.box.stage(BODY, ACTOR)
        self.pub = ReceiptPublisher("test-token-not-secret")
        p = patch("host_receipt_publisher.http.client.HTTPSConnection")
        self.factory = p.start()
        self.addCleanup(p.stop)
        self.conn = self.factory.return_value

    def comment(self, **changes):
        stamp = datetime.datetime.fromtimestamp(self.now, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return dict({"id": 42, "url": COMMENT_URL + "42", "issue_url": ISSUE_URL,
                     "body": BODY, "user": ACTOR, "created_at": stamp, "updated_at": stamp}, **changes)

    def response(self, code, value, link=None):
        response = MagicMock()
        response.status = code
        response.read.return_value = json.dumps(value).encode()
        response.getheader.return_value = link
        context = MagicMock()
        context.__enter__.return_value = response
        return context

    def recover(self):
        box = ReceiptOutbox(self.path, self.clock)
        return box.reconcile_unknown(RID, self.pub.discover, self.pub.lookup)

    def test_success_and_replay(self):
        self.conn.getresponse.return_value = self.response(201, self.comment())
        self.assertEqual(self.box.publish_once(RID, self.pub.post), 42)
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, self.pub.post)
        self.assertEqual(self.box.state(RID), ("PUBLISHED", 42))
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertEqual(self.conn.request.call_args.args[:2], ("POST", "/repos/micor-cjj-spec/matrix-prp/issues/506/comments"))

    def test_lost_post_response_unknown_id(self):
        self.conn.getresponse.side_effect = [TimeoutError(), self.response(200, [self.comment()]), self.response(200, self.comment())]
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, self.pub.post)
        self.assertEqual(self.box.state(RID), ("UNCERTAIN", None))
        self.assertEqual(self.recover(), 42)
        methods = [c.args[0] for c in self.conn.request.call_args_list]
        self.assertEqual(methods, ["POST", "GET", "GET"])
        self.assertIn("per_page=10&page=1", self.conn.request.call_args_list[1].args[1])
        self.assertEqual(self.conn.request.call_args_list[2].args[1], "/repos/micor-cjj-spec/matrix-prp/issues/comments/42")

    def test_crash_after_claim(self):
        self.box.claim(RID)
        self.conn.getresponse.side_effect = [self.response(200, [self.comment()]), self.response(200, self.comment())]
        self.assertEqual(self.recover(), 42)
        self.assertTrue(all(c.args[0] == "GET" for c in self.conn.request.call_args_list))

    def test_no_match_or_ambiguous(self):
        self.box.claim(RID)
        for values in ([], [self.comment(body="other")], [self.comment(), self.comment(id=43)]):
            self.conn.getresponse.return_value = self.response(200, values)
            with self.assertRaises(OutboxError):
                self.recover()
            self.assertEqual(self.box.state(RID), ("SENDING", None))
        self.assertEqual(self.conn.request.call_count, 3)

    def test_incomplete_page(self):
        self.box.claim(RID)
        for response in (self.response(200, [self.comment()], '<https://example.invalid>; rel="next"'), self.response(200, [self.comment()] * 10)):
            self.conn.getresponse.return_value = response
            with self.assertRaises(OutboxError):
                self.recover()
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertEqual(self.box.state(RID), ("SENDING", None))

    def test_exact_lookup_wrong_identity_or_edited(self):
        self.box.claim(RID)
        for wrong in (self.comment(user=dict(ACTOR, id=7)), self.comment(updated_at="2026-01-01T00:00:00Z"), self.comment(issue_url=ISSUE_URL+"1"), self.comment(body=BODY+"A")):
            self.conn.getresponse.side_effect = [self.response(200, [self.comment()]), self.response(200, wrong)]
            with self.assertRaises(OutboxError):
                self.recover()
        self.assertEqual(self.box.state(RID), ("SENDING", None))
        self.assertEqual(self.conn.request.call_count, 8)

    def test_invalid_discovery_response(self):
        self.box.claim(RID)
        for code, value in ((302, []), (429, []), (200, {}), (200, [None])):
            self.conn.getresponse.return_value = self.response(code, value)
            with self.assertRaises(OutboxError):
                self.recover()
        response = self.response(200, [])
        response.__enter__.return_value.read.return_value = b"x" * (MAX_DISCOVERY_RESPONSE + 1)
        self.conn.getresponse.return_value = response
        with self.assertRaises(OutboxError):
            self.recover()
        self.assertEqual(self.box.state(RID), ("SENDING", None))
        self.assertTrue(all(c.args[0] == "GET" for c in self.conn.request.call_args_list))

    def test_ready_cannot_discover(self):
        with self.assertRaises(OutboxError):
            self.recover()
        self.factory.assert_not_called()

    def test_post_metadata_mismatch(self):
        self.conn.getresponse.return_value = self.response(201, self.comment(user=dict(ACTOR, id=9)))
        with self.assertRaises(OutboxError):
            self.box.publish_once(RID, self.pub.post)
        self.assertEqual(self.box.state(RID), ("UNCERTAIN", None))
        self.assertEqual(self.conn.request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
