import json
import unittest
from unittest.mock import patch, MagicMock

from host_receipt_outbox import OutboxError
from host_receipt_publisher import ReceiptPublisher, MAX_RESPONSE

BODY = "/prp-host-task-result-v1 12345678-1234-4234-8234-123456789abc YWJjZGVm"
TOKEN = "test-token-not-a-secret"


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.p = ReceiptPublisher(TOKEN)
        self.patch = patch("host_receipt_publisher.http.client.HTTPSConnection")
        self.factory = self.patch.start()
        self.addCleanup(self.patch.stop)
        self.conn = self.factory.return_value
        self.response = MagicMock()
        self.conn.getresponse.return_value.__enter__.return_value = self.response
        self.response.status = 201
        self.response.read.return_value = b'{"id":42}'

    def test_post_fixed_route(self):
        self.assertEqual(self.p.post(BODY), {"id": 42})
        self.assertEqual(self.factory.call_args.args, ("api.github.com",))
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args, ("POST", "/repos/micor-cjj-spec/matrix-prp/issues/506/comments"))
        self.assertEqual(json.loads(kwargs["body"]), {"body": BODY})
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer " + TOKEN)
        self.conn.close.assert_called_once()

    def test_lookup_fixed_route(self):
        self.response.status = 200
        self.assertEqual(self.p.lookup(42), {"id": 42})
        self.assertEqual(self.conn.request.call_args.args,
                         ("GET", "/repos/micor-cjj-spec/matrix-prp/issues/comments/42"))

    def test_reject_old_namespace_and_invalid_ids(self):
        with self.assertRaises(OutboxError):
            self.p.post(BODY.replace("host-task-result-v1", "remote-result-v11"))
        for value in (True, 0, -1, "42", 2**63):
            with self.assertRaises(OutboxError):
                self.p.lookup(value)
        self.factory.assert_not_called()

    def test_no_retry_or_redirect(self):
        for status in (301, 302, 307, 401, 403, 429, 500):
            with self.subTest(status=status):
                self.conn.reset_mock()
                self.response.status = status
                with self.assertRaises(OutboxError):
                    self.p.post(BODY)
                self.conn.request.assert_called_once()
                self.conn.close.assert_called_once()

    def test_network_exception_redacted(self):
        self.conn.request.side_effect = OSError(TOKEN)
        with self.assertRaises(OutboxError) as error:
            self.p.post(BODY)
        self.assertNotIn(TOKEN, str(error.exception))
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_invalid_json_response(self):
        for data in (b"", b"[]", b"{} garbage", b'{"id":1,"id":2}', b"x" * (MAX_RESPONSE + 1)):
            with self.subTest(length=len(data)):
                self.response.read.return_value = data
                with self.assertRaises(OutboxError):
                    self.p.post(BODY)

    def test_invalid_token(self):
        for token in (None, "x", "a" * 16 + "\n", "a" * 4097):
            with self.assertRaises(OutboxError):
                ReceiptPublisher(token)
        self.factory.assert_not_called()
