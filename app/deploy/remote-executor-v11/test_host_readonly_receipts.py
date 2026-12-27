"""Offline integration with real local CMS, temporary databases and a fake publisher."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock, patch

import host_ingress
import host_ops
import host_readonly_receipts as pilot
import host_task_transport as transport
from host_receipt_outbox import COMMENT_URL, ISSUE_URL, OutboxError, ReceiptOutbox
from protocol import InvalidJob, canonical
from receipt_snapshot_review import review, review_gaps
import test_host_task_transport as fixtures
from test_host_receipt_outbox import ACTOR


class PilotTests(unittest.TestCase):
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
            blocked = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(blocked.assert_not_called)

    def stage(self, req, actor=ACTOR, lease=(True, True)):
        raw, issue, comment = self.fx.acquire_fixture(req)
        keys = self.fx.keys
        identities = (*keys["recipient"], *keys["signer"], keys["approver"][0])
        with patch.object(host_ingress, "identities", return_value=identities), \
                patch.object(host_ingress, "request_store", return_value=self.fx.store), \
                patch.object(host_ingress, "admission_enabled", side_effect=lease), \
                patch.object(host_ingress, "fetch_owner_approval", return_value=(issue, comment)):
            return pilot.stage_readonly_event(raw, self.box, actor, self.fx.clock)

    def publish(self, req, cid):
        stamp = datetime.fromtimestamp(self.fx.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def posted(body):
            return dict(id=cid, url=COMMENT_URL + str(cid), issue_url=ISSUE_URL, user=ACTOR,
                        body=body, created_at=stamp, updated_at=stamp)

        post = Mock(side_effect=posted)
        rid = req["requestId"]
        self.assertEqual(pilot.publish_readonly_once(self.box, rid, ACTOR, post), cid)
        with self.assertRaises(OutboxError):
            pilot.publish_readonly_once(self.box, rid, ACTOR, post)
        post.assert_called_once()
        return transport.open_response(post.call_args.args[0], req, self.fx.keys["reply"][1],
                                       self.fx.keys["signer"][0], self.fx.now)

    def test_stages_only_verified_replies_across_reopen(self):
        req = self.fx.request()
        self.assertEqual(self.stage(req), req["requestId"])
        self.box = ReceiptOutbox(self.path, self.fx.clock)
        self.assertEqual(self.publish(req, 41)["state"], "QUEUED")
        host_ops.run_host_job(self.fx.store.grants, req["jobId"], self.fx.clock)
        status = self.fx.request("status", req)
        result = self.fx.request("result", req)
        self.stage(status)
        self.stage(result)
        self.assertIsNone(self.publish(status, 42)["result"])
        self.assertEqual(self.publish(result, 43)["result"]["exitCode"], 0)
        self.assertEqual(review(self.ledger, self.path),
                         {r["requestId"]: "PUBLISHED" for r in (req, status, result)})

    def test_pin_drift_blocks_before_claim(self):
        rid = self.stage(self.fx.request())
        post = Mock()
        for actor in (dict(ACTOR, id=99), dict(ACTOR, login="other[bot]")):
            with self.assertRaises(OutboxError):
                pilot.publish_readonly_once(self.box, rid, actor, post)
        self.assertEqual(self.box.state(rid), ("READY", None))
        post.assert_not_called()

    def test_wrong_actual_author_is_uncertain_even_with_matching_local_pin(self):
        rid = self.stage(self.fx.request())
        stamp = datetime.fromtimestamp(self.fx.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        post = Mock(side_effect=lambda body: dict(
            id=42, url=COMMENT_URL + "42", issue_url=ISSUE_URL, user=dict(ACTOR, id=99),
            body=body, created_at=stamp, updated_at=stamp))
        for _ in range(2):
            with self.assertRaises(OutboxError):
                pilot.publish_readonly_once(self.box, rid, ACTOR, post)
            self.box = ReceiptOutbox(self.path, self.fx.clock)
            self.assertEqual(self.box.state(rid), ("UNCERTAIN", None))
        post.assert_called_once()

    def test_closed_admission_never_touches_receipts(self):
        with patch.object(self.box, "check_ready") as check, \
                patch.object(self.box, "stage") as stage, self.assertRaises(InvalidJob):
            self.stage(self.fx.request(), lease=(False,))
        check.assert_not_called()
        stage.assert_not_called()

    def test_expired_ready_receipt_releases_capacity_but_inflight_does_not(self):
        with patch("host_receipt_outbox.MAX_ROWS", 1):
            first = self.stage(self.fx.request())
            self.fx.now += 240
            second = self.stage(self.fx.request())
            self.assertEqual(self.box.state(first), ("EXPIRED", None))
            self.box.claim(second)
            self.fx.now += 240
            with self.assertRaises(OutboxError):
                self.stage(self.fx.request())
            self.assertEqual(review(self.ledger, self.path), {first: "EXPIRED", second: "SENDING"})

    def test_unavailable_store_or_owner_publisher_prevents_admission(self):
        with patch("host_receipt_outbox.MAX_ROWS", 0), self.assertRaises(OutboxError):
            self.stage(self.fx.request())
        with self.assertRaises(InvalidJob):
            self.stage(self.fx.request(), self.fx.actor)
        with self.assertRaises(InvalidJob):
            self.stage(self.fx.request(), lease=(True, False))
        self.assertEqual(review(self.ledger, self.path), {})

    def other_profile(self):
        req = self.fx.request()
        manifest = req["job"]["manifest"]
        manifest["timeoutSeconds"] += 1
        for obj in (req, req["job"], req["binding"]):
            obj["manifestSha256"] = hashlib.sha256(canonical(manifest)).hexdigest()
        return req

    def test_disallowed_manifest_and_cancel_leave_no_new_request(self):
        with self.assertRaises(InvalidJob):
            self.stage(self.other_profile())
        original = self.fx.request()
        rid = self.stage(original)
        with self.assertRaises(InvalidJob):
            self.stage(self.fx.request("cancel", original))
        self.assertEqual(review(self.ledger, self.path), {rid: "READY"})

    def test_query_cannot_import_another_profile(self):
        req = self.other_profile()
        self.fx.accept(req)
        query = self.fx.request("status", req)
        with self.assertRaises(InvalidJob):
            self.stage(query)
        query["manifestSha256"] = self.fx.request()["manifestSha256"]
        with self.assertRaises(InvalidJob):
            self.stage(query)
        self.assertEqual(review(self.ledger, self.path), {req["requestId"]: "missing_receipt"})

    def test_signing_failure_reports_pending_without_replay(self):
        req = self.fx.request()
        with patch.object(transport, "cms_sign", side_effect=OSError("fixture failure")), \
                self.assertRaises(pilot.PendingReceipt) as error:
            self.stage(req)
        self.assertEqual(error.exception.request_id, req["requestId"])
        self.assertNotIn("fixture failure", str(error.exception))
        with self.assertRaises(InvalidJob):
            self.stage(req)
        self.assertEqual(review_gaps(self.ledger, self.path),
                         {req["requestId"]: ("submit", "QUEUED")})

    def test_storage_failure_requires_fresh_query(self):
        req = self.fx.request()
        with patch.object(self.box, "stage", side_effect=OSError()), \
                self.assertRaises(pilot.PendingReceipt) as error:
            self.stage(req)
        self.assertEqual(error.exception.request_id, req["requestId"])
        query = self.fx.request("status", req)
        self.assertEqual(self.stage(query), query["requestId"])
        self.assertEqual(self.publish(query, 44)["state"], "QUEUED")
        self.assertEqual(review(self.ledger, self.path),
                         {req["requestId"]: "missing_receipt", query["requestId"]: "PUBLISHED"})

    def test_over_budget_before_admission_leaves_no_request(self):
        req = self.fx.request()
        with patch("host_receipt_outbox.MAX_STORE_BYTES", self.path.stat().st_size - 1), \
                self.assertRaises(OutboxError) as error:
            self.stage(req)
        self.assertNotIsInstance(error.exception, pilot.PendingReceipt)
        self.assertEqual(review(self.ledger, self.path), {})
        self.assertEqual(review_gaps(self.ledger, self.path), {})

    def test_status_read_failure_after_job_commit_requires_reconciliation(self):
        req = self.fx.request()
        failure = sqlite3.OperationalError("fixture status read failed")
        with patch.object(self.fx.store.grants, "status", side_effect=failure), \
                self.assertRaises(pilot.PendingReceipt) as error:
            self.stage(req)
        self.assertEqual(error.exception.request_id, req["requestId"])
        self.assertNotIn("fixture", str(error.exception))
        self.fx.store = transport.RequestStore(self.ledger)
        self.assertEqual(review_gaps(self.ledger, self.path),
                         {req["requestId"]: ("submit", "QUEUED")})
        with self.assertRaises(InvalidJob):
            self.stage(req)
        query = self.fx.request("status", req)
        self.stage(query)
        self.assertEqual(self.publish(query, 45)["state"], "QUEUED")

    def test_size_limit_crossed_during_stage_does_not_repeat_the_job(self):
        req = self.fx.request()
        stage = self.box.stage

        def stage_over_budget(body, actor):
            # Simulate lost capacity after admission without assuming a page size.
            with patch("host_receipt_outbox.MAX_STORE_BYTES", 1):
                return stage(body, actor)

        with patch.object(self.box, "stage", side_effect=stage_over_budget), \
                self.assertRaises(pilot.PendingReceipt) as error:
            self.stage(req)
        self.assertEqual(error.exception.request_id, req["requestId"])
        self.assertEqual(review_gaps(self.ledger, self.path),
                         {req["requestId"]: ("submit", "QUEUED")})
        with self.assertRaises(InvalidJob):
            self.stage(req)
