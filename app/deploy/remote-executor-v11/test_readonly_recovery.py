"""Offline host.info recovery with real CMS, SQLite and uname; synthetic GitHub only."""
from contextlib import nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import host_controller as controller
import host_task_transport as transport
from host_receipt_outbox import COMMENT_URL, ISSUE_URL, OutboxError, ReceiptOutbox
from host_receipt_publisher import ReceiptPublisher
from protocol import InvalidJob
from receipt_snapshot_review import review, review_gaps
import test_host_task_transport as fixtures
from test_host_receipt_outbox import ACTOR


class ReadOnlyRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class LocalTransport(fixtures.TransportTests):
            pass
        cls.fixture = LocalTransport
        cls.addClassCleanup(LocalTransport.doClassCleanups)
        LocalTransport.setUpClass()

    def setUp(self):
        self.fx = self.fixture()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.ledger = Path(self.fx.store.path)
        self.path = self.ledger.with_name("receipt-outbox.sqlite")
        self.box = ReceiptOutbox.initialize(self.path, self.fx.clock)
        for target in ("socket.socket.connect", "host_ops._systemctl", "host_records.operate"):
            guard = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)

    def receive(self, request):
        return self.fx.admit_fixture(*self.fx.acquire_fixture(request))

    def dispatch(self, enabled=(True, True, True)):
        with patch.object(controller, "checked_store", return_value=self.fx.store.grants), \
                patch.object(controller, "enabled", side_effect=enabled), \
                patch.object(controller, "locked", return_value=nullcontext(True)):
            return controller.dispatch_once(self.fx.clock)

    def open(self, body, req):
        return transport.open_response(body, req, self.fx.keys["reply"][1],
                                       self.fx.keys["signer"][0], self.fx.now)

    def test_restart_after_execution_without_staged_receipt(self):
        req = self.fx.request()
        self.assertEqual(self.open(self.receive(req), req)["state"], "QUEUED")
        with patch("host_ops.os.uname", wraps=os.uname) as read:
            self.assertEqual(self.dispatch(), "JOB_SUCCEEDED")
            self.fx.store = transport.RequestStore(self.ledger)
            self.assertEqual(self.dispatch(), "IDLE")
            read.assert_called_once_with()
        self.assertEqual(review_gaps(self.ledger, self.path),
                         {req["requestId"]: ("submit", "SUCCEEDED")})
        with self.assertRaises(InvalidJob):
            self.receive(req)
        self.fx.now = self.fx.grant["expiresAt"] + 1
        status = self.fx.request("status", req)
        reply = self.open(self.receive(status), status)
        self.assertEqual((reply["state"], reply["result"]), ("SUCCEEDED", None))
        result = self.fx.request("result", req)
        body = self.receive(result)
        rid = self.box.stage(body, ACTOR)
        self.assertEqual(rid, result["requestId"])
        reply = self.open(body, result)
        info = os.uname()
        self.assertEqual(reply["result"]["exitCode"], 0)
        self.assertEqual(json.loads(reply["result"]["summary"]),
                         {"system": info.sysname, "release": info.release, "machine": info.machine})
        self.assertEqual(self.dispatch(), "IDLE")

    def test_lost_publication_response_reconciles_without_second_post(self):
        req = self.fx.request()
        self.receive(req)
        self.assertEqual(self.dispatch(), "JOB_SUCCEEDED")
        query = self.fx.request("result", req)
        body = self.receive(query)
        rid = self.box.stage(body, ACTOR)
        publisher = ReceiptPublisher("synthetic-offline-test")
        stamp = datetime.fromtimestamp(self.fx.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        comment = dict(id=42, url=COMMENT_URL + "42", issue_url=ISSUE_URL, user=ACTOR,
                       body=body, created_at=stamp, updated_at=stamp)

        def response(payload):
            res = Mock(status=200)
            res.getheader.return_value = None
            res.read.return_value = json.dumps(payload).encode()
            return nullcontext(res)

        with patch("host_receipt_publisher.http.client.HTTPSConnection") as https:
            conn = https.return_value
            conn.getresponse.side_effect = [TimeoutError(), response([comment]), response(comment)]
            with self.assertRaises(OutboxError):
                self.box.publish_once(rid, publisher.post)
            self.box = ReceiptOutbox(self.path, self.fx.clock)
            self.assertEqual(self.box.state(rid), ("UNCERTAIN", None))
            with self.assertRaises(OutboxError):
                self.box.publish_once(rid, publisher.post)
            self.assertEqual(self.box.reconcile_unknown(rid, publisher.discover, publisher.lookup), 42)
            calls = conn.request.call_args_list
            self.assertEqual([c.args[0] for c in calls], ["POST", "GET", "GET"])
            self.assertEqual(json.loads(calls[0].kwargs["body"]), {"body": body})
        self.assertEqual(review(self.ledger, self.path)[rid], "PUBLISHED")
        self.assertEqual(self.open(comment["body"], query)["state"], "SUCCEEDED")
        self.assertEqual(self.dispatch(), "IDLE")

    def test_revocation_survives_reopen_and_fresh_status(self):
        req = self.fx.request()
        self.receive(req)
        self.fx.store.grants.revoke(req["grantId"], self.fx.clock)
        self.fx.store = transport.RequestStore(self.ledger)
        self.assertEqual(self.dispatch(), "IDLE")
        query = self.fx.request("status", req)
        self.assertEqual(self.open(self.receive(query), query)["state"], "CANCELLED")
        self.assertEqual(review_gaps(self.ledger, self.path), {
            req["requestId"]: ("submit", "CANCELLED"),
            query["requestId"]: ("status", "CANCELLED"),
        })

    def test_expired_job_and_expired_unpublished_receipt(self):
        req = self.fx.request()
        rid = self.box.stage(self.receive(req), ACTOR)
        self.fx.now = req["job"]["expiresAt"]
        with patch("host_ops.os.uname") as read:
            self.assertEqual(self.dispatch(), "JOB_EXPIRED")
            read.assert_not_called()
        post = Mock()
        self.assertIsNone(self.box.publish_once(rid, post))
        post.assert_not_called()
        self.assertEqual(review(self.ledger, self.path), {rid: "EXPIRED"})
        query = self.fx.request("status", req)
        self.assertEqual(self.open(self.receive(query), query)["state"], "EXPIRED")
        self.assertEqual(self.dispatch(), "IDLE")

    def test_dispatch_lease_closes_before_read(self):
        req = self.fx.request()
        self.receive(req)
        with patch("host_ops.os.uname") as read:
            self.assertEqual(self.dispatch((True, True, False)), "JOB_FAILED")
            read.assert_not_called()
        self.assertEqual(self.dispatch(), "IDLE")
        self.assertEqual(review_gaps(self.ledger, self.path),
                         {req["requestId"]: ("submit", "FAILED")})
