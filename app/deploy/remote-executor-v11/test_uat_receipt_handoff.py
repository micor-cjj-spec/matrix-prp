"""Offline #506 host-to-bot rehearsal with synthetic identities and private SQLite."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from threading import Barrier
import unittest
from unittest.mock import Mock, patch

import host_ingress
import host_ops
import host_readonly_receipts as pilot
from host_receipt_outbox import COMMENT_URL, ISSUE_URL, MAX_AGE, OutboxError, ReceiptOutbox
from host_task_transport import open_response
from protocol import InvalidJob
from receipt_snapshot_review import review
import test_host_task_transport as fixtures
import uat_receipt_bot as bot


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Local(fixtures.TransportTests):
            pass
        cls.fixture = Local
        cls.addClassCleanup(Local.doClassCleanups)
        Local.setUpClass()

    def setUp(self):
        for target in ("socket.socket.connect", "host_ops._systemctl", "host_records.operate"):
            blocked = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(blocked.assert_not_called)
        self.fx = self.fixture()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.ledger = Path(self.fx.store.path)
        self.path = self.ledger.with_name("receipt-outbox.sqlite")
        self.box = ReceiptOutbox.initialize(self.path, self.fx.clock)
        self.comments = {}
        self.pub = self.enterContext(patch.object(bot, "ReceiptPublisher")).return_value
        self.pub.discover.side_effect = lambda since: list(self.comments.values())
        self.pub.post.side_effect = self.post
        self.pub.lookup.side_effect = lambda cid: self.comments[cid].copy()
        self.host_read = Mock(side_effect=lambda cid: self.comments[cid].copy())
        self.sha = "d" * 40
        self.enterContext(patch.object(bot.GitHubProvider, "_metadata", return_value={
            "ref": "refs/heads/main", "object": {"type": "commit", "sha": self.sha}}))

    def post(self, body):
        cid = len(self.comments) + 100
        stamp = datetime.fromtimestamp(self.fx.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.comments[cid] = dict(id=cid, url=COMMENT_URL + str(cid), issue_url=ISSUE_URL,
                                  user=bot.BOT.copy(), body=body, created_at=stamp, updated_at=stamp)
        return self.comments[cid].copy()

    def stage(self, req):
        raw, issue, comment = self.fx.acquire_fixture(req)
        keys = self.fx.keys
        ids = (*keys["recipient"], *keys["signer"], keys["approver"][0])
        with patch.object(host_ingress, "identities", return_value=ids), \
                patch.object(host_ingress, "request_store", return_value=self.fx.store), \
                patch.object(host_ingress, "admission_enabled", side_effect=(True, True)), \
                patch.object(host_ingress, "fetch_owner_approval", return_value=(issue, comment)):
            rid = pilot.stage_readonly_event(raw, self.box, bot.BOT, self.fx.clock)
        self.assertEqual(rid, req["requestId"])
        self.assertEqual(self.box.state(rid), ("READY", None))
        self.rid, self.staged, self.source = rid, self.fx.now, (issue, comment)
        return rid

    def reopen(self, state, cid=None):
        self.box = ReceiptOutbox(self.path, self.fx.clock)
        self.assertEqual(self.box.state(self.rid), (state, cid))
        self.assertEqual(review(self.ledger, self.path)[self.rid], state)

    def simulate_bot(self):
        claim = self.box.claim_with_metadata(self.rid, expected_publisher=bot.BOT)
        self.reopen("SENDING")
        cid = self.source[1]["id"]
        approval = dict(runNumber=cid, mainSha=self.sha, requestCommentId=cid,
                        requestId=self.rid, stagedAt=claim.staged, expiresAt=claim.staged + MAX_AGE,
                        receiptSha256=claim.digest)
        env = dict(bot.EXPECTED, GITHUB_RUN_NUMBER=str(cid), GITHUB_SHA=self.sha,
                   GITHUB_WORKFLOW_SHA=self.sha, PRP_506_RECEIPT_APPROVAL=json.dumps(approval))
        with patch.object(bot, "fetch_owner_approval", return_value=self.source):
            return bot.publish(env, {"receipt": claim.body}, "isolated-mock-token", self.fx.clock)

    def no_resend(self):
        with self.assertRaises(OutboxError):
            self.box.claim(self.rid, expected_publisher=bot.BOT)
        with self.assertRaises(OutboxError):
            self.box.claim_with_metadata(self.rid, expected_publisher=bot.BOT)

    def test_delayed_claim_does_not_renew_approval(self):
        rid = self.stage(self.fx.request())
        self.fx.now += MAX_AGE - 1
        self.reopen("READY")
        claim = self.box.claim_with_metadata(rid, expected_publisher=bot.BOT)
        self.assertEqual(claim.staged, self.staged)
        self.assertEqual(claim.digest, hashlib.sha256(claim.body.encode("ascii")).hexdigest())
        self.assertNotIn(claim.body, repr(claim))
        window = dict(stagedAt=claim.staged, expiresAt=claim.staged + MAX_AGE)
        bot.check_window(window, self.fx.now)
        with self.assertRaises(InvalidJob):
            bot.check_window(window, self.fx.now + 1)
        self.reopen("SENDING")
        self.no_resend()

    def test_missing_or_wrong_pin_does_not_consume_receipt(self):
        rid = self.stage(self.fx.request())
        for actor in (None, dict(bot.BOT, id=99), dict(bot.BOT, login="another[bot]")):
            with self.assertRaises(OutboxError):
                self.box.claim_with_metadata(rid, expected_publisher=actor)
            self.reopen("READY")
        self.pub.post.assert_not_called()

    def test_invalid_stored_metadata_cannot_be_claimed(self):
        rid = self.stage(self.fx.request())
        with closing(sqlite3.connect(self.path)) as db:
            digest, = db.execute("SELECT digest FROM receipts WHERE id=?", (rid,)).fetchone()
            for staged, md in ((1.5, digest), (self.staged, "0" * 64)):
                with db:
                    db.execute("UPDATE receipts SET staged=?,digest=? WHERE id=?", (staged, md, rid))
                with self.assertRaises(OutboxError):
                    self.box.claim_with_metadata(rid, expected_publisher=bot.BOT)
                self.assertEqual(self.box.state(rid), ("READY", None))
        self.pub.post.assert_not_called()

    def test_old_and_new_claim_paths_share_one_reservation(self):
        rid = self.stage(self.fx.request())
        other = ReceiptOutbox(self.path, self.fx.clock)
        start = Barrier(2, timeout=10)

        def compete(claim):
            start.wait()
            try:
                return claim(rid, expected_publisher=bot.BOT) is not None
            except OutboxError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(compete, (self.box.claim, other.claim_with_metadata)))
        self.assertCountEqual(outcomes, [True, False])
        self.reopen("SENDING")
        self.no_resend()
        self.pub.post.assert_not_called()

    def roundtrip(self, req):
        rid = self.stage(req)
        cid = self.simulate_bot()
        self.reopen("SENDING")
        self.no_resend()
        self.assertEqual(self.box.reconcile(rid, cid, self.host_read), cid)
        self.reopen("PUBLISHED", cid)
        self.no_resend()
        return open_response(self.comments[cid]["body"], req, self.fx.keys["reply"][1],
                             self.fx.keys["signer"][0], self.fx.now)

    def test_submit_status_result_separate_claims_and_readbacks(self):
        first = self.fx.request()
        self.assertEqual(self.roundtrip(first)["state"], "QUEUED")
        with patch.object(host_ops.os, "uname", wraps=os.uname) as info:
            host_ops.run_host_job(self.fx.store.grants, first["jobId"], self.fx.clock)
            info.assert_called_once()
        status = self.roundtrip(self.fx.request("status", first))
        self.assertEqual(status["state"], "SUCCEEDED")
        self.assertIsNone(status["result"])
        result = self.roundtrip(self.fx.request("result", first))
        self.assertEqual(result["result"]["exitCode"], 0)
        self.assertEqual((self.pub.post.call_count, self.pub.lookup.call_count,
                          self.host_read.call_count), (3, 3, 3))
        self.assertEqual(list(review(self.ledger, self.path).values()), ["PUBLISHED"] * 3)

    def test_timeout_after_acceptance_recovered_by_read_only_discovery(self):
        def lost(body):
            self.post(body)
            raise TimeoutError
        self.pub.post.side_effect = lost
        rid = self.stage(self.fx.request())
        with self.assertRaises(OutboxError):
            self.simulate_bot()
        self.box.uncertain(rid)
        self.reopen("UNCERTAIN")
        self.no_resend()
        self.fx.now += MAX_AGE + 1
        scan = Mock(return_value=list(self.comments.values()))
        self.assertEqual(self.box.reconcile_unknown(rid, scan, self.host_read), 100)
        self.reopen("PUBLISHED", 100)
        self.no_resend()
        scan.assert_called_once_with(self.staged - 15)
        self.host_read.assert_called_once_with(100)
        self.pub.post.assert_called_once()

    def test_wrong_author_on_independent_read_blocks_confirmation(self):
        rid = self.stage(self.fx.request())
        cid = self.simulate_bot()
        self.comments[cid]["user"] = dict(bot.BOT, id=99)
        with self.assertRaises(OutboxError):
            self.box.reconcile(rid, cid, self.host_read)
        self.reopen("SENDING")
        self.no_resend()
        self.pub.post.assert_called_once()

    def test_crash_before_publication_and_empty_lookup_do_not_rearm(self):
        rid = self.stage(self.fx.request())
        self.box.claim(rid, expected_publisher=bot.BOT)
        self.reopen("SENDING")
        with self.assertRaises(OutboxError):
            self.box.reconcile_unknown(rid, lambda since: [], self.host_read)
        self.no_resend()
        self.pub.post.assert_not_called()
        self.host_read.assert_not_called()

    def test_expired_claim_never_reaches_bot(self):
        rid = self.stage(self.fx.request())
        self.fx.now += MAX_AGE
        self.assertIsNone(self.box.claim_with_metadata(rid, expected_publisher=bot.BOT))
        self.reopen("EXPIRED")
        self.no_resend()
        self.pub.post.assert_not_called()

    def test_duplicate_candidates_require_exact_id(self):
        rid = self.stage(self.fx.request())
        cid = self.simulate_bot()
        candidate = self.comments[cid]
        other = dict(candidate, id=999, url=COMMENT_URL + "999")
        with self.assertRaises(OutboxError):
            self.box.reconcile_unknown(rid, lambda since: [candidate, other], self.host_read)
        self.host_read.assert_not_called()
        self.reopen("SENDING")
        self.no_resend()
        self.pub.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
