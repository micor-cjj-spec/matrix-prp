"""Offline interface tests only. No host execution, live credentials or live publication."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import host_ingress
import test_host_task_transport as fixtures
from host_receipt_outbox import ReceiptOutbox, OutboxError, receipt_id
from protocol import InvalidJob
from receipt_snapshot_review import review
from test_host_receipt_outbox import ACTOR


class OfflineHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class LocalFixture(fixtures.TransportTests):
            pass
        cls.fixture = LocalFixture
        cls.addClassCleanup(LocalFixture.doClassCleanups)
        LocalFixture.setUpClass()

    def setUp(self):
        self.fx = self.fixture()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.ledger = Path(self.fx.store.path)
        self.path = self.ledger.parent / "receipt-outbox.sqlite"
        self.box = ReceiptOutbox.initialize(self.path, self.fx.clock)
        for target in ("socket.socket.connect", "host_ops.run_host_job"):
            guard = patch(target, side_effect=AssertionError("offline fixture only"))
            mock = guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(mock.assert_not_called)

    def snapshot(self):
        return review(self.ledger, self.path)

    def stage_fixture(self, request):
        body = self.fx.accept(request)
        rid = request["requestId"]
        self.assertEqual(receipt_id(body), rid)
        self.assertEqual(self.box.stage(body, ACTOR), rid)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            stored, = db.execute("SELECT body FROM receipts WHERE id=?", (rid,)).fetchone()
        self.assertEqual(stored, body)
        reply = fixtures.t.open_response(stored, request, self.fx.keys["reply"][1],
                                         self.fx.keys["signer"][0], self.fx.now)
        self.assertEqual(reply["requestId"], rid)
        self.assertEqual(reply["jobId"], request["jobId"])
        return reply

    def test_separate_receipts_for_one_job(self):
        first = self.fx.request()
        self.assertEqual(self.stage_fixture(first)["state"], "QUEUED")
        expected = {first["requestId"]: "READY"}
        for action in ("status", "status", "result", "cancel"):
            request = self.fx.request(action, first)
            self.assertEqual(self.stage_fixture(request)["action"], action)
            expected[request["requestId"]] = "READY"
            self.assertEqual(self.snapshot(), expected)
        self.assertEqual(len(expected), 5)

    def test_lost_response_before_staging(self):
        req = self.fx.request()
        self.fx.accept(req)
        self.box = ReceiptOutbox(self.path, self.fx.clock)
        self.assertEqual(self.snapshot(), {req["requestId"]: "missing_receipt"})
        with self.assertRaises(InvalidJob):
            self.fx.accept(req)
        fresh = self.fx.request("status", req)
        self.assertEqual(self.stage_fixture(fresh)["state"], "QUEUED")
        self.assertEqual(self.snapshot(), {req["requestId"]: "missing_receipt",
                                           fresh["requestId"]: "READY"})

    def test_request_rejected_after_reservation(self):
        rejected = self.fx.request(wrong_approver=True)
        with self.assertRaises(InvalidJob):
            self.fx.accept(rejected)
        self.assertEqual(self.snapshot(), {rejected["requestId"]: "missing_receipt"})

    def test_queue_write_failure_does_not_replay(self):
        req = self.fx.request()
        body = self.fx.accept(req)
        with patch("host_receipt_outbox.MAX_STORE_BYTES", 1):
            with self.assertRaises(OutboxError):
                self.box.stage(body, ACTOR)
        self.assertEqual(self.snapshot(), {req["requestId"]: "missing_receipt"})
        with self.assertRaises(InvalidJob):
            self.fx.accept(req)
        self.assertEqual(self.box.stage(body, ACTOR), req["requestId"])
        self.assertEqual(self.snapshot(), {req["requestId"]: "READY"})

    def test_staged_identity_survives_reopen(self):
        req = self.fx.request()
        body = self.fx.accept(req)
        rid = self.box.stage(body, ACTOR)
        reopened = ReceiptOutbox(self.path, self.fx.clock)
        self.assertEqual(reopened.stage(body, ACTOR), rid)
        with self.assertRaises(OutboxError):
            reopened.stage(body, dict(ACTOR, id=ACTOR["id"] + 1))
        self.assertEqual(self.snapshot(), {rid: "READY"})

    def test_closed_ingress_no_records(self):
        with patch.object(host_ingress, "admission_enabled", return_value=False), \
                patch.object(host_ingress, "identities") as identities, \
                patch.object(host_ingress, "request_store") as store, \
                patch.object(host_ingress, "accept") as accept:
            with self.assertRaises(InvalidJob):
                host_ingress.process_event(b"{}", self.fx.clock)
            identities.assert_not_called()
            store.assert_not_called()
            accept.assert_not_called()
        self.assertEqual(self.snapshot(), {})

    def test_duplicate_event_does_not_replace_pending_receipt(self):
        request = self.fx.request()
        event = self.fx.event(request)
        body = self.fx.accept(request, event)
        rid = self.box.stage(body, ACTOR)
        with self.assertRaises(InvalidJob):
            self.fx.accept(request, event)
        self.assertEqual(self.snapshot(), {rid: "READY"})

    def test_response_from_another_request_is_rejected(self):
        first = self.fx.request()
        body = self.fx.accept(first)
        second = self.fx.request("status", first)
        with self.assertRaises(InvalidJob):
            fixtures.t.open_response(body, second, self.fx.keys["reply"][1],
                                     self.fx.keys["signer"][0], self.fx.now)
